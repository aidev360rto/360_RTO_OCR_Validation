"""
modules/reports/review_service.py

Service logic for capturing 1-5 star ratings and reviews for validation reports,
persisting them in PostgreSQL, and triggering Zoho CRM synchronization.
"""

import logging
import uuid
from typing import Optional, Tuple, Dict, Any
from datetime import datetime, timezone

from database.engine import SessionLocal
from database.models import ReportReview, User, Document, DemoSession, ProcessingRun
from crm_integration.zoho_service import ZohoCRMService

logger = logging.getLogger(__name__)
zoho_service = ZohoCRMService()


def submit_report_review(
    rating: int,
    review_text: Optional[str] = None,
    user_id: Optional[str] = None,
    document_id: Optional[str] = None,
    demo_session_id: Optional[str] = None,
    processing_run_id: Optional[str] = None
) -> Tuple[bool, Any, int]:
    """
    Validate, save report rating and review in DB, and trigger Zoho sync.

    Args:
        rating: Integer 1-5
        review_text: Optional review text / feedback comments
        user_id: Optional User UUID string
        document_id: Optional Document UUID string
        demo_session_id: Optional DemoSession UUID string
        processing_run_id: Optional ProcessingRun UUID string

    Returns:
        Tuple of (success, result_data_or_error_msg, http_status_code)
    """
    try:
        # 1. Input Validation
        if rating is None or not isinstance(rating, int) or rating < 1 or rating > 5:
            return False, "Rating must be an integer between 1 and 5", 400

        review_clean = (review_text or "").strip() if review_text else None
        if review_clean and len(review_clean) > 5000:
            review_clean = review_clean[:5000]

        user_uuid = None
        if user_id:
            try:
                user_uuid = uuid.UUID(str(user_id))
            except (ValueError, AttributeError):
                return False, "Invalid user_id format", 400

        doc_uuid = None
        if document_id:
            try:
                doc_uuid = uuid.UUID(str(document_id))
            except (ValueError, AttributeError):
                return False, "Invalid document_id format", 400

        demo_uuid = None
        if demo_session_id:
            try:
                demo_uuid = uuid.UUID(str(demo_session_id))
            except (ValueError, AttributeError):
                return False, "Invalid demo_session_id format", 400

        run_uuid = None
        if processing_run_id:
            try:
                run_uuid = uuid.UUID(str(processing_run_id))
            except (ValueError, AttributeError):
                return False, "Invalid processing_run_id format", 400

        db = SessionLocal()
        try:
            # Check user/demo/doc existence if provided
            if user_uuid:
                u = db.query(User).filter(User.id == user_uuid).first()
                if not u:
                    logger.warning(f"[review_service] User {user_uuid} not found during review submit")

            if demo_uuid and not user_uuid:
                demo = db.query(DemoSession).filter(DemoSession.id == demo_uuid).first()
                if not demo:
                    logger.warning(f"[review_service] DemoSession {demo_uuid} not found during review submit")

            # Check if a review already exists for this document or demo session
            existing_query = db.query(ReportReview)
            if doc_uuid:
                existing_review = existing_query.filter(ReportReview.document_id == doc_uuid).first()
                if existing_review:
                    return False, "A review and rating has already been submitted for this document.", 400
            elif demo_uuid:
                existing_review = existing_query.filter(ReportReview.demo_session_id == demo_uuid).first()
                if existing_review:
                    return False, "A review and rating has already been submitted for this document.", 400

            # 2. Persist to DB
            review = ReportReview(
                user_id=user_uuid,
                document_id=doc_uuid,
                demo_session_id=demo_uuid,
                processing_run_id=run_uuid,
                rating=rating,
                review_text=review_clean,
                is_synced_to_zoho=False,
                created_at=datetime.now(timezone.utc)
            )
            db.add(review)
            db.commit()
            db.refresh(review)

            review_id_str = str(review.id)
            logger.info(f"[review_service] Saved rating {rating} for user={user_uuid}, doc={doc_uuid}, demo={demo_uuid}")

            # 3. Trigger Async Zoho Sync
            if user_uuid:
                zoho_service.sync_in_background(str(user_uuid))
            elif demo_uuid:
                zoho_service.sync_demo_session_in_background(str(demo_uuid))

            return True, {
                "id": review_id_str,
                "rating": rating,
                "review_text": review_clean,
                "created_at": review.created_at.isoformat() if review.created_at else None
            }, 201

        except Exception as e:
            db.rollback()
            logger.error(f"[review_service] DB error while saving review: {e}")
            return False, "Database error saving review", 500
        finally:
            db.close()

    except Exception as ex:
        logger.error(f"[review_service] Unexpected error: {ex}")
        return False, "Internal server error", 500


def get_report_review(
    document_id: Optional[str] = None,
    demo_session_id: Optional[str] = None,
    user_id: Optional[str] = None
) -> Tuple[bool, Optional[Dict[str, Any]], int]:
    """
    Fetch an existing report review/rating by document_id, demo_session_id, or user_id.

    Returns:
        Tuple of (success, review_data_dict_or_None, http_status_code)
    """
    try:
        db = SessionLocal()
        try:
            query = db.query(ReportReview)

            doc_uuid = None
            if document_id:
                try:
                    doc_uuid = uuid.UUID(str(document_id))
                except (ValueError, AttributeError):
                    pass

            demo_uuid = None
            if demo_session_id:
                try:
                    demo_uuid = uuid.UUID(str(demo_session_id))
                except (ValueError, AttributeError):
                    pass

            user_uuid = None
            if user_id:
                try:
                    user_uuid = uuid.UUID(str(user_id))
                except (ValueError, AttributeError):
                    pass

            if doc_uuid:
                query = query.filter(ReportReview.document_id == doc_uuid)
            elif demo_uuid:
                query = query.filter(ReportReview.demo_session_id == demo_uuid)
            elif user_uuid:
                query = query.filter(ReportReview.user_id == user_uuid)
            else:
                return False, None, 400

            review = query.order_by(ReportReview.created_at.desc()).first()
            if not review:
                return True, None, 200

            return True, {
                "id": str(review.id),
                "rating": review.rating,
                "review_text": review.review_text,
                "created_at": review.created_at.isoformat() if review.created_at else None
            }, 200
        finally:
            db.close()
    except Exception as ex:
        logger.error(f"[review_service] Unexpected error getting review: {ex}")
        return False, None, 500

