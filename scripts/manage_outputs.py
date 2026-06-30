#!/usr/bin/env python3
"""Maintain stable output links and prune old run artifacts."""

from __future__ import annotations

import argparse
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
INDEX_PATH = Path("outputs/INDEX.md")


@dataclass(frozen=True)
class RunSummary:
    path: Path
    run_id: str
    status: str
    current_stage: str
    mode: str

    @property
    def run_dir_name(self) -> str:
        return self.path.name


def _summary_value(text: str, key: str) -> str:
    match = re.search(rf"^{re.escape(key)}:\s+`?([^`\n]+)`?", text, re.MULTILINE)
    return match.group(1).strip() if match else ""


def iter_run_summaries(repo_root: Path = REPO_ROOT) -> list[RunSummary]:
    runs = []
    for path in sorted((repo_root / "artifacts").glob("run-*")):
        summary = path / "run_summary.md"
        if not summary.exists():
            continue
        text = summary.read_text(encoding="utf-8")
        runs.append(
            RunSummary(
                path=path,
                run_id=_summary_value(text, "Run ID"),
                status=_summary_value(text, "Status"),
                current_stage=_summary_value(text, "Current stage"),
                mode=_summary_value(text, "Mode"),
            )
        )
    return runs


def latest_completed_run(runs: list[RunSummary], modes: set[str]) -> RunSummary:
    candidates = [
        run
        for run in runs
        if run.status == "completed"
        and run.current_stage == "DONE"
        and run.mode in modes
        and run.run_dir_name.startswith("run-demo-happy-")
    ]
    if not candidates:
        raise SystemExit(f"No completed run found for modes: {', '.join(sorted(modes))}")
    return max(candidates, key=lambda run: run.run_dir_name)


def expected_link_target(run: RunSummary) -> str:
    return f"../artifacts/{run.run_dir_name}"


def refresh_outputs(repo_root: Path = REPO_ROOT, check: bool = False) -> int:
    runs = iter_run_summaries(repo_root)
    demo = latest_completed_run(runs, {"deterministic"})
    live = latest_completed_run(runs, {"hybrid", "live"})
    expected = {
        "latest-demo-run": demo,
        "latest-live-smoke": live,
    }

    issues = []
    for name, run in expected.items():
        link = repo_root / "outputs" / name
        target = expected_link_target(run)
        if check:
            if not link.is_symlink() or os.readlink(link) != target:
                issues.append(f"{link.relative_to(repo_root)} -> {target}")
            continue
        if link.exists() or link.is_symlink():
            if not link.is_symlink():
                raise SystemExit(f"Refusing to replace non-symlink: {link}")
            link.unlink()
        link.symlink_to(target)

    index = repo_root / INDEX_PATH
    text = index.read_text(encoding="utf-8")
    replacements = {
        r"Current validated hybrid(?:/live)? run: `run-[^`]+`": (
            f"Current validated hybrid run: `{live.run_dir_name}`"
        ),
        r"Current validated deterministic run: `run-[^`]+`": (
            f"Current validated deterministic run: `{demo.run_dir_name}`"
        ),
    }
    for pattern, replacement in replacements.items():
        new_text, count = re.subn(pattern, replacement, text)
        if count != 1:
            raise SystemExit(f"Could not update {INDEX_PATH}: {pattern}")
        text = new_text
    if check:
        current = index.read_text(encoding="utf-8")
        if current != text:
            issues.append(str(INDEX_PATH))
        if issues:
            print("outputs stale:")
            for issue in issues:
                print(f"- {issue}")
            return 1
        print("outputs current")
        return 0

    index.write_text(text, encoding="utf-8")
    print(f"latest-demo-run -> {expected_link_target(demo)}")
    print(f"latest-live-smoke -> {expected_link_target(live)}")
    print(f"updated {INDEX_PATH}")
    return 0


def _protected_run_dirs(repo_root: Path) -> set[Path]:
    protected = set()
    artifacts = repo_root / "artifacts"
    for link in (repo_root / "outputs").glob("*"):
        if not link.is_symlink():
            continue
        resolved = link.resolve()
        try:
            relative = resolved.relative_to(artifacts)
        except ValueError:
            continue
        if relative.parts:
            protected.add(artifacts / relative.parts[0])
    return protected


def _has_raw_retrieval_exports(run: Path) -> bool:
    return any((run / "stage-1").glob("raw_exports*"))


def prune_artifacts(repo_root: Path = REPO_ROOT, keep: int = 80, dry_run: bool = True) -> int:
    runs = sorted((repo_root / "artifacts").glob("run-*"), key=lambda path: path.name, reverse=True)
    protected = _protected_run_dirs(repo_root) | {run for run in runs if _has_raw_retrieval_exports(run)}
    keepers = set(runs[:keep]) | protected
    victims = [run for run in runs if run not in keepers]

    action = "would remove" if dry_run else "removed"
    print(f"{action} {len(victims)} old run directories; keeping {len(keepers)}")
    for run in victims:
        print(run.relative_to(repo_root))
        if not dry_run:
            shutil.rmtree(run)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    refresh = sub.add_parser("refresh", help="refresh latest output links and INDEX.md")
    refresh.add_argument("--check", action="store_true", help="only check, do not write")
    prune = sub.add_parser("prune", help="remove old artifacts/run-* directories")
    prune.add_argument("--keep", type=int, default=80, help="number of newest run dirs to keep")
    prune.add_argument("--apply", action="store_true", help="delete files; default is dry-run")
    args = parser.parse_args()

    if args.command == "refresh":
        return refresh_outputs(check=args.check)
    if args.command == "prune":
        # ponytail: dry-run by default; add retention policy config only if one keep count stops working.
        return prune_artifacts(keep=args.keep, dry_run=not args.apply)
    raise SystemExit(f"Unknown command: {args.command}")


if __name__ == "__main__":
    raise SystemExit(main())
