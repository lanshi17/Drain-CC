"""
Claude Code LLM Orchestration Flow as LangGraph State Graph

This implements the core ReAct loop + multi-agent orchestration pattern
from Claude Code as a LangGraph workflow.
"""

from typing import TypedDict, Annotated, Literal, Optional
from typing_extensions import NotRequired
from operator import add
from langchain_core.messages import BaseMessage, AIMessage, HumanMessage, ToolMessage
from langgraph.graph import StateGraph, START, END
from langgraph.types import Command, Send
from langgraph.prebuilt import ToolNode, create_react_agent

# ==========================================
# State Definitions
# ==========================================

class ClaudeCodeState(TypedDict):
    """
    Core state for Claude Code's ReAct loop
    """
    # Conversation history
    messages: Annotated[list[BaseMessage], add]
    
    # Current user input
    user_input: str
    
    # System prompt parts (dynamically built)
    system_prompt_parts: dict
    
    # Tool execution
    tool_calls: list[dict]
    tool_results: Annotated[list[dict], add]
    
    # Context management
    context_window_usage: float  # percentage
    compressed: bool
    
    # Agent hierarchy
    agent_level: int  # 0 = main, 1+ = sub-agents
    parent_agent_id: Optional[str]
    agent_mode: Literal["coordinator", "worker", "standalone"]
    
    # Coordinator mode specific
    workflow_phase: NotRequired[Literal["research", "synthesis", "implementation", "verification"]]
    workers: NotRequired[dict[str, dict]]  # worker_id -> status
    research_findings: NotRequired[Annotated[list[str], add]]
    
    # Memory system
    relevant_memories: NotRequired[list[str]]
    
    # Cost tracking
    total_tokens: NotRequired[int]
    total_cost: NotRequired[float]
    
    # Execution metadata
    current_turn: int
    max_turns: int
    stop_reason: NotRequired[str]


# ==========================================
# Node Functions
# ==========================================

def build_context(state: ClaudeCodeState) -> Command[Literal["compress_context", "call_llm"]]:
    """
    Build and manage conversation context
    Equivalent to QueryEngine.submitMessage() context building
    """
    # Load relevant memories
    relevant_memories = load_relevant_memories(state["user_input"])
    
    # Build system prompt parts
    system_prompt = build_system_prompt(
        agent_level=state["agent_level"],
        agent_mode=state["agent_mode"],
        workflow_phase=state.get("workflow_phase")
    )
    
    # Check context window usage
    usage = calculate_context_usage(state["messages"])
    
    if usage > 0.8:  # 80% threshold
        return Command(
            update={
                "context_window_usage": usage,
                "relevant_memories": relevant_memories,
                "system_prompt_parts": {"system": system_prompt}
            },
            goto="compress_context"
        )
    
    return Command(
        update={
            "context_window_usage": usage,
            "relevant_memories": relevant_memories,
            "system_prompt_parts": {"system": system_prompt}
        },
        goto="call_llm"
    )


def compress_context(state: ClaudeCodeState) -> Command[Literal["call_llm"]]:
    """
    Context compression strategies from Claude Code:
    - Microcompact: Remove tool calls one-by-one using cache edits
    - AutoCompact: Use LLM to generate summaries
    - ReactiveCompact: Compress on 413 errors
    - History Snip: Remove old tool results
    """
    usage = state["context_window_usage"]
    
    if usage > 0.95:
        # Aggressive compression with LLM summary
        summary = generate_context_summary(state["messages"])
        compressed_messages = [HumanMessage(content=summary)]
    else:
        # Microcompact: Remove oldest tool results
        compressed_messages = remove_old_tool_results(state["messages"])
    
    return Command(
        update={
            "messages": compressed_messages,
            "context_window_usage": calculate_context_usage(compressed_messages),
            "compressed": True
        },
        goto="call_llm"
    )


def call_llm(state: ClaudeCodeState) -> Command[Literal["execute_tools", "end_turn", "end"]]:
    """
    Core LLM API call (queryModel in claude.ts)
    - Streaming with fallback to non-streaming
    - Model fallback if primary unavailable
    - Retry logic for 529 errors, rate limits
    """
    messages = state["messages"]
    system_prompt = state["system_prompt_parts"].get("system", "")
    
    # Bind tools to model
    tools = get_tools_for_agent(state["agent_level"], state["agent_mode"])
    model_with_tools = model.bind_tools(tools)
    
    # Streaming call with retry
    response = query_model_with_retry(
        model=model_with_tools,
        messages=messages,
        system=system_prompt,
        streaming=True
    )
    
    # Parse response
    ai_message = response["ai_message"]
    tool_calls = ai_message.tool_calls if hasattr(ai_message, 'tool_calls') else []
    
    update_data = {
        "messages": [ai_message],
        "tool_calls": tool_calls,
        "total_tokens": state.get("total_tokens", 0) + response["token_usage"],
        "total_cost": state.get("total_cost", 0.0) + response["cost"],
        "current_turn": state["current_turn"] + 1
    }
    
    # Check stop conditions
    if not tool_calls:
        if response["stop_reason"] == "end_turn":
            return Command(update=update_data, goto="end_turn")
        return Command(update=update_data, goto="end")
    
    # Check max turns
    if state["current_turn"] >= state["max_turns"]:
        return Command(update=update_data, goto="end")
    
    return Command(update=update_data, goto="execute_tools")


