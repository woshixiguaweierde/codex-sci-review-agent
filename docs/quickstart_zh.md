# 快速开始

## 1. 安装

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
make doctor
make check
```

## 2. 跑一个综述

```bash
.venv/bin/python run_review.py new --topic "你的综述主题"
.venv/bin/python run_review.py outputs
```

需要人工 Gate：

```bash
.venv/bin/python run_review.py new --topic "你的综述主题" --human-gates
.venv/bin/python run_review.py status <run_id>
.venv/bin/python run_review.py approve <run_id> GATE_1 --resume
```

需要全文等待：

```bash
.venv/bin/python run_review.py resume <run_id> --interactive-fulltext --wait-authorized-pdfs 600
```

把你合法获得的 PDF 放进 `data/authorized_fulltext/`。S09 会按 DOI、PMID、source id、标题片段匹配文件名。

## 3. 常用输出

- `artifacts/run-<run_id>/run_summary.md`
- `artifacts/run-<run_id>/gate_GATE_*_review.md`
- `artifacts/run-<run_id>/stage-1/prisma_screening_log.md`
- `artifacts/run-<run_id>/stage-2/evidence_matrix.json`
- `artifacts/run-<run_id>/stage-3/manuscript_full.md`
- `artifacts/run-<run_id>/stage-4/submission_manifest.json`
