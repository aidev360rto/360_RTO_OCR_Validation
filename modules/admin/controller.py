"""
Admin Dashboard Controller
Blueprint for all admin routes and API endpoints
"""
import logging
from flask import Blueprint, render_template, request, jsonify
from modules.admin import admin_service
from utils.rbac import admin_required, is_super_admin
from utils.user_service import get_current_user_id, get_user_by_id
from utils.limiter import limiter
from modules.payments.invoice_service import (
    complete_invoice_order_from_admin,
    get_invoice_pricing_config,
    update_invoice_pricing_config,
)

logger = logging.getLogger(__name__)

# Create Blueprint
admin_bp = Blueprint('admin', __name__, url_prefix='/admin')


# ========== ADMIN PAGE ROUTES ==========

@admin_bp.route('/')
@admin_bp.route('/dashboard')
@admin_required
def admin_dashboard():
    """Admin dashboard home page"""
    user_id = get_current_user_id()
    user = get_user_by_id(user_id) if user_id else None
    return render_template('admin_dashboard.html', user=user)


@admin_bp.route('/users')
@admin_required
def admin_users_page():
    """Admin users management page"""
    user_id = get_current_user_id()
    user = get_user_by_id(user_id) if user_id else None
    
    if user:
        from utils.rbac import get_user_role
        user['role_slug'] = get_user_role(user_id)
        
    return render_template('admin_users.html', user=user)


@admin_bp.route('/demo-users')
@admin_required
def admin_demo_users_page():
    """Admin demo users listing page"""
    user_id = get_current_user_id()
    user = get_user_by_id(user_id) if user_id else None

    if user:
        from utils.rbac import get_user_role
        user['role_slug'] = get_user_role(user_id)

    return render_template('admin_demo_users.html', user=user)


@admin_bp.route('/users/profile/<user_id>')
@admin_required
def admin_user_profile_page(user_id):
    """Admin user profile and document listing page"""
    current_admin_id = get_current_user_id()
    admin_user = get_user_by_id(current_admin_id) if current_admin_id else None
    
    target_user = admin_service.get_user_by_id_with_details(user_id)
    if not target_user:
        return render_template('page-404.html'), 404
        
    if admin_user:
        from utils.rbac import get_user_role
        admin_user['role_slug'] = get_user_role(current_admin_id)
        
    return render_template('admin_user_profile.html', user=admin_user, target_user=target_user)


@admin_bp.route('/documents')
@admin_required
def admin_documents_page():
    """Admin documents management page"""
    return render_template('admin_documents.html')


@admin_bp.route('/credits')
@admin_required
def admin_credits_page():
    """Admin credits management page"""
    user_id = get_current_user_id()
    user = get_user_by_id(user_id) if user_id else None
    return render_template('admin_add_credits.html', user=user)


@admin_bp.route('/add-credits')
@admin_required
def admin_add_credits_page():
    """Admin page to add credits by email address"""
    user_id = get_current_user_id()
    user = get_user_by_id(user_id) if user_id else None
    return render_template('admin_add_credits.html', user=user)


@admin_bp.route('/agents')
@admin_required
def admin_agents_page():
    """Admin agents monitoring page"""
    return render_template('admin_agents.html')


@admin_bp.route('/settings')
@admin_required
def admin_settings_page():
    """Admin settings page"""
    return render_template('admin_settings.html')


@admin_bp.route('/analytics')
@admin_required
def admin_analytics_page():
    """Admin analytics page"""
    return render_template('admin_analytics.html')


@admin_bp.route('/audit-logs')
@admin_required
def admin_audit_logs_page():
    """Admin audit logs page"""
    user_id = get_current_user_id()
    user = get_user_by_id(user_id) if user_id else None
    return render_template('admin_audit_logs.html', user=user)


@admin_bp.route('/invoice-payment/orders')
@admin_required
def admin_invoice_orders_page():
    """Admin invoice payment orders page"""
    user_id = get_current_user_id()
    user = get_user_by_id(user_id) if user_id else None
    return render_template('admin_invoice_orders.html', user=user)


@admin_bp.route('/pricing-discounts')
@admin_required
def admin_pricing_discounts_page():
    """Admin pricing and discounts management page"""
    user_id = get_current_user_id()
    user = get_user_by_id(user_id) if user_id else None
    return render_template('admin_pricing_discounts.html', user=user)



