"""
Word document assembly for the auto-rectification feature.

Two builders:

    apply_patches()        Clone the RTO's uploaded .docx and perform surgery on
                           the clone, so every font, header, footer, logo, table
                           border and numbering definition survives untouched.

    build_authored_docx()  Render an authored content pack into a new, clean
                           Word document. Used when the source was a PDF and
                           in-place editing is impossible.

Change markup
-------------
Added and edited content is highlighted yellow. Removed content is struck
through and greyed rather than deleted, so the RTO can see what was taken out.
Both builders append a "Schedule of AI Rectifications" table listing every
change against its requirement code.

Real Word tracked changes (w:ins / w:del) are deliberately not used: python-docx
has no API for them, hand-writing the OOXML risks producing a file Word refuses
to open, and highlight markup conveys the same information without that risk.
"""

import copy
import logging
import os
import shutil
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from docx import Document as new_document
from docx.enum.text import WD_COLOR_INDEX
from docx.shared import Pt, RGBColor

from utils.auto_rectification_state import (
    AssessorGuidePatches,
    AuthoredRectification,
    SectionPatch,
)
from utils.docx_structure import DocxStructure, extract_docx_structure

logger = logging.getLogger(__name__)

DELETED_TEXT_COLOR = RGBColor(0x80, 0x80, 0x80)

# Human-readable labels for the change log.
_ACTION_LABELS = {
    "REPLACE": "Edited",
    "INSERT_AFTER": "Added",
    "INSERT_BEFORE": "Added",
    "APPEND_TO_SECTION": "Added",
    "APPEND_TO_DOCUMENT": "Added",
    "INSERT_TABLE_ROW": "Added",
    "DELETE": "Removed",
}


# ---------------------------------------------------------
# Low-level run / paragraph helpers
# ---------------------------------------------------------

def _copy_font(source_run, target_run) -> None:
    """Carry the visual formatting of one run onto another."""
    if source_run is None:
        return
    try:
        source, target = source_run.font, target_run.font
        target.name = source.name
        target.size = source.size
        target.bold = source.bold
        target.italic = source.italic
        target.underline = source.underline
        if source.color is not None and source.color.rgb is not None:
            target.color.rgb = source.color.rgb
    except Exception:
        # Formatting is best-effort; never let it break document generation.
        pass


def _clear_runs(paragraph) -> Optional[Any]:
    """Remove every run, returning a detached copy of the first for formatting."""
    template = None
    runs = list(paragraph.runs)
    if runs:
        template = runs[0]
    for run in runs:
        run._element.getparent().remove(run._element)
    return template


def _write_text(paragraph, text: str, highlight: bool, template_run=None) -> None:
    """Replace a paragraph's content with `text`, optionally highlighted."""
    existing_template = _clear_runs(paragraph)
    template = template_run if template_run is not None else existing_template

    run = paragraph.add_run(text)
    _copy_font(template, run)
    if highlight:
        run.font.highlight_color = WD_COLOR_INDEX.YELLOW


def _clone_paragraph_after(anchor_element, source_paragraph, text: str, highlight: bool):
    """
    Insert a new paragraph after `anchor_element`, inheriting the source
    paragraph's style, indentation and numbering.

    Cloning the XML rather than calling `add_paragraph` is what keeps bullet
    levels and custom RTO styles intact.
    """
    new_p = copy.deepcopy(source_paragraph._p)
    anchor_element.addnext(new_p)

    from docx.text.paragraph import Paragraph  # local import: avoids a cycle at module load

    paragraph = Paragraph(new_p, source_paragraph._parent)
    template = list(source_paragraph.runs)[0] if source_paragraph.runs else None
    _write_text(paragraph, text, highlight, template_run=template)
    return paragraph


def _insert_paragraphs_after(anchor_paragraph, lines: List[str], highlight: bool):
    """Insert one paragraph per line, keeping the given order."""
    anchor_element = anchor_paragraph._p
    last = None
    for line in lines:
        last = _clone_paragraph_after(anchor_element, anchor_paragraph, line, highlight)
        anchor_element = last._p
    return last


