"""Build the technical manager summary as a .docx using python-docx."""

import os
import sys

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

OUT = sys.argv[1] if len(sys.argv) > 1 else "Rectification_Technical_Summary.docx"

NAVY = RGBColor(0x0F, 0x22, 0x30)
BLUE = RGBColor(0x14, 0x6F, 0xB2)
GREY = RGBColor(0x55, 0x66, 0x74)
BODY = RGBColor(0x1F, 0x2F, 0x3A)

HDR_FILL = "E4EDF4"     # table header row
ALT_FILL = "F5F8FA"     # document-control / callout rows
NAVY_HEX = "0F2230"
BLUE_HEX = "146FB2"

CONTENT_DXA = 9180      # 16.2cm content width in twips (A4 less 2.4cm margins)


# ----------------------------------------------------------------- helpers

def shade(cell, fill):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tc_pr.append(shd)


def bottom_border(paragraph, color, size=8, space=6):
    p_pr = paragraph._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), str(size))
    bottom.set(qn("w:space"), str(space))
    bottom.set(qn("w:color"), color)
    borders.append(bottom)
    p_pr.append(borders)


def field(paragraph, code):
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = code
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.append(begin)
    run._r.append(instr)
    run._r.append(end)
    return run


def set_fixed_layout(t, widths_dxa):
    """Bind column widths. cell.width alone is advisory; Word and LibreOffice
    honour it only when tblLayout is fixed and tblGrid carries the same values."""
    tbl_pr = t._tbl.tblPr

    for tag in ("w:tblW", "w:tblLayout"):
        for existing in tbl_pr.findall(qn(tag)):
            tbl_pr.remove(existing)

    tbl_w = OxmlElement("w:tblW")
    tbl_w.set(qn("w:type"), "dxa")
    tbl_w.set(qn("w:w"), str(sum(widths_dxa)))
    tbl_pr.append(tbl_w)

    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    tbl_pr.append(layout)

    grid = t._tbl.find(qn("w:tblGrid"))
    if grid is not None:
        for i, col in enumerate(grid.findall(qn("w:gridCol"))):
            if i < len(widths_dxa):
                col.set(qn("w:w"), str(widths_dxa[i]))

    for row in t.rows:
        for i, cell in enumerate(row.cells):
            if i < len(widths_dxa):
                cell.width = Pt(widths_dxa[i] / 20)


def repeat_header(row):
    tr_pr = row._tr.get_or_add_trPr()
    hdr = OxmlElement("w:tblHeader")
    hdr.set(qn("w:val"), "true")
    tr_pr.append(hdr)


def no_split(row):
    tr_pr = row._tr.get_or_add_trPr()
    element = OxmlElement("w:cantSplit")
    element.set(qn("w:val"), "true")
    tr_pr.append(element)


# ----------------------------------------------------------------- document

doc = Document()

section = doc.sections[0]
section.page_width = Cm(21.0)          # A4
section.page_height = Cm(29.7)
section.top_margin = Cm(2.2)
section.bottom_margin = Cm(2.2)
section.left_margin = Cm(2.4)
section.right_margin = Cm(2.4)

normal = doc.styles["Normal"]
normal.font.name = "Calibri"
normal.font.size = Pt(10.5)
normal.font.color.rgb = BODY
normal.paragraph_format.space_after = Pt(7)
normal.paragraph_format.line_spacing = 1.14

for style_name, size, colour, before, after in (
    ("Heading 1", 15, NAVY, 20, 6),
    ("Heading 2", 12, BLUE, 14, 4),
    ("Heading 3", 10.5, NAVY, 10, 3),
):
    st = doc.styles[style_name]
    st.font.name = "Calibri"
    st.font.size = Pt(size)
    st.font.bold = True
    st.font.color.rgb = colour
    st.paragraph_format.space_before = Pt(before)
    st.paragraph_format.space_after = Pt(after)
    st.paragraph_format.keep_with_next = True

