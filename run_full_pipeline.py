#!/usr/bin/env python3
"""
Compatibility entrypoint for the full review pipeline.

The old script hand-ran skill scripts and could continue after skipped or failed
stages. The supported acceptance path is now ReviewOrchestratorV2, which fails
closed on adapter/QA contract violations.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

from orchestrator.runtime_v2 import run_mvp_demo


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the deterministic v2 full pipeline demo.")
    parser.add_argument(
        "--scenario",
        default="happy",
        choices=["happy", "fail-q02", "fail-q03"],
        help="Runtime scenario to execute.",
    )
    parser.add_argument("--mode", default="deterministic", choices=["deterministic", "hybrid", "live"])
    parser.add_argument("--topic", default="ocular surface tight junction barrier integrity")
    parser.add_argument("--pubmed-query", default=None)
    parser.add_argument("--pubmed-retmax", type=int, default=25)
    parser.add_argument("--max-fulltext", type=int, default=5)
    parser.add_argument("--zotero-write", action="store_true")
    args = parser.parse_args()

    manifest = run_mvp_demo(
        args.scenario,
        mode=args.mode,
        live_options={
            "topic": args.topic,
            "pubmed_query": args.pubmed_query,
            "pubmed_retmax": args.pubmed_retmax,
            "max_fulltext": args.max_fulltext,
            "zotero_write": args.zotero_write,
        },
    )
    print(json.dumps({
        "run_id": manifest["run_id"],
        "status": manifest["status"],
        "current_stage": manifest.get("current_stage"),
        "mode": manifest.get("mode"),
        "block_reason": manifest.get("block_reason"),
        "events_count": len(manifest.get("events", [])),
        "qa_results": len(manifest.get("qa_results", [])),
    }, indent=2, ensure_ascii=False))
    return 0 if manifest["status"] == "completed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
