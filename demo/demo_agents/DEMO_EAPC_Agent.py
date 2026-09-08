import os
from openai import OpenAI
from utils.State import OutputState
from scr.prompts.prompt import EAPC_Agent_Instruction, EAPC_Agent_prompt
from utils.schema.eapc_state import EAPCValidationSchema
import json
import logging
from dotenv import load_dotenv
load_dotenv()

logger = logging.getLogger(__name__)
DEMO_EAPC_MODEL = os.getenv("OPENAI_EAPC_MODEL", "gpt-5.6-terra")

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
    summary_report = state.get("summary_report")
    industry_context = state.get("industry_context")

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
            logger.error("EAPC agent cannot run without a vector_store_id")
            return None

        # Build the ordered user-message sequence.
        # The Responses API accepts these items directly — no persisted
        # Assistant or thread is needed.
        input_messages = [
            {
                "role": "user",
                "content": EAPC_Agent_prompt(
                    elements_text=element_text,
                    unit_text=unit_text,
                    summary_report=summary_report,
                    industry_context=industry_context,
                ),
            },
            {
                "role": "user",
                "content": """System Used: fully map, partially map, does not map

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
""",
            },
        ]

        print("\033[33m-------------------------------------->Starting EAPC response...\033[0m")
        response = client.responses.parse(
            model=DEMO_EAPC_MODEL,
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

        state["eapc_agent_output"] = raw_output
        print("\033[34m-------------------------------------->run_validation_mapping_tool completed\033[0m")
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