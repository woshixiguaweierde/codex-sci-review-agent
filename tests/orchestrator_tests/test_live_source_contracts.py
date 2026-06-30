import json
import io
import sys
import tarfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import jsonschema

from data.live_config import redacted_zotero_status, zotero_is_configured
from data.pmc_client import PMCClient
from data.pdf_downloader import DownloadConfig, PDFDownloader
from data.pdf_text_extractor import first_relevant_sentences
from data.pubmed_client import PubMedClient
from data.zotero_client import ZoteroClient
from orchestrator.artifact_registry.registry_v2 import ArtifactRegistryV2
from orchestrator.skill_adapters import (
    AdapterContext,
    _claim_graph_from_evidence,
    _claim_grounding_findings,
    _claim_type_from_unit,
    _evidence_units_from_bundle,
    _fulltext_bundle_from_row,
    _fulltext_acquisition_summary,
    _manuscript_text,
    _quantitative_payload,
    _prisma_screening_log,
    _query_version_log,
    _required_evidence_profile,
    _retrieval_summary_text,
    _screen_live_rows,
    _section_prompt_card,
    _section_text,
    _split_sentences,
    _support_type,
    _claim_strength,
    _wait_for_authorized_pdf_update,
    _zotero_create_report,
    _zotero_manual_import,
    _zotero_attach_pdf_report,
    _zotero_attachment_summary,
    _zotero_linked_pdf_paths,
    _zotero_key_by_source,
    _zotero_sync_audit_text,
    _zotero_summary_text,
    run_business_adapter,
)


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_pubmed_normalized_records_render_to_ris():
    records = [
        {
            "pmid": "123",
            "pmcid": "PMC123",
            "doi": "10.1000/test",
            "title": "Barrier integrity in ocular surface models",
            "authors": ["Smith J", "Wang L"],
            "year": "2025",
            "journal": "Demo Journal",
            "abstract": "Tight junction barrier integrity increased in the model.",
        }
    ]

    ris = PubMedClient.records_to_ris(records)

    assert "TY  - JOUR" in ris
    assert "DO  - 10.1000/test" in ris
    assert "ID  - PMID:123" in ris
    assert "AU  - Smith J" in ris


def test_live_source_smoke_reports_pubmed_errors_as_json(monkeypatch, capsys):
    from scripts import live_source_smoke

    class BrokenPubMed:
        def search_records(self, query, retmax=1):
            raise RuntimeError("disconnect")

    monkeypatch.setattr(live_source_smoke, "PubMedClient", BrokenPubMed)
    monkeypatch.setattr(sys, "argv", ["live_source_smoke.py", "--topic", "ocular barrier"])

    assert live_source_smoke.main() == 1
    payload = json.loads(capsys.readouterr().out)

    assert payload["status"] == "failed"
    assert payload["stage"] == "pubmed_search"
    assert payload["retryable"] is True
    assert payload["error_type"] == "RuntimeError"


def test_pdf_text_sentence_picker_filters_front_matter():
    text = (
        "Corresponding author: Test Person. Tel: 555; test@example.edu. "
        "Studies completed in the last decade provide new insights into ocular surface barrier function. "
        "The molecular components sealing adjacent ocular surface epithelial cells, such as tight junctions, have been characterized."
    )

    findings = first_relevant_sentences(text, limit=3)

    assert findings
    assert all("@" not in finding for finding in findings)
    assert all("Tel:" not in finding for finding in findings)
    assert any("barrier function" in finding for finding in findings)


def test_authorized_fulltext_channel_uses_local_pdf_by_doi(tmp_path):
    authorized_dir = tmp_path / "authorized"
    authorized_dir.mkdir()
    pdf_path = authorized_dir / "10_1000_demo_barrier.pdf"
    pdf_path.write_bytes(b"%PDF-" + b"authorized full text\n" * 20)
    downloader = PDFDownloader(DownloadConfig(
        channel_priority=["authorized_fulltext"],
        authorized_pdf_dir=authorized_dir,
    ))

    result = downloader.download_record({"doi": "10.1000/demo", "title": "Demo barrier"})

    assert result.success is True
    assert result.channel == "authorized_fulltext"
    assert result.file_path == pdf_path


def test_authorized_session_channel_uses_explicit_cookie_file(tmp_path):
    pdf_body = b"%PDF-" + b"authorized publisher pdf\n" * 20

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers.get("Cookie") != "sid=ok":
                self.send_response(403)
                self.end_headers()
                return
            if self.path == "/article":
                body = b'<html><meta name="citation_pdf_url" content="/paper.pdf"></html>'
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/paper.pdf":
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Length", str(len(pdf_body)))
                self.end_headers()
                self.wfile.write(pdf_body)
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, format, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    cookie_file = tmp_path / "cookies.json"
    cookie_file.write_text(json.dumps({"cookies": {"sid": "ok"}}), encoding="utf-8")
    try:
        downloader = PDFDownloader(DownloadConfig(
            channel_priority=["authorized_session"],
            authorized_cookie_file=cookie_file,
            pdf_dir=tmp_path / "downloads",
        ))
        result = downloader.download_record({
            "doi": "10.1000/authorized",
            "url": f"http://127.0.0.1:{server.server_port}/article",
        })
    finally:
        server.shutdown()

    assert result.success is True
    assert result.channel == "authorized_session"
    assert result.file_path and result.file_path.exists()


def test_zotero_redaction_never_exposes_key():
    credentials = {"api_key": "secret-key", "library_id": "12345", "library_type": "user"}

    status = redacted_zotero_status(credentials)

    assert zotero_is_configured(credentials) is True
    assert status["configured"] is True
    assert "secret-key" not in json.dumps(status)
    assert status["api_key_present"] is True


def test_zotero_create_report_maps_batch_indices_without_secrets():
    create_result = {
        "successful": {"0": {"key": "ABC123"}, "1": {"key": "DEF456"}},
        "failed": {"2": {"code": 400, "message": "Invalid DOI"}},
    }
    rows = [
        {"source_id": "pmid:1", "doi": "10.1/a"},
        {"source_id": "pmid:2", "doi": "10.1/b"},
        {"source_id": "pmid:3", "doi": "bad"},
    ]

    created, failed = _zotero_create_report(create_result, rows)

    assert created == [
        {"source_id": "pmid:1", "doi": "10.1/a", "zotero_key": "ABC123"},
        {"source_id": "pmid:2", "doi": "10.1/b", "zotero_key": "DEF456"},
    ]
    assert failed == [{"source_id": "pmid:3", "doi": "bad", "reason": "Invalid DOI"}]
    assert "secret" not in json.dumps({"created": created, "failed": failed}).lower()


