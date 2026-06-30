"""
Q06 Journal Compliance Checker — 执行脚本。

检查手稿是否符合目标期刊的格式、字数、摘要结构等要求。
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
    journal_fit = registry.get_json(run_id, "stage-4", "journal_fit_report.json")
    manuscript = registry.get_text(run_id, "stage-4", "manuscript_journalized.md") or \
                 registry.get_text(run_id, "stage-3", "manuscript_full.md")
    cover_letter = registry.get_text(run_id, "stage-4", "cover_letter.md")

    if not journal_fit:
        return _qa_result("Q06", "pass", [], False, summary="No journal selected yet — skipping compliance check", artifacts=[])

    rec = journal_fit.get("recommended_journal", "")

    # Word count check
    if manuscript:
        words = len(manuscript.split())
        if words > 12000:
            findings.append({"severity": "major", "message": f"Manuscript is {words} words — likely exceeds most journal limits"})
        elif words > 8000:
            findings.append({"severity": "minor", "message": f"Manuscript is {words} words — check target journal limit"})

        # Abstract check
        abstract_match = re.search(r'##\s*Abstract\s*\n+(.+?)(?=\n##|\n#|\Z)', manuscript, re.DOTALL)
        if abstract_match:
            abstract_words = len(abstract_match.group(1).split())
            if abstract_words > 350:
                findings.append({"severity": "major", "message": f"Abstract is {abstract_words} words — exceeds typical 250-word limit"})
            elif abstract_words > 250:
                findings.append({"severity": "minor", "message": f"Abstract is {abstract_words} words — close to limit"})
        else:
            findings.append({"severity": "major", "message": "No Abstract section found in manuscript"})

        # Reference count
        refs = len(re.findall(r'\[\d+\]|\[@\w+\]', manuscript))
        if refs > 200:
            findings.append({"severity": "minor", "message": f"Reference count ({refs}) may exceed journal limit"})
        elif refs < 20:
            findings.append({"severity": "major", "message": f"Reference count ({refs}) is unusually low for a review"})

    # Cover letter
    if not cover_letter:
        findings.append({"severity": "major", "message": "Cover letter missing"})

    # Mandatory declarations
    if manuscript:
        for decl in ["Conflict of Interest", "Author Contributions", "Data Availability"]:
            if decl.lower() not in manuscript.lower():
                findings.append({"severity": "major", "message": f"'{decl}' statement missing from manuscript"})

    criticals = sum(1 for f in findings if f["severity"] == "critical")
    majors = sum(1 for f in findings if f["severity"] == "major")
    status = "fail" if criticals > 0 else ("warn" if majors > 2 else "pass")
    blocking = criticals > 0 or majors > 4

    result = _qa_result("Q06", status, findings, blocking,
                        summary=f"Journal compliance for '{rec}': {len(findings)} findings ({majors} major)",
                        artifacts=["journal_fit_report.json", "manuscript"])
    registry.register(run_id, "qa", "qa_journal_compliance.json", result, schema_name="qa_report.schema.json")
    return result


def _qa_result(qa_id, status, findings, blocking, summary="", artifacts=None):
    return {"qa_id": qa_id, "status": status, "checked_artifacts": artifacts or [],
            "findings": findings, "blocking": blocking, "summary": summary,
            "timestamp": datetime.now(timezone.utc).isoformat()}


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="Q06 Journal Compliance Checker")
    p.add_argument("--run-id", required=True); p.add_argument("--output", default=None)
    args = p.parse_args()
    r = run(args.run_id)
    if args.output: Path(args.output).write_text(json.dumps(r, indent=2, ensure_ascii=False), encoding="utf-8")
    else: print(json.dumps(r, indent=2, ensure_ascii=False))
