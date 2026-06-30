"""
Writing Engine — 综述章节写作模板与 LLM 接口。

为 S16–S19 写作 skill 提供统一的 prompt 构建、章节模板、
evidence 注入和 QA 预检。

设计：
  - 不直接调用 LLM（留给 Codex skill 的 instructions 层执行）
  - 提供标准化 prompt template，注入 evidence_matrix 数据
  - 在写入前对草稿执行 QA 预检（Q02/Q04 hook）

用法:
  from .agents.skills.shared.writing_engine import SectionWriter
  writer = SectionWriter(run_id, registry)
  draft = writer.build_section("introduction", evidence_matrix, outline)
  # draft 包含 assembled prompt + expected output structure
"""

import json
import sys
from pathlib import Path
from typing import Optional

PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))


class SectionWriter:
    """综述章节写作引擎。"""

    def __init__(self, run_id: str, registry):
        self.run_id = run_id
        self.registry = registry

    # ---- Section-specific prompt builders ----

    def build_introduction_prompt(
        self,
        evidence_matrix: list[dict],
        benchmark_notes: str,
        project_brief: dict,
        outline: dict,
    ) -> dict:
        """构建引言章节的写作 prompt + 上下文。"""
        intro_node = next(
            (n for n in outline.get("nodes", [])
             if n.get("section_type") == "introduction"), {}
        )

        return {
            "section": "introduction",
            "objective": intro_node.get("objective", "Establish importance, identify gap, state scope"),
            "must_answer": intro_node.get("must_answer", []),
            "estimated_words": intro_node.get("estimated_word_count", 800),
            "key_references": self._get_top_references(evidence_matrix, 5),
            "benchmark_context": benchmark_notes[:1000] if benchmark_notes else "",
            "primary_question": project_brief.get("primary_question", ""),
            "writing_guidance": [
                "Open with 2-3 sentences establishing the field's medical/scientific importance",
                "Characterize the current knowledge state, citing benchmark reviews",
                "Identify the specific knowledge gap this review addresses",
                "State the review's scope and objectives clearly",
                "Briefly outline the article structure",
                "Avoid claiming 'first-ever' unless verified by S06 benchmark miner",
            ],
        }

    def build_mechanism_section_prompt(
        self,
        section_node: dict,
        evidence_matrix: list[dict],
    ) -> dict:
        """构建机制/主题章节的写作 prompt。"""
        section_id = section_node.get("id", "")
        relevant_evidence = self._filter_evidence_for_section(evidence_matrix, section_node)

        return {
            "section": section_node.get("label", "Mechanisms"),
            "section_id": section_id,
            "objective": section_node.get("objective", ""),
            "must_answer": section_node.get("must_answer", []),
            "estimated_words": section_node.get("estimated_word_count", 1500),
            "evidence_bundle": relevant_evidence[:15],  # top 15 most relevant
            "evidence_count": len(relevant_evidence),
            "writing_guidance": [
                "Synthesize, don't serialize — integrate findings from multiple studies per paragraph",
                "Each paragraph: topic sentence → evidence (with citations) → interpretation → transition",
                "Use comparison language: 'In contrast to...' 'Consistent with...' 'Extending this finding...'",
                "Mark evidence strength: [strong] / [moderate] / [suggestive] / [controversial]",
                "Distinguish data fact from author interpretation",
                "Reference figures/tables at planned locations",
                "End with a brief synthesis paragraph that bridges to the next section",
            ],
        }

    def build_discussion_prompt(
        self,
        all_section_drafts: dict[str, str],
        evidence_matrix: list[dict],
        conflict_clusters: list[dict],
        bias_assessment: str,
        benchmark_notes: str,
    ) -> dict:
        """构建讨论章节 prompt。"""
        return {
            "section": "discussion",
            "objective": "Synthesize key insights, compare with literature, discuss limitations, propose future directions",
            "estimated_words": 1500,
            "core_insights": self._extract_core_insights(all_section_drafts),
            "conflict_clusters": conflict_clusters[:5],
            "bias_assessment_summary": bias_assessment[:500] if bias_assessment else "",
            "benchmark_context": benchmark_notes[:800] if benchmark_notes else "",
            "limitations_checklist": [
                "Search scope (database coverage, language, date range)",
                "Evidence quality (ref bias_assessment, high-risk studies)",
                "Method heterogeneity across included studies",
                "Review methodology limitations",
                "Unresolved contradictions (ref conflict_clusters)",
                "Gaps requiring future investigation",
            ],
            "writing_guidance": [
                "Open with 3-5 synthesized core insights (not a summary list)",
                "Compare with benchmark reviews: agreements and divergences",
                "Honestly discuss each limitation category",
                "Propose specific, actionable future research directions",
                "End with a forward-looking concluding paragraph",
                "Don't introduce new data — discussion is synthesis, not a new results section",
            ],
        }

    # ---- Helpers ----

    def _get_top_references(self, matrix: list[dict], n: int = 5) -> list[dict]:
        """获取 relevance 最高的 n 条参考文献。"""
        sorted_m = sorted(matrix,
                          key=lambda r: (r.get("relevance_score", 0), r.get("year", 0)),
                          reverse=True)
        return sorted_m[:n]

    def _filter_evidence_for_section(self, matrix: list[dict], node: dict) -> list[dict]:
        """根据章节节点过滤相关 evidence。"""
        must_answer = " ".join(node.get("must_answer", []))
        label = node.get("label", "")

        scored = []
        for row in matrix:
            score = 0
            row_text = json.dumps(row).lower()
            for keyword in must_answer.lower().split():
                if keyword in row_text:
                    score += 1
            for keyword in label.lower().split():
                if keyword in row_text:
                    score += 1
            scored.append((score, row))

        scored.sort(key=lambda x: (x[0], x[1].get("relevance_score", 0)), reverse=True)
        return [row for _, row in scored if _ > 0][:20]

    def _extract_core_insights(self, drafts: dict[str, str]) -> list[str]:
        """从各章节草稿中提取核心 insight 句子。"""
        insights = []
        for section_name, text in drafts.items():
            # 找带标记的合成句 (以 "Taken together," "Overall," "In summary," 开头)
            lines = text.split(".")
            for line in lines:
                line = line.strip().lower()
                if any(line.startswith(kw) for kw in
                       ["taken together", "in summary", "overall", "collectively",
                        "these findings", "this review highlights"]):
                    insights.append(line[:200])
        return insights[:6]
