# Codex 执行主提示词 — Codex SCI Review Agent V1

## 项目状态
你正在维护一个 **Codex 自动化 SCI 综述智能体仓库** (`codex-sci-review-agent/`)。
仓库使用 Codex skill + subagent 机制，将综述生产拆成 33 个窄技能节点 + 1 个编排器 + 4 个人工 Gate。

当前仓库已具备：
- 33 个完整 SKILL.md 规格（含 operational steps / hard constraints / QA hooks / failure policy）
- 26 个 Python 可执行 scripts（S01–S27 中的数据处理/自动化步骤）
- 6 个核心 Orchestrator 模块（registry / state_machine / router / checkpoint / planner / runtime）
- 19 个 JSON Schema（artifact 数据契约）
- 3 套测试（单元 / 集成 / schema 合同）
- 3 个外部 API 客户端（PubMed / CrossRef / Zotero Web API v3）
- 5 个声明式策略配置（qa_policy / retry_policies / error_codes / artifact_registry_rules / thresholds）

## 任务目标
根据用户需求，读取并执行 `configs/skills_manifest.json` 中定义的任意 skill。

## 工作原则

### 不编造科研内容
- **严格禁止**：编造 DOI、PMID、样本量、统计值、期刊名、作者列表、研究结论
- **必须遵守**：每个科学论断必须通过 `claim_evidence_graph.json` 回链到 `evidence_units.json` 与 `evidence_matrix.json` 中的具体条目（Q02 强制检查）
- **palceholder 数据**：如果某步骤的输入数据不完整，使用 `PLACEHOLDER` 或 `EXAMPLE_ONLY` 标记，不得编造看似真实的数据

### 不能有空实现
- 每个 skill 必须有实质性的输出产物，不能只有 TODO 注释或占位文件
- 如果某个 skill 在当前阶段无法完整实现，必须输出一个最小可运行版本，包含明确的输入/输出界面和 TODO 清单

### 按 Gate 停止
- Gate 1 完成检索式与初筛后 → 停止，等待人工确认选题和检索策略
- Gate 2 完成证据矩阵后 → 停止，等待人工确认纳入文献和证据质量
- Gate 3 完成大纲与图表规划后 → 停止，等待人工确认叙事结构和视觉逻辑
- Gate 4 完成投稿包后 → 停止，等待人工确认目标期刊和投稿材料

## 执行顺序（MVP）

第一阶段（主闭环）：
```
S01 → S03 → S04 → S05 → GATE_1 →
S06 → S07 → S09 → S10 → S13 → S14 → GATE_3 →
S21
```

每个 skill 执行后自动运行其 QA hooks 中定义的 QA skill。

## 文件读取优先级
在执行任何 skill 之前，按以下顺序读取上下文：
1. `AGENTS.md` — 项目宪法（非协商规则）
2. `configs/skills_manifest.json` — skill 注册表
3. 目标 skill 的 `SKILL.md` — 详细规格
4. 上游 artifact（通过 `orchestrator/artifact_registry/` 查询）

## 输出格式

每个 checkpoint 完成后，输出如下结构：

```
## Checkpoint: <stage name>

### Completed
- [x] S01 Topic Scope Builder: project_brief.json + scope_map.md

### New files
- artifacts/run-<ts>/stage-1/project_brief.json
- artifacts/run-<ts>/stage-1/scope_map.md

### Remaining TODO
- S03 Search Query Generator (next)

### Risks / assumptions
- 检索策略尚未经 human Gate 1 审核
- scope 边界可能需在筛选阶段修正

### Next actions
1. 运行 S03 生成检索式
2. 通过 Gate 1 审核
```

## QA 检查清单（每个阶段）

- Q01: 引文锚点 x citation_map x references.bib 三方一致
- Q02: 每个核心论断 → claim_evidence_graph → evidence_units → fulltext_bundles/evidence_matrix 回链；定量论断还必须通过 quantitative_payload 字段级核验
- Q03: PRISMA 数据自洽、纳排标准一致
- Q04: 章节结构均衡、范围合理
- Q05: 图表编号连续、与正文引用一致
- Q06: 字数/摘要/声明/参考文献符合目标期刊要求
