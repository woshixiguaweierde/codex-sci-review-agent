"""
S21 Journal Matcher — 执行脚本。

基于手稿特征匹配目标期刊，输出多维 fit 评分报告。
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


# Pre-curated journal database (expandable)
JOURNAL_DB = [
    # Nature family
    {"name": "Nature Reviews Cardiology", "issn": "1759-5002", "publisher": "Nature Portfolio",
     "scope": "Cardiovascular biology, disease mechanisms, clinical cardiology",
     "accepts_unsolicited_review": True, "review_type": "Review, Perspective",
     "abstract_structured": False, "word_limit": 8000, "ref_style": "Vancouver-numbered",
     "tier": 1, "impact_factor": 49.0},
    {"name": "Nature Reviews Molecular Cell Biology", "issn": "1471-0072", "publisher": "Nature Portfolio",
     "scope": "Molecular and cellular biology, mechanism-focused",
     "accepts_unsolicited_review": True, "review_type": "Review, Perspective",
     "abstract_structured": False, "word_limit": 8000, "ref_style": "Vancouver-numbered",
     "tier": 1, "impact_factor": 113.0},
    {"name": "Nature Communications", "issn": "2041-1723", "publisher": "Nature Portfolio",
     "scope": "All fields of science, broad scope",
     "accepts_unsolicited_review": True, "review_type": "Review, Article",
     "abstract_structured": False, "word_limit": 5000, "ref_style": "Vancouver-numbered",
     "tier": 1, "impact_factor": 16.0},

    # Cell family
    {"name": "Trends in Molecular Medicine", "issn": "1471-4914", "publisher": "Cell Press",
     "scope": "Molecular medicine, disease mechanisms, therapeutics",
     "accepts_unsolicited_review": False, "review_type": "Review, Opinion — mostly invited",
     "abstract_structured": False, "word_limit": 4000, "ref_style": "Vancouver-numbered",
     "tier": 1, "impact_factor": 13.0},
    {"name": "Cell Metabolism", "issn": "1550-4131", "publisher": "Cell Press",
     "scope": "Metabolism, cardiovascular, diabetes",
     "accepts_unsolicited_review": True, "review_type": "Review, Article",
     "abstract_structured": False, "word_limit": 7000, "ref_style": "Vancouver-numbered",
     "tier": 1, "impact_factor": 29.0},

    # Science family
    {"name": "Science Translational Medicine", "issn": "1946-6234", "publisher": "AAAS",
     "scope": "Translational research, bench-to-bedside",
     "accepts_unsolicited_review": True, "review_type": "Review, Research Article",
     "abstract_structured": True, "word_limit": 4000, "ref_style": "Vancouver-numbered",
     "tier": 1, "impact_factor": 17.0},

    # Circulation family
    {"name": "Circulation Research", "issn": "0009-7330", "publisher": "AHA",
     "scope": "Cardiovascular basic and translational research",
     "accepts_unsolicited_review": True, "review_type": "Review, Compendium Review",
     "abstract_structured": False, "word_limit": 10000, "ref_style": "Vancouver-numbered",
     "tier": 1, "impact_factor": 20.0},
    {"name": "Circulation", "issn": "0009-7322", "publisher": "AHA",
     "scope": "Clinical and basic cardiovascular research",
     "accepts_unsolicited_review": True, "review_type": "Review, Original Article",
     "abstract_structured": True, "word_limit": 6000, "ref_style": "Vancouver-numbered",
     "tier": 1, "impact_factor": 37.0},
    {"name": "Arteriosclerosis, Thrombosis, and Vascular Biology", "issn": "1079-5642", "publisher": "AHA",
     "scope": "Vascular biology, atherosclerosis, thrombosis",
     "accepts_unsolicited_review": True, "review_type": "Review, Brief Review",
     "abstract_structured": False, "word_limit": 6000, "ref_style": "Vancouver-numbered",
     "tier": 1, "impact_factor": 10.0},

    # Other cardiovascular
    {"name": "Cardiovascular Research", "issn": "0008-6363", "publisher": "Oxford / ESC",
     "scope": "Cardiovascular biology, translational",
     "accepts_unsolicited_review": True, "review_type": "Review, Original Article",
     "abstract_structured": True, "word_limit": 8000, "ref_style": "Vancouver-numbered",
     "tier": 2, "impact_factor": 10.8},
    {"name": "Journal of Molecular and Cellular Cardiology", "issn": "0022-2828", "publisher": "Elsevier",
     "scope": "Cardiac and vascular cell biology",
     "accepts_unsolicited_review": True, "review_type": "Review, Original Article",
     "abstract_structured": False, "word_limit": 8000, "ref_style": "Vancouver-numbered",
     "tier": 2, "impact_factor": 5.0},
    {"name": "Atherosclerosis", "issn": "0021-9150", "publisher": "Elsevier / EAS",
     "scope": "Atherosclerosis, vascular biology, lipids",
     "accepts_unsolicited_review": True, "review_type": "Review, Original Article",
     "abstract_structured": True, "word_limit": 6000, "ref_style": "Vancouver-numbered",
     "tier": 2, "impact_factor": 5.3},

    # OA flagships
    {"name": "eLife", "issn": "2050-084X", "publisher": "eLife Sciences",
     "scope": "All biomedical fields, OA",
     "accepts_unsolicited_review": True, "review_type": "Review, Research Article",
     "abstract_structured": False, "word_limit": 7000, "ref_style": "Vancouver-numbered",
     "tier": 1, "impact_factor": 7.7},
]


def run(run_id: str, registry: ArtifactRegistry = None) -> dict:
    """匹配目标期刊。"""
    if registry is None:
        registry = ArtifactRegistry(ARTIFACTS_DIR, SCHEMA_DIR)

    # --- 1. 加载手稿 ---
    manuscript = registry.get_text(run_id, "stage-3", "manuscript_full.md")
    brief = registry.get_json(run_id, "stage-1", "project_brief.json")

    if not manuscript:
        return {"status": "failed", "reason": "manuscript_full.md not found — run S20 first"}

    # --- 2. 提取手稿特征 ---
    features = _extract_features(manuscript, brief)

    # --- 3. 对候选期刊打分 ---
    scored = []
    for j in JOURNAL_DB:
        if not j.get("accepts_unsolicited_review", False):
            continue  # skip invitation-only by default

        scores = _score_journal(j, features)
        scored.append({**j, **scores})

    scored.sort(key=lambda j: j["overall_score"], reverse=True)

    # --- 4. 选出推荐 ---
    top = scored[:8] if len(scored) >= 8 else scored
    recommended = top[0]["name"] if top else "No suitable journal found"

    # --- 5. 输出 ---
    journal_fit = {
        "project_id": brief.get("project_id", "unknown") if brief else "unknown",
        "candidate_journals": [
            {
                "journal_name": j["name"],
                "scope_fit": j["scope_fit"],
                "article_type_fit": j["article_type_fit"],
                "novelty_fit": j["novelty_fit"],
                "format_risk": j["format_risk"],
                "overall_score": round(j["overall_score"], 2),
                "notes": j.get("notes", ""),
            }
            for j in top
        ],
        "recommended_journal": recommended,
        "runner_up": top[1]["name"] if len(top) >= 2 else "",
        "analysis_notes": f"Auto-matched based on scope, article type, word count, and tier alignment",
    }
    registry.register(run_id, "stage-4", "journal_fit_report.json", journal_fit,
                      schema_name="journal_fit_report.schema.json")

    # CSV
    csv_lines = ["journal_name,scope_fit,article_type_fit,novelty_fit,format_risk,overall_score,tier"]
    for j in scored[:15]:
        csv_lines.append(f"{j['name']},{j['scope_fit']},{j['article_type_fit']},{j['novelty_fit']},{j['format_risk']},{round(j['overall_score'], 2)},{j['tier']}")
    registry.register(run_id, "stage-4", "target_journals.csv", "\n".join(csv_lines))

    return {
        "status": "success",
        "outputs": ["journal_fit_report.json", "target_journals.csv"],
        "recommended": recommended,
        "candidates_scored": len(scored),
        "top_5": [j["name"] for j in top[:5]],
    }


def _extract_features(text: str, brief: Optional[dict]) -> dict:
    words = len(text.split())
    # Count figures/tables references
    fig_count = len(re.findall(r'\(Figure\s+\d+', text)) + len(re.findall(r'\(Fig\.\s*\d+', text))
    tbl_count = len(re.findall(r'\(Table\s+\d+', text))
    ref_count = len(re.findall(r'\[@\w+\]', text)) + len(re.findall(r'\[\d+\]', text))

    scope_in = brief.get("scope_in", []) if brief else []
    is_cv = any(kw in str(scope_in).lower() for kw in
                ["vascular", "athero", "cardiac", "cardio", "heart", "vessel", "myocard", "coronary", "plaque"])

    return {
        "words": words,
        "figure_count": max(fig_count, 1),
        "table_count": max(tbl_count, 0),
        "reference_count": max(ref_count, 10),
        "is_cardiovascular": is_cv,
        "review_type": brief.get("review_type", "narrative") if brief else "narrative",
        "title": brief.get("title_working", "") if brief else "",
    }


def _score_journal(journal: dict, features: dict) -> dict:
    weights = {"scope": 0.30, "article_type": 0.25, "novelty": 0.15, "format": 0.20, "tier": 0.10}

    # Scope fit
    scope_fit = 7.0
    journal_scope = journal.get("scope", "").lower()
    if features["is_cardiovascular"] and any(kw in journal_scope for kw in
            ["cardiovascular", "vascular", "cardiology", "athero", "heart", "circulation"]):
        scope_fit = 9.5
    elif not features["is_cardiovascular"] and any(kw in journal_scope for kw in
            ["cardiovascular", "vascular", "cardiology"]):
        scope_fit = 3.0
    elif "all fields" in journal_scope or "broad scope" in journal_scope:
        scope_fit = 6.0

    # Article type fit
    article_type_fit = 7.0 if journal.get("accepts_unsolicited_review") else 4.0

    # Novelty fit (simplified by tier)
    tier_map = {1: 7.0, 2: 6.0, 3: 5.0}
    novelty_fit = tier_map.get(journal.get("tier", 2), 5.0)

    # Format risk: word count compatibility
    word_limit = journal.get("word_limit", 8000)
    actual_words = features["words"]
    if actual_words <= word_limit:
        format_risk = max(2.0, 10.0 - (word_limit - actual_words) / 1000)
    else:
        format_risk = max(1.0, 10.0 - (actual_words - word_limit) / 500)

    # Tier bonus
    tier_bonus = {1: 9.0, 2: 5.0, 3: 3.0}.get(journal.get("tier", 2), 5.0)

    overall = (
        scope_fit * weights["scope"]
        + article_type_fit * weights["article_type"]
        + novelty_fit * weights["novelty"]
        + format_risk * weights["format"]
        + tier_bonus * weights["tier"]
    )

    return {
        "scope_fit": round(scope_fit, 1),
        "article_type_fit": round(article_type_fit, 1),
        "novelty_fit": round(novelty_fit, 1),
        "format_risk": round(format_risk, 1),
        "overall_score": round(overall, 2),
        "notes": _generate_fit_notes(journal, features, scope_fit, format_risk),
    }


def _generate_fit_notes(j: dict, f: dict, scope: float, fmt_risk: float) -> str:
    notes = []
    if scope >= 9:
        notes.append("Excellent scope match")
    elif scope >= 7:
        notes.append("Good scope match")
    if f["words"] > j.get("word_limit", 8000):
        excess = f["words"] - j.get("word_limit", 8000)
        notes.append(f"Word count exceeds limit by {excess} words — trim recommended")
    if f["figure_count"] > 6:
        notes.append("Figure count may be high — check journal limit")
    return "; ".join(notes) if notes else "No major concerns"


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="S21 Journal Matcher")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    result = run(args.run_id)
    if args.output:
        Path(args.output).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))
