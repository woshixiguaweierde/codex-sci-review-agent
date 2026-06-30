"""
S14 Outline Architect — 执行脚本。

将叙事主线转化为可写作的章节树。
输出: outline_graph.json + outline.md
"""

import json
import sys
from pathlib import Path
from typing import Optional
from datetime import datetime, timezone


PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))

from orchestrator.artifact_registry.registry import ArtifactRegistry

ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
SCHEMA_DIR = PROJECT_ROOT / "schemas"


# Standard review section templates by review type
SECTION_TEMPLATES = {
    "narrative": [
        {"id": "sec_intro", "label": "Introduction", "section_type": "introduction",
         "objective": "Establish the importance of the field, identify knowledge gaps, and state the review's scope and objectives.",
         "must_answer": [
             "Why is this field important?",
             "What is the current state of knowledge?",
             "What specific gap does this review address?",
             "How is the review organized?",
         ],
         "estimated_word_count": 800},
        {"id": "sec_background", "label": "Background and Key Concepts", "section_type": "background",
         "objective": "Provide essential background knowledge needed to understand the core mechanisms discussed later.",
         "must_answer": [
             "What are the key molecular/cellular players?",
             "What experimental models are commonly used?",
             "What are the major open questions?",
         ],
         "estimated_word_count": 1000},
        {"id": "sec_mechanism_1", "label": "Mechanisms of [Topic A]", "section_type": "mechanism",
         "objective": "Synthesize evidence on the first major mechanism/pathway.",
         "must_answer": [
             "What is the core mechanism?",
             "What evidence supports it?",
             "What are the key controversies?",
         ],
         "estimated_word_count": 1500},
        {"id": "sec_mechanism_2", "label": "Mechanisms of [Topic B]", "section_type": "mechanism",
         "objective": "Synthesize evidence on the second major mechanism/pathway.",
         "must_answer": [
             "How does this mechanism interact with the first?",
             "What models support these findings?",
             "What are the translational implications?",
         ],
         "estimated_word_count": 1500},
        {"id": "sec_integration", "label": "Integrative Model and Cross-talk", "section_type": "theme",
         "objective": "Propose an integrated working model combining the discussed mechanisms.",
         "must_answer": [
             "How do the mechanisms interact?",
             "What is the proposed integrative model?",
             "What evidence supports and challenges the model?",
         ],
         "estimated_word_count": 1200},
        {"id": "sec_clinical", "label": "Clinical and Translational Implications", "section_type": "translation",
         "objective": "Bridge basic mechanisms to clinical relevance.",
         "must_answer": [
             "What are the diagnostic/therapeutic opportunities?",
             "What clinical evidence exists?",
             "What are the key barriers to translation?",
         ],
         "estimated_word_count": 1000},
        {"id": "sec_discussion", "label": "Discussion", "section_type": "discussion",
         "objective": "Synthesize key insights, compare with existing reviews, and discuss broader implications.",
         "must_answer": [
             "What are the 3-5 core insights from this review?",
             "How do they compare with existing reviews?",
             "What is the proposed working model?",
         ],
         "estimated_word_count": 800},
        {"id": "sec_limitations", "label": "Limitations and Future Directions", "section_type": "limitations",
         "objective": "Honestly discuss the limitations of current evidence and outline specific future research directions.",
         "must_answer": [
             "What are the limitations of the evidence reviewed?",
             "What are the limitations of this review?",
             "What specific experiments/studies are needed next?",
         ],
         "estimated_word_count": 700},
        {"id": "sec_conclusion", "label": "Conclusion", "section_type": "conclusion",
         "objective": "Provide a concise, forward-looking conclusion.",
         "must_answer": [
             "What is the single most important message?",
             "What is the outlook for the field?",
         ],
         "estimated_word_count": 300},
    ],
    "systematic": [
        {"id": "sec_intro", "label": "Introduction", "section_type": "introduction",
         "objective": "State rationale, objectives, and research question in PICO format.",
         "must_answer": ["What is the rationale?", "What is the PICO question?", "Why is a systematic review needed?"],
         "estimated_word_count": 800},
        {"id": "sec_methods", "label": "Methods", "section_type": "methods",
         "objective": "Describe search strategy, selection criteria, data extraction, and quality assessment.",
         "must_answer": ["What databases/searches?", "What inclusion/exclusion criteria?", "How was quality assessed?"],
         "estimated_word_count": 1200},
        {"id": "sec_results", "label": "Results", "section_type": "theme",
         "objective": "Present study selection results (PRISMA), study characteristics, and primary findings.",
         "must_answer": ["How many studies included?", "What are their characteristics?", "What are the main findings?"],
         "estimated_word_count": 2000},
        {"id": "sec_discussion", "label": "Discussion", "section_type": "discussion",
         "objective": "Interpret findings, compare with literature, discuss limitations and implications.",
         "must_answer": ["What do findings mean?", "How do they compare?", "What are limitations?"],
         "estimated_word_count": 1200},
        {"id": "sec_conclusion", "label": "Conclusion", "section_type": "conclusion",
         "objective": "Summarize key findings and implications for practice/research.",
         "must_answer": ["What is the take-home message?", "What are the implications?"],
         "estimated_word_count": 400},
    ],
}