def test_zotero_find_by_doi_or_title_uses_title_when_doi_search_misses():
    class FakeZoteroClient(ZoteroClient):
        def __init__(self):
            pass

        def search(self, query, item_type=None, limit=100):
            if "Barrier paper" in query:
                return [{"key": "ABC123", "data": {"title": "Barrier paper", "DOI": "10.1000/demo"}}]
            return []

    found = FakeZoteroClient().find_by_doi_or_title("10.1000/demo", "Barrier paper")

    assert found["key"] == "ABC123"


def test_zotero_summary_gives_manual_import_path_without_credentials():
    rows = [{"source_id": "pmid:1", "title": "Demo"}]
    manual = _zotero_manual_import(rows, "credentials missing")
    sync_report = {
        "mode": "offline_ris_no_credentials",
        "items_ingested": 1,
        "manual_import": manual,
    }
    write_plan = {"matched_count": 0, "missing_count": 1, "write_enabled": False, "planned_creates": []}

    summary = _zotero_summary_text(sync_report, write_plan)

    assert "zotero_import.ris" in summary
    assert "credentials missing" in summary
    assert manual["records_in_ris"] == 1


def test_zotero_attachment_report_attaches_verified_local_pdfs(tmp_path, monkeypatch):
    class FakeZoteroClient:
        def __init__(self, **kwargs):
            pass

        def attach_pdf_to_item(self, parent_item_key, pdf_path, title=None):
            return {"key": f"ATT-{parent_item_key}", "title": title}

    monkeypatch.setattr("data.zotero_client.ZoteroClient", FakeZoteroClient)
    configs = tmp_path / "configs"
    configs.mkdir()
    (configs / "zotero_credentials.local.yaml").write_text(
        "api_key: test\nlibrary_id: 123\nlibrary_type: user\n",
        encoding="utf-8",
    )
    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(b"%PDF-" + b"attachment test\n" * 20)
    registry = ArtifactRegistryV2(tmp_path / "artifacts", PROJECT_ROOT / "schemas")
    run_id = "zotero-attach"
    registry.register(
        run_id,
        "stage-2",
        "zotero_sync_report.json",
        {"matched_items": [{"source_id": "pmid:1", "zotero_key": "ITEM1"}]},
        producer="test",
    )
    registry.register(run_id, "stage-2", "zotero_write_plan.json", {"created_items": []}, producer="test")
    ctx = AdapterContext(
        repo_root=tmp_path,
        run_id=run_id,
        manifest={"mode": "hybrid", "live_options": {"zotero_attach_pdfs": True}},
        registry=registry,
    )

    report = _zotero_attach_pdf_report(ctx, [{
        "source_id": "pmid:1",
        "title": "Attached paper",
        "fulltext_verified": True,
        "pdf_path": str(pdf_path),
    }])

    assert report["attached"] == 1
    assert report["items"][0]["status"] == "attached"
    assert "Attached: 1" in _zotero_attachment_summary(report)


def test_zotero_linked_pdf_paths_read_existing_attachments(tmp_path, monkeypatch):
    pdf_path = tmp_path / "already-in-zotero.pdf"
    pdf_path.write_bytes(b"%PDF-" + b"zotero linked file\n" * 20)

    class FakeZoteroClient:
        def __init__(self, **kwargs):
            pass

        def linked_pdf_attachment_paths(self, item_key):
            return [pdf_path] if item_key == "ITEM1" else []

    monkeypatch.setattr("data.zotero_client.ZoteroClient", FakeZoteroClient)
    configs = tmp_path / "configs"
    configs.mkdir()
    (configs / "zotero_credentials.local.yaml").write_text(
        "api_key: test\nlibrary_id: 123\nlibrary_type: user\n",
        encoding="utf-8",
    )
    registry = ArtifactRegistryV2(tmp_path / "artifacts", PROJECT_ROOT / "schemas")
    run_id = "zotero-linked"
    registry.register(
        run_id,
        "stage-2",
        "zotero_sync_report.json",
        {"matched_items": [{"source_id": "pmid:1", "zotero_key": "ITEM1"}]},
        producer="test",
    )
    registry.register(run_id, "stage-2", "zotero_write_plan.json", {"created_items": []}, producer="test")
    ctx = AdapterContext(repo_root=tmp_path, run_id=run_id, manifest={"mode": "hybrid"}, registry=registry)

    paths, report = _zotero_linked_pdf_paths(ctx)

    assert paths == {"pmid:1": str(pdf_path)}
    assert report["found"] == 1


def test_zotero_key_by_source_uses_matched_and_created_items():
    mapping = _zotero_key_by_source(
        {"matched_items": [{"source_id": "pmid:1", "zotero_key": "MATCHED"}]},
        {"created_items": [{"source_id": "pmid:2", "zotero_key": "CREATED"}]},
    )

    assert mapping == {"pmid:1": "MATCHED", "pmid:2": "CREATED"}


def test_zotero_sync_audit_surfaces_collections_and_failure_reasons():
    audit = _zotero_sync_audit_text(
        {
            "mode": "api_write",
            "items_ingested": 2,
            "matched_count": 1,
            "missing_count": 1,
            "items_failed": 1,
            "attachments_resolved": 0,
            "failed_items": [{"source_id": "pmid:2", "reason": "Zotero API timeout"}],
            "collection_map": {
                "root": "Codex Reviews / demo",
                "by_stage": {"after_screening": "02_After_Screening"},
                "by_chapter": {"mechanisms": "04_By_Chapter / Mechanisms"},
            },
        },
        {"write_enabled": True, "matched_count": 1, "missing_count": 1},
    )

    assert "Codex Reviews / demo" in audit
    assert "02_After_Screening" in audit
    assert "Zotero API timeout" in audit
    assert "zotero_attachment_report.json" in audit


def test_s07_creates_zotero_collections_when_write_enabled(tmp_path, monkeypatch):
    actions = []

    class FakeZoteroClient:
        def __init__(self, **kwargs):
            pass

        def ensure_collection_hierarchy(self, hierarchy):
            return {name: f"KEY-{name}" for name in hierarchy["children"] + hierarchy["nested"]["04_By_Chapter"]}

        def find_by_doi_or_title(self, doi, title):
            return {"key": "ITEM1", "data": {"DOI": doi, "title": title}}

        def add_items_to_collection(self, collection_key, item_keys):
            actions.append((collection_key, item_keys))

    monkeypatch.setattr("data.zotero_client.ZoteroClient", FakeZoteroClient)
    configs = tmp_path / "configs"
    configs.mkdir()
    (configs / "zotero_credentials.local.yaml").write_text(
        "api_key: test\nlibrary_id: 123\nlibrary_type: user\n",
        encoding="utf-8",
    )
    registry = ArtifactRegistryV2(tmp_path / "artifacts", PROJECT_ROOT / "schemas")
    run_id = "zotero-collections"
    registry.register(
        run_id,
        "stage-1",
        "screening_pack.csv",
        "source_id,included,doi,title\npmid:1,yes,10.1/demo,Barrier paper\n",
        producer="test",
    )
    ctx = AdapterContext(
        repo_root=tmp_path,
        run_id=run_id,
        manifest={"mode": "hybrid", "project_id": "demo", "live_options": {"zotero_write": True}},
        registry=registry,
    )

    result = run_business_adapter("S07", ctx)
    report = registry.get_json(run_id, "stage-2", "zotero_sync_report.json")

    assert result["status"] == "success"
    assert report["collection_map"]["collection_keys"]["02_After_Screening"] == "KEY-02_After_Screening"
    assert actions == [("KEY-02_After_Screening", ["ITEM1"])]