def execute_tools(state: ClaudeCodeState) -> Command[Literal["check_tool_results"]]:
    """
    Tool execution orchestrator with two modes:
    1. Batch mode (runTools): Concurrent-safe tools parallel, others serial
    2. Streaming mode (StreamingToolExecutor): Execute as tool_use blocks arrive
    
    Tool categories:
    - BashTool: Shell command execution
    - FileReadTool / FileWriteTool / FileEditTool: File operations
    - AgentTool: Sub-agent spawning
    - SkillTool: Reusable workflow execution
    - MCPTool: MCP protocol servers
    - LSPTool: Language server protocol
    - WebFetchTool / WebSearchTool: Web access
    - TaskCreateTool / TaskUpdateTool: Task management
    - SendMessageTool: Inter-agent communication
    """
    tool_calls = state["tool_calls"]
    
    # Partition tools into concurrent-safe and non-concurrent-safe
    concurrent_safe = [tc for tc in tool_calls if is_concurrent_safe(tc)]
    non_concurrent = [tc for tc in tool_calls if not is_concurrent_safe(tc)]
    
    results = []
    
    # Execute concurrent-safe tools in parallel (max 10)
    if concurrent_safe:
        parallel_results = execute_parallel_tools(concurrent_safe, max_concurrency=10)
        results.extend(parallel_results)
    
    # Execute non-concurrent tools serially
    for tool_call in non_concurrent:
        result = execute_single_tool(tool_call)
        results.append(result)
    
    # Check for agent spawning (AgentTool)
    sub_agent_calls = [r for r in results if r.get("spawn_sub_agent")]
    
    if sub_agent_calls:
        # Route to sub-agent creation
        return Command(
            update={"tool_results": results},
            goto="spawn_sub_agents"
        )
    
    return Command(
        update={"tool_results": results},
        goto="check_tool_results"
    )


def spawn_sub_agents(state: ClaudeCodeState):
    """
    Sub-agent system (tools/AgentTool/runAgent.ts)
    Each sub-agent is an independent QueryEngine instance
    
    Supports:
    - Async agents: Run independently, return results via notifications
    - Sync agents: Block and wait for completion
    - Custom model per agent via getAgentModel()
    - Custom tool set via resolveAgentTools()
    - Independent MCP servers
    - Independent context (inherit file state cache)
    - Independent permission modes
    - Independent transcript files
    """
    sub_agent_configs = extract_sub_agent_configs(state["tool_results"])
    
    # Send to multiple sub-agents in parallel
    return [
        Send("sub_agent_graph", {
            "user_input": config["task"],
            "agent_level": state["agent_level"] + 1,
            "parent_agent_id": state.get("parent_agent_id") or f"agent_{id(state)}",
            "agent_mode": config.get("mode", "standalone"),
            "messages": state["messages"],
            "system_prompt_parts": config.get("system_prompt"),
            "tools": config.get("tools"),
            "model": config.get("model"),
            "current_turn": 0,
            "max_turns": config.get("max_turns", 50)
        })
        for config in sub_agent_configs
    ]


def check_tool_results(state: ClaudeCodeState) -> Command[Literal["call_llm", "coordinator_mode", "end"]]:
    """
    Process tool results and determine next step
    """
    # Convert tool results to ToolMessages
    tool_messages = [
        ToolMessage(content=result["output"], tool_call_id=result["tool_call_id"])
        for result in state["tool_results"]
    ]
    
    # Check for special tool results (e.g., coordinator mode signals)
    if state["agent_mode"] == "coordinator":
        return Command(
            update={"messages": tool_messages},
            goto="coordinator_mode"
        )
    
    # Append tool results to conversation
    return Command(
        update={"messages": tool_messages},
        goto="call_llm"
    )


# ==========================================
# Coordinator Mode (coordinator/coordinatorMode.ts)
# ==========================================

