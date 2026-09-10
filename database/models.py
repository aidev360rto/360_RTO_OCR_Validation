import uuid
from datetime import datetime, timezone
from sqlalchemy import Column, String, DateTime, ForeignKey, Text, Boolean, Integer, Numeric, JSON, Index, CheckConstraint, Float
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
from database.engine import Base

# ==========================================
# Core User & Role Models
# ==========================================

class Role(Base):
    __tablename__ = "roles"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String, unique=True, nullable=False)
    slug = Column(String, unique=True, nullable=False)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    users = relationship("User", back_populates="role")
    
    
    
class Organization(Base):
    __tablename__ = "organizations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String, unique=True, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    users = relationship("User", back_populates="organization")

class User(Base):
    __tablename__ = "users"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = Column(String, unique=True, nullable=False)
    password = Column(String, nullable=False)
    first_name = Column(String, nullable=True)
    last_name = Column(String, nullable=True)
    phone = Column(String, nullable=True)
    status = Column(String, default="active")
    role_id = Column(UUID(as_uuid=True), ForeignKey("roles.id"), nullable=True)
    organization_id = Column(UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=True)
    stripe_customer_id = Column(String, nullable=True)  
    stripe_subscription_id = Column(String, nullable=True)  
    zoho_record_id = Column(String, nullable=True)  
    zoho_contact_id = Column(String, nullable=True)
    is_demo = Column(Boolean, default=False)
    is_promo_user = Column(Boolean, default=False)
    accept_terms = Column(Boolean, default=False)
    origin_source = Column(String, default="direct")
    utm_source = Column(String, nullable=True)
    utm_medium = Column(String, nullable=True)
    utm_campaign = Column(String, nullable=True)
    utm_content = Column(String, nullable=True)
    utm_term = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    # Relationships
    role = relationship("Role", back_populates="users")
    organization = relationship("Organization", back_populates="users")
    documents = relationship("Document", back_populates="uploader")
    tokens = relationship("UserToken", back_populates="user")
    credit_wallet = relationship("CreditWallet", uselist=False, back_populates="user")
    credit_ledger_entries = relationship("CreditLedger", back_populates="user")
    validation_jobs = relationship("ValidationJob", back_populates="client")
    system_audit_logs = relationship("SystemAuditLog", back_populates="user")
    zoho_sync_logs = relationship("ZohoSyncLog", back_populates="user")
    coupon_redemptions = relationship("CouponRedemption", back_populates="user")
    report_reviews = relationship("ReportReview", back_populates="user")

    def to_dict(self):
        """Convert model instance to dictionary, excluding sensitive data like password"""
        return {
            "id": str(self.id),
            "email": self.email,
            # "password": self.password, # Do not return password by default
            "first_name": self.first_name,
            "last_name": self.last_name,
            "phone": self.phone,
            "status": self.status,
            "role_id": str(self.role_id) if self.role_id else None,
            "organization_id": str(self.organization_id) if self.organization_id else None,
            "is_demo": self.is_demo,
            "is_promo_user": self.is_promo_user,
            "accept_terms": self.accept_terms,
            "origin_source": self.origin_source,
            "utm_source": self.utm_source,
            "utm_medium": self.utm_medium,
            "utm_campaign": self.utm_campaign,
            "utm_content": self.utm_content,
            "utm_term": self.utm_term,
            "zoho_contact_id": self.zoho_contact_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at
        }

class UserToken(Base):
    __tablename__ = "user_tokens"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    access_token = Column(String, nullable=False)
    refresh_token = Column(String, nullable=False)
    token_type = Column(String, nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    refresh_expires_at = Column(DateTime(timezone=True), nullable=False)
    last_activity_at = Column(DateTime(timezone=True), nullable=True)
    is_revoked = Column(Boolean, default=False)
    ip_address = Column(String, nullable=True)
    user_agent = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    # Relationships
    user = relationship("User", back_populates="tokens")


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    token_hash = Column(String(128), unique=True, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)
    ip_address = Column(String(45), nullable=True)
    user_agent = Column(String(500), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User")


# ==========================================
# Branding
# ==========================================

class BrandingProfile(Base):
    __tablename__ = "branding_profiles"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String, nullable=False)
    logo_path = Column(String, nullable=True)
    theme = Column(JSONB, default={})
    is_default = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    # Relationships
    documents = relationship("Document", back_populates="branding_profile")


# ==========================================
# Documents & Processing
# ==========================================

class Document(Base):
    __tablename__ = "documents"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_name = Column(String, nullable=False)
    uoc_code = Column(String, nullable=True)
    unit_title = Column(String, nullable=True)
    document_type = Column(String, nullable=True)
    document_size_mb = Column(Numeric, nullable=True)
    language = Column(String, nullable=True)
    publisher_name = Column(String, nullable=True)
    storage_path = Column(String, nullable=False)
    file_hash = Column(String, nullable=True)
    status = Column(String, nullable=True)
    uploaded_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    branding_profile_id = Column(UUID(as_uuid=True), ForeignKey("branding_profiles.id"), nullable=True)
    branding_overrides = Column(JSONB, nullable=True)
    validator_info = Column(JSONB, nullable=True)
    uoc_extraction = Column(JSONB, nullable=True)
    # Archived copy of the source assessor guide (s3://<key> or file://<path>).
    # The uploads/ copies are deleted once the pipeline finishes, so this is what
    # the on-demand auto-rectification reads from.
    source_docx_ref = Column(String, nullable=True)
    uploaded_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    uploader = relationship("User", back_populates="documents")
    branding_profile = relationship("BrandingProfile", back_populates="documents")
    processing_runs = relationship("ProcessingRun", back_populates="document")
    validation_jobs = relationship("ValidationJob", back_populates="document")
    exports = relationship("Export", back_populates="document")
    versions = relationship("DocumentVersion", back_populates="document")
    report_reviews = relationship("ReportReview", back_populates="document")

class DocumentVersion(Base):
    __tablename__ = "document_versions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id"), nullable=False)
    report_version = Column(Integer, nullable=True)
    is_latest = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    document = relationship("Document", back_populates="versions")

