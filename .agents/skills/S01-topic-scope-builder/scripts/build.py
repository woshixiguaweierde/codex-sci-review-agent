"""
S01 Topic Scope Builder — 执行脚本。

将用户研究方向压缩为可检索、可综述的问题空间。
输出: project_brief.json + scope_map.md
"""

import json
import sys
from pathlib import Path
from datetime import datetime, timezone

# Add project root to path for shared utilities
PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))

from orchestrator.artifact_registry.registry import ArtifactRegistry


SCHEMA_DIR = PROJECT_ROOT / "schemas"
ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"


def build(run_id: str, user_input: dict, registry: ArtifactRegistry = None) -> dict:
    """
    执行 Topic Scope Builder。

    user_input 必须包含:
      - research_direction: str
      - constraints: dict (可选: date_range, language, article_types, target_audience)

    返回: {"status": "success"|"failed", "outputs": [...], "project_brief": {...}}
    """
    if registry is None:
        registry = ArtifactRegistry(ARTIFACTS_DIR, SCHEMA_DIR)

    direction = user_input.get("research_direction", "")
    constraints = user_input.get("constraints", {})

    if not direction or len(direction.strip()) < 10:
        return {"status": "failed", "reason": "research_direction too short — need at least 10 chars"}

    # --- Step 1: Parse direction into PICO elements ---
    pico = _parse_pico(direction)
    # Relaxed check: need at least 1 population OR 1 intervention (not both)
    total_elements = len(pico.get("population", [])) + len(pico.get("intervention", []))
    if total_elements < 1:
        return {"status": "failed", "reason": "Cannot extract enough PICO elements from input"}

    # --- Step 2: Classify review type ---
    review_type = _classify_review_type(direction, pico)

    # --- Step 3: Build scope boundaries ---
    scope_in, scope_out, boundary = _build_scope(pico, direction)

    # --- Step 4: Formulate primary question ---
    primary_q = _formulate_question(pico, review_type)

    # --- Step 5: Assemble project_brief.json ---
    project_brief = {
        "project_id": _generate_project_id(direction),
        "title_working": _generate_working_title(pico, review_type),
        "research_direction": direction,
        "review_type": review_type,
        "primary_question": primary_q,
        "secondary_questions": _generate_secondary_questions(pico, primary_q),
        "scope_in": scope_in,
        "scope_out": scope_out,
        "target_audience": constraints.get("target_audience", "Domain researchers and clinician-scientists"),
        "databases": constraints.get("databases", ["PubMed", "Web of Science", "Scopus", "Embase"]),
        "language_policy": constraints.get("language", "English only"),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }

    # --- Step 6: Validate & register ---
    registry.register(run_id, "stage-1", "project_brief.json", project_brief, schema_name="project_brief.schema.json")

    scope_map = _generate_scope_map(scope_in, scope_out, boundary, primary_q, review_type)
    registry.register(run_id, "stage-1", "scope_map.md", scope_map)

    return {
        "status": "success",
        "outputs": ["project_brief.json", "scope_map.md"],
        "project_brief": project_brief,
    }


def _parse_pico(direction: str) -> dict:
    """PICO extraction supporting ophthalmology/surgical domains + Chinese keywords."""
    direction_lower = direction.lower()
    return {
        "population": _extract_terms_multi(direction, [
            ["干眼", "dry eye"], ["术后干眼", "postoperative dry eye", "post-operative dry eye", "postsurgical dry eye"],
            ["患者", "patient"], ["角膜", "cornea", "corneal"],
            ["角膜上皮", "corneal epithelial", "corneal epithelium"],
            ["人", "human"], ["模型", "model"], ["小鼠", "mouse"], ["大鼠", "rat"],
            ["细胞", "cell"], ["上皮细胞", "epithelial cell"], ["杯状细胞", "goblet cell"],
            ["神经", "nerve", "neuron", "neural"], ["睑板腺", "meibomian gland"],
        ]),
        "intervention": _extract_terms_multi(direction, [
            ["手术", "surgery", "surgical"], ["LASIK"], ["SMILE"], ["PRK"],
            ["屈光手术", "refractive surgery"], ["白内障", "cataract", "phacoemulsification", "超声乳化"],
            ["角膜移植", "keratoplasty", "corneal transplant", "DSAEK", "DMEK", "PKP"],
            ["治疗", "treatment", "therapy", "therapeutic"],
            ["环孢素", "cyclosporine"], ["他克莫司", "tacrolimus"],
            ["自体血清", "autologous serum"], ["神经生长因子", "NGF", "nerve growth factor"],
            ["抗炎", "anti-inflammatory"], ["修复", "repair", "healing", "restoration"],
            ["紧密连接", "tight junction", "claudin", "occludin"],
            ["炎症", "inflammation", "inflammatory"], ["氧化应激", "oxidative stress"],
            ["屏障", "barrier"], ["黏蛋白", "mucin", "MUC"],
        ]),
        "comparator": _extract_terms_multi(direction, [
            ["对比", "versus", "vs", "compared to"], ["对照", "control"],
            ["正常", "normal", "healthy"], ["基线", "baseline"],
            ["术前", "preoperative", "pre-op"], ["术后", "postoperative", "post-op"],
        ]),
        "outcomes": _extract_terms_multi(direction, [
            ["机制", "mechanism"], ["作用", "role", "effect", "function"],
            ["屏障功能", "barrier function", "barrier integrity"],
            ["发病", "pathogenesis", "pathophysiology"],
            ["干眼", "dry eye", "DED"], ["泪膜", "tear film"],
            ["渗透压", "osmolarity"], ["染色", "staining"],
            ["神经密度", "nerve density"], ["知觉", "sensitivity"],
            ["转化", "translation", "clinical", "临床"],
            ["生物标志物", "biomarker", "marker"],
        ]),
    }


