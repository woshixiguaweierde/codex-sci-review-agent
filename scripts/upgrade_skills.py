#!/usr/bin/env python3
"""
SKILL.md 升级脚本 — 将全部 33 个 skill 的 SKILL.md 重写为 V4 增强模板。

基于 templates/SKILL.md.template (18-section 结构) + configs/skills_manifest.json
为每个 skill 生成统一规范的 SKILL.md。
"""

import json, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

TEMPLATE_PATH = REPO_ROOT / "templates" / "SKILL.md.template"
MANIFEST_PATH = REPO_ROOT / "configs" / "skills_manifest.json"
SKILLS_ROOT = REPO_ROOT / ".agents" / "skills"

# --- Skill-specific enriched data (not in manifest) ---

ENRICHED: dict[str, dict] = {
    "S01": {
        "role_zh": "研究选题与范围界定",
        "skill_type": "business",
        "stage_context": "项目启动阶段——将用户的自然语言研究方向转化为结构化的问题空间和项目边界",
        "output_form": "project_brief.json (结构化项目定义) + scope_map.md (范围地图)",
        "downstream_value": "为 S02 提供选题基础，为 S03 提供检索范围，为 Gate 1 审核提供审题依据",
        "scope_in": "PICO 要素提取、综述类型判定、范围边界划定、核心问题表述",
        "scope_out_1": "检索式编写（那是 S03 的职责）",
        "scope_out_2": "文献检索执行（那是 S04 的职责）",
        "domain_constraints": "- 不在未阅读文献的情况下声称 gap 存在——scope 不等于 gap\n- 不错把'想做的方向'当'可综述的问题'：必须有足够文献密度支撑才标记为 core\n- 不能跳过 review_type 决策直接使用默认值",
        "domain_failure": "若用户输入不足以提取 PICO 四要素中至少两项，停止并要求用户补充",
        "optional_inputs": "- 用户提供的种子文献（PMID/DOI 列表）\n- 已知的高被引文献",
        "stage_dir": "stage-1",
        "examples": "__LAZY__",
    },
    "S02": {
        "role_zh": "研究空白与选题池识别",
        "skill_type": "business",
        "stage_context": "选题阶段——在项目边界确定后，识别可写的综述角度和研究空白",
        "output_form": "candidate_questions.csv (候选问题池) + gap_map.md (空白地图)",
        "downstream_value": "为人类在 Gate 1 提供选题决策依据，避免'与已有综述撞车'",
        "scope_in": "种子文献分析、候选问题生成、gap 可视化",
        "scope_out_1": "检索式编写（那是 S03 的职责）",
        "scope_out_2": "证据质量评估（那是 S11 的职责）",
        "domain_constraints": "- 不对不存在的文献声明 gap——每个 gap 必须有种子文献作为来源\n- 不对文献量极少的 niche 话题给高分\n- 不编造种子文献的 DOI/PMID",
        "domain_failure": "若最高分候选问题 total_score < 10（总分 20），提示用户研究方向可能需要调整",
        "optional_inputs": "- 用户指定的候选角度偏好",
        "stage_dir": "stage-1",
        "examples": "",
    },
    "S03": {
        "role_zh": "多数据库检索式生成",
        "skill_type": "business",
        "stage_context": "检索准备阶段——将科学问题翻译为数据库可执行的检索式",
        "output_form": "search_plan.json + db_queries/*.txt (各数据库独立查询文件)",
        "downstream_value": "为 S04 提供可执行的检索指令，为 Gate 1 审核提供检索策略",
        "scope_in": "关键词树构建、多数据库语法适配、敏感度/特异度平衡、检索式输出",
        "scope_out_1": "实际执行检索（那是 S04 的职责）",
        "scope_out_2": "去重与筛选（那是 S05 的职责）",
        "domain_constraints": "- 不能对数据库特有的语法字段做跨库复制粘贴\n- 不能以'太复杂'为由跳过某个数据库\n- 不在检索式中使用品牌名或未定义的缩写",
        "domain_failure": "若所有数据库的预估返回均 <20 条，停止并提示问题范围可能过窄",
        "optional_inputs": "- 用户提供的已知检索式模板\n- 领域专家建议的额外关键词",
        "stage_dir": "stage-1",
        "examples": "",
    },
    "S04": {
        "role_zh": "多数据库检索执行",
        "skill_type": "business",
        "stage_context": "检索执行阶段——根据检索式执行多数据库查询并导出原始结果",
        "output_form": "retrieval_manifest.json + raw_exports/* (RIS/BibTeX/CSV 原始导出)",
        "downstream_value": "为 S05 提供去重原料，为 PRISMA 流程图提供各数据库命中数",
        "scope_in": "逐库 API 检索、原始导出保存、检索执行记录",
        "scope_out_1": "去重与筛选（那是 S05 的职责）",
        "scope_out_2": "全文获取与存储（那是 S07 的职责）",
        "domain_constraints": "- 不对原始导出做任何过滤、去重、筛选\n- 不因某数据库无法 API 访问而跳过——必须提供手动导出指南\n- 不在检索执行前后修改 search_plan 中的查询字符串",
        "domain_failure": "若所有数据库返回 0 结果，停止并建议重新审视 search_plan",
        "optional_inputs": "- PubMed API key (提高速率限制)\n- 机构订阅的数据库访问凭据",
        "stage_dir": "stage-1",
        "examples": "",
    },
    "S05": {
        "role_zh": "文献去重与初筛准备",
        "skill_type": "business",
        "stage_context": "检索后处理阶段——合并多数据库结果、去重、标准化、生成初筛包",
        "output_form": "master_records.csv + screening_pack.csv + prisma_seed.json",
        "downstream_value": "为 Gate 1 审核提供初筛材料，为 S06 提供 master_records",
        "scope_in": "多格式解析、多轮去重、字段标准化、PRISMA 数据种子",
        "scope_out_1": "全文筛选（那是人机协同在 Gate 1 后的工作）",
        "scope_out_2": "全文精读（那是 S09 的职责）",
        "domain_constraints": "- 不自动合并 potential_duplicate——必须保留供人工审核\n- 不删除任何 raw_exports 文件\n- 去重逻辑必须可复现",
        "domain_failure": "若 master_records.csv 为空，致命错误 → BLOCKED",
        "optional_inputs": "- 之前运行的 dedup_report.md（增量去重）",
        "stage_dir": "stage-1",
        "examples": "",
    },
    "S06": {
        "role_zh": "对标综述库建立",
        "skill_type": "business",
        "stage_context": "文献分析阶段——识别已有综述，建立对标库，为差异化定位提供依据",
        "output_form": "benchmark_reviews.csv + benchmark_notes.md",
        "downstream_value": "为 S13 叙事设计提供差异化策略，避免重复已有综述",
        "scope_in": "综述识别、标杆选定、差异化分析",
        "scope_out_1": "原始研究质量评估（那是 S11 的职责）",
        "scope_out_2": "全文精读（那是 S09 的职责）",
        "domain_constraints": "- 不为了'显示差异化'而贬低已有综述\n- 不将非综述文献误标为 benchmark\n- benchmark 选择必须有期刊/年份/覆盖度的多样性",
        "domain_failure": "若找到相关综述 <3 篇 → warning，可能意味着该领域新或范围过窄",
        "optional_inputs": "- 用户提供的已知关键综述列表",
        "stage_dir": "stage-2",
        "examples": "",
    },
    "S07": {
        "role_zh": "Zotero 文献中台入库",
        "skill_type": "business",
        "stage_context": "文献管理阶段——将检索结果批量导入 Zotero，建立 collections 层级",
        "output_form": "zotero_sync_report.json + collection_map.yaml + zotero_import.ris",
        "downstream_value": "为 S09 提供全文获取索引，为 S20 提供参考文献元数据",
        "scope_in": "RIS 批量导入、collections 层级建立、附件映射",
        "scope_out_1": "PDF 元数据识别（那是 S08 的备通道职责）",
        "scope_out_2": "全文精读（那是 S09 的职责）",
        "domain_constraints": "- 主通道优先：优先使用 RIS/BibTeX 元数据导入，不依赖 PDF 文件来判定文献身份\n- 不乱建 collection——层级必须标准化\n- 不覆盖已有 Zotero 库中的条目——新增前检查是否存在",
        "domain_failure": "若 Zotero API 不可用 → 降级为离线 RIS 模式，生成手动导入指南，不阻塞",
        "optional_inputs": "- Zotero API key + library ID\n- 已有 Zotero 库的基线导出",
        "stage_dir": "stage-2",
        "examples": "",
    },
    "S08": {
        "role_zh": "PDF 元数据兜底修复",
        "skill_type": "business",
        "stage_context": "数据修复阶段——对历史 PDF 或元数据缺失条目进行 CrossRef/标题交叉查询修复",
        "output_form": "metadata_resolution_report.json + fixed_items.csv",
        "downstream_value": "提高 Zotero 库的元数据完整性，减少下游引用错误",
        "scope_in": "DOI 交叉查询、标题匹配、元数据补全",
        "scope_out_1": "主通道文献导入（那是 S07 的职责）",
        "scope_out_2": "文献内容评价（那是 S09 的职责）",
        "domain_constraints": "- 不将 PDF 元数据识别作为主导入通道\n- 不覆盖已存在的更高质量元数据\n- 不过度信任 PDF 元数据识别结果——必须交叉验证",
        "domain_failure": "若 total unresolved > 30% → warning，但不阻断流水线",
        "optional_inputs": "- CrossRef polite email (提高 API 速率)\n- Zotero 本地库路径",
        "stage_dir": "stage-2",
        "examples": "",
    },
    "S09": {
        "role_zh": "全文精读与 study cards 生成",
        "skill_type": "business",
        "stage_context": "文献精读阶段——对纳入文献进行结构化全文精读，产出一篇一卡",
        "output_form": "study_cards/*.json + reading_notes/*.md",
        "downstream_value": "为 S10 证据矩阵提供结构化原料",
        "scope_in": "全文获取、结构化精读、study card 模板填充",
        "scope_out_1": "证据矩阵构建（那是 S10 的职责）",
        "scope_out_2": "偏倚风险评估（那是 S11 的职责）",
        "domain_constraints": "- 不对原文未提供的数据做任何推断\n- 区分'作者说了什么'与'数据显示了什么'\n- 不将动物实验结果直接陈述为人类临床事实",
        "domain_failure": "若 study_cards 完成率 <70% 纳入文献 → warning",
        "optional_inputs": "- Sci-Hub / Unpaywall 访问策略配置\n- 机构图书馆代理设置",
        "stage_dir": "stage-2",
        "examples": "",
    },
    "S10": {
        "role_zh": "证据矩阵构建——论证中台",
        "skill_type": "business",
        "stage_context": "证据整合阶段——将所有 study cards 标准化、去冲突，构建统一的证据矩阵",
        "output_form": "evidence_matrix.csv + evidence_matrix.json + evidence_extraction_log.md",
        "downstream_value": "作为整个综述的'论证中台'，S13-S19 所有写作 skill 均从证据矩阵取数",
        "scope_in": "术语标准化、study card 行转换、冲突检测、质量评分",
        "scope_out_1": "偏倚风险评估（那是 S11 的职责）",
        "scope_out_2": "叙事设计（那是 S13 的职责）",
        "domain_constraints": "- 不编造任何 quantitative data\n- 不做跨研究'假共识'——三篇研究方向类似但模型不同，不能直接拼成'一致显示'\n- 同一 DOI 的不同 study cards 合并前必须人工确认",
        "domain_failure": "若字段完整度 <50% → warning，block 下游写作 skill",
        "optional_inputs": "- 领域本体文件（configs/ontology/*.yaml）",
        "stage_dir": "stage-2",
        "examples": "",
    },
    "S11": {
        "role_zh": "偏倚风险与证据等级评估",
        "skill_type": "business",
        "stage_context": "证据质量评估阶段——对每项研究使用标准化工具评估偏倚风险和证据等级",
        "output_form": "bias_assessment.csv + evidence_level.yaml + bias_assessment_rationale.md",
        "downstream_value": "为 S12 共识地图提供权重信息，为 S19 讨论章节提供局限性清单",
        "scope_in": "评估工具选择、逐域评分、证据等级分类",
        "scope_out_1": "证据冲突解决（那是 S12 的职责）",
        "scope_out_2": "研究设计质量的主观判断（严格按评估工具执行）",
        "domain_constraints": "- 不在 methods 信息不足时评估为 low risk——只能为 unclear\n- 不为了'让综述看起来更好'而降级评估标准的严格度\n- 不将动物实验的结论直接映射到临床证据等级",
        "domain_failure": "若 >50% 的文献无法完成评估 → warning，建议回顾 S09 精读质量",
        "optional_inputs": "- 用户指定的评估工具偏好（如 ROBINS-I 代替 NOS）",
        "stage_dir": "stage-2",
        "examples": "",
    },
    "S12": {
        "role_zh": "证据共识与冲突地图",
        "skill_type": "business",
        "stage_context": "证据综合分析阶段——绘制共识区域、冲突簇和知识空白",
        "output_form": "consensus_map.md + conflict_clusters.json",
        "downstream_value": "为 S13 叙事设计提供论证基础，为 S19 讨论提供冲突清单",
        "scope_in": "按子问题分组、共识/冲突/空白分类、冲突解释假说生成",
        "scope_out_1": "原始数据提取（那是 S10 的职责）",
        "scope_out_2": "写作（那是 S16-S19 的职责）",
        "domain_constraints": "- 不做'选边站'——冲突存在时如实呈现\n- 不把'大多数动物实验都显示 X'等同于'临床证据支持 X'\n- 不在 consensus_map 中使用'proves''definitively shows'",
        "domain_failure": "若某子问题仅有负面或无证据 → 标记为 gap，不强行编造共识",
        "optional_inputs": "- 领域专家提供的竞争性假说列表",
        "stage_dir": "stage-2",
        "examples": "",
    },
    "S13": {
        "role_zh": "综述叙事主线设计",
        "skill_type": "business",
        "stage_context": "叙事架构阶段——基于证据共识/冲突图，设计贯穿全文的论证逻辑链",
        "output_form": "narrative_spine.md + thesis_map.json",
        "downstream_value": "为 S14 大纲提供叙事骨架，确保综述'有论点而非堆文献'",
        "scope_in": "叙事策略选择、central thesis 提炼、论点-证据映射",
        "scope_out_1": "章节大纲生成（那是 S14 的职责）",
        "scope_out_2": "实际写作（那是 S16-S19 的职责）",
        "domain_constraints": "- 叙事主线不能与证据矩阵脱节——每个论点必须有 evidence 锚\n- 不能为了'故事好听'而忽略/淡化矛盾证据\n- 不能在 weak evidence 的基础上写 strong claims",
        "domain_failure": "若 central thesis 无法形成（证据过于零散）→ 标记 narrative_readiness: low",
        "optional_inputs": "- 用户指定的叙事风格偏好",
        "stage_dir": "stage-3",
        "examples": "",
    },
    "S14": {
        "role_zh": "章节大纲架构设计",
        "skill_type": "business",
        "stage_context": "结构设计阶段——将叙事主线转化为可执行的章节树",
        "output_form": "outline_graph.json + outline.md",
        "downstream_value": "为 S15 图表规划提供章节框架，为 S16-S19 写作提供精准蓝图",
        "scope_in": "章节框架选择、逐章目标定义、层级均衡检查",
        "scope_out_1": "图表内容创作（那是 S15 的职责）",
        "scope_out_2": "实际写作（那是 S16-S19 的职责）",
        "domain_constraints": "- 不允许'然后我们讨论 X'的无逻辑章节排序\n- 不允许章节标题模糊——必须具体\n- 章节字数分配必须合理（不允许 introduction 占 40% 总字数）",
        "domain_failure": "若某章 must_answer 无法由现有证据覆盖 → 标记 evidence_gap",
        "optional_inputs": "- 目标期刊的章节结构要求",
        "stage_dir": "stage-3",
        "examples": "",
    },
    "S15": {
        "role_zh": "图表系统与视觉论证规划",
        "skill_type": "business",
        "stage_context": "视觉设计阶段——规划综述的图表系统，确保图表服务论证",
        "output_form": "figure_table_plan.xlsx + visual_claim_map.json + figure_descriptions/*.md",
        "downstream_value": "为 S17-S20 提供图表引用锚点，确保图表与正文论证一致",
        "scope_in": "图表类型选择、视觉论证路径、图表-论点映射",
        "scope_out_1": "实际绘图（由人类或制图工具执行）",
        "scope_out_2": "图表数据的原始提取（来自 S10 evidence_matrix）",
        "domain_constraints": "- 不规划无数据来源的图——每张图必须有具体的 evidence matrix 条目支撑\n- 不规划重复/冗余的图——每张图/表在论证中有独特功能\n- 图题不使用模糊词",
        "domain_failure": "若图表总数 <3 → warning",
        "optional_inputs": "- 目标期刊的图表数量限制和格式要求",
        "stage_dir": "stage-3",
        "examples": "",
    },
    "S16": {"role_zh": "引言与背景章节写作", "skill_type": "business", "stage_context": "写作阶段——撰写引言与背景", "output_form": "01_introduction.md", "downstream_value": "为整篇综述奠定基调、建立重要性、明确范围", "scope_in": "Establish importance → Identify gap → State scope → Outline structure", "scope_out_1": "主体章节写作（那是 S17-S18 的职责）", "scope_out_2": "证据提取（那是 S09-S10 的职责）", "domain_constraints": "- 引言中的每项事实声明必须可追溯到 evidence_matrix\n- 不在引言中声称'first'或'most comprehensive'除非 S06 确认\n- 不引用未入库的文献", "domain_failure": "引言字数 <500 或 >2000 → warning", "optional_inputs": "- 目标期刊的引言字数限制", "stage_dir": "stage-3", "examples": ""},
    "S17": {"role_zh": "机制与核心主题章节写作", "skill_type": "business", "stage_context": "写作阶段——撰写机制/主题核心章节", "output_form": "02_mechanisms.md + 03_themes.md", "downstream_value": "为整篇综述提供核心论证内容", "scope_in": "章节级论证设计、段落级 synthesis、证据强度标注、图表引用", "scope_out_1": "引言写作（那是 S16 的职责）", "scope_out_2": "讨论写作（那是 S19 的职责）", "domain_constraints": "- 禁止串行摘要——每段必须综合多篇文献\n- 每次提到研究结论时必须标注是'数据显示'还是'作者认为'\n- 不对动物实验数据使用'proves'", "domain_failure": "段落连续 3 段以上为单文献串行 → 返回重写", "optional_inputs": "- 目标期刊的引用风格要求", "stage_dir": "stage-3", "examples": ""},
    "S18": {"role_zh": "临床转化与启示章节写作", "skill_type": "business", "stage_context": "写作阶段——撰写临床转化意义", "output_form": "04_translation.md", "downstream_value": "桥接基础研究与临床应用", "scope_in": "转化维度梳理、桥接写作、转化障碍讨论", "scope_out_1": "机制详述（那是 S17 的职责）", "scope_out_2": "新临床数据的原始提取（来自 S10 evidence_matrix）", "domain_constraints": "- 不基于纯动物实验数据声称临床治疗效果\n- 不推荐未经批准的药物/疗法\n- 不在缺乏人类证据时使用'promising therapy'等过度乐观语言", "domain_failure": "若该领域完全无临床转化证据 → 章节缩短为简短讨论（~500 词）", "optional_inputs": "- ClinicalTrials.gov 相关试验数据", "stage_dir": "stage-3", "examples": ""},
    "S19": {"role_zh": "讨论、局限与展望写作", "skill_type": "business", "stage_context": "写作阶段——撰写讨论与局限章节", "output_form": "05_discussion.md + 06_limitations_future.md", "downstream_value": "提炼高层次洞察、诚实讨论局限、提出未来方向", "scope_in": "核心发现综合、与标杆综述比较、局限性分类讨论、未来方向建议", "scope_out_1": "新数据呈现（讨论基于已呈现的证据）", "scope_out_2": "新引用文献的添加（统一由 S20 管理）", "domain_constraints": "- 不粉饰局限性——讨论中的 limitation 必须诚实、具体\n- 不在讨论中引入新的数据/发现\n- 对未来方向的建议必须基于具体的 gaps，不凭空编造", "domain_failure": "limitations 段 <300 词 → 不充分，返回扩展", "optional_inputs": "- 领域专家提供的局限性补充意见", "stage_dir": "stage-3", "examples": ""},
    "S20": {"role_zh": "整稿合并与引用一致性组装", "skill_type": "business", "stage_context": "组装阶段——合并所有章节、建立 citation_map、生成参考文献", "output_form": "manuscript_full.md + references.bib + citation_map.json", "downstream_value": "为 Gate 3 审核提供完整稿件，为 S21 选刊提供完整手稿", "scope_in": "章节合并、引文锚点标准化、参考文献列表生成、交叉引用一致性检查", "scope_out_1": "章节内容修改（那是各写作 skill 的职责）", "scope_out_2": "期刊格式适配（那是 S22 的职责）", "domain_constraints": "- 不编造参考文献——所有引用必须来自 Zotero 库或 evidence_matrix\n- 不留下未解析的 citation anchor\n- 不引用未经 S07 入库的文献", "domain_failure": "citation_map 中存在 unresolved 条目 → 返回补全元数据", "optional_inputs": "- 目标期刊的参考文献格式要求", "stage_dir": "stage-3", "examples": ""},
    "S21": {"role_zh": "目标期刊匹配与推荐", "skill_type": "business", "stage_context": "投稿准备阶段——基于手稿特征匹配最合适的目标期刊", "output_form": "journal_fit_report.json + target_journals.csv", "downstream_value": "为 Gate 4 提供选刊依据，避免 desk reject", "scope_in": "手稿特征提取、候选期刊筛选、多维 fit 评分、推荐理由生成", "scope_out_1": "期刊格式适配（那是 S22 的职责）", "scope_out_2": "投稿信撰写（那是 S23 的职责）", "domain_constraints": "- 不推荐不发表 unsolicited review 的期刊\n- 不虚构期刊的 scope 或 article type 要求\n- 不编造影响因子", "domain_failure": "若最高 overall_score < 5.0 → 提示手稿可能不够成熟", "optional_inputs": "- 用户指定的期刊偏好列表或避开列表", "stage_dir": "stage-4", "examples": ""},
    "S22": {"role_zh": "期刊风格适配与润色", "skill_type": "business", "stage_context": "投稿准备阶段——按目标期刊指南调整格式和语言风格", "output_form": "manuscript_journalized.md + style_adaptation_log.md", "downstream_value": "确保投稿稿符合期刊 submission guidelines，降低 desk reject 风险", "scope_in": "摘要结构适配、参考文献格式转换、字数调整、语言风格微调", "scope_out_1": "选刊决策（那是 S21 的职责）", "scope_out_2": "科学内容修改（格式修改不改变科学内容）", "domain_constraints": "- 不改变科学内容——只改格式和措辞风格\n- 不删除任何引用——字数压缩时不能靠砍参考文献\n- 不编造期刊要求——不知道就标注 unclear_from_guidelines", "domain_failure": "字数超出 20% 以上 → warning", "optional_inputs": "- 目标期刊的 LaTeX/Word 模板", "stage_dir": "stage-4", "examples": ""},
    "S23": {"role_zh": "投稿信撰写", "skill_type": "business", "stage_context": "投稿准备阶段——生成专业、具体、克制的 Cover Letter", "output_form": "cover_letter.md", "downstream_value": "为编辑提供手稿背景和期刊适配理由", "scope_in": "背景段撰写、创新点提炼、期刊适配陈述、声明段生成", "scope_out_1": "手稿科学内容编写（那是 S16-S19 的职责）", "scope_out_2": "投稿包组装（那是 S24 的职责）", "domain_constraints": "- 不虚假宣称'first'或'most comprehensive'——除非 S06 确认\n- 不声称'all authors approved'如果这是自动生成的\n- 不长篇引用文献——cover letter 不是 mini-review", "domain_failure": "cover_letter > 800 词 → 精简", "optional_inputs": "- 通讯作者的联系信息", "stage_dir": "stage-4", "examples": ""},
    "S24": {"role_zh": "投稿包组装与提交清单", "skill_type": "business", "stage_context": "投稿准备阶段——组装完整的投稿材料包", "output_form": "submission_package/ + submission_manifest.json", "downstream_value": "确保投稿材料齐套，避免因缺材料被 desk reject", "scope_in": "文件格式标准化、命名规范、要素齐套检查、提交清单生成", "scope_out_1": "图表创作（那是人类或制图工具的职责）", "scope_out_2": "期刊合规检查（那是 Q06 的职责）", "domain_constraints": "- 不提交任何未经 Q01–Q06 QA 检查的产物\n- 图表不能是低分辨率截图——必须有可出版的源文件\n- submission_manifest 必须如实反映实际文件状态", "domain_failure": "缺少必要文件 → 停止，列出缺失项", "optional_inputs": "- 目标期刊的在线投稿系统 URL", "stage_dir": "stage-4", "examples": ""},
    "S25": {"role_zh": "审稿意见逐条回应", "skill_type": "business", "stage_context": "返修阶段——解析审稿意见，逐条生成专业回复", "output_form": "response_letter.md + rebuttal_matrix.csv", "downstream_value": "为返修提交提供逐点闭环的 response letter", "scope_in": "审稿意见解析、逐条回应生成、rebuttal matrix 构建", "scope_out_1": "手稿修订内容的实际撰写（那是人类的工作）", "scope_out_2": "返修包格式检查（那是 S27 的职责）", "domain_constraints": "- 不遗漏任何评论——每条 reviewer comment 必须有回应\n- 不在 response 中编造修改——声称的每处修改必须在 manuscript_new 中真实存在\n- 不对 reviewer 使用负面/防御性语言", "domain_failure": "某条评论无法理解 → 在 response 中礼貌请教 clarification", "optional_inputs": "- 编辑决定信文本", "stage_dir": "stage-4", "examples": ""},
    "S26": {"role_zh": "修订差异映射与一致性验证", "skill_type": "business", "stage_context": "返修阶段——对比新旧手稿，确保 rebuttal 声称的修改已在正文中体现", "output_form": "revision_diff_report.md + changed_claims.json", "downstream_value": "防止'rebuttal 说了改了但正文没改'的灾难性投稿错误", "scope_in": "文本差异检测、rebuttal-文本一致性校验、引文漂移检查", "scope_out_1": "审稿回应内容撰写（那是 S25 的职责）", "scope_out_2": "返修包最终检查（那是 S27 的职责）", "domain_constraints": "- 不将纯格式变动标记为内容修改\n- 不因为检测到多处修改就降低匹配精度\n- 不在 diff 报告中做科学判断——只记录文本变化", "domain_failure": "unmatched_change 或 content_mismatch 数量 > 0 → critical", "optional_inputs": "- 期刊要求的 tracked-changes 版本", "stage_dir": "stage-4", "examples": ""},
    "S27": {"role_zh": "返修包就绪终检", "skill_type": "business", "stage_context": "返修提交前阶段——执行最终的全面检查", "output_form": "resubmission_readiness.json + final_checklist.md", "downstream_value": "返修提交前的最后一道防线", "scope_in": "全量 QA 重跑、审稿意见闭环验证、文件完整性确认", "scope_out_1": "审稿回应或手稿修订的实际执行（那是 S25-S26 的职责）", "scope_out_2": "投稿系统操作（那是人类的工作）", "domain_constraints": "- overall_readiness = not_ready 时，不允许进入提交流程\n- Q06 或其他 QA 有 critical failure 时，自动设为 not_ready", "domain_failure": "若 major issues 存在 → overall_readiness = major_issues → 需人类决定是否提交", "optional_inputs": "- 目标期刊的返修提交网址", "stage_dir": "stage-4", "examples": ""},
}

