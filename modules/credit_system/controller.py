from flask import Blueprint, jsonify, request
from utils.Tools import login_required
from utils.user_service import get_role_by_id, get_user_by_email, get_current_user_id, get_user_by_id
from .service import get_wallet, get_ledger, add_credits, get_latest_active_plan

credit_bp = Blueprint('credit', __name__)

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
        if wallet.get('expires_at'): wallet['expires_at'] = wallet['expires_at'].isoformat()
        
        wallet['latest_plan'] = get_latest_active_plan(str(user['id']))
        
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

        # Business Rule: Only allow purchase if user has 0 credits
        wallet = get_wallet(str(user['id']))
        if not wallet or wallet.get('available_credits', 0) > 0:
            return jsonify({'error': 'You can only purchase a new plan when you have 0 credits.'}), 403

        from .service import purchase_package
        success = purchase_package(str(user['id']), package_id)
        
        if success:
            return jsonify({'success': True, 'message': 'Credits purchased successfully'}), 200
        else:
            return jsonify({'error': 'Purchase failed'}), 500

    except Exception as e:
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

