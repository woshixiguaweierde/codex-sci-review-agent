"""
Runtime v2 — 增强版编排器。

V4 移植的关键增强:
  - 集中式 Adapter 注册表 (skill_adapters.py)
  - JSON 策略配置驱动 (qa_policy / retry_policies / error_codes)
  - 场景故障注入 (--scenario fail-q02 / fail-q03)
  - 事件日志 (manifest["events"])
  - 原子化 block / gate_approve
"""

import json, os, sys, time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
DEFAULT_REVIEW_TOPIC = "ocular surface tight junction barrier integrity"

from orchestrator.artifact_registry.registry_v2 import ArtifactRegistryV2
from data.live_config import load_local_env
from orchestrator.skill_adapters import (
    AdapterContext, build_skill_map, build_schemas,
    run_business_adapter, run_qa_adapter, is_fail_scenario, QA_REPORT_FILES,
)


class ReviewOrchestratorV2:
    """V2 编排器 — 策略驱动、适配器注册、场景故障注入。"""

    def __init__(
        self,
        scenario: str = "happy",
        mode: str = "deterministic",
        live_options: Optional[dict] = None,
        artifacts_root: Optional[Path | str] = None,
    ):
        self.repo_root = REPO_ROOT
        self.scenario = scenario
        self.mode = mode
        self.live_options = dict(live_options or {})
        self.live_options.setdefault("topic", DEFAULT_REVIEW_TOPIC)
        load_local_env(REPO_ROOT)
        artifacts_root = artifacts_root or os.getenv("CODEX_REVIEW_ARTIFACTS_ROOT") or (REPO_ROOT / "artifacts")
        self.artifacts_root = Path(artifacts_root)
        if not self.artifacts_root.is_absolute():
            self.artifacts_root = REPO_ROOT / self.artifacts_root

        # Load configs
        self.qa_policy = self._load_json("configs/qa_policy.json")
        self.retry_policy = self._load_json("configs/retry_policies.json")
        self.error_codes = self._load_json("configs/error_codes.json")
        self.artifact_rules = self._load_json("configs/artifact_registry_rules.json")

        # Load skill manifest
        self.skills_manifest = self._load_json("configs/skills_manifest.json")
        self.skill_map = build_skill_map(REPO_ROOT)

        # Schemas
        self.schemas = build_schemas(REPO_ROOT)

        # Registry
        self.registry = ArtifactRegistryV2(
            artifacts_root=self.artifacts_root,
            schemas_dir=REPO_ROOT / "schemas",
        )

        # Run manifest
        self.run_id: Optional[str] = None
        self.manifest: dict = {}

        # V4 chain — sequential skill execution with QA
        self.V4_CHAIN = [
            "S01", "S02", "S03", "S04", "S05",
            "GATE_1",
            "S06", "S07", "S08", "S09", "S10", "S11", "S12",
            "GATE_2",
            "S13", "S14", "S15", "S16", "S17", "S18", "S19", "S20",
            "GATE_3",
            "S21", "S22", "S23", "S24",
            "GATE_4",
            "S25", "S26", "S27",
        ]

        self.GATE_AFTER_SKILL = {
            "S05": "GATE_1", "S12": "GATE_2",
            "S20": "GATE_3", "S24": "GATE_4",
        }

    def _load_json(self, rel_path: str) -> dict:
        path = self.repo_root / rel_path
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        return {}

    def start_new_run(self, project_id: str) -> str:
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.run_id = f"{project_id}-{ts}"
        self.manifest = {
            "run_id": self.run_id,
            "project_id": project_id,
            "scenario": self.scenario,
            "mode": self.mode,
            "topic": self.live_options.get("topic", DEFAULT_REVIEW_TOPIC),
            "live_options": self.live_options,
            "artifacts_root": str(self.registry.root),
            "started_at": datetime.now(timezone.utc).isoformat(),
            "status": "running",
            "current_stage": "INIT",
            "events": [],
            "qa_results": [],
            "gate_approvals": {},
        }
        for s in ["stage-1", "stage-2", "stage-3", "stage-4", "qa"]:
            (self.registry.root / f"run-{self.run_id}" / s).mkdir(parents=True, exist_ok=True)
        self._record_event("run_started", {"project_id": project_id})
        return self.run_id

    def resume_run(self, run_id: str, live_option_overrides: Optional[dict] = None) -> dict:
        run_dir = self.registry.root / f"run-{run_id}"
        manifest_path = run_dir / "run_manifest.json"
        if not manifest_path.exists():
            raise FileNotFoundError(f"No run_manifest.json found for run: {run_id}")
        self.run_id = run_id
        self.manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.scenario = self.manifest.get("scenario", self.scenario)
        self.mode = self.manifest.get("mode", self.mode)
        self.live_options = dict(self.manifest.get("live_options", {}))
        for key, value in (live_option_overrides or {}).items():
            if value is not None:
                self.live_options[key] = value
        self.manifest["live_options"] = self.live_options
        self.manifest["status"] = "running"
        self.manifest.pop("block_reason", None)
        self.manifest.pop("blocked_at", None)
        self._record_event("run_resumed", {"run_id": run_id, "current_stage": self.manifest.get("current_stage")})
        return self.run_mvp()

    def run_mvp(self):
        """执行 MVP 完整流水线。遇到阻塞 QA 或 adapter 失败立即停止。"""
        if not self.run_id:
            raise RuntimeError("Call start_new_run() first")

        for item in self.V4_CHAIN[self._resume_start_index():]:
            if item.startswith("GATE_"):
                gate_id = item
                self.manifest["current_stage"] = gate_id
                self._record_event("gate_entered", {"gate": gate_id})

                # Run required QAs for this gate
                gate_qas = self._gate_required_qas(gate_id)
                gate_results = []
                blocked = False
                for qa_id in gate_qas:
                    qa_result = self._run_qa(qa_id)
                    gate_results.append(qa_result)
                    self.manifest["qa_results"].append(qa_result)
                    if self._qa_blocks(qa_result):
                        self._block(f"QA {qa_id} blocked at {gate_id}", qa_result)
                        self._write_run_summary()
                        blocked = True
                        break

                if not blocked:
                    if self._human_gate_required(gate_id):
                        review_path = self._write_gate_review(gate_id, gate_results)
                        self._block(
                            f"Human approval required at {gate_id}",
                            {"gate_id": gate_id, "gate_review": review_path},
                        )
                        self._write_run_summary()
                        return self.manifest
                    self._approve_gate_for_demo(gate_id)
                else:
                    return self.manifest
            else:
                skill_id = item
                result = self._run_skill(skill_id)
                self.manifest["current_stage"] = skill_id
                if self._skill_blocks(result):
                    self._record_event("skill_failed", {"skill": skill_id, "result": result})
                    self._block(f"Skill {skill_id} failed or produced non-contract output", result)
                    self._write_run_summary()
                    return self.manifest

                self._record_event("skill_completed", {"skill": skill_id, "result": result})

                # Run skill-level QAs
                for qa_id in self._skill_required_qas(skill_id):
                    qa_result = self._run_qa(qa_id)
                    self.manifest["qa_results"].append(qa_result)
                    if self._qa_blocks(qa_result) and self._is_gate_blocking_qa(skill_id, qa_id):
                        self._block(f"QA {qa_id} blocked after {skill_id}", qa_result)
                        self._write_run_summary()
                        return self.manifest

        self.manifest["status"] = "completed"
        self.manifest["current_stage"] = "DONE"
        self._record_event("run_completed", {})
        self._write_run_summary()
        return self.manifest

    def _resume_start_index(self) -> int:
        current = self.manifest.get("current_stage", "INIT")
        if self.manifest.get("status") == "completed" or current == "DONE":
            return len(self.V4_CHAIN)
        if current not in self.V4_CHAIN:
            return 0
        index = self.V4_CHAIN.index(current)
        last_type = self.manifest.get("events", [{}])[-1].get("type")
        if last_type in {"skill_completed", "gate_approved"}:
            return min(index + 1, len(self.V4_CHAIN))
        return index

    def _run_skill(self, skill_id: str) -> dict:
        ctx = AdapterContext(
            repo_root=self.repo_root,
            run_id=self.run_id,
            manifest=self.manifest,
            registry=self.registry,
            schemas=self.schemas,
            skill_map=self.skill_map,
            scenario_data={},
        )
        return run_business_adapter(skill_id, ctx)

    def _run_qa(self, qa_id: str) -> dict:
        ctx = AdapterContext(
            repo_root=self.repo_root,
            run_id=self.run_id,
            manifest=self.manifest,
            registry=self.registry,
            schemas=self.schemas,
            skill_map=self.skill_map,
            scenario_data={},
        )
        # Inject fail scenario data if applicable
        if is_fail_scenario(ctx, qa_id) and qa_id == "Q02":
            ctx.scenario_data = {"inject_unsupported_claim": True}
        return run_qa_adapter(qa_id, ctx)

    def _skill_blocks(self, result: dict) -> bool:
        status = result.get("status")
        if result.get("stub"):
            return True
        return status not in {"success", "pass", "warn"}

    def _qa_blocks(self, qa_result: dict) -> bool:
        return bool(qa_result.get("blocking")) or qa_result.get("status") == "fail"

    def _gate_approvals(self) -> dict:
        return self.manifest.setdefault("gate_approvals", {})

    def _gate_is_approved(self, gate_id: str) -> bool:
        approval = self._gate_approvals().get(gate_id, {})
        return bool(approval.get("approved"))

    def _human_gate_required(self, gate_id: str) -> bool:
        return bool(self.live_options.get("require_human_gates")) and not self._gate_is_approved(gate_id)

    def _gate_required_qas(self, gate_id: str) -> list[str]:
        for g in self.qa_policy.get("stage_gate_qa_requirements", []):
            if g["gate"] == gate_id:
                return g.get("required_qa", [])
        return []

    def _skill_required_qas(self, skill_id: str) -> list[str]:
        for b in self.qa_policy.get("skill_qa_bindings", []):
            if b["skill"] == skill_id:
                return b.get("required_qa", [])
        return []

    def _is_gate_blocking_qa(self, skill_id: str, qa_id: str) -> bool:
        for b in self.qa_policy.get("skill_qa_bindings", []):
            if b["skill"] == skill_id and qa_id in b.get("required_qa", []):
                return b.get("gate_blocking", False)
        return False

    def _block(self, reason: str, qa_result: dict = None):
        self.manifest["status"] = "blocked"
        self.manifest["blocked_at"] = datetime.now(timezone.utc).isoformat()
        self.manifest["block_reason"] = reason
        self._record_event("run_blocked", {"reason": reason, "qa_result": qa_result})

    def _approve_gate_for_demo(self, gate_id: str):
        mode = "human_approval" if self._gate_is_approved(gate_id) else "demo_auto_approval"
        self._record_event("gate_approved", {"gate": gate_id, "mode": mode})

    def _write_gate_review(self, gate_id: str, qa_results: list[dict]) -> str:
        run_dir = self.registry.root / f"run-{self.run_id}"
        path = run_dir / f"gate_{gate_id}_review.md"
        questions = self._gate_questions(gate_id, qa_results)
        lines = [
            f"# {gate_id} Review",
            "",
            f"Run ID: `{self.run_id}`",
            f"Topic: {self.manifest.get('topic', '')}",
            f"Current stage: `{gate_id}`",
            f"Mode: `{self.mode}`",
            "",
            "## Current Summary",
            "",
            f"- Events recorded: {len(self.manifest.get('events', []))}",
            f"- QA results recorded: {len(self.manifest.get('qa_results', []))}",
            f"- Last completed step: {self._last_completed_step()}",
            "",
            "## QA Results",
            "",
        ]
        if qa_results:
            for result in qa_results:
                lines.append(
                    f"- {result.get('qa_id', 'QA')}: {result.get('status', 'unknown')}; "
                    f"blocking={result.get('blocking', False)}; {result.get('summary', '')}"
                )
        else:
            lines.append("- No gate QA configured.")
        if gate_id == "GATE_2":
            lines.extend(["", "## Full-Text Quality", ""])
            lines.extend(self._fulltext_quality_lines())
        lines.extend(["", "## Questions Requiring Confirmation", ""])
        lines.extend(f"- [ ] {question}" for question in questions)
        artifacts = self._gate_artifacts(gate_id)
        if artifacts:
            lines.extend(["", "## Key Artifacts", ""])
            lines.extend(f"- `{artifact}`" for artifact in artifacts)
        lines.extend([
            "",
            "## Next Action",
            "",
            f"- Approve: `python run_review.py approve {self.run_id} {gate_id}`",
            f"- Approve and continue: `python run_review.py approve {self.run_id} {gate_id} --resume`",
            f"- Revise: `python run_review.py revise {self.run_id} {gate_id} --note \"what must change\"`",
            f"- Stop: `python run_review.py stop {self.run_id} {gate_id} --note \"why stopping\"`",
            "",
            "Use revise when outputs need edits before the workflow continues.",
        ])
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return self._display_path(path)

    def _display_path(self, path: Path) -> str:
        try:
            return str(path.relative_to(self.repo_root))
        except ValueError:
            return str(path)

    def _gate_artifacts(self, gate_id: str) -> list[str]:
        by_gate = {
            "GATE_1": ["stage-1/search_plan.json", "stage-1/screening_pack.csv", "stage-1/prisma_screening_log.md"],
            "GATE_2": ["stage-2/evidence_matrix.json", "stage-2/evidence_units.json", "stage-2/fulltext_acquisition_report.md"],
            "GATE_3": ["stage-3/manuscript_full.md", "stage-3/claim_evidence_graph.json", "stage-3/S17_section_writing_prompts.json"],
            "GATE_4": ["stage-4/journal_fit_report.json", "stage-4/submission_manifest.json", "stage-4/cover_letter.md"],
        }
        run_dir = self.registry.root / f"run-{self.run_id}"
        return [name for name in by_gate.get(gate_id, []) if (run_dir / name).exists()]

    def _last_completed_step(self) -> str:
        for event in reversed(self.manifest.get("events", [])):
            if event.get("type") == "skill_completed":
                return event.get("data", {}).get("skill", "unknown")
        return "none"

    def _fulltext_quality_counts(self) -> dict[str, int]:
        run_dir = self.registry.root / f"run-{self.run_id}"
        path = run_dir / "stage-2" / "pdf_download_manifest.json"
        counts = {
            "attempted": 0,
            "verified": 0,
            "jats_or_tgz": 0,
            "pdf_text": 0,
            "pmc_html": 0,
            "abstract_only": 0,
            "unverified_pdf": 0,
            "other": 0,
        }
        if not path.exists():
            return counts
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            counts["other"] = 1
            return counts
        for item in manifest:
            counts["attempted"] += 1
            counts["verified"] += 1 if item.get("fulltext_verified") else 0
            status = item.get("fulltext_status", "")
            if status in {"pmc_tgz_text_extracted", "pmc_jats_text_extracted"}:
                counts["jats_or_tgz"] += 1
            elif status in {"pdf_text_extracted", "zotero_pdf_text_extracted"}:
                counts["pdf_text"] += 1
            elif status == "pmc_html_text_extracted":
                counts["pmc_html"] += 1
            elif status == "abstract_only":
                counts["abstract_only"] += 1
            elif status in {"pdf_downloaded_text_unavailable", "zotero_pdf_text_unavailable"}:
                counts["unverified_pdf"] += 1
            else:
                counts["other"] += 1
        return counts

    def _fulltext_quality_lines(self) -> list[str]:
        counts = self._fulltext_quality_counts()
        lines = [
            f"- Records attempted: {counts['attempted']}",
            f"- Verified full text: {counts['verified']}",
            f"- JATS/TGZ: {counts['jats_or_tgz']}",
            f"- PDF text: {counts['pdf_text']}",
            f"- PMC HTML: {counts['pmc_html']}",
            f"- Abstract-only: {counts['abstract_only']}",
            f"- Downloaded but text-unverified PDF: {counts['unverified_pdf']}",
            f"- Other/unknown: {counts['other']}",
        ]
        if counts["attempted"] == 0:
            lines.append("- Not yet available.")
        return lines

    def _gate_questions(self, gate_id: str, qa_results: list[dict]) -> list[str]:
        blocking = [r.get("qa_id", "QA") for r in qa_results if self._qa_blocks(r)]
        by_gate = {
            "GATE_1": [
                "Are the topic boundary, search query, and screening criteria acceptable?",
                "Should any must-have papers or exclusion rules be added before retrieval deepens?",
            ],
            "GATE_2": [
                "Are abstract-only records acceptable for framing, or should full text be added first?",
                "Are the evidence matrix and conflict map strong enough to start writing?",
            ],
            "GATE_3": [
                "Does the outline separate mechanism, controversy, and translation boundaries clearly?",
                "Are any claims too strong for the linked evidence units?",
            ],
            "GATE_4": [
                "Is the target journal/package acceptable for submission preparation?",
                "Are cover letter, references, and journal formatting ready for human review?",
            ],
        }
        questions = by_gate.get(gate_id, ["Is this gate acceptable to continue?"])
        if blocking:
            questions.insert(0, f"Resolve blocking QA before approval: {', '.join(blocking)}.")
        return questions

    def set_gate_decision(self, run_id: str, gate_id: str, decision: str = "approve", note: str = "") -> dict:
        run_dir = self.registry.root / f"run-{run_id}"
        manifest_path = run_dir / "run_manifest.json"
        if not manifest_path.exists():
            raise FileNotFoundError(f"No run_manifest.json found for run: {run_id}")
        if decision not in {"approve", "revise", "stop"}:
            raise ValueError(f"Unknown gate decision: {decision}")
        self.run_id = run_id
        self.manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.scenario = self.manifest.get("scenario", self.scenario)
        self.mode = self.manifest.get("mode", self.mode)
        self.live_options = dict(self.manifest.get("live_options", {}))
        self._gate_approvals()[gate_id] = {
            "approved": decision == "approve",
            "decision": decision,
            "decided_at": datetime.now(timezone.utc).isoformat(),
            "note": note,
        }
        self.manifest["current_stage"] = gate_id
        if decision == "approve":
            self.manifest["status"] = "running"
            self.manifest.pop("block_reason", None)
            self.manifest.pop("blocked_at", None)
            self._record_event("gate_human_approved", {"gate": gate_id, "note": note})
        elif decision == "stop":
            self.manifest["status"] = "stopped"
            self.manifest["stopped_at"] = datetime.now(timezone.utc).isoformat()
            self.manifest["block_reason"] = f"Human stopped {gate_id}" + (f": {note}" if note else "")
            self._record_event("gate_human_stopped", {"gate": gate_id, "note": note})
        else:
            self._block(f"Human requested revision at {gate_id}" + (f": {note}" if note else ""), {"gate_id": gate_id, "note": note})
            self._record_event("gate_human_revise", {"gate": gate_id, "note": note})
        self._write_run_summary()
        return self.manifest

    def set_gate_approval(self, run_id: str, gate_id: str, approved: bool = True) -> dict:
        return self.set_gate_decision(run_id, gate_id, "approve" if approved else "revise")

    def _record_event(self, event_type: str, data: dict):
        self.manifest.setdefault("events", []).append({
            "type": event_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": data,
        })
        self._write_manifest()

    def _write_manifest(self):
        if not self.run_id:
            return
        run_dir = self.registry.root / f"run-{self.run_id}"
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "run_manifest.json").write_text(
            json.dumps(self.manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _write_run_summary(self):
        if not self.run_id:
            return
        run_dir = self.registry.root / f"run-{self.run_id}"
        lines = [
            "# Run Summary",
            "",
            f"Run ID: `{self.run_id}`",
            f"Status: `{self.manifest.get('status', '')}`",
            f"Current stage: `{self.manifest.get('current_stage', '')}`",
            f"Mode: `{self.mode}`",
            f"Topic: {self.manifest.get('topic', '')}",
            f"Events: {len(self.manifest.get('events', []))}",
            f"QA results recorded: {len(self.manifest.get('qa_results', []))}",
            "",
            "## Full-Text Quality",
            "",
        ]
        lines.extend(self._fulltext_quality_lines())
        lines.extend([
            "",
            "## Current QA Reports",
            "",
        ])
        for qa_id, filename in QA_REPORT_FILES.items():
            path = run_dir / "qa" / filename
            if not path.exists():
                lines.append(f"- {qa_id}: not yet available")
                continue
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                lines.append(
                    f"- {qa_id}: {payload.get('status', 'unknown')}; "
                    f"blocking={payload.get('blocking', False)}; "
                    f"{payload.get('summary', '')}"
                )
            except Exception as exc:
                lines.append(f"- {qa_id}: unreadable ({exc})")
        if self.manifest.get("block_reason"):
            lines.extend(["", "## Block Reason", "", str(self.manifest["block_reason"])])
        lines.extend([
            "",
            "## Important Note",
            "",
            "Versioned `qa/*.vN.json` files preserve historical QA attempts. Use the stable `qa/*.json` links and this summary for the current run state.",
        ])
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "run_summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        self._write_manifest()


def run_mvp_demo(
    scenario: str = "happy",
    mode: str = "deterministic",
    live_options: Optional[dict] = None,
    resume_run_id: Optional[str] = None,
    artifacts_root: Optional[Path | str] = None,
) -> dict:
    """顶层入口 — 可作为库调用。"""
    orch = ReviewOrchestratorV2(
        scenario=scenario,
        mode=mode,
        live_options=live_options,
        artifacts_root=artifacts_root,
    )
    if resume_run_id:
        return orch.resume_run(resume_run_id, live_options)
    orch.start_new_run(f"demo-{scenario}")
    return orch.run_mvp()


# ---- CLI ----
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Codex Review Agent V2 — MVP Demo")
    parser.add_argument("--scenario", default="happy",
                        choices=["happy", "fail-q02", "fail-q03"],
                        help="Demo scenario")
    parser.add_argument("--mode", default="deterministic",
                        choices=["deterministic", "hybrid", "live"],
                        help="Adapter mode. live fails closed on unavailable network/credentials; hybrid falls back.")
    parser.add_argument("--resume-run", default=None,
                        help="Resume an existing artifacts/run-<id> from its run_manifest.json.")
    parser.add_argument("--topic", default=None,
                        help="Live/hybrid review topic or PubMed query seed.")
    parser.add_argument("--pubmed-query", default=None,
                        help="Explicit PubMed query for live/hybrid mode.")
    parser.add_argument("--pubmed-retmax", type=int, default=None,
                        help="Max PubMed records to retrieve in live/hybrid mode.")
    parser.add_argument("--max-fulltext", type=int, default=None,
                        help="Max records to attempt PDF/full-text extraction for.")
    parser.add_argument("--authorized-pdf-dir", default=None,
                        help="Directory of PDFs already obtained through authorized access.")
    parser.add_argument("--authorized-cookie-file", default=None,
                        help="Cookie file explicitly exported from an authorized institutional/publisher session.")
    parser.add_argument("--interactive-fulltext", action="store_true", default=None,
                        help="Block at S09 when selected records still lack verified full text, instead of silently falling back to abstracts.")
    parser.add_argument("--zotero-write", action="store_true", default=None,
                        help="Allow creating missing Zotero items. Default is read-only.")
    parser.add_argument("--zotero-attach-pdfs", action="store_true", default=None,
                        help="After S09 full-text acquisition, attach verified local PDFs to matched/created Zotero items.")
    parser.add_argument("--human-gates", action="store_true", default=None,
                        help="Stop at each stage gate and require `run_review.py approve <run_id> <gate_id>` before resume.")
    args = parser.parse_args()

    defaults = {
        "topic": DEFAULT_REVIEW_TOPIC,
        "pubmed_retmax": 25,
        "max_fulltext": 5,
        "interactive_fulltext": False,
        "zotero_write": False,
        "zotero_attach_pdfs": False,
        "require_human_gates": False,
    }
    raw_options = {
        "topic": args.topic,
        "pubmed_query": args.pubmed_query,
        "pubmed_retmax": args.pubmed_retmax,
        "max_fulltext": args.max_fulltext,
        "authorized_pdf_dir": args.authorized_pdf_dir,
        "authorized_cookie_file": args.authorized_cookie_file,
        "interactive_fulltext": args.interactive_fulltext,
        "zotero_write": args.zotero_write,
        "zotero_attach_pdfs": args.zotero_attach_pdfs,
        "require_human_gates": args.human_gates,
    }
    live_options = (
        {key: value for key, value in raw_options.items() if value is not None}
        if args.resume_run else
        {**defaults, **{key: value for key, value in raw_options.items() if value is not None}}
    )
    manifest = run_mvp_demo(args.scenario, mode=args.mode, live_options=live_options, resume_run_id=args.resume_run)
    print(json.dumps({
        "run_id": manifest["run_id"],
        "status": manifest["status"],
        "current_stage": manifest.get("current_stage"),
        "mode": manifest.get("mode"),
        "topic": manifest.get("topic"),
        "block_reason": manifest.get("block_reason"),
        "events_count": len(manifest.get("events", [])),
        "qa_results": len(manifest.get("qa_results", [])),
    }, indent=2, ensure_ascii=False))
