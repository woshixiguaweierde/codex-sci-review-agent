"""
S04.5 PDF Acquisition Skill — 在检索执行后自动触发 PDF 批量获取。

此 skill 接收 retrieval_manifest.json（或 master_records.csv）中的所有 DOI，
通过 Unpaywall → PMC → 代理渠道逐条尝试下载全文 PDF。

输出:
  - pdf_download_manifest.json（每篇文献的获取状态和渠道）
  - pdf_download_summary.md（下载统计报告）
  - downloaded PDFs（存入 data/cache/downloaded_pdfs/）
"""

import json, sys, io, csv
from pathlib import Path
from datetime import datetime, timezone

PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))

from orchestrator.artifact_registry.registry import ArtifactRegistry
from data.pdf_downloader import PDFDownloader, DownloadConfig
from data.skill_logger import SkillLogger

ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
SCHEMA_DIR = PROJECT_ROOT / "schemas"


def run(run_id: str, registry: ArtifactRegistry = None) -> dict:
    if registry is None:
        registry = ArtifactRegistry(ARTIFACTS_DIR, SCHEMA_DIR)

    logger = SkillLogger("S04.5-pdf-acquisition", run_id, "stage-2", Path(registry.root))

    # 1. 从 master_records 提取所有唯一 DOI
    records_csv = registry.get_text(run_id, "stage-1", "master_records.csv")
    if not records_csv:
        logger.log_failure("master_records.csv not found")
        logger.finish(False)
        return {"status": "failed", "reason": "master_records.csv not found — run S05 first"}

    records = list(csv.DictReader(io.StringIO(records_csv)))
    dois = list(set(r.get("doi", "").strip() for r in records if r.get("doi", "").strip()))
    logger.log_input("master_records.csv", records_csv)
    logger.log_decision(f"Found {len(dois)} unique DOIs from {len(records)} records")

    if not dois:
        return {"status": "skipped", "reason": "No DOIs found in master_records", "total_attempted": 0}

    # 2. 初始化下载器
    config = DownloadConfig(max_concurrent=5)
    downloader = PDFDownloader(config)

    # 3. 批量下载
    print(f"  [PDF] Starting batch download of {len(dois)} DOIs...")
    results = downloader.batch_download(dois, show_progress=True)

    # 4. 生成下载清单
    manifest = []
    for r in results:
        manifest.append({
            "doi": r.doi,
            "success": r.success,
            "channel": r.channel,
            "file_path": str(r.file_path) if r.file_path else None,
            "file_size_bytes": r.file_size_bytes,
            "error": r.error,
            "attempts": r.attempts,
            "downloaded_at": r.downloaded_at,
        })

    registry.register(run_id, "stage-2", "pdf_download_manifest.json", manifest)
    logger.log_output("pdf_download_manifest.json", manifest)

    # 5. 生成摘要报告
    stats = downloader.stats()
    summary = downloader.summary_report()
    registry.register(run_id, "stage-2", "pdf_download_summary.md", summary)

    # 6. 记录失败列表供人工处理
    failed = [r for r in results if not r.success]
    if failed:
        failed_csv = "doi,channel,error\n"
        for f in failed:
            failed_csv += f'{f.doi},{f.channel},{f.error[:200]}\n'
        registry.register(run_id, "stage-2", "failed_downloads.csv", failed_csv)

    # 7. 评估
    rate = stats["success"] / stats["total"] * 100 if stats["total"] > 0 else 0
    warnings = []
    if rate < 30:
        warnings.append(f"WARNING: Only {rate:.1f}% of PDFs downloaded — review may rely heavily on abstracts")
    if rate < 60:
        warnings.append(f"NOTE: {rate:.1f}% download rate — consider using institutional proxy for higher coverage")

    logger.finish(len(failed) == 0)

    return {
        "status": "success" if stats["success"] > 0 else "warning",
        "outputs": ["pdf_download_manifest.json", "pdf_download_summary.md"]
                   + (["failed_downloads.csv"] if failed else []),
        "total_attempted": stats["total"],
        "downloaded": stats["success"],
        "failed": stats["failed"],
        "download_rate_pct": round(rate, 1),
        "by_channel": stats["by_channel"],
        "warnings": warnings,
    }


# ---- CLI ----
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="S04.5 PDF Acquisition")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--doi", default=None, help="Download a single DOI (for testing)")
    parser.add_argument("--output", default=None)
    args = parser.parse_args()

    if args.doi:
        # Quick single-doi mode
        downloader = PDFDownloader()
        result = downloader.download_by_doi(args.doi)
        out = {"doi": result.doi, "success": result.success, "channel": result.channel,
               "path": str(result.file_path) if result.file_path else None, "error": result.error}
        if args.output:
            Path(args.output).write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
        else:
            print(json.dumps(out, indent=2, ensure_ascii=False))
    else:
        result = run(args.run_id)
        if args.output:
            Path(args.output).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        else:
            print(json.dumps(result, indent=2, ensure_ascii=False))