def _extract_terms_multi(text: str, keyword_groups: list[list[str]]) -> list[str]:
    """Extract terms from multiple keyword groups, keeping the first match per group."""
    text_lower = text.lower()
    matched = []
    for group in keyword_groups:
        for kw in group:
            if kw.lower() in text_lower:
                matched.append(group[0])  # use canonical first term
                break
    return matched


def _extract_terms(text: str, keywords: list[str]) -> list[str]:
    """Legacy single-keyword extractor for backward compat."""
    text_lower = text.lower()
    return [kw for kw in keywords if kw.lower() in text_lower]


def _classify_review_type(direction: str, pico: dict) -> str:
    has_comparator = bool(pico.get("comparator"))
    has_outcomes = bool(pico.get("outcomes"))
    direction_lower = direction.lower()

    if "systematic" in direction_lower or "meta-analysis" in direction_lower:
        return "systematic"
    if "scoping" in direction_lower:
        return "scoping"
    if "umbrella" in direction_lower:
        return "umbrella"
    if has_comparator and has_outcomes:
        return "systematic"
    if pico.get("intervention") and pico.get("outcomes"):
        return "narrative"
    return "narrative"


def _build_scope(pico: dict, direction: str) -> tuple[list[str], list[str], list[str]]:
    """Build scope_in, scope_out, boundary lists."""
    scope_in = []
    for key in ["population", "intervention", "outcomes"]:
        scope_in.extend(pico.get(key, []))

    # dedup preserving order
    seen = set()
    scope_in = [x for x in scope_in if not (x in seen or seen.add(x))]

    scope_out = _infer_exclusions(direction)
    boundary = _infer_boundary(scope_in, direction)
    return scope_in, scope_out, boundary


def _infer_exclusions(direction: str) -> list[str]:
    """Infer common exclusion domains."""
    exclusions = []
    dl = direction.lower()
    if "cancer" not in dl and "tumor" not in dl and "oncology" not in dl:
        exclusions.append("cancer/oncology (unless directly relevant)")
    if "plant" not in dl and "botanical" not in dl:
        exclusions.append("plant biology")
    return exclusions


def _infer_boundary(scope_in: list[str], direction: str) -> list[str]:
    """Identify boundary topics."""
    return [f"Note: topics adjacent to '{scope_in[0]}' but outside core scope — to be decided at screening"]


def _formulate_question(pico: dict, review_type: str) -> str:
    pop = ", ".join(pico.get("population", ["[population]"]))
    interv = ", ".join(pico.get("intervention", ["[intervention/exposure]"]))
    comp = ", ".join(pico.get("comparator", ["[comparator]"]))
    outc = ", ".join(pico.get("outcomes", ["[outcomes]"]))
    return f"How do {interv} regulate {pop} and contribute to {outc}?"


def _generate_secondary_questions(pico: dict, primary_q: str) -> list[str]:
    return [
        f"What are the key methodological approaches used to study {', '.join(pico.get('intervention', ['this']))}?",
        f"What are the major knowledge gaps and controversies in this field?",
        f"What are the translational implications of current findings?",
    ]


def _generate_project_id(direction: str) -> str:
    import re
    # extract key acronyms/terms
    words = re.findall(r'[A-Za-z0-9]+', direction)
    key_terms = [w for w in words if len(w) > 2 and w.isalpha()][:4]
    date_str = datetime.now(timezone.utc).strftime("%Y%m%d")
    return "-".join(key_terms).upper() + "-" + date_str


def _generate_working_title(pico: dict, review_type: str) -> str:
    interv = ", ".join([t for t in pico.get("intervention", []) if t][:2])
    pop = ", ".join([t for t in pico.get("population", []) if t][:2])
    outc = ", ".join([t for t in pico.get("outcomes", []) if t][:2])
    rt = review_type.capitalize() + " Review"
    parts = []
    if interv:
        parts.append(interv)
    if pop:
        parts.append(f"in {pop}")
    if outc:
        parts.append(f": {outc}")
    if not parts:
        return f"Narrative Review"
    return " ".join(parts) if not outc else " ".join(parts[:2]) + f": {outc}"


def _generate_scope_map(scope_in: list[str], scope_out: list[str], boundary: list[str],
                         primary_q: str, review_type: str) -> str:
    lines = [
        f"# Scope Map",
        f"",
        f"## Review Type",
        f"{review_type}",
        f"",
        f"## Primary Question",
        f"{primary_q}",
        f"",
        f"## Core (Must Include)",
    ]
    for item in scope_in:
        lines.append(f"- {item}")
    lines.extend(["", "## Boundary (Include if Relevant)", ""])
    for item in boundary:
        lines.append(f"- {item}")
    lines.extend(["", "## Out (Exclude)", ""])
    for item in scope_out:
        lines.append(f"- {item}")
    lines.extend(["", "## Ambiguity Notes",
                  "Review scope boundaries at screening stage; borderline cases require explicit decision log entries."])
    return "\n".join(lines)


# ---- CLI entry ----
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="S01 Topic Scope Builder")
    parser.add_argument("--run-id", required=True, help="Run ID")
    parser.add_argument("--direction", required=True, help="Research direction (natural language)")
    parser.add_argument("--output", default=None, help="Output JSON path for result")
    args = parser.parse_args()

    user_input = {"research_direction": args.direction, "constraints": {}}
    result = build(args.run_id, user_input)

    if args.output:
        Path(args.output).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))
