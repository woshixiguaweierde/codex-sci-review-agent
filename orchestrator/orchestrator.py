"""
Orchestrator — 总编排器。

职责：
1. 初始化运行（生成 run_id，建立 artifact 目录）
2. 根据状态机循环驱动 skill 执行
3. 在每个 skill 完成后评估 QA 结果并决定下一步
4. 在 Gate 处暂停等待人工签核
5. 通过 checkpoint manager 支持断点续跑
"""

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Callable

from orchestrator.state_machine.runner import StateMachine, GateResult
from orchestrator.checkpoint_manager.checkpoint import CheckpointManager
from orchestrator.artifact_registry.registry import ArtifactRegistry
from orchestrator.routers.skill_router import SkillRouter


class Orchestrator:
    """总编排器——综述项目的中央指挥。"""

    GATE_REQUIRED_ARTIFACTS = {
        "GATE_1": [
            ("stage-1", "project_brief.json"),
            ("stage-1", "search_plan.json"),
            ("stage-1", "screening_pack.csv"),
            ("stage-1", "prisma_seed.json"),
        ],
        "GATE_2": [
            ("stage-2", "benchmark_reviews.csv"),
            ("stage-2", "evidence_matrix.json"),
            ("stage-2", "consensus_map.md"),
            ("stage-2", "conflict_clusters.json"),
        ],
        "GATE_3": [
            ("stage-3", "narrative_spine.md"),
            ("stage-3", "outline_graph.json"),
            ("stage-3", "figure_table_plan.xlsx"),
            ("stage-3", "manuscript_full.md"),
        ],
        "GATE_4": [
            ("stage-4", "journal_fit_report.json"),
            ("stage-4", "manuscript_journalized.md"),
            ("stage-4", "cover_letter.md"),
            ("stage-4", "submission_manifest.json"),
        ],
    }

    QA_ARTIFACTS = {
        "Q01": "qa_citation_integrity.json",
        "Q02": "qa_evidence_claim.json",
        "Q03": "qa_screening_consistency.json",
        "Q04": "qa_structure_balance.json",
        "Q05": "qa_visual_consistency.json",
        "Q06": "qa_journal_compliance.json",
    }

    def __init__(
        self,
        project_root: Path,
        skill_executor: Callable[[str, str, str], dict],  # (skill_id, run_id, stage) -> result
    ):
        self.project_root = Path(project_root)

        # sub-systems
        self.state_machine = StateMachine(
            states_path=self.project_root / "orchestrator/state_machine/states.yaml",
            transitions_path=self.project_root / "orchestrator/state_machine/transitions.yaml",
            gates_path=self.project_root / "orchestrator/state_machine/gates.yaml",
        )
        self.registry = ArtifactRegistry(
            artifacts_root=self.project_root / "artifacts",
            schemas_dir=self.project_root / "schemas",
        )
        self.checkpoints = CheckpointManager(
            root=self.project_root / "orchestrator/checkpoint_manager/checkpoints",
        )
        self.router = SkillRouter(
            manifest_path=self.project_root / "configs/skills_manifest.json",
            artifact_registry=self.registry,
        )
        self.qa_policy = self._load_json(self.project_root / "configs/qa_policy.json")
        self._executor = skill_executor

    @staticmethod
    def _load_json(path: Path) -> dict:
        if not path.exists():
            return {}
        return json.loads(path.read_text(encoding="utf-8"))

    # --- run lifecycle ---

    def start_new_run(self, project_id: str) -> str:
        """创建新运行，返回 run_id。"""
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        run_id = f"{project_id}-{ts}"
        # touch: create stage dirs
        for s in ["stage-1", "stage-2", "stage-3", "stage-4"]:
            (self.registry.root / f"run-{run_id}" / s).mkdir(parents=True, exist_ok=True)
        (self.registry.root / f"run-{run_id}" / "qa").mkdir(parents=True, exist_ok=True)
        # init checkpoint
        self.checkpoints.save(run_id, "INIT", self.registry.root, self.registry.manifest)
        return run_id

    def resume_run(self, run_id: str) -> Optional[str]:
        """从最近的 checkpoint 恢复。返回当前状态或 None。"""
        state = self.checkpoints.last_state(run_id)
        if state:
            # restore registry manifest if available
            latest = self.checkpoints.latest(run_id)
            if latest:
                manifest = self.checkpoints.restore_registry_manifest(latest["checkpoint_id"])
                if manifest:
                    self.registry._manifest = manifest
        return state

    # --- main loop ---

    def step(self, run_id: str, current_state: str, stage: str, skill_id: str) -> dict:
        """执行单个 skill 并推进状态。"""
        result = {
            "run_id": run_id,
            "skill_id": skill_id,
            "from_state": current_state,
            "to_state": None,
            "status": "unknown",
            "outputs": [],
            "qa_results": [],
            "gate_required": False,
        }

        # 1. check if should trigger
        should, reason = self.router.should_trigger(skill_id, run_id, stage, current_state)
        if not should:
            result["status"] = "skipped"
            result["reason"] = reason
            return result

        # 2. check inputs
        inputs_ok, missing = self.router.check_inputs_available(skill_id, run_id, stage)
        if not inputs_ok:
            result["status"] = "blocked"
            result["reason"] = f"Missing inputs: {missing}"
            return result

        # 3. execute skill
        try:
            skill_result = self._executor(skill_id, run_id, stage)
            result["outputs"] = skill_result.get("outputs", [])
            result["status"] = skill_result.get("status", "success")
        except Exception as e:
            result["status"] = "failed"
            result["reason"] = str(e)
            self.checkpoints.save(run_id, "FAILED", self.registry.root, self.registry.manifest,
                                  metadata={"error": str(e), "skill": skill_id})
            return result

        if result["status"] not in ("success", "pass", "warn"):
            checkpoint_state = "BLOCKED" if result["status"] in ("blocked", "skipped") else "FAILED"
            result["reason"] = skill_result.get("reason", f"Skill {skill_id} returned status {result['status']}")
            self.checkpoints.save(
                run_id,
                checkpoint_state,
                self.registry.root,
                self.registry.manifest,
                metadata={"skill": skill_id, "result": skill_result},
            )
            return result

        # 4. run QA hooks
        skill_def = self.router.get_skill(skill_id)
        qa_hooks = skill_def.get("qa_hooks", []) if skill_def else []
        for qa_id in qa_hooks:
            try:
                qa_result = self._executor(qa_id, run_id, "qa")
                result["qa_results"].append(qa_result)
                if self.state_machine.is_blocking_qa_failure(qa_result):
                    result["status"] = "qa_blocked"
                    result["reason"] = f"QA {qa_id} returned blocking failure"
                    self.checkpoints.save(run_id, "BLOCKED", self.registry.root, self.registry.manifest,
                                          metadata={"qa_blocked": qa_id})
                    return result
            except Exception as e:
                qa_error = {"qa_id": qa_id, "status": "error", "error": str(e), "blocking": True}
                result["qa_results"].append(qa_error)
                result["status"] = "qa_blocked"
                result["reason"] = f"QA {qa_id} errored: {e}"
                self.checkpoints.save(
                    run_id,
                    "BLOCKED",
                    self.registry.root,
                    self.registry.manifest,
                    metadata={"qa_blocked": qa_id, "error": str(e)},
                )
                return result

        # 5. transition state
        event = f"{skill_id}_success"
        next_state = self.state_machine.next(current_state, event)
        result["to_state"] = next_state

        # 6. if next is GATE, flag it
        if next_state and self.state_machine.is_gate_state(next_state):
            result["gate_required"] = True
            result["gate_id"] = next_state

        # 7. save checkpoint
        self.checkpoints.save(run_id, next_state or current_state, self.registry.root, self.registry.manifest,
                              metadata={"last_skill": skill_id, "result": result["status"]})

        if next_state == "DONE":
            result["status"] = "done"

        return result

    def run_stage(self, run_id: str, start_state: str, stage: str) -> dict:
        """执行某个阶段内的所有 skill 直到遇到 Gate 或阶段结束。"""
        current_state = start_state
        stage_skills = self.router.get_skill_ids_for_stage(
            self.router._state_to_stage_prefix(current_state) or ""
        )

        results = []
        for skill_id in stage_skills:
            r = self.step(run_id, current_state, stage, skill_id)
            results.append(r)

            if r["status"] in ("failed", "blocked", "qa_blocked"):
                break

            if r["to_state"]:
                current_state = r["to_state"]

            if r.get("gate_required"):
                break  # stop at gate

        return {
            "run_id": run_id,
            "final_state": current_state,
            "stage": stage,
            "skill_results": results,
            "gate_required": results[-1].get("gate_required", False) if results else False,
        }

    def gate_approve(self, run_id: str, gate_state: str, approved: bool) -> dict:
        """处理人工 Gate 签核。"""
        result = {
            "run_id": run_id,
            "gate": gate_state,
            "approved": approved,
            "next_state": None,
            "status": "pending",
        }

        if approved:
            errors = self._validate_gate_ready(run_id, gate_state)
            if errors:
                result["approved"] = False
                result["status"] = "blocked"
                result["reason"] = "; ".join(errors)
                return result

        gate_result = GateResult.APPROVED if approved else GateResult.REVISION
        next_state = self.state_machine.resolve_gate_transition(gate_state, gate_result)
        result["next_state"] = next_state
        result["status"] = "approved" if approved else "revision_required"

        self.checkpoints.save(run_id, next_state or gate_state, self.registry.root, self.registry.manifest,
                              metadata={"gate": gate_state, "approved": approved})
        return result

    def _validate_gate_ready(self, run_id: str, gate_state: str) -> list[str]:
        errors = []
        if not self.state_machine.is_gate_state(gate_state):
            errors.append(f"{gate_state} is not a gate state")

        latest_state = self.checkpoints.last_state(run_id)
        if latest_state != gate_state:
            errors.append(f"Current checkpoint state is {latest_state or 'missing'}, not {gate_state}")

        for stage, artifact in self.GATE_REQUIRED_ARTIFACTS.get(gate_state, []):
            if self.registry.get_path(run_id, stage, artifact) is None:
                errors.append(f"Missing gate artifact: {stage}/{artifact}")

        for qa_id in self._gate_required_qas(gate_state):
            qa_artifact = self.QA_ARTIFACTS.get(qa_id)
            if qa_artifact and self.registry.get_path(run_id, "qa", qa_artifact) is None:
                errors.append(f"Missing required QA report: qa/{qa_artifact}")

        return errors

    def _gate_required_qas(self, gate_state: str) -> list[str]:
        for gate in self.qa_policy.get("stage_gate_qa_requirements", []):
            if gate.get("gate") == gate_state:
                return gate.get("required_qa", [])
        return []
