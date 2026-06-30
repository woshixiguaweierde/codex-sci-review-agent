"""
Unpaywall API Client — 查询文献的 OA（开放获取）可用性。

Unpaywall 是一个免费的学术论文 OA 状态数据库，覆盖 5000 万+ 篇论文。
每天 100k 请求无需 API key（有 key 可提高限制）。

返回每个 DOI 的所有合法免费版本 URL（出版商版本、预印本、仓储版本）。

用法:
  from data.unpaywall_client import UnpaywallClient
  client = UnpaywallClient(email="your@email.edu")
  result = client.get_oa_locations("10.1038/nrcardio.2024.001")
  # result = {"is_oa": True, "best_pdf_url": "...", "oa_locations": [...], ...}
"""

import json, sys, time
from pathlib import Path
from typing import Optional
from datetime import datetime, timezone

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))


class UnpaywallClient:
    """Unpaywall REST API v2 客户端。"""

    BASE_URL = "https://api.unpaywall.org/v2"

    def __init__(self, email: str = "codex-review@agent.local"):
        self.email = email
        self._last_request = 0.0
        self._min_interval = 0.1  # 10 req/s max (generous)

    def _rate_limit(self):
        elapsed = time.monotonic() - self._last_request
        if elapsed < self._min_interval:
            time.sleep(self._min_interval - elapsed)
        self._last_request = time.monotonic()

    def get_oa_info(self, doi: str) -> Optional[dict]:
        """获取完整的 Unpaywall OA 信息。"""
        doi = self._normalize_doi(doi)
        if not doi:
            return None

        self._rate_limit()
        url = f"{self.BASE_URL}/{doi}"
        params = {"email": self.email}

        try:
            resp = httpx.get(url, params=params, timeout=15)
            if resp.status_code == 404:
                return {"is_oa": False, "doi": doi, "oa_locations": [],
                        "oa_status": "closed", "message": "DOI not in Unpaywall database"}
            resp.raise_for_status()
            data = resp.json()
            return {
                "is_oa": data.get("is_oa", False),
                "doi": doi,
                "oa_status": data.get("oa_status", "unknown"),
                "oa_locations": data.get("oa_locations", []),
                "best_oa_location": data.get("best_oa_location"),
                "title": data.get("title", ""),
                "journal_name": data.get("journal_name", ""),
                "publisher": data.get("publisher", ""),
                "published_date": data.get("published_date", ""),
                "genre": data.get("genre", ""),
                "updated": data.get("updated", ""),
            }
        except Exception as e:
            return {"is_oa": False, "doi": doi, "oa_locations": [],
                    "oa_status": "error", "error": str(e)}

    def get_best_pdf_url(self, doi: str) -> Optional[str]:
        """获取最优先的 PDF 下载 URL。优先级: 出版商版本 > 仓储版本 > 预印本。"""
        info = self.get_oa_info(doi)
        if not info or not info.get("is_oa"):
            return None

        best = info.get("best_oa_location")
        if best and best.get("url_for_pdf"):
            return best["url_for_pdf"]

        # Fallback: search all locations
        for loc in info.get("oa_locations", []):
            if loc.get("url_for_pdf"):
                return loc["url_for_pdf"]

        return None

    def get_all_pdf_urls(self, doi: str) -> list[dict]:
        """获取所有可用的 OA PDF URL，按优先级排序。"""
        info = self.get_oa_info(doi)
        if not info or not info.get("is_oa"):
            return []

        urls = []
        for loc in info.get("oa_locations", []):
            if loc.get("url_for_pdf"):
                urls.append({
                    "url": loc["url_for_pdf"],
                    "host_type": loc.get("host_type", "unknown"),
                    "version": loc.get("version", "unknown"),
                    "license": loc.get("license", "unknown"),
                    "is_best": loc == info.get("best_oa_location"),
                })

        # Sort: best first, then publisher, then repository, then preprint
        priority = {"publisher": 0, "repository": 1, "preprint": 2}
        urls.sort(key=lambda u: (not u["is_best"], priority.get(u["host_type"], 99)))
        return urls

    def batch_check(self, dois: list[str]) -> dict[str, dict]:
        """批量检查多个 DOI 的 OA 状态。"""
        results = {}
        for i, doi in enumerate(dois):
            info = self.get_oa_info(doi)
            results[doi] = info
            # Print progress for large batches
            if (i + 1) % 10 == 0:
                oa_count = sum(1 for v in results.values() if v and v.get("is_oa"))
                print(f"  [Unpaywall] {i+1}/{len(dois)} checked, {oa_count} OA found")
        return results

    @staticmethod
    def _normalize_doi(doi: str) -> Optional[str]:
        doi = doi.strip().lower()
        for prefix in ["https://doi.org/", "http://dx.doi.org/", "doi:"]:
            doi = doi.removeprefix(prefix)
        return doi if doi else None


# ---- CLI ----
if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="Unpaywall OA Checker")
    p.add_argument("doi", help="DOI to check")
    args = p.parse_args()
    client = UnpaywallClient()
    info = client.get_oa_info(args.doi)
    print(json.dumps(info, indent=2, ensure_ascii=False))