def coordinator_mode(state: ClaudeCodeState) -> Command[Literal["research", "synthesis", "implementation", "verification"]]:
    """
    Dedicated coordinator agent pattern
    
    Responsibilities:
    - Does NOT write code directly
    - Dispatches work to worker agents
    - Four-phase workflow: Research → Synthesis → Implementation → Verification
    """
    phase = state.get("workflow_phase", "research")
    
    if phase == "research":
        return Command(
            update={"workflow_phase": "research"},
            goto="research"
        )
    elif phase == "synthesis":
        return Command(
            update={"workflow_phase": "synthesis"},
            goto="synthesis"
        )
    elif phase == "implementation":
        return Command(
            update={"workflow_phase": "implementation"},
            goto="implementation"
        )
    else:  # verification
        return Command(
            update={"workflow_phase": "verification"},
            goto="verification"
        )


def research_phase(state: ClaudeCodeState):
    """
    Research phase: Launch multiple workers in parallel
    """
    # Determine research tasks
    tasks = state["tool_calls"][0].get("research_tasks", [state["user_input"]])
    
    # Launch parallel workers
    return [
        Send("worker_agent", {
            "user_input": task,
            "agent_level": state["agent_level"] + 1,
            "agent_mode": "worker",
            "workflow_phase": "research",
            "messages": state["messages"],
            "current_turn": 0,
            "max_turns": 30
        })
        for task in tasks
    ]


def synthesis_phase(state: ClaudeCodeState) -> Command[Literal["call_llm"]]:
    """
    Synthesis phase: Coordinator synthesizes research findings
    and writes implementation spec
    """
    findings = state.get("research_findings", [])
    
    # Update system prompt with synthesis
    synthesis = synthesize_findings(findings)
    
    return Command(
        update={
            "research_findings": findings,
            "system_prompt_parts": {
                **state["system_prompt_parts"],
                "synthesis": synthesis
            }
        },
        goto="call_llm"
    )


def implementation_phase(state: ClaudeCodeState):
    """
    Implementation phase: Launch workers for implementation
    """
    implementation_tasks = extract_implementation_tasks(state["messages"])
    
    return [
        Send("worker_agent", {
            "user_input": task,
            "agent_level": state["agent_level"] + 1,
            "agent_mode": "worker",
            "workflow_phase": "implementation",
            "messages": state["messages"],
            "current_turn": 0,
            "max_turns": 50
        })
        for task in implementation_tasks
    ]


def verification_phase(state: ClaudeCodeState):
    """
    Verification phase: Launch workers for verification
    """
    verification_tasks = extract_verification_tasks(state["messages"])
    
    return [
        Send("worker_agent", {
            "user_input": task,
            "agent_level": state["agent_level"] + 1,
            "agent_mode": "worker",
            "workflow_phase": "verification",
            "messages": state["messages"],
            "current_turn": 0,
            "max_turns": 20
        })
        for task in verification_tasks
    ]


def worker_agent(state: ClaudeCodeState) -> Command[Literal["call_llm"]]:
    """
    Worker agent: Receives tasks from coordinator
    Returns results via SendMessageTool
    """
    # Worker executes normally through call_llm
    return Command(goto="call_llm")


# ==========================================
# Helper Functions (Stubs - would be implemented)
# ==========================================

def load_relevant_memories(query: str) -> list[str]:
    """Load relevant memories from persistent memory system (memdir/)"""
    return []


def build_system_prompt(agent_level: int, agent_mode: str, workflow_phase: str = None) -> str:
    """Build dynamic system prompt based on agent configuration"""
    return "You are a helpful assistant."


def calculate_context_usage(messages: list[BaseMessage]) -> float:
    """Calculate context window usage percentage"""
    return 0.5


def generate_context_summary(messages: list[BaseMessage]) -> str:
    """Use LLM to generate summary of conversation history"""
    return "Summary of conversation"


def remove_old_tool_results(messages: list[BaseMessage]) -> list[BaseMessage]:
    """Remove oldest tool results (microcompact strategy)"""
    return messages[:5]  # Simplified


def get_tools_for_agent(agent_level: int, agent_mode: str) -> list:
    """Get appropriate tools for agent level and mode"""
    return []


def query_model_with_retry(model, messages: list, system: str, streaming: bool = True) -> dict:
    """
    Query LLM with retry logic:
    - Streaming call with fallback to non-streaming
    - Model fallback if primary unavailable
    - Retry on 529 errors, rate limits
    """
    return {
        "ai_message": AIMessage(content="Response", tool_calls=[]),
        "token_usage": 100,
        "cost": 0.001,
        "stop_reason": "end_turn"
    }


