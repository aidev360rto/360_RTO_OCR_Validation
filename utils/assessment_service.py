import json
import logging
from typing import Any, Dict, Optional, Tuple
import uuid
from utils.database import get_db_connection, execute_query, execute_update

logger = logging.getLogger(__name__)

def update_assessment_item(doc_id: str, section: str, item_id: str, data: Dict[str, Any], user_id: str, item_index: Optional[int] = None) -> Tuple[bool, Optional[str]]:
    """
    Updates a specific assessment item by its database ID and synchronizes with agent_executions.
    Supports partial updates via JSONB merging and targeted index updates for arrays.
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
        agent_key = mapping["agent"]
        data_key = mapping["key"]
        array_col = mapping.get("array_col")
        
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                # 1. Update the normalized table row
                if item_index is not None and array_col:
                    # Target a specific element in a JSONB array
                    # We merge the new data into the existing object at that index
                    data_json = json.dumps(data) if isinstance(data, dict) else data
                    if isinstance(item_index, list):
                        path = []
                        for idx, val in enumerate(item_index):
                            path.append(str(val))
                            if idx < len(item_index) - 1:
                                path.append("children")
                        
                        path_str = "{" + ",".join(path) + "}"
                        query = f"""
                            UPDATE {section}
                            SET {array_col} = jsonb_set(
                                {array_col}, 
                                %s::text[], 
                                ({array_col} #> %s::text[]) || %s::jsonb
                            ),
                            is_user_modified = TRUE,
                            modified_by = %s,
                            modified_at = CURRENT_TIMESTAMP
                            WHERE id = %s
                            RETURNING agent_execution_id
                        """
                        params = [
                            path, 
                            path, 
                            data_json,
                            user_id,
                            item_id
                        ]
                    else:
                        query = f"""
                            UPDATE {section}
                            SET {array_col} = jsonb_set(
                                {array_col}, 
                                %s::text[], 
                                ({array_col}->%s) || %s::jsonb
                            ),
                            is_user_modified = TRUE,
                            modified_by = %s,
                            modified_at = CURRENT_TIMESTAMP
                            WHERE id = %s
                            RETURNING agent_execution_id
                        """
                        params = [
                            [str(item_index)], 
                            item_index, 
                            data_json,
                            user_id,
                            item_id
                        ]
                else:
                    # Standard partial update of columns
                    update_fields = []
                    params = []
                    # columns that are JSONB in the schema (based on persistence.py)
                    jsonb_cols = [
                        "performance_criteria", "gaps", "assessment_activities", "validation_notes",
                        "sub_evidence", "source_references", "assessment_instructions", 
                        "marking_guide", "assessment_instrument", "sub_evidence_validations",
                        "children"
                    ]
                    skip_fields = ['parentNode', 'id', 'level', 'number', 'sub_evidence_text']
                    
                    for k, v in data.items():
                        if k in skip_fields:
                            logger.debug(f"Skipping field: {k}")
                            continue
                            
                        if k in jsonb_cols:
                            update_fields.append(f"{k} = %s::jsonb")
                            try:
                                if isinstance(v, dict):
                                    params.append(json.dumps(v))
                                elif isinstance(v, (list, tuple)):
                                    params.append(json.dumps(v))
                                elif v is None:
                                    params.append(json.dumps({}))
                                else:
                                    params.append(json.dumps(v))
                            except Exception as e:
                                logger.error(f"Error serializing field {k}: {e}")
                                return False, f"Error serializing field {k}: {str(e)}"
                        else:
                            update_fields.append(f"{k} = %s")
                            if isinstance(v, (dict, list)):
                                try:
                                    params.append(json.dumps(v))
                                except Exception as e:
                                    logger.error(f"Error serializing non-JSONB field {k}: {e}")
                                    return False, f"Error serializing field {k}: {str(e)}"
                            else:
                                params.append(v)
                    
                    params.extend([user_id, item_id])
                    update_clause = ", ".join(update_fields)
                    query = f"""
                        UPDATE {section} 
                        SET {update_clause}, 
                            is_user_modified = TRUE, 
                            modified_by = %s, 
                            modified_at = CURRENT_TIMESTAMP 
                        WHERE id = %s
                        RETURNING agent_execution_id
                    """
                
                cur.execute(query, params)
                row = cur.fetchone()
                if not row:
                    return False, f"Item {item_id} not found in {section}"
                
                agent_execution_id = row[0]
                
                # 2. Synchronize with agent_executions.raw_response
                # We fetch all records for this agent_execution to rebuild the list
                # cur.execute(f"SELECT * FROM {section} WHERE agent_execution_id = %s ORDER BY created_at", (agent_execution_id,))
                # col_names = [desc[0] for desc in cur.description]
                # all_rows = [dict(zip(col_names, r)) for r in cur.fetchall()]
                
                # # Clean up rows for raw_response
                # for r in all_rows:
                #     for skip in ['id', 'agent_execution_id', 'is_user_modified', 'modified_by', 'modified_at', 'created_at', 'updated_at']:
                #         r.pop(skip, None)
                
                # cur.execute("SELECT raw_response FROM agent_executions WHERE id = %s", (agent_execution_id,))
                # ae_row = cur.fetchone()
                # if ae_row:
                #     raw_response = ae_row[0]
                #     raw_response[data_key] = all_rows
                #     cur.execute("UPDATE agent_executions SET raw_response = %s::jsonb, completed_at = CURRENT_TIMESTAMP WHERE id = %s", (json.dumps(raw_response), agent_execution_id))
                
                conn.commit()
                return True, None

    except Exception as e:
        logger.error(f"Error in update_assessment_item: {str(e)}")
        return False, str(e)
