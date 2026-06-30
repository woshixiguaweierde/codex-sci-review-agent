"""
PubMed Central (PMC) client for legal full-text discovery.

The client separates three concerns that are easy to conflate:
1. PMC ID Converter: resolve PMID/PMCID/DOI identifiers.
2. PMC OA Web Service: discover Open Access subset resources such as PDFs.
3. Public PMC article pages: extract HTML text when a PMCID page is available
   but the article is not in the OA subset.

用法:
  from data.pmc_client import PMCClient
  client = PMCClient()
  pdf_bytes = client.download_by_pmid("38000001")  # 返回 PDF 字节流
"""

import gzip, io, json, os, re, sys, tarfile, time, tempfile
from pathlib import Path
from typing import Optional
from urllib.parse import urljoin

import httpx
from lxml import etree, html

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
from data.live_config import load_local_env


class PMCClient:
    """PubMed Central Open Access 客户端。"""

    # Base URLs
    FTP_BASE = "https://ftp.ncbi.nlm.nih.gov/pub/pmc/"
    PMC_BASE = "https://www.ncbi.nlm.nih.gov/pmc/"
    EUTILS_BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
    IDCONV_BASE = "https://pmc.ncbi.nlm.nih.gov/tools/idconv/api/v1/articles/"
    OA_SERVICE_BASE = "https://www.ncbi.nlm.nih.gov/pmc/utils/oa/oa.fcgi"

    def __init__(
        self,
        cache_dir: Optional[Path] = None,
        tool: str = "codex-sci-review-agent",
        email: Optional[str] = None,
    ):
        load_local_env(PROJECT_ROOT)
        self.cache_dir = cache_dir or (PROJECT_ROOT / "data" / "cache" / "pmc_pdfs")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.tool = tool
        self.email = email or os.getenv("NCBI_EMAIL") or "codex-review@agent.local"
        self._last_request = 0.0
        self._min_interval = 0.34

    def _rate_limit(self):
        elapsed = time.monotonic() - self._last_request
        if elapsed < self._min_interval:
            time.sleep(self._min_interval - elapsed)
        self._last_request = time.monotonic()

    def download_by_pmid(self, pmid: str) -> Optional[bytes]:
        """通过 PMID 从 PMC 下载 PDF（如果有 OA 权限）。"""
        # Check cache first
        cache_file = self.cache_dir / f"pmid_{pmid}.pdf"
        if cache_file.exists():
            return cache_file.read_bytes()

        # PMC ID lookup via EUtils
        pmcid = self._pmid_to_pmcid(pmid)
        if not pmcid:
            return None

        return self.download_by_pmcid(pmcid)

    def download_by_pmcid(self, pmcid: str) -> Optional[bytes]:
        """Download an OA PDF by PMCID when the article exposes a legal PDF link."""
        pmcid = self._normalize_pmcid(pmcid)
        cache_file = self.cache_dir / f"{pmcid}.pdf"
        if cache_file.exists():
            return cache_file.read_bytes()

        resources = self.get_oa_resources(pmcid)
        for link in self._pdf_links_from_oa(resources):
            pdf_bytes = self._download_pdf_url(link.get("download_url") or link.get("href", ""))
            if pdf_bytes:
                cache_file.write_bytes(pdf_bytes)
                return pdf_bytes

        self._rate_limit()
        url = f"{self.PMC_BASE}articles/{pmcid}/pdf/{pmcid}.pdf"

        try:
            resp = httpx.get(url, timeout=30, follow_redirects=True)
            if resp.status_code == 200 and b"%PDF" in resp.content[:10]:
                cache_file.write_bytes(resp.content)
                return resp.content
            elif resp.status_code == 200:
                # Might be an HTML error page — try alternative URL
                alt_url = f"{self.PMC_BASE}articles/{pmcid}/pdf/main.pdf"
                resp2 = httpx.get(alt_url, timeout=30, follow_redirects=True)
                if resp2.status_code == 200 and b"%PDF" in resp2.content[:10]:
                    cache_file.write_bytes(resp2.content)
                    return resp2.content
        except Exception:
            pass

        return None

    def get_oa_resources(self, pmcid: str) -> dict:
        """Return structured PMC OA Web Service metadata for one PMCID."""
        pmcid = self._normalize_pmcid(pmcid)
        if not pmcid:
            return {"is_oa": False, "records": [], "errors": [{"code": "missing_pmcid", "message": "Missing PMCID"}]}
        self._rate_limit()
        try:
            resp = httpx.get(
                self.OA_SERVICE_BASE,
                params={"id": pmcid, "tool": self.tool, "email": self.email},
                timeout=30,
                follow_redirects=True,
            )
            resp.raise_for_status()
            payload = self._parse_oa_xml(resp.text)
            payload["pmcid"] = pmcid
            return payload
        except Exception as exc:
            return {"pmcid": pmcid, "is_oa": False, "records": [], "errors": [{"code": "oa_lookup_failed", "message": str(exc)}]}

    def get_text_by_pmcid(self, pmcid: str) -> Optional[str]:
        """Extract article text from the public PMC article page when PDF is unavailable."""
        pmcid = self._normalize_pmcid(pmcid)
        cache_file = self.cache_dir / f"{pmcid}.txt"
        if cache_file.exists():
            return cache_file.read_text(encoding="utf-8")

        self._rate_limit()
        url = f"{self.PMC_BASE}articles/{pmcid}/"
        alt_url = f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/"
        for candidate in [url, alt_url]:
            try:
                resp = httpx.get(candidate, timeout=30, follow_redirects=True)
                if resp.status_code != 200:
                    continue
                text = self._extract_text_from_html(resp.text)
                if len(text) >= 1000:
                    cache_file.write_text(text, encoding="utf-8")
                    return text
            except Exception:
                continue
        return None

    def get_text_by_pmid(self, pmid: str) -> Optional[str]:
        pmcid = self._pmid_to_pmcid(pmid)
        if not pmcid:
            return None
        return self.get_text_by_pmcid(pmcid)

    def get_jats_text_by_pmcid(self, pmcid: str, resources: Optional[dict] = None) -> dict:
        """
        Download and parse a PMC OA TGZ/JATS package.

        Returns a structured parser result. It never raises for normal source
        failures because S09 needs to record fallback reasons deterministically.
        """
        pmcid = self._normalize_pmcid(pmcid)
        resources = resources or self.get_oa_resources(pmcid)
        tgz_links = self._tgz_links_from_oa(resources)
        if not tgz_links:
            return {
                "success": False,
                "pmcid": pmcid,
                "source_type": "pmc_tgz",
                "status": "no_tgz_link",
                "error": "PMC OA resources did not expose a tgz package link",
                "sections": [],
                "figure_table_index": [],
                "parser_metadata": self._parser_metadata("pmc_tgz_jats", "", ""),
                "normalization_warnings": ["tgz package unavailable; fallback required"],
            }

        last_error = ""
        for link in tgz_links:
            url = link.get("download_url") or link.get("href", "")
            tgz_bytes = self._download_tgz_url(url, pmcid)
            if not tgz_bytes:
                last_error = f"Unable to download TGZ package: {url}"
                continue
            parsed = self._parse_jats_tgz_bytes(tgz_bytes, pmcid=pmcid, package_url=url)
            if parsed.get("success"):
                return parsed
            last_error = parsed.get("error", "JATS parse failed")
        return {
            "success": False,
            "pmcid": pmcid,
            "source_type": "pmc_tgz",
            "status": "tgz_parse_failed",
            "error": last_error,
            "sections": [],
            "figure_table_index": [],
            "parser_metadata": self._parser_metadata("pmc_tgz_jats", tgz_links[0].get("download_url", ""), ""),
            "normalization_warnings": ["tgz package was found but no parseable JATS/NXML text was extracted"],
        }

    def download_by_doi(self, doi: str) -> Optional[bytes]:
        """Download an OA PDF by DOI after resolving identifiers with PMC ID Converter."""
        doi = doi.strip().lower()
        for prefix in ["https://doi.org/", "http://dx.doi.org/", "doi:"]:
            doi = doi.removeprefix(prefix)

        try:
            resolved = self.resolve_ids(doi)
        except Exception:
            resolved = {}
        if resolved.get("pmcid"):
            return self.download_by_pmcid(resolved["pmcid"])

        return None

    def get_idconv_records(self, ids: str | list[str]) -> list[dict]:
        """Resolve PMID/PMCID/DOI values through the official PMC ID Converter API."""
        if isinstance(ids, str):
            raw_ids = [ids]
        else:
            raw_ids = ids
        clean_ids = [str(item).strip() for item in raw_ids if str(item).strip()]
        if not clean_ids:
            return []
        self._rate_limit()
        params = {
            "ids": ",".join(clean_ids),
            "format": "json",
            "tool": self.tool,
            "email": self.email,
        }
        resp = httpx.get(self.IDCONV_BASE, params=params, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        return [self._normalize_idconv_record(record) for record in data.get("records", [])]

    def resolve_ids(self, identifier: str) -> dict:
        """Return normalized identifiers for one PMID/PMCID/DOI value."""
        records = self.get_idconv_records(identifier)
        return records[0] if records else {"requested_id": identifier, "pmid": "", "pmcid": "", "doi": ""}

    def list_oa_manifest(self) -> list[dict]:
        """获取 PMC OA Subset 的文件清单（tar.gz 包列表）。"""
        self._rate_limit()
        url = f"{self.FTP_BASE}oa_file_list.txt"
        try:
            resp = httpx.get(url, timeout=30)
            resp.raise_for_status()
            lines = resp.text.strip().split("\n")
            result = []
            for line in lines[1:]:  # skip header
                parts = line.strip().split("\t")
                if len(parts) >= 3:
                    result.append({"file": parts[0], "pmcid": parts[1], "date": parts[2]})
            return result
        except Exception:
            return []

    def _pmid_to_pmcid(self, pmid: str) -> Optional[str]:
        """Convert PMID to PMCID using PMC ID Converter, with ELink fallback."""
        try:
            resolved = self.resolve_ids(str(pmid))
            if resolved.get("pmcid"):
                return resolved["pmcid"]
        except Exception:
            pass

        self._rate_limit()
        url = f"{self.EUTILS_BASE}elink.fcgi"
        params = {
            "dbfrom": "pubmed", "db": "pmc",
            "id": pmid, "tool": self.tool,
            "retmode": "json",
        }
        try:
            resp = httpx.get(url, params=params, timeout=10)
            data = resp.json()
            linksets = data.get("linksets", [])
            for ls in linksets:
                for link in ls.get("linksetdbs", []):
                    if link.get("linkname") == "pmc_pmc":
                        ids = link.get("links", [])
                        if ids:
                            return f"PMC{ids[0]}"
            # Try idconv directly
            conv_url = f"{self.EUTILS_BASE}elink.fcgi"
            conv_params = {
                "dbfrom": "pubmed", "cmd": "prlinks",
                "id": pmid, "tool": self.tool,
            }
            # Use ELink in idconv mode
            conv_resp = httpx.get(
                f"{self.EUTILS_BASE}efetch.fcgi",
                params={"db": "pmc", "id": pmid, "tool": self.tool, "retmode": "xml"},
                timeout=10,
            )
            if "PMC" in conv_resp.text:
                import re
                m = re.search(r'(PMC\d+)', conv_resp.text)
                if m:
                    return m.group(1)
        except Exception:
            pass
        return None

    @classmethod
    def _pdf_links_from_oa(cls, resources: dict) -> list[dict]:
        links = []
        for record in resources.get("records", []) or []:
            for link in record.get("links", []) or []:
                if str(link.get("format", "")).lower() == "pdf":
                    enriched = dict(link)
                    enriched["download_url"] = cls._normalize_oa_href(link.get("href", ""))
                    links.append(enriched)
        return links

    @classmethod
    def _tgz_links_from_oa(cls, resources: dict) -> list[dict]:
        links = []
        for record in resources.get("records", []) or []:
            for link in record.get("links", []) or []:
                if str(link.get("format", "")).lower() == "tgz":
                    enriched = dict(link)
                    enriched["download_url"] = cls._normalize_oa_href(link.get("href", ""))
                    links.append(enriched)
        return links

    def _download_pdf_url(self, url: str) -> Optional[bytes]:
        if not url:
            return None
        self._rate_limit()
        try:
            resp = httpx.get(
                url,
                timeout=45,
                follow_redirects=True,
                headers={"User-Agent": f"CodexReviewAgent/2.0 (mailto:{self.email})"},
            )
            if resp.status_code == 200 and resp.content[:5] == b"%PDF-":
                return resp.content
        except Exception:
            return None
        return None

    def _download_tgz_url(self, url: str, pmcid: str) -> Optional[bytes]:
        if not url:
            return None
        cache_file = self.cache_dir / f"{pmcid}.tgz"
        if cache_file.exists():
            return cache_file.read_bytes()
        self._rate_limit()
        try:
            resp = httpx.get(
                url,
                timeout=60,
                follow_redirects=True,
                headers={"User-Agent": f"CodexReviewAgent/2.0 (mailto:{self.email})"},
            )
            if resp.status_code == 200 and len(resp.content) > 100:
                cache_file.write_bytes(resp.content)
                return resp.content
        except Exception:
            return None
        return None

    @classmethod
    def _parse_jats_tgz_bytes(cls, tgz_bytes: bytes, pmcid: str = "", package_url: str = "") -> dict:
        try:
            with tarfile.open(fileobj=io.BytesIO(tgz_bytes), mode="r:gz") as tf:
                members = [m for m in tf.getmembers() if m.isfile()]
                jats_members = [
                    m for m in members
                    if m.name.lower().endswith((".nxml", ".xml")) and "__macosx" not in m.name.lower()
                ]
                if not jats_members:
                    return {
                        "success": False,
                        "pmcid": pmcid,
                        "source_type": "pmc_tgz",
                        "status": "no_jats_member",
                        "error": "TGZ package did not contain a .nxml/.xml JATS file",
                    }
                member = sorted(jats_members, key=lambda m: ("/" in m.name, len(m.name)))[0]
                fh = tf.extractfile(member)
                if not fh:
                    return {"success": False, "pmcid": pmcid, "source_type": "pmc_tgz", "status": "jats_member_unreadable", "error": member.name}
                xml_bytes = fh.read()
        except Exception as exc:
            return {"success": False, "pmcid": pmcid, "source_type": "pmc_tgz", "status": "tgz_open_failed", "error": str(exc)}
        parsed = cls._parse_jats_xml(xml_bytes, pmcid=pmcid, package_url=package_url, jats_path=member.name)
        parsed["package_members"] = [m.name for m in members[:200]]
        return parsed

    @classmethod
    def _parse_jats_xml(cls, xml_payload: bytes | str, pmcid: str = "", package_url: str = "", jats_path: str = "") -> dict:
        try:
            payload = xml_payload if isinstance(xml_payload, bytes) else xml_payload.encode("utf-8")
            root = etree.fromstring(payload)
        except Exception as exc:
            return {
                "success": False,
                "pmcid": pmcid,
                "source_type": "pmc_tgz",
                "status": "jats_parse_error",
                "error": str(exc),
            }

        sections = []
        warnings = []
        title = cls._xpath_text(root, ".//*[local-name()='article-title']")

        abstract_text = cls._join_texts(root.xpath(".//*[local-name()='abstract']//*[local-name()='p']"))
        if abstract_text:
            sections.append(cls._section("sec-001", "abstract", "Abstract", abstract_text))

        for sec in root.xpath(".//*[local-name()='body']//*[local-name()='sec']"):
            sec_title = cls._xpath_text(sec, "./*[local-name()='title']") or f"Section {len(sections) + 1}"
            paragraphs = cls._join_texts(sec.xpath("./*[local-name()='p']"))
            if not paragraphs:
                paragraphs = cls._join_texts(sec.xpath(".//*[local-name()='p']"))
            if paragraphs:
                sections.append(cls._section(f"sec-{len(sections) + 1:03d}", cls._jats_section_type(sec_title), sec_title, paragraphs))

        back_text = cls._join_texts(root.xpath(".//*[local-name()='back']//*[local-name()='p']"))
        if back_text:
            sections.append(cls._section(f"sec-{len(sections) + 1:03d}", "limitations", "Back matter", back_text[:10000]))
            warnings.append("Back matter was captured as limitations; inspect manually if used for claims")

        figure_table_index = []
        for i, fig in enumerate(root.xpath(".//*[local-name()='fig']"), 1):
            caption = cls._join_texts(fig.xpath(".//*[local-name()='caption']//*[local-name()='p']"))
            label = cls._xpath_text(fig, "./*[local-name()='label']") or f"Figure {i}"
            figure_table_index.append({"item_id": fig.get("id") or f"fig-{i:03d}", "item_type": "figure", "label": label, "caption": caption[:2000]})
            if caption:
                sections.append(cls._section(f"sec-{len(sections) + 1:03d}", "figure_caption", label, caption))
        for i, table in enumerate(root.xpath(".//*[local-name()='table-wrap']"), 1):
            caption = cls._join_texts(table.xpath(".//*[local-name()='caption']//*[local-name()='p']"))
            label = cls._xpath_text(table, "./*[local-name()='label']") or f"Table {i}"
            figure_table_index.append({"item_id": table.get("id") or f"tbl-{i:03d}", "item_type": "table", "label": label, "caption": caption[:2000]})
            if caption:
                sections.append(cls._section(f"sec-{len(sections) + 1:03d}", "table_note", label, caption))

        if not sections:
            fallback = cls._join_texts(root.xpath(".//*[local-name()='p']"))
            if fallback:
                sections.append(cls._section("sec-001", "fulltext", "Full text", fallback))
                warnings.append("JATS section hierarchy was unavailable; all paragraphs collapsed into one fulltext section")
        text = "\n\n".join(f"{s['title']}\n{s['text']}" for s in sections)
        return {
            "success": bool(sections),
            "pmcid": pmcid,
            "title": title,
            "source_type": "pmc_tgz",
            "status": "pmc_tgz_text_extracted" if sections else "jats_empty",
            "text": text,
            "sections": sections,
            "figure_table_index": figure_table_index,
            "parser_metadata": cls._parser_metadata("pmc_tgz_jats", package_url, jats_path),
            "normalization_warnings": warnings,
            "error": "" if sections else "No text sections extracted from JATS XML",
        }

    @staticmethod
    def _parser_metadata(source_format: str, package_url: str, jats_path: str) -> dict:
        return {
            "parser_name": "pmc_jats_tgz_parser",
            "parser_version": "v1",
            "source_format": source_format,
            "package_url": package_url,
            "jats_path": jats_path,
            "parsed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }

    @staticmethod
    def _section(section_id: str, section_type: str, title: str, text: str) -> dict:
        normalized = re.sub(r"\s+", " ", text or "").strip()
        return {
            "section_id": section_id,
            "section_type": section_type,
            "title": title or section_type.title(),
            "text": normalized,
            "char_count": len(normalized),
        }

    @staticmethod
    def _jats_section_type(title: str) -> str:
        normalized = re.sub(r"[^a-z]+", " ", (title or "").lower()).strip()
        if "abstract" in normalized:
            return "abstract"
        if any(token in normalized for token in ["figure", "fig", "caption"]):
            return "figure_caption"
        if any(token in normalized for token in ["table", "tabular"]):
            return "table_note"
        if any(token in normalized for token in ["introduction", "background"]):
            return "introduction"
        if any(token in normalized for token in ["method", "materials", "experimental"]):
            return "methods"
        if any(token in normalized for token in ["result", "finding"]):
            return "results"
        if any(token in normalized for token in ["discussion", "interpretation", "future direction", "perspective", "speculation", "review"]):
            return "discussion"
        if "conclusion" in normalized:
            return "conclusion"
        if "limitation" in normalized:
            return "limitations"
        return "unknown"

    @staticmethod
    def _xpath_text(root, expression: str) -> str:
        nodes = root.xpath(expression)
        if not nodes:
            return ""
        node = nodes[0]
        if isinstance(node, str):
            return node.strip()
        return " ".join(t.strip() for t in node.itertext() if t.strip())

    @staticmethod
    def _join_texts(nodes) -> str:
        parts = []
        for node in nodes:
            text = node if isinstance(node, str) else " ".join(t.strip() for t in node.itertext() if t.strip())
            text = re.sub(r"\s+", " ", text or "").strip()
            if text:
                parts.append(text)
        return "\n\n".join(parts)

    @staticmethod
    def _normalize_idconv_record(record: dict) -> dict:
        pmcid = str(record.get("pmcid", "") or "")
        if pmcid and not pmcid.startswith("PMC"):
            pmcid = f"PMC{pmcid}"
        pmid = str(record.get("pmid", "") or "")
        if pmid.endswith(".0"):
            pmid = pmid[:-2]
        return {
            "requested_id": str(record.get("requested-id", record.get("requested_id", "")) or ""),
            "pmid": pmid,
            "pmcid": pmcid,
            "doi": str(record.get("doi", "") or "").lower(),
            "versions": record.get("versions", []),
        }

    @classmethod
    def _parse_oa_xml(cls, xml_text: str) -> dict:
        try:
            root = etree.fromstring(xml_text.encode("utf-8"))
        except Exception as exc:
            return {"is_oa": False, "records": [], "errors": [{"code": "parse_error", "message": str(exc)}]}

        errors = []
        for node in root.xpath(".//error"):
            errors.append({
                "code": node.get("code", "unknown"),
                "message": " ".join(node.itertext()).strip(),
            })

        records = []
        for node in root.xpath(".//record"):
            links = []
            for link in node.xpath("./link"):
                href = link.get("href", "")
                links.append({
                    "format": link.get("format", ""),
                    "href": href,
                    "download_url": cls._normalize_oa_href(href),
                    "updated": link.get("updated", ""),
                })
            records.append({
                "pmcid": node.get("id", ""),
                "citation": node.get("citation", ""),
                "license": node.get("license", ""),
                "retracted": node.get("retracted", ""),
                "links": links,
            })

        return {
            "response_date": "".join(root.xpath("string(./responseDate)")).strip(),
            "is_oa": bool(records),
            "records": records,
            "errors": errors,
        }

    @staticmethod
    def _normalize_oa_href(href: str) -> str:
        if href.startswith("ftp://ftp.ncbi.nlm.nih.gov/"):
            return href.replace("ftp://ftp.ncbi.nlm.nih.gov/", "https://ftp.ncbi.nlm.nih.gov/", 1)
        return href

    @staticmethod
    def _normalize_pmcid(pmcid: str) -> str:
        value = str(pmcid or "").strip()
        if value and value.isdigit():
            return f"PMC{value}"
        return value

    @staticmethod
    def _extract_text_from_html(html_text: str) -> str:
        try:
            doc = html.fromstring(html_text)
        except Exception:
            return ""
        for bad in doc.xpath("//script|//style|//nav|//footer|//header"):
            bad.drop_tree()
        parts = []
        for node in doc.xpath(
            "//main//h1|//main//h2|//main//h3|//main//p|"
            "//*[@id='main-content']//h1|//*[@id='main-content']//h2|//*[@id='main-content']//h3|//*[@id='main-content']//p|"
            "//*[contains(@class,'article')]//h1|//*[contains(@class,'article')]//h2|//*[contains(@class,'article')]//h3|//*[contains(@class,'article')]//p"
        ):
            text = " ".join(t.strip() for t in node.itertext() if t.strip())
            if text and len(text) > 20:
                parts.append(text)
        if not parts:
            parts = [" ".join(t.strip() for t in doc.xpath("//p//text()") if t.strip())]
        return "\n\n".join(parts)

    def stats(self) -> dict:
        """获取缓存统计。"""
        pdfs = list(self.cache_dir.glob("*.pdf"))
        total_bytes = sum(f.stat().st_size for f in pdfs)
        return {
            "cached_pdfs": len(pdfs),
            "total_size_mb": round(total_bytes / (1024 * 1024), 1),
            "cache_dir": str(self.cache_dir),
        }


# ---- CLI ----
if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="PMC OA Client")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("stats", help="Show cache stats")
    d = sub.add_parser("download", help="Download PDF by PMID")
    d.add_argument("pmid", help="PubMed ID")
    args = p.parse_args()

    client = PMCClient()
    if args.cmd == "stats":
        print(json.dumps(client.stats(), indent=2))
    elif args.cmd == "download":
        pdf = client.download_by_pmid(args.pmid)
        if pdf:
            out = Path(f"/tmp/pmc_{args.pmid}.pdf")
            out.write_bytes(pdf)
            print(f"Downloaded {len(pdf)} bytes -> {out}")
        else:
            print(f"No OA PDF available for PMID {args.pmid}")
