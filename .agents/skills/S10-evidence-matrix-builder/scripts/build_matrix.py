"""
S10 Evidence Matrix Builder — 执行脚本。

从 study_cards 提取结构化证据矩阵。
输出: evidence_matrix.csv + evidence_matrix.json + evidence_extraction_log.md
"""

import csv
import io
import json
import sys
from pathlib import Path
from typing import Optional


PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))

from orchestrator.artifact_registry.registry import ArtifactRegistry

ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
SCHEMA_DIR = PROJECT_ROOT / "schemas"


REQUIRED_FIELDS = [
    "source_id", "citation_key", "study_type", "population_model",
    "intervention_exposure", "comparator", "primary_outcomes",
    "key_findings", "limitations", "relevance_score",
]


def run(run_id: str, registry: ArtifactRegistry = None) -> dict:
    """
    执行 evidence matrix 构建。

    输入: study_cards/*.json
    输出: evidence_matrix.csv, evidence_matrix.json, evidence_extraction_log.md
    """
    if registry is None:
        registry = ArtifactRegistry(ARTIFACTS_DIR, SCHEMA_DIR)

    # --- Step 1: 加载 study cards ---
    cards = _load_study_cards(run_id, registry)
    if not cards:
        return {"status": "failed", "reason": "No study cards found in stage-2/study_cards/"}

    print(f"[S10] Loaded {len(cards)} study cards")

    # --- Step 2: 术语标准化 ---
    term_map = _build_term_map(cards)
    cards = _apply_term_map(cards, term_map)

    # --- Step 3: 从每张 card 提取 evidence matrix 行 ---
    matrix_rows = []
    errors = []
    for card in cards:
        try:
            row = _card_to_matrix_row(card)
            row["evidence_matrix_row_id"] = f"EM-{len(matrix_rows) + 1:03d}"
            matrix_rows.append(row)
        except Exception as e:
            errors.append({"source_id": card.get("source_id", "unknown"), "error": str(e)})

    # --- Step 4: 交叉验证 ---
    conflicts = _detect_conflicts(matrix_rows)

    # --- Step 5: 质量评分 ---
    quality = _assess_quality(matrix_rows, cards)

    # --- Step 6: 输出 ---
    registry.register(run_id, "stage-2", "evidence_matrix.json", matrix_rows, schema_name="evidence_matrix.schema.json")

    csv_str = _to_csv(matrix_rows)
    registry.register(run_id, "stage-2", "evidence_matrix.csv", csv_str)

    log = _build_extraction_log(len(cards), len(matrix_rows), len(errors), term_map, conflicts, quality)
    registry.register(run_id, "stage-2", "evidence_extraction_log.md", log)

    return {
        "status": "success",
        "outputs": ["evidence_matrix.csv", "evidence_matrix.json", "evidence_extraction_log.md"],
        "row_count": len(matrix_rows),
        "error_count": len(errors),
        "conflict_count": len(conflicts),
        "quality_score": quality,
        "warnings": _check_matrix_warnings(len(matrix_rows), len(errors), quality),
    }


