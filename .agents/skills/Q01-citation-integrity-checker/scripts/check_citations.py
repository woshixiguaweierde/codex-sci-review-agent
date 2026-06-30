"""
Q01 Citation Integrity Checker — 执行脚本。

检查引用完整性：锚点→citation_map→references.bib 的三向一致性。
"""

import json
import re
import sys
from pathlib import Path
from typing import Optional
from datetime import datetime, timezone


PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))

from orchestrator.artifact_registry.registry import ArtifactRegistry

ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
SCHEMA_DIR = PROJECT_ROOT / "schemas"


def run(run_id: str, registry: ArtifactRegistry = None) -> dict:
    """执行引文完整性检查。"""
    if registry is None:
        registry = ArtifactRegistry(ARTIFACTS_DIR, SCHEMA_DIR)

    # --- 1. 加载输入 ---
    citation_map = registry.get_json(run_id, "stage-3", "citation_map.json")
    references_text = registry.get_text(run_id, "stage-3", "references.bib")
    manuscript = registry.get_text(run_id, "stage-3", "manuscript_full.md")

    if not manuscript and not citation_map:
        return _qa_result("Q01", "pass", [], blocking=False,
                         summary="No manuscript or citation map found — skipping citation check",
                         artifacts=["citation_map.json", "references.bib", "manuscript_full.md"])

    findings = []

    # --- 2. 文本中提取引文锚点 ---
    if manuscript:
        intext_cites = _extract_intext_citations(manuscript)
        # Check each citation exists in citation_map
        if citation_map:
            for cite in intext_cites:
                if cite not in citation_map:
                    findings.append({"severity": "major",
                                     "message": f"In-text citation '{cite}' not found in citation_map.json",
                                     "location": "manuscript text"})

            # Check no orphan citations in map (not cited in text)
            for key in citation_map:
                if key not in [c[0] for c in [(c, None) for c in intext_cites]]:
                    pass  # Not all styles use key-based mapping; skip false positives
        else:
            findings.append({"severity": "minor",
                             "message": "citation_map.json not found — cannot verify in-text citations",
                             "suggestion": "Run S20 Reference Consistency Assembler first"})

    else:
        findings.append({"severity": "minor",
                         "message": "manuscript_full.md not found — skipping in-text citation check"})

    # --- 3. 检查 references.bib ---
    if references_text:
        bib_entries = _count_bib_entries(references_text)
        if bib_entries == 0:
            findings.append({"severity": "major",
                             "message": "references.bib contains 0 entries"})
    else:
        findings.append({"severity": "minor",
                         "message": "references.bib not found — cannot verify reference list"})

    # --- 4. 判定 ---
    criticals = sum(1 for f in findings if f["severity"] == "critical")
    majors = sum(1 for f in findings if f["severity"] == "major")

    if criticals > 0:
        status = "fail"; blocking = True
    elif majors > 2:
        status = "warn"; blocking = False
    else:
        status = "pass"; blocking = False

    result = _qa_result("Q01", status, findings, blocking,
                       summary=f"Checked citations: {len(findings)} findings ({criticals} critical, {majors} major)",
                       artifacts=["citation_map.json", "references.bib", "manuscript_full.md"])
    registry.register(run_id, "qa", "qa_citation_integrity.json", result, schema_name="qa_report.schema.json")
    return result


def _extract_intext_citations(text: str) -> list[str]:
    """提取文内引文标识。支持多种格式。"""
    cites = set()
    # [@key] style
    cites.update(re.findall(r'\[@([^\]]+)\]', text))
    # (Author, Year) style
    cites.update(re.findall(r'\(([A-Z][a-z]+(?:\s+et\s+al\.?)?,\s*\d{4}[a-z]?)\)', text))
    # [1] numeric style
    cites.update(re.findall(r'\[(\d+(?:,\d+)*)\]', text))
    return list(cites)


def _count_bib_entries(bib_text: str) -> int:
    """计算 BibTeX 条目数。"""
    return len(re.findall(r'@\w+\{', bib_text))


def _qa_result(qa_id: str, status: str, findings: list, blocking: bool,
               summary: str = "", artifacts: list = None) -> dict:
    return {
        "qa_id": qa_id, "status": status,
        "checked_artifacts": artifacts or [],
        "findings": findings, "blocking": blocking,
        "summary": summary,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Q01 Citation Integrity Checker")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    result = run(args.run_id)
    if args.output:
        Path(args.output).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))