def test_retrieval_summary_surfaces_query_hits_and_records():
    retrieval = {
        "project_id": "demo",
        "retrieval_date": "2026-06-29T00:00:00+00:00",
        "total_raw_hits": 17,
        "databases": [{"name": "PubMed", "query_used": "ocular barrier", "hits": 17, "records_retrieved": 2}],
    }
    records = [{"title": "Barrier paper", "year": "2025", "journal": "Cornea", "pmid": "1", "doi": "10.1/a"}]

    summary = _retrieval_summary_text(retrieval, records)

    assert "ocular barrier" in summary
    assert "Total raw hits: 17" in summary
    assert "Barrier paper" in summary


def test_query_version_log_records_each_database_query():
    log = _query_version_log({
        "project_id": "demo",
        "query_version": "live-v1",
        "question": "What evidence exists?",
        "databases": [
            {"name": "PubMed", "query": "ocular barrier", "date_run": "2026-06-29", "notes": "primary"},
            {"name": "CrossRef", "query": "ocular barrier", "date_run": "2026-06-29", "notes": "optional"},
        ],
        "inclusion_criteria": ["topic relevant"],
        "exclusion_criteria": ["off topic"],
    })

    assert "live-v1" in log
    assert "PubMed" in log
    assert "CrossRef" in log
    assert "topic relevant" in log


def test_s04_optional_crossref_source_merges_normalized_records(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "data.pubmed_client.PubMedClient.search_records",
        lambda self, query, retmax=25: {
            "count": 1,
            "records": [{
                "source_id": "pmid:1",
                "pmid": "1",
                "title": "PubMed barrier paper",
                "authors": ["Smith J"],
                "year": "2026",
                "journal": "Demo",
                "abstract": "Corneal barrier integrity.",
            }],
        },
    )
    monkeypatch.setattr(
        "data.crossref_client.CrossRefClient.search_by_title",
        lambda self, title, rows=5: [{
            "DOI": "10.1000/crossref",
            "title": ["CrossRef barrier paper"],
            "author": [{"family": "Lee", "given": "A"}],
            "issued": {"date-parts": [[2025]]},
            "container-title": ["CrossRef Demo"],
            "type": "journal-article",
        }],
    )
    registry = ArtifactRegistryV2(tmp_path / "artifacts", PROJECT_ROOT / "schemas")
    run_id = "crossref-source"
    registry.register(
        run_id,
        "stage-1",
        "search_plan.json",
        {
            "project_id": "demo",
            "retrieval_date": "2026-06-29T00:00:00+00:00",
            "databases": [
                {"name": "PubMed", "query": "ocular barrier"},
                {"name": "CrossRef", "query": "ocular barrier"},
            ],
            "total_raw_hits": 0,
            "export_files": ["planned"],
        },
        producer="test",
    )
    ctx = AdapterContext(
        repo_root=tmp_path,
        run_id=run_id,
        manifest={"mode": "hybrid", "project_id": "demo", "live_options": {"pubmed_retmax": 1, "extra_sources": ["crossref"]}},
        registry=registry,
    )

    result = run_business_adapter("S04", ctx)
    records = registry.get_json(run_id, "stage-1", "raw_exports_records.json")
    crossref = registry.get_json(run_id, "stage-1", "raw_exports_crossref_records.json")
    retrieval = registry.get_json(run_id, "stage-1", "retrieval_manifest.json")

    assert result["status"] == "success"
    assert len(records) == 2
    assert crossref[0]["doi"] == "10.1000/crossref"
    assert {db["name"] for db in retrieval["databases"]} == {"PubMed", "CrossRef"}


def test_live_screening_excludes_retinal_barrier_record():
    rows = [
        {
            "source_id": "pmid:1",
            "title": "Ocular surface tight junction barrier in corneal epithelium",
            "abstract": "Corneal epithelial tight junctions support ocular surface barrier integrity.",
        },
        {
            "source_id": "pmid:2",
            "title": "HIV-1 disrupts the blood retinal barrier",
            "abstract": "Retinal barrier permeability was increased.",
        },
    ]

    screened = _screen_live_rows(rows, "ocular surface tight junction barrier integrity")

    assert screened[0]["included"] == "yes"
    assert screened[1]["included"] == "no"
    assert "retinal" in screened[1]["screening_reason"].lower()


def test_prisma_screening_log_includes_decisions_and_reasons():
    rows = [
        {"source_id": "pmid:1", "citation_key": "keep2026", "title": "Ocular surface barrier", "included": "yes", "screening_reason": "Matched topic terms: corneal"},
        {"source_id": "pmid:2", "citation_key": "drop2026", "title": "Retinal barrier", "included": "no", "screening_reason": "Excluded by automated topic screen"},
    ]
    log = _prisma_screening_log(rows, {
        "identification": {"total_raw": 5},
        "duplicates_removed": 3,
        "screening_total": 2,
    })

    assert "Raw records identified: 5" in log
    assert "keep2026" in log
    assert "drop2026" in log
    assert "Excluded by automated topic screen" in log


def test_pmc_idconv_record_normalization():
    normalized = PMCClient._normalize_idconv_record({
        "doi": "10.1093/NAR/GKS1195",
        "pmcid": "3531190",
        "pmid": 23193287,
        "requested-id": "23193287",
    })

    assert normalized["pmcid"] == "PMC3531190"
    assert normalized["pmid"] == "23193287"
    assert normalized["doi"] == "10.1093/nar/gks1195"


def test_pmc_oa_xml_parser_extracts_pdf_links_and_errors():
    oa_xml = """<OA><responseDate>2026-06-28</responseDate><records returned-count="1" total-count="1">
    <record id="PMC5334499" citation="World J Radiol. 2017" license="CC BY-NC" retracted="no">
    <link format="tgz" href="ftp://ftp.ncbi.nlm.nih.gov/pub/pmc/oa_package/demo.tar.gz" />
    <link format="pdf" href="ftp://ftp.ncbi.nlm.nih.gov/pub/pmc/oa_pdf/demo.pdf" />
    </record></records></OA>"""
    parsed = PMCClient._parse_oa_xml(oa_xml)

    assert parsed["is_oa"] is True
    assert parsed["records"][0]["pmcid"] == "PMC5334499"
    pdf_link = PMCClient._pdf_links_from_oa(parsed)[0]
    assert pdf_link["download_url"] == "https://ftp.ncbi.nlm.nih.gov/pub/pmc/oa_pdf/demo.pdf"

    error_xml = """<OA><error code="idIsNotOpenAccess">identifier is not Open Access</error></OA>"""
    error = PMCClient._parse_oa_xml(error_xml)
    assert error["is_oa"] is False
    assert error["errors"][0]["code"] == "idIsNotOpenAccess"


