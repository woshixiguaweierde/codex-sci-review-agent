#!/usr/bin/env python3
"""
Schema Contract Test — 验证所有 JSON Schema 能正确校验其目标 artifact。

对每个 schema 生成一个 valid 和 invalid 实例，确认校验行为正确。
"""

import json, sys
from pathlib import Path
import jsonschema

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

SCHEMA_DIR = PROJECT_ROOT / "schemas"


def test_all_schemas():
    schemas = sorted(SCHEMA_DIR.glob("*.json"))
    passed = 0
    failed = 0

    for schema_path in schemas:
        schema_name = schema_path.stem.replace(".schema", "")
        try:
            schema = json.loads(schema_path.read_text(encoding="utf-8"))

            # Generate valid instance
            valid_instance = _generate_valid(schema_name)
            if valid_instance is not None:
                jsonschema.validate(valid_instance, schema)
                print(f"  ✓ {schema_name}: valid instance accepted")

                # Generate invalid instance
                invalid_instance = _generate_invalid(schema_name)
                if invalid_instance is not None:
                    try:
                        jsonschema.validate(invalid_instance, schema)
                        print(f"    ✗ {schema_name}: invalid instance NOT rejected (should have failed)")
                        failed += 1
                        continue
                    except jsonschema.ValidationError:
                        print(f"    ✓ {schema_name}: invalid instance correctly rejected")
                passed += 1
            else:
                print(f"  — {schema_name}: no test instances defined")
                passed += 1

        except Exception as e:
            print(f"  ✗ {schema_name}: {e}")
            failed += 1

    total = passed + failed
    print(f"\n{'='*50}")
    print(f"Schema Contract Tests: {passed}/{total} passed")
    assert failed == 0


