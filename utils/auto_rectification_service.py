"""
Orchestration for the automated AI rectification feature.

Flow
----
1. At upload time, `archive_source_document()` keeps a copy of the assessor
   guide. The working copies under uploads/ are deleted once the validation
   pipeline finishes, but the rectified document is produced on demand from the
   Rectification Plan page long afterwards, so an archive is required.

2. When the user asks for the rectified document,
   `generate_rectified_document()` fetches that archive, runs
   `Agent/auto_rectification_agent`, hands the result to
   `utils/word_generator`, stores the .docx and persists the record.

3. `resolve_download()` turns the stored record into something the browser can
   download - a presigned S3 URL, or a local path served by Flask.

Only the first .docx among the uploaded trainer guides is rectified. When no
.docx was uploaded the agent falls back to authored mode and writes a new
document from scratch, since a PDF cannot be edited in place.
"""

import logging
import os
import shutil
import uuid
from typing import Any, Dict, List, Optional, Tuple

from database.engine import SessionLocal
from database.models import Document, ProcessingRun
from utils.persistence import (
    get_auto_rectification_output,
    get_rectification_plan,
    persist_auto_rectification_output,
    set_document_source_ref,
)
from utils.s3_service import (
    download_key_to_path,
    get_download_url,
    s3_is_configured,
    upload_file_to_key,
)

logger = logging.getLogger(__name__)

# Local mirror used when S3 is not configured, and as the scratch area for
# documents pulled back down from S3.
LOCAL_ARCHIVE_ROOT = os.path.join("TempData", "source_docs")
LOCAL_OUTPUT_ROOT = os.path.join("TempData", "rectified_docs")

S3_ARCHIVE_PREFIX = "assessor_guides"
S3_OUTPUT_PREFIX = "rectified"

DOCX_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)


# ---------------------------------------------------------
# Source archival (upload time)
# ---------------------------------------------------------

def _pick_source_file(tg_paths: List[str]) -> Optional[str]:
    """First .docx among the uploads, else the first file of any type."""
    if not tg_paths:
        return None
    for path in tg_paths:
        if path and path.lower().endswith(".docx") and os.path.exists(path):
            return path
    for path in tg_paths:
        if path and os.path.exists(path):
            return path
    return None


def archive_source_document(document_id: str, tg_paths: List[str]) -> Optional[str]:
    """
    Keep a durable copy of the assessor guide and record it on the document.

    Returns the reference string ('s3://<key>' or 'file://<path>'), or None if
    there was nothing to archive. Never raises - a failed archive must not fail
    the upload, it only means auto-rectification is unavailable for that run.
    """
    try:
        source = _pick_source_file(tg_paths or [])
        if not source:
            return None

        basename = os.path.basename(source)
        reference = None

        if s3_is_configured():
            key = f"{S3_ARCHIVE_PREFIX}/{document_id}/{basename}"
            if upload_file_to_key(source, key):
                reference = f"s3://{key}"

        if reference is None:
            destination_dir = os.path.join(LOCAL_ARCHIVE_ROOT, str(document_id))
            os.makedirs(destination_dir, exist_ok=True)
            destination = os.path.join(destination_dir, basename)
            shutil.copy2(source, destination)
            reference = f"file://{destination}"

        set_document_source_ref(document_id, reference)
        logger.info("Archived assessor guide for document %s at %s", document_id, reference)
        return reference
    except Exception as e:
        logger.error("Failed to archive assessor guide for document %s: %s", document_id, e)
        return None


def _materialise_source(reference: Optional[str], fallback_paths: List[str]) -> Optional[str]:
    """Return a readable local path for the archived source, or None."""
    if reference:
        if reference.startswith("file://"):
            path = reference[len("file://"):]
            if os.path.exists(path):
                return path
            logger.warning("Archived assessor guide missing at %s", path)
        elif reference.startswith("s3://"):
            key = reference[len("s3://"):]
            # Mirror the full key path locally. Using just the basename would let
            # two documents with the same filename overwrite each other.
            destination = os.path.join(LOCAL_ARCHIVE_ROOT, "_s3", *key.split("/"))
            if download_key_to_path(key, destination):
                return destination
            logger.warning("Could not download archived assessor guide %s", key)

    # Runs created before archival existed may still have their upload on disk.
    return _pick_source_file(fallback_paths or [])


# ---------------------------------------------------------
# Generation
# ---------------------------------------------------------

def _load_context(processing_run_id: str) -> Optional[Dict[str, Any]]:
    """Gather the document row and rectification plan for a processing run."""
    session = SessionLocal()
    try:
        run = session.query(ProcessingRun).filter(
            ProcessingRun.id == uuid.UUID(str(processing_run_id))
        ).first()
        if not run:
            return None

        document = session.query(Document).filter(Document.id == run.document_id).first()
        if not document:
            return None

        storage_paths = [p for p in (document.storage_path or "").split(";") if p]
        uoc_extraction = document.uoc_extraction or {}
        unit = uoc_extraction.get("unit", {}) if isinstance(uoc_extraction, dict) else {}

        return {
            "document_id": str(document.id),
            "source_docx_ref": document.source_docx_ref,
            "storage_paths": storage_paths,
            "uoc_json": uoc_extraction,
            "unit_code": unit.get("unit_code") or document.uoc_code or "",
            "unit_title": unit.get("unit_title") or document.unit_title or "",
        }
    finally:
        session.close()


def _extract_pdf_text(path: str, max_chars: int = 60_000) -> Optional[str]:
    try:
        import pdfplumber

        parts = []
        with pdfplumber.open(path) as pdf:
            for page in pdf.pages:
                text = page.extract_text() or ""
                if text:
                    parts.append(text)
                if sum(len(p) for p in parts) > max_chars:
                    break
        return "\n".join(parts)[:max_chars] or None
    except Exception as e:
        logger.warning("Could not extract text from PDF %s: %s", path, e)
        return None


