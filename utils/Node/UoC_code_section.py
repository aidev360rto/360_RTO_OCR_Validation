import json
from firecrawl import FirecrawlApp
from typing import List, Union, Dict, Any
import os
import re
import dotenv
import time

dotenv.load_dotenv()

# Initialize Firecrawl app
firecrawl_api_key = os.getenv("FIRECRAWL_API_KEY")
app = FirecrawlApp(api_key=firecrawl_api_key)

from utils.State import InputState, OutputState
from utils.State import ExtractSchema

# =====================================
# JSON SCHEMA (3-LEVEL HIERARCHY)
# =====================================

json_schema = {
    "type": "object",
    "properties": {
        "unit": {
            "type": "object",
            "properties": {
                "modification_history": {"type": "string"},
                "application": {"type": "string"},
                "unit_sector": {"type": "string"},
                "unit_code": {"type": "string"},
                "unit_title": {"type": "string"}
            },
            "required": ["unit_code", "unit_title"]
        },
        "elements_and_performance_criteria": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "element": {"type": "string"},
                    "performance_criteria": {
                        "type": "array",
                        "items": {"type": "string"}
                    }
                },
                "required": ["element", "performance_criteria"]
            }
        },
        "foundation_skills": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "skill": {"type": "string"},
                    "description": {"type": "string"}
                },
                "required": ["skill", "description"]
            }
        },
        "performance_evidence": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "evidence": {
                        "type": "string",
                        "description": "Main bullet point text only"
                    },
                    "sub_evidence": {
                        "type": "array",
                        "description": "Sub-bullets: strings or objects with sub_sub_evidence",
                        "items": {
                            "oneOf": [
                                {"type": "string"},
                                {
                                    "type": "object",
                                    "properties": {
                                        "sub_point": {"type": "string"},
                                        "sub_sub_evidence": {
                                            "type": "array",
                                            "items": {"type": "string"}
                                        }
                                    },
                                    "required": ["sub_point", "sub_sub_evidence"]
                                }
                            ]
                        }
                    }
                },
                "required": ["evidence", "sub_evidence"]
            }
        },
        "knowledge_evidence": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "knowledge": {"type": "string"},
                    "sub_knowledge": {
                        "type": "array",
                        "items": {
                            "oneOf": [
                                {"type": "string"},
                                {
                                    "type": "object",
                                    "properties": {
                                        "sub_point": {"type": "string"},
                                        "sub_sub_knowledge": {
                                            "type": "array",
                                            "items": {"type": "string"}
                                        }
                                    },
                                    "required": ["sub_point", "sub_sub_knowledge"]
                                }
                            ]
                        }
                    }
                },
                "required": ["knowledge", "sub_knowledge"]
            }
        },
        "assessment_conditions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "condition": {"type": "string"},
                    "sub_condition": {
                        "type": "array",
                        "items": {
                            "oneOf": [
                                {"type": "string"},
                                {
                                    "type": "object",
                                    "properties": {
                                        "sub_point": {"type": "string"},
                                        "sub_sub_condition": {
                                            "type": "array",
                                            "items": {"type": "string"}
                                        }
                                    },
                                    "required": ["sub_point", "sub_sub_condition"]
                                }
                            ]
                        }
                    }
                },
                "required": ["condition", "sub_condition"]
            }
        }
    },
    "required": [
        "unit",
        "elements_and_performance_criteria",
        "foundation_skills",
        "performance_evidence",
        "knowledge_evidence",
        "assessment_conditions"
    ]
}

# =====================================
# ENHANCED PROMPT (OPTIMIZED FOR ALL SECTIONS)
# =====================================

