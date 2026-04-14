# Claude Code 工具、技能、插件、MCP 优先级与调用机制深度分析

## 目录

1. [架构概览](#1-架构概览)
2. [工具优先级与加载顺序](#2-工具优先级与加载顺序)
3. [内置工具系统 (Tools)](#3-内置工具系统-tools)
4. [技能系统 (Skills)](#4-技能系统-skills)
5. [插件系统 (Plugins)](#5-插件系统-plugins)
6. [MCP 协议集成 (MCP)](#6-mcp-协议集成-mcp)
7. [工具池组装与优先级](#7-工具池组装与优先级)
8. [动态工具加载与搜索](#8-动态工具加载与搜索)
9. [调用流程与执行机制](#9-调用流程与执行机制)
10. [总结与最佳实践](#10-总结与最佳实践)

---

## 1. 架构概览

```
┌─────────────────────────────────────────────────────────────┐
│                    LLM (Claude API)                          │
│                     决策引擎                                  │
└────────────────────┬────────────────────────────────────────┘
                     │ tool_use
                     ▼
┌─────────────────────────────────────────────────────────────┐
│                    工具池 (Tool Pool)                         │
│  ┌──────────┬──────────┬──────────┬──────────┐              │
│  │ 内置工具  │ 技能工具   │ MCP 工具  │ 插件工具  │              │
│  │(Built-in) │ (Skills) │  (MCP)   │(Plugins) │              │
│  └──────────┴──────────┴──────────┴──────────┘              │
└────────────────────┬────────────────────────────────────────┘
                     │
                     ▼
┌─────────────────────────────────────────────────────────────┐
│                  权限检查层                                    │
│  - 规则匹配 (allow/deny/ask)                                 │
│  - 路径验证                                                   │
│  - 安全验证                                                   │
└────────────────────┬────────────────────────────────────────┘
                     │
                     ▼
┌─────────────────────────────────────────────────────────────┐
│                  工具执行层                                    │
│  - 并发/串行执行                                              │
│  - 流式执行                                                   │
│  - 结果返回                                                   │
└─────────────────────────────────────────────────────────────┘
```

---

## 2. 工具优先级与加载顺序

### 2.1 加载优先级（从高到低）

```
1. 内置工具 (Built-in Tools)          ← 最高优先级，始终可用
   ├─ BashTool, FileReadTool, FileWriteTool, FileEditTool
   ├─ AgentTool, SkillTool
   ├─ WebFetchTool, WebSearchTool
   └─ ... (40+ 工具)

2. MCP 工具 (MCP Tools)               ← 通过 MCP 协议连接的远程工具
   ├─ 用户配置的 MCP 服务器
   ├─ 插件提供的 MCP 服务器
   └─ 动态发现的 MCP 服务器

3. 技能 (Skills)                      ← 通过 SkillTool 调用
   ├─ 捆绑技能 (bundled/)
   ├─ 用户技能 (~/.claude/skills/)
   ├─ 项目技能 (.claude/skills/)
   ├─ 托管技能 (managed)
   └─ 插件技能 (plugin)

4. 插件 (Plugins)                     ← 扩展系统功能
   ├─ 市场插件 (marketplace)
   ├─ 内联插件 (--plugin-dir)
   ├─ Git 插件 (git repo)
   └─ 内置插件 (builtin)
```

### 2.2 工具池组装流程

```typescript
// src/tools.ts: assembleToolPool()
export function assembleToolPool(
  permissionContext: ToolPermissionContext,
  mcpTools: Tools,
): Tools {
  // 1. 获取内置工具（根据权限过滤）
  const builtInTools = getTools(permissionContext)
  
  // 2. 过滤 MCP 工具（拒绝规则）
  const allowedMcpTools = filterToolsByDenyRules(mcpTools, permissionContext)
  
  // 3. 排序并按顺序合并
  //    - 内置工具必须保持连续前缀（用于缓存策略）
  //    - MCP 工具附加在后面
  const byName = (a: Tool, b: Tool) => a.name.localeCompare(b.name)
  
  return uniqBy(
    [...builtInTools].sort(byName).concat(allowedMcpTools.sort(byName)),
    'name'  // 名称冲突时，内置工具优先
  )
}
```

### 2.3 工具名称冲突解决

```typescript
// uniqBy 保留首次出现的元素
// 因此内置工具优先于 MCP 工具
return uniqBy(
  [...builtInTools, ...allowedMcpTools],
  'name'
)

// 示例：
// builtInTools = [{name: "Bash", ...}]
// mcpTools     = [{name: "Bash", ...}]  // MCP 也提供了 Bash
// 结果：使用内置 Bash 工具，忽略 MCP 的
```

---

## 3. 内置工具系统 (Tools)

### 3.1 工具定义

```typescript
// src/tools.ts: getAllBaseTools()
export function getAllBaseTools(): Tools {
  return [
    AgentTool,           // 子代理派生
    TaskOutputTool,      // 任务输出
    BashTool,            // Shell 命令执行
    GlobTool,            // 文件查找
    GrepTool,            // 文本搜索
    ExitPlanModeV2Tool,  // 退出计划模式
    FileReadTool,        // 文件读取
    FileEditTool,        // 文件编辑
    FileWriteTool,       // 文件写入
    NotebookEditTool,    // Notebook 编辑
    WebFetchTool,        // 网页获取
    TodoWriteTool,       // TODO 列表
    WebSearchTool,       // 网页搜索
    TaskStopTool,        // 任务停止
    AskUserQuestionTool, // 询问用户
    SkillTool,           // 技能执行
    EnterPlanModeTool,   // 进入计划模式
    // ... 更多工具（40+）
  ]
}
```

### 3.2 特性门控工具

```typescript
// 根据环境/特性标志动态加载
const REPLTool = process.env.USER_TYPE === 'ant'
  ? require('./tools/REPLTool/REPLTool.js').REPLTool
  : null

const WorkflowTool = feature('WORKFLOW_SCRIPTS')
  ? require('./tools/WorkflowTool/WorkflowTool.js').WorkflowTool
  : null

const SnipTool = feature('HISTORY_SNIP')
  ? require('./tools/SnipTool/SnipTool.js').SnipTool
  : null
```

### 3.3 工具启用检查

```typescript
// 每个工具都有 isEnabled() 方法
export function getTools(permissionContext): Tools {
  const tools = getAllBaseTools()
  const isEnabled = tools.map(tool => tool.isEnabled())
  return tools.filter((_, i) => isEnabled[i])
}

// 示例：PowerShell 工具启用检查
function isPowerShellToolEnabled(): boolean {
  return process.platform === 'win32' &&
    !isEnvTruthy('DISABLE_POWERSHELL_TOOL')
}
```

### 3.4 简单模式

```typescript
// CLAUDE_CODE_SIMPLE=1 时，只提供基本工具
if (isEnvTruthy(process.env.CLAUDE_CODE_SIMPLE)) {
  const simpleTools: Tool[] = [
    BashTool,
    FileReadTool,
    FileEditTool,
  ]
  
  // 协调器模式额外工具
  if (coordinatorModeModule?.isCoordinatorMode()) {
    simpleTools.push(AgentTool, TaskStopTool, SendMessageTool)
  }
  
  return filterToolsByDenyRules(simpleTools, permissionContext)
}
```

---

## 4. 技能系统 (Skills)

### 4.1 技能来源与优先级

```typescript
// src/skills/loadSkillsDir.ts
// 技能加载顺序（从高到低）：

async function loadAllSkills(): Promise<Command[]> {
  const skills = []
  
  // 1. 托管技能（最高优先级，企业策略）
  skills.push(
    loadSkillsFromSkillsDir(
      getManagedFilePath('.claude/skills'),
      'policySettings'
    )
  )
  
  // 2. 用户技能（~/.claude/skills/）
  skills.push(
    loadSkillsFromSkillsDir(
      getClaudeConfigHomeDir() + '/skills',
      'userSettings'
    )
  )
  
  // 3. 项目技能（.claude/skills/）
  skills.push(
    loadSkillsFromSkillsDir(
      '.claude/skills',
      'projectSettings'
    )
  )
  
  // 4. 捆绑技能（内置技能）
  skills.push(
    loadSkillsFromSkillsDir(
      'skills/bundled/',
      'bundled'
    )
  )
  
  // 5. 插件技能（最低优先级）
  skills.push(
    loadSkillsFromSkillsDir(
      'plugin/skills/',
      'plugin'
    )
  )
  
  // 去重（同名技能只保留高优先级的）
  return deduplicateSkills(skills)
}
```

### 4.2 技能定义格式

```markdown
---
name: my-skill
description: 描述技能的功能
whenToUse: 何时使用此技能
allowed-tools: Bash, FileRead, FileWrite
argument-hint: <参数提示>
arguments: [arg1, arg2]
model: sonnet  # 可选，模型覆盖
effort: high   # 可选，努力程度
user-invocable: true  # 用户是否可直接调用
paths: ["**/*.ts"]    # 可选，路径条件
---

# 技能指令

这里是详细的技能指令和上下文...
```

### 4.3 技能加载流程

```typescript
// 从目录加载技能
async function loadSkillsFromSkillsDir(
  dir: string,
  source: SettingSource
): Promise<SkillWithPath[]> {
  const skills = []
  
  // 扫描目录下的所有 .md 文件
  const files = await readdir(dir)
  
  for (const file of files) {
    if (!file.endsWith('.md')) continue
    
    const filePath = join(dir, file)
    const content = await readFile(filePath, 'utf-8')
    
    // 解析 frontmatter 和内容
    const { frontmatter, markdownContent } = parseFrontmatter(content)
    
    // 创建技能命令对象
    const skill = createSkillCommand({
      skillName: basename(file, '.md'),
      frontmatter,
      markdownContent,
      source,
      baseDir: dir,
      loadedFrom: 'skills',
    })
    
    skills.push({ skill, filePath })
  }
  
  return skills
}
```

### 4.4 技能发现

```typescript
// 动态发现嵌套目录中的技能
export async function discoverSkillDirsForPaths(
  paths: string[]
): Promise<string[]> {
  const skillDirs = []
  
  for (const path of paths) {
    // 递归查找所有 .claude/skills 目录
    const skillDir = join(path, '.claude', 'skills')
    
    if (await pathExists(skillDir)) {
      // 检查目录是否有 SKILL.md
      const skillFiles = await readdir(skillDir)
      
      for (const file of skillFiles) {
        if (file.endsWith('.md')) {
          skillDirs.push(join(skillDir, file))
        }
      }
    }
  }
  
  return skillDirs
}
```

### 4.5 技能执行

```typescript
// src/tools/SkillTool/SkillTool.ts
// 技能通过 SkillTool 在子代理中执行

async function executeForkedSkill(
  command: Command,
  commandName: string,
  args: string | undefined,
  context: ToolUseContext,
): Promise<ToolResult> {
  // 1. 创建独立的子代理
  const agentId = createAgentId()
  
  // 2. 准备技能上下文
  const forkedContext = prepareForkedCommandContext(context, command)
  
  // 3. 运行技能（在子代理中）
  const result = await runAgent({
    agentDefinition: {
      agentType: commandName,
      prompt: command.description,
      allowedTools: command.allowedTools,
    },
    promptMessages: [createUserMessage({ content: args })],
    toolUseContext: forkedContext,
    canUseTool: context.canUseTool,
    isAsync: false,
  })
  
  // 4. 返回结果
  return extractResultText(result.messages)
}
```

---

## 5. 插件系统 (Plugins)

### 5.1 插件来源与优先级

```typescript
// src/utils/plugins/pluginLoader.ts
// 插件加载顺序（从高到低）：

async function loadAllPlugins(): Promise<LoadedPlugin[]> {
  const plugins = []
  
  // 1. 内联插件（--plugin-dir 或 SDK 注入，最高优先级）
  const inlinePlugins = await loadInlinePlugins(
    getInlinePlugins()
  )
  plugins.push(...inlinePlugins)
  
  // 2. 市场插件（用户安装）
  const marketplacePlugins = await loadMarketplacePlugins()
  plugins.push(...marketplacePlugins)
  
  // 3. 内置插件（系统提供）
  const builtinPlugins = getBuiltinPlugins()
  plugins.push(...builtinPlugins)
  
  // 去重和验证
  return validateAndDeduplicatePlugins(plugins)
}
```

### 5.2 插件目录结构

```
my-plugin/
├── plugin.json          # 插件清单
├── commands/            # 自定义命令（技能）
│   ├── build.md
│   └── deploy.md
├── agents/              # 自定义代理
│   └── test-runner.md
├── hooks/               # 钩子配置
│   └── hooks.json
└── mcp/                 # MCP 服务器配置
    └── servers.json
```

### 5.3 插件清单格式

```json
{
  "name": "my-plugin",
  "version": "1.0.0",
  "description": "Plugin description",
  "author": "Author Name",
  "commands": ["build", "deploy"],
  "agents": ["test-runner"],
  "hooks": ["hooks/hooks.json"],
  "mcpServers": ["mcp/servers.json"]
}
```

### 5.4 插件组件加载

```typescript
// 插件提供三种组件：命令、代理、钩子

// 1. 加载插件命令（作为技能）
async function loadPluginCommands(
  plugin: LoadedPlugin
): Promise<Command[]> {
  const commands = []
  
  for (const commandFile of plugin.manifest.commands) {
    const command = await loadCommandFromMarkdown(
      join(plugin.path, commandFile),
      'plugin'
    )
    commands.push(command)
  }
  
  return commands
}

// 2. 加载插件代理
async function loadPluginAgents(
  plugin: LoadedPlugin
): Promise<AgentDefinition[]> {
  const agents = []
  
  for (const agentFile of plugin.manifest.agents) {
    const agent = await loadAgentFromMarkdown(
      join(plugin.path, agentFile),
      'plugin'
    )
    agents.push(agent)
  }
  
  return agents
}

// 3. 加载插件钩子
async function loadPluginHooks(
  plugin: LoadedPlugin
): Promise<HooksSettings> {
  const hooksPath = join(plugin.path, 'hooks', 'hooks.json')
  const content = await readFile(hooksPath, 'utf-8')
  return HooksSchema().parse(JSON.parse(content))
}
```

### 5.5 插件提供的 MCP 服务器

```typescript
// src/utils/plugins/mcpPluginIntegration.ts
async function loadPluginMcpServers(
  plugin: LoadedPlugin
): Promise<Record<string, McpServerConfig>> {
  const servers = {}
  
  // 加载 MCPB 文件（MCP Bundle）
  for (const mcpbPath of plugin.manifest.mcpServers) {
    const result = await loadMcpServersFromMcpb(plugin, mcpbPath, errors)
    
    if (result) {
      Object.assign(servers, result)
    }
  }
  
  return servers
}
```

---

## 6. MCP 协议集成 (MCP)

### 6.1 MCP 工具发现

```typescript
// MCP 工具通过 MCP 协议动态发现
// src/services/mcp/client.ts

async function fetchToolsForClient(
  client: MCPServerConnection
): Promise<Tools> {
  // 1. 调用 MCP tools/list
  const response = await client.callTool({
    method: 'tools/list',
  })
  
  // 2. 解析工具 schema
  const tools = response.tools.map(tool => ({
    name: tool.name,
    description: tool.description,
    inputSchema: tool.inputSchema,
    mcpInfo: {
      serverName: client.name,
      toolName: tool.name,
    },
  }))
  
  return tools
}
```

### 6.2 MCP 工具命名规则

```typescript
// MCP 工具名称格式：mcp__server__tool
// 例如：mcp__github__create_issue

function createMcpToolName(
  serverName: string,
  toolName: string
): string {
  return `mcp__${serverName}__${toolName}`
}

// 权限规则匹配时使用完整名称
// 规则 "mcp__github" 匹配所有 GitHub 服务器工具
// 规则 "mcp__github__create_issue" 只匹配特定工具
```

### 6.3 MCP 工具过滤

```typescript
// MCP 工具根据权限规则过滤
export function filterToolsByDenyRules(
  tools: readonly T[],
  permissionContext: ToolPermissionContext
): T[] {
  return tools.filter(tool => {
    // 检查工具是否有拒绝规则
    const denyRule = getDenyRuleForTool(permissionContext, tool)
    return !denyRule
  })
}

// MCP 服务器级别规则
// 规则 "mcp__server" 拒绝整个服务器的所有工具
// 规则 "mcp__server__tool" 只拒绝特定工具
```

---

## 7. 工具池组装与优先级

### 7.1 完整组装流程

```typescript
// src/tools.ts + src/utils/toolPool.ts

function assembleFullToolPool(
  permissionContext: ToolPermissionContext,
  mcpTools: Tools,
  initialTools: Tools,  // 启动时提供的工具
): Tools {
  // 1. 组装内置工具 + MCP 工具
  const assembled = assembleToolPool(permissionContext, mcpTools)
  
  // 2. 合并初始工具（优先级更高）
  const [mcp, builtIn] = partition(
    uniqBy([...initialTools, ...assembled], 'name'),
    isMcpTool
  )
  
  // 3. 排序（内置工具前缀 + MCP 工具）
  const byName = (a: Tool, b: Tool) => a.name.localeCompare(b.name)
  const tools = [...builtIn.sort(byName), ...mcp.sort(byName)]
  
  // 4. 协调器模式过滤
  if (coordinatorModeModule?.isCoordinatorMode()) {
    return applyCoordinatorToolFilter(tools)
  }
  
  return tools
}
```

### 7.2 协调器模式工具过滤

```typescript
// src/utils/toolPool.ts
const COORDINATOR_MODE_ALLOWED_TOOLS = new Set([
  'Agent',
  'TaskStop',
  'SendMessage',
  'TeamCreate',
  'TeamDelete',
  // ... 协调器允许的工具
])

export function applyCoordinatorToolFilter(tools: Tools): Tools {
  return tools.filter(
    t => COORDINATOR_MODE_ALLOWED_TOOLS.has(t.name) ||
         isPrActivitySubscriptionTool(t.name)
  )
}
```

### 7.3 工具池缓存策略

```typescript
// 工具池排序影响提示缓存
// 内置工具必须保持连续前缀，因为服务器缓存策略在此处设置断点

// 正确排序（缓存友好）：
[Bash, FileRead, FileWrite, ...builtIn..., mcp__server1__tool1, mcp__server2__tool2]
 ↑----------- 内置工具前缀 ----------↑  ↑----- MCP 工具 -----↑
 缓存断点在这里 →

// 错误排序（缓存失效）：
[Bash, mcp__server1__tool1, FileRead, ...]
 ↑--- 交错排序会导致缓存键不匹配 ---↑
```

---

## 8. 动态工具加载与搜索

### 8.1 工具搜索机制

```typescript
// src/tools/ToolSearchTool/ToolSearchTool.ts
// 当工具数量过多时，使用 ToolSearch 动态发现工具

class ToolSearchTool {
  async *execute(input, context) {
    const { query } = input
    
    // 搜索可用工具
    const allTools = context.getAppState().tools
    const results = fuzzySearch(query, allTools)
    
    // 返回工具引用（而非完整 schema）
    yield {
      type: 'tool_reference',
      tools: results.slice(0, 10),
    }
  }
}
```

### 8.2 延迟工具加载

```typescript
// src/services/api/claude.ts
// 工具搜索启用时，延迟加载部分工具以减少初始请求大小

function shouldDeferTool(tool: Tool): boolean {
  // MCP 工具通常延迟加载
  if (isMcpTool(tool)) return true
  
  // LSP 工具延迟加载
  if (shouldDeferLspTool(tool)) return true
  
  return false
}

// 构建 API 请求时过滤工具
const filteredTools = tools.filter(tool => {
  if (!deferredToolNames.has(tool.name)) return true
  // ToolSearchTool 始终包含（用于发现更多工具）
  return tool.name === 'ToolSearchTool'
})
```

### 8.3 工具发现流程

```
初始请求（小工具集）:
[Bash, FileRead, FileWrite, SkillTool, ToolSearchTool, ...]
                    ↓
              LLM 调用 ToolSearchTool
                    ↓
          搜索可用工具（包括 MCP、插件等）
                    ↓
          返回工具引用列表
                    ↓
          LLM 选择需要的工具
                    ↓
          后续请求包含新工具
```

---

## 9. 调用流程与执行机制

### 9.1 工具调用完整流程

```
LLM 输出: tool_use { name: "Bash", input: { command: "ls" } }
  │
  ▼
┌─────────────────────────────────────────┐
│ 1. 工具查找                              │
│    - 在工具池中查找 "Bash"               │
│    - 找到 BashTool 实例                  │
└────────────┬────────────────────────────┘
             │
             ▼
┌─────────────────────────────────────────┐
│ 2. 输入验证                             │
│    - 验证 input 符合 inputSchema         │
│    - 失败 → 返回错误                     │
└────────────┬────────────────────────────┘
             │
             ▼
┌─────────────────────────────────────────┐
│ 3. 权限检查 (hasPermissionsToUseTool)    │
│    - Hook 拦截                            │
│    - 权限模式检查                         │
│    - 规则匹配 (allow/deny/ask)           │
│    - 工具特定检查                         │
│    - 失败 → 拒绝或询问                    │
└────────────┬────────────────────────────┘
             │
             ▼
┌─────────────────────────────────────────┐
│ 4. 工具执行                            │
│    - 并发/串行调度                       │
│    - 执行 tool.execute(input, context)   │
│    - 流式输出结果                        │
└────────────┬────────────────────────────┘
             │
             ▼
┌─────────────────────────────────────────┐
│ 5. 结果处理                             │
│    - 格式化结果                          │
│    - 添加到对话历史                      │
│    - 继续 ReAct 循环                     │
└─────────────────────────────────────────┘
```

### 9.2 技能调用流程

```
LLM 输出: tool_use { name: "SkillTool", input: { command: "build", args: "production" } }
  │
  ▼
1. SkillTool.checkPermissions()
   ├─ 检查技能是否存在
   ├─ 检查 allowed-tools 规则
   └─ 返回 allow/ask/deny
  │
  ▼
2. SkillTool.execute()
   ├─ 查找技能命令
   ├─ 创建子代理上下文
   ├─ 应用技能的系统提示
   ├─ 运行 runAgent()
   │   └─ 子代理 ReAct 循环
   │       ├─ 加载技能指令
   │       ├─ 执行工具调用
   │       └─ 返回结果
   └─ 提取结果文本
  │
  ▼
3. 返回给主代理
   └─ 继续主代理循环
```

### 9.3 MCP 工具调用流程

```
LLM 输出: tool_use { name: "mcp__github__create_issue", input: {...} }
  │
  ▼
1. MCPTool.checkPermissions()
   ├─ 检查 MCP 服务器权限
   ├─ 检查工具权限
   └─ 返回 allow/ask/deny
  │
  ▼
2. MCPTool.execute()
   ├─ 获取 MCP 客户端
   ├─ 调用远程工具
   │   └─ client.callTool({
   │         method: 'tools/call',
   │         name: 'create_issue',
   │         arguments: input,
   │       })
   ├─ 处理响应
   └─ 返回结果
  │
  ▼
3. 返回给 LLM
   └─ 继续循环
```

### 9.4 插件组件调用流程

```
插件提供的组件（命令、代理、钩子）:

1. 插件命令 → 作为技能加载
   └─ 出现在技能列表中
   └─ 通过 SkillTool 调用
   └─ 在子代理中执行

2. 插件代理 → 作为自定义代理
   └─ 出现在代理列表中
   └─ 通过 AgentTool 调用
   └─ 创建新的子代理实例

3. 插件钩子 → 注册到钩子系统
   └─ 在特定事件触发时执行
   └─ 例如：pre_compact, post_sampling
```

---

## 10. 总结与最佳实践

### 10.1 优先级总结

| 组件类型 | 优先级 | 加载时机 | 调用方式 |
|---------|-------|---------|---------|
| **内置工具** | 最高 | 启动时 | LLM 直接调用 |
| **MCP 工具** | 高 | 连接时 | LLM 通过名称调用 |
| **技能** | 中 | 扫描时 | 通过 SkillTool 调用 |
| **插件命令** | 中 | 插件加载时 | 作为技能调用 |
| **插件代理** | 中 | 插件加载时 | 通过 AgentTool 调用 |
| **插件钩子** | 低 | 事件触发时 | 自动执行 |

### 10.2 工具池组装规则

1. **内置工具优先**：名称冲突时，内置工具覆盖 MCP 工具
2. **前缀连续性**：内置工具保持连续前缀（缓存优化）
3. **按名称排序**：工具池按名称字母排序（确定性）
4. **权限过滤**：拒绝规则在组装时应用（提前过滤）

### 10.3 性能优化建议

1. **延迟工具加载**：
   - 使用 ToolSearch 动态发现工具
   - 减少初始请求大小
   - 提高缓存命中率

2. **缓存友好排序**：
   - 内置工具保持连续前缀
   - 避免 MCP 工具插入内置工具之间
   - 稳定排序算法

3. **权限规则优化**：
   - 在组装时应用拒绝规则
   - 避免在每次调用时重复检查
   - 使用规则缓存

### 10.4 安全最佳实践

1. **权限隔离**：
   - 子代理继承过滤后的权限
   - MCP 工具独立权限检查
   - 插件组件沙箱化

2. **工具限制**：
   - 每个代理最多 5-10 个工具
   - 使用工具搜索动态发现
   - 协调器模式限制可用工具

3. **插件验证**：
   - 验证插件来源（市场 vs 内联）
   - 检查插件权限策略
   - 隔离插件执行环境

### 10.5 架构优势

1. **模块化**：工具、技能、插件、MCP 独立系统
2. **可扩展**：动态发现和加载机制
3. **安全**：多层权限检查
4. **高效**：缓存优化和延迟加载
5. **灵活**：特性门控和环境适配

---

## 附录：关键文件索引

| 文件 | 作用 |
|------|------|
| `src/tools.ts` | 工具池组装、内置工具定义 |
| `src/utils/toolPool.ts` | 工具池合并和协调器过滤 |
| `src/skills/loadSkillsDir.ts` | 技能发现和加载 |
| `src/utils/plugins/pluginLoader.ts` | 插件加载系统 |
| `src/utils/plugins/mcpPluginIntegration.ts` | 插件 MCP 集成 |
| `src/tools/SkillTool/SkillTool.ts` | 技能执行 |
| `src/tools/AgentTool/runAgent.ts` | 子代理执行 |
| `src/services/api/claude.ts` | API 层工具过滤和缓存 |
| `src/tools/ToolSearchTool/` | 工具搜索实现 |
