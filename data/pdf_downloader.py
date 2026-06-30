"""
PDF 统一下载器 — PDF Acquisition Layer。

整合本地授权全文、Unpaywall、PMC、Zotero Find PDF 等合法渠道，
按优先级自动尝试获取文献 PDF。

渠道优先级:
  1. authorized_fulltext (用户已通过机构/出版社授权获得的本地 PDF)
  2. authorized_session (用户显式提供的机构/出版社授权 cookie 文件)
  3. Unpaywall (出版商 OA URL)
  4. PMC Open Access Subset
  5. 机构代理 (需配置 EZProxy/OpenAthens)
  6. Zotero Find Available PDF (需 Zotero 客户端运行)
  7. 记录下载失败的 DOI 供人工处理

用法:
  from data.pdf_downloader import PDFDownloader
  dl = PDFDownloader(config=download_policy)
  result = dl.download_by_doi("10.1038/nrcardio.2024.001")
  # result = {"success": True, "path": "...", "channel": "unpaywall", ...}

  # 批量下载
  results = dl.batch_download(dois=["...", "..."])
"""

import json, sys, time, hashlib, os, re
from pathlib import Path
from typing import Optional
from dataclasses import dataclass, field
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from data.unpaywall_client import UnpaywallClient
from data.pmc_client import PMCClient
from data.live_config import load_local_env


@dataclass
class DownloadConfig:
    """PDF 下载策略配置。"""
    # 并发控制
    max_concurrent: int = 5
    # 每条渠道的超时（秒）
    channel_timeout: int = 30
    # 下载目录
    pdf_dir: Path = PROJECT_ROOT / "data" / "cache" / "downloaded_pdfs"
    # 最大重试次数
    max_retries: int = 2
    # 渠道优先级
    channel_priority: list[str] = field(default_factory=lambda: ["authorized_fulltext", "authorized_session", "unpaywall", "pmc", "zotero", "proxy"])
    # 用户已合法获取的全文 PDF 目录；可用 CODEX_REVIEW_AUTHORIZED_PDF_DIR 覆盖。
    authorized_pdf_dir: Optional[Path] = None
    # 用户显式导出的授权 cookie 文件；可用 CODEX_REVIEW_AUTHORIZED_COOKIE_FILE 覆盖。
    authorized_cookie_file: Optional[Path] = None
    # 机构代理配置
    proxy_base_url: Optional[str] = None
    proxy_auth: Optional[dict] = None
    # Unpaywall 邮件
    unpaywall_email: str = "codex-review@agent.local"
    # 速率限制（请求/秒）
    rate_limit_rps: float = 1.0


@dataclass
class DownloadResult:
    """单篇 PDF 下载结果。"""
    doi: str
    success: bool
    pmid: str = ""
    source_id: str = ""
    title: str = ""
    channel: str = "none"
    file_path: Optional[Path] = None
    file_size_bytes: int = 0
    url_used: str = ""
    error: str = ""
    attempts: int = 0
    downloaded_at: str = ""


