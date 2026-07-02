"""
Admin Service Module
Business logic for admin operations including user management,
document management, credit management, and analytics using SQLAlchemy ORM
"""
import logging
import uuid
import json
import os
from typing import Optional, Dict, Any, List, Tuple
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash
from sqlalchemy import func, case, desc, or_, and_
from sqlalchemy.orm import aliased

from database.engine import SessionLocal
from database.models import (
    User, Role, Document, CreditWallet, CreditLedger, 
    AgentExecution, ProcessingRun, BrandingProfile, Organization, DocumentVersion,
    PaymentTransaction, DemoSession
)
from utils.user_service import get_user_by_email, get_all_roles, validate_email, validate_password
from utils.user_service import get_role_by_slug, generate_random_password
from utils.user_service import get_role_by_id, get_user_by_id_with_details as get_user_details_from_service
from utils.rbac import is_super_admin
from utils.deletion import delete_document_cascade
from modules.admin.audit_service import log_audit
from modules.credit_system.service import refund_document_credit, add_credits
from modules.payments.invoice_service import calculate_invoice_pricing, refresh_invoice_orders_from_woocommerce
from modules.payments.woocommerce_service import sync_woocommerce_order_for_payment

logger = logging.getLogger(__name__)

def _to_dict(obj):
    """Helper to convert SQLAlchemy object to dictionary"""
    if not obj:
        return None
    return {c.name: getattr(obj, c.name) for c in obj.__table__.columns}


def _payment_to_admin_order(payment, user=None):
    pricing = calculate_invoice_pricing(payment.credits)
    return {
        "id": str(payment.id),
        "user_id": str(payment.user_id),
        "email": user.email if user else None,
        "name": " ".join([p for p in [getattr(user, "first_name", None), getattr(user, "last_name", None)] if p]) if user else None,
        "package_id": payment.package_id,
        "product_name": payment.invoice_product_name,
        "product_description": payment.invoice_product_description,
        "credits": payment.credits,
        "discount_percent": float(pricing["discount_percent"]),
        "tier_label": pricing["tier_label"],
        "amount_total": payment.amount_total,
        "amount_display": f"${(payment.amount_total or 0) / 100:.2f} {str(payment.currency or 'AUD').upper()}",
        "currency": payment.currency,
        "status": payment.status,
        "woocommerce_order_id": payment.woocommerce_order_id,
        "woocommerce_order_status": payment.woocommerce_order_status,
        "payment_reference": payment.invoice_payment_reference,
        "receipt_url": payment.invoice_receipt_url,
        "payment_verified_by": str(payment.invoice_payment_verified_by) if payment.invoice_payment_verified_by else None,
        "reference_submitted_at": payment.invoice_reference_submitted_at.isoformat() if payment.invoice_reference_submitted_at else None,
        "completed_at": payment.completed_at.isoformat() if payment.completed_at else None,
        "checkout_session_url": payment.checkout_session_url,
        "stripe_session_id": payment.stripe_session_id,
        "created_at": payment.created_at.isoformat() if payment.created_at else None,
    }


# ===== Invoice Payment Orders =====

def get_invoice_orders(limit=50):
    session = SessionLocal()
    try:
        rows = (
            session.query(PaymentTransaction, User)
            .outerjoin(User, PaymentTransaction.user_id == User.id)
            .filter(PaymentTransaction.package_id.like("invoice:%"))
            .order_by(desc(PaymentTransaction.created_at))
            .limit(limit)
            .all()
        )
        refresh_invoice_orders_from_woocommerce([payment.id for payment, _user in rows])
        rows = (
            session.query(PaymentTransaction, User)
            .outerjoin(User, PaymentTransaction.user_id == User.id)
            .filter(PaymentTransaction.package_id.like("invoice:%"))
            .order_by(desc(PaymentTransaction.created_at))
            .limit(limit)
            .all()
        )
        return [_payment_to_admin_order(payment, user) for payment, user in rows]
    except Exception as e:
        logger.error(f"Error getting invoice orders: {str(e)}")
        return []
    finally:
        session.close()


def create_invoice_order(data, current_admin_id=None, ip_address=None, user_agent=None, host_url=None):
    session = SessionLocal()
    try:
        order_for = (data.get("order_for") or "existing").strip().lower()
        product_name = (data.get("product_name") or "").strip()
        description = (data.get("description") or "").strip()
        currency = (data.get("currency") or "aud").strip().lower()

        try:
            credits = int(data.get("credits") or 0)
        except (TypeError, ValueError):
            return False, None, "Credits must be a valid number"

        if not product_name:
            return False, None, "Product name is required"
        if credits <= 0:
            return False, None, "Credits must be greater than zero"
        pricing = calculate_invoice_pricing(credits)
        amount_cents = int(pricing["amount_total"] * 100)

        user = None
        new_user_password = None

        if order_for == "existing":
            user_id = data.get("user_id")
            if not user_id:
                return False, None, "Select an existing user"
            try:
                user_uuid = uuid.UUID(user_id)
            except ValueError:
                return False, None, "Invalid user selected"
            user = session.query(User).filter(User.id == user_uuid).first()
            if not user:
                return False, None, "Selected user was not found"
        elif order_for == "new":
            email = (data.get("email") or "").strip().lower()
            first_name = (data.get("first_name") or "").strip()
            last_name = (data.get("last_name") or "").strip()

            if not validate_email(email):
                return False, None, "Valid email is required for a new user"
            if session.query(User).filter(func.lower(User.email) == email).first():
                return False, None, "A user with this email already exists"

            role = get_role_by_slug("user")
            if not role:
                return False, None, "Default user role was not found"

            new_user_password = data.get("password") or generate_random_password()
            password_hash = generate_password_hash(new_user_password)
            user = User(
                email=email,
                password=password_hash,
                first_name=first_name or None,
                last_name=last_name or None,
                status="active",
                role_id=uuid.UUID(role["id"]),
                accept_terms=True,
                origin_source="admin_invoice_order",
            )
            session.add(user)
            session.flush()
        else:
            return False, None, "Choose either new user or existing user"

        custom_key = f"invoice:custom:{uuid.uuid4().hex[:12]}"
        payment = PaymentTransaction(
            user_id=user.id,
            package_id=custom_key,
            stripe_price_id=None,
            credits=credits,
            amount_total=amount_cents,
            currency=currency,
            status="pending",
            invoice_product_name=product_name,
            invoice_product_description=description or None,
            ip_address=ip_address,
        )
        session.add(payment)
        session.commit()
        session.refresh(payment)
        payment_id = str(payment.id)
        session.refresh(user)

        order = _payment_to_admin_order(payment, user)
        order["new_user_password"] = new_user_password
        order_id = sync_woocommerce_order_for_payment(
            payment_id,
            target_status=os.getenv("WOOCOMMERCE_INVOICE_ORDER_STATUS", "pending"),
        )
        if not order_id:
            return False, None, "Failed to create WooCommerce order for this invoice request"
        order["woocommerce_order_id"] = order_id

        log_audit(
            current_admin_id,
            "PAYMENT_INITIATED",
            f"Admin created custom invoice order for {user.email}: {product_name}",
            ip_address=ip_address,
            user_agent=user_agent,
            metadata={
                "target_user_id": str(user.id),
                "payment_id": payment_id,
                "woocommerce_order_id": order_id,
                "product_name": product_name,
                "credits": credits,
                "amount_cents": amount_cents,
                "price_per_credit": float(pricing["price_per_credit"]),
                "discount_percent": float(pricing["discount_percent"]),
                "currency": currency,
            },
        )

        return True, order, ""
    except Exception as e:
        session.rollback()
        logger.exception(f"Error creating invoice order: {str(e)}")
        return False, None, f"Error creating invoice order: {str(e)}"
    finally:
        session.close()