def _mark_struck(paragraph) -> None:
    for run in paragraph.runs:
        try:
            run.font.strike = True
            run.font.color.rgb = DELETED_TEXT_COLOR
            run.font.highlight_color = None
        except Exception:
            pass


def _split_lines(text: Optional[str]) -> List[str]:
    if not text:
        return []
    return [line.strip() for line in text.replace("\r\n", "\n").split("\n") if line.strip()]


def _unique_cells(row) -> List[Any]:
    """`row.cells` repeats horizontally-merged cells; collapse them."""
    seen = set()
    cells = []
    for cell in row.cells:
        key = id(cell._tc)
        if key in seen:
            continue
        seen.add(key)
        cells.append(cell)
    return cells


def _clone_row_after(row, values: List[str], highlight: bool):
    """Clone a table row's formatting and insert a filled copy after it."""
    new_tr = copy.deepcopy(row._tr)
    row._tr.addnext(new_tr)

    from docx.table import _Row  # local import: avoids a cycle at module load

    new_row = _Row(new_tr, row._parent)
    cells = _unique_cells(new_row)

    for index, cell in enumerate(cells):
        value = values[index] if index < len(values) else ""
        lines = _split_lines(value)

        paragraphs = cell.paragraphs
        first = paragraphs[0]
        template = list(first.runs)[0] if first.runs else None

        # Drop any extra paragraphs carried over from the cloned row.
        for extra in paragraphs[1:]:
            extra._p.getparent().remove(extra._p)

        _write_text(first, lines[0] if lines else "", highlight and bool(lines), template)
        if len(lines) > 1:
            _insert_paragraphs_after(first, lines[1:], highlight)

    return new_row


# ---------------------------------------------------------
# Patch application
# ---------------------------------------------------------

def _resolve(structure: DocxStructure, patch: SectionPatch) -> Tuple[Optional[Any], Optional[str]]:
    """Return the live object a patch targets, plus a reason if it cannot be resolved."""
    if patch.action == "APPEND_TO_DOCUMENT":
        return None, None

    if not patch.block_id:
        return None, "no block_id supplied"

    target = structure.resolve(patch.block_id)
    if target is None:
        return None, f"block {patch.block_id} not found in document"

    if patch.action == "INSERT_TABLE_ROW":
        block = structure.block(patch.block_id)
        if block is None or block.row_index is None:
            return None, f"block {patch.block_id} is not inside a table"
        row = structure.resolve(f"t:{block.table_index}:r:{block.row_index}")
        if row is None:
            return None, f"row for {patch.block_id} not found"
        return row, None

    if patch.action == "APPEND_TO_SECTION":
        block = structure.block(patch.block_id)
        if block is None:
            return None, f"block {patch.block_id} not found"
        last = structure.last_paragraph_in_section(block.section)
        anchor = structure.resolve(last.block_id) if last else target
        return anchor, None

    return target, None


def _apply_one(structure: DocxStructure, patch: SectionPatch, target: Any, insert_chain: Dict[str, Any]) -> None:
    """Apply a single resolved patch to the live document."""
    highlight = bool(patch.highlight)
    lines = _split_lines(patch.replacement_text)

    if patch.action == "DELETE":
        _mark_struck(target)
        return

    if patch.action == "INSERT_TABLE_ROW":
        # Chain repeated inserts on the same anchor so they land in plan order
        # rather than reversed.
        anchor_row = insert_chain.get(patch.block_id, target)
        values = list(patch.new_row_cells)
        if not values and lines:
            values = [lines[0]]
        new_row = _clone_row_after(anchor_row, values, highlight)
        insert_chain[patch.block_id] = new_row
        return

    if patch.action == "REPLACE":
        if not lines:
            return
        template = list(target.runs)[0] if target.runs else None
        _write_text(target, lines[0], highlight, template)
        if len(lines) > 1:
            _insert_paragraphs_after(target, lines[1:], highlight)
        return

    if patch.action == "INSERT_BEFORE":
        if not lines:
            return
        new_p = copy.deepcopy(target._p)
        target._p.addprevious(new_p)
        from docx.text.paragraph import Paragraph
        first = Paragraph(new_p, target._parent)
        template = list(target.runs)[0] if target.runs else None
        _write_text(first, lines[0], highlight, template)
        if len(lines) > 1:
            _insert_paragraphs_after(first, lines[1:], highlight)
        return

    # INSERT_AFTER / APPEND_TO_SECTION / APPEND_TO_DOCUMENT
    if not lines:
        return

    if patch.action == "APPEND_TO_DOCUMENT":
        document = structure.document
        for line in lines:
            paragraph = document.add_paragraph()
            run = paragraph.add_run(line)
            if highlight:
                run.font.highlight_color = WD_COLOR_INDEX.YELLOW
        return

    anchor = insert_chain.get(patch.block_id, target)
    last = _insert_paragraphs_after(anchor, lines, highlight)
    if last is not None:
        insert_chain[patch.block_id] = last


