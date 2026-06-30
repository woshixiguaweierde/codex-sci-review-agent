"""
S15 Figure/Table Planner — 执行脚本。

规划综述图表系统与视觉论证路径。
"""

import json, sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))
from orchestrator.artifact_registry.registry import ArtifactRegistry

ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
SCHEMA_DIR = PROJECT_ROOT / "schemas"

FIGURE_TYPES = {
    "introduction": [{"type": "infographic", "purpose": "Overview of the review scope and key questions"}],
    "background": [{"type": "mechanism_diagram", "purpose": "Schematic of key molecular players and experimental models"}],
    "mechanism": [{"type": "mechanism_diagram", "purpose": "Detailed pathway map"}, {"type": "bar_plot", "purpose": "Quantitative summary of key findings"}],
    "theme": [{"type": "network_graph", "purpose": "Interaction network of key molecules"}, {"type": "heatmap", "purpose": "Cross-study comparison matrix"}],
    "translation": [{"type": "flow_chart", "purpose": "Translational pipeline from mechanism to therapy"}, {"type": "table", "purpose": "Clinical trial / translational evidence summary"}],
    "discussion": [{"type": "mechanism_diagram", "purpose": "Integrative working model"}],
    "limitations": [{"type": "table", "purpose": "Summary of evidence gaps and future directions"}],
    "conclusion": [{"type": "infographic", "purpose": "Graphical abstract / key takeaways"}],
}


def run(run_id: str, registry: ArtifactRegistry = None) -> dict:
    if registry is None:
        registry = ArtifactRegistry(ARTIFACTS_DIR, SCHEMA_DIR)

    outline = registry.get_json(run_id, "stage-3", "outline_graph.json")
    matrix = registry.get_json(run_id, "stage-2", "evidence_matrix.json")

    if not outline:
        return {"status": "failed", "reason": "outline_graph.json not found — run S14 first"}

    plan_rows = []
    visual_claims = []
    fig_num = 0
    tbl_num = 0

    for node in outline.get("nodes", []):
        stype = node.get("section_type", "mechanism")
        templates = FIGURE_TYPES.get(stype, [{"type": "mechanism_diagram", "purpose": "Supporting illustration"}])

        for tmpl in templates[:1]:  # 1 visual per section, more for mechanism
            if tmpl["type"] == "table":
                tbl_num += 1
                vid = f"Table{tbl_num}"
            else:
                fig_num += 1
                vid = f"Figure{fig_num}"

            row = {
                "figure_id": vid,
                "figure_type": tmpl["type"],
                "title": f"{vid}: {tmpl['purpose']} — {node.get('label', 'Section')}",
                "section_belonging": node.get("id", ""),
                "claim_supported": node.get("objective", "")[:150],
                "data_sources": node.get("key_references", ["TBD"])[:3],
            }
            plan_rows.append(row)
            visual_claims.append({"visual_id": vid, "claim": node.get("objective", ""), "source_ids": row["data_sources"]})

    # CSV
    csv = "figure_id,figure_type,title,section_belonging,claim_supported,data_sources\n"
    for r in plan_rows:
        csv += f'{r["figure_id"]},{r["figure_type"]},"{r["title"]}","{r["section_belonging"]}","{r["claim_supported"]}","{";".join(r["data_sources"])}"\n'
    registry.register(run_id, "stage-3", "figure_table_plan.xlsx", csv)  # .xlsx name but CSV content

    registry.register(run_id, "stage-3", "visual_claim_map.json", visual_claims)

    desc_dir = Path(registry.root) / f"run-{run_id}" / "stage-3" / "figure_descriptions"
    desc_dir.mkdir(parents=True, exist_ok=True)
    for r in plan_rows:
        desc = f"# {r['title']}\n\n**Type**: {r['figure_type']}\n**Section**: {r['section_belonging']}\n**Data sources**: {', '.join(r['data_sources'])}\n\n## Creation Notes\n- [ ] Draft this figure based on evidence_matrix data\n- [ ] Ensure all data points have source annotations\n- [ ] Use consistent color scheme throughout\n"
        (desc_dir / f"{r['figure_id']}.md").write_text(desc, encoding="utf-8")

    return {
        "status": "success",
        "outputs": ["figure_table_plan.xlsx", "visual_claim_map.json", f"figure_descriptions/ (n={len(plan_rows)})"],
        "figures_planned": fig_num,
        "tables_planned": tbl_num,
        "total_visuals": len(plan_rows),
    }


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="S15 Figure/Table Planner")
    p.add_argument("--run-id", required=True); p.add_argument("--output", default=None)
    args = p.parse_args()
    r = run(args.run_id)
    if args.output: Path(args.output).write_text(json.dumps(r, indent=2, ensure_ascii=False), encoding="utf-8")
    else: print(json.dumps(r, indent=2, ensure_ascii=False))
