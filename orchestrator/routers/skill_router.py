"""
Skill Router — 决定当前状态下应触发哪些 skill。

职责：
1. 根据当前状态从 skills_manifest 中选择匹配的 skill
2. 检查前置条件（输入 artifact 是否存在）
3. 处理并行/串行策略
"""

import json
from pathlib import Path
from typing import Optional


class SkillRouter:
    """skill 路由调度器。"""

    EXTERNAL_INPUTS = {
        "abstract",
        "all_sections",
        "domain_constraints",
        "figures",
        "keywords",
        "manuscript_new",
        "manuscript_old",
        "manuscript_text",
        "manuscript_text_or_notes",
        "reviewer_comments",
        "ris_or_bib_exports",
        "seed_references",
        "submission_package",
        "tables",
        "target_journal_profile",
        "title",
        "topic_keywords",
        "user_goal",
        "zotero_exports",
    }

    def __init__(self, manifest_path: Path, artifact_registry):
        self.manifest = self._load_manifest(manifest_path)
        self.registry = artifact_registry
        self._lookup: dict[str, dict] = {s["id"]: s for s in self.manifest}

    def get_skill(self, skill_id: str) -> Optional[dict]:
        return self._lookup.get(skill_id)

    def get_skills_for_stage(self, stage: str) -> list[dict]:
        return [s for s in self.manifest if s["stage"] == stage]

    def get_skill_ids_for_stage(self, stage: str) -> list[str]:
        return [s["id"] for s in self.get_skills_for_stage(stage)]

    def get_skills_for_gate(self, gate: str) -> list[dict]:
        return [s for s in self.manifest if s.get("human_gate") == gate]

    def get_qa_skills(self) -> list[dict]:
        return [s for s in self.manifest if s["id"].startswith("Q")]

    def should_trigger(self, skill_id: str, run_id: str, stage: str, state: str) -> tuple[bool, str]:
        """判断是否应触发该 skill。返回 (should_trigger, reason)。"""
        skill = self._lookup.get(skill_id)
        if not skill:
            return False, f"Unknown skill: {skill_id}"

        # check that skill's stage aligns with current state
        # (simplified: if the state machine says we're at this stage, trigger)
        skill_stage = skill["stage"]
        current_stage_prefix = self._state_to_stage_prefix(state)

        if current_stage_prefix and skill_stage != current_stage_prefix:
            return False, f"State {state} not in skill stage {skill_stage}"

        # check output already exists
        outputs = skill.get("outputs", [])
        all_exist = all(
            self.registry.get_path(run_id, stage, o) is not None
            for o in outputs
            if "*" not in o  # skip glob patterns
        )
        if all_exist and outputs:
            return False, f"All outputs already exist for {skill_id}"

        return True, "ok"

    def check_inputs_available(self, skill_id: str, run_id: str, stage: str) -> tuple[bool, list[str]]:
        """检查 skill 的输入 artifact 是否都可用。返回 (all_available, missing_list)。"""
        skill = self._lookup.get(skill_id)
        if not skill:
            return False, [f"Unknown skill: {skill_id}"]

        missing = []
        for inp in skill.get("inputs", []):
            if self._is_external_input(inp):
                continue

            # inputs can be paths or stage references; try multiple stages
            found = False
            for s in ["stage-1", "stage-2", "stage-3", "stage-4"]:
                if self.registry.get_path(run_id, s, inp) is not None:
                    found = True
                    break
            if not found:
                # also check if it's a config file
                config_file = Path(__file__).parents[2] / "configs" / inp
                if not config_file.exists():
                    missing.append(inp)
        return len(missing) == 0, missing

    @classmethod
    def _is_external_input(cls, ref: str) -> bool:
        """Return True for manifest inputs supplied by the user or external tools."""
        if ref in cls.EXTERNAL_INPUTS:
            return True
        suffixes = {".json", ".md", ".csv", ".xlsx", ".yaml", ".yml", ".ris", ".bib", ".txt"}
        if ref.endswith("/") or "/" in ref:
            return False
        return Path(ref).suffix not in suffixes

    @staticmethod
    def _state_to_stage_prefix(state: str) -> Optional[str]:
        mapping = {
            "SCOPING": "A_scoping_search",
            "SEARCH_DESIGN": "A_scoping_search",
            "RETRIEVAL": "A_scoping_search",
            "SCREENING_PREP": "A_scoping_search",
            "BENCHMARKING": "B_literature_evidence",
            "ZOTERO_SYNC": "B_literature_evidence",
            "FULLTEXT_READING": "B_literature_evidence",
            "EVIDENCE_BUILD": "B_literature_evidence",
            "BIAS_ASSESSMENT": "B_literature_evidence",
            "CONFLICT_MAPPING": "B_literature_evidence",
            "NARRATIVE_DESIGN": "C_structure_writing",
            "OUTLINE_BUILD": "C_structure_writing",
            "VISUAL_PLANNING": "C_structure_writing",
            "SECTION_WRITING": "C_structure_writing",
            "MANUSCRIPT_ASSEMBLY": "C_structure_writing",
            "JOURNAL_MATCHING": "D_submission_revision",
            "STYLE_ADAPTATION": "D_submission_revision",
            "SUBMISSION_PACKAGING": "D_submission_revision",
            "REVIEWER_RESPONSE": "D_submission_revision",
            "REVISION_MAPPING": "D_submission_revision",
            "RESUBMISSION_READY": "D_submission_revision",
        }
        return mapping.get(state)

    @staticmethod
    def _load_manifest(path: Path) -> list[dict]:
        return json.loads(path.read_text(encoding="utf-8"))

    @property
    def all_skill_ids(self) -> list[str]:
        return list(self._lookup.keys())

    @property
    def business_skill_ids(self) -> list[str]:
        return [k for k in self._lookup if not k.startswith("Q")]

    @property
    def qa_skill_ids(self) -> list[str]:
        return [k for k in self._lookup if k.startswith("Q")]