def apply_patches(
    source_path: str,
    patches: AssessorGuidePatches,
    output_path: str,
    unit_code: str = "",
    unit_title: str = "",
) -> Dict[str, Any]:
    """
    Clone `source_path`, apply every patch, append the change log and save.

    Returns a report describing what was applied and what was skipped, which is
    persisted alongside the document so failures are visible rather than silent.
    """
    if not os.path.exists(source_path):
        raise FileNotFoundError(f"Source assessor guide not found: {source_path}")

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    shutil.copy2(source_path, output_path)

    structure = extract_docx_structure(output_path)

    applied: List[SectionPatch] = []
    skipped: List[Dict[str, str]] = []
    insert_chain: Dict[str, Any] = {}

    for patch in patches.patches:
        target, reason = _resolve(structure, patch)
        if reason:
            skipped.append({"rationale": patch.rationale, "reason": reason})
            continue
        try:
            _apply_one(structure, patch, target, insert_chain)
            applied.append(patch)
        except Exception as exc:
            logger.exception("word_generator: failed to apply patch %s", patch.block_id)
            skipped.append({"rationale": patch.rationale, "reason": str(exc)})

    _append_change_log(
        structure.document,
        applied=applied,
        skipped=skipped,
        unaddressed=patches.unaddressed_recommendations,
        summary=patches.summary_of_changes,
        unit_code=unit_code or patches.unit_code,
        unit_title=unit_title,
    )

    structure.document.save(output_path)

    return {
        "output_path": output_path,
        "applied_count": len(applied),
        "skipped_count": len(skipped),
        "skipped": skipped,
        "unaddressed": list(patches.unaddressed_recommendations),
    }


# ---------------------------------------------------------
# Change log
# ---------------------------------------------------------

def _safe_heading(document, text: str, level: int):
    """`add_heading` fails on documents with no Heading styles; fall back to bold."""
    try:
        return document.add_heading(text, level=level)
    except Exception:
        paragraph = document.add_paragraph()
        run = paragraph.add_run(text)
        run.bold = True
        run.font.size = Pt(16 if level <= 1 else 13)
        return paragraph


def _safe_table(document, rows: int, cols: int):
    table = document.add_table(rows=rows, cols=cols)
    try:
        table.style = "Table Grid"
    except Exception:
        pass
    return table