# QA skills enriched data
QA_ENRICHED = {
    "Q01": {"role_zh": "引文完整性自动审计", "skill_type": "qa", "stage_context": "QA 阶段——在涉及引用合并或投稿包生成后自动执行", "output_form": "qa_citation_integrity.json", "downstream_value": "防止悬空引用和参考文献列表不一致", "scope_in": "引文锚点提取、锚点-条目映射、参考文献列表校验、重复检测", "scope_out_1": "引用内容的科学准确性（那是 Q02 的职责）", "scope_out_2": "参考文献格式（那是 Q06 的职责）", "domain_constraints": "- 不因 minor 格式问题就 fail——区分语义错误与格式问题\n- 不自动修改引用——Q01 只报告问题", "domain_failure": "fail → block 下游投稿包生成", "optional_inputs": "- 目标期刊的参考文献格式规则", "stage_dir": "qa", "examples": ""},
    "Q02": {"role_zh": "证据-论断回链验证——核心 QA", "skill_type": "qa", "stage_context": "QA 阶段——在形成问题、证据矩阵或章节草稿后自动执行", "output_form": "qa_evidence_claim.json", "downstream_value": "阻断无证据支撑的论断进入手稿，防止幻觉", "scope_in": "科学论断提取、证据矩阵回链匹配、严重度分级", "scope_out_1": "data extraction accuracy（那是 S10 的职责）", "scope_out_2": "study methodology quality（那是 S11 的职责）", "domain_constraints": "- 不因'证据在别的文献里可能有'而放行——Q02 只看 evidence_matrix 中有没有\n- 不将 partial_match 升级为 exact_match", "domain_failure": "若发现任何 critical 等级的 claim-evidence 不匹配 → block", "optional_inputs": "- 额外的验证文本（非手稿正文，如 response letter）", "stage_dir": "qa", "examples": ""},
    "Q03": {"role_zh": "筛选一致性自动审计", "skill_type": "qa", "stage_context": "QA 阶段——在初筛包生成后自动执行", "output_form": "qa_screening_consistency.json", "downstream_value": "保证检索筛选的透明性和可复现性", "scope_in": "PRISMA 计数自洽、去重抽样复核、纳排标准一致性", "scope_out_1": "筛选决策的具体内容（那是人类的工作）", "scope_out_2": "检索策略质量（那是 Gate 1 的职责）", "domain_constraints": "- 不修改 screening decisions——Q03 只审计\n- 不在抽样审计中使用模糊判断——必须给出明确证据", "domain_failure": "纳排标准被系统性违反 → fail", "optional_inputs": "- 完整筛选决策的 CSV 导出", "stage_dir": "qa", "examples": ""},
    "Q04": {"role_zh": "结构均衡自动审计", "skill_type": "qa", "stage_context": "QA 阶段——在 project_brief 或 outline 生成后自动执行", "output_form": "qa_structure_balance.json", "downstream_value": "确保综述结构比例合理，无塌陷或失控章节", "scope_in": "范围宽窄评估、章节树均衡度、篇幅均衡度、主题覆盖完整度", "scope_out_1": "章节内容的科学质量（那是 Gate 3 的职责）", "scope_out_2": "引文一致性（那是 Q01 的职责）", "domain_constraints": "- 不自动修改大纲或文本——Q04 只报告结构问题\n- 不在 scope 还未定义时对章节做均衡判断", "domain_failure": "核心 must_answer 缺失或 >3 个章节严重失衡 → fail", "optional_inputs": "- 目标期刊的章节结构要求", "stage_dir": "qa", "examples": ""},
    "Q05": {"role_zh": "图表一致性自动检查", "skill_type": "qa", "stage_context": "QA 阶段——在 figure_table_plan 生成后自动执行", "output_form": "qa_visual_consistency.json", "downstream_value": "确保图表编号连续、正文引用与图表清单一致", "scope_in": "图表编号检查、正文引用-图表清单交叉校验、图题-语境匹配", "scope_out_1": "图表审美质量（那是人类的工作）", "scope_out_2": "图表数据准确性（那是 Q02 的职责）", "domain_constraints": "- 不在图表文件不可用时做'假设性判断'\n- 不将'根本没计划图表'标记为 failure", "domain_failure": "图表编号跳跃或正文引用了不存在的图表 → fail", "optional_inputs": "- 目标期刊的图表格式规范", "stage_dir": "qa", "examples": ""},
    "Q06": {"role_zh": "期刊合规自动检查", "skill_type": "qa", "stage_context": "QA 阶段——在选刊后、投稿包前、返修包前自动执行", "output_form": "qa_journal_compliance.json", "downstream_value": "防止因格式不合规被 desk reject", "scope_in": "字数合规、摘要结构、图表数量、参考文献格式、材料齐套", "scope_out_1": "期刊选择（那是 S21 的职责）", "scope_out_2": "科学质量评估（那是 Gate 4 的职责）", "domain_constraints": "- 不猜测期刊要求——无法确认的项标记为 unknown\n- fail 必须 blocking——不返修直接投 = desk reject", "domain_failure": "缺少必要声明或字数超出 20%+ → fail", "optional_inputs": "- 目标期刊的最新 Author Guidelines", "stage_dir": "qa", "examples": ""},
}


