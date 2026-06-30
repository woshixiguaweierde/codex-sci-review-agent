#!/usr/bin/env python3
"""
S20 Reference Consistency Assembler + Citation Formatter — Zotero API 驱动版。

重写：
  - _generate_bibtex() → ZoteroCitationManager.generate_reference_list()
  - _build_citation_map() → 从 Zotero 条目读取 Better BibTeX citekey
  - 新增 CSL 样式配置 → configs/journal_sources.yaml 映射
  - Q01 增强 → 用 Zotero citekey 做三向校验

输出:
  - manuscript_full.md (完整手稿，含格式化引文锚点)
  - references.bib (Zotero API 渲染的 BibTeX)
  - references.csl.json (CSL JSON，结构化引用数据)
  - citation_map.json (锚点 ↔ Zotero item_key ↔ citekey 三向映射)
"""

import json, re, sys, csv, io
from pathlib import Path
from typing import Optional
from datetime import datetime, timezone

PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))

from orchestrator.artifact_registry.registry import ArtifactRegistry
from data.citation_manager import ZoteroCitationManager, JOURNAL_TO_CSL
from data.skill_logger import SkillLogger

ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
SCHEMA_DIR = PROJECT_ROOT / "schemas"


def run(run_id: str, registry: ArtifactRegistry = None,
        zotero_client=None, target_journal: str = "") -> dict:
    if registry is None:
        registry = ArtifactRegistry(ARTIFACTS_DIR, SCHEMA_DIR)

    logger = SkillLogger("S20", run_id, "stage-3", Path(registry.root))

    # === 1. 加载章节文件 ===
    section_files = _find_section_files(run_id, registry)
    if not section_files:
        logger.log_failure("No section files found")
        logger.finish(False)
        return {"status": "failed", "reason": "No section files (0*_*.md) found in stage-3"}

    # === 2. 合并整稿 ===
    outline = registry.get_json(run_id, "stage-3", "outline_graph.json")
    merged_text = _merge_sections(section_files, outline)

    # === 3. 确定目标期刊 ===
    if not target_journal:
        jf = registry.get_json(run_id, "stage-4", "journal_fit_report.json")
        if jf:
            target_journal = jf.get("recommended_journal", "")
    logger.log_decision(f"Target journal: {target_journal or '未指定 (默认 Vancouver)'}")

    # === 4. 从 Zotero 获取 item keys 列表 ===
    zotero_sync = registry.get_json(run_id, "stage-2", "zotero_sync_report.json")
    item_keys = _get_zotero_item_keys(zotero_sync)

    # === 5. 引用格式化 (Zotero API 或离线模式) ===
    cit_mgr = ZoteroCitationManager(zotero_client)
    ref_result = cit_mgr.generate_reference_list(
        item_keys or ["PLACEHOLDER_KEY"],
        target_journal or "vancouver",
        format="bibtex",
    )

    # === 6. 提取文内引文锚点 ===
    citations = _extract_citations(merged_text)
    logger.log_decision(f"Extracted {len(citations)} citation anchors from text")

    # === 7. 构建增强版 citation_map（三向映射） ===
    citation_keys = ref_result.get("citation_keys", {})
    citation_map = _build_enhanced_citation_map(citations, item_keys or [], citation_keys)
    registry.register(run_id, "stage-3", "citation_map.json", citation_map,
                      schema_name="citation_map.schema.json")
    logger.log_output("citation_map.json", citation_map)

    # === 8. 参考文献格式化 ===
    # BibTeX
    bib_content = ref_result.get("references", "")
    registry.register(run_id, "stage-3", "references.bib", bib_content)

    # CSL JSON（结构化引用数据，供其他工具使用）
    csl_json = cit_mgr.export_references_from_zotero(item_keys or [], format="csljson")
    registry.register(run_id, "stage-3", "references.csl.json", csl_json or "[]")

    # === 9. 输出完整手稿 ===
    registry.register(run_id, "stage-3", "manuscript_full.md", merged_text)

    # === 10. 校验 ===
    unresolved = [k for k, v in citation_map.items()
                  if isinstance(v, dict) and v.get("status") == "unresolved"]
    warnings = []
    if unresolved:
        warnings.append(f"WARNING: {len(unresolved)} unresolved citations")
    if not item_keys:
        warnings.append("WARNING: No Zotero item keys found — using offline reference placeholders")
    if not zotero_client:
        warnings.append("NOTE: Offline mode — Zotero API not available. Install Better BibTeX for Zotero for full resolution.")

    csl_style = ref_result.get("csl_style", "vancouver")
    logger.finish(True)

    return {
        "status": "success",
        "outputs": ["manuscript_full.md", "references.bib", "references.csl.json", "citation_map.json"],
        "section_count": len(section_files),
        "total_citations": len(citations),
        "unresolved_citations": len(unresolved),
        "total_words": len(merged_text.split()),
        "citation_format": ref_result.get("citation_format", "[n]"),
        "csl_style": csl_style,
        "csl_name": ref_result.get("csl_name", "Unknown"),
        "zotero_mode": "api" if zotero_client and item_keys else "offline",
        "warnings": warnings,
    }