VALID_INSTANCES = {
    "project_brief": lambda: {
        "project_id": "TEST-001", "title_working": "Test", "research_direction": "Testing",
        "review_type": "narrative", "primary_question": "How does X in Y?", "scope_in": ["X"],
        "scope_out": ["Z"], "target_audience": "Researchers", "databases": ["PubMed"],
        "language_policy": "English", "created_at": "2026-06-24T00:00:00Z",
    },
    "search_plan": lambda: {
        "project_id": "TEST-001", "query_version": "v1", "question": "Test?",
        "databases": [{"name": "PubMed", "query": "test query", "date_run": "2026-06-24T00:00:00Z"}],
        "query_blocks": ["test"], "inclusion_criteria": ["test"], "exclusion_criteria": ["test"],
    },
    "evidence_matrix": lambda: [{"evidence_matrix_row_id": "EM-001", "source_id": "doi:10.test", "citation_key": "Test_2026", "study_type": "in_vitro",
        "population_model": "cells", "intervention_exposure": "X", "comparator": "control",
        "primary_outcomes": ["Y"], "key_findings": ["Z"], "limitations": ["L"], "relevance_score": 3}],
    "evidence_units": lambda: [{
        "evidence_unit_id": "FTB-001-EU-001", "source_id": "pmid:1", "citation_key": "test2026",
        "source_bundle_id": "FTB-001", "statement": "Barrier integrity increased in the model.",
        "span_text": "Barrier integrity increased in the model.",
        "source_quote": "Barrier integrity increased in the model.", "source_offset": 0, "span_start": 0, "span_end": 41,
        "section_type": "results", "support_type": "direct_finding", "evidence_level": "fulltext",
        "subject_model": "cells", "intervention": "X", "outcome": "barrier integrity",
        "evidence_strength": "strong", "claim_strength": "mechanistic", "claim_family": "mechanistic_or_association",
        "quantitative_payload": {"has_quantitative_data": True, "measurements": [{"raw_text": "35%", "metric": "percentage change", "value": 35, "unit": "%"}], "sample_size": 0, "group_count": 0, "endpoint_name": "percentage change", "effect_direction": "increase", "effect_magnitude": 35, "statistical_marker": ""},
        "allowed_claim_strengths": ["background", "association", "mechanistic"],
        "grounding_status": "grounded", "fulltext_verified": True, "confidence": 0.8, "provenance_confidence": 0.8,
        "extraction_method": "section_sentence_v2"
    }],
    "fulltext_bundle": lambda: {
        "bundle_id": "FTB-001", "source_id": "pmid:1", "citation_key": "test2026", "title": "Demo",
        "source_type": "pmc_html", "parse_status": "pmc_html_text_extracted", "fallback_reason": "",
        "provenance": {"content_source": "pmc_html", "source_url": "https://example.test", "parser_name": "test", "parser_version": "v1", "retrieved_via": "pmc_html"},
        "identifiers": {"doi": "10.1/a", "pmid": "1", "pmcid": "PMC1"},
        "acquisition": {"source_type": "pmc_html", "channel": "pmc_html", "fulltext_status": "pmc_html_text_extracted", "fulltext_verified": True},
        "text": {"text_path": "fulltext_texts/text_001.txt", "sha256": "a" * 64, "char_count": 120, "normalized_at": "2026-06-24T00:00:00Z", "canonical_text": "Barrier integrity increased.", "normalized_text": "Barrier integrity increased."},
        "sections": [{"section_id": "sec-001", "section_type": "results", "title": "Results", "text": "Barrier integrity increased in the model.", "char_count": 41, "word_count": 6, "char_start": 0, "char_end": 41}],
        "section_index": [{"section_id": "sec-001", "section_type": "results", "title": "Results", "char_start": 0, "char_end": 41, "word_count": 6}],
        "figure_table_index": [{"item_id": "fig-1", "item_type": "figure", "label": "Figure 1", "caption": "Demo caption"}],
        "parser_metadata": {"parser_name": "test", "parser_version": "v1", "source_format": "pmc_tgz_jats", "parsed_at": "2026-06-24T00:00:00Z"},
        "normalization_warnings": [],
        "source_artifacts": {"raw_text": "fulltext_texts/text_001.txt"},
        "fallback_chain": [{"step": "pmc_html", "status": "success"}],
        "limitations": ["spot-check required"],
    },
    "claim_evidence_graph": lambda: {
        "manuscript_id": "demo", "generated_at": "2026-06-24T00:00:00Z",
        "claims": [{
            "claim_id": "CL-001", "text": "Barrier integrity increased.", "citation_key": "test2026", "source_id": "pmid:1",
            "evidence_matrix_row_id": "EM-001", "evidence_unit_ids": ["FTB-001-EU-001"], "claim_type": "quantitative", "claim_strength": "mechanistic",
            "certainty_level": "high", "required_evidence_profile": {"min_evidence_level": "fulltext", "requires_quantitative_payload": True, "allowed_section_types": ["results"]},
            "grounding_status": "grounded", "quantitative_payload": {"has_quantitative_data": True, "measurements": [{"raw_text": "35%", "value": 35, "unit": "%"}]}
        }],
        "summary": {"claim_count": 1, "grounded_count": 1, "unsupported_count": 0, "abstract_only_count": 0},
    },
    "outline_graph": lambda: {"title": "Test Outline", "nodes": [{"id": "n1", "label": "Intro", "section_type": "introduction", "objective": "Test"}], "edges": [{"from": "n1", "to": "n1", "relation": "precedes"}]},
    "qa_report": lambda: {"qa_id": "Q01", "status": "pass", "checked_artifacts": ["a.json"], "findings": [{"severity": "info", "message": "OK"}], "blocking": False},
    "pdf_download_manifest": lambda: [{"source_id": "pmid:1", "success": True, "channel": "pmc_html", "fulltext_status": "pmc_html_text_extracted", "fulltext_verified": True, "page_count": 0, "char_count": 1200, "pmc_oa_status": "not_open_access"}],
    "retrieval_manifest": lambda: {"project_id": "TEST-001", "retrieval_date": "2026-06-24T00:00:00Z", "total_raw_hits": 1, "export_files": ["raw_exports_pubmed_records.json"], "databases": [{"name": "PubMed", "hits": 1}]},
    "zotero_write_plan": lambda: {
        "project_id": "TEST-001",
        "generated_at": "2026-06-24T00:00:00Z",
        "mode": "dry_run",
        "write_enabled": False,
        "dry_run": True,
        "batch_limit": 50,
        "total_records": 1,
        "matched_count": 0,
        "missing_count": 1,
        "planned_batches": 1,
        "planned_creates": [{"source_id": "pmid:1", "title": "Demo", "item_type": "journalArticle"}],
    },
}


INVALID_INSTANCES = {
    "project_brief": lambda: {"project_id": "BAD"},
    "search_plan": lambda: {"project_id": "BAD"},
    "evidence_matrix": lambda: [{"source_id": "bad", "citation_key": "bad"}],
    "evidence_units": lambda: [{"evidence_unit_id": "bad"}],
    "fulltext_bundle": lambda: {"bundle_id": "bad"},
    "claim_evidence_graph": lambda: {"manuscript_id": "bad", "claims": []},
    "outline_graph": lambda: {"title": "Bad", "nodes": [], "edges": []},
    "qa_report": lambda: {"qa_id": "Q01", "status": "invalid_status", "checked_artifacts": [], "findings": [], "blocking": False},
    "pdf_download_manifest": lambda: [{"source_id": "pmid:1", "success": True, "channel": "pmc_html", "fulltext_status": "made_up_status", "fulltext_verified": True, "pmc_oa_status": "not_open_access"}],
    "retrieval_manifest": lambda: {"project_id": "BAD", "retrieval_date": "2026-06-24T00:00:00Z", "total_raw_hits": 0, "export_files": []},
    "zotero_write_plan": lambda: {"project_id": "BAD", "generated_at": "2026-06-24T00:00:00Z", "mode": "dry_run", "write_enabled": False},
}


def _generate_valid(name: str) -> dict:
    fn = VALID_INSTANCES.get(name)
    return fn() if fn else None

def _generate_invalid(name: str) -> dict:
    fn = INVALID_INSTANCES.get(name)
    return fn() if fn else None


if __name__ == "__main__":
    print("Schema Contract Tests")
    print("=" * 50)
    test_all_schemas()