for style_name in ("List Bullet", "List Number"):
    st = doc.styles[style_name]
    st.font.name = "Calibri"
    st.font.size = Pt(10.5)
    st.font.color.rgb = BODY
    st.paragraph_format.space_after = Pt(4)


def h1(text):
    return doc.add_heading(text, level=1)


def h2(text):
    return doc.add_heading(text, level=2)


def h3(text):
    return doc.add_heading(text, level=3)


def para(text=None, bold=False, italic=False, size=None, colour=None,
         space_after=None, align=None):
    p = doc.add_paragraph()
    if align is not None:
        p.alignment = align
    if space_after is not None:
        p.paragraph_format.space_after = Pt(space_after)
    if text:
        run = p.add_run(text)
        run.bold = bold
        run.italic = italic
        if size:
            run.font.size = Pt(size)
        if colour:
            run.font.color.rgb = colour
    return p


def rich(parts, style=None, space_after=None):
    """parts: list of (text, {bold/italic/mono/colour}) tuples."""
    p = doc.add_paragraph(style=style)
    if space_after is not None:
        p.paragraph_format.space_after = Pt(space_after)
    for text, opts in parts:
        run = p.add_run(text)
        run.bold = opts.get("bold", False)
        run.italic = opts.get("italic", False)
        if opts.get("mono"):
            run.font.name = "Consolas"
            run.font.size = Pt(9.5)
        if opts.get("colour"):
            run.font.color.rgb = opts["colour"]
    return p


def bullet(text, level=0):
    p = doc.add_paragraph(text, style="List Bullet")
    p.paragraph_format.left_indent = Cm(0.7 + 0.6 * level)
    return p


def bullet_rich(parts, level=0):
    p = rich(parts, style="List Bullet", space_after=4)
    p.paragraph_format.left_indent = Cm(0.7 + 0.6 * level)
    return p


def _cell_text(cell, value, size, mono=False, bold=False, colour=None,
               mono_size=8.5):
    cell.text = ""
    p = cell.paragraphs[0]
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.space_before = Pt(2)
    p.paragraph_format.line_spacing = 1.0
    run = p.add_run(str(value))
    run.font.size = Pt(mono_size if mono else size)
    run.bold = bold
    if mono:
        run.font.name = "Consolas"
    if colour is not None:
        run.font.color.rgb = colour


def table(headers, rows, widths, mono_cols=(), font_size=9.5,
          bold_first=None, label_column=False, mono_size=8.5):
    """headers=None renders a headerless label/value table.

    bold_first defaults to True for tables with three or more columns, where the
    first column reads as a row label rather than data.
    """
    columns = len(widths)
    if bold_first is None:
        bold_first = columns > 2 or label_column

    total = sum(widths)
    widths_dxa = [int(round(CONTENT_DXA * w / total)) for w in widths]
    widths_dxa[-1] = CONTENT_DXA - sum(widths_dxa[:-1])   # keep the sum exact

    t = doc.add_table(rows=0, cols=columns)
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.LEFT
    t.autofit = False

    if headers:
        head = t.add_row()
        for i, label in enumerate(headers):
            _cell_text(head.cells[i], label, 9, bold=True, colour=NAVY)
            shade(head.cells[i], HDR_FILL)
        repeat_header(head)

    for record in rows:
        cells = t.add_row().cells
        for i, value in enumerate(record):
            first = i == 0 and bold_first
            _cell_text(
                cells[i], value, font_size,
                mono=i in mono_cols,
                bold=first,
                colour=NAVY if first else None,
                mono_size=mono_size,
            )
            if label_column and i == 0:
                shade(cells[i], ALT_FILL)

    for row in t.rows:
        no_split(row)

    set_fixed_layout(t, widths_dxa)

    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return t


# ----------------------------------------------------------------- footer

footer = section.footer
footer.paragraphs[0].text = ""

