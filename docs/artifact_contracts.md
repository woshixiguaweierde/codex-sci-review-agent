# Artifact Contracts

Every skill in the pipeline communicates through standardized artifacts. This document defines the contract for each.

## Artifact Map

| Artifact | Producer | Key Consumers | Schema |
|----------|----------|---------------|--------|
| project_brief.json | S01 | S02, S03, S14 | project_brief.schema.json |
| scope_map.md | S01 | Human (Gate 1) | — |
| candidate_questions.csv | S02 | S03 | — |
| gap_map.md | S02 | Human (Gate 1) | — |
| search_plan.json | S03 | S04, S05, Q03 | search_plan.schema.json |
| retrieval_manifest.json | S04 | S05, S07 | retrieval_manifest.schema.json |
| screening_pack.csv | S05 | S06, Q03 | screening_decision.schema.json |
| prisma_seed.json | S05 | Q03 | — |
| benchmark_reviews.csv | S06 | S09, S13, S16 | — |
| zotero_sync_report.json | S07 | S08, S20 | zotero_library_sync.schema.json |
| zotero_write_plan.json | S07 | Human/Zotero operator, S20 | zotero_write_plan.schema.json |
| pdf_download_manifest.json | S09 | S10, QA, Human full-text audit | pdf_download_manifest.schema.json |
| fulltext_bundles/*.json | S09 | S10, Q02, Human full-text audit | fulltext_bundle.schema.json |
| fulltext_texts/*.txt | S09 | S10, Human full-text audit | — |
| study_cards/*.json | S09 | S10 | — |
| evidence_units.json | S10 | S13–S20, Q02 | evidence_units.schema.json |
| evidence_matrix.json/csv | S10 | S11, S12, S13, S15, S16–S19 | evidence_matrix.schema.json |
| bias_assessment.csv | S11 | S12, S19 | — |
| consensus_map.md | S12 | S13, S19 | — |
| narrative_spine.md | S13 | S14 | — |
| outline_graph.json | S14 | S15–S19, Q04 | outline_graph.schema.json |
| figure_table_plan.xlsx | S15 | S17, S20, Q05 | figure_table_plan.schema.json |
| manuscript_full.md | S20 | S21, S22, Q01, Q02 | manuscript_package.schema.json |
| references.bib | S20 | Q01 | — |
| citation_map.json | S20 | Q01 | — |
| claim_evidence_graph.json | S20 | Q02, Gate 3 audit | claim_evidence_graph.schema.json |
| journal_fit_report.json | S21 | S22, S23, Q06 | journal_fit_report.schema.json |
| cover_letter.md | S23 | S24 | — |
| submission_manifest.json | S24 | Q06 | submission_package.schema.json |
| rebuttal_matrix.csv | S25 | S26, S27 | rebuttal_matrix.schema.json |
| qa_*.json | Q01–Q06 | orchestrator | qa_report.schema.json |

## Contract Rules

1. Producers MUST validate output against the schema before declaring success.
2. Consumers MUST validate input against the schema before processing.
3. Schema violations trigger the retry policy defined in orchestrator/retry_policies/retry.yaml.
4. Artifacts are versioned by run timestamp; prior artifacts are never overwritten.

## V5 Evidence Contract Notes

- `fulltext_bundles/*.json` is the single normalized handoff from S09 to S10. It must include parse status, parser metadata, section index, figure/table index, normalization warnings, fallback reason, and acquisition provenance even when the source falls back to abstract-only.
- `evidence_units.json` is evidence-unit level, not just study-level. Each unit records the source section, span offsets, provenance confidence, extraction method, evidence strength, subject model, intervention, outcome, and quantitative payload.
- `evidence_matrix.json` rows carry `evidence_matrix_row_id`; `claim_evidence_graph.json` must link claims to both evidence matrix rows and evidence units.
- `claim_evidence_graph.json` is the Q02 authority for grounding. Quantitative claims must declare a required evidence profile and pass field-level checks against linked evidence-unit measurements.
