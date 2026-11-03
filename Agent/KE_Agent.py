import os
from openai import OpenAI
from utils.State import OutputState
from utils.schema.ke_state import KnowledgeEvidenceValidation
from scr.prompts.prompt import ke_agent_instruction, ke_agent_prompt, validation_rules_v2
import json
import logging
from dotenv import load_dotenv
load_dotenv()

logger = logging.getLogger(__name__)
KE_MODEL = os.getenv("OPENAI_KE_MODEL", "gpt-5.6-terra")

def ke_agent(state:OutputState)->OutputState:
    print("-------------------------------------->ke_agent started")
    if not state:
        return  None

    # First call reports retry 0; each graph retry advances this value. The
    # existing route_agent_response/MAX_RETRIES service reads it from state.
    previous_retries = state.get("ke_agent_retries")
    retry_count = 0 if previous_retries is None else previous_retries + 1

    vector_store_id=state.get("vector_store_id")
    element_text=state.get("extracted_uoc_json_output")
    summary_report=state.get("summary_report")
    industry_context=state.get("industry_context")
    parsed_json = element_text
    element_text=parsed_json["knowledge_evidence"]
    unit_text=parsed_json["unit"]

    # --- Rectification context ---
    is_rectification = state.get("is_rectification", False)
    prior_assessment = state.get("prior_assessment") or {}
    rectification_context = ""
    keep_items = []
    redo_items = []

    if is_rectification and prior_assessment and isinstance(prior_assessment, dict):
        prior_ke = prior_assessment.get("knowledge_evidence_validation", [])
        NOT_MAPPED = {"partially mapped", "not mapped", "does not map", "partially maps", "doesn't map"}

        def _ke_is_partial(item):
            for key in ("assessment_instructions", "marking_guide", "assessment_instrument"):
                if item.get(key, {}).get("status", "").lower() in NOT_MAPPED:
                    return True
            return False
            
        keep_items = [i for i in prior_ke if not _ke_is_partial(i)]
        redo_items = [i for i in prior_ke if _ke_is_partial(i)]
        
        if redo_items:
            rectification_context = f"""
=== RECTIFICATION MODE ===
You are re-evaluating specific elements that were previously assessed as partially mapped or not mapped.

Previously flagged elements:
{json.dumps(redo_items, indent=2)}

Instructions:
- Review the updated trainer guide provided by the user.
- For each flagged element, check whether the previously identified gaps have been addressed.
- Assign status honestly based on what the updated trainer guide actually contains:
  - 'Fully mapped' ONLY if the gap is completely resolved.
  - 'Partially mapped' if the gap is only partially addressed.
  - 'Does Not map' if no meaningful change was made.
- Do NOT upgrade status unless the evidence in the trainer guide clearly justifies it.
- Output ONLY the JSON for these re-evaluated elements.
"""
        elif keep_items:
            print("KE: All items already fully mapped. Returning prior results.")
            return {
                "ke_agent_output": json.dumps({"knowledge_evidence_validation": keep_items}),
                "ke_agent_retries": retry_count,
            }

    # print("-------------------------------------->ke_agent element_text",element_text)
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
        cross_validation_prompt = """Re-validate ONLY the previously flagged items provided above.
Do not evaluate or include any other knowledge evidence points.
Output only the final JSON for those flagged items, with no explanations.""" if is_rectification else \
"""You are the **Cross-Validation Agent** for Knowledge Evidence (KE).

## Your Tasks
1. **Gap Validation**
   - Cross-check whether all gaps reported by the KE agent are factually correct.

2. **Questions & Activities Validation**
   - Verify that all listed questions and activities are correctly matched to their relevant knowledge evidence criterion.
   - **If any mapping is incorrect, update it to the correct KE criterion using the most relevant context from the UOC KE or the Trainer Guide (via the file search tool).**

3. **Fill Missing Data**
   - If a criterion has no questions or activities, use the **file search tool** to locate relevant items from the Trainer Guide and include them.

4. **Validate All Points**
   - Create validation for **every single knowledge evidence point in the UOC**. **Do not skip any item.**

## Output Rules
- Output **only** in the existing JSON schema (exact field names/structure as previously used).
- The JSON must be **complete** and **fully expanded** for all KE items.
- **No invented content**: use only the provided inputs or file search results.
- **No placeholders** (e.g., "etc.", "continue for every item", comments, or dummy text).
- **No explanations, summaries, or instructions** outside the JSON.
- **No citation markers** such as [1], (1), etc.
- The output is **invalid** unless it is a **single, complete JSON object** covering **every knowledge evidence point** with any incorrect mappings already corrected.

## Final Rule
Return **only** the final validated JSON object—nothing else.
"""

        # Send the message (scoped to redo if rectification)
        target_ke = redo_items if (is_rectification and redo_items) else element_text

        # Send the same prompts together in one Responses API request.
        prompts = [
            ke_agent_prompt(elements_text=target_ke, unit_text=unit_text, summary_report=summary_report, industry_context=industry_context),
            cross_validation_prompt
        ]
        # Ruleset v2: assessment item index + client validation rules (no-op unless enabled).
        v2_rules = validation_rules_v2("ke", state.get("task_index"))
        if v2_rules:
            prompts.append(v2_rules)

        for prompt in prompts:
            input_messages.append({"role": "user", "content": prompt})

        print("\033[33m-------------------------------------->Creating KE response...\033[0m")
        response = client.responses.parse(
            model=KE_MODEL,
            reasoning={"effort": "medium"},
            instructions=ke_agent_instruction(),
            input=input_messages,
            text_format=KnowledgeEvidenceValidation,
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
                f"KE response did not complete (status={response.status}, details={details})"
            )

        parsed_output = response.output_parsed
        if parsed_output is None:
            print("\033[31m-------------------------------------->KE response has NO parsed output!\033[0m")
            return {"ke_agent_output": None, "ke_agent_retries": retry_count}

        # Keep the existing string contract for downstream agents and file
        # persistence while validating the response at the SDK boundary.
        raw_output = parsed_output.model_dump_json(indent=2)

        # Python-side merge for rectification
        if is_rectification and keep_items:
            print("\033[36mKE: Merging assistant response with keep_items...\033[0m")
            try:
                new_data = parsed_output.model_dump(mode="json")
                new_list = new_data["knowledge_evidence_validation"]
                    
                combined = keep_items + new_list
                raw_output = json.dumps({"knowledge_evidence_validation": combined}, indent=2)
                print("\033[32mKE: Merged successfully. Count:", len(combined), "\033[0m")
            except Exception as e:
                print(f"\033[31mKE: Merge failed: {e}. Returning raw.\033[0m")

        state["ke_agent_output"] = raw_output
        print("\033[34m-------------------------------------->KE_AGENT completed\033[0m")
        output = state["ke_agent_output"]
        extract_file_path = "TempData/ke_agent_output.json"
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
        return {"ke_agent_output": output, "ke_agent_retries": retry_count}
    except Exception:
        logger.exception("KE agent failed while creating or processing the response")
        return None