# A borderless two-cell table rather than a right tab stop: LibreOffice
# collapses the tab advance in footers, a table splits reliably in both.
ft = footer.add_table(rows=1, cols=2, width=Pt(CONTENT_DXA / 20))
ft.style = "Table Grid"
for border_edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
    element = OxmlElement(f"w:{border_edge}")
    element.set(qn("w:val"), "none")
    element.set(qn("w:sz"), "0")
    borders = ft._tbl.tblPr.find(qn("w:tblBorders"))
    if borders is None:
        borders = OxmlElement("w:tblBorders")
        ft._tbl.tblPr.append(borders)
    borders.append(element)

left_cell, right_cell = ft.rows[0].cells

lp = left_cell.paragraphs[0]
lr = lp.add_run("Validation360  |  Automated AI Rectification  |  Technical Summary")
lr.font.size = Pt(8)
lr.font.color.rgb = GREY

rp = right_cell.paragraphs[0]
rp.alignment = WD_ALIGN_PARAGRAPH.RIGHT


def footer_run(run):
    run.font.size = Pt(8)
    run.font.color.rgb = GREY


footer_run(rp.add_run("Page "))
footer_run(field(rp, "PAGE"))
footer_run(rp.add_run(" of "))
footer_run(field(rp, "NUMPAGES"))

set_fixed_layout(ft, [int(CONTENT_DXA * 0.68), CONTENT_DXA - int(CONTENT_DXA * 0.68)])


# ================================================================= TITLE

eyebrow = para("VALIDATION360  ·  ENGINEERING", bold=True, size=8.5,
               colour=BLUE, space_after=2)
for run in eyebrow.runs:
    run.font.name = "Calibri"

title = doc.add_paragraph()
title.paragraph_format.space_after = Pt(2)
tr = title.add_run("Automated AI Rectification of Assessor Guides")
tr.font.size = Pt(22)
tr.font.bold = True
tr.font.color.rgb = NAVY

sub = doc.add_paragraph()
sub.paragraph_format.space_after = Pt(10)
sr = sub.add_run("Technical implementation summary for engineering management")
sr.font.size = Pt(11.5)
sr.font.color.rgb = GREY
bottom_border(sub, NAVY_HEX, size=10, space=8)

para(space_after=4)

table(
    ["Item", "Detail"],
    [
        ["Feature", "On-demand generation of a rectified, marked-up Word assessor guide"],
        ["Repository", "rto-ocr-validation  ·  branch: development"],
        ["Date", "18 August 2026"],
        ["Status", "Implemented; verified end-to-end by the developer. Not yet released to production."],
        ["Scope of change", "5 new modules, 5 modified files, 1 database migration, 80 automated tests"],
        ["New dependencies", "None"],
    ],
    widths=[1.1, 3.4],
    font_size=10,
)


# ================================================================= 1

h1("1.  Executive summary")

para(
    "Validation360 already audits an RTO's assessment tool and produces a Rectification "
    "Plan naming every compliance failure and the corrective action required. Applying "
    "that plan to the actual assessment document has, until now, been entirely manual "
    "work for the RTO."
)

para(
    "This feature closes that gap. The user opens the Rectification Plan page and clicks "
    "one button; the system reads their originally uploaded Word assessor guide, applies "
    "the rectification plan to it, and returns a fully rewritten document in which every "
    "AI-made change is visibly marked and itemised. The RTO's own fonts, headers, footers, "
    "logo, heading hierarchy and table formatting are preserved exactly, because the "
    "system edits their file rather than generating a new one."
)

para(
    "The work is complete and covered by 80 automated tests that run offline. It introduces "
    "no new third-party dependencies and does not alter the existing validation pipeline, so "
    "the release risk to current functionality is low. Three items listed in section 9 should "
    "be closed before production release."
)

h2("At a glance")

table(
    ["Dimension", "Position"],
    [
        ["Trigger", "On demand, from the Rectification Plan page. Nothing is generated automatically."],
        ["Cost exposure", "1–6 model calls per document, incurred only when a user requests one."],
        ["Credits charged", "Zero by default (the Rectification Plan is already a paid step); configurable."],
        ["Generation time", "Approximately 1–3 minutes. Runs in the background; the user is not blocked."],
        ["Formatting fidelity", "Original document is cloned and edited in place; untouched content is byte-identical."],
        ["Fallback", "If the tool was uploaded as a PDF, replacement content is authored as a new document instead."],
        ["Impact on existing pipeline", "None. The LangGraph validation flow is unchanged."],
    ],
    widths=[1.3, 3.6],
    font_size=10,
)


