# Codex SCI Review Agent 中文文件夹介绍与使用说明

版本：2026-06-30  
适用对象：准备阅读、试用、二次开发或开源分享本项目的使用者  
发布定位：alpha 版技能库与可审计综述写作工作流框架

## 1. 项目一句话说明

`codex-sci-review-agent` 是一个面向 SCI 综述写作的 Codex skills 工作流项目。它把综述写作拆成 27 个业务 skill 和 6 个 QA skill，通过 orchestrator 串联为 4 个阶段、4 个人工 gate、多个 schema 校验和可追溯输出。

它适合做三类事：

- 学习一套“证据可追溯”的综述写作自动化框架。
- 在本地跑离线 deterministic demo，理解完整阶段流转。
- 在配置 PubMed、Zotero 和合法全文来源后，作为真实综述工作流的基础框架继续改造。

它不应该被宣传成“无人审核、自动投稿论文”的工具。项目设计默认保留人工 gate 和证据校验。

## 2. 快速开始

在项目根目录运行：

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
make doctor
make check
```

说明：

- `make doctor`：检查本地配置、输出索引、PubMed/Zotero 配置状态。
- `make check`：运行 repo validator、Python compile check 和测试。
- 干净发布包没有历史 run artifacts，所以第一次 `doctor` 可能提示缺少 `outputs/INDEX.md` 或 latest run；这是正常的。先跑一次 demo 再刷新 outputs 即可。

跑一个离线 deterministic demo：

```bash
.venv/bin/python run_review.py new --topic "ocular surface tight junction barrier integrity"
.venv/bin/python run_review.py outputs
```

带人工 gate 的运行：

```bash
.venv/bin/python run_review.py new --topic "你的综述主题" --human-gates
.venv/bin/python run_review.py status <run_id>
.venv/bin/python run_review.py approve <run_id> GATE_1 --resume
```

## 3. 根目录文件夹介绍

| 路径 | 用途 | 是否建议普通用户修改 |
|---|---|---|
| `.agents/skills/` | 33 个 Codex skill 的主体目录，每个 skill 有自己的 `SKILL.md`、脚本、示例和引用材料。 | 二次开发时修改 |
| `.agents/shared/` | 多个写作类 skill 共用的轻量工具、提示词、rubric 模板。 | 谨慎修改 |
| `configs/` | 数据库、下载策略、QA 策略、重试策略、skill manifest、阈值和 Zotero 示例配置。 | 可按项目调整 |
| `configs/ontology/` | 领域术语/本体配置示例，用于约束不同研究领域的表达和分类。 | 按领域扩展 |
| `data/` | 本地数据入口和外部服务 client，例如 PubMed、PMC、Zotero、PDF 下载与解析工具。 | 配置数据，不提交私有文件 |
| `data/authorized_fulltext/` | 放置你合法获得的 PDF 全文，供 S09 匹配和解析。 | 可放本地 PDF，但不要公开提交 |
| `data/cache/` | 网络下载、PMC/PDF 临时缓存。 | 不建议提交 |
| `data/inputs/` | 可放用户输入材料或项目输入文件。 | 不建议提交私有材料 |
| `data/style_guides/` | 可放期刊风格指南或写作规范材料。 | 可本地使用 |
| `data/zotero_exports/` | 可放 Zotero 导出文件。 | 不建议提交私有文献库 |
| `docs/` | 架构说明、快速开始、skill 索引、失败模式、artifact contract 等文档。 | 可补充 |
| `examples/` | 示例项目或 demo 输入。 | 可扩展 |
| `orchestrator/` | 状态机、artifact registry、checkpoint manager、skill router、runtime v2。 | 核心逻辑，谨慎改 |
| `schemas/` | 各阶段 artifact 的 JSON Schema。skill 之间依赖这些 contract 通信。 | 改 schema 要同步测试 |
| `scripts/` | validator、live smoke、输出管理、DOCX 导出等维护脚本。 | 可按需运行 |
| `templates/` | 新 skill、cover letter、evidence matrix、rebuttal response、target journal profile 模板。 | 可复用 |
| `tests/` | 集成测试、orchestrator 测试、schema contract 测试。 | 改逻辑后必须跑 |
| `artifacts/` | 每次运行产生的版本化结果目录，形如 `run-<timestamp>`。开源包默认不带历史 artifacts。 | 自动生成 |
| `outputs/` | 面向用户的稳定输出索引和 latest 链接。开源包第一次运行后再生成。 | 自动生成 |

## 4. 根目录关键文件介绍

| 文件 | 用途 |
|---|---|
| `README.md` | 英文主说明，包含项目定位、快速开始、架构、命令和 live mode 说明。 |
| `AGENTS.md` | 项目宪法：证据、引用、gate、输出目录、QA 和不可伪造原则。 |
| `Makefile` | 常用命令入口，如 `make check`、`make doctor`、`make live-source-smoke`。 |
| `run_review.py` | 普通用户主要入口，负责 new/status/approve/resume/outputs/doctor 等命令。 |
| `requirements.txt` | Python 依赖列表。 |
| `.env.example` | PubMed、Zotero 等本地环境变量示例，不包含真实密钥。 |
| `LICENSE` | MIT License。 |
| `OPEN_SOURCE_PACKAGE.md` | 本开源导出包的说明：包含什么、排除了什么、如何定位。 |

## 5. Skills 总览

项目共有 33 个 skills：

- S01-S05：选题、问题映射、检索式、检索执行、去重与筛选准备。
- S06-S12：benchmark review、Zotero、PDF 元数据、全文读取、证据矩阵、偏倚评估、共识冲突图。
- S13-S20：叙事主线、大纲、图表计划、各章节写作、参考文献一致性和 claim graph。
- S21-S27：期刊匹配、风格适配、cover letter、投稿包、审稿回复、修订差异、再投稿 readiness。
- Q01-Q06：引用完整性、证据-claim 回链、筛选一致性、结构均衡、图表一致性、期刊合规性。

关键原则：

- 每个 skill 只做一件边界明确的事。
- skill 输出必须落到 schema 能验证的 artifact。
- QA skill 可以阻断下游流程。
- 未知 adapter 失败关闭，不允许静默 stub success。

## 6. 常用命令

| 命令 | 用途 |
|---|---|
| `make doctor` | 快速检查当前环境和配置。 |
| `make check` | 跑 validator、compileall 和测试。 |
| `make regression` | 跑 deterministic happy path 和预期失败场景。 |
| `make ready` | 跑完整本地检查、live source smoke 和 outputs 检查。 |
| `make production-check` | 检查生产模式所需 PubMed/Zotero/全文配置。 |
| `make live-source-smoke` | 用真实 PubMed 做轻量 live source smoke。 |
| `make live-production-check` | 生产模式阈值检查，需要配置外部凭据。 |
| `.venv/bin/python run_review.py outputs` | 刷新并查看稳定输出链接。 |
| `make prune-artifacts` | 只做 dry-run，查看可清理的旧运行目录。 |

## 7. 三种运行模式

| 模式 | 说明 | 适用场景 |
|---|---|---|
| `deterministic` | 离线 fixture-backed 路径，主要验证 artifact chain 和 QA 阻断。 | 新用户试跑、CI、回归测试 |
| `hybrid` | 默认模式，能用 live source 就用，失败时按策略回退。 | 日常探索 |
| `live` | 生产式 live 路径，关键外部步骤失败就关闭。 | 真实综述生产前验证 |

示例：

```bash
.venv/bin/python run_review.py new \
  --mode live \
  --topic "ocular surface tight junction barrier integrity" \
  --pubmed-retmax 25 \
  --max-fulltext 5
