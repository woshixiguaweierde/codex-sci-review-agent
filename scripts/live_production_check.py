#!/usr/bin/env python3
"""Run a production-oriented live workflow check with evidence thresholds."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from orchestrator.runtime_v2 import DEFAULT_REVIEW_TOPIC, run_mvp_demo
from run_review import doctor_report


def run_summary(run_dir: Path) -> dict:
    retrieval_path = run_dir / "stage-1" / "retrieval_manifest.json"
    pdf_path = run_dir / "stage-2" / "pdf_download_manifest.json"
    retrieval = json.loads(retrieval_path.read_text(encoding="utf-8")) if retrieval_path.exists() else {}
    pdf_manifest = json.loads(pdf_path.read_text(encoding="utf-8")) if pdf_path.exists() else []
    records = sum(int(db.get("records_retrieved", 0) or 0) for db in retrieval.get("databases", []))
    fulltext = sum(1 for item in pdf_manifest if item.get("fulltext_verified"))
    abstract_only = sum(1 for item in pdf_manifest if item.get("fulltext_status") == "abstract_only")
    attempted = len(pdf_manifest)
    return {
        "records_retrieved": records,
        "fulltext_verified": fulltext,
        "abstract_only": abstract_only,
        "fulltext_attempted": attempted,
        "abstract_only_ratio": (abstract_only / attempted) if attempted else 1.0,
    }


def threshold_failures(summary: dict, min_records: int, min_fulltext: int, max_abstract_only_ratio: float) -> list[str]:
    failures = []
    if summary["records_retrieved"] < min_records:
        failures.append(f"records_retrieved {summary['records_retrieved']} < {min_records}")
    if summary["fulltext_verified"] < min_fulltext:
        failures.append(f"fulltext_verified {summary['fulltext_verified']} < {min_fulltext}")
    if summary["abstract_only_ratio"] > max_abstract_only_ratio:
        failures.append(f"abstract_only_ratio {summary['abstract_only_ratio']:.2f} > {max_abstract_only_ratio:.2f}")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--topic", default=DEFAULT_REVIEW_TOPIC)
    parser.add_argument("--pubmed-retmax", type=int, default=25)
    parser.add_argument("--max-fulltext", type=int, default=5)
    parser.add_argument("--min-records", type=int, default=10)
    parser.add_argument("--min-fulltext", type=int, default=3)
    parser.add_argument("--max-abstract-only-ratio", type=float, default=0.4)
    args = parser.parse_args()

    preflight = doctor_report(run_validator=True, production=True)
    if not preflight["checks"]["production"]["ready"]:
        print(json.dumps({"status": "failed", "stage": "production_preflight", "preflight": preflight["checks"]["production"]}, indent=2, ensure_ascii=False))
        return 1

    manifest = run_mvp_demo(
        "happy",
        mode="live",
        live_options={
            "topic": args.topic,
            "pubmed_retmax": args.pubmed_retmax,
            "max_fulltext": args.max_fulltext,
            "interactive_fulltext": False,
            "zotero_write": False,
            "zotero_attach_pdfs": False,
            "require_human_gates": False,
        },
    )
    run_dir = Path(manifest["artifacts_root"]) / f"run-{manifest['run_id']}"
    summary = run_summary(run_dir)
    failures = threshold_failures(summary, args.min_records, args.min_fulltext, args.max_abstract_only_ratio)
    ok = manifest.get("status") == "completed" and not failures
    print(json.dumps({
        "status": "pass" if ok else "failed",
        "run_id": manifest.get("run_id"),
        "run_dir": str(run_dir.relative_to(PROJECT_ROOT)) if run_dir.is_relative_to(PROJECT_ROOT) else str(run_dir),
        "workflow_status": manifest.get("status"),
        "threshold_failures": failures,
        "summary": summary,
    }, indent=2, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
