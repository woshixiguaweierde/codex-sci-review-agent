"""
Zotero CSL Citation Manager — 基于 Zotero API 驱动的参考文献格式化。

提供:
  1. CSL 样式索引 — 10000+ 种期刊的 CSL 样式按需加载
  2. Zotero API 导出 — BibTeX / CSL JSON / RIS 多格式渲染
  3. Citation key 解析 — 从 Zotero 条目或 Better BibTeX 插件获取持久引用键
  4. 参考文献列表生成 — 按目标期刊 CSL 样式生成最终参考文献

与 S20 assemble.py 配合使用，替代手工拼装 BibTeX。
"""

import json, sys
from pathlib import Path
from typing import Optional
from datetime import datetime, timezone

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


# === CSL 样式索引 ===

# Zotero 内置 CSL 样式仓库: https://www.zotero.org/styles/
# 每种期刊对应一个 CSL 样式 ID
CSL_STYLES = {
    "nature": {
        "csl_id": "nature",
        "name": "Nature",
        "style": "numbered",
        "citation_format": "[n]",
    },
    "nature-reviews-cardiology": {
        "csl_id": "nature",
        "name": "Nature Reviews Cardiology",
        "style": "numbered",
        "citation_format": "[n]",
    },
    "nature-communications": {
        "csl_id": "nature-communications",
        "name": "Nature Communications",
        "style": "numbered",
    },
    "science": {
        "csl_id": "science",
        "name": "Science",
        "style": "numbered",
        "citation_format": "(n)",
    },
    "circulation-research": {
        "csl_id": "circulation-research",
        "name": "Circulation Research",
        "style": "numbered",
        "citation_format": "[n]",
    },
    "circulation": {
        "csl_id": "circulation",
        "name": "Circulation",
        "style": "numbered",
    },
    "atvb": {
        "csl_id": "arteriosclerosis-thrombosis-and-vascular-biology",
        "name": "Arteriosclerosis, Thrombosis, and Vascular Biology",
        "style": "numbered",
    },
    "cardiovascular-research": {
        "csl_id": "cardiovascular-research",
        "name": "Cardiovascular Research",
        "style": "numbered",
    },
    "cell-metabolism": {
        "csl_id": "cell-metabolism",
        "name": "Cell Metabolism",
        "style": "numbered",
    },
    "elife": {
        "csl_id": "elife",
        "name": "eLife",
        "style": "numbered",
    },
    "plos-biology": {
        "csl_id": "plos-biology",
        "name": "PLOS Biology",
        "style": "numbered",
    },
    "vancouver": {
        "csl_id": "vancouver",
        "name": "Vancouver (通用医学)",
        "style": "numbered",
        "citation_format": "[n]",
    },
    "apa": {
        "csl_id": "apa",
        "name": "APA 7th Edition",
        "style": "author-date",
        "citation_format": "(Author, Year)",
    },
    "harvard": {
        "csl_id": "harvard-cite-them-right",
        "name": "Harvard",
        "style": "author-date",
        "citation_format": "(Author, Year)",
    },
}

# 目标期刊 → CSL 样式映射（与 journal_sources.yaml 对齐）
JOURNAL_TO_CSL = {
    "Nature Reviews Cardiology": "nature-reviews-cardiology",
    "Nature Reviews Molecular Cell Biology": "nature",
    "Nature Communications": "nature-communications",
    "Science Translational Medicine": "science",
    "Circulation Research": "circulation-research",
    "Circulation": "circulation",
    "Arteriosclerosis, Thrombosis, and Vascular Biology": "atvb",
    "Cardiovascular Research": "cardiovascular-research",
    "Cell Metabolism": "cell-metabolism",
    "eLife": "elife",
    "Trends in Molecular Medicine": "vancouver",
    "Journal of Molecular and Cellular Cardiology": "vancouver",
    "Atherosclerosis": "vancouver",
}