def test_pmc_jats_tgz_parser_extracts_sections_figures_and_tables():
    jats = b"""<?xml version="1.0" encoding="UTF-8"?>
    <article>
      <front><article-meta><title-group><article-title>Barrier Demo</article-title></title-group>
      <abstract><p>Barrier integrity increased by 35% in corneal epithelial cells (n=8, p&lt;0.01).</p></abstract></article-meta></front>
      <body>
        <sec><title>Methods</title><p>Methods used corneal epithelial cells.</p></sec>
        <sec><title>Results</title><p>Tight junction preservation reduced permeability by 42% compared with control (n=8, p&lt;0.05).</p></sec>
      </body>
      <fig id="fig1"><label>Figure 1</label><caption><p>Barrier assay result.</p></caption></fig>
      <table-wrap id="tbl1"><label>Table 1</label><caption><p>Quantitative permeability values.</p></caption></table-wrap>
    </article>"""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        info = tarfile.TarInfo("article.nxml")
        info.size = len(jats)
        tf.addfile(info, io.BytesIO(jats))

    parsed = PMCClient._parse_jats_tgz_bytes(buf.getvalue(), pmcid="PMC1", package_url="https://example.test/demo.tgz")

    assert parsed["success"] is True
    assert parsed["status"] == "pmc_tgz_text_extracted"
    assert any(section["section_type"] == "results" for section in parsed["sections"])
    assert any(section["section_type"] == "figure_caption" for section in parsed["sections"])
    assert any(section["section_type"] == "table_note" for section in parsed["sections"])
    assert {item["item_type"] for item in parsed["figure_table_index"]} == {"figure", "table"}
    assert parsed["parser_metadata"]["jats_path"] == "article.nxml"


def test_pdf_download_manifest_schema_accepts_pmc_html_status():
    schema = json.loads((PROJECT_ROOT / "schemas/pdf_download_manifest.schema.json").read_text(encoding="utf-8"))
    payload = [
        {
            "source_id": "pmid:123",
            "doi": "10.1000/test",
            "pmid": "123",
            "pmcid": "PMC123",
            "title": "A full text record",
            "success": True,
            "channel": "pmc_html",
            "pdf_path": "",
            "source_url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC123/",
            "fulltext_status": "pmc_html_text_extracted",
            "fulltext_verified": True,
            "page_count": 0,
            "char_count": 1200,
            "pmc_oa_status": "not_open_access",
            "pmc_oa_error_code": "idIsNotOpenAccess",
            "pmc_oa_license": "",
            "pmc_oa_pdf_url": "",
            "pmc_oa_tgz_url": "",
            "error": "",
        }
    ]

    jsonschema.validate(payload, schema)


def test_zotero_write_plan_schema_accepts_dry_run():
    schema = json.loads((PROJECT_ROOT / "schemas/zotero_write_plan.schema.json").read_text(encoding="utf-8"))
    payload = {
        "project_id": "demo",
        "generated_at": "2026-06-28T00:00:00+00:00",
        "mode": "dry_run",
        "write_enabled": False,
        "dry_run": True,
        "batch_limit": 50,
        "total_records": 1,
        "matched_count": 0,
        "missing_count": 1,
        "planned_batches": 1,
        "planned_creates": [{"source_id": "pmid:1", "doi": "10.1/a", "title": "Demo", "item_type": "journalArticle"}],
        "created_items": [],
        "failed_items": [],
        "zotero": {"configured": True, "library_id_present": True, "api_key_present": True},
        "error": "",
    }

    jsonschema.validate(payload, schema)


def test_fulltext_bundle_normalizes_pmc_html_into_evidence_units():
    row = {
        "source_id": "pmid:123",
        "citation_key": "smith2026",
        "title": "Ocular epithelial barrier integrity",
        "doi": "10.1/demo",
        "pmid": "123",
        "pmcid": "PMC123",
    }
    text = (
        "Results\n\n"
        "Tight junction preservation increased epithelial barrier integrity and reduced permeability in ocular surface cells. "
        "Methods used a corneal epithelial cell model with permeability measurements."
    )
    bundle = _fulltext_bundle_from_row(
        row,
        text,
        "pmc_html_text_extracted",
        True,
        "fulltext_texts/text_001.txt",
        "https://pmc.ncbi.nlm.nih.gov/articles/PMC123/",
        "",
        "pmc_html",
        {"pmc_oa_status": "not_open_access"},
        bundle_index=1,
    )

    bundle_schema = json.loads((PROJECT_ROOT / "schemas/fulltext_bundle.schema.json").read_text(encoding="utf-8"))
    units_schema = json.loads((PROJECT_ROOT / "schemas/evidence_units.schema.json").read_text(encoding="utf-8"))
    units = _evidence_units_from_bundle(bundle)

    jsonschema.validate(bundle, bundle_schema)
    jsonschema.validate(units, units_schema)
    assert bundle["acquisition"]["source_type"] == "pmc_html"
    assert bundle["source_type"] == "pmc_html"
    assert bundle["parse_status"] == "pmc_html_text_extracted"
    assert bundle["provenance"]["parser_name"]
    assert units[0]["source_bundle_id"] == bundle["bundle_id"]
    assert units[0]["span_text"] == units[0]["statement"]
    assert units[0]["span_end"] > units[0]["span_start"]
    assert units[0]["extraction_method"] == "section_sentence_v2"
    assert units[0]["support_type"] == "direct_finding"
    assert "mechanistic" in units[0]["allowed_claim_strengths"]


def test_fulltext_acquisition_summary_counts_verified_and_fallbacks():
    manifest = [
        {"title": "Full text", "fulltext_status": "pmc_html_text_extracted", "fulltext_verified": True, "channel": "pmc_html"},
        {"title": "Abstract only", "fulltext_status": "abstract_only", "fulltext_verified": False, "channel": "none", "error": "no full text"},
    ]

    summary = _fulltext_acquisition_summary(manifest)

    assert "Records attempted: 2" in summary
    assert "Verified full text: 1" in summary
    assert "abstract_only: 1" in summary
    assert "no full text" in summary


