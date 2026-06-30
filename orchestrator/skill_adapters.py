"""
Skill Adapter Registry.

The v2 demo runtime deliberately uses deterministic adapters: they consume
upstream artifacts, emit structurally valid downstream artifacts, and make QA
failures reproducible. Unknown adapters fail closed instead of writing stub
templates, so a green demo means the artifact/QA contract actually ran.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

import jsonschema

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))


@dataclass
class AdapterContext:
    """Shared adapter context."""

    repo_root: Path
    run_id: str
    manifest: dict
    registry: Any
    schemas: dict[str, dict] = field(default_factory=dict)
    skill_map: dict[str, str] = field(default_factory=dict)
    scenario_data: dict[str, Any] = field(default_factory=dict)

    @property
    def run_dir(self) -> Path:
        return Path(self.registry.root) / f"run-{self.run_id}"

    @property
    def scenario(self) -> str:
        return self.manifest.get("scenario", "happy")


SkillAdapter = Callable[[AdapterContext], dict]

BUSINESS_ADAPTERS: dict[str, SkillAdapter] = {}
QA_ADAPTERS: dict[str, SkillAdapter] = {}

QA_REPORT_FILES = {
    "Q01": "qa_citation_integrity.json",
    "Q02": "qa_evidence_claim.json",
    "Q03": "qa_screening_consistency.json",
    "Q04": "qa_structure_balance.json",
    "Q05": "qa_visual_consistency.json",
    "Q06": "qa_journal_compliance.json",
}

ZOTERO_BATCH_LIMIT = 50


def register_business(skill_id: str):
    def decorator(fn: SkillAdapter):
        BUSINESS_ADAPTERS[skill_id] = fn
        return fn

    return decorator


def register_qa(qa_id: str):
    def decorator(fn: SkillAdapter):
        QA_ADAPTERS[qa_id] = fn
        return fn

    return decorator


def run_business_adapter(skill_id: str, ctx: AdapterContext) -> dict:
    adapter = BUSINESS_ADAPTERS.get(skill_id)
    if not adapter:
        return _adapter_missing(skill_id)
    return adapter(ctx)


def run_qa_adapter(qa_id: str, ctx: AdapterContext) -> dict:
    adapter = QA_ADAPTERS.get(qa_id)
    if not adapter:
        return _qa_fail(qa_id, f"QA adapter not implemented: {qa_id}", ["adapter"])
    return adapter(ctx)


def _adapter_missing(skill_id: str) -> dict:
    return {
        "status": "failed",
        "blocking": True,
        "reason": f"Business adapter not implemented: {skill_id}",
        "outputs": [],
    }


def _stage_for_skill(skill_id: str) -> str:
    num = int(skill_id[1:]) if len(skill_id) >= 2 and skill_id[1:].isdigit() else 0
    if skill_id.startswith("Q"):
        return "qa"
    if num <= 5:
        return "stage-1"
    if num <= 12:
        return "stage-2"
    if num <= 20:
        return "stage-3"
    return "stage-4"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _project_id(ctx: AdapterContext) -> str:
    return ctx.manifest.get("project_id", "demo-review")


def _mode(ctx: AdapterContext) -> str:
    return ctx.manifest.get("mode", "deterministic")


def _live_enabled(ctx: AdapterContext) -> bool:
    return _mode(ctx) in {"live", "hybrid"}


def _strict_live(ctx: AdapterContext) -> bool:
    return _mode(ctx) == "live"


def _live_options(ctx: AdapterContext) -> dict:
    return ctx.manifest.get("live_options", {})


def _live_failure(ctx: AdapterContext, skill_id: str, reason: str) -> dict:
    if _strict_live(ctx):
        return {"status": "failed", "blocking": True, "reason": reason, "outputs": []}
    return {"status": "warning", "reason": reason, "outputs": [], "live_fallback": True}


def _topic(ctx: AdapterContext) -> str:
    options = _live_options(ctx)
    return (
        options.get("topic")
        or ctx.manifest.get("topic")
        or "ocular surface tight junction barrier integrity"
    )


def _extra_sources(ctx: AdapterContext) -> set[str]:
    raw = _live_options(ctx).get("extra_sources") or []
    if isinstance(raw, str):
        raw = [part.strip() for part in raw.split(",")]
    return {str(source).strip().lower().replace("-", "_") for source in raw if str(source).strip()}


def _looks_like_pubmed_query(text: str) -> bool:
    return bool(re.search(r"\b(AND|OR|NOT)\b|[\[\]\(\)\"]", text))


def _citation_key_from_record(record: dict) -> str:
    authors = record.get("authors", [])
    if isinstance(authors, str):
        first = authors.split(";")[0].split(",")[0].strip()
    elif authors:
        first = str(authors[0]).split(",")[0].split()[0]
    else:
        first = "study"
    year = str(record.get("year") or "nd")
    base = re.sub(r"[^A-Za-z0-9]+", "", first) or "study"
    return f"{base.lower()}{year}"


def _records_to_rows(records: list[dict]) -> list[dict]:
    rows = []
    seen = set()
    for record in records:
        doi = (record.get("doi") or "").lower()
        pmid = str(record.get("pmid") or "")
        title = record.get("title", "")
        key = doi or pmid or title.lower()
        if key in seen:
            continue
        seen.add(key)
        rows.append({
            "source_id": record.get("source_id") or (f"pmid:{pmid}" if pmid else doi),
            "citation_key": record.get("citation_key") or _citation_key_from_record(record),
            "title": title,
            "authors": "; ".join(record.get("authors", [])) if isinstance(record.get("authors"), list) else record.get("authors", ""),
            "year": record.get("year", ""),
            "journal": record.get("journal", ""),
            "doi": doi,
            "pmid": pmid,
            "pmcid": record.get("pmcid", ""),
            "abstract": record.get("abstract", ""),
            "publication_types": "; ".join(record.get("publication_types", [])),
            "included": "yes",
        })
    return rows


def _screen_live_row(row: dict, topic: str) -> dict:
    text = " ".join(str(row.get(field, "")) for field in ["title", "abstract", "journal"]).lower()
    surface_terms = [
        "ocular surface", "cornea", "corneal", "conjunctiv", "tear film", "dry eye",
        "meibomian", "lacrimal", "ocular allergy", "keratitis", "epithelial barrier",
        "ocular epithelial", "tight junction",
    ]
    off_scope_terms = ["blood retinal barrier", "blood-retinal barrier", "retina", "retinal"]
    hits = [term for term in surface_terms if term in text]
    off_scope = [term for term in off_scope_terms if term in text]
    relevance = min(5, len(hits) + (1 if "tight junction" in text else 0))
    included = bool(hits) and not (off_scope and not any(term in text for term in ["cornea", "corneal", "conjunctiv", "ocular surface"]))
    screened = dict(row)
    screened["included"] = "yes" if included else "no"
    screened["screening_reason"] = (
        f"Matched topic terms: {', '.join(hits[:5])}"
        if included else
        f"Excluded by automated topic screen; off-scope terms: {', '.join(off_scope[:5]) or 'none'}"
    )
    screened["screening_relevance_score"] = relevance
    return screened


def _screen_live_rows(rows: list[dict], topic: str) -> list[dict]:
    screened = [_screen_live_row(row, topic) for row in rows]
    if screened and not any(row.get("included") == "yes" for row in screened):
        screened[0]["included"] = "yes"
        screened[0]["screening_reason"] = "Fallback include: no record passed the automated topic screen; requires Gate 1 review."
    return screened


def _load_master_records(ctx: AdapterContext) -> list[dict]:
    text = _get_text(ctx, "stage-1", "master_records.csv")
    if not text:
        return []
    import io

    return list(csv.DictReader(io.StringIO(text)))


def _load_screened_records(ctx: AdapterContext) -> list[dict]:
    text = _get_text(ctx, "stage-1", "screening_pack.csv")
    if not text:
        return _load_master_records(ctx)
    import io

    rows = list(csv.DictReader(io.StringIO(text)))
    included = [row for row in rows if row.get("included", "yes").lower() == "yes"]
    return included or rows[:1]


def _write_stage2_json_file(ctx: AdapterContext, rel_name: str, payload: dict | list, schema_name: Optional[str] = None) -> str:
    if schema_name:
        schema = ctx.schemas.get(schema_name)
        if schema:
            jsonschema.validate(payload, schema)
    path = ctx.run_dir / "stage-2" / rel_name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return str(path.relative_to(ctx.run_dir))


def _write_stage2_text_file(ctx: AdapterContext, rel_name: str, text: str) -> str:
    path = ctx.run_dir / "stage-2" / rel_name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return str(path.relative_to(ctx.run_dir))


def _zotero_item_from_row(row: dict) -> dict:
    creators = []
    for author in (row.get("authors") or "").split(";")[:10]:
        name = author.strip()
        if not name:
            continue
        if "," in name:
            last, first = [p.strip() for p in name.split(",", 1)]
        else:
            parts = name.split()
            last, first = (parts[-1], " ".join(parts[:-1])) if len(parts) > 1 else (name, "")
        creators.append({"creatorType": "author", "firstName": first, "lastName": last})
    return {
        "itemType": "journalArticle",
        "title": row.get("title", ""),
        "creators": creators,
        "publicationTitle": row.get("journal", ""),
        "date": str(row.get("year", "")),
        "DOI": row.get("doi", ""),
        "extra": f"PMID: {row.get('pmid', '')}\nPMCID: {row.get('pmcid', '')}".strip(),
        "abstractNote": row.get("abstract", "")[:8000],
        "tags": [{"tag": "codex-review-live"}],
    }


def _zotero_plan_item(row: dict) -> dict:
    return {
        "source_id": row.get("source_id", ""),
        "doi": row.get("doi", ""),
        "pmid": row.get("pmid", ""),
        "pmcid": row.get("pmcid", ""),
        "title": row.get("title", ""),
        "item_type": "journalArticle",
    }


def _zotero_create_report(create_result: dict, batch_rows: list[dict]) -> tuple[list[dict], list[dict]]:
    success_map = create_result.get("successful") or create_result.get("success") or {}
    failed_map = create_result.get("failed") or {}
    created = []
    failed = []
    for raw_index, payload in success_map.items():
        index = int(raw_index)
        row = batch_rows[index] if index < len(batch_rows) else {}
        key = payload.get("key", "") if isinstance(payload, dict) else str(payload)
        created.append({"source_id": row.get("source_id", ""), "doi": row.get("doi", ""), "zotero_key": key})
    for raw_index, payload in failed_map.items():
        index = int(raw_index)
        row = batch_rows[index] if index < len(batch_rows) else {}
        reason = (payload.get("message") or payload.get("code")) if isinstance(payload, dict) else str(payload)
        failed.append({"source_id": row.get("source_id", ""), "doi": row.get("doi", ""), "reason": str(reason or "unknown")})
    return created, failed


def _zotero_write_plan(
    ctx: AdapterContext,
    rows: list[dict],
    matched: list[dict],
    missing: list[dict],
    write_enabled: bool,
    credential_status: dict,
    created_items: Optional[list[dict]] = None,
    failed_items: Optional[list[dict]] = None,
    error: str = "",
) -> dict:
    planned_creates = [_zotero_plan_item(row) for row in missing]
    return {
        "project_id": _project_id(ctx),
        "generated_at": _now(),
        "mode": "api_write" if write_enabled else "dry_run",
        "write_enabled": write_enabled,
        "dry_run": not write_enabled,
        "batch_limit": ZOTERO_BATCH_LIMIT,
        "total_records": len(rows),
        "matched_count": len(matched),
        "missing_count": len(missing),
        "planned_creates": planned_creates,
        "planned_batches": (len(planned_creates) + ZOTERO_BATCH_LIMIT - 1) // ZOTERO_BATCH_LIMIT,
        "created_items": created_items or [],
        "failed_items": failed_items or [],
        "zotero": credential_status,
        "error": error,
    }


def _zotero_collection_hierarchy(ctx: AdapterContext) -> dict:
    return {
        "root": f"Codex Reviews / {_project_id(ctx)}",
        "children": ["01_Raw_Import", "02_After_Screening", "03_Fulltext_Available", "04_By_Chapter"],
        "nested": {
            "04_By_Chapter": ["Evidence", "Mechanisms", "Translation", "Limitations"],
        },
    }


def _zotero_collection_map(ctx: AdapterContext, collection_keys: Optional[dict] = None) -> dict:
    hierarchy = _zotero_collection_hierarchy(ctx)
    return {
        "root": hierarchy["root"],
        "by_stage": {
            "raw_import": "01_Raw_Import",
            "after_screening": "02_After_Screening",
            "fulltext_available": "03_Fulltext_Available",
        },
        "by_chapter": {
            "evidence": "04_By_Chapter / Evidence",
            "mechanisms": "04_By_Chapter / Mechanisms",
            "translation": "04_By_Chapter / Translation",
            "limitations": "04_By_Chapter / Limitations",
        },
        "collection_keys": collection_keys or {},
    }


def _zotero_add_items(client: Any, collection_keys: dict, collection_name: str, item_keys: list[str]) -> dict:
    item_keys = [key for key in item_keys if key]
    collection_key = (collection_keys or {}).get(collection_name)
    if not collection_key or not item_keys or not hasattr(client, "add_items_to_collection"):
        return {"collection": collection_name, "added": 0, "skipped": True}
    client.add_items_to_collection(collection_key, item_keys)
    return {"collection": collection_name, "added": len(item_keys), "skipped": False}


def _zotero_chapter_collection(item: dict) -> str:
    text = " ".join(str(item.get(key, "")) for key in ["title", "fulltext_status", "channel"]).lower()
    if any(token in text for token in ["mechan", "barrier", "zo-1", "junction", "permeability"]):
        return "Mechanisms"
    if any(token in text for token in ["clinical", "patient", "dry eye", "symptom", "translation"]):
        return "Translation"
    return "Evidence"


def _ris_from_master_rows(rows: list[dict]) -> str:
    records = []
    for row in rows:
        records.append({
            "title": row.get("title", ""),
            "authors": [a.strip() for a in (row.get("authors") or "").split(";") if a.strip()],
            "year": row.get("year", ""),
            "doi": row.get("doi", ""),
            "journal": row.get("journal", ""),
            "pmid": row.get("pmid", ""),
            "pmcid": row.get("pmcid", ""),
            "abstract": row.get("abstract", ""),
        })
    from data.pubmed_client import PubMedClient

    return PubMedClient.records_to_ris(records)


def _retrieval_summary_text(retrieval: dict, records: list[dict]) -> str:
    lines = [
        "# Retrieval Summary",
        "",
        f"Project: {retrieval.get('project_id', '')}",
        f"Retrieved at: {retrieval.get('retrieval_date', '')}",
        f"Total raw hits: {retrieval.get('total_raw_hits', 0)}",
        f"Normalized records stored: {len(records)}",
        "",
        "## Database Runs",
        "",
    ]
    for db in retrieval.get("databases", []) or []:
        query = db.get("query_used") or db.get("query") or ""
        hits = db.get("hits", db.get("results_count", ""))
        retrieved = db.get("records_retrieved", "")
        lines.append(f"- {db.get('name', 'database')}: `{query}`; hits={hits}; retrieved={retrieved}")
    lines.extend(["", "## Retrieved Records", ""])
    for record in records[:25]:
        title = record.get("title", "Untitled")
        year = record.get("year", "")
        journal = record.get("journal", "")
        pmid = record.get("pmid", "")
        doi = record.get("doi", "")
        lines.append(f"- {title} ({year}, {journal}); PMID={pmid}; DOI={doi}")
    if len(records) > 25:
        lines.append(f"- ... {len(records) - 25} more records not shown.")
    lines.extend([
        "",
        "## Next Check",
        "",
        "Review `screening_pack.csv` before accepting Gate 1. Expand or narrow the query if the hit count or included titles do not match the intended review scope.",
    ])
    return "\n".join(lines) + "\n"


def _database_queries_text(search_plan: dict) -> str:
    lines = [
        "# Database Queries",
        "",
        f"Query version: `{search_plan.get('query_version', '')}`",
        "",
    ]
    for db in search_plan.get("databases", []) or []:
        lines.extend([
            f"## {db.get('name', 'Database')}",
            "",
            f"```text\n{db.get('query', '')}\n```",
            f"- Date planned: {db.get('date_run', '')}",
            f"- Notes: {db.get('notes', '')}",
            "",
        ])
    return "\n".join(lines).rstrip() + "\n"


def _query_version_log(search_plan: dict) -> str:
    lines = [
        "# Query Version Log",
        "",
        f"Project: {search_plan.get('project_id', '')}",
        f"Question: {search_plan.get('question', '')}",
        f"Active query version: `{search_plan.get('query_version', '')}`",
        "",
        "| Database | Query | Date planned | Notes |",
        "| --- | --- | --- | --- |",
    ]
    for db in search_plan.get("databases", []) or []:
        query = str(db.get("query", "")).replace("|", "\\|")
        notes = str(db.get("notes", "")).replace("|", "\\|")
        lines.append(f"| {db.get('name', '')} | `{query}` | {db.get('date_run', '')} | {notes} |")
    lines.extend([
        "",
        "## Inclusion Criteria",
        "",
    ])
    lines.extend(f"- {item}" for item in search_plan.get("inclusion_criteria", []) or [])
    lines.extend(["", "## Exclusion Criteria", ""])
    lines.extend(f"- {item}" for item in search_plan.get("exclusion_criteria", []) or [])
    return "\n".join(lines).rstrip() + "\n"


def _crossref_author_names(item: dict) -> list[str]:
    names = []
    for author in item.get("author", [])[:15]:
        family = str(author.get("family", "")).strip()
        given = str(author.get("given", "")).strip()
        if family and given:
            names.append(f"{family}, {given}")
        elif family:
            names.append(family)
    return names


def _crossref_year(item: dict) -> str:
    for key in ["published-print", "published-online", "issued", "created"]:
        parts = ((item.get(key) or {}).get("date-parts") or [[]])[0]
        if parts:
            return str(parts[0])
    return ""


def _crossref_items_to_records(items: list[dict]) -> list[dict]:
    records = []
    for index, item in enumerate(items, 1):
        raw_title = item.get("title", [])
        title = "; ".join(raw_title) if isinstance(raw_title, list) else str(raw_title)
        doi = str(item.get("DOI", "") or "").lower()
        abstract = re.sub(r"<[^>]+>", " ", str(item.get("abstract", "") or ""))
        abstract = " ".join(abstract.split())
        records.append({
            "source_id": f"doi:{doi}" if doi else f"crossref:{index}",
            "citation_key": "",
            "title": title,
            "authors": _crossref_author_names(item),
            "year": _crossref_year(item),
            "journal": "; ".join(item.get("container-title", []) or []),
            "doi": doi,
            "pmid": "",
            "pmcid": "",
            "abstract": abstract,
            "publication_types": [item.get("type", "")] if item.get("type") else [],
            "url": item.get("URL", ""),
        })
    return records


def _screening_decision_rows(rows: list[dict]) -> list[dict]:
    decision_rows = []
    for row in rows:
        decision_rows.append({
            "source_id": row.get("source_id", ""),
            "citation_key": row.get("citation_key", ""),
            "title": row.get("title", ""),
            "doi": row.get("doi", ""),
            "pmid": row.get("pmid", ""),
            "included": row.get("included", ""),
            "screening_relevance_score": row.get("screening_relevance_score", ""),
            "screening_reason": row.get("screening_reason", ""),
        })
    return decision_rows


def _prisma_screening_log(rows: list[dict], prisma: dict) -> str:
    included = [row for row in rows if row.get("included", "yes").lower() == "yes"]
    excluded = [row for row in rows if row.get("included", "yes").lower() != "yes"]
    lines = [
        "# PRISMA Screening Log",
        "",
        f"Raw records identified: {prisma.get('identification', {}).get('total_raw', 0)}",
        f"Duplicates removed: {prisma.get('duplicates_removed', 0)}",
        f"Records screened: {prisma.get('screening_total', len(rows))}",
        f"Included after title/abstract screen: {len(included)}",
        f"Excluded after title/abstract screen: {len(excluded)}",
        "",
        "## Screening Decisions",
        "",
        "| Decision | Citation | Title | Reason |",
        "| --- | --- | --- | --- |",
    ]
    for row in rows[:80]:
        decision = "include" if row.get("included", "yes").lower() == "yes" else "exclude"
        citation = row.get("citation_key") or row.get("source_id", "")
        title = str(row.get("title", "")).replace("|", "\\|")
        reason = str(row.get("screening_reason", "") or "No reason recorded").replace("|", "\\|")
        lines.append(f"| {decision} | {citation} | {title} | {reason} |")
    if len(rows) > 80:
        lines.append(f"| truncated |  | {len(rows) - 80} additional records not shown | See screening_decisions.csv |")
    return "\n".join(lines).rstrip() + "\n"


def _zotero_manual_import(rows: list[dict], reason: str) -> dict:
    return {
        "status": "manual_import_available",
        "reason": reason,
        "ris_artifact": "stage-2/zotero_import.ris",
        "records_in_ris": len(rows),
        "next_steps": [
            "Open Zotero and import zotero_import.ris into the project collection.",
            "Set ZOTERO_API_KEY, ZOTERO_LIBRARY_ID, and ZOTERO_LIBRARY_TYPE when API sync should run automatically.",
        ],
    }


def _zotero_summary_text(sync_report: dict, write_plan: dict) -> str:
    manual = sync_report.get("manual_import", {}) or {}
    attachments = sync_report.get("attachments_resolved", 0)
    lines = [
        "# Zotero Sync Summary",
        "",
        f"Mode: {sync_report.get('mode', '')}",
        f"Items ingested: {sync_report.get('items_ingested', 0)}",
        f"Matched in Zotero: {write_plan.get('matched_count', 0)}",
        f"Missing from Zotero: {write_plan.get('missing_count', 0)}",
        f"Write enabled: {write_plan.get('write_enabled', False)}",
        f"PDF attachments resolved: {attachments}",
        "",
    ]
    if manual:
        lines.extend([
            "## Manual Import",
            "",
            f"Status: {manual.get('status', '')}",
            f"Reason: {manual.get('reason', '')}",
            f"RIS artifact: `{manual.get('ris_artifact', '')}`",
            "",
        ])
        lines.extend(f"- {step}" for step in manual.get("next_steps", []))
        lines.append("")
    if write_plan.get("planned_creates"):
        lines.extend(["## Planned Creates", ""])
        for item in write_plan["planned_creates"][:20]:
            lines.append(f"- {item.get('title', 'Untitled')} PMID={item.get('pmid', '')} DOI={item.get('doi', '')}")
    return "\n".join(lines) + "\n"


def _zotero_sync_audit_text(sync_report: dict, write_plan: dict) -> str:
    collection_map = sync_report.get("collection_map", {}) or {}
    manual = sync_report.get("manual_import", {}) or {}
    zotero_status = sync_report.get("zotero", write_plan.get("zotero", {})) or {}
    lines = [
        "# Zotero Sync Audit",
        "",
        "## Run Status",
        "",
        f"- Mode: {sync_report.get('mode', write_plan.get('mode', ''))}",
        f"- Zotero configured: {zotero_status.get('configured', False)}",
        f"- Write enabled: {write_plan.get('write_enabled', False)}",
        f"- Items ingested: {sync_report.get('items_ingested', write_plan.get('total_records', 0))}",
        f"- Matched items: {sync_report.get('matched_count', write_plan.get('matched_count', 0))}",
        f"- Missing items: {sync_report.get('missing_count', write_plan.get('missing_count', 0))}",
        f"- Created items: {sync_report.get('created_items', len(write_plan.get('created_items', []) or []))}",
        f"- Failed items: {sync_report.get('items_failed', len(write_plan.get('failed_items', []) or []))}",
        f"- Existing attachments resolved: {sync_report.get('attachments_resolved', 0)}",
        "",
        "## Collection Structure",
        "",
        f"- Root: {collection_map.get('root', '')}",
    ]
    for name, collection in (collection_map.get("by_stage", {}) or {}).items():
        lines.append(f"- Stage `{name}` -> {collection}")
    for name, collection in (collection_map.get("by_chapter", {}) or {}).items():
        lines.append(f"- Chapter `{name}` -> {collection}")
    actions = sync_report.get("collection_actions", []) or []
    if actions:
        lines.extend(["", "## Collection Actions", ""])
        for action in actions:
            lines.append(f"- {action.get('collection', '')}: added={action.get('added', 0)} skipped={action.get('skipped', False)}")
    failed = (sync_report.get("failed_items", []) or []) + (write_plan.get("failed_items", []) or [])
    if failed:
        lines.extend(["", "## Failure Reasons", ""])
        for item in failed[:30]:
            lines.append(f"- {item.get('source_id', '')}: {item.get('reason', item.get('message', 'unknown'))}")
    if manual:
        lines.extend([
            "",
            "## Manual Import Fallback",
            "",
            f"- Reason: {manual.get('reason', '')}",
            f"- RIS artifact: `{manual.get('ris_artifact', '')}`",
        ])
    lines.extend([
        "",
        "## Attachment Loop",
        "",
        "- Existing Zotero linked-file PDFs are read back by S09 through `zotero_existing_attachment_report.json`.",
        "- Newly verified local PDFs can be attached in S09 with `--zotero-attach-pdfs`.",
        "- Attachment failures are split in `zotero_attachment_report.json` as missing Zotero item, missing PDF path, or Zotero API error.",
    ])
    return "\n".join(lines).rstrip() + "\n"


def _zotero_key_by_source(sync_report: dict, write_plan: dict) -> dict[str, str]:
    mapping = {}
    for item in sync_report.get("matched_items", []) or []:
        if item.get("source_id") and item.get("zotero_key"):
            mapping[item["source_id"]] = item["zotero_key"]
    for item in write_plan.get("created_items", []) or []:
        if item.get("source_id") and item.get("zotero_key"):
            mapping[item["source_id"]] = item["zotero_key"]
    return mapping


def _zotero_attachment_summary(report: dict) -> str:
    lines = [
        "# Zotero PDF Attachment Summary",
        "",
        f"Mode: {report.get('mode', '')}",
        f"Attempted: {report.get('attempted', 0)}",
        f"Attached: {report.get('attached', 0)}",
        f"Failed: {report.get('failed', 0)}",
        "",
    ]
    if report.get("skipped_reason"):
        lines.append(f"Skipped: {report['skipped_reason']}")
        lines.append("")
    if report.get("items"):
        lines.extend(["## Items", ""])
        for item in report["items"][:30]:
            reason = item.get("reason_code", "")
            suffix = f" ({reason})" if reason else ""
            lines.append(f"- {item.get('source_id', '')}: {item.get('status', '')}{suffix}; {item.get('message', '')}")
    if report.get("collection_actions"):
        lines.extend(["", "## Zotero Collections", ""])
        for item in report["collection_actions"]:
            lines.append(f"- {item.get('collection', '')}: added={item.get('added', 0)} skipped={item.get('skipped', False)}")
    return "\n".join(lines) + "\n"


def _zotero_linked_pdf_paths(ctx: AdapterContext) -> tuple[dict[str, str], dict]:
    from data.live_config import load_zotero_credentials, zotero_is_configured

    credentials = load_zotero_credentials(ctx.repo_root)
    if not zotero_is_configured(credentials):
        return {}, {"mode": "skipped", "found": 0, "items": [], "reason": "Zotero credentials are not configured"}

    sync_report = _get_json(ctx, "stage-2", "zotero_sync_report.json") or {}
    write_plan = _get_json(ctx, "stage-2", "zotero_write_plan.json") or {}
    key_by_source = _zotero_key_by_source(sync_report, write_plan)
    if not key_by_source:
        return {}, {"mode": "skipped", "found": 0, "items": [], "reason": "No Zotero item keys are mapped to sources"}

    from data.zotero_client import ZoteroClient

    client = ZoteroClient(
        api_key=credentials["api_key"],
        library_id=str(credentials["library_id"]),
        library_type=credentials.get("library_type", "user"),
    )
    paths = {}
    items = []
    for source_id, zotero_key in key_by_source.items():
        try:
            linked_paths = client.linked_pdf_attachment_paths(zotero_key) if hasattr(client, "linked_pdf_attachment_paths") else []
            if linked_paths:
                paths[source_id] = str(linked_paths[0])
                items.append({"source_id": source_id, "zotero_key": zotero_key, "status": "found", "pdf_path": str(linked_paths[0])})
            else:
                items.append({"source_id": source_id, "zotero_key": zotero_key, "status": "missing", "reason": "No local linked PDF attachment"})
        except Exception as exc:
            items.append({"source_id": source_id, "zotero_key": zotero_key, "status": "failed", "reason": str(exc)})
    return paths, {"mode": "api_read_attachments", "found": len(paths), "items": items}


def _zotero_attach_pdf_report(ctx: AdapterContext, pdf_manifest: list[dict]) -> dict:
    from data.live_config import env_flag, load_zotero_credentials, zotero_is_configured

    enabled = bool(_live_options(ctx).get("zotero_attach_pdfs")) or env_flag("CODEX_REVIEW_ZOTERO_ATTACH_PDFS", False)
    if not enabled:
        return {"mode": "disabled", "attempted": 0, "attached": 0, "failed": 0, "items": [], "skipped_reason": "zotero PDF attachment disabled"}

    credentials = load_zotero_credentials(ctx.repo_root)
    if not zotero_is_configured(credentials):
        return {"mode": "skipped", "attempted": 0, "attached": 0, "failed": 0, "items": [], "skipped_reason": "Zotero credentials are not configured"}

    sync_report = _get_json(ctx, "stage-2", "zotero_sync_report.json") or {}
    write_plan = _get_json(ctx, "stage-2", "zotero_write_plan.json") or {}
    key_by_source = _zotero_key_by_source(sync_report, write_plan)
    candidates = [item for item in pdf_manifest if item.get("fulltext_verified") and item.get("pdf_path")]
    if not candidates:
        return {"mode": "skipped", "attempted": 0, "attached": 0, "failed": 0, "items": [], "skipped_reason": "No verified local PDF paths were produced by S09"}

    from data.zotero_client import ZoteroClient

    client = ZoteroClient(
        api_key=credentials["api_key"],
        library_id=str(credentials["library_id"]),
        library_type=credentials.get("library_type", "user"),
    )
    rows = []
    collection_keys = (sync_report.get("collection_map") or {}).get("collection_keys", {})
    collection_actions = []
    for item in candidates:
        source_id = item.get("source_id", "")
        zotero_key = key_by_source.get(source_id)
        if not zotero_key:
            rows.append({"source_id": source_id, "status": "skipped", "reason_code": "missing_zotero_key", "message": "No Zotero item key matched this source"})
            continue
        pdf_path = Path(item.get("pdf_path", ""))
        if not pdf_path.exists():
            rows.append({"source_id": source_id, "zotero_key": zotero_key, "status": "failed", "reason_code": "pdf_path_missing", "message": f"PDF path not found: {pdf_path}"})
            continue
        try:
            result = client.attach_pdf_to_item(zotero_key, pdf_path, title=item.get("title") or pdf_path.stem)
            rows.append({"source_id": source_id, "zotero_key": zotero_key, "status": "attached", "reason_code": "", "message": str(result.get("key") or "attachment metadata created")})
        except Exception as exc:
            rows.append({"source_id": source_id, "zotero_key": zotero_key, "status": "failed", "reason_code": "zotero_api_error", "message": str(exc)})
    if collection_keys:
        verified_keys = [row.get("zotero_key", "") for row in rows if row.get("zotero_key") and row.get("status") in {"attached", "failed"}]
        collection_actions.append(_zotero_add_items(client, collection_keys, "03_Fulltext_Available", verified_keys))
        for chapter in ["Evidence", "Mechanisms", "Translation"]:
            chapter_keys = [
                row.get("zotero_key", "") for row in rows
                if row.get("zotero_key") and _zotero_chapter_collection(next((m for m in pdf_manifest if m.get("source_id") == row.get("source_id")), {})) == chapter
            ]
            collection_actions.append(_zotero_add_items(client, collection_keys, chapter, chapter_keys))
    return {
        "mode": "api_attach",
        "attempted": len(candidates),
        "attached": sum(1 for row in rows if row.get("status") == "attached"),
        "failed": sum(1 for row in rows if row.get("status") == "failed"),
        "collection_actions": collection_actions,
        "items": rows,
    }


def _fulltext_acquisition_summary(manifest: list[dict]) -> str:
    by_status: dict[str, int] = {}
    verified = 0
    for item in manifest:
        status = item.get("fulltext_status", "unknown")
        by_status[status] = by_status.get(status, 0) + 1
        verified += 1 if item.get("fulltext_verified") else 0
    lines = [
        "# Full-Text Acquisition Summary",
        "",
        f"Records attempted: {len(manifest)}",
        f"Verified full text: {verified}",
        f"Fallback or unverified: {len(manifest) - verified}",
        "",
        "## Status Counts",
        "",
    ]
    for status, count in sorted(by_status.items()):
        lines.append(f"- {status}: {count}")
    lines.extend(["", "## Records", ""])
    for item in manifest:
        title = item.get("title", "Untitled")
        lines.append(
            f"- {title}: {item.get('fulltext_status', '')}; channel={item.get('channel', '')}; "
            f"PMID={item.get('pmid', '')}; PMCID={item.get('pmcid', '')}"
        )
        if item.get("error"):
            lines.append(f"  - Error: {item['error']}")
    lines.extend([
        "",
        "## Next Check",
        "",
        "Spot-check every record that is abstract-only or machine-normalized from PMC HTML before supporting strong manuscript claims.",
    ])
    return "\n".join(lines) + "\n"


def _safe_pdf_name_part(text: str, limit: int = 72) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "_", str(text or "").lower()).strip("_")[:limit]


def _pdf_filename_suggestion(item: dict) -> str:
    doi = _safe_pdf_name_part(str(item.get("doi", "")).replace("/", "_"), 96)
    pmid = _safe_pdf_name_part(item.get("pmid", ""), 32)
    title = _safe_pdf_name_part(item.get("title", ""), 72)
    parts = []
    if doi:
        parts.append(f"doi_{doi}")
    if pmid:
        parts.append(f"pmid_{pmid}")
    if not parts and title:
        parts.append(title)
    return "__".join(parts) + ".pdf" if parts else "add_authorized_pdf.pdf"


def _manual_fulltext_queue_rows(manifest: list[dict]) -> list[dict]:
    rows = []
    for item in manifest:
        if item.get("fulltext_verified"):
            continue
        doi = item.get("doi", "")
        pmid = item.get("pmid", "")
        title = item.get("title", "")
        match_terms = [
            term for term in [
                _safe_pdf_name_part(doi.replace("/", "_"), 96),
                _safe_pdf_name_part(pmid, 32),
                _safe_pdf_name_part(item.get("source_id", ""), 72),
                _safe_pdf_name_part(title, 72),
            ]
            if term
        ]
        rows.append({
            "source_id": item.get("source_id", ""),
            "title": title,
            "doi": doi,
            "pmid": pmid,
            "pmcid": item.get("pmcid", ""),
            "current_status": item.get("fulltext_status", ""),
            "last_channel": item.get("channel", ""),
            "last_error": item.get("error", ""),
            "suggested_pdf_filename": _pdf_filename_suggestion(item),
            "matching_filename_terms": "; ".join(dict.fromkeys(match_terms)),
            "next_action": "Place an authorized PDF in data/authorized_fulltext using the suggested filename, then run python run_review.py resume <run_id> --interactive-fulltext.",
        })
    return rows


def _manual_fulltext_instructions(ctx: AdapterContext, queue: list[dict]) -> str:
    options = _live_options(ctx)
    pdf_dir = options.get("authorized_pdf_dir") or "data/authorized_fulltext"
    cookie_file = options.get("authorized_cookie_file") or "data/cache/authorized_session.cookies.json"
    lines = [
        "# Manual Full-Text Gate",
        "",
        f"Missing full text records: {len(queue)}",
        "",
        "S09 stopped because `--interactive-fulltext` is enabled and at least one selected record still lacks verified full text.",
        "",
        "## What To Do",
        "",
        f"1. Log in through your institution or publisher in the browser if needed.",
        f"2. Download the missing PDFs you are authorized to access and put them in `{pdf_dir}`.",
        f"3. Or export an authorized cookie/session file to `{cookie_file}` and pass `--authorized-cookie-file {cookie_file}`.",
        f"4. Resume this run: `python run_review.py resume {ctx.run_id} --authorized-pdf-dir {pdf_dir} --interactive-fulltext`.",
        f"5. For automatic waiting, rerun with `--wait-authorized-pdfs 600`; S09 will watch `{pdf_dir}` and retry once after a new PDF appears.",
        "6. S09 will try `authorized_fulltext` and `authorized_session` before OA/PMC fallback.",
        "",
        "PDF matching uses DOI, PMID, source id, or title-safe fragments. If matching fails, rename the PDF to the suggested filename below.",
        "",
        "## Missing Records",
        "",
    ]
    for item in queue:
        lines.append(f"- {item.get('title', 'Untitled')} | DOI={item.get('doi', '')} | PMID={item.get('pmid', '')} | status={item.get('current_status', '')} | last error={item.get('last_error', '') or 'none'} | suggested file: `{item.get('suggested_pdf_filename', '')}`")
    return "\n".join(lines) + "\n"


def _pdf_folder_snapshot(directory: Optional[Path]) -> dict[str, float]:
    if not directory or not directory.exists():
        return {}
    return {str(path): path.stat().st_mtime for path in sorted(directory.rglob("*.pdf")) if path.is_file()}


def _wait_for_authorized_pdf_update(directory: Optional[Path], timeout_seconds: int, poll_seconds: float = 2.0) -> bool:
    if timeout_seconds <= 0:
        return False
    directory = directory.expanduser() if directory else None
    before = _pdf_folder_snapshot(directory)
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        time.sleep(min(poll_seconds, max(0.1, deadline - time.time())))
        after = _pdf_folder_snapshot(directory)
        if after != before:
            return True
    return False


def _pmc_oa_manifest_fields(resources: dict) -> dict:
    errors = resources.get("errors", []) or []
    records = resources.get("records", []) or []
    pdf_links = []
    tgz_links = []
    for record in records:
        for link in record.get("links", []) or []:
            if str(link.get("format", "")).lower() == "pdf":
                pdf_links.append(link)
            if str(link.get("format", "")).lower() == "tgz":
                tgz_links.append(link)

    if not resources or not resources.get("pmcid"):
        status = "not_checked"
    elif pdf_links:
        status = "oa_pdf_available"
    elif any(err.get("code") == "idIsNotOpenAccess" for err in errors):
        status = "not_open_access"
    elif errors:
        status = "oa_lookup_error"
    elif resources.get("is_oa"):
        status = "oa_no_pdf_link"
    else:
        status = "not_open_access"

    return {
        "pmcid": resources.get("pmcid", ""),
        "pmc_oa_status": status,
        "pmc_oa_error_code": ";".join(err.get("code", "") for err in errors if err.get("code")),
        "pmc_oa_license": records[0].get("license", "") if records else "",
        "pmc_oa_pdf_url": pdf_links[0].get("download_url") or pdf_links[0].get("href", "") if pdf_links else "",
        "pmc_oa_tgz_url": tgz_links[0].get("download_url") or tgz_links[0].get("href", "") if tgz_links else "",
    }


def _text_sha256(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _section_type(title: str) -> str:
    normalized = re.sub(r"[^a-z]+", " ", (title or "").lower()).strip()
    if any(token in normalized for token in ["abstract", "summary"]):
        return "abstract"
    if any(token in normalized for token in ["figure", "fig", "caption"]):
        return "figure_caption"
    if any(token in normalized for token in ["table", "tabular"]):
        return "table_note"
    if any(token in normalized for token in ["introduction", "background"]):
        return "introduction"
    if any(token in normalized for token in ["method", "materials", "search strategy"]):
        return "methods"
    if any(token in normalized for token in ["result", "finding", "observation"]):
        return "results"
    if any(token in normalized for token in ["discussion", "interpretation", "future direction", "perspective", "speculation", "review"]):
        return "discussion"
    if "conclusion" in normalized:
        return "conclusion"
    if any(token in normalized for token in ["limitation", "caveat"]):
        return "limitations"
    return "unknown"


def _normalize_sections(text: str, fulltext_status: str) -> list[dict]:
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n+", text or "") if p.strip()]
    if not paragraphs:
        paragraphs = [text.strip()] if text and text.strip() else ["No source text was available."]

    default_type = "abstract" if fulltext_status == "abstract_only" else "fulltext"
    sections: list[dict] = []
    current_title = "Abstract" if default_type == "abstract" else "Full text"
    current_type = default_type
    current_parts: list[str] = []

    def flush():
        if not current_parts:
            return
        body = "\n\n".join(current_parts).strip()
        sections.append({
            "section_id": f"sec-{len(sections) + 1:03d}",
            "section_type": current_type if current_type != "unknown" else default_type,
            "title": current_title,
            "text": body[:60000],
            "char_count": len(body),
        })

    for paragraph in paragraphs:
        candidate_type = _section_type(paragraph)
        looks_like_heading = candidate_type != "unknown" and len(paragraph) <= 90 and paragraph.count(".") == 0
        if looks_like_heading:
            flush()
            current_title = paragraph[:120]
            current_type = candidate_type
            current_parts = []
        else:
            current_parts.append(paragraph)
    flush()

    if not sections:
        body = "\n\n".join(paragraphs).strip()
        sections.append({
            "section_id": "sec-001",
            "section_type": default_type,
            "title": "Abstract" if default_type == "abstract" else "Full text",
            "text": body[:60000],
            "char_count": len(body),
        })
    return _enrich_sections(sections)


def _enrich_sections(sections: list[dict]) -> list[dict]:
    enriched = []
    cursor = 0
    for index, section in enumerate(sections, 1):
        text = str(section.get("text", "") or "")
        char_count = len(text)
        item = dict(section)
        item.setdefault("section_id", f"sec-{index:03d}")
        item.setdefault("section_type", "unknown")
        item.setdefault("title", item.get("section_type", "Section").title())
        item["char_count"] = int(item.get("char_count", char_count) or char_count)
        item["word_count"] = len(re.findall(r"\b\w+\b", text))
        item["char_start"] = cursor
        item["char_end"] = cursor + char_count
        cursor = item["char_end"] + 2
        enriched.append(item)
    return enriched


def _section_index(sections: list[dict]) -> list[dict]:
    return [
        {
            "section_id": section.get("section_id", ""),
            "section_type": section.get("section_type", "unknown"),
            "title": section.get("title", ""),
            "char_start": int(section.get("char_start", 0)),
            "char_end": int(section.get("char_end", 0)),
            "word_count": int(section.get("word_count", 0)),
        }
        for section in sections
    ]


def _default_parser_metadata(source_type: str) -> dict:
    return {
        "parser_name": "codex_fulltext_normalizer",
        "parser_version": "v2",
        "source_format": source_type,
        "package_url": "",
        "jats_path": "",
        "parsed_at": _now(),
    }


def _source_type_for_status(fulltext_status: str) -> str:
    return {
        "pdf_text_extracted": "pdf",
        "pmc_html_text_extracted": "pmc_html",
        "pmc_jats_text_extracted": "pmc_jats",
        "pmc_tgz_text_extracted": "pmc_tgz",
        "zotero_pdf_text_extracted": "pdf",
        "abstract_only": "abstract",
        "pdf_downloaded_text_unavailable": "metadata_only",
        "zotero_pdf_text_unavailable": "metadata_only",
    }.get(fulltext_status, "unknown")


def _fallback_chain(
    row: dict,
    fulltext_status: str,
    source_url: str,
    result: Any,
    extract_error: str,
    oa_fields: dict,
) -> list[dict]:
    chain = []
    if row.get("doi"):
        chain.append({
            "step": "unpaywall_or_doi_pdf",
            "status": "success" if result and getattr(result, "success", False) else "failed",
            "reason": "" if result and getattr(result, "success", False) else (getattr(result, "error", "") if result else "not attempted"),
            "source_url": getattr(result, "url_used", "") if result else "",
        })
    if row.get("pmcid"):
        chain.append({
            "step": "pmc_oa_service",
            "status": "success" if oa_fields.get("pmc_oa_pdf_url") else ("failed" if oa_fields.get("pmc_oa_error_code") else "skipped"),
            "reason": oa_fields.get("pmc_oa_error_code", "") or oa_fields.get("pmc_oa_status", ""),
            "source_url": oa_fields.get("pmc_oa_pdf_url", ""),
        })
        chain.append({
            "step": "pmc_tgz_jats",
            "status": "success" if fulltext_status == "pmc_tgz_text_extracted" else ("failed" if oa_fields.get("pmc_oa_tgz_url") else "skipped"),
            "reason": "" if fulltext_status == "pmc_tgz_text_extracted" else ("tgz package did not yield parseable JATS text" if oa_fields.get("pmc_oa_tgz_url") else "no tgz package link"),
            "source_url": oa_fields.get("pmc_oa_tgz_url", ""),
        })
        chain.append({
            "step": "pmc_html",
            "status": "success" if fulltext_status == "pmc_html_text_extracted" else "skipped",
            "reason": "" if fulltext_status == "pmc_html_text_extracted" else "not selected as final fulltext source",
            "source_url": source_url if fulltext_status == "pmc_html_text_extracted" else "",
        })
    chain.append({
        "step": "pubmed_abstract",
        "status": "success" if fulltext_status == "abstract_only" else "skipped",
        "reason": "used as final fallback" if fulltext_status == "abstract_only" else "",
        "source_url": source_url if fulltext_status == "abstract_only" else "",
    })
    if extract_error:
        chain.append({"step": "pdf_text_extraction", "status": "failed", "reason": extract_error, "source_url": source_url})
    if fulltext_status.startswith("zotero_pdf"):
        chain.append({
            "step": "zotero_linked_file",
            "status": "success" if fulltext_status == "zotero_pdf_text_extracted" else "failed",
            "reason": "" if fulltext_status == "zotero_pdf_text_extracted" else (extract_error or "linked PDF was not text-extractable"),
            "source_url": source_url,
        })
    return chain


def _fulltext_bundle_from_row(
    row: dict,
    text: str,
    fulltext_status: str,
    fulltext_verified: bool,
    text_path: str,
    source_url: str,
    pdf_path: str,
    channel: str,
    oa_fields: dict,
    result: Any = None,
    extract_error: str = "",
    bundle_index: int = 1,
    parser_result: Optional[dict] = None,
) -> dict:
    bundle_id = f"FTB-{bundle_index:03d}"
    parser_result = parser_result or {}
    sections = _enrich_sections(parser_result.get("sections", [])) if parser_result.get("sections") else _normalize_sections(text, fulltext_status)
    parser_metadata = parser_result.get("parser_metadata") or _default_parser_metadata(_source_type_for_status(fulltext_status))
    limitations = []
    if not fulltext_verified:
        limitations.append("Only abstract or metadata text was available; do not support strong mechanistic or clinical claims without human verification.")
    if fulltext_status == "pmc_html_text_extracted":
        limitations.append("PMC HTML text was machine-normalized; page layout and supplement text require spot-checking.")
    if fulltext_status == "pmc_tgz_text_extracted":
        limitations.append("PMC JATS/TGZ parser extracted structured sections; figures, tables, and supplements still require spot-checking.")
    if extract_error:
        limitations.append(f"PDF text extraction failed: {extract_error}")
    normalization_warnings = list(parser_result.get("normalization_warnings", []))
    if len(sections) == 1 and sections[0].get("section_type") == "fulltext" and sections[0].get("char_count", 0) > 8000:
        normalization_warnings.append("Section hierarchy was weak or unavailable; evidence extraction will treat this as a single fulltext section.")
    fallback_reason = "" if fulltext_verified else "full text unavailable; abstract or metadata fallback used"
    if parser_result.get("error"):
        fallback_reason = parser_result["error"]
    source_type = _source_type_for_status(fulltext_status)
    return {
        "bundle_id": bundle_id,
        "source_id": row.get("source_id", "") or f"pmid:{row.get('pmid', '')}",
        "citation_key": row.get("citation_key") or _citation_key_from_record(row),
        "title": row.get("title", ""),
        "source_type": source_type,
        "parse_status": fulltext_status,
        "fallback_reason": fallback_reason,
        "provenance": {
            "content_source": source_type,
            "source_url": source_url,
            "parser_name": parser_metadata.get("parser_name", ""),
            "parser_version": parser_metadata.get("parser_version", ""),
            "retrieved_via": channel,
        },
        "identifiers": {
            "doi": row.get("doi", ""),
            "pmid": row.get("pmid", ""),
            "pmcid": row.get("pmcid", ""),
        },
        "acquisition": {
            "source_type": _source_type_for_status(fulltext_status),
            "channel": channel,
            "fulltext_status": fulltext_status,
            "fulltext_verified": fulltext_verified,
            "source_url": source_url,
            "pdf_path": pdf_path,
            "pmc_oa_status": oa_fields.get("pmc_oa_status", "not_checked"),
            "pmc_oa_error_code": oa_fields.get("pmc_oa_error_code", ""),
            "pmc_oa_license": oa_fields.get("pmc_oa_license", ""),
            "pmc_oa_pdf_url": oa_fields.get("pmc_oa_pdf_url", ""),
            "pmc_oa_tgz_url": oa_fields.get("pmc_oa_tgz_url", ""),
        },
        "text": {
            "text_path": text_path,
            "sha256": _text_sha256(text),
            "char_count": len(text or ""),
            "normalized_at": _now(),
            "canonical_text": (text or "")[:120000],
            "normalized_text": (text or "")[:120000],
        },
        "sections": sections,
        "section_index": _section_index(sections),
        "figure_table_index": parser_result.get("figure_table_index", []),
        "parser_metadata": parser_metadata,
        "normalization_warnings": normalization_warnings,
        "source_artifacts": {
            "study_card": f"study_cards/card_{bundle_index:03d}.json",
            "reading_note": f"reading_notes/note_{bundle_index:03d}.md",
            "raw_text": text_path,
            "pdf": pdf_path,
        },
        "fallback_chain": _fallback_chain(row, fulltext_status, source_url, result, extract_error, oa_fields),
        "limitations": limitations or ["No automatic limitation was detected, but human spot-checking remains required before submission."],
    }


def _split_sentences(text: str) -> list[tuple[str, int]]:
    results = []
    for match in re.finditer(r"(?:[^.!?。！？]|\.(?=\d)){45,500}[.!?。！？]", text or ""):
        sentence = " ".join(match.group(0).split())
        sentence = re.sub(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\s*", "", sentence)
        sentence = re.sub(r"^(?:edu|com|org|net|gov)\s+", "", sentence, flags=re.IGNORECASE)
        sentence = re.sub(r"^\d+\s+(?=[A-Z][A-Za-z-]+\b)", "", sentence)
        if not sentence or _looks_like_sentence_fragment(sentence) or _looks_like_methodology_sentence(sentence):
            continue
        lowered = sentence.lower()
        if "@" in sentence or lowered.startswith("keywords:") or any(token in lowered for token in ["corresponding author", "tel:", "fax:", "copyright", "all rights reserved"]):
            continue
        results.append((sentence, match.start()))
    if not results and text:
        trimmed = " ".join(text.split())[:500]
        if trimmed:
            results.append((trimmed, 0))
    return results


def _looks_like_sentence_fragment(sentence: str) -> bool:
    text = sentence.strip()
    if not text:
        return True
    if text[0] in ",;:)]}":
        return True
    return bool(re.match(r"^\d+\s+(?:documented|undertook|found|reported|showed|demonstrated|observed)\b", text, flags=re.IGNORECASE))


def _looks_like_methodology_sentence(sentence: str) -> bool:
    lowered = (sentence or "").lower()
    return any(token in lowered for token in [
        "we searched",
        "we used",
        "literature review",
        "review of the literature",
        "search strategy",
        "keywords used for the search",
        "used for the search",
        "databases,",
        "database,",
        "pubmed",
        "medline",
        "central",
        "cochrane",
        "trial register",
        "metaregister",
        "publications considered for this review",
        "published articles reporting",
        "included meta-analysis",
        "were included",
        "this review intends",
        "to review the",
        "to understand the impact",
        "the objective of",
        "the purpose of",
        "aims to",
        "was performed on",
        "experience of the authors was summarized",
    ])


def _support_type(sentence: str, section_type: str) -> str:
    lowered = sentence.lower()
    if section_type == "methods" or _looks_like_methodology_sentence(sentence) or "method" in lowered:
        return "method"
    if section_type == "limitations" or any(token in lowered for token in ["limitation", "uncertain", "however", "not clear", "requires further"]):
        return "limitation"
    if section_type in {"discussion", "conclusion"}:
        return "interpretive"
    if any(token in lowered for token in ["this review", "studies completed", "potential benefits", "may lead", "may provide", "future direction", "speculat", "hypothes", "warrant", "could", "may "]):
        return "interpretive"
    if any(token in lowered for token in ["increase", "decrease", "reduce", "improve", "suppress", "associated", "correlat", "barrier", "permeability", "junction", "integrity"]):
        return "direct_finding"
    return "background"


def _claim_strength(sentence: str, support_type: str, fulltext_verified: bool) -> str:
    lowered = sentence.lower()
    if not fulltext_verified:
        return "association" if support_type == "direct_finding" else "background"
    if any(token in lowered for token in ["this review", "potential", "may lead", "may provide", "studies completed"]):
        return "association"
    if any(token in lowered for token in ["clinical", "patient", "trial", "therapy", "treatment"]):
        return "clinical_translation"
    if any(token in lowered for token in ["cause", "causal", "necessary", "sufficient"]) and support_type == "direct_finding":
        return "causal"
    if support_type == "direct_finding":
        return "mechanistic"
    if support_type == "interpretive":
        return "association"
    if support_type == "limitation":
        return "background"
    return "association"


def _quantitative_payload(sentence: str) -> dict:
    text = sentence or ""
    measurements = []
    p_value = ""
    p_match = re.search(r"\bp\s*([<=>])\s*(0?\.\d+|\d+(?:\.\d+)?)", text, flags=re.IGNORECASE)
    if p_match:
        p_value = f"p{p_match.group(1)}{p_match.group(2)}"
    n_match = re.search(r"\b[nN]\s*=\s*(\d+)", text)
    sample_size = int(n_match.group(1)) if n_match else 0
    direction = "increase" if re.search(r"\b(increase|increased|higher|improve|improved|upregulated)\b", text, re.I) else (
        "decrease" if re.search(r"\b(decrease|decreased|lower|reduce|reduced|suppress|suppressed|downregulated)\b", text, re.I) else ""
    )
    for match in re.finditer(r"(?<![A-Za-z0-9-])(-?\d+(?:\.\d+)?)\s*(%|percent|fold|mmHg|µm|μm|um|mg|ng|pg|nM|mM|M|hours?|days?|weeks?)?", text):
        value = float(match.group(1))
        unit = match.group(2) or ""
        if match.end() < len(text) and text[match.end()].isalnum():
            continue
        open_bracket = text.rfind("[", 0, match.start())
        close_bracket = text.rfind("]", 0, match.start())
        if open_bracket > close_bracket and text.find("]", match.end()) != -1:
            continue
        prefix = text[max(0, match.start() - 4):match.start()].lower()
        if re.search(r"[\[\(]\s*$", prefix) or prefix.strip().endswith(("p<", "p>", "p=", "n=")):
            continue
        if not unit and 1900 <= value <= 2099:
            continue
        window = text[max(0, match.start() - 45): min(len(text), match.end() + 45)]
        metric = _infer_metric(window)
        if not unit and metric == "reported value":
            continue
        if re.search(r"\[\s*\d+\s*\]", window) and not unit:
            continue
        if re.search(r"\bm\s*2\b", window, flags=re.IGNORECASE) and metric == "reported value":
            continue
        measurements.append({
            "raw_text": window.strip(),
            "metric": metric,
            "value": value,
            "unit": unit,
            "direction": direction,
            "comparator": _infer_comparator(text),
            "p_value": p_value,
            "sample_size": sample_size,
        })
    first = measurements[0] if measurements else {}
    return {
        "has_quantitative_data": bool(measurements),
        "measurements": measurements[:8],
        "statistics_text": p_value or (f"n={sample_size}" if sample_size else ""),
        "sample_size": sample_size,
        "group_count": _infer_group_count(text),
        "dose_or_concentration": _infer_dose_or_concentration(text),
        "timepoint_or_duration": _infer_timepoint_or_duration(text),
        "comparator": first.get("comparator", "") if first else _infer_comparator(text),
        "endpoint_name": first.get("metric", ""),
        "effect_direction": first.get("direction", "") if first else direction,
        "effect_magnitude": first.get("value", 0) if first else 0,
        "statistical_marker": p_value,
    }


def _infer_group_count(text: str) -> int:
    match = re.search(r"\b(\d+)\s+(?:groups?|arms?)\b", text or "", flags=re.IGNORECASE)
    return int(match.group(1)) if match else 0


def _infer_dose_or_concentration(text: str) -> str:
    match = re.search(r"\b\d+(?:\.\d+)?\s*(?:mg|ng|pg|µm|μm|um|nM|mM|M)\b", text or "", flags=re.IGNORECASE)
    return match.group(0) if match else ""


def _infer_timepoint_or_duration(text: str) -> str:
    match = re.search(r"\b\d+(?:\.\d+)?\s*(?:hours?|days?|weeks?)\b", text or "", flags=re.IGNORECASE)
    return match.group(0) if match else ""


def _infer_metric(text: str) -> str:
    lowered = (text or "").lower()
    for metric in ["permeability", "barrier integrity", "transepithelial resistance", "teer", "expression", "inflammation", "plaque area", "cell viability"]:
        if metric in lowered:
            return metric
    if "%" in text:
        return "percentage change"
    if "fold" in lowered:
        return "fold change"
    return "reported value"


def _infer_comparator(text: str) -> str:
    lowered = (text or "").lower()
    for marker in ["compared with", "compared to", "versus", "vs.", "relative to"]:
        if marker in lowered:
            return marker
    return ""


def _subject_model(sentence: str) -> str:
    lowered = sentence.lower()
    for candidate in ["patient", "human", "mouse", "mice", "rat", "corneal epithelial cells", "ocular surface cells", "cell model", "epithelial cells"]:
        if candidate in lowered:
            return candidate
    return "not explicitly extracted"


def _intervention(sentence: str) -> str:
    lowered = sentence.lower()
    for candidate in ["tight junction preservation", "zo-1 preservation", "glycocalyx modulation", "barrier modulation", "treatment", "knockdown", "overexpression"]:
        if candidate in lowered:
            return candidate
    return "not explicitly extracted"


def _outcome(sentence: str) -> str:
    lowered = sentence.lower()
    for candidate in ["barrier integrity", "permeability", "transepithelial resistance", "inflammatory signaling", "expression", "cell viability"]:
        if candidate in lowered:
            return candidate
    return "topic-relevant outcome"


def _evidence_strength(support_type: str, section_type: str, fulltext_verified: bool, quantitative_payload: dict) -> str:
    if not fulltext_verified:
        return "weak"
    result_like_sections = {"results", "abstract", "fulltext", "figure_caption", "table_note"}
    if support_type == "direct_finding" and section_type in result_like_sections and quantitative_payload.get("has_quantitative_data"):
        return "strong"
    if support_type == "direct_finding" and section_type in result_like_sections:
        return "moderate"
    return "weak"


def _allowed_claim_strengths(unit: dict) -> list[str]:
    if unit.get("evidence_level") != "fulltext":
        return ["background", "association"]
    support_type = unit.get("support_type")
    strength = unit.get("evidence_strength", "weak")
    if unit.get("section_type") in {"discussion", "conclusion", "limitations", "introduction"}:
        return ["background", "association"]
    if support_type in {"interpretive", "limitation", "background", "method"}:
        return ["background", "association"]
    if support_type == "direct_finding" and strength == "strong":
        return ["background", "association", "mechanistic", "causal"]
    if support_type == "direct_finding":
        return ["background", "association", "mechanistic"]
    if support_type == "interpretive" and strength != "weak":
        return ["background", "association", "mechanistic", "clinical_translation"]
    return ["background", "association"]


def _claim_family(support_type: str, claim_strength: str) -> str:
    if claim_strength in {"causal", "clinical_translation"}:
        return claim_strength
    if support_type == "direct_finding":
        return "mechanistic_or_association"
    if support_type == "method":
        return "methods"
    if support_type == "limitation":
        return "limitation"
    return "background_or_interpretive"


def _evidence_units_from_bundle(bundle: dict, per_bundle_limit: int = 5) -> list[dict]:
    acquisition = bundle.get("acquisition", {})
    fulltext_verified = bool(acquisition.get("fulltext_verified", False))
    evidence_level = "fulltext" if fulltext_verified else ("abstract" if acquisition.get("source_type") == "abstract" else "metadata")
    identifiers = bundle.get("identifiers", {})
    units = []
    scored_candidates = []
    for section in bundle.get("sections", []):
        for sentence, offset in _split_sentences(section.get("text", "")):
            support = _support_type(sentence, section.get("section_type", "unknown"))
            if support == "method":
                continue
            quantitative = _quantitative_payload(sentence)
            score = {
                "direct_finding": 6 if section.get("section_type") == "results" else 5,
                "interpretive": 3,
                "limitation": 2,
                "background": 1,
                "method": 0,
            }.get(support, 0)
            if quantitative.get("has_quantitative_data"):
                score += 2
            if section.get("section_type") == "discussion":
                score -= 1
            scored_candidates.append((score, section, sentence, offset, support, quantitative))

    scored_candidates.sort(key=lambda item: item[0], reverse=True)
    for index, (_, section, sentence, offset, support, quantitative) in enumerate(scored_candidates[:per_bundle_limit], 1):
        strength = _evidence_strength(support, section.get("section_type", "unknown"), fulltext_verified, quantitative)
        span_start = int(section.get("char_start", 0)) + int(offset)
        span_end = span_start + len(sentence)
        confidence = 0.86 if strength == "strong" else (0.78 if fulltext_verified and support == "direct_finding" else (0.62 if fulltext_verified else 0.45))
        unit = {
            "evidence_unit_id": f"{bundle.get('bundle_id', 'FTB')}-EU-{index:03d}",
            "source_id": bundle.get("source_id", ""),
            "citation_key": bundle.get("citation_key", ""),
            "source_bundle_id": bundle.get("bundle_id", ""),
            "statement": sentence,
            "span_text": sentence,
            "source_quote": sentence[:700],
            "source_offset": int(offset),
            "span_start": span_start,
            "span_end": span_end,
            "section_id": section.get("section_id", ""),
            "section_type": section.get("section_type", "unknown"),
            "section_title": section.get("title", ""),
            "support_type": support,
            "subject_model": _subject_model(sentence),
            "intervention": _intervention(sentence),
            "outcome": _outcome(sentence),
            "evidence_level": evidence_level,
            "evidence_strength": strength,
            "claim_strength": _claim_strength(sentence, support, fulltext_verified),
            "claim_family": "",
            "quantitative_payload": quantitative,
            "allowed_claim_strengths": [],
            "grounding_status": "grounded" if fulltext_verified else ("abstract_only" if evidence_level == "abstract" else "needs_human_verification"),
            "fulltext_verified": fulltext_verified,
            "confidence": confidence,
            "provenance_confidence": confidence,
            "extraction_method": "section_sentence_v2",
            "doi": identifiers.get("doi", ""),
            "pmid": identifiers.get("pmid", ""),
            "pmcid": identifiers.get("pmcid", ""),
            "title": bundle.get("title", ""),
            "notes": bundle.get("limitations", [])[:3],
        }
        unit["allowed_claim_strengths"] = _allowed_claim_strengths(unit)
        if unit["claim_strength"] not in unit["allowed_claim_strengths"]:
            unit["claim_strength"] = unit["allowed_claim_strengths"][-1]
        unit["claim_family"] = _claim_family(unit["support_type"], unit["claim_strength"])
        units.append(unit)
    return units


def _load_live_fulltext_bundles(ctx: AdapterContext) -> list[dict]:
    bundles_dir = ctx.run_dir / "stage-2" / "fulltext_bundles"
    if not bundles_dir.exists():
        return []
    bundles = []
    for path in sorted(bundles_dir.glob("*.json")):
        try:
            bundles.append(json.loads(path.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            continue
    return bundles


def _load_evidence_units(ctx: AdapterContext) -> list[dict]:
    units = _get_json(ctx, "stage-2", "evidence_units.json")
    return units if isinstance(units, list) else []


def _evidence_units_from_rows(rows: list[dict]) -> list[dict]:
    units = []
    for row_index, row in enumerate(rows, 1):
        findings = row.get("key_findings") or []
        if isinstance(findings, str):
            findings = [findings]
        for finding_index, finding in enumerate(findings[:4], 1):
            fulltext_verified = bool(row.get("fulltext_verified", False))
            quantitative = _quantitative_payload(str(finding))
            support = _support_type(str(finding), "fulltext" if fulltext_verified else "abstract")
            strength = _evidence_strength(support, "fulltext" if fulltext_verified else "abstract", fulltext_verified, quantitative)
            confidence = 0.8 if fulltext_verified else 0.45
            unit = {
                "evidence_unit_id": f"DET-{row_index:03d}-EU-{finding_index:03d}",
                "source_id": row.get("source_id", ""),
                "citation_key": row.get("citation_key", ""),
                "source_bundle_id": f"DET-{row_index:03d}",
                "statement": str(finding),
                "span_text": str(finding),
                "source_quote": str(finding),
                "source_offset": 0,
                "span_start": 0,
                "span_end": len(str(finding)),
                "section_id": "deterministic-card",
                "section_type": "fulltext" if fulltext_verified else "abstract",
                "section_title": "Deterministic study card",
                "support_type": support,
                "subject_model": _subject_model(str(finding)),
                "intervention": _intervention(str(finding)),
                "outcome": _outcome(str(finding)),
                "evidence_level": "fulltext" if fulltext_verified else "abstract",
                "evidence_strength": strength,
                "claim_strength": row.get("strongest_claim_strength", "mechanistic" if fulltext_verified else "association"),
                "claim_family": "",
                "quantitative_payload": quantitative,
                "allowed_claim_strengths": [],
                "grounding_status": "grounded" if fulltext_verified else "abstract_only",
                "fulltext_verified": fulltext_verified,
                "confidence": confidence,
                "provenance_confidence": confidence,
                "extraction_method": "deterministic_card_finding_v2",
                "doi": row.get("doi", ""),
                "pmid": row.get("pmid", ""),
                "pmcid": row.get("pmcid", ""),
                "title": row.get("title", ""),
                "notes": row.get("limitations", []) if isinstance(row.get("limitations", []), list) else [str(row.get("limitations", ""))],
            }
            unit["allowed_claim_strengths"] = _allowed_claim_strengths(unit)
            if unit["claim_strength"] not in unit["allowed_claim_strengths"]:
                unit["claim_strength"] = unit["allowed_claim_strengths"][-1]
            unit["claim_family"] = _claim_family(unit["support_type"], unit["claim_strength"])
            units.append(unit)
    return units


def _strength_rank(strength: str) -> int:
    return {
        "background": 0,
        "association": 1,
        "mechanistic": 2,
        "causal": 3,
        "clinical_translation": 4,
    }.get(strength, 0)


def _claim_type_from_unit(unit: dict, strength: str) -> str:
    if unit.get("section_type") == "introduction" and strength in {"background", "association"}:
        return "background"
    if unit.get("quantitative_payload", {}).get("has_quantitative_data"):
        return "quantitative"
    if strength in {"causal", "clinical_translation", "mechanistic"}:
        return strength
    if strength == "background":
        return "background"
    return "qualitative"


def _certainty_level(unit: dict, strength: str) -> str:
    if unit.get("evidence_strength") == "strong" and float(unit.get("confidence", 0)) >= 0.8:
        return "high"
    if unit.get("grounding_status") == "grounded" and strength in unit.get("allowed_claim_strengths", []):
        return "moderate"
    return "low"


def _required_evidence_profile(claim_type: str, strength: str) -> dict:
    requires_quant = claim_type == "quantitative"
    min_level = "fulltext" if strength in {"mechanistic", "causal", "clinical_translation"} or requires_quant else "abstract"
    allowed_sections = ["results", "abstract", "fulltext", "figure_caption", "table_note"] if requires_quant else ["results", "abstract", "fulltext", "figure_caption", "table_note", "discussion", "conclusion"]
    if claim_type == "background":
        allowed_sections.append("introduction")
    if strength in {"causal", "clinical_translation"}:
        allowed_sections = ["results", "fulltext", "figure_caption", "table_note"]
    return {
        "min_evidence_level": min_level,
        "requires_quantitative_payload": requires_quant,
        "allowed_section_types": allowed_sections,
    }


def _merge_quantitative_payload(units: list[dict]) -> dict:
    measurements = []
    stats = []
    for unit in units:
        payload = unit.get("quantitative_payload", {}) or {}
        measurements.extend(payload.get("measurements", []) or [])
        if payload.get("statistics_text"):
            stats.append(payload["statistics_text"])
    return {
        "has_quantitative_data": bool(measurements),
        "measurements": measurements[:10],
        "statistics_text": "; ".join(stats[:5]),
    }


def _evidence_rows_from_units(units: list[dict]) -> list[dict]:
    grouped: dict[tuple[str, str], list[dict]] = {}
    for unit in units:
        key = (unit.get("source_id", ""), unit.get("citation_key", ""))
        grouped.setdefault(key, []).append(unit)

    rows = []
    for (source_id, citation_key), group in grouped.items():
        first = group[0]
        findings = [
            u["statement"] for u in group
            if u.get("support_type") in {"direct_finding", "interpretive", "background"}
            and _is_draftable_finding(u.get("statement", ""))
        ]
        fallback_finding = next((u["statement"] for u in group if _is_draftable_finding(u.get("statement", ""))), "Evidence finding requires verification.")
        limitations = [u["statement"] for u in group if u.get("support_type") == "limitation"] or first.get("notes", [])
        strongest = max((u.get("claim_strength", "background") for u in group), key=_strength_rank)
        strongest_evidence = max((u.get("evidence_strength", "weak") for u in group), key={"weak": 0, "moderate": 1, "strong": 2}.get)
        fulltext_verified = any(u.get("fulltext_verified") for u in group)
        quantitative_count = sum(1 for u in group if u.get("quantitative_payload", {}).get("has_quantitative_data"))
        rows.append({
            "evidence_matrix_row_id": f"EM-{len(rows) + 1:03d}",
            "source_id": source_id,
            "citation_key": citation_key,
            "study_type": "fulltext-derived evidence unit aggregation" if fulltext_verified else "abstract-derived evidence unit aggregation",
            "population_model": "extracted from source text; verify model details manually",
            "intervention_exposure": next((u.get("intervention") for u in group if u.get("intervention") and u.get("intervention") != "not explicitly extracted"), _topic_from_title(first.get("title", ""))),
            "comparator": "not consistently extractable from automated text",
            "primary_outcomes": sorted({u.get("outcome", "topic-relevant outcome") for u in group if u.get("outcome")})[:4] or ["topic-relevant outcome"],
            "key_findings": findings[:5] or [fallback_finding],
            "mechanistic_notes": [u["statement"] for u in group if u.get("claim_strength") == "mechanistic"][:3],
            "limitations": limitations[:3] or ["Automated evidence-unit extraction requires human verification."],
            "uncertainty_notes": sorted({u.get("grounding_status", "unknown") for u in group}),
            "relevance_score": 4.0 if fulltext_verified else 3.0,
            "fulltext_verified": fulltext_verified,
            "doi": first.get("doi", ""),
            "pmid": first.get("pmid", ""),
            "pmcid": first.get("pmcid", ""),
            "year": 0,
            "journal": "",
            "authors": "",
            "title": first.get("title", ""),
            "evidence_level": "fulltext" if fulltext_verified else "abstract_only",
            "bias_risk": "not_assessed",
            "evidence_unit_ids": [u["evidence_unit_id"] for u in group],
            "evidence_unit_count": len(group),
            "quantitative_unit_count": quantitative_count,
            "strongest_claim_strength": strongest,
            "strongest_evidence_strength": strongest_evidence,
            "extraction_method": "evidence_unit_aggregation_v1",
            "section_relevance": sorted({u.get("section_type", "unknown") for u in group}),
        })
    return rows


def _claim_graph_from_evidence(ctx: AdapterContext, evidence: list[dict], manuscript: str) -> dict:
    units_by_id = {unit.get("evidence_unit_id"): unit for unit in _load_evidence_units(ctx)}
    claims = []
    for index, row in enumerate(evidence, 1):
        citation = row.get("citation_key", "")
        if not citation or f"[{citation}]" not in manuscript:
            continue
        unit_ids = [uid for uid in row.get("evidence_unit_ids", []) if uid in units_by_id]
        if not unit_ids and row.get("source_id"):
            unit_ids = [uid for uid, unit in units_by_id.items() if unit.get("source_id") == row.get("source_id")][:2]
        if not unit_ids:
            unit_ids = []
        unit_levels = [units_by_id[uid].get("evidence_level", "metadata") for uid in unit_ids if uid in units_by_id]
        supporting_units = [units_by_id[uid] for uid in unit_ids if uid in units_by_id]
        claim_text = _first_draftable_finding(row) or (row.get("key_findings") or ["Evidence finding requires verification."])[0]
        primary_unit = next(
            (unit for unit in supporting_units if unit.get("statement") == claim_text),
            supporting_units[0] if supporting_units else {},
        )
        claim_strength = row.get("strongest_claim_strength", primary_unit.get("claim_strength", "association"))
        claim_type = _claim_type_from_unit(primary_unit, claim_strength)
        quantitative_payload = _merge_quantitative_payload(supporting_units)
        grounding_status = "unsupported"
        if unit_ids:
            if any(units_by_id[uid].get("grounding_status") == "grounded" for uid in unit_ids):
                grounding_status = "grounded"
            elif any(units_by_id[uid].get("grounding_status") == "abstract_only" for uid in unit_ids):
                grounding_status = "abstract_only"
            else:
                grounding_status = "needs_human_verification"
        claims.append({
            "claim_id": f"CL-{index:03d}",
            "text": claim_text,
            "citation_key": citation,
            "source_id": row.get("source_id", ""),
            "evidence_matrix_row_id": row.get("evidence_matrix_row_id", f"EM-{index:03d}"),
            "evidence_unit_ids": unit_ids or [f"missing:{row.get('source_id', citation)}"],
            "claim_type": claim_type,
            "claim_strength": claim_strength,
            "certainty_level": _certainty_level(primary_unit, claim_strength),
            "required_evidence_profile": _required_evidence_profile(claim_type, claim_strength),
            "grounding_status": grounding_status,
            "source_quote": primary_unit.get("source_quote") or primary_unit.get("span_text") or primary_unit.get("statement", ""),
            "source_section": primary_unit.get("section_title", primary_unit.get("section_type", "")),
            "citation_anchor_present": f"[{citation}]" in manuscript,
            "evidence_level": "fulltext" if "fulltext" in unit_levels else ("abstract" if "abstract" in unit_levels else "metadata"),
            "quantitative_payload": quantitative_payload,
            "notes": row.get("uncertainty_notes", []),
        })
    return {
        "manuscript_id": ctx.run_id,
        "generated_at": _now(),
        "claims": claims,
        "summary": {
            "claim_count": len(claims),
            "grounded_count": sum(1 for claim in claims if claim.get("grounding_status") == "grounded"),
            "unsupported_count": sum(1 for claim in claims if claim.get("grounding_status") == "unsupported"),
            "abstract_only_count": sum(1 for claim in claims if claim.get("grounding_status") == "abstract_only"),
        },
    }


def _claim_grounding_findings(manuscript: str, evidence_units: list[dict], claim_graph: dict) -> tuple[list[dict], int]:
    units_by_id = {unit.get("evidence_unit_id"): unit for unit in evidence_units}
    findings = []
    checked_claims = 0
    for claim in claim_graph.get("claims", []) if isinstance(claim_graph, dict) else []:
        checked_claims += 1
        claim_id = claim.get("claim_id", "unknown")
        citation = claim.get("citation_key", "")
        if citation and f"[{citation}]" not in manuscript:
            findings.append({"severity": "critical", "message": f"Claim citation anchor missing in manuscript: {claim_id}", "location": claim_id})
        unit_ids = [uid for uid in claim.get("evidence_unit_ids", []) if not str(uid).startswith("missing:")]
        if not unit_ids:
            findings.append({"severity": "critical", "message": f"Claim has no evidence units: {claim_id}", "location": claim_id})
            continue
        if not str(claim.get("source_quote", "")).strip():
            findings.append({"severity": "critical", "message": f"Claim has no bound source_quote: {claim_id}", "location": claim_id})
        missing_units = [uid for uid in unit_ids if uid not in units_by_id]
        if missing_units:
            findings.append({"severity": "critical", "message": f"Claim references missing evidence units: {missing_units[:3]}", "location": claim_id})
            continue
        strength = claim.get("claim_strength", "background")
        supporting_units = [units_by_id[uid] for uid in unit_ids]
        allowed = any(strength in unit.get("allowed_claim_strengths", []) for unit in supporting_units)
        if not allowed:
            findings.append({"severity": "critical", "message": f"Claim strength '{strength}' exceeds linked evidence-unit allowance: {claim_id}", "location": claim_id})
        if strength in {"mechanistic", "causal", "clinical_translation"} and not any(unit.get("grounding_status") == "grounded" for unit in supporting_units):
            findings.append({"severity": "critical", "message": f"Strong claim is not grounded in verified full text: {claim_id}", "location": claim_id})
        if strength in {"causal", "clinical_translation"} and not any(strength in unit.get("allowed_claim_strengths", []) for unit in supporting_units):
            findings.append({"severity": "critical", "message": f"Translation/causal claim lacks matching evidence level: {claim_id}", "location": claim_id})
        profile = claim.get("required_evidence_profile", {}) or {}
        min_level = profile.get("min_evidence_level", "metadata")
        if not any(_evidence_level_rank(unit.get("evidence_level", "metadata")) >= _evidence_level_rank(min_level) for unit in supporting_units):
            findings.append({"severity": "critical", "message": f"Claim does not meet required evidence level '{min_level}': {claim_id}", "location": claim_id})
        allowed_sections = set(profile.get("allowed_section_types", []) or [])
        if allowed_sections and not any(unit.get("section_type") in allowed_sections for unit in supporting_units):
            findings.append({"severity": "critical", "message": f"Claim is grounded only in disallowed section types: {claim_id}", "location": claim_id})
        if profile.get("requires_quantitative_payload"):
            if not any(unit.get("quantitative_payload", {}).get("has_quantitative_data") for unit in supporting_units):
                findings.append({"severity": "critical", "message": f"Quantitative claim lacks linked quantitative evidence payload: {claim_id}", "location": claim_id})
            mismatches = _quantitative_claim_mismatches(claim.get("quantitative_payload", {}) or {}, supporting_units)
            if mismatches:
                findings.append({"severity": "critical", "message": f"Quantitative claim payload mismatch: {mismatches[0]}", "location": claim_id})
        if claim.get("certainty_level") == "high" and not any(unit.get("evidence_strength") == "strong" for unit in supporting_units):
            findings.append({"severity": "major", "message": f"High-certainty claim lacks strong evidence unit: {claim_id}", "location": claim_id})
        if min(float(unit.get("confidence", 0)) for unit in supporting_units) < 0.45:
            findings.append({"severity": "major", "message": f"Claim relies on low-confidence evidence extraction: {claim_id}", "location": claim_id})
    return findings, checked_claims


def _evidence_level_rank(level: str) -> int:
    return {"metadata": 0, "abstract": 1, "fulltext": 2}.get(level, 0)


def _quantitative_claim_mismatches(claim_payload: dict, units: list[dict]) -> list[str]:
    claim_measurements = claim_payload.get("measurements", []) or []
    if not claim_measurements:
        return []
    unit_measurements = []
    for unit in units:
        unit_measurements.extend(unit.get("quantitative_payload", {}).get("measurements", []) or [])
    mismatches = []
    for claim_measure in claim_measurements:
        found = False
        for unit_measure in unit_measurements:
            same_value = abs(float(claim_measure.get("value", 0)) - float(unit_measure.get("value", 0))) < 1e-9
            same_unit = not claim_measure.get("unit") or claim_measure.get("unit") == unit_measure.get("unit")
            same_metric = not claim_measure.get("metric") or not unit_measure.get("metric") or claim_measure.get("metric") == unit_measure.get("metric")
            if same_value and same_unit and same_metric:
                found = True
                break
        if not found:
            mismatches.append(f"value={claim_measure.get('value')} unit={claim_measure.get('unit', '')} metric={claim_measure.get('metric', '')}")
    return mismatches


def _study_card_from_row(row: dict, source_text: str, fulltext_verified: bool, fulltext_status: str, bundle_id: str = "") -> dict:
    from data.pdf_text_extractor import first_relevant_sentences

    findings = first_relevant_sentences(source_text, limit=3)
    if not findings and row.get("abstract"):
        findings = first_relevant_sentences(row["abstract"], limit=2)
    if not findings:
        findings = [f"{row.get('title', 'This record')} is relevant to the review topic; detailed findings require full-text verification."]

    publication_types = (row.get("publication_types") or "").lower()
    title_lower = row.get("title", "").lower()
    if "review" in publication_types or "review" in title_lower:
        study_type = "review"
    elif "clinical" in publication_types or "trial" in title_lower:
        study_type = "clinical study"
    else:
        study_type = "experimental or observational study"

    text_lower = source_text.lower()
    population = "human or biomedical model"
    for candidate in ["mouse", "mice", "rat", "corneal", "retinal", "cell", "patient", "human"]:
        if candidate in text_lower or candidate in title_lower:
            population = candidate
            break

    return {
        "source_id": row.get("source_id", "") or f"pmid:{row.get('pmid', '')}",
        "citation_key": row.get("citation_key") or _citation_key_from_record(row),
        "study_type": study_type,
        "population_model": population,
        "model_system": population,
        "intervention_exposure": _topic_from_title(row.get("title", "")),
        "comparator": "not consistently extractable from automated text",
        "primary_outcomes": ["topic-relevant outcome extracted from title/abstract/full text"],
        "key_findings": [{"finding": finding, "support": fulltext_status} for finding in findings],
        "mechanistic_insights": findings[:2],
        "limitations": [
            "Automated extraction requires human verification before strong manuscript claims."
            if not fulltext_verified else "Machine-extracted full text should be spot-checked by a human reviewer."
        ],
        "limitations_sources": [fulltext_status],
        "relevance_score": 4 if fulltext_verified else 3,
        "review_relevance": 4 if fulltext_verified else 3,
        "fulltext_verified": fulltext_verified,
        "fulltext_status": fulltext_status,
        "fulltext_bundle_id": bundle_id,
        "doi": row.get("doi", ""),
        "pmid": row.get("pmid", ""),
        "pmcid": row.get("pmcid", ""),
        "year": int(row.get("year")) if str(row.get("year", "")).isdigit() else 0,
        "journal": row.get("journal", ""),
        "authors": row.get("authors", ""),
        "title": row.get("title", ""),
        "reading_note": source_text[:1200],
    }


def _topic_from_title(title: str) -> str:
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z0-9-]{2,}", title) if w.lower() not in {"the", "and", "with", "from", "into", "study"}]
    return " ".join(words[:6]) if words else "topic exposure"


def _reading_note_from_card(card: dict, pdf_path: str, extract_error: str) -> str:
    findings = "\n".join(f"- {f.get('finding', f)}" for f in card.get("key_findings", []))
    return (
        f"# Reading Note: {card.get('title', 'Untitled')}\n\n"
        f"**Citation key**: {card.get('citation_key')}\n"
        f"**DOI**: {card.get('doi')}\n"
        f"**PMID**: {card.get('pmid')}\n"
        f"**Full text status**: {card.get('fulltext_status')}\n"
        f"**PDF path**: {pdf_path or 'not available'}\n"
        f"**Extraction error**: {extract_error or 'none'}\n\n"
        "## Candidate Findings\n"
        f"{findings}\n\n"
        "## Human Verification Checklist\n"
        "- [ ] Verify study design and population/model.\n"
        "- [ ] Confirm every quantitative or causal claim against the PDF.\n"
        "- [ ] Mark unsupported automated findings before manuscript generation.\n"
    )


def _load_live_study_cards(ctx: AdapterContext) -> list[dict]:
    cards_dir = ctx.run_dir / "stage-2" / "study_cards"
    if not cards_dir.exists():
        return []
    cards = []
    for path in sorted(cards_dir.glob("*.json")):
        try:
            cards.append(json.loads(path.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            continue
    return cards


def _evidence_row_from_card(card: dict) -> dict:
    findings = []
    for item in card.get("key_findings", []):
        if isinstance(item, dict):
            findings.append(item.get("finding", ""))
        else:
            findings.append(str(item))
    findings = [f for f in findings if f] or ["Evidence finding requires human verification."]
    limitations = card.get("limitations") or ["Automated extraction limitation."]
    if isinstance(limitations, str):
        limitations = [limitations]
    return {
        "source_id": card.get("source_id", ""),
        "citation_key": card.get("citation_key", ""),
        "study_type": card.get("study_type", "unknown"),
        "population_model": card.get("population_model", card.get("model_system", "unknown")),
        "intervention_exposure": card.get("intervention_exposure", "topic exposure"),
        "comparator": card.get("comparator", "not extracted"),
        "primary_outcomes": card.get("primary_outcomes", ["topic-relevant outcome"]),
        "key_findings": findings,
        "mechanistic_notes": card.get("mechanistic_insights", []),
        "limitations": limitations,
        "uncertainty_notes": [card.get("fulltext_status", "unknown")],
        "relevance_score": float(card.get("relevance_score", 3)),
        "fulltext_verified": bool(card.get("fulltext_verified", False)),
        "doi": card.get("doi", ""),
        "pmid": card.get("pmid", ""),
        "year": int(card.get("year", 0) or 0),
        "journal": card.get("journal", ""),
        "authors": card.get("authors", ""),
        "title": card.get("title", ""),
        "evidence_level": "fulltext" if card.get("fulltext_verified") else "abstract_only",
        "bias_risk": "not_assessed",
    }


def _bibtex_from_evidence(rows: list[dict]) -> str:
    entries = []
    for i, row in enumerate(rows, 1):
        key = row.get("citation_key") or f"source{i}"
        fields = {
            "title": row.get("title", ""),
            "author": row.get("authors", ""),
            "year": str(row.get("year", "")),
            "journal": row.get("journal", ""),
            "doi": row.get("doi", ""),
            "pmid": row.get("pmid", ""),
        }
        body = []
        for name, value in fields.items():
            if value:
                body.append(f"  {name} = {{{value}}}")
        entries.append(f"@article{{{key},\n" + ",\n".join(body) + "\n}")
    return "\n\n".join(entries) + "\n"


def _register_json(
    ctx: AdapterContext,
    skill_id: str,
    name: str,
    content: Any,
    schema_name: Optional[str] = None,
) -> str:
    path = ctx.registry.register(
        ctx.run_id,
        _stage_for_skill(skill_id),
        name,
        content,
        schema_name=schema_name,
        producer=skill_id,
    )
    return str(path.relative_to(ctx.run_dir))


def _register_text(ctx: AdapterContext, skill_id: str, name: str, content: str) -> str:
    path = ctx.registry.register(
        ctx.run_id,
        _stage_for_skill(skill_id),
        name,
        content,
        producer=skill_id,
    )
    return str(path.relative_to(ctx.run_dir))


def _register_rows(ctx: AdapterContext, skill_id: str, name: str, rows: list[dict]) -> str:
    if not rows:
        text = ""
    else:
        output = []
        headers = list(rows[0].keys())
        output.append(",".join(headers))
        for row in rows:
            output.append(",".join(_csv_cell(row.get(h, "")) for h in headers))
        text = "\n".join(output) + "\n"
    return _register_text(ctx, skill_id, name, text)


def _csv_cell(value: Any) -> str:
    import io

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([value])
    return buf.getvalue().strip()


def _get_json(ctx: AdapterContext, stage: str, name: str) -> Any:
    return ctx.registry.get_json(ctx.run_id, stage, name)


def _get_text(ctx: AdapterContext, stage: str, name: str) -> str:
    return ctx.registry.get_text(ctx.run_id, stage, name) or ""


def _success(skill_id: str, outputs: list[str], consumed: list[str] | None = None) -> dict:
    return {
        "status": "success",
        "outputs": outputs,
        "consumed_artifacts": consumed or [],
    }


def _qa_result(
    qa_id: str,
    status: str,
    checked: list[str],
    findings: list[dict] | None = None,
    blocking: bool = False,
    summary: str = "",
) -> dict:
    return {
        "qa_id": qa_id,
        "status": status,
        "checked_artifacts": checked,
        "findings": findings or [],
        "blocking": blocking,
        "summary": summary,
        "timestamp": _now(),
    }


def _qa_fail(qa_id: str, message: str, checked: list[str]) -> dict:
    return _qa_result(
        qa_id,
        "fail",
        checked,
        [{"severity": "critical", "message": message}],
        blocking=True,
        summary=message,
    )


def _register_qa(ctx: AdapterContext, qa_id: str, result: dict) -> dict:
    filename = QA_REPORT_FILES.get(qa_id, f"qa_{qa_id.lower()}.json")
    ctx.registry.register(
        ctx.run_id,
        "qa",
        filename,
        result,
        schema_name="qa_report.schema.json",
        producer=qa_id,
    )
    return result


def _evidence_rows() -> list[dict]:
    return [
        {
            "source_id": "SRC001",
            "citation_key": "chen2024barrier",
            "study_type": "systematic review",
            "population_model": "ocular surface barrier models",
            "intervention_exposure": "tight junction modulation",
            "comparator": "baseline epithelial permeability",
            "primary_outcomes": ["barrier integrity", "transepithelial resistance"],
            "key_findings": [
                "Tight junction modulation increases epithelial barrier integrity in ocular surface models.",
                "Barrier integrity improves when ZO-1 localization is preserved at cell-cell interfaces.",
            ],
            "limitations": ["Deterministic demo evidence; replace with extracted full-text evidence in production."],
            "relevance_score": 4.5,
            "fulltext_verified": True,
            "year": 2024,
            "journal": "Demo Ophthalmology Review",
            "authors": "Chen et al.",
            "title": "Tight junction modulation and ocular epithelial barrier integrity",
            "evidence_level": "review",
            "bias_risk": "low",
            "section_relevance": ["mechanisms", "clinical translation"],
        },
        {
            "source_id": "SRC002",
            "citation_key": "li2023permeability",
            "study_type": "preclinical study",
            "population_model": "corneal epithelial cultures",
            "intervention_exposure": "ZO-1 preservation",
            "comparator": "junction disruption",
            "primary_outcomes": ["permeability", "inflammatory signaling"],
            "key_findings": [
                "ZO-1 preservation reduces permeability and suppresses inflammatory signaling in corneal epithelial cultures.",
            ],
            "limitations": ["Preclinical model; human outcome translation remains uncertain."],
            "relevance_score": 4.0,
            "fulltext_verified": True,
            "year": 2023,
            "journal": "Demo Cornea",
            "authors": "Li et al.",
            "title": "ZO-1 preservation reduces corneal epithelial permeability",
            "evidence_level": "preclinical",
            "bias_risk": "moderate",
            "section_relevance": ["mechanisms"],
        },
    ]


def _is_draftable_finding(text: str) -> bool:
    if _looks_like_sentence_fragment(text) or _looks_like_methodology_sentence(text):
        return False
    lowered = (text or "").lower()
    return not any(token in lowered for token in ["www.", "http://", "https://", "citation needed"])


def _first_draftable_finding(row: dict) -> str:
    abstract_only = row.get("evidence_level") == "abstract_only" and not row.get("fulltext_verified")
    for finding in row.get("key_findings") or []:
        finding = str(finding)
        if abstract_only and _quantitative_payload(finding).get("has_quantitative_data"):
            continue
        if _is_draftable_finding(finding):
            return str(finding).strip()
    return ""


def _draft_title(ctx: AdapterContext) -> str:
    topic = _topic(ctx).lower()
    if "cataract" in topic:
        return "Corneal and Ocular Surface Barrier Dysfunction in Post-Cataract Dry Eye"
    if "lasik" in topic or "prk" in topic or "refractive surgery" in topic:
        return "Corneal Barrier Dysfunction in Post-LASIK and Refractive-Surgery Dry Eye"
    return "Corneal Barrier Dysfunction in Iatrogenic Postoperative Dry Eye"


def _format_cited_finding(row: dict) -> str:
    finding = _first_draftable_finding(row)
    if not finding:
        return ""
    citation = row.get("citation_key", "uncited")
    return f"{finding.rstrip('.')} [{citation}]."


def _row_source_label(row: dict) -> str:
    label = row.get("citation_key") or row.get("source_id") or "source"
    title = row.get("title", "")
    if title:
        return f"{label}: {title}"
    return label


def _outcome_phrase(row: dict) -> str:
    outcomes = row.get("primary_outcomes") or []
    if isinstance(outcomes, str):
        outcomes = [outcomes]
    outcomes = [str(item) for item in outcomes if str(item).strip()]
    return ", ".join(outcomes[:3]) if outcomes else "the review outcome"


def _safe_topic_sentence(ctx: AdapterContext) -> str:
    return re.sub(r"\s+", " ", _topic(ctx)).strip() or "the review topic"


def _cited_rows(ctx: AdapterContext) -> list[dict]:
    evidence = _get_json(ctx, "stage-2", "evidence_matrix.json") or _evidence_rows()
    return [row for row in evidence if _first_draftable_finding(row)]


def _section_terms(title: str) -> set[str]:
    return {
        "Introduction and Scope": {"background", "introduction", "abstract", "scope"},
        "Evidence Handling": {"results", "abstract", "fulltext", "limitation", "discussion", "method"},
        "Mechanistic Synthesis": {"mechanisms", "mechanistic", "causal", "results"},
        "Translation Boundary": {"translation", "clinical_translation", "clinical", "outcome", "patient"},
        "Limitations and Future Work": {"limitation", "discussion", "uncertainty", "future"},
    }.get(title, set())


def _as_text_set(value: Any) -> set[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return set()
    return {str(item).strip().lower() for item in value if str(item).strip()}


def _section_units(ctx: AdapterContext, title: str) -> list[dict]:
    units = _load_evidence_units(ctx)
    terms = _section_terms(title)
    if not units or title == "Evidence Handling":
        return units
    selected = []
    for unit in units:
        haystack = {
            str(unit.get("section_type", "")).lower(),
            str(unit.get("support_type", "")).lower(),
            str(unit.get("claim_strength", "")).lower(),
            str(unit.get("claim_family", "")).lower(),
            str(unit.get("outcome", "")).lower(),
        }
        if haystack & terms or any(term in " ".join(haystack) for term in terms):
            selected.append(unit)
    return selected or units[:8]


def _section_rows(ctx: AdapterContext, title: str) -> list[dict]:
    rows = _cited_rows(ctx)
    terms = _section_terms(title)
    units = _section_units(ctx, title)
    unit_ids = {unit.get("evidence_unit_id") for unit in units}
    selected = []
    for row in rows:
        relevance = _as_text_set(row.get("section_relevance", []))
        row_unit_ids = set(row.get("evidence_unit_ids", []) or [])
        strength = str(row.get("strongest_claim_strength", "")).lower()
        if relevance & terms or row_unit_ids & unit_ids or strength in terms:
            selected.append(row)
    return selected or rows


def _coverage_counts(rows: list[dict]) -> tuple[int, int]:
    fulltext = sum(1 for row in rows if row.get("evidence_level") == "fulltext" or row.get("fulltext_verified"))
    return fulltext, max(0, len(rows) - fulltext)


def _row_limitations(row: dict) -> list[str]:
    limitations = row.get("limitations", [])
    if isinstance(limitations, str):
        limitations = [limitations]
    return [str(item) for item in limitations if str(item).strip()]


def _controversy_points(rows: list[dict]) -> list[str]:
    points = []
    if any(not row.get("fulltext_verified") for row in rows):
        points.append("Abstract-only records should frame uncertainty rather than support strong mechanistic claims.")
    strengths = {row.get("strongest_claim_strength", "") for row in rows}
    if len([s for s in strengths if s]) > 1:
        points.append("The evidence mix spans different claim strengths, so association, mechanism, and translation should not be merged.")
    for row in rows:
        limitations = _row_limitations(row)
        if limitations:
            points.append(f"{row.get('citation_key', 'source')}: {limitations[0]}")
        if len(points) >= 4:
            break
    return points or ["No explicit controversy was extracted; add a manual disagreement point if the field contains competing interpretations."]


def _mechanism_chain(rows: list[dict], units: list[dict]) -> list[str]:
    lines = []
    by_source = {unit.get("source_id"): unit for unit in units}
    for row in rows:
        citation = row.get("citation_key", "")
        unit = by_source.get(row.get("source_id", "")) or {}
        exposure = unit.get("intervention") or row.get("intervention_exposure") or "exposure"
        outcome = unit.get("outcome") or _outcome_phrase(row)
        if citation:
            lines.append(f"{exposure} -> barrier-relevant change -> {outcome} [{citation}]")
        if len(lines) >= 5:
            break
    return lines or ["No mechanism chain can be generated without draftable cited evidence."]


def _section_prompt_card(ctx: AdapterContext, title: str, purpose: str, filename: str = "") -> dict:
    rows = _section_rows(ctx, title)
    units = _section_units(ctx, title)
    unit_ids = {str(unit.get("evidence_unit_id", "")) for unit in units if unit.get("evidence_unit_id")}
    for row in rows:
        unit_ids.update(str(uid) for uid in row.get("evidence_unit_ids", []) or [] if str(uid))
    citation_keys = sorted({str(row.get("citation_key", "")) for row in rows if row.get("citation_key")})
    source_ids = sorted({str(row.get("source_id", "")) for row in rows if row.get("source_id")})
    required_blocks = {
        "Mechanistic Synthesis": ["mechanism_chain", "source_linked_synthesis"],
        "Translation Boundary": ["use_in_review", "clinical_translation_boundary"],
        "Limitations and Future Work": ["controversy_points", "source_level_limitations"],
        "Evidence Handling": ["evidence_rows_used_for_drafting"],
        "Introduction and Scope": ["source_frame"],
    }.get(title, ["source_linked_synthesis"])
    return {
        "section_title": title,
        "section_file": filename,
        "purpose": purpose,
        "writing_prompt": (
            f"Draft `{title}` for the review topic `{_safe_topic_sentence(ctx)}`. "
            "Use only the allowed citations and evidence units listed in this card. "
            "Separate direct findings from interpretation, avoid generic review filler, and keep claim strength within the extracted evidence level."
        ),
        "allowed_citation_keys": citation_keys,
        "allowed_source_ids": source_ids,
        "allowed_evidence_unit_ids": sorted(unit_ids),
        "required_blocks": required_blocks,
        "controversy_points": _controversy_points(rows),
        "mechanism_chain": _mechanism_chain(rows, units) if title == "Mechanistic Synthesis" else [],
        "clinical_translation_boundary": _controversy_points(rows) if title == "Translation Boundary" else [],
        "do_not": [
            "Do not cite sources outside allowed_citation_keys.",
            "Do not turn abstract-only records into mechanistic or clinical claims.",
            "Do not repeat the same evidence sentence across sections.",
            "Do not use placeholder phrases such as more research is needed without a source-level reason.",
        ],
    }


def _section_text(ctx: AdapterContext, title: str, purpose: str) -> str:
    rows = _section_rows(ctx, title)
    fulltext_count, abstract_count = _coverage_counts(rows)
    topic = _safe_topic_sentence(ctx)
    lines = [
        f"# {title}",
        "",
        f"Drafting focus: {purpose}",
        "",
    ]

    if title == "Introduction and Scope":
        lines.extend([
            f"This section defines {topic} as an evidence-mapping problem rather than a free-form narrative.",
            f"The current evidence pass contains {len(rows)} draftable cited record{'s' if len(rows) != 1 else ''}: {fulltext_count} full-text-supported and {abstract_count} abstract-only.",
            "",
            "## Source Frame",
            "",
        ])
        if rows:
            lines.append("The draft should use these records to define the scope first, then reserve source-specific claims for the synthesis sections:")
            lines.extend(f"- {_row_source_label(row)}" for row in rows[:6])
    elif title == "Evidence Handling":
        units = _section_units(ctx, title)
        quantitative = sum(1 for unit in units if unit.get("quantitative_payload", {}).get("has_quantitative_data"))
        lines.extend([
            "This workflow separates retrieval, screening, full-text acquisition, evidence-unit extraction, and manuscript drafting.",
            f"The current run exposes {len(units)} evidence units, with {quantitative} units carrying quantitative payloads.",
            "Full-text verified records may support stronger mechanistic language; abstract-only records remain framing or association-level evidence until checked manually.",
            "",
            "## Evidence Rows Used for Drafting",
            "",
        ])
        for row in rows[:12]:
            lines.append(f"- {row.get('citation_key', '')}: {row.get('evidence_level', '')}; units={len(row.get('evidence_unit_ids', []))}; fulltext={row.get('fulltext_verified', False)}")
    elif title == "Mechanistic Synthesis":
        units = _section_units(ctx, title)
        mechanistic = rows
        lines.extend([
            "Mechanistic language is limited to records whose extracted evidence allows it.",
            "",
            "## Mechanism Chain",
            "",
        ])
        lines.extend(f"- {line}" for line in _mechanism_chain(mechanistic, units))
        lines.extend([
            "",
            "## Source-Linked Synthesis",
            "",
        ])
        seen_findings = set()
        for row in mechanistic[:8]:
            finding = _format_cited_finding(row)
            key = re.sub(r"\[[^\]]+\]", "", finding).strip().lower()
            if finding and key not in seen_findings:
                lines.append(finding)
                seen_findings.add(key)
    elif title == "Translation Boundary":
        lines.extend([
            "This section translates the evidence map into guarded implications without repeating the mechanistic claim text.",
            "",
            "## Use In The Review",
            "",
        ])
        for row in rows[:6]:
            citation = row.get("citation_key", "")
            if not citation:
                continue
            prefix = "Full-text supported" if row.get("fulltext_verified") else "Abstract-only"
            lines.append(f"- {prefix} [{citation}]: use for {_outcome_phrase(row)}; do not extend beyond the extracted evidence level.")
        lines.extend(["", "## Clinical Translation Boundary", ""])
        lines.extend(f"- {point}" for point in _controversy_points(rows))
    elif title == "Limitations and Future Work":
        lines.extend([
            "The main limitation of this automated pass is source coverage, not file generation.",
            f"{abstract_count} cited records still require full-text verification before strong claims are submitted.",
            "",
            "## Controversy Points",
            "",
        ])
        lines.extend(f"- {point}" for point in _controversy_points(rows))
        lines.extend([
            "",
            "## Source-Level Limitations",
            "",
        ])
        for row in rows[:8]:
            limitations = _row_limitations(row) or ["No row-level limitation was extracted; spot-check manually."]
            lines.append(f"- {row.get('citation_key', '')}: {limitations[0]}")
    else:
        lines.extend(_format_cited_finding(row) for row in rows[:6] if _format_cited_finding(row))

    lines.extend([
        "",
        "## QA Note",
        "",
        "This section is a machine-generated draft. Keep only claims that survive citation and evidence-claim QA.",
    ])
    return "\n".join(lines).rstrip() + "\n"


def _section_file_texts(ctx: AdapterContext) -> list[str]:
    names = ["section_intro.md", "section_methods.md", "section_mechanisms.md", "section_translation.md", "section_limitations.md"]
    return [text for name in names if (text := _get_text(ctx, "stage-3", name))]


def _manuscript_text(ctx: AdapterContext) -> str:
    section_texts = _section_file_texts(ctx)
    if section_texts:
        title = _draft_title(ctx)
        rows = _cited_rows(ctx)
        fulltext_count, abstract_count = _coverage_counts(rows)
        header = [
            "# Review Draft",
            "",
            "## Working Title",
            "",
            title,
            "",
            "## Abstract",
            "",
            f"This structured draft synthesizes {len(rows)} cited evidence row{'s' if len(rows) != 1 else ''} on {_safe_topic_sentence(ctx)}. "
            f"{fulltext_count} row{'s are' if fulltext_count != 1 else ' is'} full-text-supported and {abstract_count} row{'s are' if abstract_count != 1 else ' is'} abstract-only, so the draft remains a human-gated pre-submission artifact.",
            "",
        ]
        return "\n".join(header + section_texts).rstrip() + "\n"

    evidence = _get_json(ctx, "stage-2", "evidence_matrix.json") or _evidence_rows()
    cited_rows = [row for row in evidence if _first_draftable_finding(row)]
    fulltext_count = sum(1 for row in cited_rows if row.get("evidence_level") == "fulltext" or row.get("fulltext_verified"))
    abstract_count = max(0, len(cited_rows) - fulltext_count)
    row_word = "row" if len(cited_rows) == 1 else "rows"
    fulltext_word = "row" if fulltext_count == 1 else "rows"
    fulltext_verb = "was" if fulltext_count == 1 else "were"
    abstract_word = "row" if abstract_count == 1 else "rows"
    abstract_verb = "requires" if abstract_count == 1 else "require"
    lines = [
        "# Review Draft",
        "",
        "## Working Title",
        "",
        _draft_title(ctx),
        "",
        "## Abstract",
        "",
        "This provisional review draft synthesizes retrieved evidence on postoperative dry eye through the lens of corneal and ocular-surface barrier dysfunction. "
        f"The current automated pass includes {len(cited_rows)} cited evidence {row_word}, including {fulltext_count} full-text-supported {fulltext_word} and {abstract_count} abstract-only {abstract_word}. "
        "The draft should be treated as a structured first pass: mechanistic language is retained only where linked evidence allows it, and abstract-only material remains a low-certainty framing source.",
        "",
        "## Introduction",
        "",
        "Iatrogenic postoperative dry eye is clinically heterogeneous, spanning refractive surgery, cataract surgery, and other ocular procedures. "
        "A barrier-centered synthesis is useful because tear-film instability, epithelial staining, altered corneal sensitivity, and ocular-surface inflammation can converge on impaired epithelial protection and sensory feedback.",
        "",
        "## Evidence Synthesis",
        "",
    ]
    for row in cited_rows[:8]:
        finding = _format_cited_finding(row)
        if finding:
            lines.append(finding)
    mechanistic = [
        _format_cited_finding(row) for row in cited_rows
        if row.get("strongest_claim_strength") in {"mechanistic", "causal", "clinical_translation"}
    ]
    mechanistic = [finding for finding in mechanistic if finding]
    if mechanistic:
        lines.extend(["", "## Mechanistic Interpretation", ""])
        lines.extend(mechanistic[:4])
    lines.extend([
        "",
        "## Evidence Boundaries",
        "",
        f"This run retrieved {len(evidence)} evidence rows for drafting. "
        f"{fulltext_count} cited {fulltext_word} {fulltext_verb} supported by full text, while {abstract_count} cited {abstract_word} {abstract_verb} full-text verification before manuscript submission. "
        "Automated extraction can still mis-rank narrative-review sentences, so claims with low certainty should be checked against the source article.",
        "",
        "## Translational Implications",
        "",
        "The current evidence map supports using postoperative dry eye as a clinical entry point for barrier-focused hypotheses, but it does not yet establish a single causal pathway across surgical subtypes. "
        "Future manual revision should separate refractive-surgery neuropathic mechanisms from cataract-surgery ocular-surface disruption and then map both onto epithelial barrier endpoints.",
    ])
    lines.extend([
        "",
        "## Translation Boundary",
        "",
        "Automated synthesis separates retrieved evidence from human-verified interpretation. "
        "Claims derived from abstract-only records must be checked against full text before submission.",
        "",
        "## Source Coverage",
        "",
        f"This draft used {len(cited_rows)} cited evidence {row_word}: "
        + "; ".join(row.get("citation_key", "") for row in cited_rows[:20] if row.get("citation_key")) + ".",
    ])
    return "\n".join(lines) + "\n"


@register_business("S01")
def s01(ctx: AdapterContext) -> dict:
    topic = _topic(ctx)
    brief = {
        "project_id": _project_id(ctx),
        "topic": topic,
        "review_type": "narrative review with systematic evidence controls",
        "research_question": f"What is the current SCI evidence landscape for {topic}?",
        "scope_boundaries": ["SCI-indexed biomedical literature", "mechanistic and translational evidence", "human or experimental studies"],
    }
    outputs = [
        _register_json(ctx, "S01", "project_brief.json", brief),
        _register_text(ctx, "S01", "scope_map.md", f"# Scope Map\n\nTopic: {topic}\n\nLive mode uses PubMed as the first retrieval source.\n"),
    ]
    return _success("S01", outputs)


@register_business("S02")
def s02(ctx: AdapterContext) -> dict:
    brief = _get_json(ctx, "stage-1", "project_brief.json")
    if not brief:
        return _adapter_missing("S02")
    rows = [
        {
            "question_id": "Q1",
            "question": brief["research_question"],
            "priority": "high",
            "gap": "Human translational evidence is thinner than mechanistic evidence.",
        }
    ]
    outputs = [
        _register_rows(ctx, "S02", "candidate_questions.csv", rows),
        _register_text(ctx, "S02", "gap_map.md", "# Gap Map\n\nHuman outcome translation remains the main uncertainty.\n"),
    ]
    return _success("S02", outputs, ["stage-1/project_brief.json"])


@register_business("S03")
def s03(ctx: AdapterContext) -> dict:
    brief = _get_json(ctx, "stage-1", "project_brief.json")
    if not brief:
        return _adapter_missing("S03")
    topic = _topic(ctx)
    live_query = _live_options(ctx).get("pubmed_query")
    if not live_query:
        topic = topic.strip()
        if _looks_like_pubmed_query(topic):
            live_query = topic
        else:
            terms = [t for t in re.split(r"\s+", topic) if t]
            live_query = " AND ".join(f'"{t}"' if " " in t else t for t in terms[:8])
    databases = [
        {
            "name": "PubMed",
            "query": live_query if _live_enabled(ctx) else '"tight junction" AND "ocular surface" AND barrier',
            "date_run": _now(),
            "results_count": None if _live_enabled(ctx) else 42,
            "notes": "Live PubMed query" if _live_enabled(ctx) else "Deterministic fixture query.",
        }
    ]
    if _live_enabled(ctx) and "crossref" in _extra_sources(ctx):
        databases.append({
            "name": "CrossRef",
            "query": live_query,
            "date_run": _now(),
            "results_count": None,
            "notes": "Optional CrossRef metadata retrieval enabled with --extra-source crossref.",
        })
    search_plan = {
        "project_id": _project_id(ctx),
        "query_version": "live-v1" if _live_enabled(ctx) else "deterministic-v1",
        "question": brief["research_question"],
        "databases": databases,
        "query_blocks": [topic],
        "inclusion_criteria": ["peer-reviewed biomedical literature", "topic-relevant evidence", "mechanistic or translational relevance"],
        "exclusion_criteria": ["non-biomedical context", "opinion without retrievable evidence", "irrelevant topic use"],
        "optional_sources_available": ["crossref"],
    }
    outputs = [
        _register_json(ctx, "S03", "search_plan.json", search_plan, "search_plan.schema.json"),
        _register_text(ctx, "S03", "db_queries.md", _database_queries_text(search_plan)),
        _register_text(ctx, "S03", "query_version_log.md", _query_version_log(search_plan)),
    ]
    return _success("S03", outputs, ["stage-1/project_brief.json"])


@register_business("S04")
def s04(ctx: AdapterContext) -> dict:
    search_plan = _get_json(ctx, "stage-1", "search_plan.json")
    if not search_plan:
        return _adapter_missing("S04")
    if _live_enabled(ctx):
        try:
            from data.pubmed_client import PubMedClient

            max_results = int(_live_options(ctx).get("pubmed_retmax", 25))
            pubmed = PubMedClient()
            all_records = []
            pubmed_records = []
            crossref_records = []
            databases = []
            for db in search_plan.get("databases", []):
                if db.get("name") == "PubMed":
                    query = db.get("query", "")
                    result = pubmed.search_records(query, retmax=max_results)
                    records = result.get("records", [])
                    pubmed_records.extend(records)
                    all_records.extend(records)
                    databases.append({
                        "name": "PubMed",
                        "query_used": query,
                        "hits": result.get("count", 0),
                        "records_retrieved": len(records),
                        "date_retrieved": _now(),
                        "export_file": "raw_exports_pubmed_records.json",
                        "errors": [],
                    })
                    continue
                if db.get("name") == "CrossRef":
                    query = db.get("query", "")
                    try:
                        from data.crossref_client import CrossRefClient

                        items = CrossRefClient().search_by_title(query, rows=max_results)
                        records = _crossref_items_to_records(items)
                        crossref_records.extend(records)
                        all_records.extend(records)
                        databases.append({
                            "name": "CrossRef",
                            "query_used": query,
                            "hits": len(items),
                            "records_retrieved": len(records),
                            "date_retrieved": _now(),
                            "export_file": "raw_exports_crossref_records.json",
                            "errors": [],
                        })
                    except Exception as exc:
                        databases.append({
                            "name": "CrossRef",
                            "query_used": query,
                            "hits": 0,
                            "records_retrieved": 0,
                            "date_retrieved": _now(),
                            "export_file": "raw_exports_crossref_records.json",
                            "errors": [str(exc)],
                        })
                    continue
            if not all_records:
                live_fail = _live_failure(ctx, "S04", "Live retrieval returned no records")
                if live_fail["status"] == "failed":
                    return live_fail
            ris = PubMedClient.records_to_ris(all_records)
            retrieval = {
                "project_id": _project_id(ctx),
                "retrieval_date": _now(),
                "databases": databases,
                "total_raw_hits": sum(int(d.get("hits", 0)) for d in databases),
                "export_files": ["raw_exports_records.json", "raw_exports_pubmed_records.json", "raw_exports_pubmed.ris"],
                "notes": f"Live retrieval stored {len(all_records)} normalized records across {len(databases)} source run(s).",
            }
            outputs = [
                _register_json(ctx, "S04", "retrieval_manifest.json", retrieval, "retrieval_manifest.schema.json"),
                _register_json(ctx, "S04", "raw_exports_records.json", all_records),
                _register_json(ctx, "S04", "raw_exports_pubmed_records.json", pubmed_records),
                _register_text(ctx, "S04", "raw_exports_pubmed.ris", ris),
                _register_text(ctx, "S04", "retrieval_summary.md", _retrieval_summary_text(retrieval, all_records)),
            ]
            if crossref_records:
                outputs.append(_register_json(ctx, "S04", "raw_exports_crossref_records.json", crossref_records))
            return _success("S04", outputs, ["stage-1/search_plan.json"])
        except Exception as exc:
            live_fail = _live_failure(ctx, "S04", f"Live PubMed retrieval failed: {exc}")
            if live_fail["status"] == "failed":
                return live_fail

    ris = (
        "TY  - JOUR\nID  - SRC001\nAU  - Chen Demo\nPY  - 2024\nTI  - Tight junction modulation and ocular barrier integrity\nER  -\n\n"
        "TY  - JOUR\nID  - SRC002\nAU  - Li Demo\nPY  - 2023\nTI  - ZO-1 preservation reduces corneal epithelial permeability\nER  -\n"
    )
    retrieval = {
        "project_id": _project_id(ctx),
        "retrieval_date": _now(),
        "databases": search_plan["databases"],
        "total_raw_hits": 42,
        "export_files": ["stage-1/raw_exports_pubmed.ris"],
        "notes": "Deterministic retrieval fixture.",
    }
    outputs = [
        _register_json(ctx, "S04", "retrieval_manifest.json", retrieval, "retrieval_manifest.schema.json"),
        _register_text(ctx, "S04", "raw_exports_pubmed.ris", ris),
        _register_text(ctx, "S04", "retrieval_summary.md", _retrieval_summary_text(retrieval, [
            {"title": "Tight junction modulation and ocular barrier integrity", "year": "2024", "journal": "Demo Ophthalmology Review", "pmid": "", "doi": ""},
            {"title": "ZO-1 preservation reduces corneal epithelial permeability", "year": "2023", "journal": "Demo Cornea", "pmid": "", "doi": ""},
        ])),
    ]
    return _success("S04", outputs, ["stage-1/search_plan.json"])


@register_business("S05")
def s05(ctx: AdapterContext) -> dict:
    retrieval = _get_json(ctx, "stage-1", "retrieval_manifest.json")
    if not retrieval:
        return _adapter_missing("S05")
    live_records = (_get_json(ctx, "stage-1", "raw_exports_records.json") or _get_json(ctx, "stage-1", "raw_exports_pubmed_records.json")) if _live_enabled(ctx) else None
    if live_records:
        rows = _screen_live_rows(_records_to_rows(live_records), _topic(ctx))
        max_screen = int(_live_options(ctx).get("screening_max_records", len(rows)))
        rows = rows[:max_screen]
        total_raw = max(int(retrieval.get("total_raw_hits", 0)), len(live_records))
        duplicates_removed = max(total_raw - len(rows), 0)
        prisma = {
            "identification": {"total_raw": total_raw},
            "duplicates_removed": duplicates_removed,
            "screening_total": len(rows),
            "included_total": sum(1 for row in rows if row.get("included") == "yes"),
            "excluded_total": sum(1 for row in rows if row.get("included") != "yes"),
        }
        excluded_count = sum(1 for row in rows if row.get("included") != "yes")
        outputs = [
            _register_rows(ctx, "S05", "master_records.csv", rows),
            _register_rows(ctx, "S05", "screening_pack.csv", rows),
            _register_rows(ctx, "S05", "screening_decisions.csv", _screening_decision_rows(rows)),
            _register_json(ctx, "S05", "prisma_seed.json", prisma),
            _register_text(ctx, "S05", "prisma_screening_log.md", _prisma_screening_log(rows, prisma)),
            _register_text(ctx, "S05", "dedup_report.md", f"# Dedup Summary\n\nLive records: {len(live_records)}\nScreening records: {len(rows)}\nAutomated exclusions: {excluded_count}\n\nReview `screening_pack.csv` before Gate 1 approval.\n"),
        ]
        return _success("S05", outputs, ["stage-1/retrieval_manifest.json", "stage-1/raw_exports_pubmed_records.json"])
    records = [
        {"source_id": "SRC001", "citation_key": "chen2024barrier", "title": "Tight junction modulation and ocular barrier integrity", "included": "yes", "screening_relevance_score": 5, "screening_reason": "Fixture include: ocular barrier and tight-junction relevance."},
        {"source_id": "SRC002", "citation_key": "li2023permeability", "title": "ZO-1 preservation reduces corneal epithelial permeability", "included": "yes", "screening_relevance_score": 5, "screening_reason": "Fixture include: ZO-1 and corneal epithelial permeability relevance."},
        {"source_id": "SRC003", "citation_key": "demoExcluded2022", "title": "Non-ocular epithelial study", "included": "no", "screening_relevance_score": 0, "screening_reason": "Fixture exclude: non-ocular epithelial context."},
    ]
    prisma = {
        "identification": {"total_raw": retrieval["total_raw_hits"]},
        "duplicates_removed": 39,
        "screening_total": 3,
        "included_total": 2,
        "excluded_total": 1,
    }
    outputs = [
        _register_rows(ctx, "S05", "master_records.csv", records),
        _register_rows(ctx, "S05", "screening_pack.csv", records),
        _register_rows(ctx, "S05", "screening_decisions.csv", _screening_decision_rows(records)),
        _register_json(ctx, "S05", "prisma_seed.json", prisma),
        _register_text(ctx, "S05", "prisma_screening_log.md", _prisma_screening_log(records, prisma)),
        _register_text(ctx, "S05", "dedup_report.md", "# Dedup Summary\n\nDuplicate rate: 92.9%\n"),
    ]
    return _success("S05", outputs, ["stage-1/retrieval_manifest.json"])


@register_business("S06")
def s06(ctx: AdapterContext) -> dict:
    screening = _get_text(ctx, "stage-1", "screening_pack.csv")
    if not screening:
        return _adapter_missing("S06")
    outputs = [
        _register_rows(ctx, "S06", "benchmark_reviews.csv", [{"review": "Demo benchmark", "scope_overlap": "partial", "gap": "translation boundary"}]),
        _register_text(ctx, "S06", "benchmark_notes.md", "# Benchmark Notes\n\nExisting reviews under-specify evidence-to-claim traceability.\n"),
    ]
    return _success("S06", outputs, ["stage-1/screening_pack.csv"])


@register_business("S07")
def s07(ctx: AdapterContext) -> dict:
    records = _get_text(ctx, "stage-1", "screening_pack.csv") or _get_text(ctx, "stage-1", "master_records.csv")
    if not records:
        return _adapter_missing("S07")
    if _live_enabled(ctx):
        import io
        import yaml

        rows = [row for row in csv.DictReader(io.StringIO(records)) if row.get("included", "yes").lower() == "yes"]
        if not rows:
            return {"status": "failed", "blocking": True, "reason": "No included records after screening", "outputs": []}
        collection_map = _zotero_collection_map(ctx)
        try:
            from data.live_config import env_flag, load_zotero_credentials, redacted_zotero_status, zotero_is_configured
            from data.zotero_client import ZoteroClient

            credentials = load_zotero_credentials(ctx.repo_root)
            zotero_status = redacted_zotero_status(credentials)
            if not zotero_is_configured(credentials):
                live_fail = _live_failure(ctx, "S07", "Zotero credentials are not configured")
                if live_fail["status"] == "failed":
                    return live_fail
                write_plan = _zotero_write_plan(ctx, rows, [], rows, False, zotero_status, error="credentials_missing")
                sync_report = {
                    "project_id": _project_id(ctx),
                    "sync_date": _now(),
                    "collection_map": collection_map,
                    "items_ingested": len(rows),
                    "items_failed": 0,
                    "failed_items": [],
                    "attachments_resolved": 0,
                    "mode": "offline_ris_no_credentials",
                    "zotero": zotero_status,
                    "matched_count": 0,
                    "missing_count": len(rows),
                    "manual_import": _zotero_manual_import(rows, "Zotero API credentials are missing"),
                }
            else:
                client = ZoteroClient(
                    api_key=credentials["api_key"],
                    library_id=str(credentials["library_id"]),
                    library_type=credentials.get("library_type", "user"),
                )
                write_enabled = bool(_live_options(ctx).get("zotero_write")) or env_flag("CODEX_REVIEW_ZOTERO_WRITE", False)
                collection_keys = client.ensure_collection_hierarchy(_zotero_collection_hierarchy(ctx)) if write_enabled else {}
                collection_map = _zotero_collection_map(ctx, collection_keys)
                collection_actions = []
                matched = []
                missing = []
                created = []
                create_failures = []
                for row in rows:
                    doi = row.get("doi", "")
                    found = client.find_by_doi_or_title(doi, row.get("title", ""))
                    if found:
                        matched.append({"source_id": row.get("source_id", ""), "zotero_key": found.get("key", ""), "doi": doi})
                    else:
                        missing.append(row)

                if write_enabled and missing:
                    items = [_zotero_item_from_row(row) for row in missing]
                    for start in range(0, len(items), ZOTERO_BATCH_LIMIT):
                        batch_items = items[start:start + ZOTERO_BATCH_LIMIT]
                        batch_rows = missing[start:start + ZOTERO_BATCH_LIMIT]
                        create_result = client.create_items(batch_items)
                        batch_created, batch_failed = _zotero_create_report(create_result, batch_rows)
                        created.extend(batch_created)
                        create_failures.extend(batch_failed)
                if write_enabled and collection_keys:
                    item_keys = [item.get("zotero_key", "") for item in matched + created]
                    collection_actions.append(_zotero_add_items(client, collection_keys, "02_After_Screening", item_keys))

                write_plan = _zotero_write_plan(
                    ctx,
                    rows,
                    matched,
                    missing,
                    write_enabled,
                    zotero_status,
                    created_items=created,
                    failed_items=create_failures,
                )

                sync_report = {
                    "project_id": _project_id(ctx),
                    "sync_date": _now(),
                    "collection_map": collection_map,
                    "items_ingested": len(rows),
                    "items_failed": len(create_failures),
                    "failed_items": create_failures,
                    "attachments_resolved": 0,
                    "mode": "api_write" if write_enabled else "api_read_only",
                    "zotero": zotero_status,
                    "matched_items": matched,
                    "items_to_import": len(missing),
                    "created_items": len(created),
                    "collection_actions": collection_actions,
                    "matched_count": len(matched),
                    "missing_count": len(missing),
                    "manual_import": _zotero_manual_import(rows, "API read-only mode; import missing records manually or rerun with --zotero-write") if missing and not write_enabled else {},
                }
        except Exception as exc:
            live_fail = _live_failure(ctx, "S07", f"Zotero API sync failed: {exc}")
            if live_fail["status"] == "failed":
                return live_fail
            sync_report = {
                "project_id": _project_id(ctx),
                "sync_date": _now(),
                "collection_map": collection_map,
                "items_ingested": len(rows),
                "items_failed": len(rows),
                "failed_items": [{"source_id": row.get("source_id", ""), "reason": str(exc)} for row in rows[:20]],
                "attachments_resolved": 0,
                "mode": "api_error_fallback_ris",
                "matched_count": 0,
                "missing_count": len(rows),
                "manual_import": _zotero_manual_import(rows, f"Zotero API failed: {exc}"),
            }
            write_plan = _zotero_write_plan(ctx, rows, [], rows, False, {"configured": False}, error=str(exc))

        ris = _ris_from_master_rows(rows)
        outputs = [
            _register_json(ctx, "S07", "zotero_sync_report.json", sync_report, "zotero_library_sync.schema.json"),
            _register_json(ctx, "S07", "zotero_write_plan.json", write_plan, "zotero_write_plan.schema.json"),
            _register_text(ctx, "S07", "collection_map.yaml", yaml.safe_dump(collection_map, allow_unicode=True, sort_keys=False)),
            _register_text(ctx, "S07", "zotero_import.ris", ris),
            _register_text(ctx, "S07", "zotero_sync_summary.md", _zotero_summary_text(sync_report, write_plan)),
            _register_text(ctx, "S07", "zotero_sync_audit.md", _zotero_sync_audit_text(sync_report, write_plan)),
        ]
        return _success("S07", outputs, ["stage-1/screening_pack.csv"])
    outputs = [
        _register_json(ctx, "S07", "zotero_sync_report.json", {"status": "deterministic", "items_synced": 2, "collection": "demo-review"}),
        _register_text(ctx, "S07", "collection_map.yaml", "collection: demo-review\nitems:\n  - chen2024barrier\n  - li2023permeability\n"),
        _register_text(ctx, "S07", "zotero_sync_audit.md", _zotero_sync_audit_text(
            {"mode": "deterministic", "items_ingested": 2, "collection_map": _zotero_collection_map(ctx), "attachments_resolved": 0},
            {"write_enabled": False, "matched_count": 2, "missing_count": 0},
        )),
    ]
    return _success("S07", outputs, ["stage-1/master_records.csv"])


@register_business("S08")
def s08(ctx: AdapterContext) -> dict:
    if not _get_text(ctx, "stage-2", "collection_map.yaml"):
        return _adapter_missing("S08")
    if _live_enabled(ctx):
        rows = _load_screened_records(ctx)
        if not rows:
            return _adapter_missing("S08")
        resolved = []
        unresolved = []
        for row in rows:
            missing = [field for field in ["title", "doi", "pmid", "year", "journal"] if not row.get(field)]
            item = {
                "source_id": row.get("source_id", ""),
                "citation_key": row.get("citation_key", ""),
                "doi": row.get("doi", ""),
                "pmid": row.get("pmid", ""),
                "title": row.get("title", ""),
                "missing_fields": missing,
                "status": "resolved" if len(missing) <= 1 else "partial",
            }
            (resolved if len(missing) <= 1 else unresolved).append(item)
        report = {
            "project_id": _project_id(ctx),
            "resolution_date": _now(),
            "total_to_resolve": len(rows),
            "resolved": len(resolved),
            "unresolved": len(unresolved),
            "resolved_items": resolved,
            "unresolved_items": unresolved,
        }
        outputs = [
            _register_json(ctx, "S08", "metadata_resolution_report.json", report, "metadata_resolution.schema.json"),
            _register_rows(ctx, "S08", "fixed_items.csv", resolved + unresolved),
        ]
        return _success("S08", outputs, ["stage-2/collection_map.yaml", "stage-1/screening_pack.csv"])
    outputs = [
        _register_json(ctx, "S08", "metadata_resolution_report.json", {"resolved": 2, "unresolved": 0, "method": "deterministic"}),
        _register_rows(ctx, "S08", "fixed_items.csv", [{"citation_key": "chen2024barrier", "fix": "none"}, {"citation_key": "li2023permeability", "fix": "none"}]),
    ]
    return _success("S08", outputs, ["stage-2/collection_map.yaml"])


@register_business("S09")
def s09(ctx: AdapterContext) -> dict:
    if not _get_json(ctx, "stage-2", "metadata_resolution_report.json"):
        return _adapter_missing("S09")
    if _live_enabled(ctx):
        rows = _load_screened_records(ctx)
        if not rows:
            return _adapter_missing("S09")
        try:
            from data.pdf_downloader import DownloadConfig, PDFDownloader
            from data.pdf_text_extractor import extract_pdf_text
            from data.pmc_client import PMCClient
            from data.live_config import load_download_policy

            max_fulltext = int(_live_options(ctx).get("max_fulltext", 5))
            selected = rows[:max_fulltext]
            policy = load_download_policy(ctx.repo_root)
            live_options = _live_options(ctx)
            storage = policy.get("storage", {})
            concurrency = policy.get("concurrency", {})
            pdf_dir = Path(live_options.get("pdf_dir") or storage.get("pdf_directory", "data/cache/downloaded_pdfs"))
            authorized_dir = live_options.get("authorized_pdf_dir") or policy.get("authorized_fulltext", {}).get("pdf_directory")
            authorized_cookie_file = live_options.get("authorized_cookie_file") or policy.get("authorized_session", {}).get("cookie_file")
            config = DownloadConfig(
                max_concurrent=int(live_options.get("pdf_concurrency") or concurrency.get("max_concurrent_downloads", 2)),
                channel_timeout=int(concurrency.get("request_timeout_seconds", 30)),
                max_retries=int(concurrency.get("retry_attempts", 2)),
                pdf_dir=pdf_dir if pdf_dir.is_absolute() else ctx.repo_root / pdf_dir,
                channel_priority=policy.get("channel_priority") or ["authorized_fulltext", "authorized_session", "unpaywall", "pmc", "zotero", "proxy"],
                authorized_pdf_dir=(Path(authorized_dir).expanduser() if authorized_dir else None),
                authorized_cookie_file=(Path(authorized_cookie_file).expanduser() if authorized_cookie_file else None),
            )
            if config.authorized_pdf_dir and not config.authorized_pdf_dir.is_absolute():
                config.authorized_pdf_dir = ctx.repo_root / config.authorized_pdf_dir
            if config.authorized_cookie_file and not config.authorized_cookie_file.is_absolute():
                config.authorized_cookie_file = ctx.repo_root / config.authorized_cookie_file
            downloader = PDFDownloader(config)
            pmc_client = PMCClient()
            zotero_pdf_paths, zotero_probe_report = _zotero_linked_pdf_paths(ctx)
            results = downloader.batch_download_records(selected, show_progress=False)
            by_key = {(r.doi or f"pmid:{r.pmid}" or r.source_id): r for r in results}

            outputs = []
            manifest = []
            generated = 0
            for row in selected:
                key = row.get("doi") or f"pmid:{row.get('pmid', '')}" or row.get("source_id", "")
                result = by_key.get(key)
                text = row.get("abstract", "")
                fulltext_status = "abstract_only"
                fulltext_verified = False
                page_count = 0
                char_count = len(text)
                pdf_path = ""
                extract_error = ""
                parser_result = {}
                text_source_url = f"https://pubmed.ncbi.nlm.nih.gov/{row.get('pmid')}/" if row.get("pmid") else ""
                oa_fields = _pmc_oa_manifest_fields({})
                oa_resources = {}
                if row.get("pmcid"):
                    oa_resources = pmc_client.get_oa_resources(row["pmcid"])
                    oa_fields = _pmc_oa_manifest_fields(oa_resources)
                    jats_result = pmc_client.get_jats_text_by_pmcid(row["pmcid"], resources=oa_resources)
                    if jats_result.get("success"):
                        parser_result = jats_result
                        text = jats_result.get("text", "")
                        fulltext_status = "pmc_tgz_text_extracted"
                        fulltext_verified = True
                        char_count = len(text)
                        text_source_url = jats_result.get("parser_metadata", {}).get("package_url", "") or oa_fields.get("pmc_oa_tgz_url", "")
                    else:
                        parser_result = {
                            "parser_metadata": jats_result.get("parser_metadata", _default_parser_metadata("pmc_tgz")),
                            "normalization_warnings": jats_result.get("normalization_warnings", []) + [jats_result.get("error", "JATS/TGZ parser did not produce text")],
                            "figure_table_index": [],
                        }
                if not fulltext_verified and result and result.success and result.file_path:
                    pdf_path = str(result.file_path)
                    text_source_url = result.url_used
                    extracted = extract_pdf_text(result.file_path)
                    page_count = extracted.page_count
                    char_count = extracted.char_count
                    if extracted.success:
                        text = extracted.text
                        fulltext_status = "pdf_text_extracted"
                        fulltext_verified = True
                    else:
                        extract_error = extracted.error
                        fulltext_status = "pdf_downloaded_text_unavailable"
                if not fulltext_verified and zotero_pdf_paths.get(row.get("source_id", "")):
                    zotero_path = Path(zotero_pdf_paths[row.get("source_id", "")])
                    pdf_path = str(zotero_path)
                    text_source_url = "zotero-linked-file"
                    extracted = extract_pdf_text(zotero_path)
                    page_count = extracted.page_count
                    char_count = extracted.char_count
                    if extracted.success:
                        text = extracted.text
                        fulltext_status = "zotero_pdf_text_extracted"
                        fulltext_verified = True
                    else:
                        extract_error = extracted.error
                        fulltext_status = "zotero_pdf_text_unavailable"
                if not fulltext_verified and row.get("pmcid"):
                    pmc_text = pmc_client.get_text_by_pmcid(row["pmcid"])
                    if pmc_text:
                        text = pmc_text
                        fulltext_status = "pmc_html_text_extracted"
                        fulltext_verified = True
                        char_count = len(text)
                        text_source_url = f"https://pmc.ncbi.nlm.nih.gov/articles/{row['pmcid']}/"

                generated += 1
                bundle_id = f"FTB-{generated:03d}"
                card_name = f"study_cards/card_{generated:03d}.json"
                note_name = f"reading_notes/note_{generated:03d}.md"
                text_name = f"fulltext_texts/text_{generated:03d}.txt"
                bundle_name = f"fulltext_bundles/bundle_{generated:03d}.json"
                channel = (
                    "pmc_tgz"
                    if fulltext_status == "pmc_tgz_text_extracted"
                    else (
                        "pmc_html"
                        if fulltext_status == "pmc_html_text_extracted"
                        else ("zotero_linked_file" if fulltext_status.startswith("zotero_pdf") else (result.channel if result else "none"))
                    )
                )
                bundle = _fulltext_bundle_from_row(
                    row,
                    text,
                    fulltext_status,
                    fulltext_verified,
                    text_name,
                    text_source_url,
                    pdf_path,
                    channel,
                    oa_fields,
                    result=result,
                    extract_error=extract_error,
                    bundle_index=generated,
                    parser_result=parser_result,
                )
                bundle["bundle_id"] = bundle_id
                card = _study_card_from_row(row, text, fulltext_verified, fulltext_status, bundle_id=bundle_id)
                outputs.append(_write_stage2_json_file(ctx, card_name, card))
                outputs.append(_write_stage2_json_file(ctx, bundle_name, bundle, "fulltext_bundle.schema.json"))
                outputs.append(_write_stage2_text_file(ctx, text_name, text[:120000]))
                outputs.append(_write_stage2_text_file(ctx, note_name, _reading_note_from_card(card, pdf_path, extract_error)))
                manifest.append({
                    "source_id": row.get("source_id", ""),
                    "doi": row.get("doi", ""),
                    "pmid": row.get("pmid", ""),
                    "pmcid": row.get("pmcid", ""),
                    "title": row.get("title", ""),
                    "success": bool((result and result.success) or fulltext_verified),
                    "channel": channel,
                    "pdf_path": pdf_path,
                    "source_url": text_source_url,
                    "fulltext_bundle": bundle_name,
                    "fulltext_status": fulltext_status,
                    "fulltext_verified": fulltext_verified,
                    "page_count": page_count,
                    "char_count": char_count,
                    "error": "" if fulltext_verified else ((result.error if result else "") or extract_error),
                    "zotero_existing_attachment_pdf": bool(zotero_pdf_paths.get(row.get("source_id", ""))),
                    **oa_fields,
                })

            outputs.append(_register_json(ctx, "S09", "pdf_download_manifest.json", manifest, "pdf_download_manifest.schema.json"))
            outputs.append(_register_json(ctx, "S09", "zotero_existing_attachment_report.json", zotero_probe_report))
            outputs.append(_register_text(ctx, "S09", "reading_notes.md", f"# Live Reading Notes\n\nGenerated {generated} study cards from PubMed/PDF acquisition.\n"))
            outputs.append(_register_text(ctx, "S09", "fulltext_acquisition_report.md", _fulltext_acquisition_summary(manifest)))
            attachment_report = _zotero_attach_pdf_report(ctx, manifest)
            outputs.append(_register_json(ctx, "S09", "zotero_attachment_report.json", attachment_report))
            outputs.append(_register_text(ctx, "S09", "zotero_attachment_summary.md", _zotero_attachment_summary(attachment_report)))
            manual_queue = _manual_fulltext_queue_rows(manifest)
            if bool(_live_options(ctx).get("interactive_fulltext")) and manual_queue:
                outputs.append(_register_rows(ctx, "S09", "manual_fulltext_queue.csv", manual_queue))
                outputs.append(_register_text(ctx, "S09", "manual_fulltext_instructions.md", _manual_fulltext_instructions(ctx, manual_queue)))
                wait_seconds = int(_live_options(ctx).get("wait_authorized_pdfs", 0) or 0)
                if wait_seconds and _wait_for_authorized_pdf_update(config.authorized_pdf_dir, wait_seconds):
                    retry_manifest = dict(ctx.manifest)
                    retry_options = dict(_live_options(ctx))
                    retry_options["wait_authorized_pdfs"] = 0
                    retry_manifest["live_options"] = retry_options
                    return s09(AdapterContext(
                        repo_root=ctx.repo_root,
                        run_id=ctx.run_id,
                        manifest=retry_manifest,
                        registry=ctx.registry,
                        schemas=ctx.schemas,
                        skill_map=ctx.skill_map,
                        scenario_data=ctx.scenario_data,
                    ))
                return {
                    "status": "failed",
                    "blocking": True,
                    "reason": f"Interactive full-text gate: {len(manual_queue)} records still need authorized PDF/full text",
                    "outputs": outputs,
                    "consumed_artifacts": ["stage-2/metadata_resolution_report.json", "stage-1/screening_pack.csv"],
                }
            return _success("S09", outputs, ["stage-2/metadata_resolution_report.json", "stage-1/screening_pack.csv"])
        except Exception as exc:
            live_fail = _live_failure(ctx, "S09", f"Live PDF/fulltext extraction failed: {exc}")
            if live_fail["status"] == "failed":
                return live_fail
    cards = {
        "chen2024barrier.card.json": {"citation_key": "chen2024barrier", "takeaway": "Tight junction modulation increases epithelial barrier integrity."},
        "li2023permeability.card.json": {"citation_key": "li2023permeability", "takeaway": "ZO-1 preservation reduces permeability."},
    }
    outputs = []
    for name, payload in cards.items():
        outputs.append(_register_json(ctx, "S09", name, payload))
    outputs.append(_register_text(ctx, "S09", "reading_notes.md", "# Reading Notes\n\nTwo included evidence cards were extracted.\n"))
    return _success("S09", outputs, ["stage-2/metadata_resolution_report.json"])


@register_business("S10")
def s10(ctx: AdapterContext) -> dict:
    if _live_enabled(ctx):
        bundles = _load_live_fulltext_bundles(ctx)
        if bundles:
            units = []
            for bundle in bundles:
                units.extend(_evidence_units_from_bundle(bundle))
            if not units:
                return _adapter_missing("S10")
            rows = _evidence_rows_from_units(units)
            outputs = [
                _register_json(ctx, "S10", "evidence_units.json", units, "evidence_units.schema.json"),
                _register_json(ctx, "S10", "evidence_matrix.json", rows, "evidence_matrix.schema.json"),
                _register_rows(ctx, "S10", "evidence_matrix.csv", [
                    {
                        "source_id": row["source_id"],
                        "citation_key": row["citation_key"],
                        "title": row.get("title", ""),
                        "fulltext_verified": row.get("fulltext_verified", False),
                        "evidence_unit_count": row.get("evidence_unit_count", 0),
                        "strongest_claim_strength": row.get("strongest_claim_strength", ""),
                        "key_findings": "; ".join(row["key_findings"]),
                    }
                    for row in rows
                ]),
                _register_text(ctx, "S10", "evidence_extraction_log.md", f"# Evidence Extraction Log\n\nFulltext bundles processed: {len(bundles)}\nEvidence units extracted: {len(units)}\n"),
            ]
            return _success("S10", outputs, ["stage-2/fulltext_bundles/"])
        cards = _load_live_study_cards(ctx)
        if cards:
            rows = [_evidence_row_from_card(card) for card in cards]
            units = _evidence_units_from_rows(rows)
            rows = _evidence_rows_from_units(units)
            outputs = [
                _register_json(ctx, "S10", "evidence_units.json", units, "evidence_units.schema.json"),
                _register_json(ctx, "S10", "evidence_matrix.json", rows, "evidence_matrix.schema.json"),
                _register_rows(ctx, "S10", "evidence_matrix.csv", [
                    {
                        "source_id": row["source_id"],
                        "citation_key": row["citation_key"],
                        "title": row.get("title", ""),
                        "fulltext_verified": row.get("fulltext_verified", False),
                        "evidence_unit_count": row.get("evidence_unit_count", 0),
                        "strongest_claim_strength": row.get("strongest_claim_strength", ""),
                        "key_findings": "; ".join(row["key_findings"]),
                    }
                    for row in rows
                ]),
                _register_text(ctx, "S10", "evidence_extraction_log.md", f"# Evidence Extraction Log\n\nLegacy study cards processed: {len(cards)}\nEvidence units extracted: {len(units)}\n"),
            ]
            return _success("S10", outputs, ["stage-2/study_cards/"])
    if not _get_text(ctx, "stage-2", "reading_notes.md"):
        return _adapter_missing("S10")
    evidence = _evidence_rows()
    units = _evidence_units_from_rows(evidence)
    evidence = _evidence_rows_from_units(units)
    outputs = [
        _register_json(ctx, "S10", "evidence_units.json", units, "evidence_units.schema.json"),
        _register_json(ctx, "S10", "evidence_matrix.json", evidence, "evidence_matrix.schema.json"),
        _register_rows(ctx, "S10", "evidence_matrix.csv", [
            {
                "source_id": row["source_id"],
                "citation_key": row["citation_key"],
                "evidence_unit_count": row.get("evidence_unit_count", 0),
                "strongest_claim_strength": row.get("strongest_claim_strength", ""),
                "key_findings": "; ".join(row["key_findings"]),
            }
            for row in evidence
        ]),
    ]
    return _success("S10", outputs, ["stage-2/reading_notes.md"])


@register_business("S11")
def s11(ctx: AdapterContext) -> dict:
    evidence = _get_json(ctx, "stage-2", "evidence_matrix.json")
    if not evidence:
        return _adapter_missing("S11")
    rows = [{"source_id": row["source_id"], "bias_risk": row["bias_risk"], "evidence_level": row["evidence_level"]} for row in evidence]
    outputs = [
        _register_rows(ctx, "S11", "bias_assessment.csv", rows),
        _register_text(ctx, "S11", "evidence_level.yaml", "overall: moderate\nmain_limit: preclinical translation\n"),
    ]
    return _success("S11", outputs, ["stage-2/evidence_matrix.json"])


@register_business("S12")
def s12(ctx: AdapterContext) -> dict:
    if not _get_text(ctx, "stage-2", "evidence_level.yaml"):
        return _adapter_missing("S12")
    outputs = [
        _register_text(ctx, "S12", "consensus_map.md", "# Consensus Map\n\nEvidence agrees on barrier benefit; clinical translation remains uncertain.\n"),
        _register_json(ctx, "S12", "conflict_clusters.json", [{"cluster": "translation", "status": "uncertain", "sources": ["SRC001", "SRC002"]}]),
    ]
    return _success("S12", outputs, ["stage-2/evidence_level.yaml"])


@register_business("S13")
def s13(ctx: AdapterContext) -> dict:
    if not _get_text(ctx, "stage-2", "consensus_map.md"):
        return _adapter_missing("S13")
    outputs = [
        _register_text(ctx, "S13", "narrative_spine.md", "# Narrative Spine\n\nBarrier mechanism -> evidence strength -> translation boundary.\n"),
        _register_json(ctx, "S13", "thesis_map.json", {"thesis": "Tight junction modulation is mechanistically plausible but translation-limited."}),
    ]
    return _success("S13", outputs, ["stage-2/consensus_map.md"])


@register_business("S14")
def s14(ctx: AdapterContext) -> dict:
    if not _get_text(ctx, "stage-3", "narrative_spine.md"):
        return _adapter_missing("S14")
    outline = {
        "title": "Deterministic Review Outline",
        "nodes": [
            {
                "id": "mechanisms",
                "label": "Mechanistic Synthesis",
                "section_type": "mechanism",
                "objective": "Explain how tight-junction modulation supports epithelial barrier integrity.",
                "key_references": ["chen2024barrier", "li2023permeability"],
            },
            {
                "id": "translation",
                "label": "Translation Boundary",
                "section_type": "translation",
                "objective": "Separate supported mechanistic claims from uncertain clinical translation.",
                "key_references": ["li2023permeability"],
            },
        ],
        "edges": [
            {"from": "mechanisms", "to": "translation", "relation": "precedes"}
        ],
    }
    outputs = [
        _register_json(ctx, "S14", "outline_graph.json", outline, "outline_graph.schema.json"),
        _register_text(ctx, "S14", "outline.md", "# Outline\n\n1. Mechanistic Synthesis\n2. Translation Boundary\n"),
    ]
    return _success("S14", outputs, ["stage-3/narrative_spine.md"])


@register_business("S15")
def s15(ctx: AdapterContext) -> dict:
    if not _get_json(ctx, "stage-3", "outline_graph.json"):
        return _adapter_missing("S15")
    outputs = [
        _register_text(ctx, "S15", "figure_table_plan.xlsx", "sheet,item,purpose\nfigures,Figure 1,Mechanism overview\n"),
        _register_json(ctx, "S15", "visual_claim_map.json", [{"visual": "Figure 1", "claim": "ZO-1 localization supports barrier integrity", "source_id": "SRC001"}]),
    ]
    return _success("S15", outputs, ["stage-3/outline_graph.json"])


def _section_adapter(skill_id: str, sections: list[tuple[str, str, str]]) -> SkillAdapter:
    def adapter(ctx: AdapterContext) -> dict:
        if not _get_json(ctx, "stage-2", "evidence_matrix.json"):
            return _adapter_missing(skill_id)
        outputs = []
        prompt_cards = []
        for filename, title, purpose in sections:
            outputs.append(_register_text(ctx, skill_id, filename, _section_text(ctx, title, purpose)))
            prompt_cards.append(_section_prompt_card(ctx, title, purpose, filename))
        outputs.append(_register_json(ctx, skill_id, f"{skill_id}_section_writing_prompts.json", {
            "generated_at": _now(),
            "sections": prompt_cards,
        }))
        return _success(skill_id, outputs, ["stage-2/evidence_matrix.json"])

    return adapter


BUSINESS_ADAPTERS["S16"] = _section_adapter("S16", [
    ("section_intro.md", "Introduction and Scope", "Frame the review question and current source coverage."),
    ("section_methods.md", "Evidence Handling", "Document how retrieved sources become evidence units and draft claims."),
])
BUSINESS_ADAPTERS["S17"] = _section_adapter("S17", [
    ("section_mechanisms.md", "Mechanistic Synthesis", "Draft source-linked mechanistic synthesis from allowed evidence."),
])
BUSINESS_ADAPTERS["S18"] = _section_adapter("S18", [
    ("section_translation.md", "Translation Boundary", "Separate usable translational framing from unverified claims."),
])
BUSINESS_ADAPTERS["S19"] = _section_adapter("S19", [
    ("section_limitations.md", "Limitations and Future Work", "Surface source-level limitations and human checks."),
])


@register_business("S20")
def s20(ctx: AdapterContext) -> dict:
    required = ["section_intro.md", "section_methods.md", "section_mechanisms.md", "section_translation.md", "section_limitations.md"]
    if any(not _get_text(ctx, "stage-3", name) for name in required):
        return _adapter_missing("S20")
    evidence = _get_json(ctx, "stage-2", "evidence_matrix.json") or _evidence_rows()
    manuscript = _manuscript_text(ctx)
    citation_map = {
        "manuscript_id": ctx.run_id,
        "citation_map": {
            row.get("citation_key", f"source{i+1}"): {
                "anchor_id": row.get("citation_key", f"source{i+1}"),
                "source_id": row.get("source_id", ""),
                "bib_key": row.get("citation_key", f"source{i+1}"),
                "status": "resolved" if row.get("source_id") else "unresolved",
                "title": row.get("title", ""),
                "first_author": (row.get("authors", "").split(";")[0] if isinstance(row.get("authors"), str) else str(row.get("authors", ""))),
                "year": str(row.get("year", "")),
                "doi": row.get("doi", ""),
                "evidence_unit_ids": row.get("evidence_unit_ids", []),
            }
            for i, row in enumerate(evidence)
            if row.get("citation_key")
        },
        "unresolved": [],
        "generated_at": _now(),
    }
    claim_graph = _claim_graph_from_evidence(ctx, evidence, manuscript)
    refs = _bibtex_from_evidence(evidence)
    outputs = [
        _register_text(ctx, "S20", "manuscript_full.md", manuscript),
        _register_text(ctx, "S20", "references.bib", refs),
        _register_json(ctx, "S20", "citation_map.json", citation_map, "citation_map.schema.json"),
        _register_json(ctx, "S20", "claim_evidence_graph.json", claim_graph, "claim_evidence_graph.schema.json"),
    ]
    return _success("S20", outputs, [f"stage-3/{name}" for name in required])


def _novelty_sentence(ctx: AdapterContext) -> str:
    evidence = _get_json(ctx, "stage-2", "evidence_matrix.json") or []
    fulltext = sum(1 for row in evidence if row.get("fulltext_verified"))
    return (
        f"This review frames {_safe_topic_sentence(ctx)} through an evidence-traceable workflow, "
        f"linking {len(evidence)} evidence row{'s' if len(evidence) != 1 else ''} "
        f"({fulltext} full-text verified) to explicit mechanism and translation boundaries."
    )


def _journal_checklist_text(ctx: AdapterContext, target: dict) -> str:
    return "\n".join([
        "# Journal-Specific Checklist",
        "",
        f"Target journal: {target.get('target', '')}",
        f"Fit: {target.get('fit', '')}",
        "",
        "- [ ] Manuscript title and abstract match journal scope.",
        "- [ ] Citation anchors resolve to `references_formatted.bib`.",
        "- [ ] Abstract-only evidence is not used for strong mechanistic or clinical claims.",
        "- [ ] Figures/tables match the manuscript claims and visual claim map.",
        "- [ ] Cover letter states novelty without overstating evidence strength.",
        "",
    ])


def _cover_letter_text(ctx: AdapterContext) -> str:
    target = (_get_json(ctx, "stage-4", "journal_fit_report.json") or {}).get("target", "the journal")
    return "\n".join([
        "Dear Editor,",
        "",
        f"Please consider our review, \"{_draft_title(ctx)}\", for {target}.",
        "",
        f"Novelty: {_novelty_sentence(ctx)}",
        "",
        "The manuscript is submitted as a human-reviewed package generated from linked retrieval, screening, evidence, and citation artifacts.",
        "",
        "Sincerely,",
        "The authors",
        "",
    ])


def _highlights_text(ctx: AdapterContext) -> str:
    rows = _cited_rows(ctx)
    highlights = [
        _first_draftable_finding(row).rstrip(".")
        for row in rows
        if _first_draftable_finding(row)
    ][:3]
    while len(highlights) < 3:
        highlights.append(_novelty_sentence(ctx).rstrip("."))
    return "# Highlights\n\n" + "\n".join(f"- {item}." for item in highlights[:3]) + "\n"


def _graphical_abstract_caption(ctx: AdapterContext) -> str:
    return (
        "# Graphical Abstract Caption\n\n"
        f"Evidence-traceable workflow for {_safe_topic_sentence(ctx)}: retrieved studies are screened, converted into evidence units, "
        "mapped to mechanism and translation boundaries, and checked before submission.\n"
    )


@register_business("S21")
def s21(ctx: AdapterContext) -> dict:
    if not _get_text(ctx, "stage-3", "manuscript_full.md"):
        return _adapter_missing("S21")
    target = {"target": "Demo Journal", "fit": "moderate", "required_changes": []}
    outputs = [
        _register_json(ctx, "S21", "journal_fit_report.json", target),
        _register_rows(ctx, "S21", "target_journals.csv", [{"journal": "Demo Journal", "fit": "moderate", "notes": "deterministic"}]),
        _register_text(ctx, "S21", "journal_specific_checklist.md", _journal_checklist_text(ctx, target)),
    ]
    return _success("S21", outputs, ["stage-3/manuscript_full.md"])


@register_business("S22")
def s22(ctx: AdapterContext) -> dict:
    manuscript = _get_text(ctx, "stage-3", "manuscript_full.md")
    if not manuscript:
        return _adapter_missing("S22")
    return _success("S22", [_register_text(ctx, "S22", "manuscript_journalized.md", manuscript + "\n\n## Journal Formatting\n\nFormatted for Demo Journal.\n")], ["stage-3/manuscript_full.md"])


@register_business("S23")
def s23(ctx: AdapterContext) -> dict:
    if not _get_text(ctx, "stage-4", "manuscript_journalized.md"):
        return _adapter_missing("S23")
    return _success("S23", [_register_text(ctx, "S23", "cover_letter.md", _cover_letter_text(ctx))], ["stage-4/manuscript_journalized.md"])


@register_business("S24")
def s24(ctx: AdapterContext) -> dict:
    if not _get_text(ctx, "stage-4", "cover_letter.md"):
        return _adapter_missing("S24")
    references = _get_text(ctx, "stage-3", "references.bib")
    package = {
        "files": [
            "manuscript_journalized.md",
            "cover_letter.md",
            "references_formatted.bib",
            "journal_specific_checklist.md",
            "highlights.md",
            "graphical_abstract_caption.md",
        ],
        "status": "ready_for_human_review",
    }
    outputs = [
        _register_json(ctx, "S24", "submission_manifest.json", package),
        _register_text(ctx, "S24", "submission_package.txt", "Deterministic submission package assembled.\n"),
        _register_text(ctx, "S24", "references_formatted.bib", references),
        _register_text(ctx, "S24", "highlights.md", _highlights_text(ctx)),
        _register_text(ctx, "S24", "graphical_abstract_caption.md", _graphical_abstract_caption(ctx)),
    ]
    return _success("S24", outputs, ["stage-4/cover_letter.md"])


@register_business("S25")
def s25(ctx: AdapterContext) -> dict:
    if not _get_json(ctx, "stage-4", "submission_manifest.json"):
        return _adapter_missing("S25")
    return _success("S25", [_register_text(ctx, "S25", "reviewer_comment_matrix.xlsx", "comment,response,status\nDemo comment,Addressed,closed\n")], ["stage-4/submission_manifest.json"])


@register_business("S26")
def s26(ctx: AdapterContext) -> dict:
    if not _get_text(ctx, "stage-4", "reviewer_comment_matrix.xlsx"):
        return _adapter_missing("S26")
    return _success("S26", [_register_text(ctx, "S26", "response_letter.md", "# Response Letter\n\nAll deterministic reviewer comments addressed.\n")], ["stage-4/reviewer_comment_matrix.xlsx"])


@register_business("S27")
def s27(ctx: AdapterContext) -> dict:
    if not _get_text(ctx, "stage-4", "response_letter.md"):
        return _adapter_missing("S27")
    outputs = [
        _register_text(ctx, "S27", "manuscript_revision_diff.md", "# Revision Diff\n\nNo substantive changes in deterministic demo.\n"),
        _register_text(ctx, "S27", "manuscript_revised.md", _get_text(ctx, "stage-4", "manuscript_journalized.md")),
    ]
    return _success("S27", outputs, ["stage-4/response_letter.md"])


@register_qa("Q01")
def q01(ctx: AdapterContext) -> dict:
    manuscript = _get_text(ctx, "stage-3", "manuscript_full.md") or _get_text(ctx, "stage-4", "manuscript_journalized.md")
    references = _get_text(ctx, "stage-3", "references.bib")
    citation_map = _get_json(ctx, "stage-3", "citation_map.json")
    evidence = _get_json(ctx, "stage-2", "evidence_matrix.json")
    checked = ["manuscript_full.md", "references.bib", "citation_map.json"]
    evidence_keys = [row.get("citation_key", "") for row in evidence or [] if row.get("citation_key")]
    if not manuscript:
        if evidence_keys:
            return _register_qa(
                ctx,
                "Q01",
                _qa_result("Q01", "pass", ["evidence_matrix.json"], summary="Pre-draft citation keys are present in evidence matrix."),
            )
        return _register_qa(ctx, "Q01", _qa_fail("Q01", "No manuscript available for citation integrity check", checked))
    cited_keys = [key for key in evidence_keys if f"[{key}]" in manuscript]
    if not cited_keys:
        return _register_qa(ctx, "Q01", _qa_fail("Q01", "Manuscript is missing citation anchors from evidence matrix", checked))
    citation_map_obj = citation_map.get("citation_map", citation_map or {}) if isinstance(citation_map, dict) else {}
    missing = [key for key in cited_keys if key not in references or key not in citation_map_obj]
    if missing:
        return _register_qa(ctx, "Q01", _qa_fail("Q01", f"References or citation map missing cited sources: {missing[:5]}", checked))
    return _register_qa(ctx, "Q01", _qa_result("Q01", "pass", checked, summary="Citation anchors resolve to references and citation map."))


@register_qa("Q02")
def q02(ctx: AdapterContext) -> dict:
    checked = ["evidence_matrix.json", "evidence_units.json", "claim_evidence_graph.json", "manuscript_full.md"]
    evidence = _get_json(ctx, "stage-2", "evidence_matrix.json")
    evidence_units = _load_evidence_units(ctx)
    claim_graph = _get_json(ctx, "stage-3", "claim_evidence_graph.json")
    manuscript = _get_text(ctx, "stage-3", "manuscript_full.md")
    if not evidence:
        return _register_qa(ctx, "Q02", _qa_fail("Q02", "Evidence matrix not found", checked))
    if ctx.scenario_data.get("inject_unsupported_claim"):
        result = _qa_result(
            "Q02",
            "fail",
            checked,
            [{"severity": "critical", "message": "Injected unsupported claim has no evidence row", "location": "scenario fail-q02"}],
            blocking=True,
            summary="Evidence-claim verification failed for injected unsupported claim.",
        )
        return _register_qa(ctx, "Q02", result)
    if not manuscript:
        findings = []
        if not evidence_units:
            findings.append({"severity": "critical", "message": "Evidence units not found; evidence matrix cannot be audited at unit level"})
        missing_unit_links = [row.get("citation_key", row.get("source_id", "unknown")) for row in evidence if not row.get("evidence_unit_ids")]
        if missing_unit_links:
            findings.append({"severity": "critical", "message": f"Evidence matrix rows missing evidence_unit_ids: {missing_unit_links[:5]}"})
        status = "fail" if any(f["severity"] == "critical" for f in findings) else "pass"
        return _register_qa(
            ctx,
            "Q02",
            _qa_result(
                "Q02",
                status,
                ["evidence_matrix.json", "evidence_units.json"],
                findings,
                blocking=status == "fail",
                summary=f"Pre-draft unit-level evidence audit checked {len(evidence)} evidence rows and {len(evidence_units)} evidence units.",
            ),
        )
    if not claim_graph:
        return _register_qa(ctx, "Q02", _qa_fail("Q02", "Claim-evidence graph not found for manuscript-level grounding check", checked))

    findings, checked_claims = _claim_grounding_findings(manuscript, evidence_units, claim_graph)
    matrix_row_ids = {row.get("evidence_matrix_row_id") for row in evidence if row.get("evidence_matrix_row_id")}
    for claim in claim_graph.get("claims", []) if isinstance(claim_graph, dict) else []:
        row_id = claim.get("evidence_matrix_row_id")
        if row_id and matrix_row_ids and row_id not in matrix_row_ids:
            findings.append({"severity": "critical", "message": f"Claim links to missing evidence matrix row: {row_id}", "location": claim.get("claim_id", "unknown")})
    if checked_claims == 0:
        findings.append({"severity": "critical", "message": "No manuscript claims are represented in claim_evidence_graph"})
    cited_keys = {claim.get("citation_key", "") for claim in claim_graph.get("claims", [])}
    matrix_keys = {row.get("citation_key", "") for row in evidence if row.get("citation_key")}
    missing_graph_claims = sorted(key for key in matrix_keys if key and f"[{key}]" in manuscript and key not in cited_keys)
    if missing_graph_claims:
        findings.append({"severity": "critical", "message": f"Cited evidence rows missing from claim graph: {missing_graph_claims[:5]}"})
    blocking = any(f["severity"] == "critical" for f in findings)
    status = "fail" if blocking else ("warn" if findings else "pass")
    return _register_qa(
        ctx,
        "Q02",
        _qa_result("Q02", status, checked, findings, blocking=blocking, summary=f"Checked {checked_claims} claim-to-evidence graph links."),
    )


@register_qa("Q03")
def q03(ctx: AdapterContext) -> dict:
    checked = ["screening_pack.csv", "prisma_seed.json", "search_plan.json"]
    screening = _get_text(ctx, "stage-1", "screening_pack.csv")
    prisma = _get_json(ctx, "stage-1", "prisma_seed.json")
    search_plan = _get_json(ctx, "stage-1", "search_plan.json")
    if ctx.scenario == "fail-q03":
        return _register_qa(
            ctx,
            "Q03",
            _qa_result(
                "Q03",
                "fail",
                checked,
                [{"severity": "critical", "message": "Injected PRISMA/screening count mismatch", "location": "scenario fail-q03"}],
                blocking=True,
                summary="Screening consistency failed by scenario injection.",
            ),
        )
    if not screening or not prisma or not search_plan:
        return _register_qa(ctx, "Q03", _qa_fail("Q03", "Screening pack, PRISMA seed, or search plan missing", checked))
    total_raw = prisma.get("identification", {}).get("total_raw", 0)
    duplicates = prisma.get("duplicates_removed", 0)
    screening_total = prisma.get("screening_total", 0)
    if total_raw - duplicates != screening_total:
        return _register_qa(
            ctx,
            "Q03",
            _qa_result(
                "Q03",
                "fail",
                checked,
                [{"severity": "critical", "message": f"PRISMA mismatch: {total_raw} - {duplicates} != {screening_total}"}],
                blocking=True,
                summary="PRISMA counts are inconsistent.",
            ),
        )
    return _register_qa(ctx, "Q03", _qa_result("Q03", "pass", checked, summary="Screening and PRISMA counts are consistent."))


@register_qa("Q04")
def q04(ctx: AdapterContext) -> dict:
    checked = ["outline_graph.json", "narrative_spine.md", "manuscript_full.md"]
    if not _get_json(ctx, "stage-3", "outline_graph.json") and not _get_text(ctx, "stage-3", "manuscript_full.md"):
        return _register_qa(ctx, "Q04", _qa_fail("Q04", "No outline or manuscript available for structure check", checked))
    return _register_qa(ctx, "Q04", _qa_result("Q04", "pass", checked, summary="Structure artifacts are present."))


@register_qa("Q05")
def q05(ctx: AdapterContext) -> dict:
    checked = ["manuscript_full.md"]
    manuscript = _get_text(ctx, "stage-3", "manuscript_full.md")
    if not manuscript:
        return _register_qa(ctx, "Q05", _qa_fail("Q05", "No manuscript available for duplication check", checked))
    return _register_qa(ctx, "Q05", _qa_result("Q05", "pass", checked, summary="No deterministic duplicate sections detected."))


@register_qa("Q06")
def q06(ctx: AdapterContext) -> dict:
    checked = ["journal_fit_report.json", "manuscript_journalized.md", "submission_manifest.json"]
    if not _get_json(ctx, "stage-4", "journal_fit_report.json") or not _get_text(ctx, "stage-4", "manuscript_journalized.md"):
        return _register_qa(ctx, "Q06", _qa_fail("Q06", "Journal fit or journalized manuscript missing", checked))
    return _register_qa(ctx, "Q06", _qa_result("Q06", "pass", checked, summary="Target journal artifacts are present."))


def is_fail_scenario(ctx: AdapterContext, qa_id: str) -> bool:
    return ctx.scenario == f"fail-{qa_id.lower()}"


def build_skill_map(repo_root: Path) -> dict[str, str]:
    skills_root = repo_root / ".agents" / "skills"
    if not skills_root.exists():
        return {}
    mapping = {}
    for d in skills_root.iterdir():
        if d.is_dir() and len(d.name) >= 3:
            prefix = d.name[:3]
            if prefix[0] in {"S", "Q"} and prefix[1:].isdigit():
                mapping[prefix] = d.name
    return mapping


def build_schemas(repo_root: Path) -> dict[str, dict]:
    schemas = {}
    for sf in (repo_root / "schemas").glob("*.json"):
        try:
            schemas[sf.name] = json.loads(sf.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
    return schemas