def is_concurrent_safe(tool_call: dict) -> bool:
    """Check if tool can be executed concurrently (read-only operations)"""
    read_only_tools = ["FileReadTool", "WebFetchTool", "WebSearchTool"]
    return tool_call.get("name") in read_only_tools


def execute_parallel_tools(tool_calls: list[dict], max_concurrency: int = 10) -> list[dict]:
    """Execute tools in parallel with max concurrency limit"""
    return [{"tool_call_id": tc["id"], "output": "Result", "spawn_sub_agent": False} for tc in tool_calls]


def execute_single_tool(tool_call: dict) -> dict:
    """Execute a single tool call"""
    return {"tool_call_id": tool_call["id"], "output": "Result", "spawn_sub_agent": False}


def extract_sub_agent_configs(tool_results: list[dict]) -> list[dict]:
    """Extract sub-agent configurations from tool results"""
    return []


def extract_implementation_tasks(messages: list[BaseMessage]) -> list[str]:
    """Extract implementation tasks from conversation"""
    return ["Implement feature"]


def extract_verification_tasks(messages: list[BaseMessage]) -> list[str]:
    """Extract verification tasks from conversation"""
    return ["Run tests"]


def synthesize_findings(findings: list[str]) -> str:
    """Synthesize research findings into implementation spec"""
    return "Synthesis of findings"


# ==========================================
# Sub-Agent Graph
# ==========================================

def build_sub_agent_graph() -> StateGraph:
    """
    Build a sub-agent graph (independent QueryEngine instance)
    Each sub-agent has:
    - Independent model selection
    - Independent tool set
    - Independent MCP server connections
    - Independent context (inherits file state cache)
    - Independent permission modes
    - Independent transcript files
    """
    sub_graph = StateGraph(ClaudeCodeState)
    
    sub_graph.add_node("build_context", build_context)
    sub_graph.add_node("compress_context", compress_context)
    sub_graph.add_node("call_llm", call_llm)
    sub_graph.add_node("execute_tools", execute_tools)
    sub_graph.add_node("check_tool_results", check_tool_results)
    
    sub_graph.add_edge(START, "build_context")
    sub_graph.add_edge("compress_context", "call_llm")
    sub_graph.add_edge("call_llm", "execute_tools")
    sub_graph.add_edge("execute_tools", "check_tool_results")
    sub_graph.add_edge("check_tool_results", "call_llm")
    
    return sub_graph


# ==========================================
# Main Graph
# ==========================================

def build_claude_code_graph() -> StateGraph:
    """
    Build the main Claude Code orchestration graph
    
    This implements the core ReAct loop:
    User Input → Context Building → LLM Call → Tool Execution → Loop
    """
    workflow = StateGraph(ClaudeCodeState)
    
    # Add nodes
    workflow.add_node("build_context", build_context)
    workflow.add_node("compress_context", compress_context)
    workflow.add_node("call_llm", call_llm)
    workflow.add_node("execute_tools", execute_tools)
    workflow.add_node("check_tool_results", check_tool_results)
    workflow.add_node("coordinator_mode", coordinator_mode)
    workflow.add_node("research", research_phase)
    workflow.add_node("synthesis", synthesis_phase)
    workflow.add_node("implementation", implementation_phase)
    workflow.add_node("verification", verification_phase)
    workflow.add_node("worker_agent", worker_agent)
    
    # Build sub-agent graph
    sub_agent_graph = build_sub_agent_graph().compile()
    workflow.add_node("sub_agent_graph", sub_agent_graph)
    
    # Define edges
    workflow.add_edge(START, "build_context")
    workflow.add_edge("compress_context", "call_llm")
    workflow.add_edge("execute_tools", "check_tool_results")
    
    # Conditional routing from build_context
    # (handled via Command in build_context function)
    
    # Conditional routing from call_llm
    # (handled via Command in call_llm function)
    
    # Coordinator mode routing
    # (handled via Command in coordinator_mode function)
    
    return workflow


# ==========================================
# Usage Example
# ==========================================

if __name__ == "__main__":
    # Build and compile the graph
    graph = build_claude_code_graph().compile()
    
    # Visualize the graph
    print("Graph nodes:", list(graph.nodes.keys()))
    print("Graph edges:", graph.graph.edges())
    
    # Example execution (would need actual model and tools configured)
    # result = graph.invoke({
    #     "user_input": "Implement a feature",
    #     "messages": [],
    #     "agent_level": 0,
    #     "agent_mode": "standalone",
    #     "current_turn": 0,
    #     "max_turns": 50,
    #     "context_window_usage": 0.0,
    #     "compressed": False,
    #     "tool_calls": [],
    #     "tool_results": [],
    #     "system_prompt_parts": {}
    # })
