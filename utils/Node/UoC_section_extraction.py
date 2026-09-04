import os
import json
import pdfplumber
import pytesseract
from dotenv import load_dotenv
import re
import subprocess
from openai import OpenAI
from langchain_community.document_loaders import PyPDFLoader
import docx
from docx2pdf import convert

# Set Tesseract path
pytesseract.pytesseract.tesseract_cmd = r"Tesseract-OCR\tesseract.exe"

# Load environment variables
load_dotenv()
from scr.prompts.prompt import uoc_extraction_result_prompt
from utils.State import InputState, OutputState
from utils.Node.UoC_code_section import extract_training_unit_details
from utils.State import ExtractSchema


def convert_docx_to_pdf_libreoffice(input_docx_path):
    """
    Convert a DOCX file to PDF using LibreOffice CLI on Windows and return the PDF path.
    """
    if not os.path.exists(input_docx_path):
        raise FileNotFoundError(f"{input_docx_path} does not exist.")

    # Path to LibreOffice on Windows (adjust if installed elsewhere)
    libreoffice_path = r"/usr/bin/soffice"

    try:
        subprocess.run([
            libreoffice_path,
            "--headless",
            "--convert-to", "pdf",
            "--outdir", os.path.dirname(input_docx_path),
            input_docx_path
        ], check=True)

        # Construct output PDF path
        pdf_path = os.path.splitext(input_docx_path)[0] + ".pdf"
        return pdf_path

    except subprocess.CalledProcessError as e:
        raise RuntimeError(f"LibreOffice conversion failed: {e}")

def extract_text_from_docx(input_docx_path, delete_pdf=True):
    """
    Converts DOCX to PDF and extracts all text using LangChain's PyPDFLoader.
    Optionally deletes the PDF after processing.
    """
    pdf_path = convert_docx_to_pdf_libreoffice(input_docx_path)

    loader = PyPDFLoader(pdf_path)
    pages = loader.load()
    full_text = "\n".join([page.page_content for page in pages])

    if delete_pdf and os.path.exists(pdf_path):
        os.remove(pdf_path)

    return full_text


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
            # First try to extract text directly from PDF
            try:
                with pdfplumber.open(file_path) as pdf:
                    for page in pdf.pages:
                        try:
                            # Try to extract text directly first
                            loader = PyPDFLoader(file_path)
                            if loader:
                                pages = loader.load()
                                full_text = "\n".join([page.page_content for page in pages])
                            else:
                                # Fall back to OCR if no text found
                                image = page.to_image(resolution=200).original
                                ocr_text = pytesseract.image_to_string(image)
                                full_text += ocr_text + "\n"
                        except Exception as e:
                            print(f"\033[31mError processing page: {str(e)}\033[0m")
                            continue
            except Exception as e:
                print(f"\033[31mError with pdfplumber: {str(e)}\033[0m")
                # Fallback to PyPDFLoader
                # full_text = load_text_from_docx_pdf(file_path)
                
        elif ext in [".docx", ".doc"]:
            print("\033[34mProcessing DOCX file...\033[0m")
            full_text = extract_text_from_docx(file_path)

        elif ext == ".txt":
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                full_text = f.read()
        else:
            raise ValueError(f"Unsupported file type: {ext}")

    except Exception as e:
        full_text = f"ERROR: {str(e)}"

    print("\033[32m-------------------------------------->file loaded\033[0m")

    # Update the state object directly
    state["extracted_uoc_text"] = full_text
    print("\033[32m-------------------------------------->,full_text",full_text[:100])
    return state

# UoC Section Extraction Node with OpenAI API


def _strip_leading_clause_number(text) -> str:
    """Normalise a clause for comparison by removing any leading number
    (e.g. '1 ', '1. ', '2.3) ') and trailing punctuation."""
    return re.sub(r"^\s*\d+(\.\d+)*[\.\)]?\s*", "", str(text or "")).strip().rstrip(".").lower()


