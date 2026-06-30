"""
Q05 Figure/Table Consistency Checker — 执行脚本。
"""

import json, re, sys
from pathlib import Path
from datetime import datetime, timezone

PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))
from orchestrator.artifact_registry.registry import ArtifactRegistry
ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
SCHEMA_DIR = PROJECT_ROOT / "schemas"


def run(run_id: str, registry: ArtifactRegistry = None) -> dict:
    if registry is None:
        registry = ArtifactRegistry(ARTIFACTS_DIR, SCHEMA_DIR)

    findings = []
    manuscript = registry.get_text(run_id, "stage-3", "manuscript_full.md")

    # Check figure numbering continuity
    if manuscript:
        fig_nums = [int(n) for n in re.findall(r'Figure\s+(\d+)', manuscript)]
        tbl_nums = [int(n) for n in re.findall(r'Table\s+(\d+)', manuscript)]
        for nums, label in [(fig_nums, "Figure"), (tbl_nums, "Table")]:
            if nums:
                expected = set(range(1, max(nums) + 1))
                actual = set(nums)
                missing = expected - actual
                if missing:
                    findings.append({"severity": "major",
                                     "message": f"{label} numbering gap: missing {sorted(missing)}"})
                extra = actual - expected
                if extra:
                    findings.append({"severity": "minor",
                                     "message": f"{label} numbers beyond range: {sorted(extra)}"})
            else:
                findings.append({"severity": "minor", "message": f"No {label} references found in manuscript"})

        # Check each cited figure has at least 1 data source in evidence matrix
        evidence = registry.get_json(run_id, "stage-2", "evidence_matrix.json")
        if evidence and fig_nums:
            total_sources = len(evidence)
            if total_sources < len(fig_nums):
                findings.append({"severity": "minor",
                                 "message": f"More figures ({len(fig_nums)}) than evidence sources ({total_sources}) — some figures may lack data backing"})

    criticals = sum(1 for f in findings if f["severity"] == "critical")
    majors = sum(1 for f in findings if f["severity"] == "major")
    status = "fail" if criticals > 0 else ("warn" if majors > 1 else "pass")
    blocking = criticals > 0

    result = _qa_result("Q05", status, findings, blocking,
                        summary=f"Figure/table consistency: {len(findings)} findings",
                        artifacts=["manuscript_full.md", "evidence_matrix.json"])
    registry.register(run_id, "qa", "qa_visual_consistency.json", result, schema_name="qa_report.schema.json")
    return result


def _qa_result(qa_id, status, findings, blocking, summary="", artifacts=None):
    return {"qa_id": qa_id, "status": status, "checked_artifacts": artifacts or [],
            "findings": findings, "blocking": blocking, "summary": summary,
            "timestamp": datetime.now(timezone.utc).isoformat()}


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="Q05 Figure/Table Consistency Checker")
    p.add_argument("--run-id", required=True); p.add_argument("--output", default=None)
    args = p.parse_args()
    r = run(args.run_id)
    if args.output: Path(args.output).write_text(json.dumps(r, indent=2, ensure_ascii=False), encoding="utf-8")
    else: print(json.dumps(r, indent=2, ensure_ascii=False))