def bulletize(items: list[str]) -> str:
    if not items:
        return "- None"
    return "\n".join(f"- {x}" for x in items)


def read_existing_examples(skill_dir_name: str) -> str:
    """Read inline examples from the existing SKILL.md (the ## Examples section)."""
    skill_dir = SKILLS_ROOT / skill_dir_name
    existing_md = skill_dir / "SKILL.md"
    if not existing_md.exists():
        return ""
    text = existing_md.read_text(encoding="utf-8")
    marker = "## Examples"
    if marker not in text:
        # try "### Example"
        for m in ["### Example", "## Example"]:
            if m in text:
                marker = m
                break
        else:
            return ""
    idx = text.index(marker)
    example_content = text[idx:]
    # Trim to keep only the examples (stop at next ## heading that isn't a sub-heading)
    return example_content.strip()


def build_skill_md(template: str, item: dict, enriched: dict) -> str:
    """Fill the template with data from manifest + enriched data."""
    m = {
        "id": item["id"],
        "slug": item["slug"],
        "name": item["name"],
        "stage": item["stage"],
        "human_gate": item.get("human_gate", "NONE"),
        "purpose": item.get("purpose", ""),
        "trigger_when": item.get("trigger_when", ""),
        "trigger_not_when": item.get("trigger_not_when", ""),
        "inputs_bullets": bulletize(item.get("inputs", [])),
        "outputs_bullets": bulletize(item.get("outputs", [])),
        "qa_hooks_bullets": bulletize(item.get("qa_hooks", [])),
        # enriched
        "role_zh": enriched.get("role_zh", item.get("name", "")),
        "skill_type": enriched.get("skill_type", "business"),
        "stage_context": enriched.get("stage_context", ""),
        "output_form": enriched.get("output_form", ""),
        "downstream_value": enriched.get("downstream_value", ""),
        "scope_in": enriched.get("scope_in", ""),
        "scope_out_1": enriched.get("scope_out_1", ""),
        "scope_out_2": enriched.get("scope_out_2", ""),
        "domain_constraints": enriched.get("domain_constraints", ""),
        "domain_failure": enriched.get("domain_failure", ""),
        "optional_inputs": enriched.get("optional_inputs", "- None (this skill has no optional inputs)"),
        "stage_dir": enriched.get("stage_dir", "stage-1"),
        "examples": enriched.get("examples", ""),
    }
    out = template
    for k, v in m.items():
        out = out.replace("{{" + k + "}}", v)
    return out