class ProcessingRun(Base):
    __tablename__ = "processing_runs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id"), nullable=False)
    pipeline_version = Column(String, nullable=True)
    status = Column(String, nullable=True)
    error_message = Column(Text, nullable=True)
    executed_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    executed_at = Column(DateTime(timezone=True), server_default=func.now())
    completed_at = Column(DateTime(timezone=True), nullable=True)
    is_email_sent = Column(Boolean, default=False)
    email_status = Column(String, default="PENDING")
    email_sent_at = Column(DateTime(timezone=True), nullable=True)
    email_error = Column(Text, nullable=True)

    # Relationships
    document = relationship("Document", back_populates="processing_runs")
    agent_executions = relationship("AgentExecution", back_populates="processing_run")

class AgentExecution(Base):
    __tablename__ = "agent_executions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    processing_run_id = Column(UUID(as_uuid=True), ForeignKey("processing_runs.id"), nullable=False)
    agent_key = Column(String, nullable=False)
    execution_order = Column(Integer, nullable=False)
    status = Column(String, nullable=True)
    user_overrides = Column(JSONB, nullable=True)
    error_message = Column(Text, nullable=True)
    retry_count = Column(Integer, default=0)
    model_used = Column(String, nullable=True)
    prompt_version = Column(String, nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    processing_run = relationship("ProcessingRun", back_populates="agent_executions")
    
    # Mapping Relationships (One-to-One or One-to-Many depending on logic, simplified here)
    # Note: These tables link back to agent_execution_id

class Export(Base):
    __tablename__ = "exports"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id"), nullable=True)
    available_formats = Column(JSONB, nullable=True)
    branding_snapshot = Column(JSONB, nullable=True)
    export_path = Column(String, nullable=True)
    export_count = Column(Integer, default=0)
    last_exported_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    document = relationship("Document", back_populates="exports")

class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id"), nullable=True)
    processing_run_id = Column(UUID(as_uuid=True), ForeignKey("processing_runs.id"), nullable=True)
    agent_execution_id = Column(UUID(as_uuid=True), ForeignKey("agent_executions.id"), nullable=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    event_type = Column(String, nullable=False)
    event_metadata = Column(JSONB, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class SystemAuditLog(Base):
    __tablename__ = "system_audit_logs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    action_type = Column(String(100), nullable=False)
    module_name = Column(String(100), nullable=False)
    description = Column(Text, nullable=True)
    ip_address = Column(String(45), nullable=True)
    user_agent = Column(String(500), nullable=True)
    log_metadata = Column("metadata", JSONB, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    user = relationship("User", back_populates="system_audit_logs")


class ZohoSyncLog(Base):
    __tablename__ = "zoho_sync_logs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    module_name = Column(String(100), nullable=False) 
    action = Column(String(100), nullable=False)      
    status = Column(String(50), nullable=False)      
    
    # --- Detailed Payload Fields (Extracted for easier tracking) ---
    email = Column(String(255), nullable=True, index=True)
    external_user_id = Column(String(100), nullable=True)
    full_name = Column(String(255), nullable=True)
    
    # Section A - Identity
    first_name = Column(String(100), nullable=True)
    last_name = Column(String(100), nullable=True)
    phone = Column(String(50), nullable=True)
    lead_source = Column(String(100), nullable=True)
    account_status = Column(String(50), nullable=True)
    signup_at = Column(String(100), nullable=True)
    organization = Column(String(255), nullable=True)
    
    # Section B - Demo
    demo_taken = Column(Boolean, nullable=True)
    demo_date = Column(String(100), nullable=True)
    demo_status = Column(String(50), nullable=True)
    demo_terms_accepted = Column(Boolean, nullable=True)
    demo_converted = Column(Boolean, nullable=True)
    
    # Section C - Subscription
    current_stage = Column(String(50), nullable=True)
    subscription_status = Column(String(50), nullable=True)
    plan_name = Column(String(100), nullable=True)
    plan_interval = Column(String(50), nullable=True)
    subscription_start_date = Column(String(100), nullable=True)
    subscription_renewal_date = Column(String(100), nullable=True)
    subscription_cancelled = Column(Boolean, default=False)
    subscription_cancellation_date = Column(String(100), nullable=True)
    subscription_end_date = Column(String(100), nullable=True)
    stripe_customer_id = Column(String(100), nullable=True)
    stripe_subscription_id = Column(String(100), nullable=True)
    
    # Section D - Credits & Usage
    available_credits = Column(Integer, nullable=True)
    total_credits_purchased = Column(Integer, nullable=True)
    total_subscription_credits_purchased = Column(Integer, default=0)
    credits_used_lifetime = Column(Integer, nullable=True)
    credit_type = Column(String(50), nullable=True)
    credit_reset_date = Column(String(100), nullable=True)
    credit_end_date = Column(String(100), nullable=True)
    topup_count = Column(Integer, default=0)
    total_topup_spend = Column(Numeric, nullable=True)
    total_validations_run = Column(Integer, nullable=True)
    total_documents_uploaded = Column(Integer, nullable=True)
    last_validation_date = Column(String(100), nullable=True)

    # Section E - Activity
    last_login_date = Column(String(100), nullable=True)
    last_active_date = Column(String(100), nullable=True)
    
    # Section F — Journey
    lead_stage = Column(String(100), nullable=True)
    
    # Section G — Payments
    total_payments_made = Column(Integer, nullable=True)
    last_payment_date = Column(String(100), nullable=True)
    last_payment_amount_aud = Column(Numeric, nullable=True)
    payment_method = Column(String(100), nullable=True)
    has_refund = Column(Boolean, nullable=True)
    refund_amount = Column(Numeric, nullable=True)
    
    # Section H — Coupons & Discounts
    last_redeemed_coupon = Column(String(100), nullable=True)
    last_coupon_discount_amount = Column(Numeric, nullable=True)
    coupon_redeemed_at = Column(String(100), nullable=True)
    total_coupon_redemptions_count = Column(Integer, default=0)
    total_coupon_discount_savings = Column(Numeric, nullable=True)
    has_used_coupon = Column(Boolean, default=False)
    last_discount_type = Column(String(50), nullable=True)
    first_redeemed_coupon = Column(String(100), nullable=True)
    first_coupon_redeemed_at = Column(String(100), nullable=True)
    is_promo_user = Column(Boolean, nullable=True, default=False)
    promo_redemption_status = Column(String(100), nullable=True)
    
    # Section I — Report Ratings & Reviews
    latest_rating = Column(Integer, nullable=True)
    latest_review_text = Column(Text, nullable=True)
    average_rating = Column(Numeric, nullable=True)
    total_reviews_count = Column(Integer, default=0)
    
    # --- Raw JSON Payloads ---
    request_payload = Column(JSONB, nullable=True)
    response_data = Column(JSONB, nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    user = relationship("User", back_populates="zoho_sync_logs")


# ==========================================
# Report Reviews & Ratings
# ==========================================

class ReportReview(Base):
    __tablename__ = "report_reviews"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True)
    demo_session_id = Column(UUID(as_uuid=True), ForeignKey("demo_sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    processing_run_id = Column(UUID(as_uuid=True), ForeignKey("processing_runs.id", ondelete="SET NULL"), nullable=True)
    rating = Column(Integer, nullable=False)
    review_text = Column(Text, nullable=True)
    is_synced_to_zoho = Column(Boolean, default=False)
    zoho_synced_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        CheckConstraint('rating >= 1 AND rating <= 5', name='rating_between_1_and_5'),
    )

    # Relationships
    user = relationship("User", back_populates="report_reviews")
    document = relationship("Document", back_populates="report_reviews")
    demo_session = relationship("DemoSession", back_populates="report_reviews")
    processing_run = relationship("ProcessingRun")



# ==========================================
# Credit System
# ==========================================

class CreditPackage(Base):
    __tablename__ = "credit_packages"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String, nullable=False)
    credits = Column(Integer, nullable=False)
    price = Column(Numeric, nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class CreditWallet(Base):
    __tablename__ = "credit_wallet"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    client_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), unique=True, nullable=False)
    total_credits = Column(Integer, default=0)
    used_credits = Column(Integer, default=0)
    available_credits = Column(Integer, default=0)
    subscription_credits = Column(Integer, default=0)
    subscription_credits_used_in_cycle = Column(Integer, default=0)  # Track subscription credits used in current billing cycle
    plan_id = Column(String, nullable=True)
    plan_interval = Column(String, nullable=True)
    next_credit_reset_date = Column(DateTime(timezone=True), nullable=True)
    subscription_end_date = Column(DateTime(timezone=True), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    __table_args__ = (
        CheckConstraint('available_credits >= 0', name='wallet_non_negative'),
    )

    # Relationships
    user = relationship("User", back_populates="credit_wallet")

class Subscription(Base):
    """
    Dedicated table for SaaS subscription lifecycle.
    Separates billing state from usage (wallet).
    """
    __tablename__ = "subscriptions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    
    stripe_subscription_id = Column(String(255), unique=True, nullable=False, index=True)
    stripe_customer_id = Column(String(255), nullable=False)
    
    # Links to our catalog
    price_id = Column(UUID(as_uuid=True), ForeignKey("stripe_prices.id"), nullable=True)
    
    # active | past_due | unpaid | canceled | incomplete | incomplete_expired | trialing
    status = Column(String(50), nullable=False, index=True)
    
    current_period_start = Column(DateTime(timezone=True), nullable=True)
    current_period_end = Column(DateTime(timezone=True), nullable=True)
    
    cancel_at_period_end = Column(Boolean, default=False)
    cancelled_at = Column(DateTime(timezone=True), nullable=True)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    # Relationships
    user = relationship("User")
    price = relationship("StripePrice")

    __table_args__ = (
        Index("idx_subscriptions_user_active", "user_id", unique=True, postgresql_where=(status == 'active')),
        Index("idx_subscriptions_status", "status"),
    )

class CreditLedger(Base):
    __tablename__ = "credit_ledger"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    client_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    
    # Traceability columns
    payment_transaction_id = Column(UUID(as_uuid=True), ForeignKey("payment_transactions.id"), nullable=True)
    subscription_id = Column(UUID(as_uuid=True), ForeignKey("subscriptions.id"), nullable=True)
    validation_job_id = Column(UUID(as_uuid=True), ForeignKey("validation_jobs.id"), nullable=True)
    
    # @deprecated: use specific reference IDs above
    reference_id = Column(UUID(as_uuid=True), nullable=True) 

    credit_type = Column(String, default="one_off") # one_off or subscription
    entry_type = Column(String, nullable=False) # CREDIT or DEBIT
    amount = Column(Integer, nullable=False)
    reason = Column(String, nullable=False)
    balance_after = Column(Integer, nullable=False)
    
    expires_at = Column(DateTime(timezone=True), nullable=True)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)

    user = relationship("User", back_populates="credit_ledger_entries")


class ManualPaymentRequest(Base):
    __tablename__ = "manual_payment_requests"
    __table_args__ = (
        Index("idx_mpr_user_id", "user_id"),
        Index("idx_mpr_status", "status"),
        Index("idx_mpr_reference", "payment_reference"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    requested_amount_aud = Column(Numeric(10, 2), nullable=False)
    credits_requested = Column(Integer, nullable=False)
    plan_reference = Column(String(255), nullable=True)
    status = Column(String(50), nullable=False, default="AWAITING_PROOF")

    reviewed_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    admin_notes = Column(Text, nullable=True)
    rejection_reason = Column(Text, nullable=True)

    credits_allocated = Column(Integer, nullable=True)
    credit_ledger_id = Column(UUID(as_uuid=True), ForeignKey("credit_ledger.id"), nullable=True)
    allocation_idempotency_key = Column(String(255), unique=True, nullable=True)

    proof_deadline = Column(DateTime(timezone=True), nullable=True)
    payment_reference = Column(String(100), unique=True, nullable=False)
    ip_address = Column(String(45), nullable=True)
    user_agent = Column(String(500), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    user = relationship("User", foreign_keys=[user_id])
    reviewer = relationship("User", foreign_keys=[reviewed_by])
    proofs = relationship("ManualPaymentProof", back_populates="request", cascade="all, delete-orphan")
    state_logs = relationship("ManualPaymentStateLog", back_populates="request", cascade="all, delete-orphan")


class ManualPaymentProof(Base):
    __tablename__ = "manual_payment_proofs"
    __table_args__ = (
        Index("idx_mpp_request_id", "request_id"),
        Index("idx_mpp_transaction_id", "transaction_id", unique=True),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    request_id = Column(UUID(as_uuid=True), ForeignKey("manual_payment_requests.id", ondelete="CASCADE"), nullable=False)
    uploaded_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    transaction_id = Column(String(255), nullable=False)
    transaction_date = Column(DateTime(timezone=True), nullable=True)
    payer_name = Column(String(255), nullable=True)
    payment_method = Column(String(100), nullable=True)
    notes = Column(Text, nullable=True)
    proof_status = Column(String(50), nullable=False, default="PENDING")
    reviewer_notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    request = relationship("ManualPaymentRequest", back_populates="proofs")
    uploader = relationship("User")


class BankAccountDetails(Base):
    __tablename__ = "bank_account_details"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    label = Column(String(255), nullable=False)
    bank_name = Column(String(255), nullable=False)
    account_name = Column(String(255), nullable=False)
    bsb = Column(String(20), nullable=True)
    account_number = Column(String(50), nullable=False)
    swift_code = Column(String(20), nullable=True)
    iban = Column(String(50), nullable=True)
    currency = Column(String(10), nullable=False, default="AUD")
    instructions = Column(Text, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class ManualPaymentStateLog(Base):
    __tablename__ = "manual_payment_state_log"
    __table_args__ = (
        Index("idx_mpsl_request_id", "request_id"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    request_id = Column(UUID(as_uuid=True), ForeignKey("manual_payment_requests.id", ondelete="CASCADE"), nullable=False)
    from_status = Column(String(50), nullable=True)
    to_status = Column(String(50), nullable=False)
    actor_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    actor_type = Column(String(20), nullable=False)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    request = relationship("ManualPaymentRequest", back_populates="state_logs")
    actor = relationship("User")

class ValidationJob(Base):
    __tablename__ = "validation_jobs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    client_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id"), nullable=False)
    status = Column(String, default="PENDING")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    completed_at = Column(DateTime(timezone=True), nullable=True)
    is_email_sent = Column(Boolean, default=False)
    email_status = Column(String, default="PENDING")
    email_sent_at = Column(DateTime(timezone=True), nullable=True)
    email_error = Column(Text, nullable=True)

    client = relationship("User", back_populates="validation_jobs")
    document = relationship("Document", back_populates="validation_jobs")


# ==========================================
# Assessment Mapping Tables
# ==========================================

class ValidationMapping(Base):
    __tablename__ = "validation_mapping"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_execution_id = Column(UUID(as_uuid=True), ForeignKey("agent_executions.id"), nullable=False)
    element = Column(String, nullable=False)
    performance_criteria = Column(JSONB, nullable=False)
    is_user_modified = Column(Boolean, default=False)
    modified_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    modified_at = Column(DateTime(timezone=True), onupdate=func.now())

class FoundationSkillsMapping(Base):
    __tablename__ = "foundation_skills_mapping"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_execution_id = Column(UUID(as_uuid=True), ForeignKey("agent_executions.id"), nullable=False)
    skill_id = Column(String, nullable=True)
    skill_name = Column(String, nullable=True)
    description = Column(String, nullable=True)
    mapping_status = Column(String, nullable=False)
    gaps = Column(JSONB, nullable=True)
    assessment_activities = Column(JSONB, nullable=True)
    validation_notes = Column(JSONB, nullable=True)
    is_user_modified = Column(Boolean, default=False)
    modified_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    modified_at = Column(DateTime(timezone=True), onupdate=func.now())

class AssessmentConditionsValidation(Base):
    __tablename__ = "assessment_conditions_validation"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_execution_id = Column(UUID(as_uuid=True), ForeignKey("agent_executions.id"), nullable=False)
    number = Column(Integer, nullable=False)
    heading = Column(String, nullable=False)
    level = Column(Integer, nullable=False)
    assessment_instructions = Column(JSONB, nullable=False)
    marking_guide = Column(JSONB, nullable=False)
    assessment_instrument = Column(JSONB, nullable=False)
    is_user_modified = Column(Boolean, default=False)
    modified_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    children = Column(JSONB, nullable=True)
    modified_at = Column(DateTime(timezone=True), onupdate=func.now())

class KnowledgeEvidenceValidation(Base):
    __tablename__ = "knowledge_evidence_validation"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_execution_id = Column(UUID(as_uuid=True), ForeignKey("agent_executions.id"), nullable=False)
    number = Column(String, nullable=False)
    heading = Column(String, nullable=False)
    level = Column(Integer, nullable=False)
    assessment_instructions = Column(JSONB, nullable=False)
    marking_guide = Column(JSONB, nullable=False)
    assessment_instrument = Column(JSONB, nullable=False)
    is_user_modified = Column(Boolean, default=False)
    modified_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    children = Column(JSONB, nullable=True)
    modified_at = Column(DateTime(timezone=True), onupdate=func.now())

class PerformanceEvidenceValidation(Base):
    __tablename__ = "performance_evidence_validation"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_execution_id = Column(UUID(as_uuid=True), ForeignKey("agent_executions.id"), nullable=False)
    evidence = Column(String, nullable=False)
    sub_evidence = Column(JSONB, nullable=True)
    source_references = Column(JSONB, nullable=True)
    assessment_instructions = Column(JSONB, nullable=False)
    marking_guide = Column(JSONB, nullable=False)
    assessment_instrument = Column(JSONB, nullable=False)
    sub_evidence_validations = Column(JSONB, nullable=True)
    is_user_modified = Column(Boolean, default=False)
    modified_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    modified_at = Column(DateTime(timezone=True), onupdate=func.now())
    
class MappingAgent(Base):
    __tablename__ = "mapping_agent"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_execution_id = Column(UUID(as_uuid=True), ForeignKey("agent_executions.id"), nullable=False)
    mapping_table = Column(JSONB, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class RectificationPlanAgent(Base):
    __tablename__ = "rectification_plan_agent"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_execution_id = Column(UUID(as_uuid=True), ForeignKey("agent_executions.id"), nullable=False)
    plan_data = Column(JSONB, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class AutoRectificationOutput(Base):
    """Rectified Word document produced from a RectificationPlanAgent output."""

    __tablename__ = "auto_rectification_output"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_execution_id = Column(UUID(as_uuid=True), ForeignKey("agent_executions.id"), nullable=False)
    # 'patch'    -> surgery applied to the RTO's own .docx
    # 'authored' -> new document written from scratch (source was a PDF)
    mode = Column(String, nullable=False)
    patches_json = Column(JSONB, nullable=False, default=dict)
    docx_s3_key = Column(String, nullable=True)
    docx_local_path = Column(String, nullable=True)
    docx_filename = Column(String, nullable=True)
    source_docx_ref = Column(String, nullable=True)
    applied_count = Column(Integer, default=0)
    skipped_count = Column(Integer, default=0)
    generation_report = Column(JSONB, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class SchemaMigration(Base):
    __tablename__ = "schema_migrations"
    
    id = Column(Integer, primary_key=True)
    migration_name = Column(String, nullable=False)
    executed_at = Column(DateTime(timezone=True), server_default=func.now())

class ComplianceValidation(Base):
    __tablename__ = "compliance_validation"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_execution_id = Column(UUID(as_uuid=True), ForeignKey("agent_executions.id"), nullable=False)
    elements_and_performance_criteria = Column(JSONB, nullable=True)
    foundation_skills = Column(JSONB, nullable=True)
    performance_evidence = Column(JSONB, nullable=True)
    knowledge_evidence = Column(JSONB, nullable=True)
    assessment_conditions = Column(JSONB, nullable=True)
    traffic_light_totals = Column(JSONB, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class DemoSession(Base):
    __tablename__ = "demo_sessions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = Column(String, nullable=True)
    trainer_guide_path = Column(String, nullable=True)
    uoc_path = Column(String, nullable=True)
    uoc_code = Column(String, nullable=True)
    industry_context = Column(String, nullable=True)
    eapc_result_json = Column(JSONB, nullable=True)
    fs_result_json = Column(JSONB, nullable=True)
    pe_result_json = Column(JSONB, nullable=True)
    ke_result_json = Column(JSONB, nullable=True)
    ac_result_json = Column(JSONB, nullable=True)
    cv_result_json = Column(JSONB, nullable=True)
    mapping_result_json = Column(JSONB, nullable=True)
    validator_info = Column(JSONB, nullable=True)
    uoc_extraction = Column(JSONB, nullable=True)
    status = Column(String, default="created")
    expires_at = Column(DateTime(timezone=True), nullable=True)
    is_demo = Column(Boolean, default=True)
    is_registered = Column(Boolean, default=False)
    is_checked = Column(Boolean, default=False)
    accept_terms = Column(Boolean, default=False)
    origin_source = Column(String, default="direct")
    utm_source = Column(String, nullable=True)
    utm_medium = Column(String, nullable=True)
    utm_campaign = Column(String, nullable=True)
    utm_content = Column(String, nullable=True)
    utm_term = Column(String, nullable=True)
    zoho_record_id = Column(String, nullable=True)
    zoho_contact_id = Column(String, nullable=True)
    demo_counter = Column(Integer, nullable=False, default=0)
    demo_unlimited = Column(Boolean, default=False, nullable=False)
    is_promo_user = Column(Boolean, default=False, nullable=False)
    is_email_sent = Column(Boolean, default=False)
    email_status = Column(String, default="PENDING")
    email_sent_at = Column(DateTime(timezone=True), nullable=True)
    email_error = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    report_reviews = relationship("ReportReview", back_populates="demo_session")

class DemoToFullMap(Base):
    __tablename__ = "demo_to_full_map"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    demo_session_id = Column(UUID(as_uuid=True), ForeignKey("demo_sessions.id"), nullable=False)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id"), nullable=False)
    processing_run_id = Column(UUID(as_uuid=True), ForeignKey("processing_runs.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())





# ==========================================
# Stripe Product & Price Catalogue
# ==========================================

class StripeProduct(Base):
    """
    Mirrors a Stripe Product object.
    Synced from Stripe via the /api/payments/sync-products admin endpoint.
    """
    __tablename__ = "stripe_products"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    stripe_product_id = Column(String(255), unique=True, nullable=False, index=True)
    name = Column(String(500), nullable=False)
    description = Column(Text, nullable=True)
    plan_type = Column(String(50), nullable=False, default="one_off")  # one_off | subscription
    credits = Column(Integer, nullable=False, default=0)               # credits per billing period
    is_active = Column(Boolean, default=True)
    images = Column(JSON, nullable=True)                              # product image URLs
    stripe_metadata = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    prices = relationship("StripePrice", back_populates="product", cascade="all, delete-orphan")


class StripePrice(Base):
    """
    Mirrors a Stripe Price object linked to a StripeProduct.
    Synced from Stripe via the /api/payments/sync-products admin endpoint.
    billing_interval: 'month' | 'year' | None (one-off)
    """
    __tablename__ = "stripe_prices"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    stripe_price_id = Column(String(255), unique=True, nullable=False, index=True)
    product_id = Column(UUID(as_uuid=True), ForeignKey("stripe_products.id", ondelete="CASCADE"), nullable=False)
    stripe_product_id = Column(String(255), nullable=False, index=True)
    currency = Column(String(10), nullable=False)
    unit_amount = Column(Integer, nullable=False)         # cents
    billing_interval = Column(String(50), nullable=True)  # 'month' | 'year' | None
    billing_interval_count = Column(Integer, nullable=True)
    billing_scheme = Column(String(50), nullable=True)
    is_active = Column(Boolean, default=True)
    is_default = Column(Boolean, default=False)
    stripe_metadata = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    product = relationship("StripeProduct", back_populates="prices")


class StripePriceHistory(Base):
    """
    Append-only snapshots of Stripe price changes.
    """
    __tablename__ = "stripe_price_history"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    stripe_price_id = Column(String(255), nullable=False, index=True)
    product_id = Column(UUID(as_uuid=True), nullable=False)
    stripe_product_id = Column(String(255), nullable=False, index=True)
    currency = Column(String(10), nullable=False)
    unit_amount = Column(Integer, nullable=False)
    billing_interval = Column(String(50), nullable=True)
    billing_interval_count = Column(Integer, nullable=True)
    billing_scheme = Column(String(50), nullable=True)
    is_active = Column(Boolean, nullable=False)
    is_default = Column(Boolean, nullable=False)
    valid_from = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    valid_to = Column(DateTime(timezone=True), nullable=True)
    change_reason = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


# ==========================================
# Stripe Payment Models
# ==========================================

class PaymentEvent(Base):
    """
    Idempotency table — one row per processed Stripe event (or synthetic poll event).

    stripe_event_id is the idempotency key (UNIQUE).
    stripe_session_id is NOT unique here — payment_intent.payment_failed events
    carry no session_id (empty string), and multiple event types can fire for the
    same session. Uniqueness on session_id would crash the handler.

    event_type: What kind of event was processed (for debugging double-credits).
    raw_event_snapshot: The Stripe data.object JSON — invaluable for replay/debugging.
    processing_duration_ms: Webhook handler latency for monitoring at scale.
    """
    __tablename__ = "payment_events"

    id                    = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    stripe_event_id       = Column(String(255), unique=True, nullable=False, index=True)
    stripe_session_id     = Column(String(255), nullable=True, index=True)   # NOT unique — see docstring
    payment_transaction_id = Column(UUID(as_uuid=True), ForeignKey("payment_transactions.id"), nullable=True, index=True)
    user_id               = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    event_type            = Column(String(100), nullable=True)               # checkout.session.completed etc.
    raw_event_snapshot    = Column(JSON, nullable=True)                      # data.object JSON for replay
    processing_duration_ms = Column(Integer, nullable=True)                 # handler latency
    processed_at          = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    transaction = relationship("PaymentTransaction")


class PaymentLog(Base):
    """
    Immutable audit trail — one row per payment attempt (success or failure).

    failure_reason: Why it failed (mirrors PaymentTransaction, kept here too for
        self-contained audit queries without joining another table).
    refund_amount / refunded_at: Pre-allocated for when charge.refund.updated
        events arrive — avoids ALTER TABLE in production under load.
    """
    __tablename__ = "payment_logs"

    id                = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id           = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    payment_transaction_id = Column(UUID(as_uuid=True), ForeignKey("payment_transactions.id"), nullable=True, index=True)
    stripe_session_id = Column(String(255), nullable=False, index=True)
    credits_added     = Column(Integer, nullable=False)
    # completed | failed | refunded | partially_refunded
    status            = Column(String(50), nullable=False, default="completed")
    failure_reason    = Column(Text, nullable=True)
    refund_amount     = Column(Integer, nullable=True)       # Cents; populated if refunded
    refunded_at       = Column(DateTime(timezone=True), nullable=True)
    created_at        = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    transaction = relationship("PaymentTransaction")


class PaymentTransaction(Base):
    """
    Primary operational table — one row per checkout session creation attempt.

    Status flow:
      pending → completed  (webhook or status-poll confirms payment)
      pending → failed     (payment_intent.payment_failed / async_payment_failed)
      pending → expired    (checkout.session.expired or expires_at passed)
      pending → cancelled  (user returns via cancel_url)

    Scale fields:
      attempt_number:              Which try this was for this user/package pair.
      superseded_by:               Links abandoned pending txns to the new attempt.
      stripe_customer_id:          Snapshot of which Stripe customer was charged.
      checkout_session_url:        Direct link for support staff in Stripe dashboard.
      stripe_payment_method_type:  card / au_becs_debit / etc. — failure pattern analysis.
      ip_address:                  Fraud detection ("all txns from this IP in last hour").
      completed_at:                Exact timestamp of payment success (separate from updated_at).
      expires_at:                  Stripe session expiry — background sweep job target.
    """
    __tablename__ = "payment_transactions"
    __table_args__ = (
        # Composite indexes for scale — see comments on each
        Index("ix_pt_user_status",    "user_id", "status"),
        Index("ix_pt_user_created",   "user_id", "created_at"),
        Index("ix_pt_ip_created",     "ip_address", "created_at"),
    )

    id                          = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id                     = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    stripe_session_id           = Column(String(255), nullable=True, unique=True, index=True)
    payment_intent_id           = Column(String(255), nullable=True, unique=True, index=True)
    stripe_price_id             = Column(String(255), nullable=True, index=True)

    package_id                  = Column(String(100), nullable=False)
    credits                     = Column(Integer, nullable=False)
    amount_total                = Column(Integer, nullable=False)    # Cents
    currency                    = Column(String(10), nullable=False)

    # pending | processing | completed | failed | cancelled | expired
    status                      = Column(String(50), nullable=False, default="pending")
    failure_reason              = Column(Text, nullable=True)

    # Retry / attempt tracking
    attempt_number              = Column(Integer, nullable=False, default=1)
    superseded_by               = Column(UUID(as_uuid=True), ForeignKey("payment_transactions.id"), nullable=True)

    # Stripe lifecycle snapshot fields
    stripe_customer_id          = Column(String(255), nullable=True)
    checkout_session_url        = Column(Text, nullable=True)
    stripe_payment_method_type  = Column(String(100), nullable=True)
    woocommerce_order_id        = Column(Integer, nullable=True, unique=True, index=True)
    woocommerce_order_status    = Column(String(50), nullable=True)
    woocommerce_order_error     = Column(Text, nullable=True)
    woocommerce_order_created_at = Column(DateTime(timezone=True), nullable=True)
    invoice_payment_reference   = Column(String(255), nullable=True)
    invoice_payment_date        = Column(DateTime(timezone=True), nullable=True)
    invoice_payment_notes       = Column(Text, nullable=True)
    invoice_receipt_url         = Column(Text, nullable=True)
    invoice_product_name        = Column(String(255), nullable=True)
    invoice_product_description = Column(Text, nullable=True)
    invoice_payment_verified_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    invoice_reference_submitted_at = Column(DateTime(timezone=True), nullable=True)

    # Operational / fraud-detection fields
    ip_address                  = Column(String(45), nullable=True)
    completed_at                = Column(DateTime(timezone=True), nullable=True)
    expires_at                  = Column(DateTime(timezone=True), nullable=True)

    created_at                  = Column(DateTime(timezone=True), server_default=func.now())
    updated_at                  = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class WooCommerceOrderSyncLog(Base):
    """
    Append-only log of WooCommerce order sync attempts.

    payment_transactions stores the current sync state. This table stores the
    request/response snapshots for support debugging and audit replay.
    """
    __tablename__ = "woocommerce_order_sync_logs"

    id                          = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    payment_transaction_id      = Column(UUID(as_uuid=True), ForeignKey("payment_transactions.id"), nullable=False, index=True)
    woocommerce_order_id        = Column(Integer, nullable=True, index=True)
    action                      = Column(String(50), nullable=False)
    target_status               = Column(String(50), nullable=True)
    billing_interval            = Column(String(50), nullable=True)
    request_payload             = Column(JSONB, nullable=True)
    response_payload            = Column(JSONB, nullable=True)
    error_message               = Column(Text, nullable=True)
    created_at                  = Column(DateTime(timezone=True), server_default=func.now())

    transaction = relationship("PaymentTransaction")


class PaymentRefund(Base):
    """
    Refund records — one row per Stripe refund object.

    Kept separate from PaymentLog so refund queries don't need to filter
    a large audit table. Credits are reversed when a refund is processed.

    initiated_by: 'system' | 'admin' | 'stripe'
    reason:       'duplicate' | 'fraudulent' | 'requested_by_customer'
    status:       'pending' | 'succeeded' | 'failed' | 'cancelled'
    """
    __tablename__ = "payment_refunds"

    id                     = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    payment_transaction_id = Column(UUID(as_uuid=True), ForeignKey("payment_transactions.id"), nullable=False, index=True)
    user_id                = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    stripe_refund_id       = Column(String(255), unique=True, nullable=False)
    stripe_charge_id       = Column(String(255), nullable=True)
    amount_refunded        = Column(Integer, nullable=False)   # Cents
    currency               = Column(String(10), nullable=False)
    credits_reversed       = Column(Integer, nullable=False)
    reason                 = Column(String(255), nullable=True)
    status                 = Column(String(50), nullable=False, default="pending")
    initiated_by           = Column(String(50), nullable=False, default="admin")
    created_at             = Column(DateTime(timezone=True), server_default=func.now())
    updated_at             = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class PaymentWebhookRaw(Base):
    """
    Append-only dead-letter queue — every incoming Stripe webhook delivery.

    NOT unique on stripe_event_id (Stripe retries produce multiple rows for
    the same event_id). This gives you a complete delivery audit trail,
    including retries, which PaymentEvent cannot provide.

    Use this to replay failed handlers without hitting the Stripe API again.
    processing_status: 'received' | 'processed' | 'failed' | 'skipped'
    """
    __tablename__ = "payment_webhooks_raw"

    id                = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    stripe_event_id   = Column(String(255), nullable=False, index=True)   # NOT unique
    event_type        = Column(String(100), nullable=False)
    payload           = Column(JSON, nullable=False)
    received_at       = Column(DateTime(timezone=True), server_default=func.now())
    processing_status = Column(String(50), nullable=False, default="received")
    error_message     = Column(Text, nullable=True)


# ==========================================
# Zoho Forms Webhook Leads
# ==========================================

class ZohoFormLead(Base):
    """
    Persists every inbound Zoho Forms webhook submission.

    This is the single source of truth for form-generated leads before they
    are pushed to Zoho CRM. Storing here first means we can:
      - Validate & enrich data
      - Avoid duplicate CRM entries (dedup by email before upsert)
      - Retry failed CRM syncs
      - Track UTM attribution directly inside the app
    """
    __tablename__ = "zoho_form_leads"

    id               = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    # Identity
    email            = Column(String, nullable=True, index=True)
    first_name       = Column(String, nullable=True)
    last_name        = Column(String, nullable=True)
    phone            = Column(String, nullable=True)
    company_name     = Column(String, nullable=True)

    # UTM / Marketing Attribution
    utm_source       = Column(String, nullable=True)
    utm_medium       = Column(String, nullable=True)
    utm_campaign     = Column(String, nullable=True)
    utm_content      = Column(String, nullable=True)
    utm_term         = Column(String, nullable=True)

    # Page context
    landing_page_url = Column(Text, nullable=True)
    referrer_url     = Column(Text, nullable=True)

    # Which Zoho Form triggered this
    form_name        = Column(String, nullable=True)
    form_id          = Column(String, nullable=True)

    # Full raw webhook payload — useful for debugging and replay
    raw_payload      = Column(JSONB, nullable=True)

    # CRM sync tracking
    crm_synced       = Column(Boolean, nullable=False, default=False)
    crm_synced_at    = Column(DateTime(timezone=True), nullable=True)
    crm_record_id    = Column(String, nullable=True)   # Zoho Validation_360 record ID
    crm_contact_id   = Column(String, nullable=True)   # Zoho Contacts record ID
    crm_sync_error   = Column(Text, nullable=True)

    # status: received | synced | failed | duplicate
    status           = Column(String, nullable=False, default="received")

    created_at       = Column(DateTime(timezone=True), server_default=func.now())


# ==========================================
# Coupon & Promotion Code Redemptions
# ==========================================

class CouponRedemption(Base):
    """
    Tracks coupons and promotion codes redeemed by users via Stripe checkout or subscription renewals.
    """
    __tablename__ = "coupon_redemptions"

    id                     = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id                = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    stripe_customer_id     = Column(String(255), nullable=True)
    stripe_coupon_id       = Column(String(255), nullable=False)          # Stripe coupon ID or promo code ID
    coupon_code            = Column(String(100), nullable=True)               # e.g. "SUMMER20", "WELCOME10"
    discount_type          = Column(String(50), nullable=True)              # "percent_off" or "amount_off"
    discount_value         = Column(Float, nullable=True)                  # e.g. 20.0 for 20% or 500 for $5 off
    amount_saved           = Column(Integer, default=0)                      # Total discount amount saved in cents (e.g. 500 = $5.00)
    currency               = Column(String(10), default="aud")
    stripe_session_id      = Column(String(255), nullable=True, index=True)
    stripe_invoice_id      = Column(String(255), nullable=True, index=True)
    stripe_subscription_id = Column(String(255), nullable=True)
    redeemed_at            = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    created_at             = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    user = relationship("User", back_populates="coupon_redemptions")