def test_wait_for_authorized_pdf_update_detects_new_pdf(tmp_path):
    timer = threading.Timer(0.05, lambda: (tmp_path / "new_authorized.pdf").write_bytes(b"%PDF-test"))
    timer.start()
    try:
        assert _wait_for_authorized_pdf_update(tmp_path, timeout_seconds=1, poll_seconds=0.02) is True
    finally:
        timer.cancel()


def test_s09_interactive_fulltext_blocks_and_writes_manual_queue(tmp_path, monkeypatch):
    class FakeDownloader:
        def __init__(self, config):
            pass

        def batch_download_records(self, records, show_progress=False):
            return [SimpleNamespace(
                doi="10.1000/missing",
                pmid="1",
                source_id="pmid:1",
                success=False,
                file_path=None,
                channel="manual",
                error="manual_fulltext_required",
                url_used="",
            )]

    monkeypatch.setattr("data.pdf_downloader.PDFDownloader", FakeDownloader)
    registry = ArtifactRegistryV2(tmp_path / "artifacts", PROJECT_ROOT / "schemas")
    run_id = "interactive-fulltext"
    registry.register(run_id, "stage-2", "metadata_resolution_report.json", {"resolved": 1}, producer="test")
    registry.register(
        run_id,
        "stage-1",
        "screening_pack.csv",
        (
            "source_id,citation_key,title,authors,year,journal,doi,pmid,pmcid,abstract,included\n"
            "pmid:1,missing2026,Missing PDF Study,Test,2026,Demo,10.1000/missing,1,,Only abstract.,yes\n"
        ),
        producer="test",
    )
    ctx = AdapterContext(
        repo_root=tmp_path,
        run_id=run_id,
        manifest={"mode": "hybrid", "project_id": "demo-review", "live_options": {"interactive_fulltext": True, "max_fulltext": 1}},
        registry=registry,
    )

    result = run_business_adapter("S09", ctx)
    queue = registry.get_text(run_id, "stage-2", "manual_fulltext_queue.csv")
    instructions = registry.get_text(run_id, "stage-2", "manual_fulltext_instructions.md")

    assert result["status"] == "failed"
    assert result["blocking"] is True
    assert "Interactive full-text gate" in result["reason"]
    assert "Missing PDF Study" in queue
    assert "suggested_pdf_filename" in queue
    assert "doi_10_1000_missing__pmid_1.pdf" in queue
    assert "--authorized-cookie-file" in instructions
    assert f"python run_review.py resume {run_id}" in instructions
    assert "--wait-authorized-pdfs 600" in instructions
    assert "PDF matching uses DOI" in instructions


def test_section_aware_quantitative_unit_extraction_prefers_results_payload():
    row = {"source_id": "pmid:1", "citation_key": "smith2026", "title": "Barrier demo", "pmid": "1"}
    bundle = _fulltext_bundle_from_row(
        row,
        "Discussion\n\nThis review may provide context.\n\nResults\n\nTight junction preservation reduced permeability by 42% compared with control (n=8, p<0.05).",
        "pmc_tgz_text_extracted",
        True,
        "fulltext_texts/text_001.txt",
        "https://example.test/package.tgz",
        "",
        "pmc_tgz",
        {"pmc_oa_status": "oa_pdf_available"},
        parser_result={
            "sections": [
                {"section_id": "sec-001", "section_type": "discussion", "title": "Discussion", "text": "This review may provide context.", "char_count": 32},
                {"section_id": "sec-002", "section_type": "results", "title": "Results", "text": "Tight junction preservation reduced permeability by 42% compared with control (n=8, p<0.05).", "char_count": 91},
            ],
            "parser_metadata": {"parser_name": "test", "parser_version": "v1", "source_format": "pmc_tgz_jats", "parsed_at": "2026-06-28T00:00:00Z"},
            "figure_table_index": [],
            "normalization_warnings": [],
        },
    )
    units = _evidence_units_from_bundle(bundle)

    assert units[0]["section_type"] == "results"
    assert units[0]["quantitative_payload"]["has_quantitative_data"] is True
    assert units[0]["quantitative_payload"]["measurements"][0]["value"] == 42
    assert units[0]["quantitative_payload"]["sample_size"] == 8
    assert units[0]["quantitative_payload"]["statistical_marker"] == "p<0.05"
    assert units[0]["quantitative_payload"]["endpoint_name"] == "permeability"
    assert units[0]["evidence_strength"] == "strong"


def test_discussion_future_direction_never_gets_mechanistic_allowance():
    row = {"source_id": "pmid:1", "citation_key": "smith2026", "title": "Barrier demo", "pmid": "1"}
    bundle = _fulltext_bundle_from_row(
        row,
        "Future Directions\n\nFuture studies may show that tight junction preservation improves barrier integrity.",
        "pmc_tgz_text_extracted",
        True,
        "fulltext_texts/text_001.txt",
        "https://example.test/package.tgz",
        "",
        "pmc_tgz",
        {"pmc_oa_status": "oa_pdf_available"},
        bundle_index=1,
    )

    units = _evidence_units_from_bundle(bundle)

    assert units[0]["section_type"] == "discussion"
    assert units[0]["support_type"] == "interpretive"
    assert units[0]["claim_strength"] == "association"
    assert "mechanistic" not in units[0]["allowed_claim_strengths"]


def test_claim_grounding_blocks_strong_claim_from_abstract_only_unit():
    manuscript = "Tight junction preservation increased epithelial barrier integrity [smith2026]."
    evidence_units = [
        {
            "evidence_unit_id": "FTB-001-EU-001",
            "source_id": "pmid:123",
            "citation_key": "smith2026",
            "source_bundle_id": "FTB-001",
            "statement": "Tight junction preservation increased epithelial barrier integrity.",
            "source_quote": "Tight junction preservation increased epithelial barrier integrity.",
            "source_offset": 0,
            "section_type": "abstract",
            "support_type": "direct_finding",
            "subject_model": "not explicitly extracted",
            "intervention": "not explicitly extracted",
            "outcome": "barrier integrity",
            "evidence_level": "abstract",
            "evidence_strength": "weak",
            "claim_strength": "association",
            "quantitative_payload": {"has_quantitative_data": False, "measurements": []},
            "allowed_claim_strengths": ["background", "association"],
            "grounding_status": "abstract_only",
            "fulltext_verified": False,
            "confidence": 0.45,
        }
    ]
    claim_graph = {
        "claims": [
            {
                "claim_id": "CL-001",
                "text": "Tight junction preservation increased epithelial barrier integrity.",
                "citation_key": "smith2026",
                "source_id": "pmid:123",
                "evidence_unit_ids": ["FTB-001-EU-001"],
                "claim_type": "mechanistic",
                "claim_strength": "mechanistic",
                "certainty_level": "moderate",
                "required_evidence_profile": {"min_evidence_level": "fulltext", "requires_quantitative_payload": False, "allowed_section_types": ["results", "fulltext"]},
                "grounding_status": "abstract_only",
            }
        ]
    }

    findings, checked = _claim_grounding_findings(manuscript, evidence_units, claim_graph)

    assert checked == 1
    assert any(finding["severity"] == "critical" for finding in findings)
    assert any("Strong claim" in finding["message"] or "exceeds" in finding["message"] for finding in findings)