# ===== User Management =====

def get_all_users(limit=100, offset=0, search=None, role_filter=None, status_filter=None, current_user_id=None):
    """
    Get paginated list of all users with optional filters
    
    Args:
        limit: Maximum number of users to return
        offset: Number of users to skip
        search: Search term for email, first_name, or last_name
        role_filter: Filter by role ID
        status_filter: Filter by status (active/inactive)
        current_user_id: Current user ID (for organization filtering)
    
    Returns:
        tuple: (users_list, total_count)
    """
    session = SessionLocal()
    try:
        query = session.query(User)
        
        if search:
            search = search.strip()
            search_term = f"%{search}%"
            query = query.filter(
                or_(
                    User.email.ilike(search_term),
                    User.first_name.ilike(search_term),
                    User.last_name.ilike(search_term)
                )
            )
        
        if role_filter:
            query = query.filter(User.role_id == role_filter)
            
        if status_filter:
            query = query.filter(User.status == status_filter)
            
        if current_user_id:
            from utils.rbac import is_super_admin
            if not is_super_admin(current_user_id):
                user = session.query(User).filter(User.id == current_user_id).first()
                if user and user.organization_id:
                    query = query.filter(User.organization_id == user.organization_id)

        # Get total count
        total_count = query.count()
        
        # Get users with roles and organization
        users = query.outerjoin(Role).outerjoin(Organization).order_by(desc(User.created_at)).limit(limit).offset(offset).all()
        
        users_list = []
        for user in users:
            u_dict = _to_dict(user)
            u_dict['role_name'] = user.role.name if user.role else None
            u_dict['organization_name'] = user.organization.name if user.organization else None
            # Ensure UUIDs are strings
            u_dict['id'] = str(u_dict['id'])
            if u_dict['role_id']:
                u_dict['role_id'] = str(u_dict['role_id'])
            if u_dict.get('organization_id'):
                u_dict['organization_id'] = str(u_dict['organization_id'])
            users_list.append(u_dict)
            
        return users_list, total_count
        
    except Exception as e:
        logger.error(f"Error getting users: {str(e)}")
        return [], 0
    finally:
        session.close()


def create_user_admin(email, password, first_name, last_name, role_id, status='active', current_user_id=None, organization_id=None, ip_address=None, user_agent=None):
    """
    Create a new user (admin function)
    
    Args:
        current_user_id: ID of the admin creating the user (for super admin check)
        organization_id: Organization ID for the new user (NULL for super admins)
    
    Returns:
        tuple: (success, user_data, error_message)
    """
    session = SessionLocal()
    try:
        email = email.strip().lower()
        
        # Check existing (using ORM helper or direct query)
        if session.query(User).filter(func.lower(User.email) == email).first():
            return False, None, "User with this email already exists"
        
        if not validate_email(email):
            return False, None, "Invalid email format"
        
        is_valid, error_msg = validate_password(password)
        if not is_valid:
            return False, None, error_msg
        
        
        target_role = get_role_by_id(role_id)
        if target_role and target_role.get('slug') == 'super_admin':
            if not current_user_id or not is_super_admin(current_user_id):
                return False, None, "Only super admins can create other super admins"
            organization_id = None
        else:
            if organization_id is None and current_user_id:
                from utils.user_service import get_user_by_id
                current_user = get_user_by_id(current_user_id)
                if current_user:
                    organization_id = current_user.get('organization_id')
        
        password_hash = generate_password_hash(password)
        
        new_user = User(
            email=email,
            password=password_hash,
            first_name=first_name,
            last_name=last_name,
            status=status,
            role_id=uuid.UUID(role_id) if isinstance(role_id, str) else role_id,
            organization_id=uuid.UUID(organization_id) if isinstance(organization_id, str) else organization_id
        )
        
        session.add(new_user)
        session.commit()
        session.refresh(new_user)
        log_audit(
            current_user_id,
            'USER_CREATE',
            f"Admin created user: {email}",
            ip_address=ip_address,
            user_agent=user_agent,
            metadata={'target_user_id': str(new_user.id), 'role_id': str(role_id)}
        )
        
        logger.info(f"Admin created user: {email}")
        return True, _to_dict(new_user), ""
        
    except Exception as e:
        session.rollback()
        logger.error(f"Error creating user (admin): {str(e)}")
        return False, None, f"Error creating user: {str(e)}"
    finally:
        session.close()


def update_user_admin(user_id, email=None, first_name=None, last_name=None, role_id=None, status=None, current_admin_id=None, ip_address=None, user_agent=None):
    """
    Update user details (admin function)
    """
    session = SessionLocal()
    try:
        if isinstance(user_id, str):
            user_id = uuid.UUID(user_id)
            
        user = session.query(User).filter(User.id == user_id).first()
        if not user:
            return False, "User not found"
            
        updates_made = False
        
        if email is not None:
            email = email.strip().lower()
            if not validate_email(email):
                return False, "Invalid email format"
            user.email = email
            updates_made = True
        
        if first_name is not None:
            user.first_name = first_name.strip()
            updates_made = True
            
        if last_name is not None:
            user.last_name = last_name.strip()
            updates_made = True
            
        if role_id is not None:
            user.role_id = uuid.UUID(role_id) if isinstance(role_id, str) else role_id
            updates_made = True
            
        if status is not None:
            user.status = status
            updates_made = True
            
        if not updates_made:
            return False, "No fields to update"
            
        user.updated_at = func.now()
        session.commit()
        
        log_audit(
            current_admin_id,
            'USER_UPDATE',
            f"Admin updated user: {user.email}",
            ip_address=ip_address,
            user_agent=user_agent,
            metadata={'target_user_id': str(user_id), 'changes': {k: v for k, v in [('email', email), ('first_name', first_name), ('last_name', last_name), ('role_id', role_id), ('status', status)] if v is not None}}
        )
        
        logger.info(f"Admin updated user: {user_id}")
        return True, ""
        
    except Exception as e:
        session.rollback()
        logger.error(f"Error updating user (admin): {str(e)}")
        return False, f"Error updating user: {str(e)}"
    finally:
        session.close()


