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
from utils.Node.TG_embedding_ai import create_vector_store_node
from utils.State import InputState, OutputState
from utils.Node.UoC_section_extraction import extract_uoc
from demo.demo_agents.DEMO_FS_Agent import fs_agent
from demo.demo_agents.DEMO_KE_Agent import ke_agent
from demo.demo_agents.DEMO_PE_Agent import pe_agent
from demo.demo_agents.DEMO_AC_Agent import ac_agent
from demo.demo_agents.DEMO_EAPC_Agent import eapc_agent
from Agent.CV_Agent import cv_agent
from Agent.mapping_agent import mapping_agent
from Agent.summary_report_agent import summary_agent
from demo.demo_utils import filter_uoc_data


def filter_uoc_data_node(state: OutputState) -> OutputState:
    """
    Filters the extracted_uoc_json_output to limit the number of points
    passed to the agents in the demo workflow.
    """
    uoc_data = state.get("extracted_uoc_json_output")
    state["extracted_uoc_json_output"] = filter_uoc_data(uoc_data)
    return state


def create_demo_graph():
    """
    Creates and compiles the demo graph with all agents.
    
    Graph structure:
    START → extract_uoc → filter_uoc → create_vector_store → summary_agent 
          → fs_agent → ke_agent → pe_agent → ac_agent → eapc_agent 
          → cv_agent → mapping_agent → END
    
    Returns:
        Compiled LangGraph for demo execution
    """
    builder = StateGraph(input=InputState, output=OutputState)
    
    # --- Nodes ---
    builder.add_node("extract_uoc", extract_uoc)
    builder.add_node("filter_uoc", filter_uoc_data_node)
    builder.add_node("create_vector_store", create_vector_store_node)
    builder.add_node("summary_agent", summary_agent)
    builder.add_node("fs_agent", fs_agent)
    builder.add_node("ke_agent", ke_agent)
    builder.add_node("pe_agent", pe_agent)
    builder.add_node("ac_agent", ac_agent)
    builder.add_node("eapc_agent", eapc_agent)
    builder.add_node("cv_agent", cv_agent)
    builder.add_node("mapping_agent", mapping_agent)
    
    # --- Edges (Parallel flow) ---
    builder.add_edge(START, "extract_uoc")
    builder.add_edge("extract_uoc", "filter_uoc")
    builder.add_edge("filter_uoc", "create_vector_store")
    builder.add_edge("create_vector_store", "summary_agent")
    
    # Fan-out to parallel agents
    builder.add_edge("summary_agent", "fs_agent")
    builder.add_edge("summary_agent", "ke_agent")
    builder.add_edge("summary_agent", "pe_agent")
    builder.add_edge("summary_agent", "ac_agent")
    builder.add_edge("summary_agent", "eapc_agent")
    
    # Fan-in to cv_agent (requires all above to complete)
    builder.add_edge("fs_agent", "cv_agent")
    builder.add_edge("ke_agent", "cv_agent")
    builder.add_edge("pe_agent", "cv_agent")
    builder.add_edge("ac_agent", "cv_agent")
    builder.add_edge("eapc_agent", "cv_agent")
    
    builder.add_edge("cv_agent", "mapping_agent")
    builder.add_edge("mapping_agent", END)
    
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