```

## 8. 生产模式需要配置什么

生产模式通常需要：

- `NCBI_EMAIL`：PubMed/E-utilities 联系邮箱。
- `NCBI_API_KEY`：可选，但建议配置，避免 PubMed 请求限速。
- `ZOTERO_API_KEY`、`ZOTERO_LIBRARY_ID`、`ZOTERO_LIBRARY_TYPE`：用于 Zotero read/write。
- `data/authorized_fulltext/`：放置你合法获取的 PDF。
- 可选 cookie 文件：用于你已授权的出版商访问场景，不绕过 paywall。

推荐做法：

```bash
cp .env.example .env
cp configs/zotero_credentials.example.yaml \
  configs/zotero_credentials.local.yaml
make production-check
```

不要把 `.env`、`configs/zotero_credentials.local.yaml`、授权 PDF、cookie、Zotero exports 提交到公开仓库。

## 9. 输出在哪里看

每次运行会产生：

- `artifacts/run-<run_id>/run_summary.md`
- `artifacts/run-<run_id>/gate_GATE_*_review.md`
- `artifacts/run-<run_id>/stage-1/`
- `artifacts/run-<run_id>/stage-2/`
- `artifacts/run-<run_id>/stage-3/`
- `artifacts/run-<run_id>/stage-4/`
- `artifacts/run-<run_id>/qa/`

稳定入口在：

- `outputs/INDEX.md`
- `outputs/latest-demo-run`
- `outputs/latest-live-smoke`
- `outputs/latest-submission-package`

“稳定入口”是固定路径，通常由软链接指向当前推荐版本。这样用户不需要记住每次运行的 timestamp。

## 10. 一次真实项目的推荐流程

1. 写清楚综述主题和边界。
2. 运行 `run_review.py new --topic "... " --human-gates`。
3. 在 Gate 1 审核问题、数据库、检索式、纳排标准。
4. 放入合法 PDF 或配置授权全文来源。
5. 在 Gate 2 审核 evidence matrix、bias assessment、conflict clusters。
6. 在 Gate 3 审核 narrative spine、大纲和图表计划。
7. 在 Gate 4 审核目标期刊、风格适配、cover letter 和投稿包。
8. 用 Q01-Q06 结果判断是否可进入人工精修和投稿准备。

## 11. 开源分享注意事项

分享前应确认：

- 不包含 `artifacts/run-*` 中的个人研究输出。
- 不包含投稿包、未发表稿件、授权 PDF 或下载缓存。
- 不包含 `.env`、Zotero credentials、cookie 文件。
- README 明确写出 alpha 定位。
- 使用者知道生产模式需要自己的 PubMed/Zotero/全文配置。

当前导出包已经按这个原则处理：保留 skills、docs、schemas、orchestrator、tests 和示例配置；排除个人产物和本地凭据。

## 12. 最小排错

| 现象 | 常见原因 | 处理 |
|---|---|---|
| `make doctor` 提示 outputs 缺失 | 干净包没有历史 run | 先跑 deterministic demo，再运行 `run_review.py outputs` |
| `production-check` 失败 | 缺 PubMed/Zotero 配置 | 填写 `.env` 和 Zotero local yaml |
| live 模式全文不足 | 没有授权 PDF 或可用 PMC/JATS | 放入合法 PDF，或使用 interactive fulltext 流程 |
| QA 阻断 | 引用、claim、筛选、结构或期刊合规不满足 | 先读对应 `qa/*.json` 和 gate review，再修上游 artifact |
| 测试失败 | 依赖未装完整或改动破坏 contract | 重新安装 requirements，运行 `make check` 定位 |

## 13. 给新用户的最短路径

只想看看项目能不能跑：

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
make check
.venv/bin/python run_review.py new --topic "demo review topic"
.venv/bin/python run_review.py outputs
```

想用于真实综述：

```bash
cp .env.example .env
cp configs/zotero_credentials.example.yaml \
  configs/zotero_credentials.local.yaml
make production-check
.venv/bin/python run_review.py new --topic "你的真实综述主题" --human-gates
```

真实综述不要跳过 human gates。这个项目的价值不是替代判断，而是把判断点、证据来源和失败原因显式保存下来。
