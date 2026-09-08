import os
from openai import OpenAI
from utils.State import OutputState
from scr.prompts.prompt import pe_agent_instruction, pe_agent_prompt
from utils.schema.pe_state import PerformanceEvidenceValidation
import json
import logging
from dotenv import load_dotenv
load_dotenv()

logger = logging.getLogger(__name__)
DEMO_PE_MODEL = os.getenv("OPENAI_PE_MODEL", "gpt-5.6-terra")

def pe_agent(state: OutputState) -> OutputState:
    print("-------------------------------------->pe_agent started")
    if not state:
        return None

    previous_retries = state.get("pe_agent_retries")
    retry_count = 0 if previous_retries is None else previous_retries + 1

    vector_store_id = state.get("vector_store_id")
    summary_report = state.get("summary_report")
    industry_context = state.get("industry_context")
    element_text = state.get("extracted_uoc_json_output")

    parsed_json = element_text
    element_text = parsed_json["performance_evidence"]
    unit_text = parsed_json["unit"]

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
            logger.error("PE agent cannot run without a vector_store_id")
            return None

        # Build the ordered user-message sequence.
        # The Responses API accepts these items directly — no persisted
        # Assistant or thread is needed.
        input_messages = [
            {
                "role": "user",
                "content": pe_agent_prompt(
                    elements_text=element_text,
                    unit_text=unit_text,
                    summary_report=summary_report,
                    industry_context=industry_context,
                ),
            },
            {
                "role": "user",
                "content": """You are performing a **cross-validation** of the output from the PE agent.

Tasks:
1. **Verify Gaps** – Check if every gap mentioned in the previous output is factually correct.
2. **Verify Questions & Activities** – Ensure that all questions and activities listed are correctly matched to their relevant performance evidence.
3. **If Missing** – If the report has no questions or activities for a criterion, use the **file search tool** to locate relevant questions and activities from the Trainer Guide and include them in the output.
4. **Strict Output Format** – Output must be in the **existing JSON schema** exactly as before.
5. **Formatting Rules** – Do **not** include any citation markers like [1], (1), etc. in the output.
6. **No Invented Content** – Only use data from the provided input or file search results.
7. **Validate Every Point** – Create validation for **every single point of the UOC**, ensuring that no point is left unvalidated.
8. **Return Only JSON** – The output must be only the final validated JSON, with no explanations.
9. **Mapping Verification & Correction (MANDATORY)**
   - For every item, verify the mapping between questions/activities and the correct performance evidence criterion.
   - **If any mapping is incorrect, update it to the correct criterion using the most relevant context from the UOC PE or the Trainer Guide (via the file search tool).**
   - Do not merely flag errors; **always provide the corrected mapping**.
   - Use exact criterion IDs/titles from the UOC PE where applicable, supported by file search results for accuracy.

10. **ADDITIONAL COMPLETION RULES (MOST MANDATORY)**
   - Do NOT output placeholders such as "continue for every item", "etc.", or comments like `// ...`.
   - Do NOT summarise or instruct. Output must contain a fully expanded JSON covering **all performance evidence items**.
   - If you cannot fit all items in one pass, you must continue generating until every requirement is included.
   - The output is INVALID unless every performance evidence point from the unit is mapped in JSON.
   - The final answer must always be a **single complete JSON object**.
""",
            },
        ]

        print("\033[33m-------------------------------------->Creating PE response...\033[0m")
        response = client.responses.parse(
            model=DEMO_PE_MODEL,
            reasoning={"effort": "medium"},
            instructions=pe_agent_instruction(),
            input=input_messages,
            text_format=PerformanceEvidenceValidation,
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
                f"PE response did not complete (status={response.status}, details={details})"
            )

        parsed_output = response.output_parsed
        if parsed_output is None:
            print("\033[31m-------------------------------------->PE response has NO parsed output!\033[0m")
            return {"pe_agent_output": None, "pe_agent_retries": retry_count}

        # Keep the existing string contract for downstream agents and file
        # persistence while validating the response at the SDK boundary.
        raw_output = parsed_output.model_dump_json(indent=2)

        state["pe_agent_output"] = raw_output
        print("\033[34m-------------------------------------->PE_AGENT completed\033[0m")
        output = state["pe_agent_output"]
        extract_file_path = "TempData/pe_agent_output.json"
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
        return {"pe_agent_output": output, "pe_agent_retries": retry_count}
    except Exception:
        logger.exception("PE agent failed while creating or processing the response")
        return None