def test_quantitative_claim_mismatch_is_blocking():
    manuscript = "Treatment reduced permeability by 50% [smith2026]."
    evidence_units = [
        {
            "evidence_unit_id": "FTB-001-EU-001",
            "source_id": "pmid:123",
            "citation_key": "smith2026",
            "source_bundle_id": "FTB-001",
            "statement": "Treatment reduced permeability by 42% compared with control.",
            "source_quote": "Treatment reduced permeability by 42% compared with control.",
            "source_offset": 0,
            "section_type": "results",
            "support_type": "direct_finding",
            "subject_model": "not explicitly extracted",
            "intervention": "treatment",
            "outcome": "permeability",
            "evidence_level": "fulltext",
            "evidence_strength": "strong",
            "claim_strength": "mechanistic",
            "quantitative_payload": {"has_quantitative_data": True, "measurements": [{"raw_text": "42%", "metric": "permeability", "value": 42, "unit": "%"}]},
            "allowed_claim_strengths": ["background", "association", "mechanistic", "causal"],
            "grounding_status": "grounded",
            "fulltext_verified": True,
            "confidence": 0.9,
        }
    ]
    claim_graph = {
        "claims": [
            {
                "claim_id": "CL-001",
                "text": "Treatment reduced permeability by 50%.",
                "citation_key": "smith2026",
                "source_id": "pmid:123",
                "evidence_unit_ids": ["FTB-001-EU-001"],
                "claim_type": "quantitative",
                "claim_strength": "mechanistic",
                "certainty_level": "high",
                "required_evidence_profile": {"min_evidence_level": "fulltext", "requires_quantitative_payload": True, "allowed_section_types": ["results"]},
                "grounding_status": "grounded",
                "quantitative_payload": {"has_quantitative_data": True, "measurements": [{"raw_text": "50%", "metric": "permeability", "value": 50, "unit": "%"}]},
            }
        ]
    }

    findings, checked = _claim_grounding_findings(manuscript, evidence_units, claim_graph)

    assert checked == 1
    assert any("Quantitative claim payload mismatch" in finding["message"] for finding in findings)


def test_fulltext_sentence_cleanup_prevents_review_sentences_becoming_mechanistic_claims():
    text = "author@example.edu Studies completed in the last decade provide new insights into ocular surface barrier function."

    sentence, _ = _split_sentences(text)[0]
    support = _support_type(sentence, "fulltext")
    strength = _claim_strength(sentence, support, fulltext_verified=True)

    assert not sentence.lower().startswith("edu ")
    assert support == "interpretive"
    assert strength == "association"


def test_sentence_cleanup_drops_leading_citation_fragments():
    text = (
        ", 73 in a prospective interventional case series of 60 eyes, documented reduced DED symptoms and better TBUT. "
        "51 documented a correlation between cataract surgery operative time and goblet cell loss at 1 day. "
        "50 Toda and associates found that the blink rate of LASIK patients was decreased by up to 40%. "
        "Publications considered for this review included meta-analysis, systematic reviews, and cohort studies. "
        "Published articles reporting tear film alteration in dry eye disease were included. "
        "The keywords used for the search included cataract surgery combined with dry eye disease. "
        "In a prospective cohort, tear breakup time decreased after cataract surgery and ocular surface staining increased."
    )

    sentences = [sentence for sentence, _ in _split_sentences(text)]

    assert all(not sentence.startswith((",", "51 ")) for sentence in sentences)
    assert all(not sentence.startswith("50 ") for sentence in sentences)
    assert any(sentence.startswith("Toda and associates") for sentence in sentences)
    assert all("Publications considered" not in sentence for sentence in sentences)
    assert all("Published articles reporting" not in sentence for sentence in sentences)
    assert all("keywords used for the search" not in sentence for sentence in sentences)
    assert any(sentence.startswith("In a prospective cohort") for sentence in sentences)


def test_intro_quantitative_review_mentions_are_background_claims():
    unit = {
        "section_type": "introduction",
        "quantitative_payload": {"has_quantitative_data": True, "measurements": [{"value": 60}]},
    }

    claim_type = _claim_type_from_unit(unit, "association")
    profile = _required_evidence_profile(claim_type, "association")

    assert claim_type == "background"
    assert "introduction" in profile["allowed_section_types"]


def test_methodology_sentences_do_not_become_evidence_units():
    row = {"source_id": "pmid:1", "citation_key": "ta2025", "title": "Cataract dry eye", "pmid": "1"}
    bundle = _fulltext_bundle_from_row(
        row,
        "Methods\n\nA thorough literature review was undertaken using PubMed, MEDLINE, CENTRAL, and Cochrane databases. "
        "A review of the literature was performed on LASIK-associated dry eye and the experience of the authors was summarized. "
        "Results\n\nTear breakup time decreased after cataract surgery and ocular surface staining increased.",
        "pmc_html_text_extracted",
        True,
        "fulltext_texts/text_001.txt",
        "https://example.test",
        "",
        "pmc_html",
        {"pmc_oa_status": "not_open_access"},
        parser_result={
            "sections": [
                {
                    "section_id": "sec-001",
                    "section_type": "methods",
                    "title": "Methods",
                    "text": "A thorough literature review was undertaken using PubMed, MEDLINE, CENTRAL, and Cochrane databases. A review of the literature was performed on LASIK-associated dry eye and the experience of the authors was summarized.",
                    "char_count": 96,
                },
                {
                    "section_id": "sec-002",
                    "section_type": "results",
                    "title": "Results",
                    "text": "Tear breakup time decreased after cataract surgery and ocular surface staining increased.",
                    "char_count": 82,
                },
            ],
            "parser_metadata": {"parser_name": "test", "parser_version": "v1", "source_format": "pmc_html", "parsed_at": "2026-06-29T00:00:00Z"},
            "figure_table_index": [],
            "normalization_warnings": [],
        },
    )

    statements = [unit["statement"] for unit in _evidence_units_from_bundle(bundle)]

    assert all("PubMed" not in statement for statement in statements)
    assert any("Tear breakup time decreased" in statement for statement in statements)


