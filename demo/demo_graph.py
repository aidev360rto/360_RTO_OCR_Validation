"""
Demo Graph - Isolated EAPC-only LangGraph
This graph runs only the nodes required for demo preview:
1. extract_uoc - UoC section extraction
2. create_vector_store - TG embedding with OpenAI
3. summary_agent - Summary generation
4. eapc_agent - EAPC validation (demo output)

⚠️ No other agents are allowed in demo mode.
"""

from langgraph.graph import StateGraph, END, START

# Reuse existing State schemas from utils (same as main.py)
from utils.State import InputState, OutputState
from utils.Node.UoC_section_extraction import extract_uoc
from utils.Node.TG_embedding_ai import create_vector_store_node
from Agent.summary_report_agent import summary_agent
from Agent.EAPC_Agent import eapc_agent


def create_demo_graph():
    """
    Creates and compiles the demo graph with EAPC-only execution.
    
    Graph structure:
    START → extract_uoc → create_vector_store → summary_agent → eapc_agent → END
    
    Returns:
        Compiled LangGraph for demo execution
    """
    # Use same pattern as main.py (fixed for current langgraph version)
    builder = StateGraph(input=InputState, output=OutputState)
    
    # --- Nodes (EAPC-only pipeline) ---
    builder.add_node("extract_uoc", extract_uoc)
    builder.add_node("create_vector_store", create_vector_store_node)
    builder.add_node("summary_agent", summary_agent)
    builder.add_node("eapc_agent", eapc_agent)
    
    # --- Edges (Linear flow for demo - no retry logic) ---
    builder.add_edge(START, "extract_uoc")
    builder.add_edge("extract_uoc", "create_vector_store")
    builder.add_edge("create_vector_store", "summary_agent")
    builder.add_edge("summary_agent", "eapc_agent")
    builder.add_edge("eapc_agent", END)
    
    return builder.compile()


# Lazy initialization to avoid import-time compilation issues
_demo_graph = None


def get_demo_graph():
    """Get or create the demo graph instance."""
    global _demo_graph
    if _demo_graph is None:
        _demo_graph = create_demo_graph()
    return _demo_graph


def run_demo_graph(input_state: dict) -> dict:
    """
    Execute the demo graph with the given input state.
    
    Args:
        input_state: Dict with file paths and session info (InputState compatible)
        
    Returns:
        Dict with EAPC agent results
    """
    try:
        graph = get_demo_graph()
        result = graph.invoke(input_state)
        return result
    except Exception as e:
        print(f"\033[31mDemo graph execution failed: {str(e)}\033[0m")
        raise
