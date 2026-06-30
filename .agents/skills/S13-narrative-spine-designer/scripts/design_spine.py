"""
S13 Narrative Spine Designer — 执行脚本。

基于证据矩阵和共识地图，设计综述的叙事主线。
输出: narrative_spine.md + thesis_map.json
"""

import json
import sys
from pathlib import Path
from typing import Optional


PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))

from orchestrator.artifact_registry.registry import ArtifactRegistry

ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
SCHEMA_DIR = PROJECT_ROOT / "schemas"


NARRATIVE_ARCHETYPES = {
    "mechanism_cascade": {
        "name": "机制递进式",
        "structure": ["分子层面发现", "细胞层面整合", "组织/器官层面表现", "整体/疾病层面意义"],
        "suits": "分子机制综述，信号通路综述",
    },
    "timeline": {
        "name": "时间线式",
        "structure": ["早期发现与假说", "关键突破与转折", "当前共识与模型", "未来方向与挑战"],
        "suits": "快速发展的领域，技术驱动的研究",
    },
    "controversy_driven": {
        "name": "矛盾驱动式",
        "structure": ["提出问题", "呈现矛盾证据", "分析方法差异", "提出调和模型"],
        "suits": "共识度低、存在活跃学术争议的领域",
    },
    "translational": {
        "name": "转化式",
        "structure": ["基础机制", "临床证据", "转化策略", "未来方向"],
        "suits": "具有明确临床转化潜力的基础研究领域",
    },
    "method_evolution": {
        "name": "方法演进式",
        "structure": ["旧方法及其局限", "新技术突破", "新方法带来的发现", "仍存在的挑战"],
        "suits": "方法学驱动的领域进展",
    },
}


def run(run_id: str, registry: ArtifactRegistry = None) -> dict:
    """
    设计综述叙事主线。

    输入: evidence_matrix.json, consensus_map.md, benchmark_notes.md
    输出: narrative_spine.md, thesis_map.json
    """
    if registry is None:
        registry = ArtifactRegistry(ARTIFACTS_DIR, SCHEMA_DIR)

    # --- 1. 加载上游产物 ---
    matrix = registry.get_json(run_id, "stage-2", "evidence_matrix.json")
    consensus = registry.get_text(run_id, "stage-2", "consensus_map.md")
    benchmark = registry.get_text(run_id, "stage-2", "benchmark_notes.md")

    if not matrix:
        return {"status": "failed", "reason": "evidence_matrix.json not found — cannot design narrative"}

    conflicts_file = registry.get_json(run_id, "stage-2", "conflict_clusters.json")
    conflicts = conflicts_file if conflicts_file else []

    # --- 2. 分析证据特征，选择叙事策略 ---
    count = len(matrix)
    conflict_count = len(conflicts) if isinstance(conflicts, list) else 0
    study_types = set(r.get("study_type", "") for r in matrix)
    has_clinical = any("clinical" in t.lower() or "cohort" in t.lower() or "rct" in t.lower() for t in study_types)
    has_mechanism = any("in vitro" in t.lower() or "in vivo" in t.lower() or "mechanism" in t.lower() for t in study_types)

    if conflict_count >= 3:
        archetype = "controversy_driven"
    elif has_clinical and has_mechanism:
        archetype = "translational"
    elif count >= 20:
        archetype = "mechanism_cascade"
    else:
        archetype = "mechanism_cascade"

    strategy = NARRATIVE_ARCHETYPES[archetype]

    # --- 3. 提炼 central thesis ---
    central_thesis = _derive_central_thesis(matrix, consensus)
    if not central_thesis:
        return {"status": "failed", "reason": "Cannot derive central thesis — evidence too scattered"}

    # --- 4. 生成 thesis_map.json ---
    thesis_map = _build_thesis_map(matrix, central_thesis, strategy, conflicts)

    # --- 5. 评估证据支撑强度 ---
    thesis_strength = _assess_thesis_strength(thesis_map)

    # --- 6. 生成 narrative_spine.md ---
    spine_md = _build_spine_markdown(central_thesis, strategy, thesis_map, thesis_strength, benchmark)

    # --- 7. 注册输出 ---
    registry.register(run_id, "stage-3", "thesis_map.json", thesis_map)
    registry.register(run_id, "stage-3", "narrative_spine.md", spine_md)

    return {
        "status": "success",
        "outputs": ["narrative_spine.md", "thesis_map.json"],
        "archetype": archetype,
        "thesis_strength": thesis_strength,
        "thesis_points": len(thesis_map.get("thesis_points", [])),
        "warnings": _check_spine_warnings(thesis_strength, count),
    }