# ========== INVOICE PAYMENT ORDER API ==========

@admin_bp.route('/api/invoice-payment/orders', methods=['GET'])
@admin_required
def api_get_invoice_orders():
    """Get admin-created custom invoice orders"""
    try:
        limit = int(request.args.get('limit', 50))
        orders = admin_service.get_invoice_orders(limit=limit)
        return jsonify({'success': True, 'orders': orders}), 200
    except Exception as e:
        logger.error(f"Error getting invoice orders: {str(e)}")
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/invoice-payment/orders', methods=['POST'])
@admin_required
def api_create_invoice_order():
    """Create a custom invoice order for a new or existing user"""
    try:
        data = request.get_json() or {}
        success, order, error = admin_service.create_invoice_order(
            data,
            current_admin_id=get_current_user_id(),
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent'),
            host_url=request.host_url,
        )

        if success:
            return jsonify({'success': True, 'order': order}), 201
        return jsonify({'error': error}), 400
    except Exception as e:
        logger.error(f"Error creating invoice order: {str(e)}")
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/invoice-payment/orders/<payment_id>/complete', methods=['POST'])
@admin_required
def api_complete_invoice_order(payment_id):
    """Admin verification: complete WooCommerce order and allocate credits."""
    try:
        order, error, status_code = complete_invoice_order_from_admin(
            payment_id=payment_id,
            admin_id=get_current_user_id(),
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent'),
        )
        if error:
            return jsonify({'error': error}), status_code
        return jsonify({'success': True, 'order': order}), status_code
    except Exception as e:
        logger.error(f"Error completing invoice order: {str(e)}")
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/invoice-payment/config', methods=['GET'])
@admin_required
def api_get_invoice_payment_config():
    """Get invoice pricing tiers and WooCommerce invoice settings."""
    return jsonify({'success': True, 'config': get_invoice_pricing_config()}), 200


@admin_bp.route('/api/invoice-payment/config', methods=['PUT'])
@admin_required
def api_update_invoice_payment_config():
    """Update invoice pricing tiers and WooCommerce invoice settings."""
    try:
        config = update_invoice_pricing_config(request.get_json() or {})
        return jsonify({'success': True, 'config': config}), 200
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        logger.error(f"Error updating invoice payment config: {str(e)}")
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/pricing/packages', methods=['GET'])
@admin_required
def api_get_pricing_packages():
    """Get active and inactive credit packages synced from Stripe."""
    try:
        from modules.payments.stripe_sync import get_all_plans
        plans = get_all_plans(include_inactive=True)
        return jsonify({'success': True, 'packages': plans}), 200
    except Exception as e:
        logger.error(f"Error getting pricing packages: {str(e)}")
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/pricing/packages/update', methods=['POST'])
@admin_required
def api_update_pricing_package():
    """Update a Stripe credit package's price and sync with WooCommerce."""
    try:
        data = request.get_json() or {}
        stripe_product_id = data.get('stripe_product_id')
        
        try:
            new_price_cents = int(data.get('price_cents'))
        except (ValueError, TypeError):
            return jsonify({'error': 'Price must be a valid integer in cents'}), 400

        if not stripe_product_id:
            return jsonify({'error': 'stripe_product_id is required'}), 400
        if new_price_cents <= 0:
            return jsonify({'error': 'Price must be greater than zero'}), 400

        success, error = admin_service.update_package_price(
            stripe_product_id=stripe_product_id,
            new_price_cents=new_price_cents,
            current_admin_id=get_current_user_id(),
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent')
        )

        if success:
            return jsonify({'success': True, 'message': 'Price updated successfully across Stripe and WooCommerce'}), 200
        return jsonify({'error': error}), 400
    except Exception as e:
        logger.error(f"Error updating pricing package: {str(e)}")
        return jsonify({'error': str(e)}), 500



# ========== USER MANAGEMENT API ==========