# ================================================================= 2

h1("2.  Business context")

para(
    "The client's stated objective was to move from gap identification to gap resolution. "
    "The table below sets out what changed in product terms."
)

table(
    ["Stage", "Capability", "What the RTO receives"],
    [
        [
            "Before",
            "The AI audits the assessment tool and produces a validation report plus a "
            "Rectification Plan naming every compliance failure and the action required.",
            "Interactive report and PDF. All remediation work is manual.",
        ],
        [
            "After",
            "The AI additionally reads that plan and rewrites the uploaded assessor guide "
            "so the failures are resolved, marking and itemising every change it made.",
            "The same report and PDF, plus a rectified Word document ready to review and issue.",
        ],
    ],
    widths=[0.8, 2.6, 2.2],
)

para(
    "The Rectification Plan is the sole instruction set driving the rewriter. It is the "
    "architect's drawing; the rectified Word document is the building. Both remain part of "
    "the delivery, because the plan is the audit trail that justifies every change made."
)


# ================================================================= 3

h1("3.  Scope delivered")

h2("New modules")

table(
    ["File", "Responsibility"],
    [
        ["utils/docx_structure.py",
         "Walks the uploaded Word document and assigns every paragraph and table cell a "
         "stable address. Builds the index sent to the AI and resolves an address back to "
         "the exact object in the document."],
        ["utils/auto_rectification_state.py",
         "Typed schemas the AI response is validated against, so a malformed response is "
         "rejected at the API boundary rather than corrupting a document."],
        ["Agent/auto_rectification_agent.py",
         "The AI writer. Composes the prompt, calls the model, merges responses for long "
         "documents, and discards any instruction referring to a location that does not exist."],
        ["utils/word_generator.py",
         "Applies the AI's instructions to a copy of the RTO's file and appends the schedule "
         "of changes. Also builds the from-scratch document used for PDF sources."],
        ["utils/auto_rectification_service.py",
         "Coordinates the above: archives the source at upload, retrieves it on request, "
         "runs the writer, stores the output and records the result."],
    ],
    widths=[1.95, 3.25],
    mono_cols=(0,),
    mono_size=8,
)

h2("Modified files")

table(
    ["File", "Change"],
    [
        ["app.py",
         "Three new API endpoints, an ownership guard, a background worker, and archival of "
         "the source document on both upload paths."],
        ["database/models.py",
         "New AutoRectificationOutput table and a source reference column on documents."],
        ["utils/persistence.py",
         "Save and retrieve helpers, following the existing agent-output convention."],
        ["utils/s3_service.py",
         "Key-addressed upload and download, plus download-disposition presigned URLs."],
        ["Templeats/rectification_plan.html",
         "The download call-to-action, dropdown entries, and the client-side progress logic."],
    ],
    widths=[1.95, 3.25],
    mono_cols=(0,),
    mono_size=8,
)

h2("Database migration")

rich([
    ("Migration ", {}),
    ("044_add_auto_rectification_output", {"mono": True}),
    (" adds the ", {}),
    ("auto_rectification_output", {"mono": True}),
    (" table and a ", {}),
    ("source_docx_ref", {"mono": True}),
    (" column on ", {}),
    ("documents", {"mono": True}),
    (". It follows the pattern established by migration 043, is idempotent, and has a "
     "working rollback. It must be applied in each environment before the feature "
     "functions.", {}),
])


# ================================================================= 4

h1("4.  How it works")

para(
    "Six stages, in execution order. Stage 1 happens at upload; stages 2 to 6 run when the "
    "user requests the document."
)

h3("Stage 1  ·  Archive the source at upload")