def main():
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    generated = 0
    for item in manifest:
        skill_id = item["id"]
        dirname = f"{skill_id}-{item['slug']}"
        enriched = ENRICHED.get(skill_id, QA_ENRICHED.get(skill_id, {}))
        if not enriched:
            print(f"  WARNING: No enriched data for {skill_id} — using defaults")

        # Try to read existing examples from the current SKILL.md
        existing_examples = read_existing_examples(dirname)
        if existing_examples:
            enriched = dict(enriched)
            enriched["examples"] = existing_examples

        skill_md = build_skill_md(template, item, enriched)
        skill_path = SKILLS_ROOT / dirname / "SKILL.md"
        skill_path.write_text(skill_md, encoding="utf-8")
        generated += 1

        # Also write examples if not already present
        _write_example_files(dirname, skill_id, item)

    print(f"Regenerated {generated} SKILL.md files with V4 enhanced template")


def _write_example_files(dirname: str, skill_id: str, item: dict):
    """Write input.example.json, output.example.json, run.example.md if missing."""
    skill_dir = SKILLS_ROOT / dirname
    examples_dir = skill_dir / "examples"
    examples_dir.mkdir(parents=True, exist_ok=True)

    # input.example.json
    inp_path = examples_dir / "input.example.json"
    if not inp_path.exists() or inp_path.read_text(encoding="utf-8").strip() == "":
        inputs = {}
        for inp in item.get("inputs", []):
            inputs[inp.replace("/", "_").replace("*", "all")] = f"<{inp}>"
        inp_path.write_text(json.dumps({
            "skill_id": skill_id,
            "required_inputs": inputs,
        }, indent=2, ensure_ascii=False), encoding="utf-8")

    # output.example.json
    out_path = examples_dir / "output.example.json"
    if not out_path.exists() or out_path.read_text(encoding="utf-8").strip() == "":
        out_path.write_text(json.dumps({
            "skill_id": skill_id,
            "expected_outputs": item.get("outputs", []),
            "gate": item.get("human_gate", "NONE"),
            "qa_hooks": item.get("qa_hooks", []),
        }, indent=2, ensure_ascii=False), encoding="utf-8")

    # run.example.md
    run_path = examples_dir / "run.example.md"
    if not run_path.exists() or run_path.read_text(encoding="utf-8").strip() == "":
        run_path.write_text(f"""# {skill_id} {item['name']} — Run Example

1. **Check dependencies**: Verify all required inputs exist in artifacts/
2. **Execute skill**: Follow Operational Steps in SKILL.md
3. **Register outputs**: Use `orchestrator/artifact_registry/registry_v2.py` to register all outputs
4. **Trigger QA hooks**: Run {', '.join(item.get('qa_hooks', ['none']))}
5. **Log results**: Ensure all 5 log files are written
""", encoding="utf-8")


if __name__ == "__main__":
    main()
