"""
Q04 Structure Balance Auditor — 执行脚本。

检查范围、章节树与篇幅结构的平衡性。
"""

import json
import sys
from pathlib import Path
from typing import Optional
from datetime import datetime, timezone


PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))

from orchestrator.artifact_registry.registry import ArtifactRegistry

ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
SCHEMA_DIR = PROJECT_ROOT / "schemas"

# Thresholds
MAX_SECTION_SIZE_RATIO = 5.0     # 最大/最小章节字数比
MAX_INTRO_PCT = 20               # Introduction 不超过全文 20%
MIN_DISCUSSION_PCT = 5           # Discussion 不低于全文 5%
IDEAL_SECTION_COUNT = (8, 15)    # 合理章节数范围


def run(run_id: str, registry: ArtifactRegistry = None) -> dict:
    """执行结构均衡审计。"""
    if registry is None:
        registry = ArtifactRegistry(ARTIFACTS_DIR, SCHEMA_DIR)

    findings = []

    # --- 1. check scope ---
    brief = registry.get_json(run_id, "stage-1", "project_brief.json")
    if brief:
        scope_in = brief.get("scope_in", [])
        if len(scope_in) < 3:
            findings.append({"severity": "major", "message": f"scope_in has only {len(scope_in)} items — might be too narrow"})
        elif len(scope_in) > 12:
            findings.append({"severity": "minor", "message": f"scope_in has {len(scope_in)} items — might be too broad"})

    # --- 2. check outline ---
    outline = registry.get_json(run_id, "stage-3", "outline_graph.json")
    if outline:
        nodes = outline.get("nodes", [])
        n = len(nodes)

        if n < IDEAL_SECTION_COUNT[0]:
            findings.append({"severity": "minor", "message": f"Only {n} sections — may need more detail"})
        elif n > IDEAL_SECTION_COUNT[1]:
            findings.append({"severity": "minor", "message": f"{n} sections — consider merging some"})

        # Size balance
        word_counts = [nd.get("estimated_word_count", 0) for nd in nodes]
        total = sum(word_counts)
        if word_counts and total > 0:
            max_w = max(word_counts)
            min_w = min(w for w in word_counts if w > 0)
            if min_w > 0 and max_w / min_w > MAX_SECTION_SIZE_RATIO:
                max_node = [nd for nd in nodes if nd.get("estimated_word_count") == max_w][0]
                min_node = [nd for nd in nodes if nd.get("estimated_word_count") == min_w][0]
                findings.append({"severity": "major",
                                 "message": f"Section size imbalance: {max_node['label']} ({max_w}w) vs {min_node['label']} ({min_w}w)"})

            # Introduction ratio
            intro = next((nd for nd in nodes if nd.get("section_type") == "introduction"), None)
            if intro and total > 0:
                intro_pct = intro.get("estimated_word_count", 0) / total * 100
                if intro_pct > MAX_INTRO_PCT:
                    findings.append({"severity": "major",
                                     "message": f"Introduction is {intro_pct:.0f}% of total (max recommended: {MAX_INTRO_PCT}%)"})

            # Discussion check
            disc = next((nd for nd in nodes if nd.get("section_type") in ("discussion", "limitations")), None)
            if disc and total > 0:
                disc_pct = disc.get("estimated_word_count", 0) / total * 100
                if disc_pct < MIN_DISCUSSION_PCT:
                    findings.append({"severity": "minor",
                                     "message": f"Discussion/limitations is only {disc_pct:.0f}% of total (min: {MIN_DISCUSSION_PCT}%)"})

    # --- 3. check manuscript sections ---
    section_files = registry.list_stage(run_id, "stage-3")
    md_sections = [s for s in section_files if s.name.endswith(".md") and s.name != "outline.md" and s.name != "manuscript_full.md"]
    if md_sections:
        word_counts_actual = {}
        for sf in md_sections:
            text = sf.read_text(encoding="utf-8")
            words = len(text.split())
            word_counts_actual[sf.name] = words

        if word_counts_actual:
            max_actual = max(word_counts_actual.values())
            min_actual = min(word_counts_actual.values())
            if min_actual > 0 and max_actual / min_actual > MAX_SECTION_SIZE_RATIO:
                findings.append({"severity": "major",
                                 "message": f"Actual section imbalance: max={max_actual}w, min={min_actual}w"})

            total_actual = sum(word_counts_actual.values())
            intro_file = next((sf for sf in md_sections if "intro" in sf.name.lower()), None)
            if intro_file and total_actual > 0:
                intro_pct_actual = word_counts_actual.get(intro_file.name, 0) / total_actual * 100
                if intro_pct_actual > MAX_INTRO_PCT:
                    findings.append({"severity": "major",
                                     "message": f"Actual introduction is {intro_pct_actual:.0f}% of manuscript"})

    # --- 4. 判定 ---
    criticals = sum(1 for f in findings if f["severity"] == "critical")
    majors = sum(1 for f in findings if f["severity"] == "major")

    if criticals > 0:
        status = "fail"; blocking = True
    elif majors > 2:
        status = "warn"; blocking = False
    else:
        status = "pass"; blocking = False

    result = _qa_result("Q04", status, findings, blocking,
                       summary=f"Structure audit: {len(findings)} findings ({criticals} critical, {majors} major)")
    registry.register(run_id, "qa", "qa_structure_balance.json", result, schema_name="qa_report.schema.json")
    return result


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
    parser = argparse.ArgumentParser(description="Q04 Structure Balance Auditor")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    result = run(args.run_id)
    if args.output:
        Path(args.output).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))
