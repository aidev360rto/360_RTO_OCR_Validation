import os
import json
import pdfplumber
import pytesseract
from dotenv import load_dotenv
import tempfile
import re
from openai import OpenAI

from scr.prompts.prompt import uoc_extraction_result_prompt
from utils.State import InputState,OutputState
import docx
from docx2pdf import convert
import tempfile
import os
# Set Tesseract path
pytesseract.pytesseract.tesseract_cmd = r"C:/Program Files/Tesseract-OCR/tesseract.exe"

# Load environment variables
load_dotenv()


# File Loader Node with Docs to pdf converter and ocr extraction text
def file_loader_node(state: InputState) -> OutputState:     
    """
    Extracts text content from a file specified in the given state object and 
    updates the state with the extracted text.  
    Supported file types:
    - PDF: Extracts text using OCR with pytesseract on all pages.
    - DOCX: Converts to PDF first, then extracts text using OCR with pytesseract.
    - TXT: Reads plain text files.
    Args:
        state (InputState): A InputState object containing the file path.
    Returns:
        OutputState: The updated state object with extracted text.
    """
    file_path = state.get("uoc_file_path")
    ext = os.path.splitext(file_path)[1].lower()
    full_text = ""

    try:
        if ext == ".pdf":
            with pdfplumber.open(file_path) as pdf:
                for page in pdf.pages:
                    try:
                        # Convert page to image and use OCR
                        image = page.to_image(resolution=200).original
                        ocr_text = pytesseract.image_to_string(image)
                        full_text += ocr_text + "/n"
                    except Exception:
                        continue
        elif ext == ".docx":
            # Extract text directly from DOCX
            try:
                # doc = docx.Document(file_path)
                # for para in doc.paragraphs:
                #     full_text += para.text + "\n"
                with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as temp_pdf:
                    temp_pdf_path = temp_pdf.name
                convert(file_path, temp_pdf_path)

                # Now process the PDF with OCR
                with pdfplumber.open(temp_pdf_path) as pdf:
                    for page in pdf.pages:
                        try:
                            # Convert page to image and use OCR
                            image = page.to_image(resolution=200).original
                            ocr_text = pytesseract.image_to_string(image)
                            full_text += ocr_text + "\n"
                        except Exception:
                            continue
                if os.path.exists(temp_pdf_path):
                    os.unlink(temp_pdf_path)
            except Exception as e:
                full_text += f"ERROR: {str(e)}"
        elif ext == ".txt":
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                full_text = f.read()
        else:
            raise ValueError(f"Unsupported file type: {ext}")

    except Exception as e:
        full_text = f"ERROR: {str(e)}"

    print("-------------------------------------->file loaded")

    # Update the state object directly
    state["extracted_uoc_text"] = full_text
    print("-------------------------------------->,full_text",full_text)
    return state

# UoC Section Extraction Node with OpenAI API


def extract_uoc_sections_from_file(state: OutputState) -> OutputState:
    """Extract structured UoC data using OpenAI from extracted text."""
    extracted_uoc_text=state.get("extracted_uoc_text")

    # Check if extracted_text exists and is not empty
    if not extracted_uoc_text or extracted_uoc_text.startswith("ERROR:"):
        print("No valid extracted text found")
        state["extracted_uoc_json_output"] = json.dumps(
            {"error": "No valid text extracted from file"})
        return state

    prompt = uoc_extraction_result_prompt()

    try:
        client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": prompt},
                {"role": "user", "content": extracted_uoc_text}
            ]
        )

        print("-------------------------------------->OpenAI API called successfully")
        extracted_json = response.choices[0].message.content.strip()
        # print(f"Extracted JSON: {extracted_json}")

        # Store the JSON response
        extracted_json = re.sub(
            r'```(?:json)?\s*|\s*```$', '', extracted_json.strip())
        state["extracted_uoc_json_output"] = extracted_json

    except Exception as e:
        print(f"Error calling OpenAI API: {str(e)}")
        state["extracted_uoc_json_output"] = json.dumps(
            {"error": f"OpenAI API error: {str(e)}"})

    return state

# Main function to extract UoC sections and save to file


def extract_uoc(state: InputState) -> OutputState:
    """Main function to extract UoC sections and save to file."""
    extract_uoc_file_path=state.get("extract_uoc_file_path","ATV5/TempData/uoc_extraction_result.json")
    if extract_uoc_file_path is None:
        extract_uoc_file_path="TempData/uoc_extraction_result.json"
    # Call the extraction function and update state
    state = file_loader_node(state)
    state = extract_uoc_sections_from_file(state)
    extracted_uoc_json_output=state.get("extracted_uoc_json_output")

    # Save the JSON output to file
    try:
        # Parse the JSON string to ensure it's valid JSON before saving
        if extracted_uoc_json_output:
            # If the json_output is already a string (from OpenAI), try to parse and re-dump for formatting
            try:
                parsed_json = json.loads(extracted_uoc_json_output)
                with open(extract_uoc_file_path, "w", encoding="utf-8") as f:
                    json.dump(parsed_json, f, indent=4, ensure_ascii=False)
            except json.JSONDecodeError:
                # If it's not valid JSON, save as plain text
                with open(extract_uoc_file_path, "w", encoding="utf-8") as f:
                    f.write(extracted_uoc_json_output)
                print("Output saved as text file due to JSON parsing error")
        else:
            print("No JSON output to save")

    except Exception as e:
        print(f"Error saving file: {str(e)}")

    print("-------------------------------------->uoc extraction completed")    

    return state
