from flask import Blueprint, jsonify, request
from utils.Tools import login_required
from utils.rbac import admin_required
from utils.user_service import get_role_by_id, get_user_by_email, get_current_user_id, get_user_by_id, validate_email
from .service import get_wallet, get_ledger, add_credits
from utils.limiter import limiter
from modules.admin.audit_service import log_audit

credit_bp = Blueprint('credit', __name__)


def _serialize_wallet(wallet):
    if not wallet:
        return None

    serialized = dict(wallet)
    for key in ("id", "client_id"):
        if serialized.get(key):
            serialized[key] = str(serialized[key])
    for key in ("created_at", "updated_at", "expires_at", "next_credit_reset_date"):
        if serialized.get(key) and hasattr(serialized[key], "isoformat"):
            serialized[key] = serialized[key].isoformat()
    return serialized

@credit_bp.route('/wallet', methods=['GET'])
@login_required
def get_user_wallet(user_email):
    try:
        user = get_user_by_email(user_email)
        if not user:
             return jsonify({'error': 'User not found'}), 404
             
        wallet = get_wallet(str(user['id']))
        if not wallet:
             return jsonify({'error': 'Wallet not found'}), 404
             
        if wallet.get('id'): wallet['id'] = str(wallet['id'])
        if wallet.get('client_id'): wallet['client_id'] = str(wallet['client_id'])
        
        return jsonify({'success': True, 'wallet': wallet}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@credit_bp.route('/ledger', methods=['GET'])
@login_required
def get_user_ledger(user_email):
    try:
        user = get_user_by_email(user_email)
        if not user:
             return jsonify({'error': 'User not found'}), 404

        limit = request.args.get('limit', 50, type=int)
        ledger = get_ledger(str(user['id']), limit)
        
        serialized_ledger = []
        for entry in ledger:
            item = dict(entry)
            if item.get('id'): item['id'] = str(item['id'])
            if item.get('client_id'): item['client_id'] = str(item['client_id'])
            if item.get('reference_id'): item['reference_id'] = str(item['reference_id'])
            if item.get('created_at'): item['created_at'] = item['created_at'].isoformat()
            serialized_ledger.append(item)

        return jsonify({'success': True, 'ledger': serialized_ledger}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@credit_bp.route('/purchase', methods=['POST'])
@login_required
# @limiter.limit("5 per minute")
def purchase_credits(user_email):
    """
    Allow users to purchase credits for themselves.
    Expected JSON: {"package_id": "uuid"}
    """
    try:
        user = get_user_by_email(user_email)
        if not user:
            return jsonify({'error': 'User not found'}), 404

        data = request.get_json()
        package_id = data.get('package_id')
        
        if not package_id:
            return jsonify({'error': 'Package ID is required'}), 400

        from .service import purchase_package
        success = purchase_package(str(user['id']), package_id)
        
        if success:
            # log_audit(
            #     user_id=str(user['id']),
            #     action_type='CREDIT_PURCHASE_SUCCESS',
            #     description=f"Credits purchased successfully for package: {package_id}",
            #     ip_address=request.remote_addr,
            #     user_agent=request.headers.get('User-Agent'),
            #     metadata={'package_id': package_id}
            # )
            return jsonify({'success': True, 'message': 'Credits purchased successfully'}), 200
        else:
            log_audit(
                user_id=str(user['id']),
                action_type='CREDIT_PURCHASE_FAILED',
                description=f"Credit purchase failed for package: {package_id}",
                ip_address=request.remote_addr,
                user_agent=request.headers.get('User-Agent'),
                metadata={'package_id': package_id}
            )
            return jsonify({'error': 'Purchase failed'}), 500

    except Exception as e:
        log_audit(
            user_id=str(get_current_user_id()) if get_current_user_id() else None,
            action_type='CREDIT_PURCHASE_FAILED',
            description=f"Exception during credit purchase: {str(e)}",
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent'),
            metadata={'error': str(e)}
        )
        return jsonify({'error': str(e)}), 500


@credit_bp.route('/packages', methods=['GET'])
@login_required
def get_packages(user_email=None):
    try:
        from .service import get_active_packages
        packages = get_active_packages()
        
        serialized = []
        for p in packages:
            item = dict(p)
            if item.get('id'): item['id'] = str(item['id'])
            if item.get('price'): item['price'] = float(item['price'])
            serialized.append(item)
            
        return jsonify({'success': True, 'packages': serialized}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@credit_bp.route('/add', methods=['POST'])
@admin_required
def add_credit_to_user():
    """
    Admin endpoint to add credits to a user's wallet by user ID and email.
    Expected JSON: {"userid": "uuid", "email": "user@example.com", "credits": 1}
    """
    try:
        data = request.get_json(silent=True) or {}
        user_id = data.get('user_id') or data.get('userid')
        email = (data.get('email') or '').strip().lower()
        credits = data.get('credits', data.get('amount', 1))
        reason = (data.get('reason') or 'ADMIN_CREDIT_ADD').strip() or 'ADMIN_CREDIT_ADD'

        if not user_id:
            return jsonify({'error': 'userid is required'}), 400
        if not email or not validate_email(email):
            return jsonify({'error': 'A valid email is required'}), 400

        try:
            credits = int(credits)
        except (TypeError, ValueError):
            return jsonify({'error': 'credits must be a valid integer'}), 400

        if credits <= 0:
            return jsonify({'error': 'credits must be greater than 0'}), 400

        user = get_user_by_id(user_id)
        if not user:
            return jsonify({'error': 'User not found for supplied user_id'}), 404

        if (user.get('email') or '').strip().lower() != email:
            return jsonify({'error': 'Supplied email does not match the user_id'}), 400

        success = add_credits(str(user['id']), credits, reason=reason)
        if not success:
            return jsonify({'error': 'Failed to add credits'}), 500

        wallet = _serialize_wallet(get_wallet(str(user['id'])))

        log_audit(
            user_id=str(get_current_user_id()) if get_current_user_id() else None,
            action_type='ADMIN_CREDIT_ADD',
            description=f"Admin added {credits} credits to {email}",
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent'),
            metadata={
                'target_user_id': str(user['id']),
                'target_email': email,
                'credits': credits,
                'reason': reason,
                'new_balance': wallet.get('available_credits') if wallet else None,
            }
        )

        return jsonify({
            'success': True,
            'message': 'Credits added successfully',
            'user': {
                'id': str(user['id']),
                'email': email,
            },
            'credits_added': credits,
            'wallet': wallet,
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