@admin_bp.route('/api/users', methods=['GET'])
@admin_required
def api_get_users():
    """Get all users with pagination and filters"""
    try:
        limit = int(request.args.get('limit', 100))
        offset = int(request.args.get('offset', 0))
        search = request.args.get('search')
        role_filter = request.args.get('role')
        status_filter = request.args.get('status')
        
        users, total = admin_service.get_all_users(
            limit=limit,
            offset=offset,
            search=search,
            role_filter=role_filter,
            status_filter=status_filter,
            current_user_id=get_current_user_id()
        )
        
        # Convert UUIDs to strings
        for user in users:
            if user.get('id'):
                user['id'] = str(user['id'])
            if user.get('role_id'):
                user['role_id'] = str(user['role_id'])
        
        logger.info(f"Retrieved {len(users)} users (total: {total})")
        return jsonify({
            'success': True,
            'users': users,
            'total': total
        }), 200
        
    except ValueError as e:
        logger.error(f"Invalid parameter in get users: {str(e)}")
        return jsonify({'error': 'Invalid request parameters'}), 400
    except Exception as e:
        logger.error(f"Error getting users: {str(e)}")
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/users/grouped', methods=['GET'])
@admin_required
def api_get_users_grouped():
    """Get all users grouped by organization"""
    try:
        search = request.args.get('search')
        role_filter = request.args.get('role')
        status_filter = request.args.get('status')
        
        grouped_users = admin_service.get_users_grouped_by_organization(
            search=search,
            role_filter=role_filter,
            status_filter=status_filter,
            current_user_id=get_current_user_id()
        )
        
        for org_group in grouped_users:
            if org_group.get('organization_id'):
                org_group['organization_id'] = str(org_group['organization_id'])
            
            for user in org_group.get('users', []):
                if user.get('id'):
                    user['id'] = str(user['id'])
                if user.get('role_id'):
                    user['role_id'] = str(user['role_id'])
                if user.get('organization_id'):
                    user['organization_id'] = str(user['organization_id'])
        
        logger.info(f"Retrieved users grouped by {len(grouped_users)} organizations")
        return jsonify({
            'success': True,
            'organizations': grouped_users
        }), 200
        
    except Exception as e:
        logger.error(f"Error getting grouped users: {str(e)}")
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/demo-users', methods=['GET'])
@admin_required
def api_get_demo_users():
    """Get demo users with their email, full name, and demo usage count"""
    try:
        limit = int(request.args.get('limit', 100))
        offset = int(request.args.get('offset', 0))
        search = request.args.get('search')
        start_date = request.args.get('start_date')
        end_date = request.args.get('end_date')

        demo_users, total = admin_service.get_demo_users(
            limit=limit,
            offset=offset,
            search=search,
            start_date=start_date,
            end_date=end_date
        )

        logger.info(f"Retrieved {len(demo_users)} demo users (total: {total})")
        return jsonify({
            'success': True,
            'demo_users': demo_users,
            'total': total
        }), 200

    except ValueError as e:
        logger.error(f"Invalid parameter in get demo users: {str(e)}")
        return jsonify({'error': 'Invalid request parameters'}), 400
    except Exception as e:
        logger.error(f"Error getting demo users: {str(e)}")
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/demo-users/unread-count', methods=['GET'])
@admin_required
def api_get_demo_users_unread_count():
    """Get count of demo user emails not yet opened by admin."""
    try:
        return jsonify({
            'success': True,
            'count': admin_service.get_unchecked_demo_users_count()
        }), 200
    except Exception as e:
        logger.error(f"Error getting demo users unread count: {str(e)}")
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/demo-users/mark-checked', methods=['POST'])
@admin_required
def api_mark_demo_user_checked():
    """Mark a demo user email as opened by admin."""
    try:
        data = request.get_json() or {}
        success, result = admin_service.mark_demo_user_checked(
            email=data.get('email'),
            mark_all=bool(data.get('mark_all')),
            search=data.get('search'),
            start_date=data.get('start_date'),
            end_date=data.get('end_date'),
        )
        if success:
            return jsonify({'success': True, 'updated': result}), 200
        return jsonify({'error': result}), 400
    except Exception as e:
        logger.error(f"Error marking demo user checked: {str(e)}")
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/demo-users/toggle-unlimited', methods=['POST'])
@admin_required
def api_toggle_demo_unlimited():
    """Toggle whether a demo user has unlimited demo runs."""
    try:
        data = request.get_json() or {}
        email = (data.get('email') or '').strip()
        is_unlimited = bool(data.get('is_unlimited'))
        if not email:
            return jsonify({'error': 'Email is required'}), 400
        
        success, error = admin_service.toggle_demo_unlimited_flag(email, is_unlimited)
        if success:
            return jsonify({'success': True, 'message': 'Demo unlimited setting updated successfully'}), 200
        return jsonify({'error': error}), 400
    except Exception as e:
        logger.error(f"Error toggling demo unlimited setting: {str(e)}")
        return jsonify({'error': str(e)}), 500




