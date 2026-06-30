from pathlib import Path

import pytest

from orchestrator.artifact_registry.registry import ArtifactRegistry
from orchestrator.artifact_registry.registry_v2 import ArtifactRegistryV2
from orchestrator.checkpoint_manager.checkpoint import CheckpointManager
from orchestrator.orchestrator import Orchestrator
from orchestrator.routers.skill_router import SkillRouter
from orchestrator.runtime_v2 import DEFAULT_REVIEW_TOPIC, ReviewOrchestratorV2, run_mvp_demo
from orchestrator.state_machine.runner import StateMachine
from orchestrator.skill_adapters import AdapterContext, run_business_adapter
from run_review import build_parser, doctor_report, _summary


PROJECT_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def isolate_runtime_artifacts(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_REVIEW_ARTIFACTS_ROOT", str(tmp_path / "runtime_artifacts"))


def runtime_run_dir(manifest: dict) -> Path:
    return Path(manifest["artifacts_root"]) / f"run-{manifest['run_id']}"


def test_runtime_v2_happy_path_completes_with_real_adapters():
    manifest = run_mvp_demo("happy")

    assert manifest["status"] == "completed"
    assert manifest["current_stage"] == "DONE"
    assert Path(manifest["artifacts_root"]).name == "runtime_artifacts"
    assert not any(event["type"] == "skill_failed" for event in manifest["events"])
    assert any(result["qa_id"] == "Q02" and result["status"] == "pass" for result in manifest["qa_results"])
    assert any(result["qa_id"] == "Q03" and result["status"] == "pass" for result in manifest["qa_results"])


def test_runtime_v2_qa_report_files_match_manifest_outputs():
    manifest = run_mvp_demo("happy")
    qa_dir = runtime_run_dir(manifest) / "qa"

    expected = {
        "qa_citation_integrity.json",
        "qa_evidence_claim.json",
        "qa_screening_consistency.json",
        "qa_structure_balance.json",
        "qa_visual_consistency.json",
        "qa_journal_compliance.json",
    }

    assert expected.issubset({path.name for path in qa_dir.iterdir()})


def test_runtime_v2_writes_human_readable_run_summary():
    manifest = run_mvp_demo("happy")
    run_dir = runtime_run_dir(manifest)
    summary = run_dir / "run_summary.md"

    text = summary.read_text(encoding="utf-8")

    assert summary.exists()
    assert "Current QA Reports" in text
    assert "Full-Text Quality" in text
    assert "Abstract-only:" in text
    assert "stable `qa/*.json` links" in text
    assert "Q02: pass" in text
    assert f"Topic: {DEFAULT_REVIEW_TOPIC}" in text


def test_runtime_v2_writes_manifest_and_can_resume_blocked_run():
    manifest = run_mvp_demo("fail-q03")
    run_dir = runtime_run_dir(manifest)

    resumed = run_mvp_demo("fail-q03", resume_run_id=manifest["run_id"])

    assert (run_dir / "run_manifest.json").exists()
    assert resumed["run_id"] == manifest["run_id"]
    assert resumed["status"] == "blocked"
    assert any(event["type"] == "run_resumed" for event in resumed["events"])


def test_runtime_v2_human_gate_blocks_until_approval():
    manifest = run_mvp_demo("happy", live_options={"require_human_gates": True})
    run_dir = runtime_run_dir(manifest)
    review_text = (run_dir / "gate_GATE_1_review.md").read_text(encoding="utf-8")
    status = _summary(manifest)

    assert manifest["status"] == "blocked"
    assert manifest["current_stage"] == "GATE_1"
    assert "Human approval required at GATE_1" in manifest["block_reason"]
    assert (run_dir / "gate_GATE_1_review.md").exists()
    assert "## Key Artifacts" in review_text
    assert "stage-1/screening_pack.csv" in review_text
    assert status["gate_questions"]

    approved = ReviewOrchestratorV2().set_gate_approval(manifest["run_id"], "GATE_1")
    resumed = run_mvp_demo(
        "happy",
        live_options={"require_human_gates": True},
        resume_run_id=manifest["run_id"],
    )

    assert approved["gate_approvals"]["GATE_1"]["approved"] is True
    assert resumed["status"] == "blocked"
    assert resumed["current_stage"] == "GATE_2"
    gate2_review = (run_dir / "gate_GATE_2_review.md").read_text(encoding="utf-8")
    assert resumed["gate_approvals"]["GATE_1"]["approved"] is True
    assert "## Full-Text Quality" in gate2_review
    assert "JATS/TGZ:" in gate2_review
    assert any(
        event["type"] == "gate_approved"
        and event["data"]["gate"] == "GATE_1"
        and event["data"]["mode"] == "human_approval"
        for event in resumed["events"]
    )


def test_runtime_v2_gate_revise_and_stop_are_explicit_decisions():
    manifest = run_mvp_demo("happy", live_options={"require_human_gates": True})
    run_id = manifest["run_id"]

    revised = ReviewOrchestratorV2().set_gate_decision(run_id, "GATE_1", "revise", "tighten screening")
    stopped = ReviewOrchestratorV2().set_gate_decision(run_id, "GATE_1", "stop", "wrong topic")

    assert revised["status"] == "blocked"
    assert revised["gate_approvals"]["GATE_1"]["decision"] == "revise"
    assert revised["gate_approvals"]["GATE_1"]["note"] == "tighten screening"
    assert stopped["status"] == "stopped"
    assert stopped["gate_approvals"]["GATE_1"]["decision"] == "stop"
    assert "wrong topic" in stopped["block_reason"]


def test_runtime_v2_resume_start_index_retries_blocked_stage():
    orch = ReviewOrchestratorV2()
    orch.manifest = {"status": "blocked", "current_stage": "S09", "events": [{"type": "run_blocked"}]}

    assert orch.V4_CHAIN[orch._resume_start_index()] == "S09"


def test_registry_v2_versions_existing_files_after_resume(tmp_path):
    registry = ArtifactRegistryV2(tmp_path / "artifacts", PROJECT_ROOT / "schemas")
    registry.register("resume-version", "stage-1", "project_brief.json", {"a": 1}, producer="test")
    resumed_registry = ArtifactRegistryV2(tmp_path / "artifacts", PROJECT_ROOT / "schemas")

    path = resumed_registry.register("resume-version", "stage-1", "project_brief.json", {"a": 2}, producer="test")

    assert path.name == "project_brief.v2.json"


def test_runtime_v2_happy_path_writes_unit_level_grounding_artifacts():
    manifest = run_mvp_demo("happy")
    run_dir = runtime_run_dir(manifest)

    evidence_units = run_dir / "stage-2" / "evidence_units.json"
    evidence_matrix = run_dir / "stage-2" / "evidence_matrix.json"
    claim_graph = run_dir / "stage-3" / "claim_evidence_graph.json"

    assert evidence_units.exists()
    assert evidence_matrix.exists()
    assert claim_graph.exists()
    assert "evidence_unit_id" in evidence_units.read_text(encoding="utf-8")
    assert "evidence_matrix_row_id" in evidence_matrix.read_text(encoding="utf-8")
    assert "evidence_matrix_row_id" in claim_graph.read_text(encoding="utf-8")


def test_runtime_v2_happy_path_writes_submission_package_extras():
    manifest = run_mvp_demo("happy")
    stage4 = runtime_run_dir(manifest) / "stage-4"

    assert (stage4 / "journal_specific_checklist.md").exists()
    assert (stage4 / "highlights.md").exists()
    assert (stage4 / "graphical_abstract_caption.md").exists()
    assert (stage4 / "references_formatted.bib").exists()
    assert "evidence-traceable workflow" in (stage4 / "cover_letter.md").read_text(encoding="utf-8")


def test_runtime_v2_fail_q02_blocks_before_done():
    manifest = run_mvp_demo("fail-q02")

    assert manifest["status"] == "blocked"
    assert manifest["current_stage"] != "DONE"
    assert "Q02" in manifest["block_reason"]
    assert any(result["qa_id"] == "Q02" and result["blocking"] for result in manifest["qa_results"])


def test_runtime_v2_fail_q03_blocks_before_done():
    manifest = run_mvp_demo("fail-q03")

    assert manifest["status"] == "blocked"
    assert manifest["current_stage"] != "DONE"
    assert "Q03" in manifest["block_reason"]
    assert any(result["qa_id"] == "Q03" and result["blocking"] for result in manifest["qa_results"])


def test_unknown_business_adapter_fails_closed(tmp_path):
    registry = ArtifactRegistryV2(tmp_path / "artifacts", PROJECT_ROOT / "schemas")
    ctx = AdapterContext(
        repo_root=PROJECT_ROOT,
        run_id="adapter-missing-test",
        manifest={"scenario": "happy"},
        registry=registry,
    )

    result = run_business_adapter("S99", ctx)

    assert result["status"] == "failed"
    assert result["blocking"] is True


def test_live_s03_preserves_explicit_pubmed_query(tmp_path):
    registry = ArtifactRegistryV2(tmp_path / "artifacts", PROJECT_ROOT / "schemas")
    run_id = "s03-pubmed-query"
    query = '("post-LASIK dry eye" OR "dry eye after LASIK") AND ("corneal nerve" OR "epithelial barrier")'
    registry.register(
        run_id,
        "stage-1",
        "project_brief.json",
        {"project_id": "demo-review", "research_question": "Test question?"},
        producer="test",
    )
    ctx = AdapterContext(
        repo_root=tmp_path,
        run_id=run_id,
        manifest={"mode": "hybrid", "project_id": "demo-review", "live_options": {"topic": query}},
        registry=registry,
    )

    result = run_business_adapter("S03", ctx)
    search_plan = registry.get_json(run_id, "stage-1", "search_plan.json")
    query_log = registry.get_text(run_id, "stage-1", "query_version_log.md")

    assert result["status"] == "success"
    assert search_plan["databases"][0]["query"] == query
    assert "Query Version Log" in query_log
    assert query in query_log


def test_primary_orchestrator_does_not_transition_on_failed_skill(tmp_path):
    def failing_executor(skill_id: str, run_id: str, stage: str) -> dict:
        return {"status": "failed", "reason": "synthetic adapter failure", "outputs": []}

    orch = Orchestrator(PROJECT_ROOT, failing_executor)
    orch.registry = ArtifactRegistry(tmp_path / "artifacts", PROJECT_ROOT / "schemas")
    orch.checkpoints = CheckpointManager(tmp_path / "checkpoints")
    orch.router.should_trigger = lambda *args, **kwargs: (True, "forced")
    orch.router.check_inputs_available = lambda *args, **kwargs: (True, [])
    orch.router.get_skill = lambda skill_id: {"qa_hooks": []}

    result = orch.step("primary-orch-fail", "SCOPING", "stage-1", "S01")

    assert result["status"] == "failed"
    assert result["to_state"] is None
    assert "synthetic adapter failure" in result["reason"]
    assert orch.checkpoints.last_state("primary-orch-fail") == "FAILED"


def test_registry_v2_register_file_versions_and_checksums(tmp_path):
    registry = ArtifactRegistryV2(tmp_path / "artifacts", PROJECT_ROOT / "schemas")
    source = tmp_path / "source.txt"
    source.write_text("v1", encoding="utf-8")

    first = registry.register_file("run-1", "stage-1", source, "external.txt", producer="test")
    source.write_text("v2", encoding="utf-8")
    second = registry.register_file("run-1", "stage-1", source, "external.txt", producer="test")

    info = registry.artifact_info("run-1", "stage-1", "external.txt")
    stable = registry.get_path("run-1", "stage-1", "external.txt")

    assert first.name == "external.v1.txt"
    assert second.name == "external.v2.txt"
    assert info["version"] == 2
    assert info["status"] == "current"
    assert stable.is_symlink()
    assert stable.resolve() == second.resolve()
    assert registry.verify_checksum("run-1", "stage-1", "external.txt")["valid"] is True
    versions = registry.artifact_versions("run-1", "stage-1", "external.txt")
    assert [v["version"] for v in versions] == [1, 2]
    assert [v["status"] for v in versions] == ["superseded", "current"]


def test_registry_v2_rejects_prefix_escape(tmp_path):
    registry = ArtifactRegistryV2(tmp_path / "artifacts", PROJECT_ROOT / "schemas")
    outside_with_prefix = tmp_path / "artifacts_evil" / "payload.txt"
    outside_with_prefix.parent.mkdir()
    outside_with_prefix.write_text("escape", encoding="utf-8")

    with pytest.raises(ValueError):
        registry._ensure_inside_root(outside_with_prefix)


def test_router_distinguishes_external_inputs_from_artifacts(tmp_path):
    registry = ArtifactRegistry(tmp_path / "artifacts", PROJECT_ROOT / "schemas")
    router = SkillRouter(PROJECT_ROOT / "configs/skills_manifest.json", registry)

    ok, missing = router.check_inputs_available("S01", "router-inputs", "stage-1")
    assert ok is True
    assert missing == []

    ok, missing = router.check_inputs_available("S03", "router-inputs", "stage-1")
    assert ok is False
    assert set(missing) == {"project_brief.json", "candidate_questions.csv"}


def test_state_machine_has_explicit_transitions_for_grouped_skills():
    sm = StateMachine(
        PROJECT_ROOT / "orchestrator/state_machine/states.yaml",
        PROJECT_ROOT / "orchestrator/state_machine/transitions.yaml",
        PROJECT_ROOT / "orchestrator/state_machine/gates.yaml",
    )

    assert sm.next("SEARCH_DESIGN", "S02_success") == "SEARCH_DESIGN"
    assert sm.next("SECTION_WRITING", "S16_success") == "SECTION_WRITING"
    assert sm.next("SECTION_WRITING", "S17_success") == "SECTION_WRITING"
    assert sm.next("SECTION_WRITING", "S18_success") == "SECTION_WRITING"
    assert sm.next("SECTION_WRITING", "S19_success") == "MANUSCRIPT_ASSEMBLY"
    assert sm.next("SUBMISSION_PACKAGING", "S23_success") == "SUBMISSION_PACKAGING"
    assert sm.next("SUBMISSION_PACKAGING", "S24_success") == "GATE_4"
    assert sm.next("SECTION_WRITING", "S16_S17_S18_S19_success") is None


def test_unified_cli_exposes_v2_commands():
    parser = build_parser()
    args = parser.parse_args(["new", "--topic", "corneal barrier", "--human-gates", "--extra-source", "crossref", "--wait-authorized-pdfs", "600"])

    assert args.command == "new"
    assert args.mode == "hybrid"
    assert args.topic == "corneal barrier"
    assert args.human_gates is True
    assert args.extra_sources == ["crossref"]
    assert args.wait_authorized_pdfs == 600

    approve = parser.parse_args(["approve", "run-1", "GATE_1", "--resume"])
    revise = parser.parse_args(["revise", "run-1", "GATE_1", "--note", "fix scope"])
    stop = parser.parse_args(["stop", "run-1", "GATE_1"])

    assert approve.resume is True
    assert revise.command == "revise"
    assert revise.note == "fix scope"
    assert stop.command == "stop"

    doctor = parser.parse_args(["doctor", "--skip-validator", "--production"])
    assert doctor.command == "doctor"
    assert doctor.skip_validator is True
    assert doctor.production is True


def test_doctor_report_surfaces_setup_status(tmp_path, monkeypatch):
    (tmp_path / "outputs").mkdir()
    (tmp_path / "artifacts").mkdir()
    for name, mode in [
        ("run-demo-happy-20260101T000000Z", "deterministic"),
        ("run-demo-happy-20260101T000001Z", "hybrid"),
    ]:
        run = tmp_path / "artifacts" / name
        run.mkdir()
        run.joinpath("run_summary.md").write_text(
            f"Run ID: `{name.removeprefix('run-')}`\n"
            "Status: `completed`\n"
            "Current stage: `DONE`\n"
            f"Mode: `{mode}`\n",
            encoding="utf-8",
        )
    (tmp_path / "outputs" / "INDEX.md").write_text(
        "Current validated hybrid run: `run-demo-happy-old`\n"
        "Current validated deterministic run: `run-demo-happy-old`\n",
        encoding="utf-8",
    )
    (tmp_path / "outputs" / "latest-demo-run").symlink_to("../artifacts/run-demo-happy-old")
    (tmp_path / "outputs" / "latest-live-smoke").symlink_to("../artifacts/run-demo-happy-old")
    (tmp_path / "data" / "authorized_fulltext").mkdir(parents=True)
    (tmp_path / "data" / "authorized_fulltext" / "paper.pdf").write_bytes(b"%PDF-test")
    monkeypatch.setenv("NCBI_EMAIL", "user@example.com")

    report = doctor_report(tmp_path, run_validator=False)

    assert report["checks"]["outputs"]["index"] is True
    assert report["checks"]["outputs"]["current"] is False
    assert any(note.startswith("refresh outputs") for note in report["notes"])
    assert report["checks"]["authorized_fulltext"]["pdf_count"] == 1
    assert report["checks"]["pubmed"]["email_present"] is True


def test_doctor_report_production_preflight_blocks_missing_credentials(tmp_path, monkeypatch):
    (tmp_path / "outputs").mkdir()
    (tmp_path / "outputs" / "INDEX.md").write_text(
        "Current validated hybrid run: `run-demo-happy-old`\n"
        "Current validated deterministic run: `run-demo-happy-old`\n",
        encoding="utf-8",
    )
    (tmp_path / "data" / "authorized_fulltext").mkdir(parents=True)
    monkeypatch.delenv("NCBI_EMAIL", raising=False)
    monkeypatch.delenv("NCBI_API_KEY", raising=False)
    monkeypatch.delenv("ZOTERO_API_KEY", raising=False)
    monkeypatch.delenv("ZOTERO_LIBRARY_ID", raising=False)

    report = doctor_report(tmp_path, run_validator=False, production=True)

    assert report["ok"] is False
    assert report["checks"]["production"]["ready"] is False
    assert any("NCBI_EMAIL" in item for item in report["checks"]["production"]["blockers"])
    assert any("Zotero" in item for item in report["checks"]["production"]["blockers"])
    assert any("NCBI_API_KEY" in item for item in report["checks"]["production"]["warnings"])
    assert any("authorized_fulltext" in item for item in report["checks"]["production"]["warnings"])


def test_doctor_report_loads_local_env_without_overriding_shell(tmp_path, monkeypatch):
    (tmp_path / "outputs").mkdir()
    (tmp_path / "outputs" / "INDEX.md").write_text("Current validated hybrid run: `x`\nCurrent validated deterministic run: `x`\n", encoding="utf-8")
    (tmp_path / ".env").write_text("NCBI_EMAIL=file@example.com\nNCBI_API_KEY=file-key\n", encoding="utf-8")
    monkeypatch.setenv("NCBI_EMAIL", "shell@example.com")
    monkeypatch.delenv("NCBI_API_KEY", raising=False)

    report = doctor_report(tmp_path, run_validator=False)

    assert report["checks"]["pubmed"]["email_present"] is True
    assert report["checks"]["pubmed"]["api_key_present"] is True
    assert __import__("os").environ["NCBI_EMAIL"] == "shell@example.com"


def test_live_production_threshold_failures_are_explicit():
    from scripts.live_production_check import threshold_failures

    failures = threshold_failures(
        {"records_retrieved": 4, "fulltext_verified": 1, "abstract_only_ratio": 0.75},
        min_records=10,
        min_fulltext=3,
        max_abstract_only_ratio=0.4,
    )

    assert any("records_retrieved" in item for item in failures)
    assert any("fulltext_verified" in item for item in failures)
    assert any("abstract_only_ratio" in item for item in failures)


def test_new_user_docs_exist():
    assert (PROJECT_ROOT / ".env.example").exists()
    assert (PROJECT_ROOT / "docs" / "quickstart_zh.md").exists()
    assert (PROJECT_ROOT / "docs" / "for_new_users.md").exists()
    assert (PROJECT_ROOT / "examples" / "demo_project" / "README.md").exists()


def test_gate_approval_blocks_when_required_artifacts_or_qa_are_missing(tmp_path):
    orch = Orchestrator(PROJECT_ROOT, lambda *_: {"status": "success"})
    orch.registry = ArtifactRegistry(tmp_path / "artifacts", PROJECT_ROOT / "schemas")
    orch.checkpoints = CheckpointManager(tmp_path / "checkpoints")
    orch.checkpoints.save("gate-missing", "GATE_1", orch.registry.root, {})

    result = orch.gate_approve("gate-missing", "GATE_1", approved=True)

    assert result["status"] == "blocked"
    assert result["next_state"] is None
    assert "Missing gate artifact" in result["reason"]
    assert orch.checkpoints.last_state("gate-missing") == "GATE_1"


def test_gate_approval_requires_current_gate_checkpoint(tmp_path):
    orch = Orchestrator(PROJECT_ROOT, lambda *_: {"status": "success"})
    orch.registry = ArtifactRegistry(tmp_path / "artifacts", PROJECT_ROOT / "schemas")
    orch.checkpoints = CheckpointManager(tmp_path / "checkpoints")
    orch.checkpoints.save("gate-wrong-state", "SEARCH_DESIGN", orch.registry.root, {})

    result = orch.gate_approve("gate-wrong-state", "GATE_1", approved=True)

    assert result["status"] == "blocked"
    assert "Current checkpoint state is SEARCH_DESIGN" in result["reason"]


def test_checkpoint_ids_are_unique_within_same_state(tmp_path):
    manager = CheckpointManager(tmp_path / "checkpoints")

    first = manager.save("same-run", "SCOPING", tmp_path / "artifacts", {})
    second = manager.save("same-run", "SCOPING", tmp_path / "artifacts", {})

    assert first != second
    assert len(manager.list_run_checkpoints("same-run")) == 2
