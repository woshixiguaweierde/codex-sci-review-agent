# Codex SCI Review Agent — Architecture

## System Overview

The Codex SCI Review Agent is a multi-skill, orchestrator-driven system that automates the production of submission-grade scientific review manuscripts. It follows a 4-stage pipeline with human-in-the-loop gates at each stage boundary.

## Architecture Layers

### 1. Skill Layer (.agents/skills/)
33 narrow, single-responsibility skills organized by stage:
- **S01–S05**: Scoping and Search (Stage A)
- **S06–S12**: Literature and Evidence (Stage B)
- **S13–S20**: Structure and Writing (Stage C)
- **S21–S27**: Submission and Revision (Stage D)
- **Q01–Q06**: Quality Assurance

Each skill is a directory containing:
- `SKILL.md` — Skill specification (purpose, trigger, inputs, outputs, steps, constraints)
- `agents/openai.yaml` — Codex interface definition
- `scripts/` — Optional executable scripts
- `references/` — Domain reference materials
- `assets/` — Static assets
- `examples/` — Example inputs/outputs

### 2. Orchestrator Layer (orchestrator/)
- `state_machine/` — State definitions, transition rules, and gate policies
- `routers/` — Task routing logic
- `planners/` — Execution planning
- `checkpoint_manager/` — Resume and rollback support
- `artifact_registry/` — Artifact tracking and versioning
- `retry_policies/` — Failure handling strategies

### 3. Schema Layer (schemas/)
Cross-skill data contracts ensuring interoperability. Every artifact has a JSON Schema that producers must satisfy and consumers can validate against.

### 4. Configuration Layer (configs/)
- `skills_manifest.json` — Complete skill registry
- `databases.yaml` — Database connection configs
- `journal_sources.yaml` — Journal matching sources and weights
- `ontology/` — Domain ontology mappings

### 5. Templates Layer (templates/)
Reusable templates for skills, cover letters, rebuttal responses, evidence matrices, and journal profiles.

## Data Flow

```
User Input → S01 (Scope) → S02 (Gap) → S03 (Query) → S04 (Retrieve) → S05 (Dedup)
    → [GATE 1: Human Approval]
    → S06 (Benchmark) → S07 (Zotero) → S08 (Metadata) → S09 (Read) → S10 (Evidence) → S11 (Bias) → S12 (Conflict)
    → [GATE 2: Human Approval]
    → S13 (Narrative) → S14 (Outline) → S15 (Figures) → S16–S19 (Write) → S20 (Assemble)
    → [GATE 3: Human Approval]
    → S21 (Journal) → S22 (Style) → S23 (Cover Letter) → S24 (Package)
    → [GATE 4: Human Approval]
    → DONE → (Revision loop: S25 → S26 → S27)
```

## Key Design Decisions

1. **Narrow skills over monolithic agents** — Each skill does one thing well, with clear boundaries.
2. **Schema-first data contracts** — Skills communicate through validated structured artifacts, not ad-hoc text.
3. **Evidence-to-claim traceability** — Q02 ensures every major claim maps through `claim_evidence_graph.json` to evidence units, their fulltext bundle sections, and the aggregated `evidence_matrix`.
4. **Human gates, not human workflows** — Humans only decide at 4 checkpoints; the system does everything else.
5. **Zotero as literature hub** — Metadata-first ingestion with PDF fallback; Zotero collections map to review structure.
6. **Resumable pipeline** — Checkpoint manager enables restart from any completed state.
