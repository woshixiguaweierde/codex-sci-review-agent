# Open Source Package Notes

This folder is a sanitized alpha release of `codex-sci-review-agent`.

## What Is Included

- 33 Codex skills under `.agents/skills/`
- Shared skill utilities under `.agents/shared/`
- Orchestrator, schemas, configs, templates, scripts, tests, and documentation
- MIT license, README, quickstart docs, and example credential templates
- Chinese folder and usage guide: `docs/codex_sci_review_agent_zh_user_guide.docx`

## What Is Not Included

- Local `.env` files or Zotero credentials
- Generated `artifacts/run-*`
- User-facing manuscript packages
- Authorized PDFs, cached downloads, browser cookies, or Zotero exports
- Local Codex state, virtualenv, pytest cache, and Python bytecode

## Quick Start

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
make doctor
make check
```

A clean release folder intentionally has no historical run artifacts. If
`make doctor` reports missing `outputs/INDEX.md`, run the deterministic demo
below and then refresh outputs.

For a deterministic demo:

```bash
.venv/bin/python run_review.py new --topic "ocular surface tight junction barrier integrity"
.venv/bin/python run_review.py outputs
```

For live PubMed/Zotero/full-text mode, configure local credentials first:

```bash
cp .env.example .env
cp configs/zotero_credentials.example.yaml configs/zotero_credentials.local.yaml
make production-check
```

Production mode requires the user's own PubMed contact email, optional NCBI API key, Zotero credentials, and legally obtained full-text PDFs or authorized access.

## Release Positioning

This is suitable as an alpha skill library and auditable workflow framework. It should not be advertised as a fully automatic manuscript submission system. Human review gates and source-backed evidence checks are part of the design.