para(
    "Uploaded files are deleted once the validation pipeline finishes, which is correct "
    "behaviour for a working directory but leaves nothing to rectify later. A copy of the "
    "assessor guide is therefore archived to S3 at upload time, with a local-disk fallback "
    "when S3 is not configured. A failed archive never fails an upload; it only means the "
    "feature is unavailable for that particular run."
)

h3("Stage 2  ·  Read the document's structure")

para(
    "The document is walked once and every paragraph and table cell is given a stable "
    "address. Headings are detected so each block knows which section governs it. The result "
    "is a compact text index of the document that the AI can read, with an address on every line."
)

h3("Stage 3  ·  The AI produces instructions, not a document")

para(
    "The AI receives three inputs: the Unit of Competency, the Rectification Plan, and the "
    "document index. It returns a list of instructions, each naming one address, one action "
    "(add a table row, replace this text, mark this for removal, and so on) and the new "
    "content itself — a finished assessment question with a benchmark answer, not a note "
    "telling someone to write one."
)

h3("Stage 4  ·  Apply the instructions to a copy")

para(
    "The original file is copied, and the instructions are applied to the copy through the "
    "Word document format directly. New table rows are cloned from an existing row so they "
    "inherit its formatting; edited text keeps the surrounding font. Added and edited content "
    "is highlighted yellow. Content marked for removal is struck through rather than deleted, "
    "so the RTO can see what was taken out."
)

h3("Stage 5  ·  Append the schedule of changes")

para(
    "A Schedule of AI Rectifications is added at the end of the document: one row per change, "
    "giving the requirement code it satisfies, the action taken, and a plain-language reason. "
    "A second section lists anything the system could not apply automatically, so a partial "
    "result is reported honestly inside the deliverable itself."
)

h3("Stage 6  ·  Store and deliver")

para(
    "The file is stored in S3 (or on local disk) and the result recorded against the "
    "processing run. Delivery is a time-limited download link. A repeat request serves the "
    "stored file with no further AI cost."
)


# ================================================================= 5

h1("5.  Key engineering decisions")

para(
    "Three decisions determine the quality of the output. All three exist because a language "
    "model is excellent at writing assessment content and unreliable at anything structural."
)

h2("5.1  The AI never generates the Word document")

table(
    None,
    [
        ["Decision",
         "The model returns structured instructions. Python opens the RTO's own file and "
         "applies them."],
        ["Why",
         "A Word file is a package of XML parts carrying style, numbering, theme, header and "
         "image definitions. A model asked to reproduce that produces something plausible and "
         "wrong, and the RTO's branding and table formatting are lost."],
        ["Consequence",
         "Formatting preservation is a property of the design rather than something we hope "
         "for. Every byte not deliberately changed is the RTO's original."],
    ],
    widths=[0.9, 4.2],
    label_column=True,
)

h2("5.2  Instructions target addresses, not quoted text")

table(
    None,
    [
        ["Decision",
         "Each instruction names a document address the system generated, which the model "
         "copies back verbatim. It never quotes the original text for us to search for."],
        ["Why",
         "Text matching fails in four distinct ways on real assessor guides: the model "
         "normalises curly quotes and non-breaking spaces away; mapping matrices contain "
         "dozens of identical cells so a match is ambiguous; models paraphrase; and a "
         "successful match still leaves you guessing which formatting to keep."],
        ["Consequence",
         "Targeting is exact. Because the same single function produces both the index the "
         "model reads and the map used to resolve addresses, an address that fails to "
         "resolve is proof the model invented it — such instructions are discarded and "
         "reported to the RTO rather than applied."],
    ],
    widths=[0.9, 4.2],
    label_column=True,
)

h2("5.3  Visible markup rather than Word tracked changes")

table(
    None,
    [
        ["Decision",
         "Yellow highlight for additions and edits, strikethrough for removals, plus an "
         "itemised schedule of changes."],
        ["Why",
         "Native tracked changes are low-level revision markup with no library support. "
         "Producing them means hand-writing document XML, and a malformed revision block "
         "causes Word to refuse to open the file."],
        ["Consequence",
         "The same information is conveyed with no corruption risk. Native tracked changes "
         "remain a clean follow-up; the instruction format already carries everything such a "
         "writer would need."],
    ],
    widths=[0.9, 4.2],
    label_column=True,
)