@admin_bp.route('/api/users', methods=['POST'])
@admin_required
# @limiter.limit("10 per hour")
def api_create_user():
    """Create a new user"""
    try:
        data = request.get_json()
        
        if not data:
            return jsonify({'error': 'No data provided'}), 400
        
        success, user, error = admin_service.create_user_admin(
            email=data.get('email'),
            password=data.get('password'),
            first_name=data.get('first_name'),
            last_name=data.get('last_name'),
            role_id=data.get('role_id'),
            status=data.get('status', 'active'),
            current_user_id=get_current_user_id(),
            organization_id=data.get('organization_id'),
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent')
        )
        
        if success:
            if user and user.get('id'):
                user['id'] = str(user['id'])
            logger.info(f"Created user: {user.get('email')}")
            return jsonify({'success': True, 'user': user}), 201
        else:
            return jsonify({'error': error}), 400
            
    except Exception as e:
        logger.error(f"Error creating user: {str(e)}")
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/users/<user_id>', methods=['PUT'])
@admin_required
# @limiter.limit("20 per hour")
def api_update_user(user_id):
    """Update user details"""
    try:
        data = request.get_json()
        
        if not data:
            return jsonify({'error': 'No data provided'}), 400
        
        success, error = admin_service.update_user_admin(
            user_id=user_id,
            email=data.get('email'),
            first_name=data.get('first_name'),
            last_name=data.get('last_name'),
            role_id=data.get('role_id'),
            status=data.get('status'),
            current_admin_id=get_current_user_id(),
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent')
        )
        
        if success:
            logger.info(f"Updated user: {user_id}")
            return jsonify({'success': True, 'message': 'User updated successfully'}), 200
        else:
            return jsonify({'error': error}), 400
            
    except Exception as e:
        logger.error(f"Error updating user: {str(e)}")
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/users/<user_id>', methods=['DELETE'])
@admin_required
# @limiter.limit("5 per hour")
def api_delete_user(user_id):
    """Delete a user"""
    try:
        success, error = admin_service.delete_user_admin(
            user_id,
            current_admin_id=get_current_user_id(),
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent')
        )
        
        if success:
            logger.info(f"Deleted user: {user_id}")
            return jsonify({'success': True, 'message': 'User deleted successfully'}), 200
        else:
            return jsonify({'error': error}), 400
            
    except Exception as e:
        logger.error(f"Error deleting user: {str(e)}")
        return jsonify({'error': str(e)}), 500


# ========== DOCUMENT MANAGEMENT API ==========

@admin_bp.route('/api/documents', methods=['GET'])
@admin_required
def api_get_documents():
    """Get all documents with pagination and filters"""
    try:
        limit = int(request.args.get('limit', 100))
        offset = int(request.args.get('offset', 0))
        search = request.args.get('search')
        user_filter = request.args.get('user')
        org_filter = request.args.get('organization')
        status_filter = request.args.get('status')
        
        documents, total = admin_service.get_all_documents(
            limit=limit,
            offset=offset,
            search=search,
            user_filter=user_filter,
            organization_filter=org_filter,
            status_filter=status_filter,
            current_user_id=get_current_user_id()
        )
        
        # Convert UUIDs to strings
        for doc in documents:
            if doc.get('id'):
                doc['id'] = str(doc['id'])
            if doc.get('uploaded_by'):
                doc['uploaded_by'] = str(doc['uploaded_by'])
            if doc.get('branding_profile_id'):
                doc['branding_profile_id'] = str(doc['branding_profile_id'])
            if doc.get('organization_id'):
                doc['organization_id'] = str(doc['organization_id'])
        
        logger.info(f"Retrieved {len(documents)} documents (total: {total})")
        return jsonify({
            'success': True,
            'documents': documents,
            'total': total
        }), 200
        
    except ValueError as e:
        logger.error(f"Invalid parameter in get documents: {str(e)}")
        return jsonify({'error': 'Invalid request parameters'}), 400
    except Exception as e:
        logger.error(f"Error getting documents: {str(e)}")
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/documents/<document_id>', methods=['DELETE'])
@admin_required
def api_delete_document(document_id):
    """Delete a document"""
    try:
        success, error = admin_service.delete_document_admin(
            document_id,
            current_admin_id=get_current_user_id(),
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent')
        )
        
        if success:
            logger.info(f"Deleted document: {document_id}")
            return jsonify({'success': True, 'message': 'Document deleted successfully'}), 200
        else:
            return jsonify({'error': error}), 400
            
    except Exception as e:
        logger.error(f"Error deleting document: {str(e)}")
        return jsonify({'error': str(e)}), 500


