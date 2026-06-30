"""
Zotero Web API Client — 完整文献中台接口。

Supports: collections CRUD, items CRUD, batch import, PDF attachment linking,
  incremental sync (since version), tag management, export formats.

Reference: https://www.zotero.org/support/dev/web_api/v3/

Usage:
  from data.zotero_client import ZoteroClient
  z = ZoteroClient(api_key="...", library_id="...", library_type="user")
  items = z.get_items(limit=100)
  z.create_collection("My Collection", parent_key=None)
"""

import json
import time
import sys
from pathlib import Path
from typing import Optional, Any
from urllib.parse import urljoin

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))


class ZoteroClient:
    """Zotero Web API v3 客户端。"""

    BASE_URL = "https://api.zotero.org"

    def __init__(
        self,
        api_key: str,
        library_id: str,
        library_type: str = "user",  # "user" or "group"
    ):
        self.api_key = api_key
        self.library_id = library_id
        self.library_type = library_type
        self._last_request_time = 0.0
        self._min_interval = 0.3  # ~3 req/s

    def _rate_limit(self):
        elapsed = time.monotonic() - self._last_request_time
        if elapsed < self._min_interval:
            time.sleep(self._min_interval - elapsed)
        self._last_request_time = time.monotonic()

    @property
    def _base_path(self) -> str:
        return f"/{self.library_type}s/{self.library_id}"

    def _headers(self, extra: dict = None) -> dict:
        h = {
            "Zotero-API-Key": self.api_key,
            "Zotero-API-Version": "3",
            "User-Agent": "CodexReviewAgent/1.0",
        }
        if extra:
            h.update(extra)
        return h

    def _request(self, method: str, path: str, params: dict = None,
                 data: Any = None) -> httpx.Response:
        self._rate_limit()
        url = urljoin(self.BASE_URL, path)
        resp = httpx.request(
            method, url, headers=self._headers(), params=params,
            json=data, timeout=30,
        )
        resp.raise_for_status()
        return resp

    def _get_paginated(self, path: str, params: dict = None, limit: int = 100,
                       max_items: int = 500) -> list[dict]:
        """Handle Zotero pagination (Link header / start param)."""
        params = (params or {}).copy()
        params.setdefault("limit", min(limit, 100))
        items = []
        start = 0
        while len(items) < max_items:
            params["start"] = start
            resp = self._request("GET", path, params=params)
            batch = resp.json()
            if not batch:
                break
            items.extend(batch)
            start += len(batch)
            if "Total-Results" in resp.headers:
                total = int(resp.headers["Total-Results"])
                if start >= total:
                    break
        return items[:max_items]

    # ==================== Collections ====================

    def get_collections(self, limit: int = 100) -> list[dict]:
        """获取顶层 collections 列表。"""
        return self._get_paginated(
            f"{self._base_path}/collections",
            limit=limit,
        )

    def get_collection(self, collection_key: str) -> dict:
        """获取单个 collection 详情。"""
        resp = self._request("GET", f"{self._base_path}/collections/{collection_key}")
        return resp.json()

    def get_subcollections(self, collection_key: str) -> list[dict]:
        """获取某 collection 的子 collections。"""
        return self._get_paginated(
            f"{self._base_path}/collections/{collection_key}/collections",
        )

    def create_collection(
        self, name: str, parent_key: Optional[str] = None
    ) -> dict:
        """创建新 collection，返回创建的 collection 对象。"""
        data = {"name": name}
        if parent_key:
            data["parentCollection"] = parent_key
        resp = self._request(
            "POST", f"{self._base_path}/collections", data=[data],
        )
        result = resp.json()
        return result.get("successful", {}).get("0", result)

    def ensure_collection_hierarchy(self, hierarchy: dict) -> dict[str, str]:
        """
        确保 collection 层级存在，不存在则创建。

        hierarchy: {
            "root": "Codex Reviews",
            "children": ["01_Raw_Import", "02_Screening", "03_Fulltext"],
            "nested": {
                "04_By_Chapter": ["Introduction", "Mechanisms", "Discussion"]
            }
        }
        返回 {name: collection_key} 的映射。
        """
        # Get existing
        existing = {c["data"]["name"]: c["key"] for c in self.get_collections()}
        key_map = {}

        # Create root
        root_name = hierarchy.get("root", "Codex Reviews")
        if root_name not in existing:
            new_coll = self.create_collection(root_name)
            key_map[root_name] = new_coll["key"]
        else:
            key_map[root_name] = existing[root_name]

        # Create children
        for child in hierarchy.get("children", []):
            if child not in existing:
                new_coll = self.create_collection(child, parent_key=key_map[root_name])
                key_map[child] = new_coll.get("key", new_coll.get("data", {}).get("key", ""))
            else:
                key_map[child] = existing[child]

        # Create nested
        for parent_name, children in hierarchy.get("nested", {}).items():
            if parent_name not in key_map:
                if parent_name not in existing:
                    p = self.create_collection(parent_name, parent_key=key_map[root_name])
                    key_map[parent_name] = p.get("key", p.get("data", {}).get("key", ""))
                else:
                    key_map[parent_name] = existing[parent_name]
            for child in children:
                if child not in existing:
                    c = self.create_collection(child, parent_key=key_map[parent_name])
                    key_map[child] = c.get("key", c.get("data", {}).get("key", ""))

        return key_map

    # ==================== Items ====================

    def get_items(self, collection_key: Optional[str] = None,
                  limit: int = 100, since: Optional[int] = None,
                  item_type: Optional[str] = None) -> list[dict]:
        """获取 items，可选按 collection / since version 过滤。"""
        if collection_key:
            path = f"{self._base_path}/collections/{collection_key}/items"
        else:
            path = f"{self._base_path}/items"

        params = {}
        if since is not None:
            params["since"] = since
        if item_type:
            params["itemType"] = item_type

        return self._get_paginated(path, params=params, limit=limit)

    def get_item(self, item_key: str) -> dict:
        resp = self._request("GET", f"{self._base_path}/items/{item_key}")
        return resp.json()

    def get_item_children(self, item_key: str) -> list[dict]:
        """获取附件/笔记等子项。"""
        return self._get_paginated(f"{self._base_path}/items/{item_key}/children")

    def get_item_attachments(self, item_key: str) -> list[dict]:
        """获取某条目的 PDF 附件。"""
        children = self.get_item_children(item_key)
        return [c for c in children if c.get("data", {}).get("itemType") == "attachment"]

    def linked_pdf_attachment_paths(self, item_key: str) -> list[Path]:
        """Return local linked-file PDF paths already attached to a Zotero item."""
        paths = []
        for attachment in self.get_item_attachments(item_key):
            data = attachment.get("data", {})
            if data.get("contentType") != "application/pdf":
                continue
            raw_path = data.get("path") or data.get("filename") or ""
            if not raw_path or str(raw_path).startswith("attachments:"):
                continue
            path = Path(raw_path).expanduser()
            if path.exists():
                paths.append(path)
        return paths

    def create_items(self, items: list[dict], collection_key: Optional[str] = None) -> dict:
        """批量创建 items。每个 item 为 Zotero JSON 格式。返回成功/失败报告。"""
        # Zotero API: POST /items with JSON body (array)
        path = f"{self._base_path}/items"
        resp = self._request("POST", path, data=items)
        result = resp.json()

        # If collection specified, add items to it
        if collection_key:
            created_keys = [
                v for k, v in result.get("success", {}).items()
            ]
            if created_keys:
                self.add_items_to_collection(collection_key, created_keys)

        return result

    def add_items_to_collection(self, collection_key: str, item_keys: list[str]):
        """将现有 items 加入某 collection。"""
        path = f"{self._base_path}/collections/{collection_key}/items"
        self._request("POST", path, data=item_keys)

    def update_item(self, item_key: str, data: dict):
        """更新 item 元数据。"""
        self._request("PATCH", f"{self._base_path}/items/{item_key}", data=data)

    def delete_item(self, item_key: str):
        self._request("DELETE", f"{self._base_path}/items/{item_key}")

    # ==================== Attachments ====================

    def attach_pdf_to_item(self, parent_item_key: str, pdf_path: Path,
                          title: Optional[str] = None) -> dict:
        """Create linked-file attachment metadata for a local authorized PDF."""
        pdf_path = Path(pdf_path).expanduser().resolve()
        if not pdf_path.exists():
            raise FileNotFoundError(pdf_path)
        attachment = {
            "itemType": "attachment",
            "parentItem": parent_item_key,
            "linkMode": "linked_file",
            "title": title or pdf_path.stem,
            "contentType": "application/pdf",
            "filename": pdf_path.name,
            "path": str(pdf_path),
        }
        path = f"{self._base_path}/items/{parent_item_key}/children"
        resp = self._request("POST", path, data=[attachment])
        return resp.json()

    # ==================== Tags ====================

    def get_tags(self) -> list[dict]:
        resp = self._request("GET", f"{self._base_path}/tags")
        return resp.json()

    def add_tags(self, item_key: str, tags: list[str]):
        """为条目添加标签。"""
        tag_data = [{"tag": t} for t in tags]
        self._request("POST", f"{self._base_path}/items/{item_key}/tags", data=tag_data)

    # ==================== Search ====================

    def search(self, query: str, item_type: Optional[str] = None,
               limit: int = 100) -> list[dict]:
        params = {"q": query}
        if item_type:
            params["itemType"] = item_type
        return self._get_paginated(
            f"{self._base_path}/items", params=params, limit=limit,
        )

    def find_by_doi(self, doi: str) -> Optional[dict]:
        """按 DOI 精确查找。"""
        doi = doi.strip().lower()
        doi = doi.removeprefix("https://doi.org/").removeprefix("http://dx.doi.org/")
        items = self.search(doi, limit=5)
        for item in items:
            item_doi = item.get("data", {}).get("DOI", "").lower()
            if item_doi == doi:
                return item
        return None

    def find_by_doi_or_title(self, doi: str, title: str) -> Optional[dict]:
        found = self.find_by_doi(doi) if doi else None
        if found or not title:
            return found
        wanted_title = " ".join(title.lower().split())
        wanted_doi = doi.strip().lower()
        for item in self.search(title[:160], limit=10):
            data = item.get("data", {})
            item_title = " ".join(data.get("title", "").lower().split())
            item_doi = data.get("DOI", "").lower()
            if item_doi == wanted_doi or item_title == wanted_title:
                return item
        return None

    # ==================== Export ====================

    def export_items(self, item_keys: list[str], format: str = "bibtex") -> str:
        """以指定格式导出 items。format: bibtex, ris, csljson, ..."""
        params = {"format": format}
        path = f"{self._base_path}/items"
        if item_keys:
            params["itemKey"] = ",".join(item_keys)
        extra_headers = {"Accept": f"application/x-{format}"}
        # 临时覆盖 headers 的方法 — 修改 _request 调用
        self._rate_limit()
        url = urljoin(self.BASE_URL, path)
        resp = httpx.request(
            "GET", url,
            headers=self._headers(extra_headers),
            params=params,
            timeout=30,
        )
        resp.raise_for_status()
        return resp.text

    # ==================== Sync ====================

    def get_last_modified_version(self) -> int:
        """获取库的最后修改版本号（用于增量同步）。"""
        resp = self._request("GET", f"{self._base_path}/items", params={"limit": 1})
        return int(resp.headers.get("Last-Modified-Version", 0))

    def get_changed_items(self, since_version: int) -> list[dict]:
        """获取自某版本号以来变更的所有 items。"""
        return self.get_items(since=since_version, limit=500)


# ---- CLI ----
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Zotero Web API Client")
    sub = parser.add_subparsers(dest="command")

    p_ls = sub.add_parser("collections", help="List collections")
    p_ls.add_argument("--api-key", required=True)
    p_ls.add_argument("--library-id", required=True)
    p_ls.add_argument("--library-type", default="user")

    p_search = sub.add_parser("search", help="Search items")
    p_search.add_argument("--api-key", required=True)
    p_search.add_argument("--library-id", required=True)
    p_search.add_argument("query", help="Search query")
    p_search.add_argument("--limit", type=int, default=20)

    args = parser.parse_args()
    client = ZoteroClient(
        api_key=args.api_key,
        library_id=args.library_id if hasattr(args, 'library_id') else "0",
        library_type=getattr(args, 'library_type', 'user'),
    )

    if args.command == "collections":
        cols = client.get_collections()
        for c in cols:
            d = c.get("data", {})
            print(f"[{c['key']}] {d.get('name', '?')} (items: {d.get('meta', {}).get('numItems', 0)})")
    elif args.command == "search":
        items = client.search(args.query, limit=args.limit)
        for i in items:
            d = i.get("data", {})
            print(f"[{i['key']}] {d.get('title', '?')[:80]} ({d.get('date', '?')})")