EXTRACTION_PROMPT = """Extract training unit information preserving hierarchy.

KEY RULES:
1. Skip intro paragraphs like "Evidence of the ability to complete..." or "Demonstrated knowledge required..."
2. Each top-level <li> element = ONE separate object
3. Extract direct text from <li> into main field (evidence/knowledge/condition)
4. Extract nested <ul> items into sub_evidence/sub_knowledge/sub_condition
5. For 3-level nesting: use {"sub_point": "text", "sub_sub_*": [...]}

🎯 CRITICAL FOR ALL EVIDENCE SECTIONS:
Performance Evidence, Knowledge Evidence & Assessment Conditions ALL can have deep 3-level hierarchies!

PERFORMANCE EVIDENCE - Watch for nested task lists:
Main: "while performing the above treatment or services follow organisational procedures for safe:"
  ↓ Sub: "cleaning of blood or body fluid spills"
  ↓ Sub: "disposal of sharps and single use instruments"
  ↓ Sub with nesting: "select, prepare, use and store cleaning and disinfection equipment and products for:"
      ↓↓ Sub-sub: "equipment"
      ↓↓ Sub-sub: "general salon areas"
      ↓↓ Sub-sub: "work surfaces"
  ↓ Sub: "sequencing cleaning and disinfection procedures..."
  ↓ Sub with nesting: "identifying workplace hazards and following organisational procedures for reporting:"
      ↓↓ Sub-sub: "chemical spills"
      ↓↓ Sub-sub: "broken or faulty tools and equipment"
      ↓↓ Sub-sub: "fire"
      ↓↓ Sub-sub: "needle stick injury"
      ↓↓ Sub-sub: "slip, trips and falls"

KNOWLEDGE EVIDENCE - Watch for nested lists:
Main: "anatomy and physiology of the skin and skin structures..."
  ↓ Sub: "normal process of skin ageing and structural change"
  ↓ Sub with nesting: "scars, including:"
      ↓↓ Sub-sub: "hypertrophic and keloid origin and evolution"
      ↓↓ Sub-sub: "abnormal scar tissue"
  ↓ Sub: "causes of skin damage"

ASSESSMENT CONDITIONS - Watch for nested specifications:
Main: "laser equipment which:"
  ↓ Sub: "when energised, can emit an amount..."
  ↓ Sub: "which can treat Fitzpatrick skin types one to six"
  ↓ Sub: "is registered for purpose on..."

Main: "laser clinical treatment environment that includes:"
  ↓ Sub: "as per relevant state or territory legislation either, or both, of the following:"
      ↓↓ Sub-sub: "a radiation warning sign"
      ↓↓ Sub-sub: "an illuminated light above door"

📋 3-LEVEL DECISION LOGIC:
For each Level 2 item, ask: "Does this have Level 3 bullets under it?"
  YES → Use OBJECT: {"sub_point": "...", "sub_sub_evidence": [...]}
  NO → Use STRING: "..."

EXAMPLE with 3 levels (Performance Evidence):
```json
{
  "evidence": "while performing the above treatment or services follow organisational procedures for safe:",
  "sub_evidence": [
    "cleaning of blood or body fluid spills",
    "disposal of sharps and single use instruments",
    {
      "sub_point": "select, prepare, use and store cleaning and disinfection equipment and products for:",
      "sub_sub_evidence": [
        "equipment",
        "general salon areas",
        "work surfaces"
      ]
    },
    "sequencing cleaning and disinfection procedures for effective decontamination of reusable equipment",
    {
      "sub_point": "identifying workplace hazards and following organisational procedures for reporting:",
      "sub_sub_evidence": [
        "chemical spills",
        "broken or faulty tools and equipment",
        "fire",
        "needle stick injury",
        "slip, trips and falls",
        "spills and leakage of materials"
      ]
    }
  ]
}
```

EXAMPLE with 3 levels (Knowledge Evidence):
```json
{
  "knowledge": "contraindications and their relationship to laser hair reduction treatments:",
  "sub_knowledge": [
    "pre-treatment sun exposure",
    "artificially tanned skin",
    {
      "sub_point": "for the above listed contraindications:",
      "sub_sub_knowledge": [
        "appearance and identification",
        "required action and treatment precautions",
        "instances where treatment should not occur"
      ]
    }
  ]
}
```

EXAMPLE with 3 levels (Assessment Conditions):
```json
{
  "condition": "laser equipment which:",
  "sub_condition": [
    "when energised, can emit an amount of non-ionising radiation higher than accessible limit for a Class 3B laser...",
    "which can treat Fitzpatrick skin types one to six",
    "is registered for purpose on the Australian Register of Therapeutic Goods"
  ]
}
```

Extract in hierarchical manner. Match HTML nesting EXACTLY for ALL sections.
"""

# =====================================
# VALIDATION & FIXING
# =====================================