def _load_study_cards(run_id: str, registry: ArtifactRegistry) -> list[dict]:
    """加载所有 study_cards/*.json。"""
    cards_dir = Path(registry.root) / f"run-{run_id}" / "stage-2" / "study_cards"
    if not cards_dir.exists():
        return []

    cards = []
    for f in sorted(cards_dir.glob("*.json")):
        try:
            cards.append(json.loads(f.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            print(f"[S10] WARNING: Could not parse {f.name}")
    return cards


def _build_term_map(cards: list[dict]) -> dict[str, str]:
    """Build normalization map for variant terminology."""
    # In production, this would use a domain ontology (configs/ontology/).
    # Here we provide a basic framework.
    term_map: dict[str, str] = {}

    # Collect all terms used across cards
    all_interventions = set()
    all_populations = set()
    all_outcomes = set()

    for c in cards:
        all_interventions.add(c.get("intervention_exposure", ""))
        all_populations.add(c.get("population_model", ""))
        for o in c.get("primary_outcomes", []):
            all_outcomes.add(o)

    # Basic normalization rules
    _add_normalization(term_map, all_interventions, {
        "apoE knockout": "ApoE-/-",
        "ApoE KO": "ApoE-/-",
        "ApoE-/-": "ApoE-/-",
        "WT": "wild-type",
        "wild type": "wild-type",
    })
    _add_normalization(term_map, all_populations, {
        "VSMC": "vascular smooth muscle cell",
        "vascular smooth muscle cells": "vascular smooth muscle cell",
        "HA-VSMC": "human aortic VSMC",
        "MOVAS": "mouse aortic VSMC line",
    })

    return term_map


def _add_normalization(term_map: dict, terms: set, rules: dict):
    for term in terms:
        if term in rules:
            term_map[term] = rules[term]


def _apply_term_map(cards: list[dict], term_map: dict) -> list[dict]:
    if not term_map:
        return cards
    for card in cards:
        for field in ["intervention_exposure", "population_model", "comparator"]:
            val = card.get(field, "")
            if val in term_map:
                card[field] = term_map[val]
        card["primary_outcomes"] = [
            term_map.get(o, o) for o in card.get("primary_outcomes", [])
        ]
    return cards


def _card_to_matrix_row(card: dict) -> dict:
    """Transform a study card into an evidence matrix row."""
    row = {
        "source_id": card.get("source_id", ""),
        "citation_key": card.get("citation_key", ""),
        "study_type": card.get("study_type", ""),
        "population_model": card.get("population_model", card.get("model_system", "")),
        "intervention_exposure": card.get("intervention_exposure", ""),
        "comparator": card.get("comparator", "wild-type / vehicle control"),
        "primary_outcomes": card.get("primary_outcomes", []),
        "key_findings": _extract_key_findings(card),
        "mechanistic_notes": card.get("mechanistic_notes", card.get("mechanistic_insights", [])),
        "limitations": card.get("limitations", card.get("limitations_sources", [])),
        "uncertainty_notes": card.get("uncertainty_notes", []),
        "relevance_score": card.get("relevance_score", card.get("review_relevance", 3)),
        "fulltext_verified": card.get("fulltext_verified", True),
        "doi": card.get("doi", ""),
        "pmid": card.get("pmid", ""),
        "year": card.get("year", 0),
        "journal": card.get("journal", ""),
        "authors": card.get("authors", ""),
        "title": card.get("title", ""),
    }

    # Validate required fields
    missing = [f for f in REQUIRED_FIELDS if not row.get(f)]
    if missing:
        raise ValueError(f"Missing required fields: {missing}")

    # Ensure relevance_score is integer
    try:
        row["relevance_score"] = int(row["relevance_score"])
    except (ValueError, TypeError):
        row["relevance_score"] = 3

    return row


def _extract_key_findings(card: dict) -> list[str]:
    findings = card.get("key_findings", [])
    if isinstance(findings, list):
        out = []
        for f in findings:
            if isinstance(f, dict):
                out.append(f.get("finding", str(f)))
            else:
                out.append(str(f))
        return out
    return [str(findings)]


def _detect_conflicts(rows: list[dict]) -> list[dict]:
    """检测矩阵中的潜在冲突。"""
    conflicts = []

    # Group by broad topic (simplified: intervention_exposure)
    by_intervention: dict[str, list[dict]] = {}
    for r in rows:
        key = r.get("intervention_exposure", "")
        by_intervention.setdefault(key, []).append(r)

    for interv, group in by_intervention.items():
        findings_texts = []
        for r in group:
            for f in r.get("key_findings", []):
                findings_texts.append((r["source_id"], f.lower()))

        # Check for direction conflicts by simple keyword matching
        pos_keywords = ["increase", "upregulat", "promote", "enhance", "activate", "induced"]
        neg_keywords = ["decrease", "downregulat", "inhibit", "suppress", "reduce", "blocked"]

        for sid1, f1 in findings_texts:
            for sid2, f2 in findings_texts:
                if sid1 >= sid2:
                    continue
                f1_pos = any(kw in f1 for kw in pos_keywords)
                f1_neg = any(kw in f1 for kw in neg_keywords)
                f2_pos = any(kw in f2 for kw in pos_keywords)
                f2_neg = any(kw in f2 for kw in neg_keywords)

                if (f1_pos and f2_neg) or (f1_neg and f2_pos):
                    conflicts.append({
                        "type": "direction_conflict",
                        "source_a": sid1,
                        "finding_a": f1,
                        "source_b": sid2,
                        "finding_b": f2,
                        "intervention": interv,
                    })

    return conflicts


def _assess_quality(rows: list[dict], cards: list[dict]) -> dict:
    """评估 evidence matrix 整体质量（0–100）。"""
    n = len(rows)
    if n == 0:
        return {"score": 0, "field_completeness": 0, "fulltext_rate": 0}

    # Field completeness (40%)
    field_scores = []
    for r in rows:
        present = sum(1 for f in REQUIRED_FIELDS if r.get(f))
        field_scores.append(present / len(REQUIRED_FIELDS))
    avg_completeness = sum(field_scores) / n * 100

    # Fulltext verified rate (30%)
    fulltext_count = sum(1 for r in rows if r.get("fulltext_verified"))
    fulltext_rate = fulltext_count / n * 100

    # Relevance spread (20%)
    scores = [r.get("relevance_score", 3) for r in rows]
    has_low = any(s <= 2 for s in scores)
    has_high = any(s >= 4 for s in scores)
    spread_score = (has_low + has_high) * 50  # 0, 50, or 100

    # Coverage (10%) — simplified
    coverage = min(n / 10, 1.0) * 100  # scale: 10+ studies = full marks

    overall = (avg_completeness * 0.4 + fulltext_rate * 0.3 + spread_score * 0.2 + coverage * 0.1)

    return {
        "score": round(overall, 1),
        "field_completeness": round(avg_completeness, 1),
        "fulltext_rate": round(fulltext_rate, 1),
        "relevance_spread": round(spread_score, 1),
        "coverage": round(coverage, 1),
    }


def _build_extraction_log(n_cards: int, n_rows: int, n_errors: int,
                          term_map: dict, conflicts: list, quality: dict) -> str:
    lines = [
        "# Evidence Extraction Log",
        "",
        "## Summary",
        f"- Study cards processed: {n_cards}",
        f"- Evidence matrix rows: {n_rows}",
        f"- Extraction errors: {n_errors}",
        "",
        "## Quality Score",
        f"- Overall: {quality.get('score', 'N/A')}/100",
        f"- Field completeness: {quality.get('field_completeness', 'N/A')}%",
        f"- Fulltext verified rate: {quality.get('fulltext_rate', 'N/A')}%",
        "",
        "## Term Normalization Map",
    ]
    for old, new in term_map.items():
        lines.append(f"- `{old}` → `{new}`")
    lines.extend(["", f"## Conflicts Detected: {len(conflicts)}", ""])
    for c in conflicts:
        lines.append(f"- [{c.get('type', 'unknown')}] {c.get('source_a')} vs {c.get('source_b')}: {c.get('finding_a', '')[:80]}")
    return "\n".join(lines)


def _check_matrix_warnings(n_rows: int, n_errors: int, quality: dict) -> list[str]:
    warnings = []
    if n_rows < 5:
        warnings.append("WARNING: Fewer than 5 evidence matrix rows — review may lack depth")
    if n_errors > 0:
        warnings.append(f"WARNING: {n_errors} study cards failed to convert")
    if quality.get("field_completeness", 100) < 60:
        warnings.append("WARNING: Field completeness < 60% — review study card quality")
    return warnings


def _to_csv(rows: list[dict]) -> str:
    if not rows:
        return ""
    # flatten lists for CSV
    flat_rows = []
    for r in rows:
        fr = dict(r)
        for k, v in fr.items():
            if isinstance(v, list):
                fr[k] = "; ".join(str(x) for x in v)
        flat_rows.append(fr)
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(flat_rows[0].keys()))
    writer.writeheader()
    writer.writerows(flat_rows)
    return out.getvalue()


# ---- CLI ----
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="S10 Evidence Matrix Builder")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    result = run(args.run_id)
    if args.output:
        Path(args.output).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))
