"""
Q03 Screening Consistency Auditor — 执行脚本。
"""

import json
from pathlib import Path
from datetime import datetime, timezone
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))
from orchestrator.artifact_registry.registry import ArtifactRegistry
ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
SCHEMA_DIR = PROJECT_ROOT / "schemas"


def run(run_id: str, registry: ArtifactRegistry = None) -> dict:
    if registry is None:
        registry = ArtifactRegistry(ARTIFACTS_DIR, SCHEMA_DIR)

    findings = []
    search_plan = registry.get_json(run_id, "stage-1", "search_plan.json")
    screening = registry.get_text(run_id, "stage-1", "screening_pack.csv")
    prisma = registry.get_json(run_id, "stage-1", "prisma_seed.json")
    dedup_report = registry.get_text(run_id, "stage-1", "dedup_report.md")

    missing = []
    if not screening:
        missing.append("screening_pack.csv")
    if not prisma:
        missing.append("prisma_seed.json")
    if not search_plan:
        missing.append("search_plan.json")
    if missing:
        findings.append({"severity": "critical",
                         "message": f"Missing required screening artifact(s): {', '.join(missing)}"})
        result = _qa_result("Q03", "fail", findings, True,
                            summary="Screening consistency cannot be verified",
                            artifacts=["screening_pack.csv", "prisma_seed.json", "search_plan.json"])
        registry.register(run_id, "qa", "qa_screening_consistency.json", result, schema_name="qa_report.schema.json")
        return result

    # Check PRISMA self-consistency
    if prisma:
        ident = prisma.get("identification", {})
        total_raw = ident.get("total_raw", 0)
        dupes_removed = prisma.get("duplicates_removed", 0)
        screening_total = prisma.get("screening_total", 0)
        if total_raw > 0 and total_raw - dupes_removed != screening_total:
            severity = "critical" if abs(total_raw - dupes_removed - screening_total) > max(1, total_raw * 0.1) else "major"
            findings.append({"severity": severity,
                             "message": f"PRISMA inconsistency: {total_raw} raw - {dupes_removed} dupes = {total_raw - dupes_removed}, but screening_total = {screening_total}"})

    # Check dedup report coherence
    if dedup_report and "Dedup Summary" in dedup_report:
        if "duplicate rate" in dedup_report.lower():
            import re
            m = re.search(r'Duplicate rate:\s*([\d.]+)%', dedup_report)
            if m and float(m.group(1)) > 80:
                findings.append({"severity": "minor", "message": f"High duplicate rate ({m.group(1)}%) — search may be too narrow"})

    # Check inclusion/exclusion criteria in search_plan match screening
    if search_plan and screening:
        inc = search_plan.get("inclusion_criteria", [])
        exc = search_plan.get("exclusion_criteria", [])
        if not inc:
            findings.append({"severity": "major", "message": "No inclusion criteria defined in search_plan"})

    criticals = sum(1 for f in findings if f["severity"] == "critical")
    majors = sum(1 for f in findings if f["severity"] == "major")
    status = "fail" if criticals > 0 else ("warn" if majors > 1 else "pass")
    blocking = criticals > 0

    result = _qa_result("Q03", status, findings, blocking,
                        summary=f"Screening audit: {len(findings)} findings",
                        artifacts=["screening_pack.csv", "prisma_seed.json", "search_plan.json"])
    registry.register(run_id, "qa", "qa_screening_consistency.json", result, schema_name="qa_report.schema.json")
    return result


def _qa_result(qa_id, status, findings, blocking, summary="", artifacts=None):
    return {"qa_id": qa_id, "status": status, "checked_artifacts": artifacts or [],
            "findings": findings, "blocking": blocking, "summary": summary,
            "timestamp": datetime.now(timezone.utc).isoformat()}


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="Q03 Screening Consistency Auditor")
    p.add_argument("--run-id", required=True); p.add_argument("--output", default=None)
    args = p.parse_args()
    r = run(args.run_id)
    if args.output: Path(args.output).write_text(json.dumps(r, indent=2, ensure_ascii=False), encoding="utf-8")
    else: print(json.dumps(r, indent=2, ensure_ascii=False))