def delete_user_admin(user_id, current_admin_id=None, ip_address=None, user_agent=None):
    """
    Delete user (admin function)
    """
    session = SessionLocal()
    try:
        if isinstance(user_id, str):
            user_id = uuid.UUID(user_id)
            
        user = session.query(User).filter(User.id == user_id).first()
        if not user:
            return False, "User not found"
            
        email = user.email
        session.delete(user)
        session.commit()
        
        # Log audit
        log_audit(
            current_admin_id,
            'USER_DELETE',
            f"Admin deleted user: {email}",
            ip_address=ip_address,
            user_agent=user_agent,
            metadata={'target_user_id': str(user_id)}
        )
        
        logger.info(f"Admin deleted user: {user_id}")
        return True, ""
        
    except Exception as e:
        session.rollback()
        logger.error(f"Error deleting user (admin): {str(e)}")
        return False, f"Error deleting user: {str(e)}"
    finally:
        session.close()


def get_user_by_id_with_details(user_id):
    """
    Get a single user by ID with joined details (role, organization, credits)
    
    Args:
        user_id: User UUID
        
    Returns:
        dict: User data with details if found, None otherwise
    """
    return get_user_details_from_service(user_id)


def get_demo_users(limit=100, offset=0, search=None, start_date=None, end_date=None):
    """
    Get unique demo users by email with name details from registered users
    and the number of consumed demo validations.
    """
    session = SessionLocal()
    try:
        taken_condition = or_(
            and_(
                DemoSession.trainer_guide_path.isnot(None),
                DemoSession.trainer_guide_path != '',
            ),
            DemoSession.status.in_([
                'demo_processing',
                'demo_done',
                'upgraded',
                'full_processing',
                'completed',
            ]),
        )

        normalized_email = func.lower(func.trim(DemoSession.email))
        user_name_subquery = session.query(
            func.lower(User.email).label('email_key'),
            User.first_name.label('first_name'),
            User.last_name.label('last_name'),
        ).subquery()

        query = session.query(
            normalized_email.label('email_key'),
            func.min(DemoSession.email).label('email'),
            func.count(DemoSession.id).label('session_count'),
            func.coalesce(func.sum(case((taken_condition, 1), else_=0)), 0).label('taken_count'),
            func.coalesce(func.max(DemoSession.demo_counter), 0).label('max_demo_counter'),
            func.max(DemoSession.created_at).label('last_demo_at'),
            func.min(DemoSession.created_at).label('first_demo_at'),
            func.bool_or(DemoSession.is_registered).label('is_registered'),
            func.bool_and(DemoSession.is_checked).label('is_checked'),
        ).filter(
            DemoSession.email.isnot(None),
            func.trim(DemoSession.email) != '',
            DemoSession.is_demo.is_(True),
        )

        start_dt = datetime.fromisoformat(start_date) if start_date else None
        end_dt = (datetime.fromisoformat(end_date) + timedelta(days=1)) if end_date else None

        if start_dt:
            query = query.filter(DemoSession.created_at >= start_dt)

        if end_dt:
            query = query.filter(DemoSession.created_at < end_dt)

        if search:
            search_term = f"%{search.strip()}%"
            query = query.outerjoin(
                user_name_subquery,
                user_name_subquery.c.email_key == normalized_email,
            ).filter(or_(
                DemoSession.email.ilike(search_term),
                user_name_subquery.c.first_name.ilike(search_term),
                user_name_subquery.c.last_name.ilike(search_term),
                func.concat(
                    func.coalesce(user_name_subquery.c.first_name, ''),
                    ' ',
                    func.coalesce(user_name_subquery.c.last_name, '')
                ).ilike(search_term),
            ))

        query = query.group_by(normalized_email)
        total_count = query.count()

        rows = query.order_by(desc(func.max(DemoSession.created_at))).limit(limit).offset(offset).all()
        email_keys = [row.email_key for row in rows if row.email_key]

        users_by_email = {}
        if email_keys:
            users = session.query(User).filter(func.lower(User.email).in_(email_keys)).all()
            users_by_email = {user.email.lower(): user for user in users}

        latest_sessions_by_email = {}
        if email_keys:
            latest_sessions_query = session.query(DemoSession).filter(
                func.lower(DemoSession.email).in_(email_keys)
            )
            if start_dt:
                latest_sessions_query = latest_sessions_query.filter(DemoSession.created_at >= start_dt)
            if end_dt:
                latest_sessions_query = latest_sessions_query.filter(DemoSession.created_at < end_dt)

            latest_sessions = latest_sessions_query.order_by(desc(DemoSession.created_at)).all()
            for demo_session in latest_sessions:
                email_key = demo_session.email.strip().lower()
                if email_key not in latest_sessions_by_email:
                    latest_sessions_by_email[email_key] = demo_session

        demo_users = []
        for row in rows:
            user = users_by_email.get(row.email_key)
            latest_session = latest_sessions_by_email.get(row.email_key)
            full_name = ''
            if user:
                full_name = ' '.join([part for part in [user.first_name, user.last_name] if part]).strip()

            demo_users.append({
                'email': row.email,
                'full_name': full_name or 'N/A',
                'demo_count': max(int(row.taken_count or 0), int(row.max_demo_counter or 0)),
                'session_count': int(row.session_count or 0),
                'is_registered': bool(row.is_registered or (user is not None)),
                'is_checked': bool(row.is_checked),
                'latest_status': latest_session.status if latest_session else None,
                'first_demo_at': row.first_demo_at.isoformat() if row.first_demo_at else None,
                'last_demo_at': row.last_demo_at.isoformat() if row.last_demo_at else None,
                'demo_unlimited': bool(latest_session.demo_unlimited) if latest_session else False,
            })

        return demo_users, total_count
    except Exception as e:
        logger.error(f"Error getting demo users: {str(e)}")
        return [], 0
    finally:
        session.close()


