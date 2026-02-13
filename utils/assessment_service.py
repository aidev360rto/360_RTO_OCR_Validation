import json
import logging
from typing import Any, Dict, Optional, Tuple
import uuid
from datetime import datetime
from sqlalchemy.orm.attributes import flag_modified

from database.engine import SessionLocal
from database.models import (
    ValidationMapping, FoundationSkillsMapping, PerformanceEvidenceValidation,
    KnowledgeEvidenceValidation, AssessmentConditionsValidation
)

logger = logging.getLogger(__name__)

SECTION_MODEL_MAP = {
    "validation_mapping": ValidationMapping,
    "foundation_skills_mapping": FoundationSkillsMapping,
    "performance_evidence_validation": PerformanceEvidenceValidation,
    "knowledge_evidence_validation": KnowledgeEvidenceValidation,
    "assessment_conditions_validation": AssessmentConditionsValidation
}

ARRAY_COL_MAP = {
    "validation_mapping": "performance_criteria",
    "foundation_skills_mapping": None, # No array col access typically used with index here? Checked original code: only fs_mapping doesn't have array_col in orig map except... wait.
    # Original map: "foundation_skills_mapping": {"agent": "fs_agent", "key": "foundation_skills_mapping"}, NO array_col.
    "performance_evidence_validation": "sub_evidence_validations",
    "knowledge_evidence_validation": "children",
    "assessment_conditions_validation": "children"
}

def deep_merge(target: Dict[str, Any], source: Dict[str, Any]) -> None:
    """Recursive deep merge of source dict into target dict."""
    for key, value in source.items():
        if isinstance(value, dict) and key in target and isinstance(target[key], dict):
            deep_merge(target[key], value)
        else:
            target[key] = value

def update_assessment_item(doc_id: str, section: str, item_id: str, data: Dict[str, Any], user_id: str, item_index: Optional[Any] = None) -> Tuple[bool, Optional[str]]:
    """
    Updates a specific assessment item by its database ID.
    Supports partial updates via deep merging for both JSONB columns and nested array items.
    """
    session = SessionLocal()
    try:
        if section not in SECTION_MODEL_MAP:
            return False, f"Unsupported section: {section}"
        
        ModelClass = SECTION_MODEL_MAP[section]
        array_col_name = ARRAY_COL_MAP.get(section)

        if isinstance(item_id, str):
            item_id = uuid.UUID(item_id)
        if isinstance(user_id, str):
            user_id = uuid.UUID(user_id)

        # Fetch object
        item = session.query(ModelClass).filter(ModelClass.id == item_id).first()
        if not item:
            return False, f"Item {item_id} not found in {section}"

        # Handle item_index parsing
        if item_index is not None:
            if isinstance(item_index, str) and (item_index.startswith('[') or item_index.startswith('{')):
                try:
                    item_index = json.loads(item_index)
                except Exception:
                    pass

        if item_index is not None and array_col_name:
            full_array = getattr(item, array_col_name)
            if full_array is None:
                full_array = []
            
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

            table_cols = [c.name for c in item.__table__.columns]
            
            top_level_data = {}
            nested_item_data = {}
            sub_item_specific_fields = [
                "assessment_instructions", "marking_guide", "assessment_instrument", 
                "sub_evidence_text", "status", "mapping_status", "gap", "gaps", 
                "recommendation", "recommendations", "mapped_tasks", "tasks", "tools"
            ]
            
            if section in ['knowledge_evidence_validation', 'assessment_conditions_validation']:
                sub_item_specific_fields.append("heading")
            
            if section == 'performance_evidence_validation' and isinstance(item_index, list) and len(item_index) == 2:
                if 'sub_evidence_text' in data:
                    level1_parent = ancestors[0]
                    level1_parent['sub_evidence_text'] = data.pop('sub_evidence_text')

            for k, v in data.items():
                if k == 'parentNode' or k.startswith('parentNode.'):
                    continue
                is_col = k in table_cols and k != array_col_name
                is_sub_field = k in sub_item_specific_fields
                
                if is_col and not is_sub_field:
                    top_level_data[k] = v
                else:
                    nested_item_data[k] = v
            
            if nested_item_data:
                dep_target = target_container[target_idx]
                deep_merge(dep_target, nested_item_data)
            
            setattr(item, array_col_name, full_array)
            flag_modified(item, array_col_name)

            if top_level_data:
                for k, v in top_level_data.items():
                    if hasattr(item, k):
                        current_val = getattr(item, k)
                        col_type = getattr(ModelClass, k).type
                        is_json = str(col_type).startswith('JSON')
                        
                        if is_json and isinstance(current_val, dict) and isinstance(v, dict):
                            deep_merge(current_val, v)
                            setattr(item, k, current_val)
                            flag_modified(item, k)
                        else:
                            setattr(item, k, v)

        else:
            skip_fields = ['parentNode', 'id', 'level', 'number', 'sub_evidence_text', 'sub_evidence', 'gap', 'recommendation', 'tasks', 'tools']
            
            for k, v in data.items():
                if k in skip_fields: continue
                
                if hasattr(item, k):
                    current_val = getattr(item, k)
                    col_type = getattr(ModelClass, k).type
                    is_json = str(col_type).startswith('JSON')
                    
                    if is_json:
                        if isinstance(current_val, dict) and isinstance(v, dict):
                            deep_merge(current_val, v)
                            final_val = current_val
                        elif isinstance(current_val, list) and isinstance(v, dict):
                            final_val = v
                        else:
                            final_val = v if v is not None else {}
                        
                        setattr(item, k, final_val)
                        flag_modified(item, k)
                    else:
                        setattr(item, k, v)
        
        item.is_user_modified = True
        item.modified_by = user_id
        item.modified_at = datetime.utcnow()
        
        session.commit()
        return True, None

    except Exception as e:
        session.rollback()
        logger.error(f"Error in update_assessment_item: {str(e)}")
        return False, str(e)
    finally:
        session.close()

