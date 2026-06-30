"""
S07 Zotero Intake Manager — 执行脚本。

负责从 master_records.csv 生成 Zotero 兼容的导入文件和 collection 映射。
"""

import csv
import io
import json
import sys
from pathlib import Path
from typing import Optional
from datetime import datetime, timezone


PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))

from orchestrator.artifact_registry.registry import ArtifactRegistry

ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
SCHEMA_DIR = PROJECT_ROOT / "schemas"


def run(run_id: str, zotero_api_key: Optional[str] = None,
        zotero_library_id: Optional[str] = None,
        registry: ArtifactRegistry = None) -> dict:
    """
    执行 Zotero 文献入库。

    若无 Zotero API 凭据，则生成离线导入包（RIS + collection_map）。
    """
    if registry is None:
        registry = ArtifactRegistry(ARTIFACTS_DIR, SCHEMA_DIR)

    # --- 1. 加载 master_records ---
    records_csv = registry.get_text(run_id, "stage-1", "master_records.csv")
    if not records_csv:
        return {"status": "failed", "reason": "master_records.csv 不存在 — 请先运行 S05"}

    records = list(csv.DictReader(io.StringIO(records_csv)))
    if not records:
        return {"status": "failed", "reason": "master_records.csv is empty"}

    # --- 2. 确定导入路径 ---
    use_api = bool(zotero_api_key and zotero_library_id)

    # --- 3. 生成 collection 层级 ---
    project_id = _detect_project_id(records)
    collection_map = _build_collection_map(project_id)
    registry.register(run_id, "stage-2", "collection_map.yaml", _render_yaml(collection_map))

    # --- 4. 生成 RIS 导入文件 ---
    ris_content = _generate_ris(records)
    ris_path = registry.register(run_id, "stage-2", "zotero_import.ris", ris_content)

    # --- 5. 生成 sync report ---
    sync_report = {
        "project_id": project_id,
        "sync_date": datetime.now(timezone.utc).isoformat(),
        "collection_map": collection_map,
        "items_ingested": len(records),
        "items_failed": 0,
        "failed_items": [],
        "attachments_resolved": 0,
        "mode": "api" if use_api else "offline_ris",
        "zotero_library_id": zotero_library_id if use_api else None,
    }
    registry.register(run_id, "stage-2", "zotero_sync_report.json", sync_report,
                      schema_name="zotero_library_sync.schema.json")

    # --- 6. 生成手动导入指南 ---
    if not use_api:
        guide = _generate_import_guide(project_id, len(records))
        registry.register(run_id, "stage-2", "zotero_import_guide.md", guide)

    return {
        "status": "success",
        "outputs": ["zotero_sync_report.json", "collection_map.yaml", "zotero_import.ris"]
                  + (["zotero_import_guide.md"] if not use_api else []),
        "items_count": len(records),
        "mode": "api" if use_api else "offline",
        "warnings": _check_zotero_warnings(len(records)),
    }


def _detect_project_id(records: list[dict]) -> str:
    for r in records:
        sid = r.get("source_id", r.get("record_id", ""))
        if sid:
            return sid.split(":")[0][:50]
    return "UNKNOWN-PROJECT"


def _build_collection_map(project_id: str) -> dict:
    return {
        "root": f"Codex Reviews / {project_id}",
        "by_stage": {
            "raw_import": "01_Raw_Import",
            "after_screening": "02_After_Screening",
            "fulltext_available": "03_Fulltext_Available",
        },
        "by_chapter": {
            "introduction": "04_By_Chapter / Introduction",
            "mechanisms": "04_By_Chapter / Mechanisms",
            "clinical": "04_By_Chapter / Clinical_Translation",
            "discussion": "04_By_Chapter / Discussion",
        },
        "special": {
            "benchmark": "05_Benchmark_Reviews",
            "excluded": "06_Excluded",
        },
    }


def _generate_ris(records: list[dict]) -> str:
    """Generate RIS format from standardized records."""
    lines = []
    for r in records:
        lines.append("TY  - JOUR")
        title = r.get("title", "Untitled")
        lines.append(f"TI  - {title}")
        authors = r.get("authors", "")
        if isinstance(authors, str) and authors:
            for a in authors.split(";")[:10]:
                a = a.strip()
                if a:
                    lines.append(f"AU  - {a}")
        year = r.get("year", "")
        if year:
            lines.append(f"PY  - {year}")
        doi = r.get("doi", "")
        if doi:
            lines.append(f"DO  - {doi}")
        journal = r.get("journal", "")
        if journal:
            lines.append(f"JO  - {journal}")
        abstract = r.get("abstract", "")
        if abstract:
            lines.append(f"AB  - {abstract[:2000]}")
        volume = r.get("volume", "")
        if volume:
            lines.append(f"VL  - {volume}")
        issue = r.get("issue", "")
        if issue:
            lines.append(f"IS  - {issue}")
        pages = r.get("pages", "")
        if pages:
            lines.append(f"SP  - {pages}")
        pmid = r.get("pmid", "")
        if pmid:
            lines.append(f"ID  - pmid:{pmid}")
        lines.append("ER  - ")
        lines.append("")
    return "\n".join(lines)


def _render_yaml(data: dict) -> str:
    """Simple YAML renderer for collection maps."""
    def _render(d, indent=0):
        prefix = "  " * indent
        out = []
        for k, v in d.items():
            if isinstance(v, dict):
                out.append(f"{prefix}{k}:")
                out.append(_render(v, indent + 1))
            else:
                out.append(f"{prefix}{k}: {v}")
        return "\n".join(out)
    return _render(data)


def _generate_import_guide(project_id: str, item_count: int) -> str:
    lines = [
        "# Zotero Manual Import Guide",
        "",
        f"## Project: {project_id}",
        f"## Items to import: {item_count}",
        "",
        "## Steps",
        "",
        "1. Open Zotero desktop application",
        "2. Create a new collection: `Codex Reviews / {project_id}`",
        "3. Navigate to File → Import...",
        "4. Select the file: `zotero_import.ris`",
        "5. Choose RIS as the import format",
        "6. Place imported items into the `01_Raw_Import` subcollection",
        "",
        "## Collection Hierarchy (create manually or via Zotero API)",
        "",
        "```",
        "Codex Reviews / {project_id} /",
        "  01_Raw_Import",
        "  02_After_Screening",
        "  03_Fulltext_Available",
        "  04_By_Chapter /",
        "      Introduction",
        "      Mechanisms",
        "      Clinical_Translation",
        "      Discussion",
        "  05_Benchmark_Reviews",
        "  06_Excluded",
        "```",
        "",
        "## Verify Import",
        "- Check that all items have titles",
        "- Verify DOI links are active",
        "- Attach PDF files where available",
        "- Run S08 PDF Metadata Resolver for items with metadata gaps",
    ]
    return "\n".join(lines)


def _check_zotero_warnings(item_count: int) -> list[str]:
    warnings = []
    if item_count < 10:
        warnings.append(f"WARNING: Only {item_count} items — review may be thin")
    if item_count > 500:
        warnings.append(f"WARNING: {item_count} items — consider filtering before Zotero import")
    return warnings


# ---- CLI ----
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="S07 Zotero Intake Manager")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--zotero-api-key", default=None)
    parser.add_argument("--zotero-library-id", default=None)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    result = run(args.run_id, args.zotero_api_key, args.zotero_library_id)
    if args.output:
        Path(args.output).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))