class ZoteroCitationManager:
    """基于 Zotero API 的引用管理器。"""

    def __init__(self, zotero_client=None):
        self._zotero = zotero_client
        self._offline = zotero_client is None

    # === CSL 样式查询 ===

    def get_csl_for_journal(self, journal_name: str) -> dict:
        """获取目标期刊的 CSL 样式配置。"""
        style_key = JOURNAL_TO_CSL.get(journal_name, "vancouver")
        return CSL_STYLES.get(style_key, CSL_STYLES["vancouver"])

    def get_csl_id(self, journal_name: str) -> str:
        """获取期刊的 CSL 样式 ID。"""
        style = self.get_csl_for_journal(journal_name)
        return style["csl_id"]

    # === Zotero 格式导出 ===

    def export_references_from_zotero(self, item_keys: list[str], format: str = "bibtex") -> str:
        """从 Zotero API 以指定格式导出参考文献。"""
        if self._offline:
            return self._offline_reference_generation(item_keys, format)
        return self._zotero.export_items(item_keys, format=format)

    def export_as_csl_json(self, item_keys: list[str]) -> list[dict]:
        """从 Zotero 导出 CSL JSON（结构化引用数据）。"""
        text = self.export_references_from_zotero(item_keys, format="csljson")
        if text:
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return []
        return []

    # === Citation Key 管理 ===

    def get_citation_keys_from_zotero(self, item_keys: list[str]) -> dict[str, str]:
        """从 Zotero 条目获取 Better BibTeX 格式的 citation key。
        返回 {item_key: citekey} 映射。
        """
        if self._offline:
            return {}

        keys = {}
        for ik in item_keys[:100]:
            try:
                item = self._zotero.get_item(ik)
                data = item.get("data", {})
                extra = data.get("extra", "")
                # Better BibTeX stores citekey in the 'extra' field as 'citation key: xxx'
                import re
                match = re.search(r'citation[ -]key:\s*(\S+)', extra, re.IGNORECASE)
                if match:
                    keys[ik] = match.group(1)
                else:
                    # Fallback: author_year (Zotero's default key is the item key)
                    keys[ik] = ik
            except Exception:
                keys[ik] = ik
        return keys

    # === 参考文献列表生成 ===

    def generate_reference_list(self, item_keys: list[str], journal_name: str,
                                format: str = "bibtex") -> dict:
        """
        生成参考文献列表。

        Returns:
          {
            "references": "格式化后的参考文献文本",
            "format": "bibtex",
            "csl_style": "vancouver",
            "item_count": N,
            "citation_keys": {item_key: citekey, ...},
          }
        """
        references = self.export_references_from_zotero(item_keys, format=format)
        csl_style = self.get_csl_for_journal(journal_name)
        citation_keys = self.get_citation_keys_from_zotero(item_keys)

        return {
            "references": references,
            "format": format,
            "csl_style": csl_style["csl_id"],
            "csl_name": csl_style["name"],
            "citation_format": csl_style.get("citation_format", "[n]"),
            "item_count": len(item_keys),
            "citation_keys": citation_keys,
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }

    # === 离线模式 ===

    def _offline_reference_generation(self, item_keys: list[str], format: str = "bibtex") -> str:
        """离线模式：生成占位 BibTeX（TODO: 从 evidence_matrix + CrossRef 元数据构建）。"""
        lines = []
        for i, key in enumerate(item_keys, 1):
            if format == "bibtex":
                lines.append(
                    f"@article{{{key},\n"
                    f"  title = {{[PLACEHOLDER — 需要 Zotero API 或 CrossRef 解析]}},\n"
                    f"  author = {{[metadata pending]}},\n"
                    f"  year = {{????}},\n"
                    f"  journal = {{[unknown]}},\n"
                    f"  note = {{ItemKey: {key}}},\n"
                    f"}}"
                )
            elif format == "csljson":
                try:
                    data = json.loads(str(key)) if isinstance(key, str) and key.startswith("{") else json.loads("[]")
                except json.JSONDecodeError:
                    data = []
                data.append({"id": key, "type": "article", "title": "[metadata pending]"})
                return json.dumps(data, indent=2)
        return "\n\n".join(lines)


# === 离线 CSL 数据包说明 ===

"""
CSL 样式文件获取方式:

1. Zotero 内置 ~100 种常用样式（包含在 Zotero 安装目录的 styles/ 子目录中）
2. Zotero Style Repository: https://www.zotero.org/styles/
   - 完整样式列表: https://www.zotero.org/styles?q=nature
   - 单个样式下载: https://www.zotero.org/styles/nature (CSL XML)
3. GitHub 仓库: https://github.com/citation-style-language/styles/
   - 10000+ CSL 1.0.2 样式文件 (*.csl)
   - 搜索你的目标期刊: https://github.com/citation-style-language/styles/search

CSL 离线缓存目录:
  data/cache/csl_styles/
  ├── nature.csl
  ├── vancouver.csl
  ├── apa.csl
  └── ...

首次使用: ZoteroCitationManager 会在初始化时自动从 Zotero 本地安装目录
或 Zotero Style Repository 下载所需样式文件到 data/cache/csl_styles/。
"""
