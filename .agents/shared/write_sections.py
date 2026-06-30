"""
S16–S19 写作链 — 统一执行脚本。

使用 .agents/shared/writing_engine.py 的 SectionWriter 生成各章节草稿。
此脚本同时覆盖 S16 (Intro), S17 (Mechanism), S18 (Clinical), S19 (Discussion)。

用法:
  python3 scripts/write_sections.py --run-id <run_id> --section intro
  python3 scripts/write_sections.py --run-id <run_id> --section all
"""

import json, sys
from pathlib import Path
from datetime import datetime, timezone

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT))

from orchestrator.artifact_registry.registry import ArtifactRegistry
from agents.shared.writing_engine import SectionWriter

ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
SCHEMA_DIR = PROJECT_ROOT / "schemas"


def run(run_id: str, section: str = "all", registry: ArtifactRegistry = None) -> dict:
    if registry is None:
        registry = ArtifactRegistry(ARTIFACTS_DIR, SCHEMA_DIR)

    writer = SectionWriter(run_id, registry)

    # Load dependencies
    matrix = registry.get_json(run_id, "stage-2", "evidence_matrix.json")
    outline = registry.get_json(run_id, "stage-3", "outline_graph.json")
    brief = registry.get_json(run_id, "stage-1", "project_brief.json")
    benchmark = registry.get_text(run_id, "stage-2", "benchmark_notes.md")
    consensus = registry.get_text(run_id, "stage-2", "consensus_map.md")
    conflicts = registry.get_json(run_id, "stage-2", "conflict_clusters.json")
    bias_csv = registry.get_text(run_id, "stage-2", "bias_assessment.csv")
    spine = registry.get_text(run_id, "stage-3", "narrative_spine.md")

    if not matrix or not outline:
        return {"status": "failed", "reason": "evidence_matrix.json and/or outline_graph.json not found"}

    results = {}
    sections_to_write = ["intro", "mechanism", "clinical", "discussion"] if section == "all" else [section]

    for sec in sections_to_write:
        try:
            if sec == "intro":
                prompt = writer.build_introduction_prompt(matrix, benchmark or "", brief or {}, outline)
                draft = _generate_draft_from_prompt(prompt)
                registry.register(run_id, "stage-3", "01_introduction.md", draft)
                results["S16_intro"] = {"status": "success", "words": len(draft.split())}

            elif sec == "mechanism":
                mech_nodes = [n for n in outline.get("nodes", []) if n.get("section_type") in ("mechanism", "theme")]
                drafts = {}
                for i, node in enumerate(mech_nodes[:2], 2):
                    prompt = writer.build_mechanism_section_prompt(node, matrix)
                    draft = _generate_draft_from_prompt(prompt)
                    filename = f"0{i}_{node.get('id', 'mechanisms')}.md"
                    registry.register(run_id, "stage-3", filename, draft)
                    drafts[filename] = draft
                results["S17_mechanism"] = {"status": "success", "sections_written": len(drafts)}

            elif sec == "clinical":
                clin_node = next((n for n in outline.get("nodes", []) if n.get("section_type") == "translation"), None)
                if clin_node:
                    prompt = writer.build_mechanism_section_prompt(clin_node, matrix)
                    draft = _generate_draft_from_prompt(prompt)
                    registry.register(run_id, "stage-3", "04_translation.md", draft)
                    results["S18_clinical"] = {"status": "success", "words": len(draft.split())}
                else:
                    results["S18_clinical"] = {"status": "skipped", "reason": "No translation section in outline"}

            elif sec == "discussion":
                all_drafts = {}
                for f in registry.list_stage(run_id, "stage-3"):
                    if f.suffix == ".md" and f.name.startswith("0"):
                        all_drafts[f.name] = f.read_text(encoding="utf-8")
                prompt = writer.build_discussion_prompt(all_drafts, matrix, conflicts or [], bias_csv or "", benchmark or "")
                draft = _generate_draft_from_prompt(prompt)
                registry.register(run_id, "stage-3", "05_discussion.md", draft)
                results["S19_discussion"] = {"status": "success", "words": len(draft.split())}

        except Exception as e:
            results[sec] = {"status": "failed", "reason": str(e)}

    return {
        "status": "success" if all(r.get("status") == "success" for r in results.values()) else "partial",
        "sections": results,
    }


def _generate_draft_from_prompt(prompt: dict) -> str:
    """从 prompt 生成章节草稿模板。

    实际生产环境中，此函数会调用 LLM API。
    这里生成结构化模板，供 Codex skill instructions 作为写作起点。
    """
    section_label = prompt.get("section", "Section").replace("_", " ").title()
    objective = prompt.get("objective", "")
    must_answer = prompt.get("must_answer", [])
    guidance = prompt.get("writing_guidance", [])
    evidence_bundle = prompt.get("evidence_bundle", [])[:10]

    lines = [f"## {section_label}", ""]
    lines.append(f"<!-- Objective: {objective} -->")
    lines.append(f"<!-- Estimated words: {prompt.get('estimated_words', 'N/A')} -->")
    lines.append("")

    # Writing guidance as hidden comments
    if guidance:
        lines.append("<!-- Writing Guidance:")
        for g in guidance[:5]:
            lines.append(f"  {g}")
        lines.append("-->")
        lines.append("")

    # Must-answer checklist
    if must_answer:
        lines.append("<!-- Must Answer:")
        for q in must_answer[:5]:
            lines.append(f"  - [ ] {q}")
        lines.append("-->")
        lines.append("")

    # Template body
    lines.append(f"[Begin writing here. This section should {objective.lower()}]")
    lines.append("")
    lines.append(f"<!-- Estimated length: {prompt.get('estimated_words', 'N/A')} words -->")
    lines.append("")

    # Evidence hints
    if evidence_bundle:
        lines.append("<!-- Key evidence to integrate:")
        for ev in evidence_bundle[:5]:
            src = ev.get("source_id", "")
            findings = "; ".join(str(f) for f in ev.get("key_findings", [])[:1])
            lines.append(f"  - {src}: {findings[:150]}")
        lines.append("-->")

    return "\n".join(lines)


# ---- CLI ----
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="S16-S19 Writing Chain")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--section", default="all", choices=["intro", "mechanism", "clinical", "discussion", "all"])
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    result = run(args.run_id, args.section)
    if args.output:
        Path(args.output).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))