def run(run_id: str, registry: ArtifactRegistry = None) -> dict:
    """
    生成章节大纲。

    输入: narrative_spine.md, thesis_map.json, project_brief.json
    输出: outline_graph.json, outline.md
    """
    if registry is None:
        registry = ArtifactRegistry(ARTIFACTS_DIR, SCHEMA_DIR)

    # --- 1. 加载上游产物 ---
    brief = registry.get_json(run_id, "stage-1", "project_brief.json")
    spine = registry.get_text(run_id, "stage-3", "narrative_spine.md")
    thesis = registry.get_json(run_id, "stage-3", "thesis_map.json")

    if not brief:
        return {"status": "failed", "reason": "project_brief.json 不存在"}

    review_type = brief.get("review_type", "narrative")
    template = SECTION_TEMPLATES.get(review_type, SECTION_TEMPLATES["narrative"])

    # --- 2. 生成章节节点 ---
    nodes = []
    for i, tpl in enumerate(template):
        # Fill dynamic fields
        label = tpl["label"].replace("[Topic A]", "Core Pathway 1").replace("[Topic B]", "Core Pathway 2")
        primary_q = brief.get("primary_question", "")
        objective = tpl["objective"]

        node = {
            "id": tpl["id"],
            "label": label,
            "section_type": tpl["section_type"],
            "objective": objective,
            "must_answer": tpl["must_answer"],
            "estimated_word_count": tpl["estimated_word_count"],
            "key_references": [],
                       }

        # Link thesis points to appropriate sections
        if thesis:
            for tp in thesis.get("thesis_points", []):
                stage = tp.get("stage", "")
                if _stage_matches_section(stage, tpl["section_type"]):
                    node["key_references"].extend(tp.get("supporting_sources", [])[:3])

        node["key_references"] = list(set(node["key_references"]))[:5]
        nodes.append(node)

    # --- 3. 生成边 ---
    edges = []
    for i in range(len(nodes) - 1):
        edges.append({
            "from": nodes[i]["id"],
            "to": nodes[i+1]["id"],
            "relation": "precedes",
        })
    # Add cross-connections
    if len(nodes) >= 4:
        edges.append({"from": "sec_background", "to": "sec_mechanism_1", "relation": "supports"})
        edges.append({"from": "sec_background", "to": "sec_mechanism_2", "relation": "supports"})
    if len(nodes) >= 5:
        edges.append({"from": "sec_mechanism_1", "to": "sec_integration", "relation": "supports"})
        edges.append({"from": "sec_mechanism_2", "to": "sec_integration", "relation": "supports"})

    # --- 4. 组装 outline_graph.json ---
    title = brief.get("title_working", "Review Manuscript")
    outline_graph = {
        "title": title,
        "nodes": nodes,
        "edges": edges,
    }
    registry.register(run_id, "stage-3", "outline_graph.json", outline_graph,
                      schema_name="outline_graph.schema.json")

    # --- 5. 生成 outline.md ---
    outline_md = _render_outline_md(title, nodes, edges, review_type)
    registry.register(run_id, "stage-3", "outline.md", outline_md)

    total_words = sum(n.get("estimated_word_count", 0) for n in nodes)

    return {
        "status": "success",
        "outputs": ["outline_graph.json", "outline.md"],
        "section_count": len(nodes),
        "total_estimated_words": total_words,
        "review_type": review_type,
        "warnings": _check_outline_warnings(nodes, total_words),
    }


def _stage_matches_section(stage_name: str, section_type: str) -> bool:
    """Match thesis stage names to section types."""
    mapping = {
        "分子": "mechanism", "细胞": "mechanism", "机制": "mechanism",
        "组织": "mechanism", "疾病": "mechanism",
        "早期": "introduction", "背景": "background", "背景": "introduction",
        "当前": "discussion", "整合": "theme",
        "临床": "translation", "转化": "translation",
        "未来": "limitations",
    }
    for key, stype in mapping.items():
        if key in stage_name and section_type == stype:
            return True
    return False


def _render_outline_md(title: str, nodes: list[dict], edges: list[dict], review_type: str) -> str:
    lines = [
        f"# Outline: {title}",
        f"",
        f"**Review Type**: {review_type}",
        f"**Total Sections**: {len(nodes)}",
        f"**Total Estimated Words**: {sum(n.get('estimated_word_count', 0) for n in nodes):,}",
        f"",
        "---",
        "",
    ]
    for node in nodes:
        lines.append(f"## {node['label']}")
        lines.append(f"**Objective**: {node['objective']}")
        lines.append("")
        lines.append("### Must Answer")
        for q in node.get("must_answer", []):
            lines.append(f"- [ ] {q}")
        lines.append("")
        lines.append(f"**Estimated words**: {node.get('estimated_word_count', 'N/A')}")
        lines.append(f"**Key references**: {', '.join(node.get('key_references', [])[:3]) or 'TBD'}")
        lines.append("")
        lines.append("---")
        lines.append("")
    return "\n".join(lines)


def _check_outline_warnings(nodes: list[dict], total_words: int) -> list[str]:
    warnings = []
    if total_words < 4000:
        warnings.append(f"WARNING: Total estimated {total_words} words — review may be too short")
    if total_words > 15000:
        warnings.append(f"WARNING: Total estimated {total_words} words — consider trimming scope")
    words_per_section = [n.get("estimated_word_count", 0) for n in nodes]
    if words_per_section:
        max_s = max(words_per_section)
        min_s = min(words_per_section)
        if max_s > min_s * 5:
            warnings.append("WARNING: Large section size imbalance detected")
    return warnings


# ---- CLI ----
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="S14 Outline Architect")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    result = run(args.run_id)
    if args.output:
        Path(args.output).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))
