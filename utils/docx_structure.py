"""
Block-addressed structural extraction for .docx assessor guides.

Why this exists
---------------
The auto-rectification agent has to tell us *where* in the uploaded document a
change belongs. Asking the model to echo back the original text so we can
`str.find()` it does not survive contact with real assessor guides: python-docx
splits runs mid-word, Word substitutes smart quotes and non-breaking spaces, and
table cells carry trailing whitespace. So instead we hand the model a stable
address for every block and it hands the address back.

Address format
--------------
    p:12                  top-level body paragraph, 12th in document order
    t:1                   top-level table 1
    t:1:r:3:c:2:p:0       table 1, row 3, cell 2, paragraph 0

The same walk is used to build the LLM index and to resolve a `block_id` back to
a live python-docx object, so ids are guaranteed to line up as long as both runs
see the same file.

Known limitation: paragraphs inside *nested* tables are not addressable. They are
rare in assessor guides; `DocxStructure.nested_table_count` reports how many were
skipped so callers can log it.
"""

import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from docx import Document as load_document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

logger = logging.getLogger(__name__)

# Blocks shorter than this carry no useful signal for the model (empty spacer
# paragraphs make up a large share of a typical assessor guide).
MIN_INDEXED_TEXT_LENGTH = 2

# Per-block text sent to the model. Long benchmark answers get truncated; the
# model only needs enough to identify the block.
MAX_BLOCK_PREVIEW_CHARS = 400

_HEADING_STYLE_RE = re.compile(r"^Heading\s*(\d+)$", re.IGNORECASE)
_BLOCK_ID_RE = re.compile(
    r"^(?:p:(?P<p>\d+)"
    r"|t:(?P<t>\d+)(?::r:(?P<r>\d+):c:(?P<c>\d+)(?::p:(?P<cp>\d+))?)?)$"
)


# ---------------------------------------------------------
# Data model
# ---------------------------------------------------------

@dataclass
class DocxBlock:
    """One addressable unit of the document."""

    block_id: str
    kind: str                      # "paragraph" | "cell" | "table"
    text: str
    style: Optional[str] = None
    heading_level: Optional[int] = None
    section: str = ""              # nearest preceding heading text
    table_index: Optional[int] = None
    row_index: Optional[int] = None
    col_index: Optional[int] = None
    column_count: Optional[int] = None   # tables only
    row_count: Optional[int] = None      # tables only


@dataclass
class DocxStructure:
    path: str
    blocks: List[DocxBlock] = field(default_factory=list)
    headings: List[DocxBlock] = field(default_factory=list)
    nested_table_count: int = 0
    _document: Any = None
    _objects: Dict[str, Any] = field(default_factory=dict)
    _by_id: Dict[str, DocxBlock] = field(default_factory=dict)

    @property
    def document(self):
        return self._document

    def block(self, block_id: str) -> Optional[DocxBlock]:
        return self._by_id.get(block_id)

    def resolve(self, block_id: str) -> Optional[Any]:
        """Return the live python-docx object (Paragraph / Table / _Row) for an id."""
        return self._objects.get(block_id)

    def section_blocks(self, section: str) -> List[DocxBlock]:
        return [b for b in self.blocks if b.section == section]

    def last_paragraph_in_section(self, section: str) -> Optional[DocxBlock]:
        candidates = [
            b for b in self.blocks
            if b.section == section and b.kind == "paragraph"
        ]
        return candidates[-1] if candidates else None


# ---------------------------------------------------------
# Extraction
# ---------------------------------------------------------

def _heading_level(paragraph: Paragraph) -> Optional[int]:
    style_name = ""
    try:
        style_name = paragraph.style.name or ""
    except Exception:
        pass

    match = _HEADING_STYLE_RE.match(style_name.strip())
    if match:
        return int(match.group(1))
    if style_name.strip().lower() == "title":
        return 0

    # Some RTO templates use a custom style but still set the outline level.
    try:
        p_pr = paragraph._p.pPr
        if p_pr is not None:
            outline = p_pr.find(qn("w:outlineLvl"))
            if outline is not None:
                val = outline.get(qn("w:val"))
                if val is not None and int(val) < 9:
                    return int(val) + 1
    except Exception:
        pass
    return None


def _style_name(paragraph: Paragraph) -> Optional[str]:
    try:
        return paragraph.style.name
    except Exception:
        return None


def _cell_has_nested_table(cell) -> bool:
    try:
        return cell._tc.find(qn("w:tbl")) is not None
    except Exception:
        return False