def _append_change_log(
    document,
    applied: List[SectionPatch],
    skipped: List[Dict[str, str]],
    unaddressed: List[str],
    summary: str,
    unit_code: str,
    unit_title: str,
) -> None:
    document.add_page_break()
    _safe_heading(document, "Schedule of AI Rectifications", level=1)

    header = document.add_paragraph()
    header.add_run(
        f"{unit_code} {unit_title}".strip() or "Assessment tool"
    ).bold = True
    document.add_paragraph(
        f"Generated by Validation360 on {datetime.now().strftime('%d %B %Y')}. "
        "Content highlighted in yellow was added or edited by the automated "
        "rectification. Content shown struck through was marked for removal. "
        "This schedule is not part of the assessment tool and should be removed "
        "before the tool is issued to students."
    )

    if summary:
        document.add_paragraph(summary)

    if applied:
        _safe_heading(document, "Changes applied", level=2)
        table = _safe_table(document, rows=1, cols=4)
        for index, label in enumerate(("#", "Requirement(s)", "Change", "Detail")):
            cell = table.rows[0].cells[index]
            cell.text = ""
            cell.paragraphs[0].add_run(label).bold = True

        for number, patch in enumerate(applied, start=1):
            cells = table.add_row().cells
            cells[0].text = str(number)
            cells[1].text = ", ".join(patch.requirement_codes) or "-"
            cells[2].text = (
                f"{_ACTION_LABELS.get(patch.action, patch.action)} "
                f"({patch.source_action_type})"
            )
            cells[3].text = patch.rationale

    if skipped or unaddressed:
        _safe_heading(document, "Items requiring manual attention", level=2)
        document.add_paragraph(
            "The following rectification plan items could not be applied "
            "automatically and must be actioned by hand."
        )
        for item in skipped:
            document.add_paragraph(
                f"{item.get('rationale', '')} - {item.get('reason', '')}",
                style=None,
            )
        for code in unaddressed:
            document.add_paragraph(code)


# ---------------------------------------------------------
# Authored document (PDF-source fallback)
# ---------------------------------------------------------

def build_authored_docx(
    authored: AuthoredRectification,
    output_path: str,
    unit_code: str = "",
    unit_title: str = "",
) -> Dict[str, Any]:
    """Render an authored content pack as a new, clean Word document."""
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

    document = new_document()
    code = unit_code or authored.unit_code

    _safe_heading(document, "Rectified Assessment Content", level=0)
    subtitle = document.add_paragraph()
    subtitle.add_run(f"{code} {unit_title}".strip()).bold = True

    document.add_paragraph(
        f"Generated by Validation360 on {datetime.now().strftime('%d %B %Y')}."
    )
    notice = document.add_paragraph()
    notice_run = notice.add_run(
        "Your assessment tool was supplied as a PDF, so it could not be edited in "
        "place and its original formatting could not be preserved. Every item "
        "below is finished, assessment-ready content: insert it into your Word "
        "master at the position described under each item."
    )
    notice_run.italic = True

    if authored.summary_of_changes:
        _safe_heading(document, "Summary of changes", level=1)
        document.add_paragraph(authored.summary_of_changes)

    item_count = 0
    for section in authored.sections:
        if not section.items:
            continue
        _safe_heading(document, section.section_name, level=1)

        for item in section.items:
            item_count += 1
            _safe_heading(document, item.title, level=2)

            meta = document.add_paragraph()
            meta.add_run("Requirements: ").bold = True
            meta.add_run(", ".join(item.requirement_codes) or "-")
            meta.add_run("    Action: ").bold = True
            meta.add_run(item.source_action_type)

            placement = document.add_paragraph()
            placement.add_run("Where this goes: ").bold = True
            placement.add_run(item.placement_instruction)

            for text in item.content_paragraphs:
                paragraph = document.add_paragraph()
                run = paragraph.add_run(text)
                run.font.highlight_color = WD_COLOR_INDEX.YELLOW

            if item.benchmark_answer:
                document.add_paragraph().add_run("Benchmark answer").bold = True
                for bullet in item.benchmark_answer:
                    document.add_paragraph(bullet, style="List Bullet")

            if item.marking_guidance:
                document.add_paragraph().add_run("Assessor marking guidance").bold = True
                for bullet in item.marking_guidance:
                    document.add_paragraph(bullet, style="List Bullet")

    document.save(output_path)

    return {
        "output_path": output_path,
        "applied_count": item_count,
        "skipped_count": 0,
        "skipped": [],
        "unaddressed": [],
    }


def rectified_filename(unit_code: str, mode: str) -> str:
    code = (unit_code or "Assessment").replace(" ", "_")
    suffix = "Rectified_Assessor_Guide" if mode == "patch" else "Rectified_Assessment_Content"
    return f"{code}_{suffix}.docx"
