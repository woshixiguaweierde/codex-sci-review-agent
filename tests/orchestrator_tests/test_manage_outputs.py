import importlib.util
import sys
from pathlib import Path


MODULE_PATH = Path(__file__).resolve().parents[2] / "scripts" / "manage_outputs.py"
SPEC = importlib.util.spec_from_file_location("manage_outputs", MODULE_PATH)
manage_outputs = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = manage_outputs
SPEC.loader.exec_module(manage_outputs)


def write_summary(run_dir, run_id, mode, status="completed", stage="DONE"):
    run_dir.mkdir(parents=True)
    run_dir.joinpath("run_summary.md").write_text(
        "\n".join(
            [
                "# Run Summary",
                "",
                f"Run ID: `{run_id}`",
                f"Status: `{status}`",
                f"Current stage: `{stage}`",
                f"Mode: `{mode}`",
            ]
        )
        + "\n",
        encoding="utf-8",
    )


def test_refresh_outputs_selects_latest_completed_runs(tmp_path):
    repo = tmp_path
    (repo / "artifacts").mkdir()
    (repo / "outputs").mkdir()
    (repo / "outputs" / "INDEX.md").write_text(
        "Current validated hybrid run: `run-demo-happy-old`\n"
        "Current validated deterministic run: `run-demo-happy-old`\n",
        encoding="utf-8",
    )
    write_summary(repo / "artifacts" / "run-demo-happy-20260101T000000Z", "demo-happy-20260101T000000Z", "deterministic")
    write_summary(repo / "artifacts" / "run-demo-happy-20260101T000001Z", "demo-happy-20260101T000001Z", "hybrid")
    write_summary(repo / "artifacts" / "run-demo-happy-20260101T000002Z", "demo-happy-20260101T000002Z", "hybrid", status="blocked", stage="S10")

    assert manage_outputs.refresh_outputs(repo) == 0

    assert (repo / "outputs" / "latest-demo-run").readlink() == Path("../artifacts/run-demo-happy-20260101T000000Z")
    assert (repo / "outputs" / "latest-live-smoke").readlink() == Path("../artifacts/run-demo-happy-20260101T000001Z")
    index = (repo / "outputs" / "INDEX.md").read_text(encoding="utf-8")
    assert "Current validated hybrid run: `run-demo-happy-20260101T000001Z`" in index
    assert "Current validated deterministic run: `run-demo-happy-20260101T000000Z`" in index


def test_prune_artifacts_preserves_raw_retrieval_exports(tmp_path):
    repo = tmp_path
    (repo / "artifacts").mkdir()
    (repo / "outputs").mkdir()
    for index in range(4):
        run = repo / "artifacts" / f"run-demo-happy-20260101T00000{index}Z"
        (run / "stage-1").mkdir(parents=True)
        if index == 0:
            (run / "stage-1" / "raw_exports_pubmed.ris").write_text("TY  - JOUR\n", encoding="utf-8")

    assert manage_outputs.prune_artifacts(repo, keep=1, dry_run=False) == 0

    assert (repo / "artifacts" / "run-demo-happy-20260101T000000Z").exists()
    assert (repo / "artifacts" / "run-demo-happy-20260101T000003Z").exists()
    assert not (repo / "artifacts" / "run-demo-happy-20260101T000001Z").exists()