def get_unchecked_demo_users_count():
    """Count unique demo user emails that still need admin review."""
    session = SessionLocal()
    try:
        normalized_email = func.lower(func.trim(DemoSession.email))
        return session.query(normalized_email).filter(
            DemoSession.email.isnot(None),
            func.trim(DemoSession.email) != '',
            DemoSession.is_demo.is_(True),
            DemoSession.is_checked.is_(False),
        ).group_by(normalized_email).count()
    except Exception as e:
        logger.error(f"Error getting unchecked demo users count: {str(e)}")
        return 0
    finally:
        session.close()


def mark_demo_user_checked(email=None, mark_all=False, search=None, start_date=None, end_date=None):
    """Mark one demo user email, or all currently filtered demo users, as checked."""
    session = SessionLocal()
    try:
        query = session.query(DemoSession).filter(
            DemoSession.email.isnot(None),
            func.trim(DemoSession.email) != '',
            DemoSession.is_demo.is_(True),
            DemoSession.is_checked.is_(False),
        )

        if mark_all:
            start_dt = datetime.fromisoformat(start_date) if start_date else None
            end_dt = (datetime.fromisoformat(end_date) + timedelta(days=1)) if end_date else None

            if start_dt:
                query = query.filter(DemoSession.created_at >= start_dt)
            if end_dt:
                query = query.filter(DemoSession.created_at < end_dt)
            if search:
                search_term = f"%{search.strip()}%"
                matching_user_emails = session.query(func.lower(User.email)).filter(or_(
                    User.email.ilike(search_term),
                    User.first_name.ilike(search_term),
                    User.last_name.ilike(search_term),
                    func.concat(
                        func.coalesce(User.first_name, ''),
                        ' ',
                        func.coalesce(User.last_name, '')
                    ).ilike(search_term),
                ))
                query = query.filter(or_(
                    DemoSession.email.ilike(search_term),
                    func.lower(DemoSession.email).in_(matching_user_emails),
                ))
        else:
            email_key = (email or '').strip().lower()
            if not email_key:
                return False, "Email is required"
            query = query.filter(func.lower(func.trim(DemoSession.email)) == email_key)

        updated = query.update({DemoSession.is_checked: True}, synchronize_session=False)
        session.commit()
        return True, int(updated or 0)
    except ValueError:
        session.rollback()
        return False, "Invalid date filter"
    except Exception as e:
        session.rollback()
        logger.error(f"Error marking demo user checked: {str(e)}")
        return False, str(e)
    finally:
        session.close()


def toggle_demo_unlimited_flag(email: str, is_unlimited: bool) -> Tuple[bool, Optional[str]]:
    """Toggle the demo_unlimited flag for the latest demo session of a given email."""
    session = SessionLocal()
    try:
        from sqlalchemy import func
        email = email.strip().lower()
        
        # Find the latest demo session for this email
        latest_session = session.query(DemoSession).filter(
            func.lower(DemoSession.email) == email
        ).order_by(desc(DemoSession.created_at)).first()
        
        if not latest_session:
            return False, "No demo sessions found for this email"
            
        latest_session.demo_unlimited = is_unlimited
        session.commit()
        return True, None
    except Exception as e:
        session.rollback()
        logger.error(f"Failed to toggle demo unlimited: {e}")
        return False, str(e)
    finally:
        session.close()

def get_users_grouped_by_organization(search=None, role_filter=None, status_filter=None, current_user_id=None):
    """
    Get all users grouped by organization
    
    Args:
        search: Search term for email, first_name, or last_name
        role_filter: Filter by role ID
        status_filter: Filter by status (active/inactive)
        current_user_id: Current user ID (for organization filtering)
    
    Returns:
        list: List of organizations with their users
        [
            {
                'organization_id': uuid,
                'organization_name': str,
                'user_count': int,
                'users': [user_dict, ...]
            },
            ...
        ]
    """
    session = SessionLocal()
    try:
        from sqlalchemy import or_
        from utils.rbac import is_super_admin
        from utils.user_service import get_user_by_id

        # Start building the query
        query = session.query(
            User.id,
            User.email,
            User.first_name,
            User.last_name,
            User.phone,
            User.status,
            User.role_id,
            Role.name.label('role_name'),
            Role.slug.label('role_slug'),
            User.organization_id,
            Organization.name.label('organization_name'),
            User.created_at,
            User.updated_at,
            func.coalesce(CreditWallet.total_credits, 0).label('total_credits'),
            func.coalesce(CreditWallet.used_credits, 0).label('used_credits')
        ).outerjoin(Role, User.role_id == Role.id) \
         .outerjoin(Organization, User.organization_id == Organization.id) \
         .outerjoin(CreditWallet, User.id == CreditWallet.client_id)

        # Apply search filter
        if search:
            search = search.strip()
            search_term = f"%{search}%"
            query = query.filter(or_(
                User.email.ilike(search_term),
                User.first_name.ilike(search_term),
                User.last_name.ilike(search_term),
                Organization.name.ilike(search_term)
            ))

        # Apply role filter
        if role_filter:
            if isinstance(role_filter, str):
                role_filter = uuid.UUID(role_filter)
            query = query.filter(User.role_id == role_filter)

        # Apply status filter
        if status_filter:
            query = query.filter(User.status == status_filter)

        # Apply organization filtering for non-super admins
        if current_user_id:
            if not is_super_admin(current_user_id):
                current_user = get_user_by_id(current_user_id)
                if current_user and current_user.get('organization_id'):
                    query = query.filter(User.organization_id == uuid.UUID(current_user['organization_id']))

        # Execute query
        users_rows = query.order_by(Organization.name.asc(), User.created_at.desc()).all()
        
        if not users_rows:
            return []
        
        # Convert rows (named tuples) to dicts for downstream logic
        users = []
        for row in users_rows:
            users.append(row._asdict())

        grouped = {}
        for user in users:
            org_id = user.get('organization_id')
            org_name = user.get('organization_name') or 'No Organization'
            
            # Stringify UUIDs for JSON consistency
            if org_id: org_id = str(org_id)
            
            if org_id not in grouped:
                grouped[org_id] = {
                    'organization_id': org_id,
                    'organization_name': org_name,
                    'user_count': 0,
                    'total_credits': 0,
                    'used_credits': 0,
                    'remaining_credits': 0,
                    'users': []
                }
            
            # Stringify other UUIDs in user dict
            user['id'] = str(user['id'])
            if user.get('role_id'): user['role_id'] = str(user['role_id'])
            if user.get('organization_id'): user['organization_id'] = str(user['organization_id'])
            
            # Convert datetimes to isoformat
            if user.get('created_at'): user['created_at'] = user['created_at'].isoformat()
            if user.get('updated_at'): user['updated_at'] = user['updated_at'].isoformat()
            
            grouped[org_id]['users'].append(user)
            grouped[org_id]['user_count'] += 1
            grouped[org_id]['total_credits'] += user.get('total_credits', 0)
            grouped[org_id]['used_credits'] += user.get('used_credits', 0)
            grouped[org_id]['remaining_credits'] += (user.get('total_credits', 0) - user.get('used_credits', 0))
        
        result = list(grouped.values())
        result.sort(key=lambda x: x['organization_name'] or '')
        
        return result
        
    except Exception as e:
        logger.error(f"Error getting users grouped by organization: {str(e)}")
        import traceback
        logger.error(traceback.format_exc())
        return []
    finally:
        session.close()



