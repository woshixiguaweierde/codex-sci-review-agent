#!/usr/bin/env python3
"""
将综述所有 Markdown 章节合并，生成格式干净的 Word 文档。
- 主标题: Heading 1, 居中
- 章节标题: Heading 2 (中文) / Heading 2 (英文)
- 小节标题: Heading 3
- 正文: 中文用宋体/SimSun, 英文用 Times New Roman, 11pt, 1.5x行距
- 表格: 使用真实的 Word table, 9pt, Light Shading Accent 1
- 参考文献: 独立区域, 9pt
"""

import re, sys
from pathlib import Path
from docx import Document
from docx.shared import Pt, Inches, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from copy import deepcopy

PROJECT_ROOT = Path(__file__).resolve().parents[1]  # scripts/ -> repo root
SRC_DIR = PROJECT_ROOT / "artifacts" / "review_corneal_barrier"

FILES = [
    "manuscript_draft.md",
    "section2_barrier_molecular_basis.md",
    "section3_4_mechanisms.md",
    "section5_therapeutic_strategies.md",
    "section6_7_outlook_conclusion.md",
]

DEFAULT_OUT = PROJECT_ROOT / "outputs" / "manuscript.docx"


def is_chinese(text: str) -> bool:
    """Check if text is predominantly Chinese"""
    chinese_chars = sum(1 for c in text if '一' <= c <= '鿿')
    return chinese_chars > len(text) * 0.3


def add_run(paragraph, text: str, font_name: str, size_pt: float, bold=False, italic=False, color=None):
    """Add a run with specified formatting."""
    run = paragraph.add_run(text)
    run.font.size = Pt(size_pt)
    run.font.bold = bold
    run.font.italic = italic
    if color:
        run.font.color.rgb = color
    # Set East Asian font
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.find(qn('w:rFonts'))
    if rFonts is None:
        rFonts = rPr.makeelement(qn('w:rFonts'), {})
        rPr.insert(0, rFonts)
    if is_chinese(text):
        rFonts.set(qn('w:eastAsia'), font_name)
        run.font.name = 'Times New Roman'
    else:
        run.font.name = font_name
    return run


def clean_text(text: str) -> str:
    """Remove markdown formatting characters"""
    text = re.sub(r'\*\*(.+?)\*\*', r'\1', text)
    text = re.sub(r'\*(.+?)\*', r'\1', text)
    text = re.sub(r'\[@([^\]]+)\]', r'\1', text)
    text = re.sub(r'\[(\d+(?:[,\-\s]+\d+)*)\]', r'[\1]', text)
    return text