# ========== CREDIT MANAGEMENT API ==========

@admin_bp.route('/api/credits/wallets', methods=['GET'])
@admin_required
def api_get_wallets():
    """Get all credit wallets"""
    try:
        limit = int(request.args.get('limit', 100))
        offset = int(request.args.get('offset', 0))
        
        wallets, total = admin_service.get_all_credit_wallets(
            limit=limit, 
            offset=offset,
            current_user_id=get_current_user_id()
        )
        
        # Convert UUIDs to strings
        for wallet in wallets:
            if wallet.get('id'):
                wallet['id'] = str(wallet['id'])
            if wallet.get('client_id'):
                wallet['client_id'] = str(wallet['client_id'])
        
        logger.info(f"Retrieved {len(wallets)} credit wallets (total: {total})")
        return jsonify({
            'success': True,
            'wallets': wallets,
            'total': total
        }), 200
        
    except ValueError as e:
        logger.error(f"Invalid parameter in get wallets: {str(e)}")
        return jsonify({'error': 'Invalid request parameters'}), 400
    except Exception as e:
        logger.error(f"Error getting wallets: {str(e)}")
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/credits/add', methods=['POST'])
@admin_required
# @limiter.limit("5 per hour")
def api_add_credits():
    """Add credits to a user"""
    try:
        data = request.get_json()
        
        if not data:
            return jsonify({'error': 'No data provided'}), 400
        
        user_id = data.get('user_id')
        credits = int(data.get('credits', 0))
        reason = data.get('reason', 'Admin credit addition')
        
        if not user_id or credits <= 0:
            return jsonify({'error': 'Invalid user_id or credits'}), 400
        
        success, error = admin_service.add_credits_to_user(
            user_id, 
            credits, 
            reason,
            current_admin_id=get_current_user_id(),
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent')
        )
        
        if success:
            logger.info(f"Added {credits} credits to user {user_id}")
            return jsonify({'success': True, 'message': 'Credits added successfully'}), 200
        else:
            return jsonify({'error': error}), 400
            
    except ValueError as e:
        logger.error(f"Invalid credit amount: {str(e)}")
        return jsonify({'error': 'Invalid credit amount'}), 400
    except Exception as e:
        logger.error(f"Error adding credits: {str(e)}")
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/credits/add-by-email', methods=['POST'])
@admin_required
# @limiter.limit("5 per hour")
def api_add_credits_by_email():
    """Add credits to a user by email address"""
    try:
        data = request.get_json() or {}
        success, result, error = admin_service.add_credits_to_user_by_email(
            email=data.get('email'),
            credits=data.get('credits'),
            reason=data.get('reason') or 'Admin credit addition',
            current_admin_id=get_current_user_id(),
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent')
        )

        if success:
            return jsonify({
                'success': True,
                'message': 'Credits added successfully',
                **result
            }), 200
        return jsonify({'error': error}), 400
    except Exception as e:
        logger.error(f"Error adding credits by email: {str(e)}")
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/credits/ledger', methods=['GET'])
@admin_required
def api_get_ledger():
    """Get credit ledger entries"""
    try:
        limit = int(request.args.get('limit', 100))
        offset = int(request.args.get('offset', 0))
        user_id = request.args.get('user_id')
        
        ledger, total = admin_service.get_credit_ledger(
            user_id=user_id,
            limit=limit,
            offset=offset,
            current_user_id=get_current_user_id()
        )
        
        # Convert UUIDs to strings
        for entry in ledger:
            if entry.get('id'):
                entry['id'] = str(entry['id'])
            if entry.get('client_id'):
                entry['client_id'] = str(entry['client_id'])
        
        logger.info(f"Retrieved {len(ledger)} ledger entries (total: {total})")
        return jsonify({
            'success': True,
            'ledger': ledger,
            'total': total
        }), 200
        
    except ValueError as e:
        logger.error(f"Invalid parameter in get ledger: {str(e)}")
        return jsonify({'error': 'Invalid request parameters'}), 400
    except Exception as e:
        logger.error(f"Error getting ledger: {str(e)}")
        return jsonify({'error': str(e)}), 500