# ===== Document Management =====

def get_all_documents(limit=100, offset=0, search=None, user_filter=None, organization_filter=None, status_filter=None, current_user_id=None):

    """
    Get paginated list of all documents with optional filters
    """
    session = SessionLocal()
    try:
        query = session.query(Document)
        
        if search:
            search = search.strip()
            search_term = f"%{search}%"
            # Join with User and Organization for searching across uploader details
            SearchUser = aliased(User)
            SearchOrg = aliased(Organization)
            query = query.outerjoin(SearchUser, Document.uploaded_by == SearchUser.id)\
                         .outerjoin(SearchOrg, SearchUser.organization_id == SearchOrg.id)
            
            query = query.filter(
                or_(
                    Document.document_name.ilike(search_term),
                    Document.uoc_code.ilike(search_term),
                    Document.unit_title.ilike(search_term),
                    SearchOrg.name.ilike(search_term),
                    func.concat(SearchUser.first_name, ' ', SearchUser.last_name).ilike(search_term),
                    SearchUser.first_name.ilike(search_term),
                    SearchUser.last_name.ilike(search_term),
                    SearchUser.email.ilike(search_term)
                )
            )
            
        if user_filter:
            query = query.filter(Document.uploaded_by == user_filter)
            
        if organization_filter:
            OrgFilterUser = aliased(User)
            query = query.join(OrgFilterUser, Document.uploaded_by == OrgFilterUser.id).filter(OrgFilterUser.organization_id == organization_filter)

        if status_filter:
            query = query.filter(Document.status == status_filter)

        if current_user_id:
            from utils.rbac import is_super_admin
            if not is_super_admin(current_user_id):
                user = session.query(User).filter(User.id == current_user_id).first()
                if user and user.organization_id:
                    CurrentOrgFilterUser = aliased(User)
                    query = query.join(CurrentOrgFilterUser, Document.uploaded_by == CurrentOrgFilterUser.id).filter(CurrentOrgFilterUser.organization_id == user.organization_id)
            
        total_count = query.count()
        
        # Join with User to get uploader info and organization
        documents_query = query.outerjoin(User, Document.uploaded_by == User.id)\
            .outerjoin(Organization, User.organization_id == Organization.id)\
            .outerjoin(DocumentVersion, Document.id == DocumentVersion.document_id)\
            .with_entities(Document, DocumentVersion.report_version, Organization.name.label('org_name'))\
            .order_by(desc(Document.uploaded_at))\
            .limit(limit).offset(offset)
            
        results = documents_query.all()
            
        docs_list = []
        for doc, report_version, org_name in results:
            d_dict = _to_dict(doc)
            d_dict['version'] = report_version or 1
            # Add uploader info
            if doc.uploader:
                d_dict['uploaded_by_email'] = doc.uploader.email
                d_dict['uploaded_by_name'] = f"{doc.uploader.first_name or ''} {doc.uploader.last_name or ''}".strip()
                d_dict['organization_id'] = str(doc.uploader.organization_id) if doc.uploader.organization_id else None
                d_dict['organization_name'] = org_name
            else:
                 d_dict['uploaded_by_email'] = None
                 d_dict['uploaded_by_name'] = None
                 d_dict['organization_id'] = None
                 d_dict['organization_name'] = None
            
            # Stringify UUIDs
            d_dict['id'] = str(d_dict['id'])
            if d_dict['uploaded_by']: d_dict['uploaded_by'] = str(d_dict['uploaded_by'])
            if d_dict.get('branding_profile_id'): d_dict['branding_profile_id'] = str(d_dict['branding_profile_id'])
            
            docs_list.append(d_dict)
            
        return docs_list, total_count
        
    except Exception as e:
        logger.error(f"Error getting documents: {str(e)}")
        return [], 0
    finally:
        session.close()


def delete_document_admin(document_id, current_admin_id=None, ip_address=None, user_agent=None):
    """
    Delete document and related data (admin function)
    """
    try:
        session = SessionLocal()
        doc = session.query(Document).filter(Document.id == uuid.UUID(document_id) if isinstance(document_id, str) else document_id).first()
        doc_name = doc.document_name if doc else "Unknown"
        session.close()
 
        try:
            refund_document_credit(document_id)
        except Exception as refund_error:
            logger.error(f"Credit refund failed for document {document_id}: {refund_error}")

        log_audit(
            current_admin_id,
            'DOCUMENT_DELETE',
            f"Admin deleted document: {doc_name}",
            ip_address=ip_address,
            user_agent=user_agent,
            metadata={'document_id': str(document_id)}
        )

        delete_document_cascade(document_id)
        logger.info(f"Admin deleted document: {document_id}")
        return True, ""
        
    except Exception as e:
        logger.error(f"Error deleting document (admin): {str(e)}")
        return False, f"Error deleting document: {str(e)}"


# ===== Credit Management =====

def get_all_credit_wallets(limit=100, offset=0, current_user_id=None):
    """
    Get all credit wallets with user info
    """
    session = SessionLocal()
    try:
        query = session.query(CreditWallet)
        
        if current_user_id:
            from utils.rbac import is_super_admin
            if not is_super_admin(current_user_id):
                user = session.query(User).filter(User.id == current_user_id).first()
                if user and user.organization_id:
                    WalletOrgFilterUser = aliased(User)
                    query = query.join(WalletOrgFilterUser, CreditWallet.client_id == WalletOrgFilterUser.id).filter(WalletOrgFilterUser.organization_id == user.organization_id)

        total_count = query.count()
        
        wallets = query.outerjoin(User, CreditWallet.client_id == User.id)\
            .order_by(desc(CreditWallet.created_at))\
            .limit(limit).offset(offset).all()
            
        wallets_list = []
        for w in wallets:
            w_dict = _to_dict(w)
            if w.user:
                w_dict['user_email'] = w.user.email
                w_dict['user_name'] = f"{w.user.first_name or ''} {w.user.last_name or ''}".strip()
            else:
                w_dict['user_email'] = None
                w_dict['user_name'] = None
            
            w_dict['id'] = str(w_dict['id'])
            w_dict['client_id'] = str(w_dict['client_id'])
            wallets_list.append(w_dict)
            
        return wallets_list, total_count
        
    except Exception as e:
        logger.error(f"Error getting credit wallets: {str(e)}")
        return [], 0
    finally:
        session.close()


