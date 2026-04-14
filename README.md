# Claude Code 深度分析

> Anthropic Claude Code (TypeScript 版本) 的架构、实现机制与最佳实践深度分析

![Claude Code Overview](assets/claude-code-overview.png)

## 📋 目录

### 核心架构分析

1. **[LLM 编排流与 LangGraph 状态图](docs/01-langgraph-state-graph.md)**
   
   ![LangGraph State Graph](assets/langgraph-state-graph.png)
   
   - Claude Code 如何将 LLM 作为核心决策引擎
   - ReAct 循环的完整实现
   - 多代理编排系统
   - 上下文管理机制
   - [LangGraph 实现代码](docs/01-langgraph-claude-code.py)

2. **[权限越界防护机制](docs/02-permission-security.md)**
   
   ![Permission Security Layers](assets/permission-security-layers.png)
   
   - 7 层纵深防御架构
   - 权限模式系统（default/acceptEdits/auto/dontAsk）
   - 危险模式检测（20+ 安全检查项）
   - 路径验证与 TOCTOU 防护
   - AI 分类器决策层
   - 沙箱隔离机制

3. **[核心工具实现](docs/03-core-tools-implementation.md)**
   
   ![Core Tools Architecture](assets/core-tools-architecture.png)
   
   - **BashTool**: Shell 命令执行（20+ 安全验证）
   - **File 工具**: 文件读写编辑（路径验证、沙箱检查）
   - **AgentTool**: 子代理派生（独立上下文、权限隔离）
   - **MCPTool**: MCP 协议集成（动态工具发现）
   - **SkillTool**: 可复用工作流（技能加载与执行）
   - **WebFetch/WebSearch**: 网络访问（URL 验证、安全请求）

4. **[缓存与 Token 成本优化](docs/04-cache-optimization.md)**
   
   ![Cache Optimization](assets/cache-optimization.png)
   
   - 五层缓存优化架构
   - Anthropic API 提示缓存（90% 输入 token 节省）
   - 缓存微压缩（Cached Microcompact）
   - 上下文压缩系统（自动/手动/反应式）
   - Token 估算系统
   - 缓存共享策略（避免 98% 未命中）

5. **[工具、技能、插件、MCP 优先级](docs/05-tools-skills-plugins-mcp.md)**
   
   ![Tools, Skills, Plugins, MCP](assets/tools-plugins-mcp.png)
   
   - 优先级与加载顺序
   - 工具池组装规则
   - 技能系统（5 种来源）
   - 插件系统（命令/代理/钩子/MCP）
   - MCP 协议集成
   - 动态工具搜索与延迟加载

6. **[状态管理模式](docs/06-state-management.md)**
   
   ![State Management](assets/state-management.png)
   
   - Zustand-inspired 单例 Store
   - 不可变更新 + 变更检测
   - 双层状态架构（AppState + ToolUseContext）
   - 选择器模式（Selectors）
   - 副作用管理（onChange 钩子）
   - React 集成
   - 子代理状态隔离

## 🚀 快速开始

### 项目结构

```
claude-code-main/
├── assets/              # 图片资源
├── docs/                # 详细分析文档
├── src/                 # 源代码
│   ├── state/          # 状态管理
│   ├── services/       # 服务层
│   ├── tools/          # 工具实现
│   ├── utils/          # 工具函数
│   └── ...
├── README.md           # 本文件
└── package.json        # 项目配置
```

### 阅读建议

**按架构层次阅读：**
1. 📊 [状态管理模式](docs/06-state-management.md) - 理解数据流基础
2. 🤖 [LLM 编排流](docs/01-langgraph-state-graph.md) - 理解核心循环
3. 🔧 [核心工具实现](docs/03-core-tools-implementation.md) - 理解工具系统
4. 🔒 [权限安全](docs/02-permission-security.md) - 理解安全机制
5. 💰 [缓存优化](docs/04-cache-optimization.md) - 理解性能优化
6. 📦 [工具优先级](docs/05-tools-skills-plugins-mcp.md) - 理解扩展系统

**按兴趣领域阅读：**
- 🔐 **安全工程师** → [权限安全](docs/02-permission-security.md)
- 🤖 **AI 工程师** → [LLM 编排](docs/01-langgraph-state-graph.md)
- ⚡ **性能工程师** → [缓存优化](docs/04-cache-optimization.md)
- 🏗️ **架构师** → [状态管理](docs/06-state-management.md)

## 🔑 核心发现

### 1. LLM 作为持续决策引擎

LLM 不是一次性调用，而是**持续循环的核心决策引擎**：

```
用户输入 → LLM → 工具调用 → 结果 → LLM → ... → 完成
```

### 2. 7 层权限防护

```
Hook → 权限模式 → 规则 → 路径 → AI 分类器 → 拒绝追踪 → 沙箱
```

### 3. 五层缓存优化

```
API 缓存 → 缓存共享 → 微压缩 → 上下文压缩 → Token 估算
```

综合效果：**节省 80-90% token 成本**

### 4. 混合状态管理

```
Zustand Store + 不可变更新 + 变更检测 + 选择器 + 上下文
```

## 📊 关键指标

| 指标 | 数值 | 说明 |
|-----|------|------|
| 内置工具数量 | 40+ | 覆盖文件、Shell、网络、代理等 |
| 权限检查项 | 20+ | Bash 安全验证 |
| 缓存节省 | 80-90% | 综合优化效果 |
| 上下文窗口 | 200K | Sonnet 4 |
| 自动压缩阈值 | 187K | 200K - 13K buffer |

## 🛠️ 技术栈

- **运行时**: Bun + TypeScript
- **UI**: React + Ink (终端 UI)
- **API**: Anthropic Claude API (Messages API with tool calling)
- **状态管理**: Zustand-inspired Store
- **工具协议**: MCP (Model Context Protocol)

## 📚 相关资源

- [Anthropic Claude API 文档](https://docs.anthropic.com/)
- [MCP 协议规范](https://modelcontextprotocol.io/)
- [LangGraph 文档](https://langchain-ai.github.io/langgraph/)

## 📝 许可证

本项目为分析文档，源代码版权归 Anthropic 所有。

---

> 💡 **提示**: 点击上方的文档链接开始深入阅读，或按照建议的阅读顺序逐步理解 Claude Code 的架构设计。
