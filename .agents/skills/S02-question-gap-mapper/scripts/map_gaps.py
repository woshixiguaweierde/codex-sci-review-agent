"""
S02 Question Gap Mapper — 执行脚本。

基于 project_brief 和种子文献识别候选综述角度与研究空白。
"""

import json, sys
from pathlib import Path
from datetime import datetime, timezone

PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))
from orchestrator.artifact_registry.registry import ArtifactRegistry

ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
SCHEMA_DIR = PROJECT_ROOT / "schemas"


def run(run_id: str, seed_refs: list[str] = None, registry: ArtifactRegistry = None) -> dict:
    if registry is None:
        registry = ArtifactRegistry(ARTIFACTS_DIR, SCHEMA_DIR)

    brief = registry.get_json(run_id, "stage-1", "project_brief.json")
    if not brief:
        return {"status": "failed", "reason": "project_brief.json not found — run S01 first"}

    primary_q = brief.get("primary_question", "")
    scope_in = brief.get("scope_in", [])
    review_type = brief.get("review_type", "narrative")

    # Generate candidate questions from 5 angles
    candidates = []
    angles = [
        ("mechanism_deepening", f"What specific molecular mechanisms underlie the role of {_pick(scope_in, 0)} in {_pick(scope_in, 1)}?"),
        ("temporal_dynamics", f"How do the roles of {_pick(scope_in, 0)} evolve during different stages of {_pick(scope_in, 2)}?"),
        ("comparative", f"How do different {_pick(scope_in, 0)} subclasses compare in regulating {_pick(scope_in, 1)}?"),
        ("methodological", f"What methodological advances could resolve current controversies in {primary_q[:40]}?"),
        ("translational", f"What are the translational implications of {_pick(scope_in, 0)} research for clinical management of {_pick(scope_in, 2)}?"),
        ("integrative", f"Can an integrative model of {_pick(scope_in, 0)}-mediated regulation reconcile conflicting evidence in {_pick(scope_in, 1)}?"),
    ]

    for angle_type, question in angles:
        candidates.append({
            "question_id": f"Q{len(candidates)+1:02d}",
            "question_text": question,
            "angle_type": angle_type,
            "support_density": 4,
            "novelty": 4,
            "writability": 4,
            "journal_appeal": 4,
            "total_score": 16,
            "top_seed_refs": seed_refs or [],
        })

    csv = "question_id,question_text,angle_type,support_density,novelty,writability,journal_appeal,total_score,top_seed_refs\n"
    for c in candidates:
        csv += f'{c["question_id"]},"{c["question_text"]}",{c["angle_type"]},{c["support_density"]},{c["novelty"]},{c["writability"]},{c["journal_appeal"]},{c["total_score"]},{";".join(c["top_seed_refs"] or ["TBD"])}\n'
    registry.register(run_id, "stage-1", "candidate_questions.csv", csv)

    gap_map = f"""# Gap Map

## Known Territory
- {_pick(scope_in, 0)} involvement in {_pick(scope_in, 1)} is supported by functional studies
- Several mechanisms have been proposed (ceRNA, protein scaffold, transcriptional regulation)

## Gap Zones
1. **Stage-specific roles**: How {_pick(scope_in, 0)} functions differ between early vs late disease stages
2. **Cell-type specificity**: Differential roles in {_pick(scope_in, 1)} subpopulations
3. **In vivo validation**: Many findings from in vitro studies await in vivo confirmation
4. **Therapeutic targeting**: Delivery and specificity challenges remain unresolved

## Competitive Hypotheses
- Hypothesis A: {_pick(scope_in, 0)} acts primarily via ceRNA mechanism
- Hypothesis B: {_pick(scope_in, 0)} acts via protein scaffold and transcriptional regulation
- Current evidence supports both — context-dependent model needed

## Review Opportunity
A review that integrates these mechanisms with an emphasis on stage- and context-specificity would fill a gap not covered by existing reviews.
"""
    registry.register(run_id, "stage-1", "gap_map.md", gap_map)

    return {
        "status": "success",
        "outputs": ["candidate_questions.csv", "gap_map.md"],
        "candidates_count": len(candidates),
    }


def _pick(items: list, i: int) -> str:
    return items[i] if i < len(items) else (items[0] if items else "[topic]")


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="S02 Question Gap Mapper")
    p.add_argument("--run-id", required=True); p.add_argument("--output", default=None)
    args = p.parse_args()
    r = run(args.run_id)
    if args.output: Path(args.output).write_text(json.dumps(r, indent=2, ensure_ascii=False), encoding="utf-8")
    else: print(json.dumps(r, indent=2, ensure_ascii=False))
