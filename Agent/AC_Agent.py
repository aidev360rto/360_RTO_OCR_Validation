import os
import time
from openai import OpenAI
from utils.State import OutputState
from scr.prompts.prompt import ac_agent_instruction, ac_agent_prompt
import json
from dotenv import load_dotenv
load_dotenv()

def ac_agent(state:OutputState)->OutputState:
    print("-------------------------------------->ac_agent started")
    if not state:
        return  None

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
You are re-evaluating specific Assessment Conditions that were previously assessed as partially mapped or not mapped.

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
        # Step 1: Try to use existing assistant
        print("\033[33m-------------------------------------->Checking existing assistant...\033[0m")
        # assistant_id = "asst_fMKRMdTfzud6d5Zkmrqplbp4" Last Best Used 25-11-25
        # assistant_id = "asst_q2Un7tU9IrRazdeO85mKlInb" Best till 30-11
        # assistant_id = "asst_ganH0hSLKWJNZI3xcOgNYjJG" Best working till 12-08-2025 23:04 PM
        assistant_id = "asst_vG7eaKKZfQgGyAhEReWC5Tyv"
        try:
            assistant = client.beta.assistants.retrieve(assistant_id=assistant_id)
            print(f"\033[32mUsing existing assistant with ID: {assistant_id}\033[0m")
        except Exception:
            # If assistant doesn't exist or fails, create a new one
            print(f"\033[31mFailed to retrieve assistant with ID {assistant_id}, creating a new assistant...\033[0m")
            assistant = client.beta.assistants.create(
                name="Validation Mapping Tool - Assessment Validator(AC_Agent)",
                instructions=ac_agent_instruction(),
                model="gpt-4.1-2025-04-14",
                tools=[{"type": "file_search"}],
                
            )
            assistant_id = assistant.id
        # Step 2: Create thread with user message
        print("\033[33m-------------------------------------->Creating thread...\033[0m")
        thread = client.beta.threads.create(
            tool_resources={"file_search": {"vector_store_ids": [vector_store_id]}}
        )
        print("-------------------------------------->AC thread created", thread)
        # Inject rectification context
        if is_rectification and rectification_context:
            print("\033[36m-------------------------------------->Injecting Rectification Context (AC)...\033[0m")
            client.beta.threads.messages.create(
                thread_id=thread.id,
                role="user",
                content=rectification_context
            )
            client.beta.threads.messages.create(
                thread_id=thread.id,
                role="user",
                content="DIRECTIVE: Target ONLY the redo items. Provide updated JSON for these items."
            )

        # Build main prompt and apply typo fix
        target_ac = redo_items if (is_rectification and redo_items) else element_text
        main_prompt = ac_agent_prompt(
            elements_text=target_ac,
            unit_text=unit_text,
            summary_report=summary_report,
            industry_context=industry_context
        )
        main_prompt = main_prompt.replace("Knowledge Evidence", "Assessment Conditions")

        # --- FIX: Scope cross-validation prompt based on mode ---
        cross_validation_prompt = """Re-validate ONLY the previously flagged Assessment Conditions provided above.
Do not evaluate or include any other assessment condition items.
Output only the final JSON for those flagged items, with no explanations.""" if is_rectification else \
"Cross check if gaps mentioned are correct and also check question and activities which are mentioned correctly and Don't include citation markers in output and provide me output in existing JSON format"

        # --- FIX: Send ALL messages first, then create ONE run ---
        prompts = [main_prompt, cross_validation_prompt]
        for prompt in prompts:
            client.beta.threads.messages.create(
                thread_id=thread.id,
                role="user",
                content=prompt
            )

        # Step 3: Start a single run after all messages are sent
        print("\033[33m-------------------------------------->Starting run AC...\033[0m")
        run = client.beta.threads.runs.create(
            thread_id=thread.id,
            assistant_id=assistant_id,
        )

        # Step 4: Poll for completion
        print("\033[33m-------------------------------------->Polling for completion AC...\033[0m")
        while True:
            time.sleep(2)
            status = client.beta.threads.runs.retrieve(
                thread_id=thread.id, run_id=run.id
            )
            if status.status == "completed":
                break
            if status.status in ("failed", "cancelled", "expired"):
                print(f"\033[31m-------------------------------------->Run AC FAILED: {status.status}\033[0m")
                if status.last_error:
                    print(f"\033[31mError Details: {status.last_error.message}\033[0m")
                raise RuntimeError(f"Run failed: {status.status}")
        # Step 5: Retrieve and Merge
        all_messages = client.beta.threads.messages.list(thread_id=thread.id).data
        assistant_msgs = [m for m in all_messages if m.role == "assistant"]
        if not assistant_msgs:
            print("\033[31m-------------------------------------->No assistant message found for AC!\033[0m")
            return {"ac_agent_output": None}

        assistant_msg = assistant_msgs[0]  # Newest first
        if not assistant_msg.content:
            print("\033[31m-------------------------------------->Assistant message has NO content for AC!\033[0m")
            return {"ac_agent_output": None}

        raw_output = assistant_msg.content[0].text.value

        # Python-side merge for rectification
        if is_rectification and keep_items:
            print("\033[36mAC: Merging assistant response with keep_items...\033[0m")
            try:
                if "```json" in raw_output:
                    raw_output = raw_output.split("```json")[1].split("```")[0].strip()
                elif "```" in raw_output:
                    raw_output = raw_output.split("```")[1].split("```")[0].strip()
                
                new_data = json.loads(raw_output)
                new_list = []
                if isinstance(new_data, dict):
                    if "assessment_conditions_validation" in new_data:
                        new_list = new_data["assessment_conditions_validation"]
                elif isinstance(new_data, list):
                    new_list = new_data
                    
                combined = keep_items + new_list
                raw_output = json.dumps({"assessment_conditions_validation": combined}, indent=2)
                print("\033[32mAC: Merged successfully. Count:", len(combined), "\033[0m")
            except Exception as e:
                print(f"\033[31mAC: Merge failed: {e}. Returning raw.\033[0m")

        state["ac_agent_output"] = raw_output
        print("\033[34m-------------------------------------->AC_AGENT completed\033[0m")
        output = state["ac_agent_output"]
        
        # Step 6: Save the JSON output to file (diagnostic)
        extract_file_path = "TempData/ac_agent_output.json"
        try:
            if output:
                if isinstance(output, str):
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
        except Exception as e:
            print(f"\033[31mError saving diagnostic file: {str(e)}\033[0m")
            
        return {"ac_agent_output": output}
    except Exception as e:
        print(f"\033[31m-------------------------------------->Exception in ac_agent: {str(e)}\033[0m")
        # Return something to keep the graph moving, but mark as failure
        return {"ac_agent_output": None}
# Cross check if gaps mentioned are correct and also check question and activies which are mentioned correctly