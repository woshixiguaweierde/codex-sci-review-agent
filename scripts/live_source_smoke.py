#!/usr/bin/env python3
"""Smoke test for live PubMed/PMC source discovery."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from data.pmc_client import PMCClient
from data.pubmed_client import PubMedClient


def fail(reason: str, *, query: str, stage: str, exc: Exception | None = None) -> int:
    payload = {
        "status": "failed",
        "reason": reason,
        "query": query,
        "stage": stage,
        "retryable": True,
    }
    if exc:
        payload["error_type"] = type(exc).__name__
        payload["error_message"] = str(exc)
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke-test PubMed search plus PMC ID/OA discovery")
    parser.add_argument("--topic", default="ocular surface tight junction barrier integrity")
    parser.add_argument("--retmax", type=int, default=1)
    args = parser.parse_args()

    pubmed = PubMedClient()
    pmc = PMCClient()

    try:
        result = pubmed.search_records(args.topic, retmax=args.retmax)
    except Exception as exc:
        return fail("PubMed search failed", query=args.topic, stage="pubmed_search", exc=exc)

    records = result.get("records", [])
    if not records:
        print(json.dumps({"status": "failed", "reason": "PubMed returned no records", "query": args.topic}, indent=2))
        return 1

    first = records[0]
    pmcid = first.get("pmcid", "")
    resolved = {
        "requested_id": first.get("pmid") or first.get("doi") or pmcid,
        "pmid": first.get("pmid", ""),
        "pmcid": pmcid,
        "doi": first.get("doi", ""),
        "source": "pubmed_record",
    } if pmcid else {}
    if not pmcid:
        identifier = first.get("pmid") or first.get("doi")
        try:
            resolved = pmc.resolve_ids(str(identifier)) if identifier else {}
        except Exception as exc:
            return fail("PMC ID Converter failed", query=args.topic, stage="pmc_idconv", exc=exc)
        pmcid = resolved.get("pmcid", "")
    try:
        oa = pmc.get_oa_resources(pmcid) if pmcid else {"is_oa": False, "records": [], "errors": [{"code": "no_pmcid", "message": "First PubMed record has no PMCID"}]}
    except Exception as exc:
        return fail("PMC OA lookup failed", query=args.topic, stage="pmc_oa", exc=exc)

    summary = {
        "status": "pass",
        "query": args.topic,
        "pubmed_count": result.get("count", 0),
        "records_retrieved": len(records),
        "first_record": {
            "pmid": first.get("pmid", ""),
            "pmcid": pmcid,
            "doi": first.get("doi", ""),
            "title": first.get("title", ""),
        },
        "idconv": resolved,
        "pmc_oa": {
            "is_oa": oa.get("is_oa", False),
            "error_codes": [err.get("code", "") for err in oa.get("errors", [])],
            "pdf_links": [
                link.get("download_url") or link.get("href", "")
                for record in oa.get("records", [])
                for link in record.get("links", [])
                if str(link.get("format", "")).lower() == "pdf"
            ],
        },
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
