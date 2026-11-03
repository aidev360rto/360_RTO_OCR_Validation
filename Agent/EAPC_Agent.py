import os
import time
from openai import OpenAI
from utils.State import OutputState
from utils.schema.eapc_state import EAPCValidationSchema
from scr.prompts.prompt import EAPC_Agent_Instruction, EAPC_Agent_prompt, validation_rules_v2
import json
import logging
from dotenv import load_dotenv
load_dotenv()

logger = logging.getLogger(__name__)
EAPC_MODEL = os.getenv("OPENAI_EAPC_MODEL", "gpt-5.6-terra")

def eapc_agent(state: OutputState) -> OutputState:
    print("-------------------------------------->run_validation_mapping_tool started")
    if not state:
        return None

    previous_retries = state.get("eapc_agent_retries")
    retry_count = 0 if previous_retries is None else previous_retries + 1

    vector_store_id = state.get("vector_store_id")
    element_text = state.get("extracted_uoc_json_output")
    parsed_json = element_text
    element_text = parsed_json["elements_and_performance_criteria"]
    unit_text = parsed_json["unit"]
    summary_report=state.get("summary_report")
    industry_context=state.get("industry_context")

    # --- Rectification context ---
    is_rectification = state.get("is_rectification", False)
    prior_assessment = state.get("prior_assessment") or {}
    rectification_context = ""
    keep_items = []
    redo_items = []

    if is_rectification and prior_assessment and isinstance(prior_assessment, dict):
        prior_eapc = prior_assessment.get("validation_mapping", [])
        NOT_MAPPED = {"partially mapped", "not mapped", "does not map", "partially maps", "doesn't map"}
        
        for item in prior_eapc:
            pcs = item.get("performance_criteria", [])
            all_fully = all(
                pc.get("assessment_instructions", {}).get("status", "").lower() not in NOT_MAPPED
                and pc.get("marking_guide", {}).get("status", "").lower() not in NOT_MAPPED
                and pc.get("assessment_instrument", {}).get("status", "").lower() not in NOT_MAPPED
                and pc.get("assessment_instructions", {}).get("status", "").strip() != ""
                and pc.get("marking_guide", {}).get("status", "").strip() != ""
                and pc.get("assessment_instrument", {}).get("status", "").strip() != ""
                for pc in pcs
            ) if pcs else False
            
            if all_fully:
                keep_items.append(item)
            else:
                redo_items.append(item)
        
        if redo_items:
            rectification_context = f"""
=== RECTIFICATION MODE ===
You are re-evaluating specific elements that were previously assessed as Partially maps or Does not map.

Previously flagged elements:
{json.dumps(redo_items, indent=2)}

Instructions:
- Review the updated trainer guide provided by the user.
- For each flagged element, check whether the previously identified gaps have been addressed.
- Assign status honestly based on what the updated trainer guide actually contains:
  - 'Fully mapped' ONLY if the gap is completely resolved.
  - 'Partially maps' if the gap is only partially addressed.
  - 'Does not map' if no meaningful change was made.
- Do NOT upgrade status unless the evidence in the trainer guide clearly justifies it.
- Output ONLY the JSON for these re-evaluated elements.
"""
        elif keep_items:
            print("EAPC: All elements already fully mapped. Returning prior results.")
            return {"eapc_agent_output": json.dumps({"validation_mapping": keep_items})}

    try:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            return None
        client = OpenAI(api_key=api_key)
    except Exception:
        return None
        
    try:
        if not vector_store_id:
            logger.error("KE agent cannot run without a vector_store_id")
            return None

        # Build the same ordered user-message sequence previously sent to the
        # Assistants thread. Responses accepts these items directly, so this
        # invocation does not need a persisted Assistant or Conversation.
        input_messages = []

        # Inject rectification context
        if is_rectification and rectification_context:
            print("\033[36m-------------------------------------->Injecting Rectification Context (KE)...\033[0m")
            input_messages.extend([
                {"role": "user", "content": rectification_context},
                {
                    "role": "user",
                    "content": "DIRECTIVE: Target ONLY the redo items. Provide updated JSON for these items.",
                },
            ])


        # --- FIX: Scope cross-validation prompt based on mode ---
        cross_validation_prompt = """Re-validate ONLY the previously flagged elements provided above.
Do not evaluate or include any other elements or performance criteria.
Output only the final JSON for those flagged elements, with no explanations.""" if is_rectification else \
"""System Used: fully map, partially map, does not map

Checks to apply (only raise these as gaps if the evidence in the Trainer Guide actually supports them — do not assume they apply):
- Are practical tasks sufficiently contextualised to the client's industry/objectives? Only flag this if industry_context was provided above AND the retrieved tasks conflict with it. If no industry_context was provided, do NOT raise contextualisation as a gap.
- Do the instructions map fully, partially, or not at all to the relevant PC, PE and FS requirements of the unit? Base this strictly on what is retrieved via file search.
- Are performance checklists specific and broken down per criterion, or generic/undifferentiated?
- Are templates industry-standard and commonly used in the relevant industry, based on what is actually retrieved?

Rules:
- "Fully maps" is a valid and expected outcome. Do not default to "partially maps" or "does not map" — assign the status that the retrieved evidence actually supports.
- Every status you assign must be backed by a specific citation (document name, section, or page) from the file search results. If you cannot cite the evidence, do not assert the gap.
- Do not apply the same gap wording to multiple, unrelated criteria unless the retrieved evidence independently supports it for each one.

STRICT VALIDATION LAYER:
- Verify that the output is a VALID and COMPLETE JSON object.  
- The JSON must include a mapping for EVERY Element and EVERY Performance Criterion listed in the unit.  
- The JSON must explicitly reference all relevant Knowledge Questions and Practical Activities that align with each Performance Criterion.  
- If no relevant Knowledge Question or Activity exists, this must be noted under "gaps".  
- If any Element or Performance Criterion is missing, the output is INVALID.  
- If output is incomplete, immediately regenerate the full JSON and include ALL missing elements/criteria until the report is complete.  
- Do not output explanations, summaries, or placeholders like "repeat for other elements".  
- Only output the final complete JSON object.  
"""

        # Send the message (scoped to redo if rectification)
        target_elements = redo_items if (is_rectification and redo_items) else element_text

        # --- FIX: Send ALL messages first, then create ONE run ---
        prompts = [
            EAPC_Agent_prompt(elements_text=target_elements, unit_text=unit_text, summary_report=summary_report, industry_context=industry_context),
            cross_validation_prompt
        ]
        # Ruleset v2: assessment item index + client validation rules (no-op unless enabled).
        v2_rules = validation_rules_v2("eapc", state.get("task_index"))
        if v2_rules:
            prompts.append(v2_rules)

        for prompt in prompts:
            input_messages.append({"role": "user", "content": prompt})

        print("\033[33m-------------------------------------->Starting EAPC response...\033[0m")
        response = client.responses.parse(
            model=EAPC_MODEL,
            reasoning={"effort": "medium"},
            instructions=EAPC_Agent_Instruction(),
            input=input_messages,
            text_format=EAPCValidationSchema,
            tools=[
                {
                    "type": "file_search",
                    "vector_store_ids": [vector_store_id],
                }
            ],
            tool_choice={"type": "file_search"},
        )

        if response.status != "completed":
            details = response.error or response.incomplete_details
            raise RuntimeError(
                f"EAPC response did not complete (status={response.status}, details={details})"
            )

        parsed_output = response.output_parsed
        if parsed_output is None:
            print("\033[31m-------------------------------------->EAPC response has NO parsed output!\033[0m")
            return {"eapc_agent_output": None, "eapc_agent_retries": retry_count}

        # Keep the existing string contract for downstream agents and file
        # persistence while validating the response at the SDK boundary.
        raw_output = parsed_output.model_dump_json(indent=2)
        
        # Merge if necessary
        if is_rectification and keep_items:
            print("\033[36mEAPC: Merging assistant response with keep_items...\033[0m")
            try:
                new_data = parsed_output.model_dump(mode="json")
                new_list = new_data["validation_mapping"]
                    
                combined = keep_items + new_list
                raw_output = json.dumps({"validation_mapping": combined}, indent=2)
                print("\033[32mEAPC: Merged successfully. Count:", len(combined), "\033[0m")
            except Exception as e:
                print(f"\033[31mEAPC: Merge failed: {e}. Returning raw.\033[0m")

        state["eapc_agent_output"] = raw_output
        print("\033[34m-------------------------------------->EAPC_AGENT completed\033[0m")
        output = state["eapc_agent_output"]
        extract_file_path = "TempData/eapc_agent_output.json"
        # Save the JSON output to file
        try:
            if output:
                if isinstance(output, dict):
                    with open(extract_file_path, "w", encoding="utf-8") as f:
                        json.dump(output, f, indent=4, ensure_ascii=False)
                elif isinstance(output, str):
                    try:
                        parsed_json = json.loads(output)
                        with open(extract_file_path, "w", encoding="utf-8") as f:
                            json.dump(parsed_json, f, indent=4, ensure_ascii=False)
                        print("\033[32m-------------------------------------->json saved successfully\033[0m")
                    except json.JSONDecodeError:
                        txt_file_path = os.path.splitext(extract_file_path)[0] + ".txt"
                        with open(txt_file_path, "w", encoding="utf-8") as f:
                            f.write(output)
                        print("\033[33mOutput saved as plain text due to JSON parsing error.\033[0m")
            else:
                print("\033[31mUnsupported output type for saving\033[0m")
        except Exception as e:
            print(f"\033[31mError saving file: {str(e)}\033[0m")
        return {"eapc_agent_output": output, "eapc_agent_retries": retry_count}
    except Exception:
        logger.exception("EAPC agent failed while creating or processing the response")
        return None
# Cross check if gaps mentioned are correct and also check question and activies which are mentioned correctly