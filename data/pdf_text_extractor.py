"""
PDF text extraction helpers for live full-text study card generation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


@dataclass
class PDFTextResult:
    success: bool
    text: str = ""
    page_count: int = 0
    char_count: int = 0
    error: str = ""


def extract_pdf_text(pdf_path: Path, max_pages: int = 40) -> PDFTextResult:
    """Extract text from a PDF with pypdf. Fails gracefully when unavailable."""
    try:
        from pypdf import PdfReader
    except Exception as exc:
        return PDFTextResult(False, error=f"pypdf unavailable: {exc}")

    try:
        reader = PdfReader(str(pdf_path))
        page_count = len(reader.pages)
        chunks = []
        for page in reader.pages[:max_pages]:
            chunks.append(page.extract_text() or "")
        text = normalize_text("\n".join(chunks))
        if len(text) < 500:
            return PDFTextResult(False, text=text, page_count=page_count, char_count=len(text), error="extracted text too short")
        return PDFTextResult(True, text=text, page_count=page_count, char_count=len(text))
    except Exception as exc:
        return PDFTextResult(False, error=str(exc))


def normalize_text(text: str) -> str:
    text = text.replace("\x00", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def first_relevant_sentences(text: str, limit: int = 5) -> list[str]:
    """Pick result-like sentences for deterministic study cards."""
    if not text:
        return []
    indicators = (
        "increase", "decrease", "reduce", "promote", "inhibit", "associated",
        "significant", "suggest", "demonstrate", "showed", "revealed",
        "barrier", "junction", "permeability", "expression",
    )
    text = re.sub(r"\s+", " ", text)
    sentences = re.split(r"(?<=[.!?])\s+", text)
    selected = []
    for sentence in sentences:
        clean = sentence.strip()
        lower = clean.lower()
        if _looks_like_front_matter(clean):
            continue
        if 60 <= len(clean) <= 350 and any(ind in lower for ind in indicators):
            selected.append(clean)
        if len(selected) >= limit:
            break
    return selected


def _looks_like_front_matter(sentence: str) -> bool:
    lower = sentence.lower()
    blocked = [
        "@",
        "corresponding author",
        "tel:",
        "fax:",
        "copyright",
        "author manuscript",
        "address correspondence",
        "published in final edited form",
    ]
    return any(term in lower for term in blocked)