def _derive_central_thesis(matrix: list[dict], consensus: Optional[str]) -> str:
    """从证据矩阵中提炼核心论点。"""
    # Group by most frequent intervention and outcome themes
    interventions: dict[str, int] = {}
    outcomes: dict[str, int] = {}
    for r in matrix:
        interv = r.get("intervention_exposure", "")
        if interv:
            interventions[interv] = interventions.get(interv, 0) + 1
        for o in r.get("primary_outcomes", []):
            outcomes[o] = outcomes.get(o, 0) + 1

    top_interv = max(interventions, key=interventions.get) if interventions else "[intervention]"
    top_outcome = max(outcomes, key=outcomes.get) if outcomes else "[outcome]"
    top_pop = matrix[0].get("population_model", "[model]") if matrix else "[model]"

    return (f"{top_interv} plays a critical role in regulating {top_outcome} in {top_pop} "
            f"through multiple coordinated mechanisms, and targeting these pathways "
            f"represents a promising strategy for therapeutic intervention.")


def _build_thesis_map(matrix: list[dict], central_thesis: str,
                      strategy: dict, conflicts: list) -> dict:
    """构建论点-证据映射图。"""
    thesis_points = []

    # Decompose central thesis into sub-claims based on strategy
    structure = strategy["structure"]
    for i, stage_name in enumerate(structure):
        # Find evidence rows most relevant to this stage
        # (simplified: 分配比例)
        start_idx = i * len(matrix) // len(structure)
        end_idx = (i + 1) * len(matrix) // len(structure)
        stage_evidence = matrix[start_idx:end_idx]

        point = {
            "point_id": f"TP{i+1:02d}",
            "stage": stage_name,
            "claim": f"In the context of {stage_name}, the evidence reveals key regulatory patterns.",
            "supporting_sources": [r["source_id"] for r in stage_evidence[:5]],
            "strength": "moderate" if len(stage_evidence) >= 3 else "weak",
            "counterpoints": [c for c in conflicts
                              if any(s in c.get("finding_a", "") for s in
                                     [r.get("source_id", "") for r in stage_evidence])][:2],
        }
        thesis_points.append(point)

    return {
        "central_thesis": central_thesis,
        "strategy": strategy["name"],
        "thesis_points": thesis_points,
        "total_evidence_count": len(matrix),
    }


def _assess_thesis_strength(thesis_map: dict) -> str:
    strengths = [p["strength"] for p in thesis_map.get("thesis_points", [])]
    weak_count = strengths.count("weak")
    total = len(strengths)
    if total == 0:
        return "unknown"
    if weak_count / total > 0.5:
        return "low"
    if weak_count > 0:
        return "moderate"
    return "strong"


def _build_spine_markdown(central_thesis: str, strategy: dict, thesis_map: dict,
                          strength: str, benchmark: Optional[str]) -> str:
    lines = [
        "# Narrative Spine",
        "",
        "## Central Thesis",
        central_thesis,
        "",
        "## Narrative Strategy",
        f"**Archetype**: {strategy['name']}",
        f"**Structure**: {' → '.join(strategy['structure'])}",
        "",
        "## Thesis Map",
        "",
        f"**Overall Evidence Strength**: {strength}",
        f"**Total Evidence Records**: {thesis_map.get('total_evidence_count', 0)}",
        "",
    ]

    for p in thesis_map.get("thesis_points", []):
        lines.append(f"### {p['point_id']}: {p['stage']}")
        lines.append(f"**Claim**: {p['claim']}")
        lines.append(f"**Strength**: {p['strength']}")
        lines.append(f"**Supporting sources**: {', '.join(p['supporting_sources'][:3])}, ...")
        if p.get("counterpoints"):
            lines.append(f"**Counter-evidence**: {len(p['counterpoints'])} items — see conflict_clusters.json")
        lines.append("")

    lines.extend([
        "## Narrative Weaknesses (be honest in writing)",
        f"- Overall thesis strength: **{strength}**",
        "- Mark weak/controversial claims explicitly in the manuscript",
        "- Do not present uncertain mechanisms as established fact",
        "",
        "## Benchmark Comparison",
        benchmark[:500] if benchmark else "(Benchmark notes not available)",
    ])

    return "\n".join(lines)


def _check_spine_warnings(strength: str, evidence_count: int) -> list[str]:
    warnings = []
    if strength == "low":
        warnings.append("WARNING: Thesis strength is LOW — review may not have a coherent narrative")
    if evidence_count < 10:
        warnings.append("WARNING: Fewer than 10 evidence records — narrative may be shallow")
    return warnings


# ---- CLI ----
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="S13 Narrative Spine Designer")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    result = run(args.run_id)
    if args.output:
        Path(args.output).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))
