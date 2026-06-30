"""
CrossRef API Client.

Supports: DOI metadata resolution, reference parsing, journal info.
"""

import json
import sys
from pathlib import Path
from typing import Optional

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))


class CrossRefClient:
    """CrossRef REST API client."""

    BASE_URL = "https://api.crossref.org"

    def __init__(self, polite_email: str = "user@example.com"):
        self.polite_email = polite_email

    def _headers(self) -> dict:
        return {"User-Agent": f"CodexReviewAgent/1.0 (mailto:{self.polite_email})"}

    def resolve_doi(self, doi: str) -> Optional[dict]:
        """Resolve a DOI to full metadata."""
        doi = doi.strip().lower()
        for prefix in ["https://doi.org/", "http://dx.doi.org/", "doi:"]:
            doi = doi.removeprefix(prefix)

        url = f"{self.BASE_URL}/works/{doi}"
        resp = httpx.get(url, headers=self._headers(), timeout=15)
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return resp.json().get("message")

    def search_by_title(self, title: str, rows: int = 5) -> list[dict]:
        """Search CrossRef by title."""
        url = f"{self.BASE_URL}/works"
        params = {"query.title": title, "rows": rows}
        resp = httpx.get(url, headers=self._headers(), params=params, timeout=15)
        resp.raise_for_status()
        items = resp.json().get("message", {}).get("items", [])
        return items

    def get_journal_info(self, issn: str) -> Optional[dict]:
        """Get journal-level metadata by ISSN."""
        url = f"{self.BASE_URL}/journals/{issn}"
        resp = httpx.get(url, headers=self._headers(), timeout=15)
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return resp.json().get("message")

    def extract_metadata(self, doi: str) -> Optional[dict]:
        """Extract standardized metadata from a DOI:
        Returns {title, authors, year, journal, doi, volume, issue, pages, abstract, type}
        """
        msg = self.resolve_doi(doi)
        if not msg:
            return None

        authors = []
        for a in msg.get("author", [])[:15]:
            family = a.get("family", "")
            given = a.get("given", "")
            if family:
                authors.append(f"{family}, {given}".strip()) if given else authors.append(family)

        published = msg.get("published-print", {}) or msg.get("published-online", {})
        date_parts = published.get("date-parts", [[0]])[0]

        return {
            "title": "; ".join(msg.get("title", [])),
            "authors": authors,
            "year": str(date_parts[0]) if date_parts else "",
            "journal": "; ".join(msg.get("container-title", [])),
            "doi": msg.get("DOI", doi),
            "volume": msg.get("volume", ""),
            "issue": msg.get("issue", ""),
            "pages": msg.get("page", ""),
            "abstract": msg.get("abstract", ""),
            "type": msg.get("type", ""),
            "publisher": msg.get("publisher", ""),
            "references_count": msg.get("references-count", 0),
            "is_referenced_by_count": msg.get("is-referenced-by-count", 0),
        }


# ---- CLI ----
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="CrossRef API Client")
    sub = parser.add_subparsers(dest="command")

    p_doi = sub.add_parser("doi", help="Resolve a DOI")
    p_doi.add_argument("doi", help="DOI to resolve")

    p_search = sub.add_parser("search", help="Search by title")
    p_search.add_argument("title", help="Title to search")

    args = parser.parse_args()
    client = CrossRefClient()

    if args.command == "doi":
        result = client.extract_metadata(args.doi)
        print(json.dumps(result, indent=2, ensure_ascii=False))
    elif args.command == "search":
        result = client.search_by_title(args.title)
        print(json.dumps(result, indent=2, ensure_ascii=False))
