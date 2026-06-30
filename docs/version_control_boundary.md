# Version Control Boundary

This project uses one Git repository. In this document, `<repo-root>/` means
the checkout root on your machine.

The runnable review automation project lives inside:

`codex-sci-review-agent/`

## Tracked

- Project entry docs: top-level `README.md`, top-level `AGENTS.md`
- Review automation code: `run_review.py`, `orchestrator/`, `data/`, `scripts/`
- Skill contracts and examples: `.agents/`
- Schemas, configs, templates, tests, docs
- Output map docs: `codex-sci-review-agent/outputs/INDEX.md`, `outputs/README.md`

## Ignored

- Python/local runtime state: `.venv/`, `__pycache__/`, `.pytest_cache/`
- Codex local state: `.codex/`
- Run artifacts: `codex-sci-review-agent/artifacts/run-*/`
- Generated submission packages: `codex-sci-review-agent/submission_package_*/`
- Local output symlinks: `codex-sci-review-agent/outputs/latest-*`, `outputs/working-submission-folder`
- Local data caches, Zotero exports, credentials, secrets
- Authorized full-text PDFs under `data/authorized_fulltext/`

## Rule

Commit the machinery, not the generated manuscript output.

When a run produces useful manuscripts or packages, keep them discoverable
through `outputs/INDEX.md` and local `outputs/latest-*` links instead of adding
the generated files to Git. Use `make refresh-outputs` after manual runs and
`make prune-artifacts` to preview old run directories before deleting them.