def build_doc(out_path: Path = DEFAULT_OUT):
    doc = Document()

    # ---- Page setup ----
    section = doc.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.54)
    section.bottom_margin = Cm(2.54)
    section.left_margin = Cm(3.18)
    section.right_margin = Cm(3.18)

    # ---- Title ----
    title_text = "角膜屏障障碍在医源性术后干眼中的作用及其机制"
    title_p = doc.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_p.paragraph_format.space_after = Pt(12)
    add_run(title_p, title_text, "SimSun", 18, bold=True)

    # ---- Collect all content first ----
    all_lines = []
    for fname in FILES:
        path = SRC_DIR / fname
        if path.exists():
            all_lines.extend(path.read_text(encoding="utf-8").split("\n"))

    # ---- Process content ----
    ref_mode = False
    ref_lines = []
    in_table = False
    table_rows = []
    i = 0
    while i < len(all_lines):
        line = all_lines[i].strip()

        # Empty line
        if not line:
            if in_table and table_rows:
                _flush_table(doc, table_rows)
                table_rows = []
                in_table = False
                doc.add_paragraph("")
            i += 1
            continue

        # Skip metadata / comments
        if line.startswith("<!--") or line.startswith("---") or line.startswith("```"):
            i += 1
            continue

        # Detect References section
        if re.match(r'^#{1,3}\s*(References|参考文献)', line):
            ref_mode = True
            i += 1
            continue
        if ref_mode and re.match(r'^#{1,3}\s', line):
            # New section ends reference mode
            ref_mode = False

        if ref_mode:
            ref_lines.append(clean_text(line))
            i += 1
            continue

        # Table
        if line.startswith("|") and line.endswith("|"):
            cells = [c.strip() for c in line.split("|")[1:-1]]
            if all(re.match(r'^[-:\s]+$', c) for c in cells):
                # Separator row: if this is first data row, previous was header
                if not in_table and table_rows:
                    in_table = True
                i += 1
                continue
            table_rows.append(cells)
            i += 1
            continue
        else:
            if in_table and table_rows:
                _flush_table(doc, table_rows)
                table_rows = []
                in_table = False
                doc.add_paragraph("")

        # Headings
        if line.startswith("### "):
            text = clean_text(line[4:])
            p = doc.add_heading(text, level=3)
            _style_heading(p, text, 13)
            i += 1
            continue
        if line.startswith("## "):
            text = clean_text(line[3:])
            p = doc.add_heading(text, level=2)
            _style_heading(p, text, 15)
            i += 1
            continue
        if line.startswith("# ") and i < 5:
            # Already handled title; skip duplicate H1
            i += 1
            continue

        # Regular paragraph
        text = clean_text(line)
        p = doc.add_paragraph()
        p.paragraph_format.first_line_indent = Cm(0.74)
        p.paragraph_format.line_spacing = 1.5
        add_run(p, text, "SimSun" if is_chinese(text) else "Times New Roman", 11)
        i += 1

    # Flush remaining table
    if in_table and table_rows:
        _flush_table(doc, table_rows)

    # ---- References section ----
    if ref_lines:
        doc.add_paragraph("")
        p = doc.add_heading("参考文献", level=2)
        _style_heading(p, "参考文献", 15)
        for rline in ref_lines:
            rp = doc.add_paragraph()
            rp.paragraph_format.line_spacing = 1.15
            rp.paragraph_format.space_after = Pt(2)
            # Small font for references
            add_run(rp, rline, "Times New Roman", 9)

    # Save
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_path))
    return out_path


def _style_heading(p, text: str, size: float):
    """Apply consistent heading formatting."""
    for run in p.runs:
        run.font.size = Pt(size)
        run.font.bold = True
        if is_chinese(text):
            rPr = run._element.get_or_add_rPr()
            rFonts = rPr.find(qn('w:rFonts'))
            if rFonts is None:
                rFonts = rPr.makeelement(qn('w:rFonts'), {})
                rPr.insert(0, rFonts)
            rFonts.set(qn('w:eastAsia'), 'SimHei')
        else:
            run.font.name = 'Times New Roman'
        run.font.color.rgb = RGBColor(0, 0, 0)


def _flush_table(doc, rows):
    """Write accumulated table rows as a real Word table."""
    if not rows:
        return
    ncols = max(len(r) for r in rows)
    # Pad short rows
    for r in rows:
        while len(r) < ncols:
            r.append("")
    nrows = len(rows)
    table = doc.add_table(rows=nrows, cols=ncols)
    table.style = 'Light Shading Accent 1'
    for i, row_data in enumerate(rows):
        for j, cell_text in enumerate(row_data):
            cell = table.rows[i].cells[j]
            cell.text = ""
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after = Pt(1)
            p.paragraph_format.line_spacing = 1.0
            add_run(p, cell_text, "SimSun" if is_chinese(cell_text) else "Times New Roman", 9)
    doc.add_paragraph("")


if __name__ == "__main__":
    path = build_doc()
    import os
    print(f"Saved: {path} ({os.path.getsize(str(path)):,} bytes)")

    # Verify
    doc = Document(str(path))
    headings = [(p.style.name, p.text[:60]) for p in doc.paragraphs if 'Heading' in (p.style.name or '')]
    print(f"Heading 1: {sum(1 for s,_ in headings if '1' in s)}")
    print(f"Heading 2: {sum(1 for s,_ in headings if '2' in s)}")
    print(f"Heading 3: {sum(1 for s,_ in headings if '3' in s)}")
    print(f"Tables: {len(doc.tables)}")
    print(f"Paragraphs: {len(doc.paragraphs)}")
    total_chars = sum(len(p.text) for p in doc.paragraphs)
    print(f"Total chars: {total_chars:,}")