def test_manuscript_text_is_structured_and_skips_method_findings(tmp_path):
    registry = ArtifactRegistryV2(tmp_path / "artifacts", PROJECT_ROOT / "schemas")
    run_id = "draft-structure"
    registry.register(
        run_id,
        "stage-2",
        "evidence_matrix.json",
        [
            {
                "citation_key": "ta2025",
                "source_id": "pmid:1",
                "evidence_level": "fulltext",
                "fulltext_verified": True,
                "strongest_claim_strength": "mechanistic",
                "key_findings": [
                    "A thorough literature review was undertaken using PubMed, MEDLINE, CENTRAL, and Cochrane databases.",
                    "Tear breakup time decreased after cataract surgery and ocular surface staining increased.",
                ],
            }
        ],
        producer="test",
    )
    ctx = AdapterContext(
        repo_root=tmp_path,
        run_id=run_id,
        manifest={"mode": "hybrid", "live_options": {"topic": "cataract surgery dry eye"}},
        registry=registry,
    )

    manuscript = _manuscript_text(ctx)

    assert "## Abstract" in manuscript
    assert "## Mechanistic Interpretation" in manuscript
    assert "Tear breakup time decreased" in manuscript
    assert "literature review was undertaken" not in manuscript


def test_section_text_uses_current_evidence_not_fixed_demo_citations(tmp_path):
    registry = ArtifactRegistryV2(tmp_path / "artifacts", PROJECT_ROOT / "schemas")
    run_id = "section-draft"
    registry.register(
        run_id,
        "stage-2",
        "evidence_matrix.json",
        [
            {
                "citation_key": "custom2026",
                "source_id": "pmid:9",
                "evidence_level": "fulltext",
                "fulltext_verified": True,
                "strongest_claim_strength": "mechanistic",
                "key_findings": ["Custom barrier repair improved epithelial integrity in corneal cells."],
                "limitations": ["Single extracted source."],
                "evidence_unit_ids": ["EU-1"],
            }
        ],
        producer="test",
    )
    ctx = AdapterContext(
        repo_root=tmp_path,
        run_id=run_id,
        manifest={"mode": "hybrid", "live_options": {"topic": "custom barrier repair"}},
        registry=registry,
    )

    section = _section_text(ctx, "Mechanistic Synthesis", "Draft mechanism")

    assert "Custom barrier repair" in section
    assert "custom2026" in section
    assert "chen2024barrier" not in section


def test_section_text_filters_evidence_by_chapter_and_adds_structure_blocks(tmp_path):
    registry = ArtifactRegistryV2(tmp_path / "artifacts", PROJECT_ROOT / "schemas")
    run_id = "section-filter"
    registry.register(
        run_id,
        "stage-2",
        "evidence_matrix.json",
        [
            {
                "citation_key": "mechanism2026",
                "source_id": "pmid:m",
                "evidence_level": "fulltext",
                "fulltext_verified": True,
                "strongest_claim_strength": "mechanistic",
                "key_findings": ["ZO-1 preservation improved epithelial barrier integrity."],
                "primary_outcomes": ["epithelial barrier integrity"],
                "evidence_unit_ids": ["EU-M"],
            },
            {
                "citation_key": "clinical2026",
                "source_id": "pmid:c",
                "evidence_level": "fulltext",
                "fulltext_verified": True,
                "strongest_claim_strength": "clinical_translation",
                "key_findings": ["Dry eye symptoms improved after clinical surface optimization."],
                "primary_outcomes": ["dry eye symptoms"],
                "evidence_unit_ids": ["EU-C"],
            },
        ],
        producer="test",
    )
    registry.register(
        run_id,
        "stage-2",
        "evidence_units.json",
        [
            {
                "evidence_unit_id": "EU-M",
                "source_id": "pmid:m",
                "statement": "ZO-1 preservation improved epithelial barrier integrity.",
                "support_type": "direct_finding",
                "claim_strength": "mechanistic",
                "claim_family": "mechanism",
                "intervention": "ZO-1 preservation",
                "outcome": "epithelial barrier integrity",
            },
            {
                "evidence_unit_id": "EU-C",
                "source_id": "pmid:c",
                "statement": "Dry eye symptoms improved after clinical surface optimization.",
                "support_type": "direct_finding",
                "claim_strength": "clinical_translation",
                "claim_family": "translation",
                "intervention": "surface optimization",
                "outcome": "dry eye symptoms",
            },
        ],
        producer="test",
    )
    ctx = AdapterContext(repo_root=tmp_path, run_id=run_id, manifest={"mode": "hybrid"}, registry=registry)

    mechanism = _section_text(ctx, "Mechanistic Synthesis", "Draft mechanism")
    translation = _section_text(ctx, "Translation Boundary", "Draft translation")

    assert "## Mechanism Chain" in mechanism
    assert "mechanism2026" in mechanism
    assert "clinical2026" not in mechanism
    assert "## Clinical Translation Boundary" in translation
    assert "clinical2026" in translation


def test_section_prompt_card_limits_allowed_evidence_to_current_chapter(tmp_path):
    registry = ArtifactRegistryV2(tmp_path / "artifacts", PROJECT_ROOT / "schemas")
    run_id = "section-prompt-scope"
    registry.register(
        run_id,
        "stage-2",
        "evidence_matrix.json",
        [
            {
                "citation_key": "mechanism2026",
                "source_id": "pmid:m",
                "evidence_level": "fulltext",
                "fulltext_verified": True,
                "strongest_claim_strength": "mechanistic",
                "key_findings": ["ZO-1 preservation improved epithelial barrier integrity."],
                "evidence_unit_ids": ["EU-M"],
            },
            {
                "citation_key": "clinical2026",
                "source_id": "pmid:c",
                "evidence_level": "fulltext",
                "fulltext_verified": True,
                "strongest_claim_strength": "clinical_translation",
                "key_findings": ["Dry eye symptoms improved after clinical surface optimization."],
                "evidence_unit_ids": ["EU-C"],
            },
        ],
        producer="test",
    )
    registry.register(
        run_id,
        "stage-2",
        "evidence_units.json",
        [
            {"evidence_unit_id": "EU-M", "source_id": "pmid:m", "claim_strength": "mechanistic", "claim_family": "mechanism", "support_type": "direct_finding", "outcome": "barrier integrity"},
            {"evidence_unit_id": "EU-C", "source_id": "pmid:c", "claim_strength": "clinical_translation", "claim_family": "translation", "support_type": "direct_finding", "outcome": "dry eye symptoms"},
        ],
        producer="test",
    )
    ctx = AdapterContext(repo_root=tmp_path, run_id=run_id, manifest={"mode": "hybrid"}, registry=registry)

    prompt = _section_prompt_card(ctx, "Mechanistic Synthesis", "Draft mechanism", "section_mechanisms.md")
    result = run_business_adapter("S17", ctx)
    written = registry.get_json(run_id, "stage-3", "S17_section_writing_prompts.json")

    assert prompt["allowed_citation_keys"] == ["mechanism2026"]
    assert "EU-M" in prompt["allowed_evidence_unit_ids"]
    assert "clinical2026" not in prompt["allowed_citation_keys"]
    assert result["status"] == "success"
    assert written["sections"][0]["allowed_citation_keys"] == ["mechanism2026"]


