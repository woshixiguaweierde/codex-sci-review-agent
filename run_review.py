#!/usr/bin/env python3
"""Unified CLI for the Codex SCI review-writing workflow."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

from orchestrator.runtime_v2 import DEFAULT_REVIEW_TOPIC, ReviewOrchestratorV2
from scripts.manage_outputs import refresh_outputs


def _slug(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return slug[:48] or "review"


def _add_run_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--scenario", default="happy", choices=["happy", "fail-q02", "fail-q03"])
    parser.add_argument("--mode", default="hybrid", choices=["deterministic", "hybrid", "live"])
    parser.add_argument("--topic", default=None, help="Review topic or PubMed query seed.")
    parser.add_argument("--pubmed-query", default=None, help="Explicit PubMed query for live/hybrid mode.")
    parser.add_argument("--pubmed-retmax", type=int, default=None, help="Max PubMed records to retrieve.")
    parser.add_argument("--extra-source", dest="extra_sources", action="append", choices=["crossref"], help="Optional additional live retrieval source. Repeat to add more.")
    parser.add_argument("--max-fulltext", type=int, default=None, help="Max records to attempt PDF/full-text extraction for.")
    parser.add_argument("--authorized-pdf-dir", default=None, help="Directory containing user-authorized PDFs.")
    parser.add_argument("--authorized-cookie-file", default=None, help="Cookie file from an authorized publisher/institution session.")
    parser.add_argument("--interactive-fulltext", action="store_true", default=None, help="Block at S09 when full text is still missing.")
    parser.add_argument("--wait-authorized-pdfs", type=int, default=None, help="Seconds to watch the authorized PDF directory before blocking at S09.")
    parser.add_argument("--zotero-write", action="store_true", default=None, help="Allow creating missing Zotero items.")
    parser.add_argument("--zotero-attach-pdfs", action="store_true", default=None, help="Attach verified local PDFs to Zotero items.")
    parser.add_argument("--human-gates", action="store_true", default=None, help="Require manual approval at every stage gate.")


def _live_options(args: argparse.Namespace, include_defaults: bool) -> dict:
    defaults = {
        "topic": DEFAULT_REVIEW_TOPIC,
        "pubmed_retmax": 25,
        "max_fulltext": 5,
        "interactive_fulltext": False,
        "zotero_write": False,
        "zotero_attach_pdfs": False,
        "require_human_gates": False,
    } if include_defaults else {}
    raw = {
        "topic": args.topic,
        "pubmed_query": args.pubmed_query,
        "pubmed_retmax": args.pubmed_retmax,
        "extra_sources": args.extra_sources,
        "max_fulltext": args.max_fulltext,
        "authorized_pdf_dir": args.authorized_pdf_dir,
        "authorized_cookie_file": args.authorized_cookie_file,
        "interactive_fulltext": args.interactive_fulltext,
        "wait_authorized_pdfs": args.wait_authorized_pdfs,
        "zotero_write": args.zotero_write,
        "zotero_attach_pdfs": args.zotero_attach_pdfs,
        "require_human_gates": args.human_gates,
    }
    return {**defaults, **{key: value for key, value in raw.items() if value is not None}}


def _summary(manifest: dict) -> dict:
    run_id = manifest["run_id"]
    payload = {
        "run_id": run_id,
        "status": manifest.get("status"),
        "current_stage": manifest.get("current_stage"),
        "mode": manifest.get("mode"),
        "topic": manifest.get("topic"),
        "block_reason": manifest.get("block_reason"),
        "run_dir": str((PROJECT_ROOT / "artifacts" / f"run-{run_id}").relative_to(PROJECT_ROOT)),
        "run_summary": str((PROJECT_ROOT / "artifacts" / f"run-{run_id}" / "run_summary.md").relative_to(PROJECT_ROOT)),
        "outputs_index": "outputs/INDEX.md",
        "events_count": len(manifest.get("events", [])),
        "qa_results": len(manifest.get("qa_results", [])),
    }
    payload.update(_gate_review_status(manifest))
    return payload


def _gate_review_status(manifest: dict) -> dict:
    review = ""
    for event in reversed(manifest.get("events", [])):
        data = event.get("data", {}) or {}
        qa_result = data.get("qa_result", {}) or {}
        review = qa_result.get("gate_review", "") or data.get("gate_review", "")
        if review:
            break
    path = PROJECT_ROOT / review if review else None
    questions = []
    if path and path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("- [ ] "):
                questions.append(line.removeprefix("- [ ] "))
    return {
        "gate_review": review,
        "gate_questions": questions,
    } if review or questions else {}


def _print_summary(manifest: dict) -> None:
    print(json.dumps(_summary(manifest), ensure_ascii=False, indent=2))
    if manifest.get("block_reason", "").startswith("Human approval required"):
        run_id = manifest["run_id"]
        gate_id = manifest.get("current_stage")
        print()
        print(f"Approve: python run_review.py approve {run_id} {gate_id}")
        print(f"Approve and continue: python run_review.py approve {run_id} {gate_id} --resume")
        print(f"Revise:  python run_review.py revise {run_id} {gate_id} --note \"what to change\"")
        print(f"Stop:    python run_review.py stop {run_id} {gate_id} --note \"why stopping\"")
        print(f"Resume:  python run_review.py resume {run_id}")


def cmd_new(args: argparse.Namespace) -> None:
    options = _live_options(args, include_defaults=True)
    project_id = args.project_id or f"review-{_slug(options.get('topic', DEFAULT_REVIEW_TOPIC))}"
    orch = ReviewOrchestratorV2(scenario=args.scenario, mode=args.mode, live_options=options)
    orch.start_new_run(project_id)
    _print_summary(orch.run_mvp())


def cmd_resume(args: argparse.Namespace) -> None:
    orch = ReviewOrchestratorV2(scenario=args.scenario, mode=args.mode)
    _print_summary(orch.resume_run(args.run_id, _live_options(args, include_defaults=False)))


def cmd_approve(args: argparse.Namespace) -> None:
    orch = ReviewOrchestratorV2()
    decision = "revise" if args.reject else "approve"
    manifest = orch.set_gate_decision(args.run_id, args.gate_id, decision)
    if args.resume and decision == "approve":
        manifest = orch.resume_run(args.run_id)
        _print_summary(manifest)
        return
    print(json.dumps({
        "run_id": manifest["run_id"],
        "gate": args.gate_id,
        "decision": decision,
        "status": manifest.get("status"),
        "next": f"python run_review.py resume {args.run_id}" if not args.reject else "revise the blocked artifacts, then approve again",
    }, ensure_ascii=False, indent=2))


def cmd_gate_decision(args: argparse.Namespace) -> None:
    manifest = ReviewOrchestratorV2().set_gate_decision(args.run_id, args.gate_id, args.command, getattr(args, "note", "") or "")
    print(json.dumps({
        "run_id": manifest["run_id"],
        "gate": args.gate_id,
        "decision": args.command,
        "note": getattr(args, "note", "") or "",
        "status": manifest.get("status"),
        "block_reason": manifest.get("block_reason"),
    }, ensure_ascii=False, indent=2))


def cmd_status(args: argparse.Namespace) -> None:
    manifest_path = PROJECT_ROOT / "artifacts" / f"run-{args.run_id}" / "run_manifest.json"
    if not manifest_path.exists():
        raise SystemExit(f"No run_manifest.json found for run: {args.run_id}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    payload = _summary(manifest)
    payload["gate_approvals"] = manifest.get("gate_approvals", {})
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def cmd_outputs(args: argparse.Namespace) -> None:
    if args.refresh or args.check:
        raise SystemExit(refresh_outputs(check=args.check))
    links = {
        "index": PROJECT_ROOT / "outputs" / "INDEX.md",
        "latest_demo_run": PROJECT_ROOT / "outputs" / "latest-demo-run",
        "latest_live_smoke": PROJECT_ROOT / "outputs" / "latest-live-smoke",
        "latest_submission_package": PROJECT_ROOT / "outputs" / "latest-submission-package",
        "working_submission_folder": PROJECT_ROOT / "outputs" / "working-submission-folder",
    }
    print(json.dumps(
        {name: str(path.relative_to(PROJECT_ROOT)) for name, path in links.items() if path.exists() or path.is_symlink()},
        ensure_ascii=False,
        indent=2,
    ))


def _outputs_freshness(repo_root: Path) -> dict:
    buffer = StringIO()
    try:
        with redirect_stdout(buffer):
            code = refresh_outputs(repo_root, check=True)
    except SystemExit as exc:
        return {"current": False, "issues": [str(exc.code)] if exc.code else []}
    except Exception as exc:
        return {"current": False, "issues": [f"{type(exc).__name__}: {exc}"]}

    lines = [line for line in buffer.getvalue().splitlines() if line and line != "outputs current"]
    return {"current": code == 0, "issues": [] if code == 0 else lines}


def _production_preflight(checks: dict) -> dict:
    blockers = []
    warnings = []
    if checks["validator"]["ok"] is False:
        blockers.append("validator must pass")
    if not checks["outputs"]["current"]:
        blockers.append("outputs/INDEX.md and latest output links must be current")
    if not checks["pubmed"]["email_present"]:
        blockers.append("set NCBI_EMAIL for production PubMed/E-utilities runs")
    if not checks["zotero"]["configured"]:
        blockers.append("configure Zotero credentials for production literature tracking")
    if not checks["pubmed"]["api_key_present"]:
        warnings.append("NCBI_API_KEY is missing; production retrieval will be rate-limited")
    if checks["authorized_fulltext"]["pdf_count"] == 0:
        warnings.append("data/authorized_fulltext has no PDFs; paywalled core papers may fall back to PMC/abstract-only")
    return {"enabled": True, "ready": not blockers, "blockers": blockers, "warnings": warnings}


def doctor_report(repo_root: Path = PROJECT_ROOT, run_validator: bool = True, production: bool = False) -> dict:
    from data.live_config import load_download_policy, load_local_env, load_zotero_credentials, redacted_zotero_status

    load_local_env(repo_root)
    policy = load_download_policy(repo_root)
    authorized_dir = Path(policy.get("authorized_fulltext", {}).get("pdf_directory", "data/authorized_fulltext"))
    authorized_dir = authorized_dir if authorized_dir.is_absolute() else repo_root / authorized_dir
    outputs = {
        "index": (repo_root / "outputs" / "INDEX.md").exists(),
        "latest_demo_run": (repo_root / "outputs" / "latest-demo-run").exists() or (repo_root / "outputs" / "latest-demo-run").is_symlink(),
        "latest_live_smoke": (repo_root / "outputs" / "latest-live-smoke").exists() or (repo_root / "outputs" / "latest-live-smoke").is_symlink(),
    }
    outputs.update(_outputs_freshness(repo_root))
    checks = {
        "python": sys.version.split()[0],
        "repo_root": str(repo_root),
        "validator": {"ok": None, "issues": []},
        "outputs": outputs,
        "authorized_fulltext": {
            "path": str(authorized_dir.relative_to(repo_root)) if authorized_dir.is_relative_to(repo_root) else str(authorized_dir),
            "exists": authorized_dir.exists(),
            "pdf_count": len(list(authorized_dir.glob("*.pdf"))) if authorized_dir.exists() else 0,
        },
        "zotero": redacted_zotero_status(load_zotero_credentials(repo_root)),
        "pubmed": {
            "email_present": bool(os.getenv("NCBI_EMAIL")),
            "api_key_present": bool(os.getenv("NCBI_API_KEY")),
        },
    }
    if run_validator:
        from scripts.validate_repo import validate
        result = validate()
        checks["validator"] = {"ok": result["ok"], "issues": result["issues"][:8]}
    checks["production"] = _production_preflight(checks) if production else {"enabled": False}
    missing = []
    if checks["validator"]["ok"] is False:
        missing.append("fix validator issues")
    if not outputs["index"]:
        missing.append("create outputs/INDEX.md")
    if outputs["current"] is False and (outputs["latest_demo_run"] or outputs["latest_live_smoke"]):
        missing.append("refresh outputs with python run_review.py outputs --refresh")
    if not checks["zotero"]["configured"]:
        missing.append("configure Zotero only if you need Zotero writes/attachments")
    if production:
        missing.extend(f"production blocker: {item}" for item in checks["production"]["blockers"])
    return {
        "ok": not any(item.startswith(("fix ", "create ", "refresh ", "production blocker:")) for item in missing),
        "checks": checks,
        "notes": missing,
        "next_commands": [
            "make check",
            "python run_review.py new --topic \"...\" --human-gates",
            "python run_review.py outputs",
        ],
    }


def cmd_doctor(args: argparse.Namespace) -> None:
    report = doctor_report(run_validator=not args.skip_validator, production=args.production)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.production and not report["checks"]["production"]["ready"]:
        raise SystemExit(1)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Codex SCI Review Agent")
    sub = parser.add_subparsers(dest="command", required=True)

    new = sub.add_parser("new", help="Start and run a new review workflow.")
    new.add_argument("--project-id", default=None, help="Run slug prefix; default is derived from topic.")
    _add_run_options(new)
    new.set_defaults(func=cmd_new)

    resume = sub.add_parser("resume", help="Resume an existing artifacts/run-<id> workflow.")
    resume.add_argument("run_id")
    _add_run_options(resume)
    resume.set_defaults(func=cmd_resume)

    approve = sub.add_parser("approve", help="Approve or reject a human gate, then resume explicitly.")
    approve.add_argument("run_id")
    approve.add_argument("gate_id", choices=["GATE_1", "GATE_2", "GATE_3", "GATE_4"])
    approve.add_argument("--reject", action="store_true", help="Reject the gate and keep the run blocked.")
    approve.add_argument("--resume", action="store_true", help="Resume the run immediately after approval.")
    approve.set_defaults(func=cmd_approve)

    for name, help_text in {
        "revise": "Send a gate back for revision and keep the run blocked.",
        "stop": "Stop a run at a gate.",
    }.items():
        gate = sub.add_parser(name, help=help_text)
        gate.add_argument("run_id")
        gate.add_argument("gate_id", choices=["GATE_1", "GATE_2", "GATE_3", "GATE_4"])
        gate.add_argument("--note", default="", help="Human note explaining what to revise or why to stop.")
        gate.set_defaults(func=cmd_gate_decision)

    status = sub.add_parser("status", help="Show run status from run_manifest.json.")
    status.add_argument("run_id")
    status.set_defaults(func=cmd_status)

    outputs = sub.add_parser("outputs", help="Show or refresh stable output links.")
    outputs.add_argument("--refresh", action="store_true", help="Refresh latest output links and outputs/INDEX.md.")
    outputs.add_argument("--check", action="store_true", help="Check output links without writing.")
    outputs.set_defaults(func=cmd_outputs)

    doctor = sub.add_parser("doctor", help="Check local setup without running a review.")
    doctor.add_argument("--skip-validator", action="store_true", help="Skip scripts/validate_repo.py for a faster check.")
    doctor.add_argument("--production", action="store_true", help="Fail if production-run prerequisites are missing.")
    doctor.set_defaults(func=cmd_doctor)

    return parser


def main() -> int:
    args = build_parser().parse_args()
    args.func(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
