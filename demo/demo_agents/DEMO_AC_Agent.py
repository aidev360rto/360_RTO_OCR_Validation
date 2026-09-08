import os
from openai import OpenAI
from utils.State import OutputState
from scr.prompts.prompt import ac_agent_instruction, ac_agent_prompt
from utils.schema.ac_state import AssessmentConditionsValidation
import json
import logging
from dotenv import load_dotenv
load_dotenv()

logger = logging.getLogger(__name__)
DEMO_AC_MODEL = os.getenv("OPENAI_AC_MODEL", "gpt-5.6-terra")

def ac_agent(state: OutputState) -> OutputState:
    print("-------------------------------------->ac_agent started")
    if not state:
        return None

    previous_retries = state.get("ac_agent_retries")
    retry_count = 0 if previous_retries is None else previous_retries + 1

    vector_store_id = state.get("vector_store_id")
    element_text = state.get("extracted_uoc_json_output")
    summary_report = state.get("summary_report")
    industry_context = state.get("industry_context")

    parsed_json = element_text
    element_text = parsed_json["assessment_conditions"]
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
            logger.error("AC agent cannot run without a vector_store_id")
            return None

        # Build the ordered user-message sequence.
        # The Responses API accepts these items directly — no persisted
        # Assistant or thread is needed.
        input_messages = [
            {
                "role": "user",
                "content": ac_agent_prompt(
                    elements_text=element_text,
                    unit_text=unit_text,
                    summary_report=summary_report,
                    industry_context=industry_context,
                ),
            },
            {
                "role": "user",
                "content": (
                    "Cross check if gaps mentioned are correct and also check question and "
                    "activities which are mentioned correctly and Don't include citation markers "
                    "in output and provide me output in existing JSON format"
                ),
            },
        ]

        print("\033[33m-------------------------------------->Creating AC response...\033[0m")
        response = client.responses.parse(
            model=DEMO_AC_MODEL,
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