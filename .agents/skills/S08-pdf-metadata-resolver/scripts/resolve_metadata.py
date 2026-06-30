"""
S08 PDF Metadata Resolver — 执行脚本。

对 Zotero 中元数据缺失的条目/孤立 PDF 进行 DOI 交叉查询修复（CrossRef）。
"""

import json, sys
from pathlib import Path
from datetime import datetime, timezone

PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))
from orchestrator.artifact_registry.registry import ArtifactRegistry

ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
SCHEMA_DIR = PROJECT_ROOT / "schemas"


def run(run_id: str, registry: ArtifactRegistry = None, crossref_client=None) -> dict:
    if registry is None:
        registry = ArtifactRegistry(ARTIFACTS_DIR, SCHEMA_DIR)

    sync_report = registry.get_json(run_id, "stage-2", "zotero_sync_report.json")
    if not sync_report:
        return {"status": "failed", "reason": "zotero_sync_report.json not found — run S07 first"}

    failed_items = sync_report.get("failed_items", [])
    total_to_resolve = len(failed_items)

    if total_to_resolve == 0:
        return {
            "status": "success",
            "outputs": ["metadata_resolution_report.json", "fixed_items.csv"],
            "total_resolved": 0,
            "total_unresolved": 0,
        }

    resolved = []
    unresolved = []

    for item in failed_items:
        source_id = item.get("source_id", "unknown")
        title = item.get("title", "")
        doi = item.get("doi", "")

        # Try DOI resolution via CrossRef
        fixed = None
        if doi and crossref_client:
            try:
                metadata = crossref_client.extract_metadata(doi)
                if metadata:
                    fixed = {"source_id": source_id, "doi": doi, "resolved_via": "crossref_doi",
                             "title": metadata.get("title", title),
                             "authors": "; ".join(metadata.get("authors", []))[:3],
                             "year": metadata.get("year", ""),
                             "journal": metadata.get("journal", ""),
                             "status": "resolved"}
            except Exception:
                pass
        elif title:
            fixed = {"source_id": source_id, "title": title, "resolved_via": "title_partial_match",
                     "status": "partial", "note": "DOI not available — used title for partial metadata"}

        if fixed:
            resolved.append(fixed)
        else:
            unresolved.append({"source_id": source_id, "reason": "Insufficient metadata for resolution"})

    report = {
        "project_id": sync_report.get("project_id", ""),
        "resolution_date": datetime.now(timezone.utc).isoformat(),
        "total_to_resolve": total_to_resolve,
        "resolved": len(resolved),
        "unresolved": len(unresolved),
        "resolved_items": resolved,
        "unresolved_items": unresolved,
    }
    registry.register(run_id, "stage-2", "metadata_resolution_report.json", report)

    csv = "source_id,doi,title,authors,year,journal,status\n"
    for item in resolved + unresolved:
        csv += f'{item.get("source_id","")},{item.get("doi","")},{item.get("title","")},{item.get("authors","")},{item.get("year","")},{item.get("journal","")},{item.get("status","")}\n'
    registry.register(run_id, "stage-2", "fixed_items.csv", csv)

    return {
        "status": "success",
        "outputs": ["metadata_resolution_report.json", "fixed_items.csv"],
        "total_resolved": len(resolved),
        "total_unresolved": len(unresolved),
        "warnings": [f"{len(unresolved)}/{total_to_resolve} items left unresolved"] if unresolved else [],
    }


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="S08 PDF Metadata Resolver")
    p.add_argument("--run-id", required=True); p.add_argument("--output", default=None)
    args = p.parse_args()
    r = run(args.run_id)
    if args.output: Path(args.output).write_text(json.dumps(r, indent=2, ensure_ascii=False), encoding="utf-8")
    else: print(json.dumps(r, indent=2, ensure_ascii=False))
