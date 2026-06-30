# For New Users

This repo is a blueprint for a semi-automated review-writing agent. It is not a one-shot polishing prompt.

## What It Runs

Topic -> retrieval -> screening -> Zotero sync -> full-text acquisition -> evidence units -> evidence matrix -> outline -> section writing -> QA -> journal package.

## Minimum Commands

```bash
make doctor
make check
.venv/bin/python run_review.py new --topic "your review topic"
.venv/bin/python run_review.py outputs
```

## Human Work

- Approve or revise Gates with `run_review.py status <run_id>`.
- Add authorized PDFs to `data/authorized_fulltext/` when S09 blocks.
- Read QA findings before treating a draft as submission-ready.

## Local Credentials

Copy `.env.example` to your shell or local environment manager. Do not commit real API keys, Zotero credentials, cookies, or PDFs.
