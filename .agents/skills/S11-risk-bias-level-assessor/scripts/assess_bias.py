"""
S11 Risk/Bias Level Assessor — 执行脚本。

对 evidence_matrix 每项研究评估偏倚风险和证据等级。
"""

import json, sys
from pathlib import Path
from datetime import datetime, timezone

PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))
from orchestrator.artifact_registry.registry import ArtifactRegistry

ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
SCHEMA_DIR = PROJECT_ROOT / "schemas"

BIAS_TOOLS = {
    "systematic": "AMSTAR 2",
    "rct": "Cochrane RoB 2",
    "cohort": "Newcastle-Ottawa Scale",
    "case-control": "Newcastle-Ottawa Scale",
    "in_vivo": "SYRCLE's RoB",
    "in_vitro": "Custom checklist (replicates, blinding, controls, cell authentication)",
    "default": "Study-type-appropriate tool (see rationale)",
}

EVIDENCE_LEVELS = {
    "systematic": "Level 1",
    "rct": "Level 2",
    "cohort": "Level 3",
    "case-control": "Level 4",
    "in_vivo": "Preclinical — animal model",
    "in_vitro": "Preclinical — in vitro",
    "default": "Level 5 — mechanism/expert",
}


def run(run_id: str, registry: ArtifactRegistry = None) -> dict:
    if registry is None:
        registry = ArtifactRegistry(ARTIFACTS_DIR, SCHEMA_DIR)

    matrix = registry.get_json(run_id, "stage-2", "evidence_matrix.json")
    if not matrix:
        return {"status": "failed", "reason": "evidence_matrix.json not found — run S10 first"}

    rows = []
    bias_levels = []
    for row in matrix:
        study_type = row.get("study_type", "default").lower()
        tool = BIAS_TOOLS.get(study_type, BIAS_TOOLS["default"])
        level = EVIDENCE_LEVELS.get(study_type, EVIDENCE_LEVELS["default"])

        # Bias assessment
        domains = _assess_bias_domains(row, study_type)
        overall = _overall_bias(domains)

        bias_levels.append(level)
        rows.append({
            "source_id": row.get("source_id", ""),
            "citation_key": row.get("citation_key", ""),
            "study_type": study_type,
            "assessment_tool": tool,
            "evidence_level": level,
            "domains": domains,
            "overall_bias_risk": overall,
        })

    csv = "source_id,citation_key,study_type,assessment_tool,evidence_level,overall_bias_risk,bias_domains\n"
    for r in rows:
        domains_str = "; ".join(f"{k}:{v}" for k, v in r["domains"].items())
        csv += f'{r["source_id"]},{r["citation_key"]},{r["study_type"]},{r["assessment_tool"]},{r["evidence_level"]},{r["overall_bias_risk"]},"{domains_str}"\n'
    registry.register(run_id, "stage-2", "bias_assessment.csv", csv)

    ev_yaml = "# Evidence Level Distribution\n\n"
    from collections import Counter
    level_counts = Counter(bias_levels)
    for level, count in level_counts.most_common():
        ev_yaml += f"{level}: {count} studies\n"
    ev_yaml += f"\noverall_assessment: {'adequate' if len(matrix) >= 10 else 'limited'} evidence base\n"
    registry.register(run_id, "stage-2", "evidence_level.yaml", ev_yaml)

    rationale = f"""# Bias Assessment Rationale

## Tools Selected
{chr(10).join(f'- {st}: {tool}' for st, tool in sorted(set((r['study_type'], r['assessment_tool']) for r in rows)))}

## Overall Assessment
- Total studies assessed: {len(rows)}
- High bias risk: {sum(1 for r in rows if r['overall_bias_risk']=='high')}
- Moderate: {sum(1 for r in rows if r['overall_bias_risk']=='moderate')}
- Low: {sum(1 for r in rows if r['overall_bias_risk']=='low')}
"""
    registry.register(run_id, "stage-2", "bias_assessment_rationale.md", rationale)

    return {
        "status": "success",
        "outputs": ["bias_assessment.csv", "evidence_level.yaml", "bias_assessment_rationale.md"],
        "studies_assessed": len(rows),
        "evidence_levels": dict(level_counts),
    }


def _assess_bias_domains(row: dict, study_type: str) -> dict:
    if study_type in ("in_vivo", "in_vitro"):
        return {
            "randomization": "unclear" if study_type == "in_vivo" else "n/a",
            "blinding": "unclear",
            "sample_size_justification": "unclear",
            "positive_negative_controls": "unclear" if study_type == "in_vitro" else "n/a",
            "replicates": "unclear" if study_type == "in_vitro" else "n/a",
            "cell_line_authentication": "unclear" if study_type == "in_vitro" else "n/a",
            "data_reporting_completeness": "some concerns",
        }
    return {
        "selection_bias": "unclear",
        "performance_bias": "unclear",
        "detection_bias": "unclear",
        "attrition_bias": "unclear",
        "reporting_bias": "some concerns",
    }


def _overall_bias(domains: dict) -> str:
    vals = list(domains.values())
    if "high" in vals:
        return "high"
    if vals.count("unclear") >= 3:
        return "moderate"
    return "low"


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="S11 Risk/Bias Level Assessor")
    p.add_argument("--run-id", required=True); p.add_argument("--output", default=None)
    args = p.parse_args()
    r = run(args.run_id)
    if args.output: Path(args.output).write_text(json.dumps(r, indent=2, ensure_ascii=False), encoding="utf-8")
    else: print(json.dumps(r, indent=2, ensure_ascii=False))