class PDFDownloader:
    """统一 PDF 下载器。"""

    def __init__(self, config: Optional[DownloadConfig] = None):
        load_local_env(PROJECT_ROOT)
        self.config = config or DownloadConfig()
        if self.config.authorized_pdf_dir is None and os.getenv("CODEX_REVIEW_AUTHORIZED_PDF_DIR"):
            self.config.authorized_pdf_dir = Path(os.environ["CODEX_REVIEW_AUTHORIZED_PDF_DIR"]).expanduser()
        if self.config.authorized_cookie_file is None and os.getenv("CODEX_REVIEW_AUTHORIZED_COOKIE_FILE"):
            self.config.authorized_cookie_file = Path(os.environ["CODEX_REVIEW_AUTHORIZED_COOKIE_FILE"]).expanduser()
        self.config.pdf_dir.mkdir(parents=True, exist_ok=True)

        # Lazy-init clients
        self._unpaywall: Optional[UnpaywallClient] = None
        self._pmc: Optional[PMCClient] = None

        # Stats
        self._stats = {"total": 0, "success": 0, "failed": 0, "by_channel": {}}

    @property
    def unpaywall(self) -> UnpaywallClient:
        if self._unpaywall is None:
            self._unpaywall = UnpaywallClient(email=self.config.unpaywall_email)
        return self._unpaywall

    @property
    def pmc(self) -> PMCClient:
        if self._pmc is None:
            self._pmc = PMCClient(cache_dir=self.config.pdf_dir / ".pmc_cache")
        return self._pmc

    # ---- 单 DOI 下载 ----

    def download_by_doi(self, doi: str) -> DownloadResult:
        """按 DOI 下载 PDF，自动遍历渠道优先级。"""
        doi = self._normalize_doi(doi)
        self._stats["total"] += 1

        result = DownloadResult(doi=doi, success=False)
        result = self._download_with_channels({"doi": doi}, result)
        self._record_stats(result)
        return result

    def _download_with_channels(self, record: dict, result: DownloadResult) -> DownloadResult:
        doi = self._normalize_doi(record.get("doi", result.doi))
        pmid = str(record.get("pmid", result.pmid) or "").strip()
        for channel in self.config.channel_priority:
            channel = channel.replace("-", "_")
            result.channel = channel
            result.attempts += 1

            try:
                if channel == "authorized_fulltext":
                    pdf_path = self._find_authorized_pdf(record)
                    if pdf_path:
                        result = self._use_existing_pdf_result(pdf_path, channel, result)
                        break
                    result.error = "authorized_fulltext_not_found"

                elif channel == "authorized_session":
                    pdf_bytes, url = self._download_with_authorized_session(record)
                    if pdf_bytes:
                        result = self._save_result(doi or f"pmid-{pmid}", pdf_bytes, channel, url, result)
                        break
                    result.error = "authorized_session_pdf_not_found"

                elif channel == "unpaywall" and doi:
                    pdf_url = self.unpaywall.get_best_pdf_url(doi)
                    if pdf_url:
                        pdf_bytes = self._download_url(pdf_url)
                        if pdf_bytes and self._is_valid_pdf(pdf_bytes):
                            result = self._save_result(doi, pdf_bytes, channel, pdf_url, result)
                            break

                elif channel == "pmc":
                    pdf_bytes = self.pmc.download_by_doi(doi) if doi else self.pmc.download_by_pmid(pmid)
                    if pdf_bytes and self._is_valid_pdf(pdf_bytes):
                        result = self._save_result(doi or f"pmid-{pmid}", pdf_bytes, channel, "PMC-OA", result)
                        break

                elif channel == "proxy" and self.config.proxy_base_url:
                    pdf_bytes = self._download_via_proxy(doi)
                    if pdf_bytes and self._is_valid_pdf(pdf_bytes):
                        result = self._save_result(doi, pdf_bytes, channel, str(self.config.proxy_base_url), result)
                        break

                elif channel == "zotero":
                    # Zotero Find PDF 需要 Zotero 运行并通过 API 触发
                    # 此处记录为需要 Zotero 处理的候选项
                    result.error = "zotero_find_pdf_pending — requires Zotero desktop running"
                    result.success = False
                    # Don't break — try next channel if available
                elif channel == "manual":
                    result.error = result.error or "manual_fulltext_required"

            except Exception as e:
                result.error = f"{channel}: {e}"
                if channel == self.config.channel_priority[-1]:
                    break
                continue

        result.downloaded_at = datetime.now(timezone.utc).isoformat()
        return result

    def download_record(self, record: dict) -> DownloadResult:
        """Download by record, using DOI first and PMID/PMC fallback second."""
        doi = self._normalize_doi(record.get("doi", ""))
        pmid = str(record.get("pmid", "")).strip()
        source_id = record.get("source_id", "") or (f"pmid:{pmid}" if pmid else doi)
        title = record.get("title", "")

        self._stats["total"] += 1
        result = DownloadResult(doi=doi, pmid=pmid, source_id=source_id, title=title, success=False)
        result = self._download_with_channels(record, result)
        self._record_stats(result)
        return result

    def _record_stats(self, result: DownloadResult):
        if result.success:
            self._stats["success"] += 1
            self._stats["by_channel"][result.channel] = self._stats["by_channel"].get(result.channel, 0) + 1
        else:
            self._stats["failed"] += 1

    # ---- 批量下载 ----

    def batch_download(self, dois: list[str], show_progress: bool = True) -> list[DownloadResult]:
        """并发批量下载 PDF。"""
        dois = [self._normalize_doi(d) for d in dois if d]
        results = []

        with ThreadPoolExecutor(max_workers=self.config.max_concurrent) as executor:
            futures = {executor.submit(self.download_by_doi, doi): doi for doi in dois}
            for i, future in enumerate(as_completed(futures), 1):
                result = future.result()
                results.append(result)
                if show_progress and (i % 10 == 0 or i == len(dois)):
                    print(f"  [PDF] {i}/{len(dois)}: {self._stats['success']} downloaded, {self._stats['failed']} failed")

        return results

    def batch_download_from_manifest(self, run_id: str, registry) -> list[DownloadResult]:
        """从检索结果 manifest 中提取所有 DOI 并批量下载。"""
        # Load master_records or retrieval_manifest
        records_csv = registry.get_text(run_id, "stage-1", "master_records.csv")
        if not records_csv:
            print("  [PDF] No master_records.csv found — trying raw_exports...")
            return []

        import csv, io
        records = list(csv.DictReader(io.StringIO(records_csv)))
        dois = [r.get("doi", "").strip() for r in records if r.get("doi", "").strip()]
        dois = list(set(dois))  # deduplicate

        print(f"  [PDF] Found {len(dois)} unique DOIs in master_records.csv")
        return self.batch_download(dois)

    def batch_download_records(self, records: list[dict], show_progress: bool = True) -> list[DownloadResult]:
        """Batch download PDFs from normalized records with DOI/PMID metadata."""
        unique: dict[str, dict] = {}
        for record in records:
            doi = self._normalize_doi(record.get("doi", ""))
            pmid = str(record.get("pmid", "")).strip()
            key = doi or f"pmid:{pmid}" or record.get("source_id", "")
            if key and key not in unique:
                unique[key] = record

        results = []
        with ThreadPoolExecutor(max_workers=self.config.max_concurrent) as executor:
            futures = {executor.submit(self.download_record, record): key for key, record in unique.items()}
            for i, future in enumerate(as_completed(futures), 1):
                result = future.result()
                results.append(result)
                if show_progress and (i % 10 == 0 or i == len(unique)):
                    print(f"  [PDF] {i}/{len(unique)}: {self._stats['success']} downloaded, {self._stats['failed']} failed")
        return results

    # ---- 统计 ----

    def stats(self) -> dict:
        return dict(self._stats)

    def summary_report(self) -> str:
        s = self._stats
        rate = s["success"] / s["total"] * 100 if s["total"] > 0 else 0
        lines = [
            "# PDF Download Summary",
            f"**Total attempted**: {s['total']}",
            f"**Successful**: {s['success']} ({rate:.1f}%)",
            f"**Failed**: {s['failed']}",
            f"**By channel**: {json.dumps(s['by_channel'], indent=2)}",
            f"**PDF directory**: {self.config.pdf_dir}",
        ]
        return "\n".join(lines)

    # ---- 私有 ----

    def _download_url(self, url: str) -> Optional[bytes]:
        """HTTP GET 下载 PDF。"""
        for attempt in range(self.config.max_retries + 1):
            try:
                resp = httpx.get(
                    url, timeout=self.config.channel_timeout,
                    follow_redirects=True,
                    headers={"User-Agent": "CodexReviewAgent/2.0 (mailto:codex-review@agent.local)"},
                )
                if resp.status_code == 200 and b"%PDF" in resp.content[:10]:
                    return resp.content
                elif resp.status_code == 429 and attempt < self.config.max_retries:
                    time.sleep(2 ** attempt)
            except Exception:
                if attempt < self.config.max_retries:
                    time.sleep(1)
        return None

    def _download_via_proxy(self, doi: str) -> Optional[bytes]:
        """通过机构代理下载（需要 EZProxy/OpenAthens 配置）。"""
        if not doi or not self.config.proxy_base_url:
            return None
        # 构造代理 URL（格式取决于具体的代理类型）
        # EZProxy: https://login.proxy.library.edu/login?url=https://doi.org/{doi}
        url = f"{self.config.proxy_base_url.rstrip('/')}/login?url=https://doi.org/{doi}"
        return self._download_url(url)

    def _download_with_authorized_session(self, record: dict) -> tuple[Optional[bytes], str]:
        cookie_file = self.config.authorized_cookie_file
        if not cookie_file or not cookie_file.exists():
            return None, ""
        cookies = self._load_cookie_file(cookie_file)
        if not cookies:
            return None, ""

        urls = self._candidate_authorized_urls(record)
        with httpx.Client(cookies=cookies, follow_redirects=True, timeout=self.config.channel_timeout, trust_env=False) as client:
            for url in urls:
                try:
                    resp = client.get(url, headers={"User-Agent": "CodexReviewAgent/2.0"})
                    if resp.status_code == 200 and self._is_valid_pdf(resp.content):
                        return resp.content, str(resp.url)
                    if resp.status_code == 200 and "text/html" in resp.headers.get("content-type", ""):
                        for pdf_url in self._discover_pdf_urls(resp.text, str(resp.url)):
                            pdf_resp = client.get(pdf_url, headers={"User-Agent": "CodexReviewAgent/2.0"})
                            if pdf_resp.status_code == 200 and self._is_valid_pdf(pdf_resp.content):
                                return pdf_resp.content, str(pdf_resp.url)
                except Exception:
                    continue
        return None, ""

    def _candidate_authorized_urls(self, record: dict) -> list[str]:
        urls = []
        for field in ["pdf_url", "publisher_pdf_url", "fulltext_url", "url"]:
            value = str(record.get(field, "") or "").strip()
            if value.startswith(("http://", "https://")):
                urls.append(value)
        doi = self._normalize_doi(record.get("doi", ""))
        if doi:
            urls.append(f"https://doi.org/{doi}")
        return list(dict.fromkeys(urls))

    @staticmethod
    def _discover_pdf_urls(html: str, base_url: str) -> list[str]:
        candidates = []
        for pattern in [
            r'<meta[^>]+name=["\']citation_pdf_url["\'][^>]+content=["\']([^"\']+)["\']',
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']citation_pdf_url["\']',
            r'href=["\']([^"\']+\.pdf(?:\?[^"\']*)?)["\']',
            r'href=["\']([^"\']*/pdf/[^"\']*)["\']',
        ]:
            candidates.extend(re.findall(pattern, html, flags=re.I))
        return [urljoin(base_url, url) for url in dict.fromkeys(candidates)]

    @staticmethod
    def _load_cookie_file(path: Path) -> dict[str, str]:
        text = path.read_text(encoding="utf-8")
        try:
            payload = json.loads(text)
            if isinstance(payload, dict):
                raw = payload.get("cookies", payload)
                if isinstance(raw, dict):
                    return {str(k): str(v) for k, v in raw.items()}
                if isinstance(raw, list):
                    return {str(item["name"]): str(item["value"]) for item in raw if item.get("name") and item.get("value")}
            if isinstance(payload, list):
                return {str(item["name"]): str(item["value"]) for item in payload if item.get("name") and item.get("value")}
        except json.JSONDecodeError:
            pass
        cookies = {}
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "\t" in line:
                parts = line.split("\t")
                if len(parts) >= 7:
                    cookies[parts[5]] = parts[6]
            elif "=" in line:
                key, value = line.split("=", 1)
                cookies[key.strip()] = value.strip()
        return cookies

    def _find_authorized_pdf(self, record: dict) -> Optional[Path]:
        directory = self.config.authorized_pdf_dir
        if not directory or not directory.exists():
            return None
        doi = self._normalize_doi(record.get("doi", ""))
        keys = []
        if doi:
            keys.extend([hashlib.md5(doi.encode()).hexdigest()[:12], self._safe_key(doi)])
        for value in [record.get("pmid", ""), record.get("source_id", ""), record.get("title", "")[:80]]:
            safe = self._safe_key(str(value))
            if safe:
                keys.append(safe)
        # ponytail: O(n) scan is fine for a local authorized-PDF folder; add an index if it grows large.
        for path in sorted(directory.rglob("*.pdf")):
            name = self._safe_key(path.name)
            if any(key and key in name for key in keys) and self._is_valid_pdf_file(path):
                return path
        return None

    def _use_existing_pdf_result(self, path: Path, channel: str, result: DownloadResult) -> DownloadResult:
        result.success = True
        result.channel = channel
        result.file_path = path
        result.file_size_bytes = path.stat().st_size
        result.url_used = f"file:{path}"
        result.error = ""
        return result

    def _save_result(self, doi: str, pdf_bytes: bytes, channel: str,
                     source_url: str, result: DownloadResult) -> DownloadResult:
        """保存 PDF 到磁盘并更新结果。"""
        # 用 DOI 的 hash 作为文件名前缀避免路径过长
        doi_hash = hashlib.md5(doi.encode()).hexdigest()[:12]
        safe_name = doi.replace("/", "_").replace(":", "_")[:80]
        file_path = self.config.pdf_dir / f"{doi_hash}_{safe_name}.pdf"
        file_path.write_bytes(pdf_bytes)

        result.success = True
        result.channel = channel
        result.file_path = file_path
        result.file_size_bytes = len(pdf_bytes)
        result.url_used = source_url
        return result

    @staticmethod
    def _is_valid_pdf(content: bytes) -> bool:
        """检查字节流是否为有效 PDF。"""
        if not content or len(content) < 100:
            return False
        return content[:5] == b"%PDF-"

    @staticmethod
    def _is_valid_pdf_file(path: Path) -> bool:
        try:
            return path.stat().st_size >= 100 and path.read_bytes()[:5] == b"%PDF-"
        except Exception:
            return False

    @staticmethod
    def _normalize_doi(doi: str) -> str:
        doi = (doi or "").strip().lower()
        for prefix in ["https://doi.org/", "http://dx.doi.org/", "doi:"]:
            doi = doi.removeprefix(prefix)
        return doi

    @staticmethod
    def _safe_key(value: str) -> str:
        return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")


