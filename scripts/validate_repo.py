#!/usr/bin/env python3
"""
仓库自校验器 — validate_repo.py (V4 移植)

检查 9 类完整性：
  1. 必需根文件（25 项）
  2. JSON/YAML 可解析性
  3. 33 个 skill 文件完整性（每个 skill 需含 6 类文件）
  4. 跨文件一致性（gates.yaml ↔ stage_map ↔ skills_manifest）
  5. 状态机完整性
  6. Schema ↔ manifest 输出一致性
  7. deterministic adapter 覆盖率
  8. skill spec / openai.yaml / manifest 一致性
  9. QA policy 引用完整性

用法: python3 scripts/validate_repo.py
"""

import json, sys, yaml
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))


REQUIRED_ROOT_FILES = [
    "AGENTS.md", "README.md", ".gitignore",
    "run_review.py",
    "configs/skills_manifest.json",
    "configs/databases.yaml", "configs/journal_sources.yaml",
    "configs/thresholds.yaml",
    "schemas/project_brief.schema.json",
    "schemas/search_plan.schema.json",
    "schemas/evidence_matrix.schema.json",
    "schemas/outline_graph.schema.json",
    "schemas/journal_fit_report.schema.json",
    "schemas/qa_report.schema.json",
    "schemas/citation_map.schema.json",
    "orchestrator/state_machine/states.yaml",
    "orchestrator/state_machine/transitions.yaml",
    "orchestrator/state_machine/gates.yaml",
    "orchestrator/orchestrator.py",
    "orchestrator/artifact_registry/registry.py",
    "orchestrator/state_machine/runner.py",
    "orchestrator/routers/skill_router.py",
    "orchestrator/checkpoint_manager/checkpoint.py",
    "templates/SKILL.md.template",
]


SKILL_REQUIRED_FILES = [
    "SKILL.md", "agents/openai.yaml",
    "scripts/.gitkeep", "references/.gitkeep",
    "assets/.gitkeep", "examples/.gitkeep",
]


