import os
import time
from openai import OpenAI
from utils.State import OutputState
from utils.schema.fs_state import FoundationSkillsMapping
from scr.prompts.prompt import fs_agent_instruction,fs_agent_prompt, validation_rules_v2
import json
import logging
from dotenv import load_dotenv
load_dotenv()

logger = logging.getLogger(__name__)
FS_MODEL = os.getenv("OPENAI_FS_MODEL", "gpt-5.6-terra")

def fs_agent(state:OutputState)->OutputState:
    print("-------------------------------------->fs_agent started")
    if not state:
        return  None

    previous_retries = state.get("fs_agent_retries")
    retry_count = 0 if previous_retries is None else previous_retries + 1


    vector_store_id=state.get("vector_store_id")
    element_text=state.get("extracted_uoc_json_output")
    summary_report=state.get("summary_report")
    industry_context=state.get("industry_context")
    parsed_json = element_text
    element_text=parsed_json["foundation_skills"]
    unit_text=parsed_json["unit"]

    # --- Rectification context ---
    is_rectification = state.get("is_rectification", False)
    prior_assessment = state.get("prior_assessment") or {}
    rectification_context = ""
    keep_items = []
    redo_items = []

    if is_rectification and prior_assessment and isinstance(prior_assessment, dict):
        prior_fs = prior_assessment.get("foundation_skills_mapping", [])
        NOT_MAPPED_STATUSES = {"partially mapped", "not mapped", "does not map", "partially maps", "doesn't map"}

        keep_items = [i for i in prior_fs if i.get("mapping_status", "").lower() not in NOT_MAPPED_STATUSES]
        redo_items = [i for i in prior_fs if i.get("mapping_status", "").lower() in NOT_MAPPED_STATUSES]
        
        if redo_items:
            rectification_context = f"""
=== RECTIFICATION MODE ===
You are re-evaluating specific Foundation Skills that were previously assessed as partially mapped or not mapped.

Previously flagged items:
{json.dumps(redo_items, indent=2)}

Instructions:
- Review the updated trainer guide provided by the user.
- For each flagged item, check whether the previously identified gaps have been addressed.
- Assign status honestly based on what the updated trainer guide actually contains:
  - 'Fully mapped' ONLY if the gap is completely resolved.
  - 'Partially mapped' if the gap is only partially addressed.
  - 'Not mapped' if no meaningful change was made.
- Do NOT upgrade status unless the evidence in the trainer guide clearly justifies it.
- Output ONLY the JSON for these re-evaluated items.
"""
        elif keep_items:
            print("FS: All items already fully mapped. Returning prior results.")
            return {"fs_agent_output": json.dumps({"foundation_skills_mapping": keep_items})}

    # print("-------------------------------------->fs_agent element_text",element_text)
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
            logger.error("FS agent cannot run without a vector_store_id")
            return None

        # Build the same ordered user-message sequence previously sent to the
        # Assistants thread. Responses accepts these items directly, so this
        # invocation does not need a persisted Assistant or Conversation.
        input_messages = []

        # Inject rectification context
        if is_rectification and rectification_context:
            print("\033[36m-------------------------------------->Injecting Rectification Context (FS)...\033[0m")
            input_messages.extend([
                {"role": "user", "content": rectification_context},
                {
                    "role": "user",
                    "content": "DIRECTIVE: Target ONLY the redo items. Provide updated JSON for these items.",
                },
            ])

        # --- FIX: Scope cross-validation prompt based on mode ---
        cross_validation_prompt = """Re-validate ONLY the previously flagged Foundation Skills provided above.
Do not evaluate or include any other foundation skills.
Output only the final JSON for those flagged items, with no explanations.""" if is_rectification else \
"Cross check if gaps mentioned are correct and also check question and activities which are mentioned correctly and Don't include citation markers in output and provide me output in existing json format"

        # Send the message (scoped to redo if rectification)
        target_fs = redo_items if (is_rectification and redo_items) else element_text

        # --- FIX: Send ALL messages first, then create ONE run ---
        prompts = [
            fs_agent_prompt(elements_text=target_fs, unit_text=unit_text, summary_report=summary_report, industry_context=industry_context),
            cross_validation_prompt
        ]
        # Ruleset v2: assessment item index + client validation rules (no-op unless enabled).
        v2_rules = validation_rules_v2("fs", state.get("task_index"))
        if v2_rules:
            prompts.append(v2_rules)

        for prompt in prompts:
            input_messages.append({"role": "user", "content": prompt})

        # Step 3: Start a single run after all messages are sent
        print("\033[33m-------------------------------------->Starting run FS...\033[0m")
        response = client.responses.parse(
            model=FS_MODEL,
            instructions=fs_agent_instruction(),
            input=input_messages,
            text_format=FoundationSkillsMapping,
            tools=[
                {
                    "type": "file_search",
                    "vector_store_ids": [vector_store_id],
                }
            ],
            tool_choice={"type": "file_search"},
        )

        # Step 4: Poll for completion
        if response.status != "completed":
            details = response.error or response.incomplete_details
            raise RuntimeError(
                f"FS response did not complete (status={response.status}, details={details})"
            )

        parsed_output = response.output_parsed
        if parsed_output is None:
            print("\033[31m-------------------------------------->FS response has NO parsed output!\033[0m")
            return {"fs_agent_output": None, "fs_agent_retries": retry_count}


        raw_output = parsed_output.model_dump_json(indent=2)


        # Python-side merge for rectification
        if is_rectification and keep_items:
            print("\033[36mFS: Merging assistant response with keep_items...\033[0m")
            try:
                new_data = parsed_output.model_dump(mode="json")
                new_list = new_data["foundation_skills_mapping"]
                    
                combined = keep_items + new_list
                raw_output = json.dumps({"foundation_skills_mapping": combined}, indent=2)
                print("\033[32mFS: Merged successfully. Count:", len(combined), "\033[0m")
            except Exception as e:
                print(f"\033[31mFS: Merge failed: {e}. Returning raw.\033[0m")

        state["fs_agent_output"] = raw_output
        print("\033[34m-------------------------------------->FS_AGENT completed\033[0m")
        output = state["fs_agent_output"]
        extract_file_path = "TempData/fs_agent_output.json"
        # Step 6: Save the JSON output to file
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
        return {"fs_agent_output": output, "fs_agent_retries": retry_count}
    except Exception:
        logger.exception("FS agent failed while creating or processing the response")
        return None
# Cross check if gaps mentioned are correct and also check question and activies which are mentioned correctly    