def validate_structure(data: dict, section: str) -> tuple[bool, list]:
    """Validate hierarchical structure."""
    issues = []
    
    if section not in data:
        issues.append(f"Missing {section}")
        return False, issues
    
    items = data[section]
    
    if len(items) < 2:
        issues.append(f"Only {len(items)} items")
    
    # Field names
    if section == "performance_evidence":
        main_field, sub_field = "evidence", "sub_evidence"
    elif section == "knowledge_evidence":
        main_field, sub_field = "knowledge", "sub_knowledge"
    else:
        main_field, sub_field = "condition", "sub_condition"
    
    # Check structure
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            issues.append(f"Item {i} is {type(item).__name__}")
            continue
        
        if main_field not in item:
            issues.append(f"Item {i} missing '{main_field}'")
        
        if sub_field not in item:
            issues.append(f"Item {i} missing '{sub_field}'")
    
    if issues:
        return False, issues
    
    # Check content
    if len(items) > 0 and isinstance(items[0], dict):
        first_text = items[0].get(main_field, "").lower()
        
        if "evidence of the ability" in first_text:
            issues.append("Has intro text")
        
        if first_text.count(",") >= 6:
            issues.append("Likely merged")
        
        if len(first_text) > 500:
            issues.append(f"Long text ({len(first_text)} chars)")
    
    return len(issues) == 0, issues


def fix_string_array_to_objects(data: dict, section: str) -> dict:
    """Convert string arrays to object arrays."""
    if section not in data or not data[section]:
        return data
    
    items = data[section]
    
    if not items or not isinstance(items[0], str):
        return data
    
    print(f"   🔧 Converting strings to objects...")
    
    if section == "performance_evidence":
        main_field, sub_field = "evidence", "sub_evidence"
    elif section == "knowledge_evidence":
        main_field, sub_field = "knowledge", "sub_knowledge"
    else:
        main_field, sub_field = "condition", "sub_condition"
    
    fixed_items = []
    for text in items:
        if isinstance(text, str):
            fixed_items.append({
                main_field: text,
                sub_field: []
            })
        else:
            fixed_items.append(text)
    
    data[section] = fixed_items
    print(f"   ✅ Converted {len(fixed_items)} items")
    
    return data


def fix_flat_structure(data: dict, section: str) -> dict:
    """Fix flat structure."""
    if section not in data or len(data[section]) != 1:
        return data
    
    item = data[section][0]
    
    if section == "performance_evidence":
        main_field, sub_field = "evidence", "sub_evidence"
    elif section == "knowledge_evidence":
        main_field, sub_field = "knowledge", "sub_knowledge"
    else:
        main_field, sub_field = "condition", "sub_condition"
    
    if not isinstance(item, dict):
        return data
    
    evidence = item.get(main_field, "")
    sub_evidence = item.get(sub_field, [])
    
    has_intro = "evidence of the ability" in evidence.lower() or "demonstrated knowledge required" in evidence.lower()
    if not has_intro or len(sub_evidence) < 3:
        return data
    
    print(f"   🔧 Fixing flat structure...")
    
    # Enhanced indicators for all sections
    if section == "performance_evidence":
        main_indicators = [
            "safely provide", "complete at least", "for each of", "during treatments",
            "integrate the use", "while performing", "follow organisational",
            "clean general", "participate in", "respond in line",
            "correctly applying", "demonstrate", "ensure", "maintain"
        ]
    elif section == "knowledge_evidence":
        main_indicators = [
            "current local", "state", "territory", "legislation",
            "practitioner", "legal", "insurance",
            "responsibilities", "workplace policies",
            "types of", "laser equipment",
            "factors impacting", "client suitability",
            "typical features", "fitzpatrick",
            "hair growth", "anatomy", "physiology",
            "contraindications", "medical contraindications",
            "effects of", "causes of",
            "post-treatment care", "client post-treatment",
            "treatment evaluation", "key features",
            "treatment settings"
        ]
    elif section == "assessment_conditions":
        main_indicators = [
            "skills must be", "assessment must",
            "documentation relevant", "laser equipment which",
            "laser clinical treatment", "activities that reflect"
        ]
    else:
        main_indicators = [
            "safely provide", "complete at least", "for each of", "during treatments"
        ]
    
    fixed_items = []
    current_main = None
    current_subs = []
    
    for text in sub_evidence:
        is_main = any(ind in text.lower() for ind in main_indicators)
        # Additional heuristics
        is_main = is_main or (len(text) > 80 and (text.endswith(':') or text.endswith('including:')))
        
        if is_main:
            if current_main:
                fixed_items.append({
                    main_field: current_main,
                    sub_field: current_subs
                })
            current_main = text
            current_subs = []
        else:
            if current_main:
                current_subs.append(text)
    
    if current_main:
        fixed_items.append({
            main_field: current_main,
            sub_field: current_subs
        })
    
    if len(fixed_items) >= 3:
        print(f"   ✅ Fixed: 1 → {len(fixed_items)} items")
        data[section] = fixed_items
    
    return data