# ---- CLI ----
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="PDF Downloader")
    parser.add_argument("--doi", default=None, help="Single DOI to download")
    parser.add_argument("--run-id", default=None, help="Run ID to batch download from master_records.csv")
    parser.add_argument("--batch", nargs="*", default=[], help="Multiple DOIs to download")
    parser.add_argument("--concurrent", type=int, default=5, help="Max concurrent downloads")
    parser.add_argument("--authorized-pdf-dir", default=None, help="Directory of authorized local PDFs")
    parser.add_argument("--authorized-cookie-file", default=None, help="Explicitly exported authorized cookie file")
    parser.add_argument("--output", default=None, help="Output JSON path")
    args = parser.parse_args()

    config = DownloadConfig(
        max_concurrent=args.concurrent,
        authorized_pdf_dir=Path(args.authorized_pdf_dir).expanduser() if args.authorized_pdf_dir else None,
        authorized_cookie_file=Path(args.authorized_cookie_file).expanduser() if args.authorized_cookie_file else None,
    )
    downloader = PDFDownloader(config)

    if args.doi:
        result = downloader.download_by_doi(args.doi)
        print(json.dumps({"doi": result.doi, "success": result.success,
                          "channel": result.channel, "path": str(result.file_path) if result.file_path else None,
                          "error": result.error}, indent=2, ensure_ascii=False))
    elif args.batch:
        results = downloader.batch_download(args.batch)
        for r in results:
            status = "✓" if r.success else "✗"
            print(f"  {status} {r.doi}: {r.channel} ({r.file_size_bytes} bytes) {r.error}")
        print(f"\n{downloader.summary_report()}")
    elif args.run_id:
        from orchestrator.artifact_registry.registry import ArtifactRegistry
        reg = ArtifactRegistry(PROJECT_ROOT / "artifacts", PROJECT_ROOT / "schemas")
        results = downloader.batch_download_from_manifest(args.run_id, reg)
        for r in results:
            status = "✓" if r.success else "✗"
            print(f"  {status} {r.doi}: {r.channel} {r.error}")
        print(f"\n{downloader.summary_report()}")
