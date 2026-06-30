# Failure Modes

Known failure modes and their mitigation strategies in the Codex SCI Review Agent.

## Stage A: Scoping and Search

| Failure Mode | Severity | Detection | Mitigation |
|-------------|----------|-----------|------------|
| Scope too broad (unwritable review) | major | Q04 flags excessive scope | Gate 1 rejection → return to S01 |
| Scope too narrow (no literature) | major | S04 returns <20 results | Return to S03 to broaden queries |
| Database bias (only PubMed) | major | S04 retrieval_manifest shows missing DBs | Gate 1 requires multi-DB confirmation |
| Query syntax errors | minor | S04 execution fails | Retry S03 with syntax correction |

## Stage B: Literature and Evidence

| Failure Mode | Severity | Detection | Mitigation |
|-------------|----------|-----------|------------|
| PDF metadata hallucination | critical | S08 metadata_resolution_report | Fallback to DOI lookup; mark unresolved |
| Missed duplicates | major | Q03 screening audit | Re-run S05 with tighter matching |
| Evidence extraction hallucination | critical | Q02 evidence-claim verification | Block S10 output; re-read source |
| Evidence unit contract missing | critical | Q02 finds evidence_matrix rows without evidence_unit_ids | Re-run S09/S10; do not draft claims from study-level rows alone |
| Claim strength exceeds evidence level | critical | Q02 claim_evidence_graph check | Downgrade claim wording or add verified full-text evidence units |
| Quantitative claim does not match extracted measurements | critical | Q02 quantitative payload field check | Block the claim; correct the number/unit/comparator or add a matching evidence unit |
| Zotero sync failure | major | S07 sync report errors | Retry; fallback to manual import |
| Zotero unintended write | major | S07 zotero_write_plan shows `write_enabled=true` | Require explicit `--zotero-write`; inspect planned creates before write |
| PMC ID conversion failure | major | S09 pdf_download_manifest `pmc_oa_status=oa_lookup_error` | Retry source smoke; fallback to PubMed abstract and mark source limitation |
| PMC OA TGZ/JATS parser failure | major | S09 bundle `parser_metadata.source_format=pmc_tgz_jats` plus normalization warning or fallback status | Preserve parser error in bundle, fall back to PDF/HTML/abstract, and keep source limitation visible |
| PMC article not in OA subset | minor | S09 pdf_download_manifest `pmc_oa_status=not_open_access` | Use public PMC HTML text when available; otherwise mark abstract-only |
| Weak section hierarchy after normalization | major | S09 `normalization_warnings` notes single-section or unknown-section fallback | Allow conservative extraction only; Q02 blocks strong or quantitative claims if section/profile requirements are not met |
| Numeric false positive from references, gene names, or abbreviations | major | S10 quantitative payload smoke tests and Q02 mismatch checks | Do not emit measurements unless the number is in an evidence-bearing sentence with a metric/unit context |
| Missing full-text | minor | S09 study_cards count < threshold | Mark as limitation; proceed with abstract-level |

## Stage C: Structure and Writing

| Failure Mode | Severity | Detection | Mitigation |
|-------------|----------|-----------|------------|
| Serial summary instead of synthesis | major | Q04 structure balance | Gate 3 rejection → return to S13 |
| Citation mismatch | critical | Q01 citation integrity | Fix citation_map; re-run S20 |
| Fabricated statistics | critical | Q02 evidence-claim verification | Block; flag for human review |
| Section imbalance | minor | Q04 | S14 outline adjustment |
| Figure-data mismatch | critical | Q05 visual consistency | Reconcile with S15 plan |

## Stage D: Submission and Revision

| Failure Mode | Severity | Detection | Mitigation |
|-------------|----------|-----------|------------|
| Journal scope mismatch | major | S21 fit score < threshold | Re-run S21 with adjusted criteria |
| Format non-compliance | major | Q06 journal compliance | S22 style re-adaptation |
| Incomplete submission package | major | Q06 checklist | S24 re-assembly |
| Rebuttal doesn't match manuscript changes | critical | S26 diff report | Reconcile S25 and S26 |
| New citations introduced in revision without verification | critical | Q01 | S27 readiness check blocks |

## System-Level Failures

| Failure Mode | Severity | Detection | Mitigation |
|-------------|----------|-----------|------------|
| Artifact schema drift | major | Schema validation at each skill boundary | Enforce strict schema; version schemas |
| State machine deadlock | critical | Orchestrator timeout | Checkpoint manager resume from last valid state |
| Token limit exceeded | major | Skill execution truncation | Split large inputs; incremental processing |
| Concurrent skill conflict | major | Artifact registry version mismatch | Serialize writes to shared artifacts |