def enhance_hierarchical_structure(data: dict, section: str) -> dict:
    """
    Enhanced post-processing for all evidence sections
    to detect and properly structure 3-level hierarchies.
    """
    if section not in data:
        return data
    
    # Process all evidence sections
    if section not in ["performance_evidence", "knowledge_evidence", "assessment_conditions"]:
        return data
    
    print(f"   🔧 Enhancing {section} hierarchy...")
    
    # Determine field names
    if section == "performance_evidence":
        main_field, sub_field, subsub_field = "evidence", "sub_evidence", "sub_sub_evidence"
    elif section == "knowledge_evidence":
        main_field, sub_field, subsub_field = "knowledge", "sub_knowledge", "sub_sub_knowledge"
    else:
        main_field, sub_field, subsub_field = "condition", "sub_condition", "sub_sub_condition"
    
    enhanced_items = []
    enhancements_made = 0
    
    for item in data[section]:
        if not isinstance(item, dict):
            enhanced_items.append(item)
            continue
        
        sub_items = item.get(sub_field, [])
        enhanced_subs = []
        
        # Look for patterns that indicate 3-level nesting
        i = 0
        while i < len(sub_items):
            sub_item = sub_items[i]
            
            # If already an object, keep it
            if isinstance(sub_item, dict):
                enhanced_subs.append(sub_item)
                i += 1
                continue
            
            # Check if this string looks like it should have sub-items
            # Indicators: ends with colon, contains "including", "following", "such as", "for:"
            needs_nesting = (
                isinstance(sub_item, str) and 
                (sub_item.endswith(':') or 
                 'including:' in sub_item.lower() or
                 'following:' in sub_item.lower() or
                 'such as:' in sub_item.lower() or
                 ' for:' in sub_item.lower() or
                 'reporting:' in sub_item.lower())
            )
            
            if needs_nesting and i + 1 < len(sub_items):
                # Look ahead to see if next items look like sub-sub items
                # Sub-sub items are typically shorter and don't end with colon
                potential_subsubs = []
                j = i + 1
                
                while j < len(sub_items):
                    next_item = sub_items[j]
                    
                    # Stop if next item looks like another main sub-item
                    if isinstance(next_item, str):
                        is_new_main = (
                            len(next_item) > 80 or 
                            next_item.endswith(':') or
                            'including:' in next_item.lower() or
                            'following:' in next_item.lower() or
                            'identifying' in next_item.lower() or
                            'sequencing' in next_item.lower() or
                            'taking' in next_item.lower()
                        )
                        
                        if is_new_main:
                            break
                        
                        # This looks like a sub-sub item (short, no colon at end)
                        potential_subsubs.append(next_item)
                        j += 1
                    else:
                        break
                
                # If we found sub-sub items, create nested structure
                if potential_subsubs:
                    enhanced_subs.append({
                        "sub_point": sub_item,
                        subsub_field: potential_subsubs
                    })
                    enhancements_made += 1
                    i = j  # Skip the items we just processed
                else:
                    enhanced_subs.append(sub_item)
                    i += 1
            else:
                enhanced_subs.append(sub_item)
                i += 1
        
        enhanced_items.append({
            main_field: item.get(main_field, ""),
            sub_field: enhanced_subs
        })
    
    if enhancements_made > 0:
        print(f"   ✅ Enhanced {enhancements_made} items with 3-level nesting")
        data[section] = enhanced_items
    else:
        print(f"   ℹ️  No enhancements needed")
    
    return data


# =====================================
# EXTRACTION WITH RETRY LOGIC
# =====================================

