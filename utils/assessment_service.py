import json
import logging
from typing import Any, Dict, Optional, Tuple
import uuid
import traceback
from utils.database import get_db_connection, execute_query, execute_update

logger = logging.getLogger(__name__)

def deep_merge(target: Dict[str, Any], source: Dict[str, Any]) -> None:
    """Recursive deep merge of source dict into target dict."""
    for key, value in source.items():
        if isinstance(value, dict) and key in target and isinstance(target[key], dict):
            deep_merge(target[key], value)
        else:
            target[key] = value

def update_assessment_item(doc_id: str, section: str, item_id: str, data: Dict[str, Any], user_id: str, item_index: Optional[Any] = None) -> Tuple[bool, Optional[str]]:
    """
    Updates a specific assessment item by its database ID and synchronizes with agent_executions.
    Supports partial updates via deep merging for both JSONB columns and nested array items.
    """
    try:
        table_map = {
            "validation_mapping": {"agent": "eapc_agent", "key": "validation_mapping", "array_col": "performance_criteria"},
            "foundation_skills_mapping": {"agent": "fs_agent", "key": "foundation_skills_mapping"},
            "performance_evidence_validation": {"agent": "pe_agent", "key": "performance_evidence_validation", "array_col": "sub_evidence_validations"},
            "knowledge_evidence_validation": {"agent": "ke_agent", "key": "knowledge_evidence_validation", "array_col": "children"},
            "assessment_conditions_validation": {"agent": "ac_agent", "key": "assessment_conditions_validation", "array_col": "children"}
        }
        
        if section not in table_map:
            return False, f"Unsupported section: {section}"
        
        mapping = table_map[section]
        array_col = mapping.get("array_col")
        jsonb_cols = [
            "performance_criteria", "gaps", "assessment_activities", "validation_notes",
            "sub_evidence", "source_references", "assessment_instructions", 
            "marking_guide", "assessment_instrument", "sub_evidence_validations",
            "children"
        ]

        if item_index is not None:
            if isinstance(item_index, str) and (item_index.startswith('[') or item_index.startswith('{')):
                try:
                    item_index = json.loads(item_index)
                except Exception:
                    pass

        with get_db_connection() as conn:
            with conn.cursor() as cur:
                # 1. Update the normalized table row
                if item_index is not None and array_col:
                    cur.execute(f"SELECT {array_col} FROM {section} WHERE id = %s", (item_id,))
                    row = cur.fetchone()
                    if not row or row[0] is None:
                        return False, f"Item {item_id} not found or {array_col} is empty"
                    
                    full_array = row[0]
                    target_container = full_array
                    target_idx = -1

                    ancestors = []
                    if isinstance(item_index, list):
                        current_level = full_array
                        for i, idx_val in enumerate(item_index):
                            idx = int(idx_val)
                            while len(current_level) <= idx:
                                current_level.append({})
                            ancestors.append(current_level[idx])

                            if i == len(item_index) - 1:
                                target_container = current_level
                                target_idx = idx
                            else:
                                child_field = 'children'
                                if section == 'performance_evidence_validation':
                                    child_field = 'sub_sub_evidence_validations'
                                
                                if child_field not in current_level[idx] or not isinstance(current_level[idx][child_field], list):
                                    current_level[idx][child_field] = []
                                
                                current_level = current_level[idx][child_field]
                    else:
                        target_idx = int(item_index)
                        target_container = full_array
                        while len(target_container) <= target_idx:
                            target_container.append({})
                    cur.execute("SELECT column_name FROM information_schema.columns WHERE table_name = %s", (section,))
                    table_cols = [r[0] for r in cur.fetchall()]
                    
                    top_level_data = {}
                    nested_item_data = {}
                    sub_item_specific_fields = [
                        "assessment_instructions", "marking_guide", "assessment_instrument", 
                        "sub_evidence_text", "status", "mapping_status", "gap", "gaps", 
                        "recommendation", "recommendations", "mapped_tasks", "tasks", "tools"
                    ]
                    
                    if section in ['knowledge_evidence_validation', 'assessment_conditions_validation']:
                        sub_item_specific_fields.append("heading")
                        logger.info(f"[Branch A] Section: {section}, item_index: {item_index}, added 'heading' to sub_item_specific_fields")
                    
                    if section == 'performance_evidence_validation' and isinstance(item_index, list) and len(item_index) == 2:

                        if 'sub_evidence_text' in data:
                            level1_parent = ancestors[0]
                            level1_parent['sub_evidence_text'] = data.pop('sub_evidence_text')

                    for k, v in data.items():
                        if k == 'parentNode' or k.startswith('parentNode.'):
                            continue
                        is_col = k in table_cols and k != array_col
                        is_sub_field = k in sub_item_specific_fields
                        if is_col and not is_sub_field:
                            top_level_data[k] = v
                        else:
                            nested_item_data[k] = v
                    
                    if nested_item_data:
                        deep_merge(target_container[target_idx], nested_item_data)
                    
                    update_items = [f"{array_col} = %s::jsonb"]
                    params = [json.dumps(full_array)]
                    
                    if top_level_data:
                        cols_to_fetch = [k for k in top_level_data.keys() if k in jsonb_cols]
                        current_values = {}
                        if cols_to_fetch:
                            cur.execute(f"SELECT {', '.join(cols_to_fetch)} FROM {section} WHERE id = %s", (item_id,))
                            v_row = cur.fetchone()
                            if v_row:
                                current_values = {desc[0]: val for desc, val in zip(cur.description, v_row)}
                        
                        for k, v in top_level_data.items():
                            if k in jsonb_cols:
                                current_val = current_values.get(k)
                                if isinstance(current_val, dict) and isinstance(v, dict):
                                    deep_merge(current_val, v)
                                    final_val = current_val
                                else:
                                    final_val = v
                                update_items.append(f"{k} = %s::jsonb")
                                params.append(json.dumps(final_val))
                            else:
                                update_items.append(f"{k} = %s")
                                params.append(v)
                    
                    update_items.append("is_user_modified = TRUE")
                    update_items.append("modified_by = %s")
                    update_items.append("modified_at = CURRENT_TIMESTAMP")
                    params.extend([user_id, item_id])
                    
                    query = f"UPDATE {section} SET {', '.join(update_items)} WHERE id = %s RETURNING agent_execution_id"
                    cur.execute(query, tuple(params))
                    
                else:
                    cols_to_fetch = [k for k in data.keys() if k in jsonb_cols]
                    current_values = {}
                    if cols_to_fetch:
                        cur.execute(f"SELECT {', '.join(cols_to_fetch)} FROM {section} WHERE id = %s", (item_id,))
                        v_row = cur.fetchone()
                        if v_row:
                            current_values = {desc[0]: val for desc, val in zip(cur.description, v_row)}

                    update_fields = []
                    params = []
                    skip_fields = ['parentNode', 'id', 'level', 'number', 'sub_evidence_text', 'sub_evidence', 'gap', 'recommendation', 'tasks', 'tools']
                    
                    for k, v in data.items():
                        if k in skip_fields: continue
                        if k in jsonb_cols:
                            current_val = current_values.get(k)
                            if isinstance(current_val, dict) and isinstance(v, dict):
                                deep_merge(current_val, v)
                                final_val = current_val
                            elif isinstance(current_val, list) and isinstance(v, dict):
                                final_val = v
                            else:
                                final_val = v if v is not None else {}
                            update_fields.append(f"{k} = %s::jsonb")
                            params.append(json.dumps(final_val))
                        else:
                            if k == 'heading':
                                logger.info(f"[Branch B] Updating heading as column: section={section}, item_id={item_id}, value={v}")
                            update_fields.append(f"{k} = %s")
                            params.append(v)
                    
                    if not update_fields:
                        return True, "No fields to update"

                    update_fields.append("is_user_modified = TRUE")
                    update_fields.append("modified_by = %s")
                    update_fields.append("modified_at = CURRENT_TIMESTAMP")
                    params.extend([user_id, item_id])
                    
                    query = f"UPDATE {section} SET {', '.join(update_fields)} WHERE id = %s RETURNING agent_execution_id"
                    cur.execute(query, tuple(params))
                
                res_row = cur.fetchone()
                if not res_row:
                    return False, f"Item {item_id} not found in {section}"
                
                conn.commit()
                return True, None

    except Exception as e:
        logger.error(f"Error in update_assessment_item: {str(e)}")
        return False, str(e)