# === Zotero Item Keys 提取 ===

def _get_zotero_item_keys(sync_report: Optional[dict]) -> list[str]:
    """从 Zotero sync report 中提取所有 item keys。"""
    if not sync_report:
        return []
    failed = sync_report.get("failed_items", [])
    # 如果有失败的入项，至少这些是有 key 记录的
    keys = [f.get("item_key", "").strip() for f in failed if f.get("item_key")]
    if keys:
        return keys
    return []


# === 增强版 Citation Map（三向映射） ===

def _build_enhanced_citation_map(citations: list[str], item_keys: list[str],
                                 zotero_citekeys: dict[str, str]) -> dict:
    """构建锚点 → item_key → citekey 三向映射。"""
    cmap = {}
    for cite in citations:
        # 尝试匹配 Zotero citekey
        matched_key = None
        matched_citekey = None
        cite_lower = cite.lower().replace(" ", "_")

        for ik, ck in zotero_citekeys.items():
            if cite_lower in ck.lower() or ck.lower() in cite_lower or \
               cite_lower in ik.lower() or ik.lower() in cite_lower:
                matched_key = ik
                matched_citekey = ck
                break

        if matched_key:
            cmap[cite] = {
                "anchor_id": cite,
                "zotero_item_key": matched_key,
                "zotero_citekey": matched_citekey,
                "bib_key": matched_citekey or matched_key,
                "status": "resolved",
            }
        else:
            cmap[cite] = {
                "anchor_id": cite,
                "zotero_item_key": "",
                "zotero_citekey": "",
                "bib_key": _citation_slug(cite),
                "status": "unresolved" if item_keys else "pending_zotero_sync",
            }
    return cmap


# === Helpers（保留原有逻辑，仅增强） ===

def _find_section_files(run_id: str, registry: ArtifactRegistry) -> list[Path]:
    stage_dir = registry.root / f"run-{run_id}" / "stage-3"
    if not stage_dir.exists():
        return []
    files = sorted(stage_dir.glob("0*_*.md"))
    ordered = []
    for prefix in ["01", "02", "03", "04", "05", "06"]:
        for f in files:
            if f.name.startswith(prefix):
                ordered.append(f)
    return ordered or files


def _merge_sections(section_files: list[Path], outline: Optional[dict]) -> str:
    parts = []
    for f in section_files:
        text = f.read_text(encoding="utf-8")
        text = re.sub(r'^# .+\n', '', text)
        parts.append(text.strip())
    title = outline.get("title", "Review Manuscript") if outline else "Review Manuscript"
    return f"# {title}\n\n" + "\n\n".join(parts)


def _extract_citations(text: str) -> list[str]:
    cites = set()
    for m in re.finditer(r'\[@([^\]]+)\]', text):
        cites.add(m.group(1))
    for m in re.finditer(r'\(([A-Z][a-z]+(?:\s+et\s+al\.?)?,\s*\d{4}[a-z]?)\)', text):
        cites.add(m.group(1))
    for m in re.finditer(r'\[(\d+(?:[,-]\d+)*)\]', text):
        nums = re.findall(r'\d+', m.group(1))
        for n in nums:
            cites.add(f"ref:{n}")
    return sorted(cites)


def _citation_slug(cite: str) -> str:
    cite = re.sub(r'[^a-zA-Z0-9_]', '', cite)
    return cite[:30] if cite else "Unknown"


# === CLI ===
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="S20 Reference Assembler (Zotero API)")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--target-journal", default="", help="Target journal name (e.g. Nature Reviews Cardiology)")
    parser.add_argument("--zotero-api-key", default=None)
    parser.add_argument("--zotero-library-id", default=None)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()

    zc = None
    if args.zotero_api_key and args.zotero_library_id:
        from data.zotero_client import ZoteroClient
        zc = ZoteroClient(api_key=args.zotero_api_key, library_id=args.zotero_library_id)

    result = run(args.run_id, zotero_client=zc, target_journal=args.target_journal)
    if args.output:
        Path(args.output).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))