def extract_docx_structure(path: str) -> DocxStructure:
    """Walk a .docx in document order and build its addressable block index."""
    if not path or not os.path.exists(path):
        raise FileNotFoundError(f"Assessor guide not found at {path}")

    document = load_document(path)
    structure = DocxStructure(path=path, _document=document)

    body = document.element.body
    paragraph_index = 0
    table_index = 0
    current_section = "Document body"

    def register(block: DocxBlock, obj: Any) -> None:
        structure.blocks.append(block)
        structure._by_id[block.block_id] = block
        structure._objects[block.block_id] = obj

    for child in body.iterchildren():
        if child.tag == qn("w:p"):
            paragraph = Paragraph(child, document)
            block_id = f"p:{paragraph_index}"
            paragraph_index += 1

            text = (paragraph.text or "").strip()
            level = _heading_level(paragraph)

            if level is not None and text:
                current_section = text

            block = DocxBlock(
                block_id=block_id,
                kind="paragraph",
                text=text,
                style=_style_name(paragraph),
                heading_level=level,
                section=current_section,
            )
            register(block, paragraph)

            if level is not None and text:
                structure.headings.append(block)

        elif child.tag == qn("w:tbl"):
            table = Table(child, document)
            table_id = f"t:{table_index}"

            rows = list(table.rows)
            column_count = len(table.columns) if rows else 0
            header_cells = []
            if rows:
                header_cells = [
                    (c.text or "").strip().replace("\n", " ")
                    for c in rows[0].cells
                ]

            register(
                DocxBlock(
                    block_id=table_id,
                    kind="table",
                    text=" | ".join(header_cells),
                    section=current_section,
                    table_index=table_index,
                    column_count=column_count,
                    row_count=len(rows),
                ),
                table,
            )

            for row_index, row in enumerate(rows):
                structure._objects[f"{table_id}:r:{row_index}"] = row
                for col_index, cell in enumerate(row.cells):
                    if _cell_has_nested_table(cell):
                        structure.nested_table_count += 1

                    for cell_par_index, cell_paragraph in enumerate(cell.paragraphs):
                        register(
                            DocxBlock(
                                block_id=f"{table_id}:r:{row_index}:c:{col_index}:p:{cell_par_index}",
                                kind="cell",
                                text=(cell_paragraph.text or "").strip(),
                                style=_style_name(cell_paragraph),
                                section=current_section,
                                table_index=table_index,
                                row_index=row_index,
                                col_index=col_index,
                                column_count=column_count,
                            ),
                            cell_paragraph,
                        )
            table_index += 1

    if structure.nested_table_count:
        logger.warning(
            "docx_structure: %s cell(s) in %s contain nested tables and were not indexed.",
            structure.nested_table_count,
            os.path.basename(path),
        )

    return structure


def parse_block_id(block_id: str) -> Optional[Dict[str, int]]:
    """Parse an address into its components, or None if malformed."""
    if not block_id:
        return None
    match = _BLOCK_ID_RE.match(block_id.strip())
    if not match:
        return None
    parts = {k: int(v) for k, v in match.groupdict().items() if v is not None}
    return parts or None


# ---------------------------------------------------------
# LLM index rendering
# ---------------------------------------------------------

def _render_block(block: DocxBlock) -> Optional[str]:
    if block.kind == "table":
        headers = block.text or "(no header row)"
        return (
            f"[{block.block_id}] TABLE - {block.column_count} columns, "
            f"{block.row_count} rows | header row: {headers[:MAX_BLOCK_PREVIEW_CHARS]}"
        )

    text = block.text
    if len(text) < MIN_INDEXED_TEXT_LENGTH:
        return None
    if len(text) > MAX_BLOCK_PREVIEW_CHARS:
        text = text[:MAX_BLOCK_PREVIEW_CHARS] + " [...]"

    if block.heading_level is not None:
        return f"[{block.block_id}] <<H{block.heading_level}>> {text}"
    return f"[{block.block_id}] {text}"


def render_index(structure: DocxStructure) -> List[str]:
    """Render the structure as one text line per addressable block."""
    lines = []
    for block in structure.blocks:
        rendered = _render_block(block)
        if rendered:
            lines.append(rendered)
    return lines


def chunk_index(lines: List[str], max_chars: int) -> List[str]:
    """
    Split the rendered index into windows the model can hold at once.

    Splits only on block boundaries so an address is never cut in half. Returns a
    single chunk when the whole index fits, which is the common case.
    """
    if not lines:
        return []

    chunks: List[str] = []
    current: List[str] = []
    current_len = 0

    for line in lines:
        line_len = len(line) + 1
        if current and current_len + line_len > max_chars:
            chunks.append("\n".join(current))
            current = []
            current_len = 0
        current.append(line)
        current_len += line_len

    if current:
        chunks.append("\n".join(current))
    return chunks


def plain_text(structure: DocxStructure, max_chars: Optional[int] = None) -> str:
    """Flat text of the document - used for the authored-mode context."""
    parts = [b.text for b in structure.blocks if b.kind != "table" and b.text]
    text = "\n".join(parts)
    if max_chars and len(text) > max_chars:
        text = text[:max_chars] + "\n[truncated]"
    return text