# ================================================================= 6

h1("6.  Quality and verification")

para(
    "80 automated tests, all of which run offline — the AI call is stubbed, so the suite "
    "requires no API key, no network access and no database. All three files live in the "
    "tests/ directory."
)

table(
    ["Test file", "Tests", "Coverage"],
    [
        ["test_docx_structure.py", "20",
         "Address assignment and stability, heading detection, section attribution, index "
         "rendering, long-document splitting, rejection of malformed addresses."],
        ["test_word_generator.py", "32",
         "All seven edit actions, highlight and strikethrough marks, insertion ordering, "
         "style survival, source-file immutability, contents of the change schedule."],
        ["test_auto_rectification_agent.py", "28",
         "Prompt composition, duplicate handling, rejection of invented addresses, "
         "long-document fan-out and merge, cost cap, deliberate failure on an empty result."],
    ],
    widths=[1.85, 0.45, 3.0],
    mono_cols=(0,),
    mono_size=8,
)

h3("Three assertions carry most of the confidence")

bullet_rich([
    ("Untouched content is preserved", {"bold": True}),
    (" — every original paragraph is still present, in its original order, after surgery.", {}),
])
bullet_rich([
    ("The source file is never modified", {"bold": True}),
    (" — the archived original is byte-identical after a generation run.", {}),
])
bullet_rich([
    ("Invented addresses never reach the document", {"bold": True}),
    (" — a fabricated location is discarded and reported, not applied somewhere arbitrary.", {}),
])

h3("Verified by the developer")

para(
    "The feature has been exercised end-to-end and confirmed working. Automated tests pass "
    "and all three API endpoints register correctly."
)

h3("Not yet verified")

bullet(
    "Behaviour across a range of real client assessor guides. The tests use a synthetic "
    "fixture; formatting variety in the field is the main remaining unknown."
)
bullet(
    "Measured improvement. Feeding a rectified guide back through the validation pipeline "
    "would turn \"did this work?\" into a score. See section 10."
)


# ================================================================= 7

h1("7.  Operational considerations")

h2("Cost model")

para(
    "AI cost is incurred only when a user asks for a document. A typical assessor guide is a "
    "single model call; a very long or multi-part guide is split into at most six, which acts "
    "as a hard cost ceiling per document. Repeat downloads are served from storage at no AI cost."
)

rich([
    ("No credits are charged by default, on the reasoning that generating the Rectification "
     "Plan is already a paid step. If the Word output should be charged separately, set the ", {}),
    ("RECTIFIED_DOCX_CREDIT_COST", {"mono": True}),
    (" environment variable — no code change is required.", {}),
])

h2("Configuration")

table(
    ["Setting", "Default", "Purpose"],
    [
        ["RECTIFIED_DOCX_CREDIT_COST", "0", "Credits charged per generated document."],
        ["AWS_S3_BUCKET_NAME", "—", "When absent, archive and output fall back to local disk."],
        ["Model", "gpt-5.6-luna", "Matches the other agents in the pipeline."],
        ["Reasoning effort", "medium", "Matches the Rectification Plan agent."],
        ["Index budget per call", "90,000 chars", "Threshold at which a long document is split."],
        ["Maximum splits", "6", "Cost ceiling for a very large guide."],
    ],
    widths=[1.9, 1.0, 2.4],
)

h2("Storage")

para(
    "Archived source guides and generated documents are held under separate S3 prefixes keyed "
    "by document and processing-run identifiers. Where S3 is unavailable the same structure is "
    "mirrored on local disk inside the existing temporary-data directory, which is already "
    "excluded from version control. On an S3 deployment the local copies are caches and safe "
    "to clear."
)


# ================================================================= 8

h1("8.  Risks and limitations")

