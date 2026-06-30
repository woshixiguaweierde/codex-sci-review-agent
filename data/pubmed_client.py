"""
PubMed / Entrez API Client.

Supports: esearch, efetch, esummary for systematic review retrieval.
Rate limit: ≤3 requests/second (NCBI guideline, enforced with sleep).
"""

import json
import os
import time
import sys
from pathlib import Path
from typing import Optional

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
from data.live_config import load_local_env


class PubMedClient:
    """NCBI Entrez E-utilities client for PubMed."""

    BASE_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

    def __init__(
        self,
        api_key: Optional[str] = None,
        tool: str = "codex-sci-review-agent",
        email: Optional[str] = None,
    ):
        load_local_env(PROJECT_ROOT)
        self.api_key = api_key or os.getenv("NCBI_API_KEY")
        self.tool = tool
        self.email = email or os.getenv("NCBI_EMAIL")
        self._last_request_time = 0.0
        self._min_interval = 0.34  # ~3 req/s

    def _rate_limit(self):
        elapsed = time.monotonic() - self._last_request_time
        if elapsed < self._min_interval:
            time.sleep(self._min_interval - elapsed)
        self._last_request_time = time.monotonic()

    def _params(self, **extra) -> dict:
        p = {"tool": self.tool, "retmode": "json"}
        if self.api_key:
            p["api_key"] = self.api_key
        if self.email:
            p["email"] = self.email
        p.update(extra)
        return p

    def search(self, query: str, db: str = "pubmed", retmax: int = 5000,
               sort: str = "relevance", **kwargs) -> dict:
        """Execute esearch. Returns {count, id_list, ...}"""
        self._rate_limit()
        params = self._params(db=db, term=query, retmax=retmax, sort=sort, **kwargs)
        url = f"{self.BASE_URL}/esearch.fcgi"
        resp = httpx.get(url, params=params, timeout=30)
        resp.raise_for_status()
        return resp.json()

    def fetch(self, ids: list[str], db: str = "pubmed",
              rettype: str = "abstract", retmode: str = "text") -> str:
        """Execute efetch. Returns raw text (abstract/ris/medline)."""
        self._rate_limit()
        params = self._params(db=db, id=",".join(ids), rettype=rettype, retmode=retmode)
        url = f"{self.BASE_URL}/efetch.fcgi"
        resp = httpx.get(url, params=params, timeout=60)
        resp.raise_for_status()
        return resp.text

    def fetch_ris(self, ids: list[str]) -> str:
        """Fetch records in RIS format."""
        return self.fetch(ids, rettype="ris", retmode="text")

    def fetch_bibtex(self, ids: list[str]) -> str:
        """Fetch records in MEDLINE format (convert to BibTeX externally)."""
        return self.fetch(ids, rettype="medline", retmode="text")

    def summaries(self, ids: list[str], db: str = "pubmed") -> dict:
        """Execute esummary. Returns the raw JSON document."""
        if not ids:
            return {"result": {"uids": []}}
        self._rate_limit()
        params = self._params(db=db, id=",".join(ids))
        url = f"{self.BASE_URL}/esummary.fcgi"
        resp = httpx.get(url, params=params, timeout=60)
        resp.raise_for_status()
        return resp.json()

    def fetch_abstracts_xml(self, ids: list[str]) -> str:
        """Fetch PubMed XML for abstracts and article ids."""
        if not ids:
            return ""
        return self.fetch(ids, db="pubmed", rettype="abstract", retmode="xml")

    def search_records(self, query: str, retmax: int = 50, sort: str = "relevance") -> dict:
        """
        Search PubMed and return normalized records suitable for review artifacts.

        Returns:
          {
            "query": str,
            "count": int,
            "ids": [pmid],
            "records": [{pmid, doi, title, authors, journal, year, abstract, ...}]
          }
        """
        search_result = self.search(query, db="pubmed", retmax=retmax, sort=sort)
        esearch = search_result.get("esearchresult", {})
        ids = esearch.get("idlist", [])
        count = int(esearch.get("count", 0))
        summary_doc = self.summaries(ids) if ids else {"result": {"uids": []}}
        abstracts = self._parse_pubmed_xml(self.fetch_abstracts_xml(ids)) if ids else {}

        records = []
        result = summary_doc.get("result", {})
        for pmid in result.get("uids", []):
            item = result.get(pmid, {})
            record = self._normalize_summary_record(pmid, item)
            if pmid in abstracts:
                record.update({k: v for k, v in abstracts[pmid].items() if v})
            records.append(record)

        return {"query": query, "count": count, "ids": ids, "records": records}

    def search_and_fetch_all(self, query: str, db: str = "pubmed",
                             batch_size: int = 200, max_results: int = 5000) -> str:
        """Search and fetch all results in RIS format, with pagination."""
        # Step 1: search
        search_result = self.search(query, db=db, retmax=max_results,
                                     usehistory="y")
        count = int(search_result.get("esearchresult", {}).get("count", 0))
        id_list = search_result.get("esearchresult", {}).get("idlist", [])

        if count == 0 or not id_list:
            return ""

        # Use history for large result sets
        webenv = search_result.get("esearchresult", {}).get("webenv", "")
        query_key = search_result.get("esearchresult", {}).get("querykey", "")

        # Step 2: fetch in batches
        all_ris = []
        if webenv and int(count) > batch_size:
            for start in range(0, int(count), batch_size):
                self._rate_limit()
                params = self._params(
                    db=db, rettype="ris", retmode="text",
                    webenv=webenv, query_key=query_key,
                    retstart=start, retmax=batch_size,
                )
                url = f"{self.BASE_URL}/efetch.fcgi"
                resp = httpx.get(url, params=params, timeout=60)
                resp.raise_for_status()
                all_ris.append(resp.text)
        else:
            all_ris.append(self.fetch_ris(id_list))

        return "\n".join(all_ris)

    def get_count(self, query: str, db: str = "pubmed") -> int:
        """Get hit count without retrieving results."""
        result = self.search(query, db=db, retmax=0)
        return int(result.get("esearchresult", {}).get("count", 0))

    @staticmethod
    def records_to_ris(records: list[dict]) -> str:
        """Render normalized records to RIS for Zotero import."""
        lines = []
        for rec in records:
            lines.append("TY  - JOUR")
            if rec.get("title"):
                lines.append(f"TI  - {rec['title']}")
            for author in rec.get("authors", [])[:20]:
                if author:
                    lines.append(f"AU  - {author}")
            if rec.get("year"):
                lines.append(f"PY  - {rec['year']}")
            if rec.get("doi"):
                lines.append(f"DO  - {rec['doi']}")
            if rec.get("journal"):
                lines.append(f"JO  - {rec['journal']}")
            if rec.get("pmid"):
                lines.append(f"ID  - PMID:{rec['pmid']}")
            if rec.get("pmcid"):
                lines.append(f"UR  - https://www.ncbi.nlm.nih.gov/pmc/articles/{rec['pmcid']}/")
            if rec.get("abstract"):
                lines.append(f"AB  - {rec['abstract'][:4000]}")
            lines.append("ER  - ")
            lines.append("")
        return "\n".join(lines)

    @staticmethod
    def _normalize_summary_record(pmid: str, item: dict) -> dict:
        article_ids = item.get("articleids", []) or []
        doi = ""
        pmcid = ""
        for article_id in article_ids:
            id_type = article_id.get("idtype", "").lower()
            value = article_id.get("value", "")
            if id_type == "doi":
                doi = value
            elif id_type in {"pmc", "pmcid"}:
                pmcid = value if value.startswith("PMC") else f"PMC{value}"

        authors = []
        for author in item.get("authors", []) or []:
            name = author.get("name", "")
            if name:
                authors.append(name)

        pubdate = item.get("pubdate", "") or item.get("epubdate", "")
        year = ""
        if pubdate:
            import re

            m = re.search(r"(19|20)\d{2}", pubdate)
            if m:
                year = m.group(0)

        return {
            "source_id": f"pmid:{pmid}",
            "pmid": pmid,
            "pmcid": pmcid,
            "doi": doi,
            "title": item.get("title", "").rstrip("."),
            "authors": authors,
            "journal": item.get("fulljournalname") or item.get("source", ""),
            "year": year,
            "pubdate": pubdate,
            "publication_types": item.get("pubtype", []) or [],
            "volume": item.get("volume", ""),
            "issue": item.get("issue", ""),
            "pages": item.get("pages", ""),
            "sortpubdate": item.get("sortpubdate", ""),
        }

    @staticmethod
    def _parse_pubmed_xml(xml_text: str) -> dict[str, dict]:
        """Parse a small PubMed XML payload into {pmid: {abstract, doi, pmcid}}."""
        if not xml_text:
            return {}
        from lxml import etree

        try:
            root = etree.fromstring(xml_text.encode("utf-8"))
        except etree.XMLSyntaxError:
            return {}

        parsed: dict[str, dict] = {}
        for article in root.xpath(".//PubmedArticle"):
            pmid_nodes = article.xpath(".//MedlineCitation/PMID/text()")
            if not pmid_nodes:
                continue
            pmid = str(pmid_nodes[0])
            abstract_parts = [str(t).strip() for t in article.xpath(".//Abstract/AbstractText//text()") if str(t).strip()]
            data = {"abstract": " ".join(abstract_parts)}
            for id_node in article.xpath(".//PubmedData/ArticleIdList/ArticleId"):
                id_type = id_node.get("IdType", "").lower()
                value = "".join(id_node.itertext()).strip()
                if id_type == "doi":
                    data["doi"] = value
                elif id_type == "pmc":
                    data["pmcid"] = value
            parsed[pmid] = data
        return parsed


# ---- CLI ----
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="PubMed API Client")
    sub = parser.add_subparsers(dest="command")

    p_search = sub.add_parser("search", help="Search PubMed")
    p_search.add_argument("query", help="Search query")
    p_search.add_argument("--max", type=int, default=20)

    p_count = sub.add_parser("count", help="Get hit count")
    p_count.add_argument("query", help="Search query")

    args = parser.parse_args()
    client = PubMedClient()

    if args.command == "search":
        result = client.search(args.query, retmax=args.max)
        print(json.dumps(result, indent=2))
    elif args.command == "count":
        count = client.get_count(args.query)
        print(f"Count: {count}")
