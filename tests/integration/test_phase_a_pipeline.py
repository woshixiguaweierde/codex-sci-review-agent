"""
端到端集成测试：Phase A MVP 全程（S01 → S03 → S05 → S07 → S10 → S13 → S14 + Q02）

使用 importlib 直接从 absolute paths 加载 skill scripts。
"""

import importlib.util
import json
import shutil
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from orchestrator.artifact_registry.registry import ArtifactRegistry
from orchestrator.state_machine.runner import StateMachine
from orchestrator.routers.skill_router import SkillRouter
from orchestrator.planners.execution_planner import Planner

ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
SCHEMA_DIR = PROJECT_ROOT / "schemas"
SKILLS_ROOT = PROJECT_ROOT / ".agents" / "skills"


def _load_skill_func(skill_dir_name: str, module_file: str, func_name: str):
    """Load a function from a skill script by absolute path."""
    script_path = SKILLS_ROOT / skill_dir_name / "scripts" / module_file
    if not script_path.exists():
        raise FileNotFoundError(f"Script not found: {script_path}")

    spec = importlib.util.spec_from_file_location(
        f"{skill_dir_name}.{module_file.replace('.py','')}", str(script_path)
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return getattr(module, func_name)


def run_full_pipeline():
    tmp = Path(tempfile.mkdtemp(prefix="test_integ_"))
    registry = ArtifactRegistry(tmp, SCHEMA_DIR)
    run_id = "INT-TEST-20260624"

    for s in ["stage-1", "stage-2", "stage-3", "stage-4", "qa"]:
        (tmp / f"run-{run_id}" / s).mkdir(parents=True, exist_ok=True)

    print("=" * 60)
    print("Phase A MVP Integration Test")
    print("=" * 60)

    passed = 0
    failed = 0

    # ---- S01 ----
    print("\n--- S01: Topic Scope Builder ---")
    try:
        s01_build = _load_skill_func("S01-topic-scope-builder", "build.py", "build")
        r = s01_build(run_id, {
            "research_direction": "Non-coding RNAs in VSMC phenotypic switching and atherosclerosis",
            "constraints": {"databases": ["PubMed", "Web of Science"]},
        }, registry)
        assert r["status"] == "success"
        assert registry.get_json(run_id, "stage-1", "project_brief.json") is not None
        print(f"  ✓ {r['project_brief']['review_type']} — {r['project_brief']['primary_question'][:80]}...")
        passed += 1
    except Exception as e:
        print(f"  ✗ FAILED: {e}")
        import traceback; traceback.print_exc()
        failed += 1

    # ---- S03 ----
    print("\n--- S03: Search Query Generator ---")
    try:
        s03_run = _load_skill_func("S03-search-query-generator", "generate_queries.py", "run")
        r = s03_run(run_id, registry=registry)
        assert r["status"] == "success"
        queries_dir = tmp / f"run-{run_id}" / "stage-1" / "db_queries"
        qfs = list(queries_dir.glob("*.txt"))
        print(f"  ✓ {len(qfs)} DB queries: {[f.stem for f in qfs]}")
        passed += 1
    except Exception as e:
        print(f"  ✗ FAILED: {e}")
        import traceback; traceback.print_exc()
        failed += 1

    # ---- S05 ----
    print("\n--- S05: Dedup & Screening Prep ---")
    try:
        # Write mock data to registry's actual root (scripts use ARTIFACTS_DIR at module level)
        raw_dir = registry.root / f"run-{run_id}" / "stage-1" / "raw_exports"
        raw_dir.mkdir(parents=True, exist_ok=True)
        (raw_dir / "pubmed.ris").write_text(_mock_ris(50), encoding="utf-8")
        (raw_dir / "wos.csv").write_text(_mock_csv(30), encoding="utf-8")

        # Also write to tmp (where registry is backed)
        raw_dir2 = tmp / f"run-{run_id}" / "stage-1" / "raw_exports"
        raw_dir2.mkdir(parents=True, exist_ok=True)
        (raw_dir2 / "pubmed.ris").write_text(_mock_ris(50), encoding="utf-8")
        (raw_dir2 / "wos.csv").write_text(_mock_csv(30), encoding="utf-8")

        # Patch the module-level ARTIFACTS_DIR in dedup.py
        import agents.skills.S05_dedup_screening_prep.scripts.dedup as dedup_mod
        dedup_mod.ARTIFACTS_DIR = tmp

        from agents.skills.S05_dedup_screening_prep.scripts.dedup import run as s05_run
        r = s05_run(run_id, registry)
        assert r["status"] == "success"
        assert r["record_count"] > 0
        print(f"  ✓ {r['record_count']} unique records (removed {r['dedup_removed']})")
        passed += 1
    except Exception as e:
        print(f"  ✗ FAILED: {e}")
        import traceback; traceback.print_exc()
        failed += 1

    # ---- S07 ----
    print("\n--- S07: Zotero Intake Manager ---")
    try:
        s07_run = _load_skill_func("S07-zotero-intake-manager", "zotero_import.py", "run")
        r = s07_run(run_id, registry=registry)
        assert r["status"] == "success"
        assert registry.get_text(run_id, "stage-2", "zotero_import.ris") is not None
        print(f"  ✓ {r['items_count']} items in RIS, mode={r['mode']}")
        passed += 1
    except Exception as e:
        print(f"  ✗ FAILED: {e}")
        import traceback; traceback.print_exc()
        failed += 1

    # ---- S10 ----
    print("\n--- S10: Evidence Matrix Builder ---")
    try:
        cards_dir = tmp / f"run-{run_id}" / "stage-2" / "study_cards"
        cards_dir.mkdir(parents=True, exist_ok=True)
        for i in range(1, 9):
            (cards_dir / f"card_{i:03d}.json").write_text(json.dumps(_mock_card(i), indent=2), encoding="utf-8")

        s10_run = _load_skill_func("S10-evidence-matrix-builder", "build_matrix.py", "run")
        r = s10_run(run_id, registry)
        assert r["status"] == "success"
        assert r["row_count"] >= 5
        print(f"  ✓ {r['row_count']} rows, quality={r['quality_score']['score']}/100")
        passed += 1
    except Exception as e:
        print(f"  ✗ FAILED: {e}")
        import traceback; traceback.print_exc()
        failed += 1

    # ---- S13 ----
    print("\n--- S13: Narrative Spine Designer ---")
    try:
        (tmp / f"run-{run_id}" / "stage-2" / "consensus_map.md").write_text("## Consensus\n- Key: ncRNAs regulate VSMC\n## Gaps\n- Stage-specific roles", encoding="utf-8")
        (tmp / f"run-{run_id}" / "stage-2" / "conflict_clusters.json").write_text("[]", encoding="utf-8")
        (tmp / f"run-{run_id}" / "stage-2" / "benchmark_notes.md").write_text("## Benchmark\n- NRC 2024: miRNAs only", encoding="utf-8")

        s13_run = _load_skill_func("S13-narrative-spine-designer", "design_spine.py", "run")
        r = s13_run(run_id, registry)
        assert r["status"] == "success"
        assert "Central Thesis" in (registry.get_text(run_id, "stage-3", "narrative_spine.md") or "")
        print(f"  ✓ {r['archetype']}, {r['thesis_points']} thesis points, strength={r['thesis_strength']}")
        passed += 1
    except Exception as e:
        print(f"  ✗ FAILED: {e}")
        import traceback; traceback.print_exc()
        failed += 1

    # ---- S14 ----
    print("\n--- S14: Outline Architect ---")
    try:
        s14_run = _load_skill_func("S14-outline-architect", "build_outline.py", "run")
        r = s14_run(run_id, registry)
        assert r["status"] == "success"
        outline = registry.get_json(run_id, "stage-3", "outline_graph.json")
        assert outline and len(outline.get("nodes", [])) > 0
        print(f"  ✓ {r['section_count']} sections, ~{r['total_estimated_words']} words")
        passed += 1
    except Exception as e:
        print(f"  ✗ FAILED: {e}")
        import traceback; traceback.print_exc()
        failed += 1

    # ---- Q02 ----
    print("\n--- Q02: Evidence-Claim Verifier ---")
    try:
        mock_section = tmp / f"run-{run_id}" / "stage-3" / "01_introduction.md"
        mock_section.write_text("""
## Results
lncRNA-Test1 increases VSMC proliferation by 40% (p<0.01).
lncRNA-Test2 upregulates contractile marker expression.
An unsupported claim that miR-XYZ cures atherosclerosis lacks backing.
""", encoding="utf-8")

        q02_run = _load_skill_func("Q02-evidence-claim-verifier", "verify.py", "run")
        r = q02_run(run_id, str(mock_section), registry)
        print(f"  ✓ Status: {r['status']}, {len(r.get('findings', []))} findings")
        if r.get("findings"):
            for f in r["findings"][:2]:
                print(f"    [{f['severity']}] {f['message'][:100]}...")
        passed += 1
    except Exception as e:
        print(f"  ✗ FAILED: {e}")
        import traceback; traceback.print_exc()
        failed += 1

    # ---- Planner ----
    print("\n--- Planner: MVP Plan ---")
    try:
        sm = StateMachine(
            states_path=PROJECT_ROOT / "orchestrator/state_machine/states.yaml",
            transitions_path=PROJECT_ROOT / "orchestrator/state_machine/transitions.yaml",
            gates_path=PROJECT_ROOT / "orchestrator/state_machine/gates.yaml",
        )
        router = SkillRouter(
            manifest_path=PROJECT_ROOT / "configs/skills_manifest.json",
            artifact_registry=registry,
        )
        planner = Planner(sm, router, registry)
        plan = planner.plan_mvp(run_id)
        assert plan.total_steps == 7
        print(f"  ✓ MVP Plan: {plan.total_steps} steps, gates at {plan.gate_stops}")
        print(f"  ✓ {' → '.join(s['skill_id'] for s in plan.steps)}")
        passed += 1
    except Exception as e:
        print(f"  ✗ FAILED: {e}")
        import traceback; traceback.print_exc()
        failed += 1

    total = passed + failed
    print(f"\n{'=' * 60}")
    print(f"Integration Test: {passed}/{total} passed")
    if failed:
        print(f"  FAILED: {failed}")
    else:
        print(f"  ALL PASSED ✓")
    print(f"{'=' * 60}")

    shutil.rmtree(tmp)
    return passed == total


def _mock_ris(count: int) -> str:
    lines = []
    for i in range(1, count + 1):
        lines.extend([
            f"TY  - JOUR",
            f"TI  - lncRNA-Test{i} regulates VSMC phenotypic switching",
            f"AU  - Author{i} A",
            f"AU  - Author{i} B",
            f"PY  - {2020 + i % 6}",
            f"DO  - 10.1234/test.{i:03d}",
            f"JO  - J Vasc Biol",
            f"AB  - ncRNAs play critical roles in vascular SMC phenotypic switching...",
            f"ER  - ",
            f"",
        ])
    return "\n".join(lines)


def _mock_csv(count: int) -> str:
    lines = ["Title,Authors,Year,DOI,Journal,Abstract"]
    for i in range(count):
        lines.append(f'"lncRNA-Test{i+100} in VSMC","Author{i} C",{2021+i%5},10.1234/test.{i+100:03d},"J Vasc Biol","Abstract {i}"')
    return "\n".join(lines)


def _mock_card(i: int) -> dict:
    return {
        "source_id": f"doi:10.1234/test.{i:03d}",
        "citation_key": f"Author{i}_2025",
        "study_type": "in_vitro" if i % 2 == 0 else "in_vivo",
        "population_model": "Human primary VSMCs" if i % 2 == 0 else "ApoE-/- mice",
        "model_system": f"VSMC model {i}",
        "intervention_exposure": f"lncRNA-Test{i}",
        "comparator": "siRNA control",
        "primary_outcomes": ["Proliferation", "Migration"],
        "key_findings": [
            {"finding": f"lncRNA-Test{i} increases VSMC proliferation by {30+i*5}% (p<0.01)", "support": f"Fig {i}A"},
            {"finding": f"lncRNA-Test{i} acts as ceRNA for miR-{i}00", "support": f"Fig {i}C"},
        ],
        "mechanistic_insights": [f"ceRNA for miR-{i}00"],
        "limitations": ["Single timepoint"],
        "limitations_sources": ["Small sample size"],
        "relevance_score": 4 if i <= 6 else 2,
        "review_relevance": 4 if i <= 6 else 2,
        "fulltext_verified": True,
        "doi": f"10.1234/test.{i:03d}",
        "pmid": f"3000000{i}",
        "year": 2025,
        "journal": "J Vasc Biol",
        "authors": f"Author{i} A, Author{i} B",
        "title": f"lncRNA-Test{i} regulates VSMC phenotype via ceRNA mechanism",
    }


if __name__ == "__main__":
    success = run_full_pipeline()
    sys.exit(0 if success else 1)
