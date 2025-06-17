import os   
from openai import OpenAI
from dotenv import load_dotenv
from utils.State import InputState,OutputState 

load_dotenv()


def create_vector_store_node(state: InputState) -> OutputState:
    """
    LangGraph node to create a vector store and upload files.
    
    Args:
        state: Current graph state containing file_paths and optional parameters
        
    Returns:
        Updated state with vector_store_id, status, and other results
    """
    print("-------------------------------------->TG_embedding_ai started")
    try:
        # Extract parameters from state
        file_paths = [state.get("tg_file_path")]
        store_name = state.get("store_name", "Trainer Guide")
        expiry_days = state.get("expiry_days", 2)
        
        # Validate inputs
        if not file_paths:
            return {
                "status": "error",
                "error": "No file paths provided"
            }
        
        
        # Validate file paths
        for path in file_paths:
            if not os.path.exists(path):
                return {
                    "status": "error",
                    "error": f"File not found: {path}"
                }
        
        # Initialize OpenAI client
        client = OpenAI()
        
        # Create vector store
        vector_store = client.vector_stores.create(
            name=store_name,
            expires_after={
                "anchor": "last_active_at",
                "days": expiry_days
            }
        )
        
        # Open and upload files
        file_streams = [open(path, "rb") for path in file_paths]
        
        try:
            file_batch = client.vector_stores.file_batches.upload_and_poll(
                vector_store_id=vector_store.id,
                files=file_streams
            )
            
            if file_batch.status != "completed":
                return {
                    "status": "error",
                    "error": f"Upload failed with status: {file_batch.status}",
                    "vector_store_id": vector_store.id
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
        return {
            "status": "error",
            "error": str(e)
        }



