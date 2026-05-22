import os
from openai import OpenAI
from dotenv import load_dotenv
from utils.State import InputState, OutputState

load_dotenv()

def create_vector_store_node(state: InputState) -> OutputState:
    """
    LangGraph node to create a vector store with a custom chunking strategy and upload files.
    
    Args:
        state: Current graph state containing file_paths and optional parameters
        
    Returns:
        Updated state with vector_store_id, status, and other results
    """
    print("-------------------------------------->TG_embedding_ai started")
    try:
        # --- REFINED: Extract parameters from state, including new chunking settings ---
        tg_file_paths = state.get("tg_file_path")
        if isinstance(tg_file_paths, str):
            # Support semicolon-separated multi-file paths (e.g. from demo upgrade flow)
            file_paths = [p.strip() for p in tg_file_paths.split(";") if p.strip()]
        else:
            file_paths = tg_file_paths or []
        store_name = state.get("store_name", "Trainer Guide")
        expiry_days = state.get("expiry_days", 2)
        # Add chunking parameters with sensible defaults for structured documents
        max_chunk_size = state.get("max_chunk_size", 2560)
        chunk_overlap = state.get("chunk_overlap", 256)

        # --- NEW: Log the chunking strategy for clarity ---
        print(f"\033[36mUsing Chunking Strategy: Max Size = {max_chunk_size} tokens, Overlap = {chunk_overlap} tokens\033[0m")

        # Validate inputs
        if not all(file_paths):
            return {"status": "error", "error": "No file paths provided"}
        
        for path in file_paths:
            if not os.path.exists(path):
                return {"status": "error", "error": f"File not found: {path}"}
        
        # Initialize OpenAI client
        client = OpenAI()
        
        # --- REFINED: Create vector store WITH the custom chunking strategy ---
        vector_store = client.vector_stores.create(
            name=store_name,
            expires_after={"anchor": "last_active_at", "days": expiry_days},
            chunking_strategy={
                "type": "static",
                "static": {
                    "max_chunk_size_tokens": max_chunk_size,
                    "chunk_overlap_tokens": chunk_overlap,
                },
            },
        )
        
        # Open and upload files
        file_streams = [open(path, "rb") for path in file_paths]
        
        try:
            file_batch = client.vector_stores.file_batches.upload_and_poll(
                vector_store_id=vector_store.id, files=file_streams
            )
            
            if file_batch.status != "completed":
                return {
                    "status": "error",
                    "error": f"Upload failed with status: {file_batch.status}",
                    "vector_store_id": vector_store.id,
                }
            
            # Success - update state
            print("\033[32m-------------------------------------->TG_embedding_ai completed\033[0m")
            return {
                "vector_store_id": vector_store.id,
                "status": "completed",
                "error": None,
                "file_counts": dict(file_batch.file_counts) if hasattr(file_batch.file_counts, '__dict__') else None
            }
            
        finally:
            # Clean up file streams
            for stream in file_streams:
                stream.close()
                
    except Exception as e:
        return {"status": "error", "error": str(e)}