def test_generated_sections_do_not_repeat_single_evidence_claim(tmp_path):
    registry = ArtifactRegistryV2(tmp_path / "artifacts", PROJECT_ROOT / "schemas")
    run_id = "section-dedupe"
    finding = "Custom barrier repair improved epithelial integrity in corneal cells."
    registry.register(
        run_id,
        "stage-2",
        "evidence_matrix.json",
        [
            {
                "citation_key": "custom2026",
                "source_id": "pmid:9",
                "title": "Barrier repair study",
                "evidence_level": "fulltext",
                "fulltext_verified": True,
                "strongest_claim_strength": "mechanistic",
                "key_findings": [finding],
                "primary_outcomes": ["epithelial integrity"],
                "limitations": ["Single extracted source."],
                "evidence_unit_ids": ["EU-1"],
            }
        ],
        producer="test",
    )
    ctx = AdapterContext(
        repo_root=tmp_path,
        run_id=run_id,
        manifest={"mode": "hybrid", "live_options": {"topic": "custom barrier repair"}},
        registry=registry,
    )

    combined = "\n".join([
        _section_text(ctx, "Introduction and Scope", "Frame"),
        _section_text(ctx, "Mechanistic Synthesis", "Draft mechanism"),
        _section_text(ctx, "Translation Boundary", "Boundary"),
    ])

    assert combined.count(finding.rstrip(".")) == 1
    assert "use for epithelial integrity" in combined


def test_manuscript_text_merges_generated_section_files(tmp_path):
    registry = ArtifactRegistryV2(tmp_path / "artifacts", PROJECT_ROOT / "schemas")
    run_id = "merge-sections"
    registry.register(run_id, "stage-2", "evidence_matrix.json", [], producer="test")
    registry.register(run_id, "stage-3", "section_intro.md", "# Introduction and Scope\n\nCustom intro.\n", producer="test")
    registry.register(run_id, "stage-3", "section_methods.md", "# Evidence Handling\n\nCustom methods.\n", producer="test")
    registry.register(run_id, "stage-3", "section_mechanisms.md", "# Mechanistic Synthesis\n\nCustom mechanism.\n", producer="test")
    registry.register(run_id, "stage-3", "section_translation.md", "# Translation Boundary\n\nCustom translation.\n", producer="test")
    registry.register(run_id, "stage-3", "section_limitations.md", "# Limitations and Future Work\n\nCustom limitation.\n", producer="test")
    ctx = AdapterContext(repo_root=tmp_path, run_id=run_id, manifest={"mode": "hybrid"}, registry=registry)

    manuscript = _manuscript_text(ctx)

    assert "Custom intro" in manuscript
    assert "Custom mechanism" in manuscript
    assert "Custom limitation" in manuscript


def test_manuscript_text_skips_abstract_only_numeric_findings(tmp_path):
    registry = ArtifactRegistryV2(tmp_path / "artifacts", PROJECT_ROOT / "schemas")
    run_id = "draft-abstract-numeric"
    registry.register(
        run_id,
        "stage-2",
        "evidence_matrix.json",
        [
            {
                "citation_key": "ambrosio2008",
                "source_id": "pmid:1",
                "evidence_level": "abstract_only",
                "fulltext_verified": False,
                "strongest_claim_strength": "association",
                "key_findings": [
                    "Symptoms of dryness may occur in more than 50% of patients.",
                    "Optimization with artificial tears and anti-inflammatory therapy before surgery may reduce postoperative symptoms.",
                ],
            }
        ],
        producer="test",
    )
    ctx = AdapterContext(
        repo_root=tmp_path,
        run_id=run_id,
        manifest={"mode": "hybrid", "live_options": {"topic": "LASIK-associated dry eye"}},
        registry=registry,
    )

    manuscript = _manuscript_text(ctx)

    assert "50%" not in manuscript
    assert "Optimization with artificial tears" in manuscript


def test_claim_graph_uses_same_draftable_finding_as_manuscript(tmp_path):
    registry = ArtifactRegistryV2(tmp_path / "artifacts", PROJECT_ROOT / "schemas")
    run_id = "claim-draftable"
    evidence_units = [
        {
            "evidence_unit_id": "FTB-001-EU-001",
            "source_id": "pmid:1",
            "citation_key": "ambrosio2008",
            "statement": "Symptoms of dryness may occur in more than 50% of patients.",
            "evidence_level": "abstract",
            "section_type": "abstract",
            "claim_strength": "association",
            "allowed_claim_strengths": ["background", "association"],
            "grounding_status": "abstract_only",
            "quantitative_payload": {"has_quantitative_data": True, "measurements": [{"value": 50, "unit": "%"}]},
        },
        {
            "evidence_unit_id": "FTB-001-EU-002",
            "source_id": "pmid:1",
            "citation_key": "ambrosio2008",
            "statement": "Optimization with artificial tears before LASIK may reduce postoperative symptoms.",
            "evidence_level": "abstract",
            "section_type": "abstract",
            "claim_strength": "association",
            "allowed_claim_strengths": ["background", "association"],
            "grounding_status": "abstract_only",
            "quantitative_payload": {"has_quantitative_data": False, "measurements": []},
        },
    ]
    registry.register(run_id, "stage-2", "evidence_units.json", evidence_units, producer="test")
    ctx = AdapterContext(repo_root=tmp_path, run_id=run_id, manifest={"mode": "hybrid"}, registry=registry)
    evidence = [
        {
            "citation_key": "ambrosio2008",
            "source_id": "pmid:1",
            "evidence_level": "abstract_only",
            "fulltext_verified": False,
            "strongest_claim_strength": "association",
            "evidence_unit_ids": ["FTB-001-EU-001", "FTB-001-EU-002"],
            "key_findings": [
                "Symptoms of dryness may occur in more than 50% of patients.",
                "Optimization with artificial tears before LASIK may reduce postoperative symptoms.",
            ],
        }
    ]

    claim_graph = _claim_graph_from_evidence(ctx, evidence, "Optimization with artificial tears before LASIK may reduce postoperative symptoms [ambrosio2008].")
    claim = claim_graph["claims"][0]

    assert "50%" not in claim["text"]
    assert claim["claim_type"] == "qualitative"
    assert claim["source_quote"] == "Optimization with artificial tears before LASIK may reduce postoperative symptoms."


def test_quantitative_payload_ignores_references_gene_numbers_and_background_area():
    text = (
        "Keywords: Epithelial barrier, galectin-3, MUC16, MUC5AC, ocular surface. "
        "Mucosal surfaces comprise more than 400 m 2 of total surface area [1]. "
        "HSV-1 binds galectin-3 in 3D cultures and citations [21, 23] describe this."
    )

    payload = _quantitative_payload(text)

    assert payload["has_quantitative_data"] is False
    assert payload["measurements"] == []