def _store_output(processing_run_id: str, local_path: str, filename: str) -> Tuple[Optional[str], str]:
    """Upload the generated document. Returns (s3_key, local_path)."""
    s3_key = None
    if s3_is_configured():
        key = f"{S3_OUTPUT_PREFIX}/{processing_run_id}/{filename}"
        s3_key = upload_file_to_key(local_path, key, content_type=DOCX_CONTENT_TYPE)
    return s3_key, local_path


def generate_rectified_document(processing_run_id: str, force: bool = False) -> Dict[str, Any]:
    """
    Produce (or return the cached) rectified Word document for a processing run.

    Returns a result dict with `success`; on failure `error` explains why in
    language safe to show the user.
    """
    from Agent.auto_rectification_agent import (
        generate_authored_content,
        generate_patches,
    )
    from utils.docx_structure import extract_docx_structure
    from utils.word_generator import apply_patches, build_authored_docx, rectified_filename

    if not force:
        cached = get_auto_rectification_output(processing_run_id)
        if cached and (cached.get("docx_s3_key") or cached.get("docx_local_path")):
            return {"success": True, "cached": True, "record": cached}

    plan = get_rectification_plan(processing_run_id)
    if not plan:
        return {
            "success": False,
            "error": "No Rectification Plan exists for this report yet. Generate the plan first.",
        }

    context = _load_context(processing_run_id)
    if not context:
        return {"success": False, "error": "Processing run or document not found."}

    source_path = _materialise_source(context["source_docx_ref"], context["storage_paths"])
    if not source_path:
        return {
            "success": False,
            "error": (
                "The original assessment tool is no longer available for this report, "
                "so a rectified document cannot be produced. Please re-upload the tool "
                "to run a new validation."
            ),
        }

    unit_code = context["unit_code"]
    unit_title = context["unit_title"]
    is_docx = source_path.lower().endswith(".docx")

    output_dir = os.path.join(LOCAL_OUTPUT_ROOT, str(processing_run_id))
    os.makedirs(output_dir, exist_ok=True)

    if is_docx:
        try:
            structure = extract_docx_structure(source_path)
        except Exception as e:
            logger.error("Failed to read assessor guide %s: %s", source_path, e)
            return {"success": False, "error": "The uploaded Word document could not be read."}

        patches = generate_patches(
            structure=structure,
            rectification_plan=plan,
            uoc_json=context["uoc_json"],
            unit_code=unit_code,
        )
        if patches is None:
            return {
                "success": False,
                "error": "The rectification writer could not produce any changes. Please try again.",
            }

        filename = rectified_filename(unit_code, "patch")
        output_path = os.path.join(output_dir, filename)
        report = apply_patches(
            source_path=source_path,
            patches=patches,
            output_path=output_path,
            unit_code=unit_code,
            unit_title=unit_title,
        )
        mode = "patch"
        payload_json = patches.model_dump()
    else:
        authored = generate_authored_content(
            rectification_plan=plan,
            uoc_json=context["uoc_json"],
            unit_code=unit_code,
            source_text=_extract_pdf_text(source_path),
        )
        if authored is None:
            return {
                "success": False,
                "error": "The rectification writer could not produce any content. Please try again.",
            }

        filename = rectified_filename(unit_code, "authored")
        output_path = os.path.join(output_dir, filename)
        report = build_authored_docx(
            authored=authored,
            output_path=output_path,
            unit_code=unit_code,
            unit_title=unit_title,
        )
        mode = "authored"
        payload_json = authored.model_dump()

    s3_key, local_path = _store_output(processing_run_id, output_path, filename)

    record = persist_auto_rectification_output(
        processing_run_id,
        {
            "mode": mode,
            "patches_json": payload_json,
            "docx_s3_key": s3_key,
            "docx_local_path": local_path,
            "docx_filename": filename,
            "source_docx_ref": context["source_docx_ref"],
            "applied_count": report.get("applied_count", 0),
            "skipped_count": report.get("skipped_count", 0),
            "generation_report": {
                "skipped": report.get("skipped", []),
                "unaddressed": report.get("unaddressed", []),
            },
        },
    )

    if not record:
        # The file exists but we could not record it; report enough for the
        # caller to still serve this run's download.
        record = {
            "mode": mode,
            "docx_s3_key": s3_key,
            "docx_local_path": local_path,
            "docx_filename": filename,
            "applied_count": report.get("applied_count", 0),
            "skipped_count": report.get("skipped_count", 0),
        }

    return {"success": True, "cached": False, "record": record}


# ---------------------------------------------------------
# Download resolution
# ---------------------------------------------------------

def resolve_download(processing_run_id: str) -> Optional[Dict[str, Any]]:
    """
    Return how to deliver the stored document, or None if none exists.

        {"kind": "url",  "url": ...,  "filename": ...}
        {"kind": "file", "path": ..., "filename": ...}
    """
    record = get_auto_rectification_output(processing_run_id)
    if not record:
        return None

    filename = record.get("docx_filename") or "Rectified_Assessor_Guide.docx"

    s3_key = record.get("docx_s3_key")
    if s3_key:
        url = get_download_url(s3_key, filename=filename, expires_in=86_400)
        if url:
            return {"kind": "url", "url": url, "filename": filename, "record": record}

    local_path = record.get("docx_local_path")
    if local_path and os.path.exists(local_path):
        return {"kind": "file", "path": local_path, "filename": filename, "record": record}

    return None
