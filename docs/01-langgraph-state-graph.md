# Claude Code LLM Orchestration as LangGraph

## 状态图可视化

```mermaid
stateDiagram-v2
    [*] --> BuildContext
    
    BuildContext --> CompressContext: context > 80%
    BuildContext --> CallLLM: context < 80%
    
    CompressContext --> CallLLM
    
    CallLLM --> ExecuteTools: has tool_use
    CallLLM --> EndTurn: no tool_use, end_turn
    CallLLM --> [*]: no tool_use, stop
    CallLLM --> [*]: max_turns reached
    
    ExecuteTools --> CheckToolResults
    
    CheckToolResults --> SpawnSubAgents: has AgentTool
    CheckToolResults --> CoordinatorMode: agent_mode == coordinator
    CheckToolResults --> CallLLM: normal flow
    
    SpawnSubAgents --> SubAgentGraph
    SubAgentGraph --> CallLLM
    
    CoordinatorMode --> Research: phase == research
    CoordinatorMode --> Synthesis: phase == synthesis
    CoordinatorMode --> Implementation: phase == implementation
    CoordinatorMode --> Verification: phase == verification
    
    Research --> WorkerAgent
    Implementation --> WorkerAgent
    Verification --> WorkerAgent
    
    WorkerAgent --> CallLLM
    
    Synthesis --> CallLLM
```

## LangGraph 状态图结构

### 主循环 (ReAct Loop)

```
START
  │
  ├─→ BuildContext (构建上下文)
  │     ├─ 加载相关记忆
  │     ├─ 构建系统提示词
  │     └─ 计算上下文使用率
  │
  ├─→ CompressContext (上下文压缩) [可选]
  │     ├─ Microcompact: 逐个移除工具调用
  │     ├─ AutoCompact: LLM 生成摘要
  │     └─ History Snip: 移除旧工具结果
  │
  ├─→ CallLLM (调用 LLM API)
  │     ├─ 流式调用 + 重试逻辑
  │     ├─ 模型回退
  │     └─ 解析响应 (文本 / tool_use)
  │
  ├─→ ExecuteTools (执行工具)
  │     ├─ 并发安全工具 → 并行执行 (max 10)
  │     └─ 非并发工具 → 串行执行
  │
  ├─→ CheckToolResults (检查结果)
  │     ├─ 有子代理 → SpawnSubAgents
  │     ├─ 协调器模式 → CoordinatorMode
  │     └─ 正常 → 回到 CallLLM
  │
  └─→ END (循环结束)
```

### 多代理系统

```
Main Agent (主代理)
  │
  ├─→ Sub-Agent 1 (子代理 1)
  │     └─ 独立 QueryEngine 实例
  │           ├─ 独立模型
  │           ├─ 独立工具池
  │           ├─ 独立 MCP 服务器
  │           └─ 独立上下文
  │
  ├─→ Sub-Agent 2 (子代理 2)
  │     └─ ...
  │
  └─→ Sub-Agent N (子代理 N)
        └─ ...
```

### 协调器模式 (Coordinator Mode)

```
Coordinator (协调器)
  │
  ├─→ Research Phase (研究阶段)
  │     └─ 并行启动多个 Worker
  │
  ├─→ Synthesis Phase (综合阶段)
  │     └─ 协调器综合研究结果，编写实现规格
  │
  ├─→ Implementation Phase (实现阶段)
  │     └─ 启动 Worker 进行实现
  │
  └─→ Verification Phase (验证阶段)
        └─ 启动 Worker 进行验证
```

## Python 实现

详见 `langgraph_claude_code.py` 文件，包含：

1. **状态定义** (`ClaudeudeCodeState`):
   - 对话历史 (messages)
   - 工具调用 (tool_calls / tool_results)
   - 上下文管理 (context_window_usage)
   - 代理层级 (agent_level / parent_agent_id)
   - 协调器状态 (workflow_phase / workers)
   - 成本追踪 (total_tokens / total_cost)

2. **核心节点**:
   - `build_context`: 构建上下文
   - `compress_context`: 上下文压缩
   - `call_llm`: LLM API 调用
   - `execute_tools`: 工具执行编排
   - `check_tool_results`: 检查结果并路由
   - `coordinator_mode`: 协调器模式
   - `research/synthesis/implementation/verification`: 四阶段工作流
   - `worker_agent`: Worker 代理
   - `sub_agent_graph`: 子代理图

3. **关键特性**:
   - ✅ ReAct 循环 (while true loop)
   - ✅ 流式工具执行 (StreamingToolExecutor)
   - ✅ 并发工具执行 (max 10 parallel)
   - ✅ 多代理系统 (Sub-Agent Graph)
   - ✅ 协调器模式 (Coordinator Pattern)
   - ✅ 上下文压缩 (Micro/Auto/Reactive Compact)
   - ✅ 记忆系统 (Relevant Memory Loading)
   - ✅ 成本追踪 (Token & Cost Tracking)

## 使用方式

```python
from langgraph_claude_code import build_claude_code_graph

# 构建并编译图
graph = build_claude_code_graph().compile()

# 执行
result = graph.invoke({
    "user_input": "Implement a new feature",
    "messages": [],
    "agent_level": 0,
    "agent_mode": "standalone",
    "current_turn": 0,
    "max_turns": 50,
    "context_window_usage": 0.0,
    "compressed": False,
    "tool_calls": [],
    "tool_results": [],
    "system_prompt_parts": {}
})
```

## 与原始 Claude Code 的对应关系

| LangGraph 节点 | Claude Code 源码 | 功能 |
|---------------|-----------------|------|
| `call_llm` | `src/services/api/claude.ts::queryModel()` | LLM API 调用 |
| `execute_tools` | `src/services/tools/toolOrchestration.ts` | 工具执行编排 |
| `check_tool_results` | `src/query.ts::queryLoop()` | 检查结果并继续循环 |
| `compress_context` | `src/services/compact/` | 上下文压缩 |
| `sub_agent_graph` | `src/tools/AgentTool/runAgent.ts` | 子代理系统 |
| `coordinator_mode` | `src/coordinator/coordinatorMode.ts` | 协调器模式 |
| `build_context` | `src/QueryEngine.ts::submitMessage()` | 上下文构建 |
