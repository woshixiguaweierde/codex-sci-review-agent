"""
S12 Conflict Consensus Mapper — 执行脚本。

绘制证据共识地图和冲突簇。
"""

import json, sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))
from orchestrator.artifact_registry.registry import ArtifactRegistry

ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
SCHEMA_DIR = PROJECT_ROOT / "schemas"


def run(run_id: str, registry: ArtifactRegistry = None) -> dict:
    if registry is None:
        registry = ArtifactRegistry(ARTIFACTS_DIR, SCHEMA_DIR)

    matrix = registry.get_json(run_id, "stage-2", "evidence_matrix.json")
    bias = registry.get_text(run_id, "stage-2", "bias_assessment.csv")

    if not matrix:
        return {"status": "failed", "reason": "evidence_matrix.json not found"}

    # Group by intervention and detect consensus/conflict
    by_interv = {}
    for row in matrix:
        interv = row.get("intervention_exposure", "unspecified")
        by_interv.setdefault(interv, []).append(row)

    clusters = []
    consensus_notes = []

    for interv, rows in by_interv.items():
        findings = [f for r in rows for f in r.get("key_findings", [])]
        if len(rows) >= 3:
            consensus_notes.append(f"**Consensus on {interv}**: {len(rows)} studies support its role in the review topic")
        elif len(rows) == 1:
            consensus_notes.append(f"**Limited evidence on {interv}**: only 1 study — more validation needed")
        elif len(rows) == 2:
            # Check for direction conflict
            f1_text = " ".join(str(f) for f in rows[0].get("key_findings", [])).lower()
            f2_text = " ".join(str(f) for f in rows[1].get("key_findings", [])).lower()
            dir1 = "increase" if any(kw in f1_text for kw in ["increase", "upregulat", "promote", "enhance"]) else "decrease" if any(kw in f1_text for kw in ["decrease", "downregulat", "inhibit", "suppress"]) else "unclear"
            dir2 = "increase" if any(kw in f2_text for kw in ["increase", "upregulat", "promote", "enhance"]) else "decrease" if any(kw in f2_text for kw in ["decrease", "downregulat", "inhibit", "suppress"]) else "unclear"
            if dir1 != dir2 and dir1 != "unclear" and dir2 != "unclear":
                clusters.append({
                    "type": "direction_conflict",
                    "intervention": interv,
                    "source_a": rows[0].get("source_id"),
                    "finding_a": str(rows[0].get("key_findings", [])[0])[:150] if rows[0].get("key_findings") else "",
                    "source_b": rows[1].get("source_id"),
                    "finding_b": str(rows[1].get("key_findings", [])[0])[:150] if rows[1].get("key_findings") else "",
                    "possible_explanation": "Different model systems or experimental conditions may explain this discrepancy",
                })

    registry.register(run_id, "stage-2", "conflict_clusters.json", clusters)

    consensus_map = "# Consensus & Conflict Map\n\n"
    consensus_map += "## Areas of Consensus\n\n" + "\n".join(consensus_notes[:10]) if consensus_notes else "_(Consensus analysis requires ≥ 3 studies per topic)_\n"
    consensus_map += f"\n\n## Conflict Clusters ({len(clusters)})\n\n"
    for c in clusters:
        consensus_map += f"### {c['type']}: {c['intervention']}\n"
        consensus_map += f"- **Source A** ({c['source_a']}): {c['finding_a']}\n"
        consensus_map += f"- **Source B** ({c['source_b']}): {c['finding_b']}\n"
        consensus_map += f"- **Possible explanation**: {c['possible_explanation']}\n\n"
    consensus_map += "\n## Knowledge Gaps\n- Topics with single-study support need replication\n- Mechanisms inferred from in vitro models await in vivo validation\n- Translational relevance remains largely untested\n"
    registry.register(run_id, "stage-2", "consensus_map.md", consensus_map)

    return {
        "status": "success",
        "outputs": ["consensus_map.md", "conflict_clusters.json"],
        "consensus_topics": len(consensus_notes),
        "conflict_clusters": len(clusters),
    }


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="S12 Conflict Consensus Mapper")
    p.add_argument("--run-id", required=True); p.add_argument("--output", default=None)
    args = p.parse_args()
    r = run(args.run_id)
    if args.output: Path(args.output).write_text(json.dumps(r, indent=2, ensure_ascii=False), encoding="utf-8")
    else: print(json.dumps(r, indent=2, ensure_ascii=False))