para(
    "Nothing in this path fails silently. Every degradation either reaches the user in plain "
    "language or is printed into the delivered document."
)

table(
    ["Item", "Impact", "Position"],
    [
        ["Progress display on multi-worker deployments", "Cosmetic",
         "In-flight status is held in process memory, following the existing pattern in the "
         "codebase. Under multiple web workers a status check may report \"not started\" while "
         "work is in progress. The document still arrives, because completion is read from the "
         "database. Moving status to the database or Redis would close this."],
        ["Nested tables", "Low",
         "Paragraphs inside a table within a table cell cannot be targeted. Rare in assessor "
         "guides; the system logs when it encounters them so prevalence can be measured."],
        ["Only the first Word file is rectified", "Low",
         "Uploads accept up to five files. Rectifying each and returning a zip is a contained "
         "change if client usage warrants it."],
        ["Formatting variety in the field", "Medium",
         "The largest remaining unknown. Testing against a spread of real client guides is the "
         "recommended next action."],
        ["AI content quality", "Medium",
         "The system guarantees that changes land in the correct place and that the document is "
         "not corrupted. It does not guarantee the pedagogical quality of a generated question. "
         "The change schedule is designed so a validator can review every change quickly."],
        ["Legacy .doc uploads", "Low",
         "Cannot be edited in place and take the authored-document path instead."],
    ],
    widths=[1.45, 0.62, 3.05],
)


# ================================================================= 9

h1("9.  Outstanding items before production release")

table(
    ["#", "Item", "Owner / effort"],
    [
        ["1", "Apply migration 044 to staging and production. The feature does not function "
              "without it. The migration is idempotent and reversible.",
         "Deployment · minutes"],
        ["2", "Confirm S3 credentials are present in each environment. Without them the "
              "feature still works but stores files on local disk, which will not survive a "
              "container restart.",
         "Deployment · minutes"],
        ["3", "Run the feature against a set of real client assessor guides and review the "
              "output in Word. This is the substantive remaining verification.",
         "Engineering + validation SME · 1 day"],
    ],
    widths=[0.3, 3.6, 1.2],
)

rich([
    ("A minor note for developers: ", {}),
    ("pytest", {"mono": True}),
    (" is not installed in the project virtual environment. The tests are written so they run "
     "under the standard library test runner as well, so no installation is required to "
     "verify the build.", {}),
], space_after=8)


# ================================================================= 10

h1("10.  Recommended next steps")

h3("1.  Round-trip scoring")

para(
    "Feed a rectified guide back through the existing validation pipeline. The compliance "
    "score before and after becomes a direct measure of whether the rectification worked, and "
    "turns future prompt changes into something measurable rather than anecdotal. This is the "
    "highest-value follow-up and reuses infrastructure that already exists."
)

h3("2.  Per-change review before generation")

para(
    "The AI's instruction set is structured data held in the database. Presenting it in the "
    "interface before the document is built, with the option to accept or reject individual "
    "changes, would give the RTO editorial control and is a strong differentiator for a "
    "compliance product."
)

h3("3.  Native Word tracked changes")

para(
    "Once confidence in the output is established with real client documents, converting the "
    "highlight markup to native tracked changes would let the RTO accept or reject each change "
    "using Word's own review tools. Deliberately deferred, as noted in section 5.3, because it "
    "carries a file-corruption risk that the current approach does not."
)

para(space_after=4)
closing = doc.add_paragraph()
bottom_border(closing, "C9D6E0", size=6, space=4)
closing.paragraph_format.space_after = Pt(6)

note = doc.add_paragraph()
nr = note.add_run(
    "A detailed engineering reference covering the address scheme, the document-editing "
    "mechanics and the full failure-mode matrix is maintained alongside the code at "
    "docs/assessor-guide-rectifier.html."
)
nr.italic = True
nr.font.size = Pt(9)
nr.font.color.rgb = GREY


os.makedirs(os.path.dirname(os.path.abspath(OUT)), exist_ok=True)
doc.save(OUT)
print("saved", OUT)
