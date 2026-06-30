"""
S04 Retrieval Runner — 对接 PubMed API 执行真实检索。

输出: raw_exports/pubmed.ris, retrieval_manifest.json
"""

import json
import sys
from pathlib import Path
from typing import Optional
from datetime import datetime, timezone

PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))

from orchestrator.artifact_registry.registry import ArtifactRegistry
from data.skill_logger import SkillLogger

ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
SCHEMA_DIR = PROJECT_ROOT / "schemas"


def run(run_id: str, registry: ArtifactRegistry = None, pubmed_client=None) -> dict:
    if registry is None:
        registry = ArtifactRegistry(ARTIFACTS_DIR, SCHEMA_DIR)

    logger = SkillLogger("S04", run_id, "stage-1", Path(registry.root))

    # 1. 加载 search_plan
    search_plan = registry.get_json(run_id, "stage-1", "search_plan.json")
    if not search_plan:
        logger.log_failure("search_plan.json not found")
        logger.finish(False)
        return {"status": "failed", "reason": "search_plan.json 不存在 — 请先运行 S03"}
    logger.log_input("search_plan.json", search_plan)

    databases = search_plan.get("databases", [])
    if not databases:
        logger.log_failure("No databases in search_plan")
        logger.finish(False)
        return {"status": "failed", "reason": "search_plan 中没有数据库定义"}

    # 2. 逐库执行检索
    retrieval_manifest = {
        "project_id": search_plan.get("project_id", ""),
        "retrieval_date": datetime.now(timezone.utc).isoformat(),
        "databases": [],
        "total_raw_hits": 0,
        "export_files": [],
    }

    raw_dir = Path(registry.root) / f"run-{run_id}" / "stage-1" / "raw_exports"
    raw_dir.mkdir(parents=True, exist_ok=True)

    total = 0

    for db in databases:
        db_name = db["name"]
        query = db.get("query", "").strip()
        if not query:
            continue

        db_record = {
            "name": db_name,
            "query_used": query[:500],
            "hits": 0,
            "date_retrieved": datetime.now(timezone.utc).isoformat(),
            "export_file": "",
            "errors": [],
        }

        try:
            if db_name == "PubMed" and pubmed_client:
                # 真实 PubMed API 检索
                ris_content = pubmed_client.search_and_fetch_all(query, max_results=5000)
                hits = ris_content.count("\nTY  - ")
            else:
                # 离线模式：生成查询文件供手动执行
                ris_content = f"# {db_name} Search Query\n# Run this query manually:\n# {query}\n"
                hits = 0

            # 保存原始导出
            slug = db_name.lower().replace(" ", "_")
            export_path = raw_dir / f"{slug}.ris"
            export_path.write_text(ris_content, encoding="utf-8")

            db_record["hits"] = hits
            db_record["export_file"] = f"raw_exports/{slug}.ris"
            retrieval_manifest["export_files"].append(f"raw_exports/{slug}.ris")
            total += hits

            logger.log_decision(f"{db_name}: {hits} hits, exported to raw_exports/{slug}.ris")

        except Exception as e:
            db_record["errors"].append(str(e))
            logger.log_decision(f"{db_name}: FAILED — {e}")
            # 仍然生成查询文件
            slug = db_name.lower().replace(" ", "_")
            query_file = raw_dir / f"{slug}_query.txt"
            query_file.write_text(query, encoding="utf-8")
            db_record["export_file"] = f"raw_exports/{slug}_query.txt"

        retrieval_manifest["databases"].append(db_record)

    retrieval_manifest["total_raw_hits"] = total

    # 3. 注册输出
    registry.register(run_id, "stage-1", "retrieval_manifest.json", retrieval_manifest,
                      schema_name="retrieval_manifest.schema.json")
    logger.log_output("retrieval_manifest.json", retrieval_manifest,
                      schema_name="retrieval_manifest.schema.json", validation_passed=True)

    # 4. 判定
    success_count = sum(1 for d in retrieval_manifest["databases"] if not d.get("errors"))
    warnings = []
    if success_count == 0:
        warnings.append("WARNING: 0 databases retrieved successfully")
    if total == 0:
        warnings.append("WARNING: 0 total hits — search may need revision")

    logger.log_decision(f"Total: {total} hits across {len(databases)} databases")
    logger.finish(success_count > 0)

    return {
        "status": "success" if success_count > 0 else "warning",
        "outputs": list(retrieval_manifest["export_files"]) + ["retrieval_manifest.json"],
        "total_hits": total,
        "databases_succeeded": success_count,
        "warnings": warnings,
    }


# ---- CLI ----
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="S04 Retrieval Runner")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--pubmed", action="store_true", help="Use real PubMed API")
    parser.add_argument("--output", default=None)
    args = parser.parse_args()

    pm_client = None
    if args.pubmed:
        from data.pubmed_client import PubMedClient
        pm_client = PubMedClient()

    result = run(args.run_id, pubmed_client=pm_client)
    if args.output:
        Path(args.output).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))
