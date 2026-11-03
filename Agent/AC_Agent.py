import os
import time
from openai import OpenAI
from utils.State import OutputState
from scr.prompts.prompt import ac_agent_instruction, ac_agent_prompt, validation_rules_v2
from utils.schema.ac_state import AssessmentConditionsValidation
import json
import logging
from dotenv import load_dotenv
load_dotenv()

logger = logging.getLogger(__name__)
AC_MODEL = os.getenv("OPENAI_AC_MODEL", "gpt-5.6-terra")

def ac_agent(state:OutputState)->OutputState:
    print("-------------------------------------->ac_agent started")
    if not state:
        return  None

    previous_retries = state.get("ac_agent_retries")
    retry_count = 0 if previous_retries is None else previous_retries + 1

    vector_store_id=state.get("vector_store_id")
    element_text=state.get("extracted_uoc_json_output")
    summary_report=state.get("summary_report")
    industry_context=state.get("industry_context")
    parsed_json = element_text
    element_text=parsed_json["assessment_conditions"]
    unit_text=parsed_json["unit"]

    # --- Rectification context ---
    is_rectification = state.get("is_rectification", False)
    prior_assessment = state.get("prior_assessment") or {}
    rectification_context = ""
    keep_items = []
    redo_items = []

    if is_rectification and prior_assessment and isinstance(prior_assessment, dict):
        prior_ac = prior_assessment.get("assessment_conditions_validation", [])
        NOT_MAPPED = {"partially mapped", "not mapped", "does not map", "partially maps", "doesn't map"}

        def _ac_is_partial(item):
            for key in ("assessment_instructions", "marking_guide", "assessment_instrument"):
                if item.get(key, {}).get("status", "").lower() in NOT_MAPPED:
                    return True
            return False
            
        keep_items = [i for i in prior_ac if not _ac_is_partial(i)]
        redo_items = [i for i in prior_ac if _ac_is_partial(i)]
        
        if redo_items:
            # --- FIX: Honest re-evaluation prompt, not biased toward upgrading ---
            rectification_context = f"""
=== RECTIFICATION MODE ===
You are re-evaluating specific Assessment Conditions that were previously assessed as Partially maps or Does not map.

Previously flagged items:
{json.dumps(redo_items, indent=2)}

Instructions:
- Review the updated trainer guide provided by the user.
- For each flagged item, check whether the previously identified gaps have been addressed.
- Assign status honestly based on what the updated trainer guide actually contains:
  - 'Fully mapped' ONLY if the gap is completely resolved.
  - 'Partially maps' if the gap is only partially addressed.
  - 'Does not map' if no meaningful change was made.
- Do NOT upgrade status unless the evidence in the trainer guide clearly justifies it.
- Output ONLY the JSON for these re-evaluated items.
"""
        elif keep_items:
            print("AC: All items already fully mapped. Returning prior results.")
            return {"ac_agent_output": json.dumps({"assessment_conditions_validation": keep_items})}

    # print("-------------------------------------->ac_agent element_text",element_text)
    # Initialize OpenAI client
    try:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
                return None
        client = OpenAI(api_key=api_key)
    except Exception:
        return None
    
    try:
        if not vector_store_id:
            logger.error("AC agent cannot run without a vector_store_id")
            return None

        # Build the same ordered user-message sequence previously sent to the
        # Assistants thread. Responses accepts these items directly, so this
        # invocation does not need a persisted Assistant or Conversation.
        input_messages = []

        # Inject rectification context
        if is_rectification and rectification_context:
            print("\033[36m-------------------------------------->Injecting Rectification Context (AC)...\033[0m")
            input_messages.extend([
                {"role": "user", "content": rectification_context},
                {
                    "role": "user",
                    "content": "DIRECTIVE: Target ONLY the redo items. Provide updated JSON for these items.",
                },
            ])

        # --- FIX: Scope cross-validation prompt based on mode ---
        cross_validation_prompt = """Re-validate ONLY the previously flagged Assessment Conditions provided above.
Do not evaluate or include any other assessment condition items.
Output only the final JSON for those flagged items, with no explanations.""" if is_rectification else \
"Cross check if gaps mentioned are correct and also check question and activities which are mentioned correctly and Don't include citation markers in output and provide me output in existing JSON format"

        # --- FIX: Send ALL messages first, then create ONE run ---
        target_ac = redo_items if (is_rectification and redo_items) else element_text

        # Send the same prompts together in one Responses API request.
        prompts = [
            ac_agent_prompt(elements_text=target_ac, unit_text=unit_text, summary_report=summary_report, industry_context=industry_context),
            cross_validation_prompt
        ]
        # Ruleset v2: assessment item index + client validation rules (no-op unless enabled).
        v2_rules = validation_rules_v2("ac", state.get("task_index"))
        if v2_rules:
            prompts.append(v2_rules)

        for prompt in prompts:
            input_messages.append({"role": "user", "content": prompt})

        print("\033[33m-------------------------------------->Creating AC response...\033[0m")
        response = client.responses.parse(
            model=AC_MODEL,
            reasoning={"effort": "medium"},
            instructions=ac_agent_instruction(),
            input=input_messages,
            text_format=AssessmentConditionsValidation,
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
                f"AC response did not complete (status={response.status}, details={details})"
            )

        parsed_output = response.output_parsed
        if parsed_output is None:
            print("\033[31m-------------------------------------->AC response has NO parsed output!\033[0m")
            return {"ac_agent_output": None, "ac_agent_retries": retry_count}

        # Keep the existing string contract for downstream agents and file
        # persistence while validating the response at the SDK boundary.
        raw_output = parsed_output.model_dump_json(indent=2)

        # Python-side merge for rectification
        if is_rectification and keep_items:
            print("\033[36mAC: Merging assistant response with keep_items...\033[0m")
            try:
                new_data = parsed_output.model_dump(mode="json")
                new_list = new_data["assessment_conditions_validation"]
                    
                combined = keep_items + new_list
                raw_output = json.dumps({"assessment_conditions_validation": combined}, indent=2)
                print("\033[32mAC: Merged successfully. Count:", len(combined), "\033[0m")
            except Exception as e:
                print(f"\033[31mAC: Merge failed: {e}. Returning raw.\033[0m")

        state["ac_agent_output"] = raw_output
        print("\033[34m-------------------------------------->AC_AGENT completed\033[0m")
        output = state["ac_agent_output"]
        extract_file_path = "TempData/ac_agent_output.json"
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
        return {"ac_agent_output": output, "ac_agent_retries": retry_count}
    except Exception:
        logger.exception("AC agent failed while creating or processing the response")
        return None