def extract_with_retry(url: str, max_retries: int = 3) -> dict:
    """
    Extract with retry logic and fallback strategies.
    """
    
    # Strategy 1: Full extraction with long timeout
    print("\n   🎯 Strategy 1: Full extraction (timeout: 180s)...")
    for attempt in range(max_retries):
        try:
            result = app.scrape_url(
                url,
                formats=["extract"],
                extract={
                    "schema": json_schema,
                    "prompt": EXTRACTION_PROMPT
                },
                timeout=180000  # 3 minutes
            )
            
            # Extract data
            if hasattr(result, 'extract'):
                data = result.extract
            elif hasattr(result, 'data'):
                data = result.data
            elif isinstance(result, dict):
                data = result.get('extract', result.get('data', result))
            else:
                data = result
            
            print(f"   ✅ Success on attempt {attempt + 1}")
            return data
            
        except Exception as e:
            error_str = str(e)
            
            if "timeout" in error_str.lower():
                print(f"   ⏱️  Attempt {attempt + 1} timed out")
                if attempt < max_retries - 1:
                    wait = (attempt + 1) * 5
                    print(f"   ⏳ Waiting {wait}s before retry...")
                    time.sleep(wait)
                else:
                    print(f"   ❌ All attempts timed out")
                    break
            else:
                print(f"   ❌ Error: {error_str[:100]}")
                break
    
    # Strategy 2: Markdown extraction + manual parsing
    print("\n   🎯 Strategy 2: Markdown extraction (fallback)...")
    try:
        result = app.scrape_url(
            url,
            formats=["markdown"],
            timeout=60000  # 1 minute
        )
        
        markdown = result.markdown if hasattr(result, 'markdown') else result.get('markdown', '')
        
        if markdown:
            print(f"   ✅ Got markdown ({len(markdown)} chars)")
            # Parse markdown manually
            data = parse_markdown_to_structure(markdown)
            return data
        
    except Exception as e:
        print(f"   ❌ Markdown fallback failed: {str(e)[:100]}")
    
    # Strategy 3: Minimal extraction
    print("\n   🎯 Strategy 3: Minimal extraction...")
    try:
        # Very simple schema
        simple_schema = {
            "type": "object",
            "properties": {
                "unit": {
                    "type": "object",
                    "properties": {
                        "unit_code": {"type": "string"},
                        "unit_title": {"type": "string"}
                    }
                }
            }
        }
        
        result = app.scrape_url(
            url,
            formats=["extract"],
            extract={
                "schema": simple_schema,
                "prompt": "Extract unit code and title"
            },
            timeout=30000  # 30 seconds
        )
        
        if hasattr(result, 'extract'):
            data = result.extract
        else:
            data = result
        
        # Add empty arrays for other fields
        data["elements_and_performance_criteria"] = []
        data["foundation_skills"] = []
        data["performance_evidence"] = []
        data["knowledge_evidence"] = []
        data["assessment_conditions"] = []
        
        print(f"   ⚠️  Partial extraction only (unit info)")
        return data
        
    except Exception as e:
        print(f"   ❌ Minimal extraction failed: {str(e)[:100]}")
    
    # All strategies failed
    raise Exception("All extraction strategies failed")


def parse_markdown_to_structure(markdown: str) -> dict:
    """
    Parse markdown into structure (simple version).
    """
    print("   🔧 Parsing markdown...")
    
    data = {
        "unit": {},
        "elements_and_performance_criteria": [],
        "foundation_skills": [],
        "performance_evidence": [],
        "knowledge_evidence": [],
        "assessment_conditions": []
    }
    
    # Extract unit code and title from markdown
    lines = markdown.split('\n')
    for line in lines:
        if 'unit code' in line.lower():
            match = re.search(r'([A-Z]{3,}[A-Z0-9]+)', line)
            if match:
                data["unit"]["unit_code"] = match.group(1)
        
        if 'unit title' in line.lower() or (data["unit"].get("unit_code") and line.strip() and not line.startswith('#')):
            # Next non-empty line after unit code might be title
            if not data["unit"].get("unit_title") and len(line.strip()) > 10:
                data["unit"]["unit_title"] = line.strip()
    
    # For now, return partial data
    # Full markdown parsing would be complex
    print(f"   ⚠️  Markdown parsing incomplete (basic unit info only)")
    
    return data


# =====================================
# MAIN EXTRACTION FUNCTION
# =====================================

