"""
Orchestrator Planner — 执行计划生成器。

根据当前状态、可用 skill、Gate 距离和并行策略，生成下一步可执行的 skill 执行计划。
"""

import json
import sys
from pathlib import Path
from typing import Optional
from datetime import datetime, timezone

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))


class ExecutionPlan:
    """单个执行计划。"""

    def __init__(self, run_id: str, current_state: str):
        self.run_id = run_id
        self.start_state = current_state
        self.steps: list[dict] = []
        self.gate_stops: list[str] = []
        self.created_at = datetime.now(timezone.utc).isoformat()

    def add_step(self, skill_id: str, reason: str, parallel_group: Optional[int] = None,
                 stage: str = "stage-1"):
        self.steps.append({
            "skill_id": skill_id,
            "reason": reason,
            "stage": stage,
            "parallel_group": parallel_group,
            "status": "pending",
        })

    @property
    def total_steps(self) -> int:
        return len(self.steps)
        return {
            "run_id": self.run_id,
            "start_state": self.start_state,
            "steps": self.steps,
            "gate_stops": self.gate_stops,
            "total_steps": len(self.steps),
            "created_at": self.created_at,
        }


class Planner:
    """生成最佳执行计划。"""

    PARALLEL_GROUPS = {
        "retrieval": 1,       # S04 databases run in parallel
        "fulltext_reading": 2,  # S09 PDFs read in parallel
        "journal_evaluation": 3,  # S21 evaluate journals in parallel
    }

    def __init__(self, state_machine, skill_router, artifact_registry):
        self.sm = state_machine
        self.router = skill_router
        self.registry = artifact_registry

    def plan_from_state(self, run_id: str, current_state: str, stop_at_gate: bool = True) -> ExecutionPlan:
        """从当前状态生成执行计划，直到下一个 Gate 或 DONE。"""
        plan = ExecutionPlan(run_id, current_state)
        state = current_state

        # Map state to stage
        stage_map = self._build_stage_map()

        visited = set()
        max_depth = 15  # safety limit

        for _ in range(max_depth):
            if state in visited:
                break
            visited.add(state)

            # Check if at gate
            if self.sm.is_gate_state(state):
                plan.gate_stops.append(state)
                if stop_at_gate:
                    break

            # Which skills can run from this state?
            stage = stage_map.get(state, "stage-1")
            next_skills = self._find_next_skills(state, stage)

            for skill_id in next_skills:
                should, reason = self.router.should_trigger(skill_id, run_id, stage, state)
                if should:
                    pg = self._parallel_group(skill_id)
                    plan.add_step(skill_id, reason, parallel_group=pg, stage=stage)

            if not next_skills:
                break

            # Advance state through the first skill's expected transition
            first_skill = next_skills[0] if next_skills else None
            if first_skill:
                event = f"{first_skill}_success"
                next_state = self.sm.next(state, event)
                if next_state:
                    state = next_state
                else:
                    state = state  # try next iteration
            else:
                break

        return plan

    def plan_full_pipeline(self, run_id: str, include_optional: bool = False) -> ExecutionPlan:
        """规划完整流水线（INIT → DONE）。"""
        return self.plan_from_state(run_id, "INIT", stop_at_gate=False)

    def plan_mvp(self, run_id: str) -> ExecutionPlan:
        """规划 MVP 闭环：S01 → S03 → S05 → S07 → S10 → S13 → S14 → Gate 3"""
        plan = ExecutionPlan(run_id, "INIT")
        mvp_sequence = [
            ("S01", "Define scope and generate project_brief.json", "stage-1"),
            ("S03", "Generate multi-database search queries", "stage-1"),
            ("S05", "Deduplicate and prepare screening pack", "stage-1"),
            ("S07", "Import into Zotero literature hub", "stage-2"),
            ("S10", "Build evidence matrix from study cards", "stage-2"),
            ("S13", "Design narrative spine", "stage-3"),
            ("S14", "Build chapter outline from narrative", "stage-3"),
        ]
        for skill_id, reason, stage in mvp_sequence:
            plan.add_step(skill_id, reason, stage=stage)
        plan.gate_stops = ["GATE_1", "GATE_2", "GATE_3"]
        return plan

    def _build_stage_map(self) -> dict[str, str]:
        return {
            "SCOPING": "stage-1", "SEARCH_DESIGN": "stage-1",
            "RETRIEVAL": "stage-1", "SCREENING_PREP": "stage-1",
            "BENCHMARKING": "stage-2", "ZOTERO_SYNC": "stage-2",
            "FULLTEXT_READING": "stage-2", "EVIDENCE_BUILD": "stage-2",
            "BIAS_ASSESSMENT": "stage-2", "CONFLICT_MAPPING": "stage-2",
            "NARRATIVE_DESIGN": "stage-3", "OUTLINE_BUILD": "stage-3",
            "VISUAL_PLANNING": "stage-3", "SECTION_WRITING": "stage-3",
            "MANUSCRIPT_ASSEMBLY": "stage-3",
            "JOURNAL_MATCHING": "stage-4", "STYLE_ADAPTATION": "stage-4",
            "SUBMISSION_PACKAGING": "stage-4",
            "REVIEWER_RESPONSE": "stage-4", "REVISION_MAPPING": "stage-4",
            "RESUBMISSION_READY": "stage-4",
        }

    def _find_next_skills(self, state: str, stage: str) -> list[str]:
        """Find which skills to trigger next based on state."""
        # Transition map: state → skill to execute
        skill_for_state = {
            "SCOPING": "S01",
            "SEARCH_DESIGN": "S03",
            "RETRIEVAL": "S04",
            "SCREENING_PREP": "S05",
            "BENCHMARKING": "S06",
            "ZOTERO_SYNC": "S07",
            "FULLTEXT_READING": "S09",
            "EVIDENCE_BUILD": "S10",
            "BIAS_ASSESSMENT": "S11",
            "CONFLICT_MAPPING": "S12",
            "NARRATIVE_DESIGN": "S13",
            "OUTLINE_BUILD": "S14",
            "VISUAL_PLANNING": "S15",
            "SECTION_WRITING": "S16",  # S16-S19 as group
            "MANUSCRIPT_ASSEMBLY": "S20",
            "JOURNAL_MATCHING": "S21",
            "STYLE_ADAPTATION": "S22",
            "SUBMISSION_PACKAGING": "S24",
            "REVIEWER_RESPONSE": "S25",
            "REVISION_MAPPING": "S26",
            "RESUBMISSION_READY": "S27",
        }
        skill_id = skill_for_state.get(state)
        return [skill_id] if skill_id else []

    def _parallel_group(self, skill_id: str) -> Optional[int]:
        if skill_id == "S04":
            return self.PARALLEL_GROUPS["retrieval"]
        if skill_id == "S09":
            return self.PARALLEL_GROUPS["fulltext_reading"]
        if skill_id == "S21":
            return self.PARALLEL_GROUPS["journal_evaluation"]
        return None

    def render_plan(self, plan: ExecutionPlan) -> str:
        """将执行计划渲染为人类可读的 Markdown。"""
        lines = [
            f"# Execution Plan: {plan.run_id}",
            f"**Start state**: {plan.start_state}",
            f"**Total steps**: {plan.total_steps}",
            f"**Gate stops**: {', '.join(plan.gate_stops) if plan.gate_stops else 'none'}",
            f"**Created**: {plan.created_at}",
            "",
            "| # | Skill | Reason | Stage | Parallel |",
            "|---|-------|--------|-------|----------|",
        ]
        for i, step in enumerate(plan.steps, 1):
            pg = f"Group {step['parallel_group']}" if step.get("parallel_group") else "—"
            lines.append(f"| {i} | {step['skill_id']} | {step['reason']} | {step['stage']} | {pg} |")

        if plan.gate_stops:
            lines.extend(["", "## Gate Stops"])
            for g in plan.gate_stops:
                gate_config = self.sm.get_gate_config(g) if hasattr(self.sm, 'get_gate_config') else {}
                name = gate_config.get("name", g) if gate_config else g
                lines.append(f"- **{g}**: {name} — requires human approval")

        return "\n".join(lines)