def validate() -> dict:
    """Run all checks. Returns {'ok': bool, 'issues': list[str], 'stats': dict}"""
    issues = []
    stats = {}

    # 1. Root files
    missing_root = [f for f in REQUIRED_ROOT_FILES if not (REPO_ROOT / f).exists()]
    if missing_root:
        issues.append(f"MISSING_ROOT_FILES: {missing_root}")
    stats["root_files_ok"] = len(REQUIRED_ROOT_FILES) - len(missing_root)

    # 2. JSON parseability
    for jf in REPO_ROOT.rglob("*.json"):
        try:
            json.loads(jf.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            issues.append(f"INVALID_JSON: {jf.relative_to(REPO_ROOT)} — {e}")

    # YAML parseability (skip templates — they contain Mustache {{}})
    for yf in REPO_ROOT.rglob("*.yaml"):
        if '.venv' in str(yf) or 'templates' in str(yf):
            continue
        try:
            yaml.safe_load(yf.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            issues.append(f"INVALID_YAML: {yf.relative_to(REPO_ROOT)} — {e}")

    # 3. Skill file completeness
    skills_dir = REPO_ROOT / ".agents" / "skills"
    skill_dirs = sorted(d for d in skills_dir.iterdir() if d.is_dir() and d.name[:1] in ("S", "Q"))
    stats["skill_count"] = len(skill_dirs)

    incomplete_skills = []
    for skill_dir in skill_dirs:
        missing = []
        for required in SKILL_REQUIRED_FILES:
            if required == "scripts/.gitkeep":
                # scripts/ can have .py files instead of .gitkeep
                has_scripts = any(f.suffix == ".py" for f in (skill_dir / "scripts").glob("*")) if (skill_dir / "scripts").exists() else False
                if not has_scripts and not (skill_dir / ".gitkeep").exists():
                    pass  # allow empty
                if not (skill_dir / required).exists() and not has_scripts:
                    missing.append(required)
            elif not (skill_dir / required).exists():
                missing.append(required)
        if missing:
            incomplete_skills.append(f"{skill_dir.name}: missing {missing}")

    if incomplete_skills:
        issues.append(f"INCOMPLETE_SKILLS ({len(incomplete_skills)}): {incomplete_skills[:5]}")
    stats["skills_complete"] = stats["skill_count"] - len(incomplete_skills)

    # 4. Cross-file consistency: gates ↔ stage_map
    if (REPO_ROOT / "configs/qa_policy.json").exists():
        qa_policy = json.loads((REPO_ROOT / "configs/qa_policy.json").read_text(encoding="utf-8"))
        qa_gates = {g["gate"] for g in qa_policy.get("stage_gate_qa_requirements", [])}
    else:
        qa_gates = set()

    if (REPO_ROOT / "orchestrator/state_machine/gates.yaml").exists():
        gates_yaml = yaml.safe_load((REPO_ROOT / "orchestrator/state_machine/gates.yaml").read_text(encoding="utf-8"))
        yaml_gate_ids = {g["id"] for g in gates_yaml.get("gates", [])}
    else:
        yaml_gate_ids = set()

    # Require qa_policy gates ⊆ yaml gates and vice versa
    if qa_gates and yaml_gate_ids:
        only_in_qa = qa_gates - yaml_gate_ids
        only_in_yaml = yaml_gate_ids - qa_gates
        if only_in_qa:
            issues.append(f"GATE_MISMATCH: gates in qa_policy but not in gates.yaml: {only_in_qa}")
        if only_in_yaml:
            issues.append(f"GATE_MISMATCH: gates in gates.yaml but not in qa_policy: {only_in_yaml}")
    stats["gates_consistent"] = not bool(qa_gates and yaml_gate_ids and (qa_gates != yaml_gate_ids))

    # 5. State machine: ensure transitions are valid
    trans_path = REPO_ROOT / "orchestrator/state_machine/transitions.yaml"
    states_path = REPO_ROOT / "orchestrator/state_machine/states.yaml"
    if trans_path.exists() and states_path.exists():
        trans = yaml.safe_load(trans_path.read_text(encoding="utf-8"))
        states = yaml.safe_load(states_path.read_text(encoding="utf-8"))
        state_names = set(states.get("states", []))
        for t in trans.get("transitions", []):
            frm = t.get("from", "")
            to = t.get("to", "")
            if frm not in state_names:
                issues.append(f"STATE_NOT_DEFINED: transition from '{frm}' — not in states.yaml")
            if to not in state_names:
                issues.append(f"STATE_NOT_DEFINED: transition to '{to}' — not in states.yaml")
        # Check terminal / blocked paths
        if "BLOCKED" not in state_names:
            issues.append("STATE_MISSING: BLOCKED state not in states.yaml")
        if "FAILED" not in state_names:
            issues.append("STATE_MISSING: FAILED state not in states.yaml")
        # Check has transitions to BLOCKED
        has_blocked_to = any(t.get("to") == "BLOCKED" for t in trans.get("transitions", []))
        has_blocked_from = any(t.get("from") == "BLOCKED" for t in trans.get("transitions", []))
        if not has_blocked_to:
            issues.append("STATE_MISSING: no transition TO BLOCKED state")
        if not has_blocked_from:
            issues.append("STATE_MISSING: no transition FROM BLOCKED state (recovery path)")
    stats["state_machine_valid"] = not any("STATE_" in i for i in issues)

    # 6. Skills manifest ↔ directories
    manifest = json.loads((REPO_ROOT / "configs/skills_manifest.json").read_text(encoding="utf-8"))
    manifest_ids = {s["id"] for s in manifest}
    dir_ids = {d.name[:3] for d in skill_dirs}
    only_manifest = manifest_ids - dir_ids
    only_dirs = dir_ids - manifest_ids
    if only_manifest:
        issues.append(f"MANIFEST_MISMATCH: skills in manifest but not on disk: {only_manifest}")
    if only_dirs:
        issues.append(f"MANIFEST_MISMATCH: skills on disk but not in manifest: {only_dirs}")
    stats["manifest_dirs_match"] = not (only_manifest or only_dirs)

    # 7. Deterministic adapter coverage
    try:
        from orchestrator.skill_adapters import BUSINESS_ADAPTERS, QA_ADAPTERS, QA_REPORT_FILES

        business_ids = {s["id"] for s in manifest if s["id"].startswith("S")}
        qa_ids = {s["id"] for s in manifest if s["id"].startswith("Q")}
        missing_business = sorted(business_ids - set(BUSINESS_ADAPTERS))
        missing_qa = sorted(qa_ids - set(QA_ADAPTERS))
        if missing_business:
            issues.append(f"ADAPTER_MISSING: business adapters not implemented: {missing_business}")
        if missing_qa:
            issues.append(f"ADAPTER_MISSING: QA adapters not implemented: {missing_qa}")
        stats["business_adapter_coverage"] = f"{len(business_ids) - len(missing_business)}/{len(business_ids)}"
        stats["qa_adapter_coverage"] = f"{len(qa_ids) - len(missing_qa)}/{len(qa_ids)}"
        qa_output_mismatches = []
        for skill in manifest:
            if not skill["id"].startswith("Q"):
                continue
            expected_outputs = [o for o in skill.get("outputs", []) if o.endswith(".json")]
            registered = QA_REPORT_FILES.get(skill["id"])
            if expected_outputs and registered not in expected_outputs:
                qa_output_mismatches.append(f"{skill['id']}: adapter writes {registered}, manifest expects {expected_outputs}")
        if qa_output_mismatches:
            issues.append(f"QA_OUTPUT_MISMATCH ({len(qa_output_mismatches)}): {qa_output_mismatches}")
        stats["qa_output_files_match"] = len(qa_output_mismatches) == 0
    except Exception as e:
        issues.append(f"ADAPTER_IMPORT_FAILED: {e}")
        stats["business_adapter_coverage"] = "error"
        stats["qa_adapter_coverage"] = "error"
        stats["qa_output_files_match"] = False

    # 8. Skill spec / openai.yaml / manifest consistency
    manifest_by_id = {s["id"]: s for s in manifest}
    skill_spec_issues = []
    for skill_dir in skill_dirs:
        skill_id = skill_dir.name[:3]
        skill_spec = skill_dir / "SKILL.md"
        openai_yaml = skill_dir / "agents" / "openai.yaml"

        if skill_id not in manifest_by_id:
            continue

        if skill_spec.exists():
            text = skill_spec.read_text(encoding="utf-8")
            if f"Skill ID: {skill_id}" not in text:
                skill_spec_issues.append(f"{skill_id}: SKILL.md missing matching Skill ID")
            stage = manifest_by_id[skill_id].get("stage")
            if stage and f"Stage: {stage}" not in text:
                skill_spec_issues.append(f"{skill_id}: SKILL.md stage does not match manifest ({stage})")
            for output in manifest_by_id[skill_id].get("outputs", []):
                if output.endswith("/") or "*" in output:
                    continue
                if output not in text:
                    skill_spec_issues.append(f"{skill_id}: SKILL.md missing expected output {output}")
                    break

        if openai_yaml.exists():
            openai_data = yaml.safe_load(openai_yaml.read_text(encoding="utf-8")) or {}
            display_name = openai_data.get("interface", {}).get("display_name", "")
            if not display_name.startswith(skill_id):
                skill_spec_issues.append(f"{skill_id}: agents/openai.yaml display_name does not start with skill id")
            policy = openai_data.get("policy", {})
            if "allow_implicit_invocation" not in policy:
                skill_spec_issues.append(f"{skill_id}: agents/openai.yaml missing policy.allow_implicit_invocation")

    if skill_spec_issues:
        issues.append(f"SKILL_SPEC_MISMATCH ({len(skill_spec_issues)}): {skill_spec_issues[:8]}")
    stats["skill_specs_consistent"] = len(skill_spec_issues) == 0

    # 9. QA policy references
    if (REPO_ROOT / "configs/qa_policy.json").exists():
        qa_policy = json.loads((REPO_ROOT / "configs/qa_policy.json").read_text(encoding="utf-8"))
        policy_issues = []
        for binding in qa_policy.get("skill_qa_bindings", []):
            if binding.get("skill") not in manifest_ids:
                policy_issues.append(f"unknown skill in binding: {binding.get('skill')}")
            for qa_id in binding.get("required_qa", []):
                if qa_id not in manifest_ids:
                    policy_issues.append(f"unknown QA in binding: {qa_id}")
        for gate in qa_policy.get("stage_gate_qa_requirements", []):
            for qa_id in gate.get("required_qa", []):
                if qa_id not in manifest_ids:
                    policy_issues.append(f"unknown QA in gate requirement: {qa_id}")
        if policy_issues:
            issues.append(f"QA_POLICY_MISMATCH ({len(policy_issues)}): {policy_issues[:8]}")
        stats["qa_policy_refs_valid"] = len(policy_issues) == 0

    # Summary
    return {
        "ok": len(issues) == 0,
        "issues": issues,
        "stats": stats,
    }


def main():
    result = validate()
    print("=" * 55)
    print("  Codex SCI Review Agent — Repo Validator")
    print("=" * 55)
    print()
    for k, v in result["stats"].items():
        icon = "✓" if v else "✗"
        print(f"  {icon} {k}: {v}")
    print()
    if result["issues"]:
        print(f"  Issues ({len(result['issues'])}):")
        for i, issue in enumerate(result["issues"], 1):
            print(f"    {i}. {issue[:200]}")
    else:
        print("  All checks passed ✓")
    print()
    print(f"  OVERALL: {'PASS' if result['ok'] else 'FAIL'}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
