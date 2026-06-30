#!/usr/bin/env python3
"""Smoke-test the Gate 1 preparation chain: S01 -> S02 -> S03."""

from datetime import datetime, timezone
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from orchestrator.artifact_registry.registry import ArtifactRegistry
from run_review import _load_skill_function, _register_runners

ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
SCHEMA_DIR = PROJECT_ROOT / "schemas"


def main() -> int:
    _register_runners()
    run_id = "smoke-gate1-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    registry = ArtifactRegistry(ARTIFACTS_DIR, SCHEMA_DIR)

    topic = (
        "角膜屏障障碍在医源性术后干眼中的作用及机制，覆盖屈光手术、"
        "白内障手术和角膜移植后的紧密连接、黏蛋白层、炎症和神经损伤。"
    )

    for stage in ["stage-1", "stage-2", "stage-3", "stage-4", "qa"]:
        (ARTIFACTS_DIR / f"run-{run_id}" / stage).mkdir(parents=True, exist_ok=True)

    steps = [
        ("S01", lambda fn: fn(run_id, {"research_direction": topic, "constraints": {}}, registry)),
        ("S02", lambda fn: fn(run_id, registry=registry)),
        ("S03", lambda fn: fn(run_id, registry=registry)),
    ]

    for skill_id, caller in steps:
        fn, err = _load_skill_function(skill_id)
        if err:
            print(f"{skill_id}: LOAD FAILED - {err}")
            return 1
        result = caller(fn)
        status = result.get("status")
        print(f"{skill_id}: {status}")
        if status != "success":
            print(f"Reason: {result.get('reason', 'unknown')}")
            return 1

    required = [
        ARTIFACTS_DIR / f"run-{run_id}" / "stage-1" / "project_brief.json",
        ARTIFACTS_DIR / f"run-{run_id}" / "stage-1" / "candidate_questions.csv",
        ARTIFACTS_DIR / f"run-{run_id}" / "stage-1" / "search_plan.json",
        ARTIFACTS_DIR / f"run-{run_id}" / "stage-1" / "db_queries" / "pubmed.txt",
    ]
    missing = [str(path.relative_to(PROJECT_ROOT)) for path in required if not path.exists()]
    if missing:
        print("Missing smoke artifacts:")
        for item in missing:
            print(f"  - {item}")
        return 1

    print(f"Smoke PASS: artifacts/run-{run_id}/stage-1")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