# ---- CLI ----
if __name__ == "__main__":
    import argparse
    from orchestrator.state_machine.runner import StateMachine
    from orchestrator.routers.skill_router import SkillRouter
    from orchestrator.artifact_registry.registry import ArtifactRegistry

    parser = argparse.ArgumentParser(description="Orchestrator Planner")
    parser.add_argument("--run-id", default="PLAN-TEST")
    parser.add_argument("--state", default="INIT", help="Current state to plan from")
    parser.add_argument("--mvp", action="store_true", help="Generate MVP plan")
    parser.add_argument("--full", action="store_true", help="Generate full pipeline plan")
    args = parser.parse_args()

    sm = StateMachine(
        states_path=PROJECT_ROOT / "orchestrator/state_machine/states.yaml",
        transitions_path=PROJECT_ROOT / "orchestrator/state_machine/transitions.yaml",
        gates_path=PROJECT_ROOT / "orchestrator/state_machine/gates.yaml",
    )
    router = SkillRouter(
        manifest_path=PROJECT_ROOT / "configs/skills_manifest.json",
        artifact_registry=ArtifactRegistry(
            PROJECT_ROOT / "artifacts",
            PROJECT_ROOT / "schemas",
        ),
    )
    registry = ArtifactRegistry(PROJECT_ROOT / "artifacts", PROJECT_ROOT / "schemas")
    planner = Planner(sm, router, registry)

    if args.mvp:
        plan = planner.plan_mvp(args.run_id)
    elif args.full:
        plan = planner.plan_full_pipeline(args.run_id)
    else:
        plan = planner.plan_from_state(args.run_id, args.state)

    print(planner.render_plan(plan))