def add_credits_to_user(user_id, credits, reason="Admin credit addition", current_admin_id=None, ip_address=None, user_agent=None):
    """
    Add credits to user wallet using the central credit service.
    """
    try:
        success = add_credits(
            client_id=str(user_id),
            amount=int(credits),
            reason=reason
        )
        
        if success:
            log_audit(
                current_admin_id,
                'CREDIT_ADD',
                f"Admin added {credits} credits to user {user_id}",
                ip_address=ip_address,
                user_agent=user_agent,
                metadata={'target_user_id': str(user_id), 'amount': credits, 'reason': reason}
            )
            logger.info(f"Admin added {credits} credits to user {user_id}")
            return True, ""
        else:
            return False, "Failed to add credits via service"
            
    except Exception as e:
        logger.error(f"Error adding credits (admin): {str(e)}")
        return False, f"Error adding credits: {str(e)}"


def add_credits_to_user_by_email(email, credits, reason="Admin credit addition", current_admin_id=None, ip_address=None, user_agent=None):
    """
    Resolve a user by email and add credits to their wallet.
    Organization admins are limited to users in their own organization.
    """
    session = SessionLocal()
    try:
        email = (email or "").strip().lower()
        if not validate_email(email):
            return False, None, "Invalid email format"

        try:
            credits = int(credits)
        except (TypeError, ValueError):
            return False, None, "Credits must be a valid number"

        if credits <= 0:
            return False, None, "Credits must be greater than zero"

        user = session.query(User).filter(func.lower(User.email) == email).first()
        if not user:
            return False, None, "User not found for this email"

        if current_admin_id and not is_super_admin(current_admin_id):
            admin_user = session.query(User).filter(User.id == current_admin_id).first()
            if admin_user and admin_user.organization_id and user.organization_id != admin_user.organization_id:
                return False, None, "You can only add credits to users in your organization"

        target_user_id = str(user.id)
        target_email = user.email
    except Exception as e:
        logger.error(f"Error resolving user for credit addition: {str(e)}")
        return False, None, f"Error resolving user: {str(e)}"
    finally:
        session.close()

    success, error = add_credits_to_user(
        target_user_id,
        credits,
        reason=reason,
        current_admin_id=current_admin_id,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    if not success:
        return False, None, error

    from modules.credit_system.service import get_wallet
    wallet = get_wallet(target_user_id)
    if wallet:
        for key in ("id", "client_id"):
            if wallet.get(key):
                wallet[key] = str(wallet[key])
        for key in ("created_at", "updated_at", "expires_at", "next_credit_reset_date"):
            if wallet.get(key) and hasattr(wallet[key], "isoformat"):
                wallet[key] = wallet[key].isoformat()

    return True, {
        "user": {
            "id": target_user_id,
            "email": target_email,
        },
        "credits_added": credits,
        "wallet": wallet,
    }, ""


def get_credit_ledger(user_id=None, limit=100, offset=0, current_user_id=None):
    """
    Get credit ledger entries
    """
    session = SessionLocal()
    try:
        query = session.query(CreditLedger)
        
        if user_id:
            if isinstance(user_id, str):
                user_id = uuid.UUID(user_id)
            query = query.filter(CreditLedger.client_id == user_id)
            
        if current_user_id:
            from utils.rbac import is_super_admin
            if not is_super_admin(current_user_id):
                user = session.query(User).filter(User.id == current_user_id).first()
                if user and user.organization_id:
                    LedgerOrgFilterUser = aliased(User)
                    query = query.join(LedgerOrgFilterUser, CreditLedger.client_id == LedgerOrgFilterUser.id).filter(LedgerOrgFilterUser.organization_id == user.organization_id)

        total_count = query.count()
        
        ledger_entries = query.outerjoin(User, CreditLedger.client_id == User.id)\
            .order_by(desc(CreditLedger.created_at))\
            .limit(limit).offset(offset).all()
            
        ledger_list = []
        for l in ledger_entries:
            l_dict = _to_dict(l)
            if l.user:
                l_dict['user_email'] = l.user.email
                l_dict['user_name'] = f"{l.user.first_name or ''} {l.user.last_name or ''}".strip()
            
            l_dict['id'] = str(l_dict['id'])
            l_dict['client_id'] = str(l_dict['client_id'])
            if l_dict.get('reference_id'): l_dict['reference_id'] = str(l_dict['reference_id'])
            
            ledger_list.append(l_dict)
            
        return ledger_list, total_count
        
    except Exception as e:
        logger.error(f"Error getting credit ledger: {str(e)}")
        return [], 0
    finally:
        session.close()


# ===== Agent Monitoring =====

def get_agent_executions(limit=100, offset=0, agent_filter=None, status_filter=None, current_user_id=None):
    """
    Get agent execution logs
    """
    session = SessionLocal()
    try:
        query = session.query(AgentExecution)
        
        if agent_filter:
            query = query.filter(AgentExecution.agent_key == agent_filter)
            
        if status_filter:
            query = query.filter(AgentExecution.status == status_filter)
            
        if current_user_id:
            from utils.rbac import is_super_admin
            if not is_super_admin(current_user_id):
                user = session.query(User).filter(User.id == current_user_id).first()
                if user and user.organization_id:
                    # Explicit alias chains to avoid duplicate table name errors
                    F_PR = aliased(ProcessingRun)
                    F_Doc = aliased(Document)
                    F_User = aliased(User)
                    query = query.join(F_PR, AgentExecution.processing_run_id == F_PR.id)\
                                 .join(F_Doc, F_PR.document_id == F_Doc.id)\
                                 .join(F_User, F_Doc.uploaded_by == F_User.id)\
                                 .filter(F_User.organization_id == user.organization_id)

        total_count = query.count()
        
        # Check explicit joins. AgentExec -> ProcessingRun -> Document
        executions = query.outerjoin(ProcessingRun, AgentExecution.processing_run_id == ProcessingRun.id)\
            .outerjoin(Document, ProcessingRun.document_id == Document.id)\
            .order_by(desc(AgentExecution.created_at))\
            .limit(limit).offset(offset).all()
            
        exec_list = []
        for ex in executions:
            e_dict = _to_dict(ex)
            
            # Enrich with document info via relationships
            if ex.processing_run and ex.processing_run.document:
                e_dict['document_id'] = str(ex.processing_run.document_id)
                e_dict['document_name'] = ex.processing_run.document.document_name
                e_dict['uoc_code'] = ex.processing_run.document.uoc_code
            else:
                e_dict['document_id'] = None
                e_dict['document_name'] = None
                e_dict['uoc_code'] = None
                
            e_dict['id'] = str(e_dict['id'])
            e_dict['processing_run_id'] = str(e_dict['processing_run_id'])
            
            exec_list.append(e_dict)
            
        return exec_list, total_count
        
    except Exception as e:
        logger.error(f"Error getting agent executions: {str(e)}")
        return [], 0
    finally:
        session.close()


def get_agent_statistics():
    """
    Get agent performance statistics
    """
    session = SessionLocal()
    try:
        # SELECT agent_key, count(*), sum(case when status='completed'...) ... GROUP BY agent_key
        stats = session.query(
            AgentExecution.agent_key,
            func.count(AgentExecution.id).label('total_executions'),
            func.sum(case((AgentExecution.status == 'completed', 1), else_=0)).label('successful'),
            func.sum(case((AgentExecution.status == 'failed', 1), else_=0)).label('failed'),
            func.avg(func.extract('EPOCH', AgentExecution.completed_at - AgentExecution.started_at)).label('avg_duration_seconds')
        ).filter(
            AgentExecution.started_at.isnot(None),
            AgentExecution.completed_at.isnot(None)
        ).group_by(AgentExecution.agent_key).order_by(AgentExecution.agent_key).all()
        
        result = []
        for s in stats:
            result.append({
                'agent_key': s.agent_key,
                'total_executions': s.total_executions,
                'successful': int(s.successful or 0),
                'failed': int(s.failed or 0),
                'avg_duration_seconds': float(s.avg_duration_seconds) if s.avg_duration_seconds else 0
            })
            
        return result
        
    except Exception as e:
        logger.error(f"Error getting agent statistics: {str(e)}")
        return []
    finally:
        session.close()


# ===== Analytics =====

def get_dashboard_stats(current_user_id=None):
    """
    Get dashboard overview statistics
    """
    session = SessionLocal()
    try:
        stats = {}
        from utils.rbac import is_super_admin
        
        user_query = session.query(User)
        doc_query = session.query(Document)
        wallet_query = session.query(CreditWallet)
        exec_query = session.query(AgentExecution)
        
        if current_user_id and not is_super_admin(current_user_id):
            user = session.query(User).filter(User.id == current_user_id).first()
            if user and user.organization_id:
                user_query = user_query.filter(User.organization_id == user.organization_id)
                # Use aliases for complex filter joins in dashboard stats
                D_User = aliased(User)
                doc_query = doc_query.join(D_User, Document.uploaded_by == D_User.id).filter(D_User.organization_id == user.organization_id)
                
                W_User = aliased(User)
                wallet_query = wallet_query.join(W_User, CreditWallet.client_id == W_User.id).filter(W_User.organization_id == user.organization_id)
                
                E_PR = aliased(ProcessingRun)
                E_Doc = aliased(Document)
                E_User = aliased(User)
                exec_query = exec_query.join(E_PR, AgentExecution.processing_run_id == E_PR.id)\
                                       .join(E_Doc, E_PR.document_id == E_Doc.id)\
                                       .join(E_User, E_Doc.uploaded_by == E_User.id)\
                                       .filter(E_User.organization_id == user.organization_id)
                stats['total_organizations'] = 1
            else:
                stats['total_organizations'] = 0
        else:
            from database.models import Organization
            stats['total_organizations'] = session.query(Organization).count()

        stats['total_users'] = user_query.count()
        # Real active users: Unique user IDs from audit logs in the last 30 days
        from datetime import datetime, timedelta
        from database.models import SystemAuditLog
        active_date_limit = datetime.utcnow() - timedelta(days=30)
        
        # We need to filter audit logs by organization if the current user is restricted
        active_users_query = session.query(func.count(SystemAuditLog.user_id.distinct()))\
                                   .filter(SystemAuditLog.created_at >= active_date_limit)\
                                   .filter(SystemAuditLog.user_id != None)
        
        if current_user_id and not is_super_admin(current_user_id):
            user = session.query(User).filter(User.id == current_user_id).first()
            if user and user.organization_id:
                # Join with User to filter by organization_id
                active_users_query = active_users_query.join(User, SystemAuditLog.user_id == User.id)\
                                                      .filter(User.organization_id == user.organization_id)
        
        stats['active_users'] = active_users_query.scalar()
        stats['total_documents'] = doc_query.count()
        
        credit_sum = wallet_query.with_entities(func.sum(CreditWallet.total_credits)).scalar()
        stats['total_credits'] = float(credit_sum) if credit_sum else 0
        
        stats['total_executions'] = exec_query.count()
        stats['successful_executions'] = exec_query.filter(AgentExecution.status == 'completed').count()
        
        return stats
        
    except Exception as e:
        logger.error(f"Error getting dashboard stats: {str(e)}")
        return {}
    finally:
        session.close()


def get_recent_activity(limit=10, current_user_id=None):
    """
    Get recent system activity from multiple sources
    """
    session = SessionLocal()
    try:
        activities = []
        from utils.rbac import is_super_admin
        
        org_id = None
        if current_user_id and not is_super_admin(current_user_id):
            user = session.query(User).filter(User.id == current_user_id).first()
            if user:
                org_id = user.organization_id

        # 1. Document Uploads
        try:
            doc_query = session.query(Document).outerjoin(User, Document.uploaded_by == User.id)\
                .filter(Document.uploaded_at.isnot(None))
            
            if org_id:
                doc_query = doc_query.filter(User.organization_id == org_id)
                
            docs = doc_query.order_by(desc(Document.uploaded_at)).limit(limit).all()
                
            for d in docs:
                activities.append({
                    'activity_type': 'document_upload',
                    'description': f'📄 Uploaded document: {d.document_name}',
                    'user_email': d.uploader.email if d.uploader else None,
                    'user_name': f"{d.uploader.first_name or ''} {d.uploader.last_name or ''}".strip() if d.uploader else None,
                    'timestamp': d.uploaded_at,
                    'severity': 'info'
                })
        except Exception as e:
            logger.warning(f"Error fetching document activities: {str(e)}")

        # 2. User Registrations
        try:
            user_query = session.query(User).filter(User.created_at.isnot(None))
            if org_id:
                user_query = user_query.filter(User.organization_id == org_id)
                
            users = user_query.order_by(desc(User.created_at)).limit(limit).all()
                
            for u in users:
                activities.append({
                    'activity_type': 'user_registration',
                    'description': f'👤 New user registered: {u.email}',
                    'user_email': u.email,
                    'user_name': f"{u.first_name or ''} {u.last_name or ''}".strip(),
                    'timestamp': u.created_at,
                    'severity': 'success'
                })
        except Exception as e:
            logger.warning(f"Error fetching user activities: {str(e)}")

        # 3. Credit Activities
        try:
            credit_query = session.query(CreditLedger).outerjoin(User, CreditLedger.client_id == User.id)\
                .filter(CreditLedger.created_at.isnot(None))
            
            if org_id:
                credit_query = credit_query.filter(User.organization_id == org_id)
                
            credits = credit_query.order_by(desc(CreditLedger.created_at)).limit(limit).all()
                
            for c in credits:
                is_credit = c.entry_type and c.entry_type.upper() == 'CREDIT'
                activities.append({
                    'activity_type': 'credit_addition' if is_credit else 'credit_deduction',
                    'description': f"💰 Credits added: +{c.amount} credits" if is_credit else f"💳 Credits used: -{c.amount} credits",
                    'user_email': c.user.email if c.user else None,
                    'user_name': f"{c.user.first_name or ''} {c.user.last_name or ''}".strip() if c.user else None,
                    'timestamp': c.created_at,
                    'severity': 'success' if is_credit else 'primary'
                })
        except Exception as e:
            logger.warning(f"Error fetching credit activities: {str(e)}")

        # 4. Agent Executions
        try:
            agent_query = session.query(AgentExecution).outerjoin(ProcessingRun)\
                .outerjoin(Document, ProcessingRun.document_id == Document.id)\
                .outerjoin(User, Document.uploaded_by == User.id)\
                .filter(AgentExecution.completed_at.isnot(None))
            
            if org_id:
                agent_query = agent_query.filter(User.organization_id == org_id)
                
            agents = agent_query.order_by(desc(AgentExecution.completed_at)).limit(limit).all()
                
            for a in agents:
                is_success = a.status == 'completed'
                user = None
                if a.processing_run and a.processing_run.document and a.processing_run.document.uploader:
                    user = a.processing_run.document.uploader
                
                activities.append({
                    'activity_type': 'agent_execution' if is_success else 'agent_failure',
                    'description': f"{'✅' if is_success else '❌'} Agent {'completed' if is_success else 'failed'}: {a.agent_key}",
                    'user_email': user.email if user else None,
                    'user_name': f"{user.first_name or ''} {user.last_name or ''}".strip() if user else None,
                    'timestamp': a.completed_at,
                    'severity': 'success' if is_success else 'error'
                })
        except Exception as e:
            logger.warning(f"Error fetching agent activities: {str(e)}")
            
        # Normalize dates and sort
        valid_activities = []
        for a in activities:
            ts = a.get('timestamp')
            if ts:
                if hasattr(ts, 'tzinfo') and ts.tzinfo is not None:
                    a['timestamp'] = ts.replace(tzinfo=None)
                valid_activities.append(a)
        
        valid_activities.sort(key=lambda x: x['timestamp'], reverse=True)
        return valid_activities[:limit]
        
    except Exception as e:
        logger.error(f"Error getting recent activity: {str(e)}")
        return []
    finally:
        session.close()

# ===== Organization Management =====

def get_all_organizations():
    """
    Get all organizations for filter dropdowns
    
    Returns:
        list: List of organization dicts
    """
    from database.models import Organization
    session = SessionLocal()
    try:
        orgs = session.query(Organization).order_by(Organization.name.asc()).all()
        return [{"id": str(o.id), "name": o.name} for o in orgs]
    except Exception as e:
        logger.error(f"Error getting organizations: {str(e)}")
        return []
    finally:
        session.close()


def update_package_price(stripe_product_id: str, new_price_cents: int, current_admin_id=None, ip_address=None, user_agent=None) -> Tuple[bool, Optional[str]]:
    """
    Orchestrates updating a credit package's price in Stripe and WooCommerce simultaneously.
    """
    from database.models import StripeProduct
    from modules.payments.stripe_service import update_stripe_product_price
    from modules.payments.woocommerce_service import sync_woocommerce_product_price
    from modules.payments.stripe_sync import sync_stripe_products
    from modules.admin.audit_service import log_audit

    session = SessionLocal()
    try:
        # Find product locally to get its name
        local_product = session.query(StripeProduct).filter(
            StripeProduct.stripe_product_id == stripe_product_id
        ).first()
        if not local_product:
            return False, "Product not found in local database"
        
        product_name = local_product.name
        old_price_cents = 0
        default_price_row = [pr for pr in local_product.prices if pr.is_default and pr.is_active]
        if default_price_row:
            old_price_cents = default_price_row[0].unit_amount

        # 1. Update on Stripe
        stripe_success, new_price_id, stripe_err = update_stripe_product_price(stripe_product_id, new_price_cents)
        if not stripe_success:
            return False, f"Stripe price update failed: {stripe_err}"

        # 2. Sync to WooCommerce
        woo_res = sync_woocommerce_product_price(stripe_product_id, product_name, new_price_cents)
        if not woo_res.get("success"):
            logger.warning(f"WooCommerce product sync failed for {stripe_product_id}: {woo_res.get('error')}")
            return False, f"Stripe updated, but WooCommerce sync failed: {woo_res.get('error')}"

        woo_msg = f" (WooCommerce synced: {woo_res.get('action')})"

        # 3. Sync local DB to reflect the new price object from Stripe
        sync_stats = sync_stripe_products()
        if sync_stats.get("errors"):
            logger.warning(f"Local Stripe product sync warning after update: {sync_stats.get('errors')}")

        # 4. Log audit event
        log_audit(
            current_admin_id,
            "PRICING_UPDATE",
            f"Admin updated product '{product_name}' price from ${old_price_cents/100:.2f} to ${new_price_cents/100:.2f}{woo_msg}",
            ip_address=ip_address,
            user_agent=user_agent,
            metadata={
                "stripe_product_id": stripe_product_id,
                "product_name": product_name,
                "old_price_cents": old_price_cents,
                "new_price_cents": new_price_cents,
                "stripe_price_id": new_price_id,
                "woocommerce_sync": woo_res
            }
        )

        return True, None
    except Exception as e:
        logger.exception(f"Error in update_package_price: {e}")
        return False, str(e)
    finally:
        session.close()