# ========== AGENT MONITORING API ==========

@admin_bp.route('/api/agents/executions', methods=['GET'])
@admin_required
def api_get_executions():
    """Get agent execution logs"""
    try:
        limit = int(request.args.get('limit', 100))
        offset = int(request.args.get('offset', 0))
        agent_filter = request.args.get('agent')
        status_filter = request.args.get('status')
        
        executions, total = admin_service.get_agent_executions(
            limit=limit,
            offset=offset,
            agent_filter=agent_filter,
            status_filter=status_filter,
            current_user_id=get_current_user_id()
        )
        
        # Convert UUIDs to strings
        for exec in executions:
            if exec.get('id'):
                exec['id'] = str(exec['id'])
            if exec.get('processing_run_id'):
                exec['processing_run_id'] = str(exec['processing_run_id'])
            if exec.get('document_id'):
                exec['document_id'] = str(exec['document_id'])
        
        logger.info(f"Retrieved {len(executions)} agent executions (total: {total})")
        return jsonify({
            'success': True,
            'executions': executions,
            'total': total
        }), 200
        
    except ValueError as e:
        logger.error(f"Invalid parameter in get executions: {str(e)}")
        return jsonify({'error': 'Invalid request parameters'}), 400
    except Exception as e:
        logger.error(f"Error getting executions: {str(e)}")
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/agents/stats', methods=['GET'])
@admin_required
def api_get_agent_stats():
    """Get agent statistics"""
    try:
        stats = admin_service.get_agent_statistics()
        
        logger.info(f"Retrieved agent statistics for {len(stats)} agents")
        return jsonify({
            'success': True,
            'stats': stats
        }), 200
        
    except Exception as e:
        logger.error(f"Error getting agent stats: {str(e)}")
        return jsonify({'error': str(e)}), 500


# ========== ANALYTICS API ==========

@admin_bp.route('/api/analytics/dashboard', methods=['GET'])
@admin_required
def api_get_dashboard_stats():
    """Get dashboard statistics"""
    try:
        stats = admin_service.get_dashboard_stats(current_user_id=get_current_user_id())
        
        logger.info("Retrieved dashboard statistics")
        return jsonify({
            'success': True,
            'stats': stats
        }), 200
        
    except Exception as e:
        logger.error(f"Error getting dashboard stats: {str(e)}")
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/analytics/activity', methods=['GET'])
@admin_required
def api_get_activity():
    """Get recent activity"""
    try:
        limit = int(request.args.get('limit', 10))
        activity = admin_service.get_recent_activity(
            limit=limit,
            current_user_id=get_current_user_id()
        )
        
        logger.info(f"Retrieved {len(activity)} recent activities")
        return jsonify({
            'success': True,
            'activity': activity
        }), 200
        
    except ValueError as e:
        logger.error(f"Invalid limit parameter: {str(e)}")
        return jsonify({'error': 'Invalid limit parameter'}), 400
    except Exception as e:
        logger.error(f"Error getting activity: {str(e)}")
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/organizations', methods=['GET'])
@admin_required
def api_get_organizations():
    """Get all organizations for filter dropdowns"""
    try:
        orgs = admin_service.get_all_organizations()
        
        # Convert UUIDs to strings
        for org in orgs:
            if org.get('id'):
                org['id'] = str(org['id'])
                
        return jsonify({
            'success': True,
            'organizations': orgs
        }), 200
    except Exception as e:
        logger.error(f"Error getting organizations: {str(e)}")
        return jsonify({'error': str(e)}), 500

# ========== AUDIT LOGS API ==========

