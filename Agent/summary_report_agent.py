import os
from openai import OpenAI
from utils.State import OutputState

from dotenv import load_dotenv
load_dotenv()


def summary_agent(state: OutputState) -> OutputState:

    print("-------------------------------------->summary Agent started")
    if not state:
        return None

    vector_store_id = state.get("vector_store_id")
    extracted_uoc = state.get("extracted_uoc_json_output")

    if not vector_store_id or not extracted_uoc:
        return None

    
    

    try:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            return None
        client = OpenAI(api_key=api_key)

    except Exception as e:
        print(f"\033[31mOpenAI init failed: {str(e)}\033[0m")
        return None

    try:

        print(
            "\033[33m-------------------------------------->summary Agent processing...\033[0m")
        response = client.responses.parse(
            model="gpt-4.1",
            tools=[{
                "type": "file_search",
                "vector_store_ids": [vector_store_id],
                "max_num_results": 20
            }],
            input=f"""You are an expert in Vocational Education and Training (VET) assessment validation.  

Your task is to carefully **extract all Knowledge Questions (KQ), Practical Activities (PA), and Assessment Tasks (AT)** related to **{extracted_uoc}** from the provided Trainer/Assessor Guide.  

### Instructions  

1. Identify and extract every item exactly as written in the Guide.  
   - Knowledge Questions (KQ)  
   - Practical Activities (PA)  
   - Assessment Tasks (AT)  

2. Preserve the **original numbering** (Q1, Q2… / Activity 1, Activity 2… / Task 1, Task 2…).  
   - If numbering is missing, assign consistent sequential numbers.  
   - Do not paraphrase or invent content.  

3. Provide each extracted item with its **full description** (exact wording).  

### Output Format  

- Knowledge Questions  
  - Q1: [exact question text]  
  - Q2: [exact question text]  
  - …  

- Practical Activities  
  - Activity 1: [exact activity description]  
  - Activity 2: [exact activity description]  
  - …  

- Assessment Tasks  
  - Task 1: [exact task description]  
  - Task 2: [exact task description]  
  - …  

"""

        )

        output_json = response.output_text

        state["summary_report"] = output_json
        print(
            "\033[34m-------------------------------------->summary AGENT completed\033[0m")

        return {"summary_report": output_json}

    except Exception as e:
        print(f"\033[31mError during AC agent process: {str(e)}\033[0m")
        return None
