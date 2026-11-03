import os
from openai import OpenAI
from utils.State import OutputState
from utils.Node.UoC_section_extraction import extract_text_from_docx
from utils.task_index import build_task_index, ruleset_v2_enabled
from utils.Tools import normalize_trainer_guide_paths

from dotenv import load_dotenv
load_dotenv()


def summary_agent(state: OutputState) -> OutputState:

    print("-------------------------------------->summary Agent started")
    if not state:
        return None
    
    file_paths = state.get("tg_file_path") or []
    if isinstance(file_paths, str):
        # Support semicolon-separated multi-file paths (e.g. from demo upgrade flow)
        file_paths = [p.strip() for p in file_paths.split(";") if p.strip()]
    vector_store_id = state.get("vector_store_id")
    extracted_uoc = state.get("extracted_uoc_json_output")

    if not vector_store_id or not extracted_uoc:
        return None

    # Ruleset v2: deterministic index of every activity/task/checklist, shared by all agents.
    task_index = None
    if ruleset_v2_enabled():
        task_index = build_task_index(normalize_trainer_guide_paths(file_paths) or file_paths)
        item_count = sum(len(d.get("items") or []) for d in task_index.get("documents") or [])
        print(f"\033[34mTask index: {item_count} assessment items indexed\033[0m")

    
    

    try:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            return None
        client = OpenAI(api_key=api_key)

    except Exception as e:
        print(f"\033[31mOpenAI init failed: {str(e)}\033[0m")
        return None

    try:

        
        # Summarise every uploaded document (e.g. Assessor Workbook AND Assessment
        # Matrix); reading only the first file let the Matrix stand in for the workbook.
        print("\033[34mProcessing DOCX file(s)...\033[0m")
        sections = []
        for file_path in file_paths:
            try:
                text = extract_text_from_docx(file_path)
            except Exception as e:
                print(f"\033[31mSummary agent could not read {file_path}: {str(e)}\033[0m")
                continue
            if len(file_paths) > 1:
                text = f"=== Document: {os.path.basename(file_path)} ===\n{text}"
            sections.append(text)
        if not sections:
            return None
        data = "\n\n".join(sections)

        print(
            "\033[33m-------------------------------------->summary Agent processing...\033[0m")
        response = client.responses.create(
            model="gpt-5.6-luna",
            input=[
                {"role": "system", "content":"""You are an expert in extracting assessment information from training documents. "
            "Your task is to identify and list all knowledge assessment questions and practical "
            "assessment tasks in the document exactly as they appear, preserving numbering (Q1, Q2… / Task 1, Task 2…) and also provide workplace simulated scenarios. "
            "At the end, provide the total count of knowledge questions and practical tasks separately."""},
                {"role": "user", "content": f"Extract all knowledge assessment questions and practical assessment tasks from this document:\n{data}"}
            ]
        )
        output_json =  response.output_text
        state["summary_report"] = output_json
        
        # print(f"output_json: {output_json}")

    
        print(
            "\033[34m-------------------------------------->summary AGENT completed\033[0m")

        return {"summary_report": output_json, "task_index": task_index}

    except Exception as e:
        print(f"\033[31mError during Summary agent process: {str(e)}\033[0m")
        return {"task_index": task_index} if task_index else None