def extract_training_unit_details(state: InputState) -> OutputState:
    """
    Robust extraction with retry and fallback strategies.
    """
    print("-------------------------------------->extract uoc from code started")
    
    unit_code = state.get("uoc_code")
    extract_uoc_file_path = state.get("extract_uoc_file_path", "TempData/uoc_extraction_result.json")
    save_to_file = True
    url = f'https://training.gov.au/Training/Details/{unit_code}/unitdetails'
    
    print(f"URL: {url}")
    print(f"Unit Code: {unit_code}")
    
    try:
        # ===== STEP 1: EXTRACTION WITH RETRY =====
        print("\n🔄 Step 1: Extracting with retry logic...")
        
        data = extract_with_retry(url, max_retries=3)
        
        # ===== STEP 2: VALIDATION =====
        print("\n🔍 Step 2: Validating structure...")
        
        sections = ["performance_evidence", "knowledge_evidence", "assessment_conditions"]
        needs_fixing = []
        
        for section in sections:
            is_valid, issues = validate_structure(data, section)
            
            if is_valid:
                count = len(data.get(section, []))
                
                # Count nested
                nested = 0
                try:
                    for item in data.get(section, []):
                        if isinstance(item, dict):
                            sub_field = "sub_evidence" if section == "performance_evidence" else "sub_knowledge" if section == "knowledge_evidence" else "sub_condition"
                            for sub in item.get(sub_field, []):
                                if isinstance(sub, dict):
                                    nested += 1
                except:
                    pass
                
                print(f"   ✅ {section}: {count} items ({nested} nested)")
            else:
                print(f"   ⚠️  {section}: {', '.join(issues)}")
                needs_fixing.append(section)
        
        # ===== STEP 3: AUTO-FIX =====
        if needs_fixing:
            print("\n🔧 Step 3: Auto-fixing...")
            
            for section in needs_fixing:
                # Fix string arrays
                if section in data and data[section]:
                    first_item = data[section][0] if data[section] else None
                    if isinstance(first_item, str):
                        data = fix_string_array_to_objects(data, section)
                
                # Fix flat structures
                data = fix_flat_structure(data, section)
            
            print("\n🔍 Re-validating...")
            for section in sections:
                is_valid, _ = validate_structure(data, section)
                status = '✅' if is_valid else '⚠️'
                print(f"   {status} {section}")
        
        # ===== STEP 3.5: ENHANCE HIERARCHY FOR ALL EVIDENCE SECTIONS =====
        # Apply enhanced processing to all evidence sections
        print("\n🎯 Step 3.5: Enhancing hierarchical structure for all evidence sections...")
        
        for section in ["performance_evidence", "knowledge_evidence", "assessment_conditions"]:
            if section in data:
                data = enhance_hierarchical_structure(data, section)
        
        # ===== STEP 4: SAVE =====
        state["extracted_uoc_json_output"] = data
        
        if save_to_file:
            os.makedirs(os.path.dirname(extract_uoc_file_path), exist_ok=True)
            with open(extract_uoc_file_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            print(f"\n💾 Saved to: {extract_uoc_file_path}")
        
        # ===== STEP 5: UPDATE VALIDATOR =====
        unit_data = state["extracted_uoc_json_output"].get("unit", {})
        validator_data = {}
        
        if os.path.exists("validator.json"):
            with open("validator.json", "r", encoding="utf-8") as f:
                try:
                    validator_data = json.load(f)
                except json.JSONDecodeError:
                    validator_data = {}
        
        validator_data["uoc_extraction"] = unit_data
        
        with open("validator.json", "w", encoding="utf-8") as f:
            json.dump(validator_data, f, indent=4, ensure_ascii=False)
        
        print("\033[32m-------------------------------------->extract uoc from code completed\033[0m")
        
        # ===== STEP 6: SUMMARY =====
        print("\n📊 EXTRACTION SUMMARY:")
        print(f"   Unit: {unit_data.get('unit_code', 'N/A')} - {unit_data.get('unit_title', 'N/A')[:60]}...")
        print(f"   Elements: {len(data.get('elements_and_performance_criteria', []))}")
        print(f"   Performance Evidence: {len(data.get('performance_evidence', []))} items")
        print(f"   Knowledge Evidence: {len(data.get('knowledge_evidence', []))} items")
        print(f"   Assessment Conditions: {len(data.get('assessment_conditions', []))} items")
        print(f"   Foundation Skills: {len(data.get('foundation_skills', []))}")
        
        return state
        
    except Exception as e:
        print(f"\n❌ ERROR: {str(e)}")
        import traceback
        traceback.print_exc()
        error_msg = {"error": str(e)}
        return error_msg