def _drop_element_heading_duplicates(uoc_json) -> int:
    """
    Some source layouts cause the Element heading to be emitted again as the
    first Performance Criterion. That shifts every real PC down one slot, so
    all downstream mapping cites the wrong criterion number. Drop that first
    entry when it duplicates its own Element text. Returns how many removed.
    """
    removed = 0
    if not isinstance(uoc_json, dict):
        return removed
    for element in uoc_json.get("elements_and_performance_criteria") or []:
        if not isinstance(element, dict):
            continue
        pcs = element.get("performance_criteria")
        if not isinstance(pcs, list) or not pcs:
            continue
        if _strip_leading_clause_number(pcs[0]) == _strip_leading_clause_number(element.get("element")):
            pcs.pop(0)
            removed += 1
    return removed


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
    if state.get("is_demo"):
        prompt += "\n\nCRITICAL: You are in DEMO MODE. ONLY extract the first 1 Element and exactly 2 items for each other category (Foundation Skills, Performance Evidence, Knowledge Evidence, Assessment Conditions). DO NOT extract more."

    try:
        client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
        response = client.beta.chat.completions.parse(
            model="gpt-5.4-mini-2026-03-17",
            messages=[
                {"role": "system", "content": prompt},
                {"role": "user", "content": extracted_uoc_text}
            ], response_format=ExtractSchema
        )

        print("\033[32m-------------------------------------->OpenAI API called successfully\033[0m")
        # print("-------------------------------------->response",response)
        extracted_json = response.choices[0].message.content.strip()
    
        print("\033[32m-------------------------------------->json schema extracted\033[0m")

        # # Store the JSON response
        # extracted_json = re.sub(
        #     r'```(?:json)?\s*|\s*```$', '', extracted_json.strip())
        # extracted_json = json.loads(extracted_json)
        state["extracted_uoc_json_output"] = json.loads(extracted_json)

        # Guard: drop any Element heading that was also emitted as its own
        # first Performance Criterion (shifts every real PC down one slot).
        # Never fatal - the extraction result is kept as-is if this fails.
        try:
            removed = _drop_element_heading_duplicates(state["extracted_uoc_json_output"])
            if removed:
                print(f"\033[33m--------------------------------------> removed {removed} duplicated element heading(s) from performance_criteria\033[0m")
        except Exception as dedupe_error:
            print(f"\033[33mPC de-duplication skipped: {dedupe_error}\033[0m")

    except Exception as e:
        print(f"\033[31mError calling OpenAI API: {str(e)}\033[0m")
        state["extracted_uoc_json_output"] = json.dumps(
            {"error": f"OpenAI API error: {str(e)}"})

    return state

# Main function to extract UoC sections and save to file


def extract_uoc(state: InputState) -> OutputState:
    """Main function to extract UoC sections and save to file."""
    uoc_code=state.get("uoc_code")
    extract_uoc_file_path=state.get("extract_uoc_file_path","./TempData/uoc_extraction_result.json")

    if extract_uoc_file_path is None:
        extract_uoc_file_path="TempData/uoc_extraction_result.json"

    # ── RECTIFICATION SHORTCUT ──────────────────────────────────────────────
    # If extracted_uoc_json_output is already populated (pre-loaded from the
    # prior document's stored UOC extraction), skip re-scraping entirely.
    # Re-scraping via Firecrawl would overwrite the known-good data with
    # potentially different/incomplete content from training.gov.au.
    existing_uoc = state.get("extracted_uoc_json_output")
    if existing_uoc and isinstance(existing_uoc, dict) and existing_uoc.get("unit"):
        print("\033[36m-------------------------------------->"
              "extract_uoc: existing extracted_uoc_json_output found, skipping re-extraction\033[0m")
        unit_data = existing_uoc.get("unit", {})
        if not state.get("uoc_title"):
            state["uoc_title"] = unit_data.get("unit_title")
        if not state.get("uoc_code"):
            state["uoc_code"] = unit_data.get("unit_code")
        return state
    # ────────────────────────────────────────────────────────────────────────

    # Call the extraction function and update state


    if uoc_code is None:        
        state = file_loader_node(state)
        state = extract_uoc_sections_from_file(state)
        extracted_uoc_json_output=state.get("extracted_uoc_json_output")
        # Save the JSON output to file
        try:
            if extracted_uoc_json_output:
                if isinstance(extracted_uoc_json_output, dict):
                    # It's already a dict, save as JSON
                    with open(extract_uoc_file_path, "w", encoding="utf-8") as f:
                        json.dump(extracted_uoc_json_output, f, indent=4, ensure_ascii=False)

                elif isinstance(extracted_uoc_json_output, str):
                    try:
                        # Try to parse string to dict
                        parsed_json = json.loads(extracted_uoc_json_output)
                        with open(extract_uoc_file_path, "w", encoding="utf-8") as f:
                            json.dump(parsed_json, f, indent=4, ensure_ascii=False)
                        print("\033[32m-------------------------------------->json saved successfully\033[0m")    
                    except json.JSONDecodeError:
                        # If it's not a valid JSON string, save as plain text
                        txt_file_path = os.path.splitext(extract_uoc_file_path)[0] + ".txt"
                        with open(txt_file_path, "w", encoding="utf-8") as f:
                            f.write(extracted_uoc_json_output)
                        print("\033[33mOutput saved as plain text due to JSON parsing error.\033[0m")
            else:
                print("\033[31mUnsupported output type for saving\033[0m")
        except Exception as e:
            print(f"\033[31mError saving file: {str(e)}\033[0m")

        print("\033[32m-------------------------------------->uoc extraction completed\033[0m")    
        # Extract the "unit" key
        unit_data = state["extracted_uoc_json_output"]["unit"]
        unit_data = state["extracted_uoc_json_output"].get("unit", {})
        # Capture unit title for downstream persistence (documents.uoc_title)
        state["uoc_title"] = unit_data.get("unit_title")
        # Capture unit code for downstream persistence (documents.uoc_code)
        state["uoc_code"] = unit_data.get("unit_code")

        return state

    else:   
        state = extract_training_unit_details(state)
        print("\033[32m-------------------------------------->uoc extraction completed\033[0m") 
        return state