@admin_bp.route('/api/audit-logs', methods=['GET'])
@admin_required
def api_get_audit_logs():
    """Get audit logs with filters and pagination"""
    try:
        from modules.admin.audit_service import get_audit_logs
        
        current_user_id = get_current_user_id()
        user = get_user_by_id(current_user_id) if current_user_id else None
        # Super admins see all; org admins restricted to their organization
        organization_id = None if is_super_admin(current_user_id) else (user.get('organization_id') if user else None)
        
        limit = int(request.args.get('limit', 50))
        offset = int(request.args.get('offset', 0))
        user_id = request.args.get('user_id')
        action_type = request.args.get('action_type')
        module_name = request.args.get('module')
        start_date = request.args.get('start_date')
        end_date = request.args.get('end_date')
        search = request.args.get('search')
        status = request.args.get('status')
        
        logs, total = get_audit_logs(
            limit=limit,
            offset=offset,
            user_id=user_id,
            action_type=action_type,
            module_name=module_name,
            start_date=start_date,
            end_date=end_date,
            search=search,
            status=status,
            organization_id=organization_id
        )
        
        # Convert UUIDs to strings
        for log in logs:
            if log.get('id'):
                log['id'] = str(log['id'])
            if log.get('user_id'):
                log['user_id'] = str(log['user_id'])
        
        logger.info(f"Retrieved {len(logs)} audit logs (total: {total})")
        return jsonify({
            'success': True,
            'logs': logs,
            'total': total
        }), 200
        
    except ValueError as e:
        logger.error(f"Invalid parameter in get audit logs: {str(e)}")
        return jsonify({'error': 'Invalid request parameters'}), 400
    except Exception as e:
        logger.error(f"Error getting audit logs: {str(e)}")
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/audit-logs/<log_id>', methods=['GET'])
@admin_required
def api_get_audit_log(log_id):
    """Get a single audit log by ID"""
    try:
        from modules.admin.audit_service import get_audit_log_by_id
        
        current_user_id = get_current_user_id()
        user = get_user_by_id(current_user_id) if current_user_id else None
        organization_id = None if is_super_admin(current_user_id) else (user.get('organization_id') if user else None)
        
        log = get_audit_log_by_id(log_id, organization_id=organization_id)
        
        if not log:
            return jsonify({'error': 'Audit log not found'}), 404
        
        if log.get('id'):
            log['id'] = str(log['id'])
        if log.get('user_id'):
            log['user_id'] = str(log['user_id'])
        
        return jsonify({
            'success': True,
            'log': log
        }), 200
        
    except Exception as e:
        logger.error(f"Error getting audit log: {str(e)}")
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/audit-logs/stats', methods=['GET'])
@admin_required
def api_get_audit_stats():
    """Get audit log statistics. Org admins see stats for their org only."""
    try:
        from modules.admin.audit_service import get_audit_stats
        
        current_user_id = get_current_user_id()
        user = get_user_by_id(current_user_id) if current_user_id else None
        organization_id = None if is_super_admin(current_user_id) else (user.get('organization_id') if user else None)
        
        days = int(request.args.get('days', 30))
        stats = get_audit_stats(days=days, organization_id=organization_id)
        
        return jsonify({
            'success': True,
            'stats': stats
        }), 200
        
    except ValueError as e:
        logger.error(f"Invalid parameter in get audit stats: {str(e)}")
        return jsonify({'error': 'Invalid request parameters'}), 400
    except Exception as e:
        logger.error(f"Error getting audit stats: {str(e)}")
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/audit-logs/action-types', methods=['GET'])
@admin_required
def api_get_action_types():
    """Get list of action types for filters"""
    try:
        from modules.admin.audit_service import get_action_types, get_module_names
        
        return jsonify({
            'success': True,
            'action_types': get_action_types(),
            'modules': get_module_names()
        }), 200
        
    except Exception as e:
        logger.error(f"Error getting action types: {str(e)}")
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/audit-logs/cleanup', methods=['POST'])
@admin_required
def api_cleanup_audit_logs():
    """Clean up old audit logs (admin only)"""
    try:
        from modules.admin.audit_service import cleanup_old_logs
        
        data = request.get_json() or {}
        retention_days = data.get('retention_days', 180)
        
        deleted_count = cleanup_old_logs(retention_days=retention_days)
        
        logger.info(f"Cleaned up {deleted_count} audit logs")
        return jsonify({
            'success': True,
            'message': f'Cleaned up {deleted_count} audit logs',
            'deleted': deleted_count
        }), 200
        
    except ValueError as e:
        logger.error(f"Invalid parameter in cleanup: {str(e)}")
        return jsonify({'error': 'Invalid request parameters'}), 400
    except Exception as e:
        logger.error(f"Error cleaning up audit logs: {str(e)}")
        return jsonify({'error': str(e)}), 500
