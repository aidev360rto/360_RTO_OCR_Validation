
import json
from firecrawl import JsonConfig, FirecrawlApp
from pydantic import BaseModel
from typing import List
import os
import dotenv
dotenv.load_dotenv()
# Initialize Firecrawl app
firecrawl_api_key = os.getenv("FIRECRAWL_API_KEY")
app = FirecrawlApp(api_key=firecrawl_api_key)
from utils.State import InputState,OutputState
from utils.State import ExtractSchema


# Create JSON config
json_config = JsonConfig(schema=ExtractSchema)

# Define the function
def extract_training_unit_details(state: InputState) -> OutputState:
    print("-------------------------------------->extract uoc from code started")
    unit_code=state.get("uoc_code")
    extract_uoc_file_path=state.get("extract_uoc_file_path","TempData/uoc_extraction_result.json")
    save_to_file=True
    url = f'https://training.gov.au/Training/Details/{unit_code}/unitdetails'
    print(url)
    try:
        result = app.scrape_url(
            url,
            formats=["json"],
            json_options=json_config,
            only_main_content=False,
            timeout=120000
        )
        data = result.json
        state["extracted_uoc_json_output"] = data
        
        # Save JSON to file if requested
        if save_to_file:
            filename = f"{extract_uoc_file_path}"
            with open(filename, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        print("\033[32m-------------------------------------->extract uoc from code completed\033[0m")
        unit_data = state["extracted_uoc_json_output"]["unit"]
        validator_data = {}
        if os.path.exists("validator.json"):
            with open("validator.json", "r", encoding="utf-8") as f:
                try:
                    validator_data = json.load(f)
                except json.JSONDecodeError:
                    validator_data = {}

        validator_data["uoc_extraction"] = unit_data
        # print("validator_data============================>",validator_data)

        with open("validator.json", "w", encoding="utf-8") as f:
            json.dump(validator_data, f, indent=4, ensure_ascii=False)
        
        return state
    except Exception as e:
        error_msg = {"error": str(e)}
        return error_msg



