# Claude Code 核心工具实现深度分析

## 目录

1. [BashTool - Shell 命令执行](#1-bashtool---shell-命令执行)
2. [File 工具 - 文件读写编辑](#2-file-工具---文件读写编辑)
3. [AgentTool - 子代理派生](#3-agenttool---子代理派生)
4. [MCPTool - MCP 协议集成](#4-mcptool---mcp-协议集成)
5. [SkillTool - 可复用工作流](#5-skilltool---可复用工作流)
6. [WebFetch/WebSearch - 网络访问](#6-webfetchwebsearch---网络访问)

---

## 1. BashTool - Shell 命令执行

### 1.1 架构概览

```
BashTool
  │
  ├─ bashSecurity.ts        # 安全验证（20+ 检查项）
  ├─ bashPermissions.ts     # 权限检查与规则匹配
  ├─ bashCommandHelpers.ts  # 命令解析与分段
  ├─ commandSemantics.ts    # 语义分析
  ├─ pathValidation.ts      # 路径验证
  ├─ sedEditParser.ts       # sed 编辑解析
  ├─ sedValidation.ts       # sed 验证
  ├─ shouldUseSandbox.ts    # 沙箱决策
  ├─ destructiveCommandWarning.ts  # 破坏性命令警告
  └─ modeValidation.ts      # 模式验证
```

### 1.2 安全验证层（bashSecurity.ts）

**20+ 安全检查项：**

```typescript
const BASH_SECURITY_CHECK_IDS = {
  INCOMPLETE_COMMANDS: 1,           // 不完整命令片段
  JQ_SYSTEM_FUNCTION: 2,            // jq 系统函数
  JQ_FILE_ARGUMENTS: 3,             // jq 文件参数
  OBFUSCATED_FLAGS: 4,              // 混淆标志
  SHELL_METACHARACTERS: 5,          // Shell 元字符
  DANGEROUS_VARIABLES: 6,           // 危险变量
  NEWLINES: 7,                      // 换行符注入
  DANGEROUS_PATTERNS_COMMAND_SUBSTITUTION: 8,   // 命令替换
  DANGEROUS_PATTERNS_INPUT_REDIRECTION: 9,      // 输入重定向
  DANGEROUS_PATTERNS_OUTPUT_REDIRECTION: 10,    // 输出重定向
  IFS_INJECTION: 11,                // IFS 注入
  GIT_COMMIT_SUBSTITUTION: 12,      // Git 提交替换
  PROC_ENVIRON_ACCESS: 13,          // /proc/environ 访问
  MALFORMED_TOKEN_INJECTION: 14,    // 畸形令牌注入
  BACKSLASH_ESCAPED_WHITESPACE: 15, // 反斜杠转义空格
  BRACE_EXPANSION: 16,              // 大括号展开
  CONTROL_CHARACTERS: 17,           // 控制字符
  UNICODE_WHITESPACE: 18,           // Unicode 空白字符
  MID_WORD_HASH: 19,                // 词中哈希
  ZSH_DANGEROUS_COMMANDS: 20,       // Zsh 危险命令
  BACKSLASH_ESCAPED_OPERATORS: 21,  // 反斜杠转义操作符
  COMMENT_QUOTE_DESYNC: 22,         // 注释引号失步
  QUOTED_NEWLINE: 23,               // 引号换行
}
```

### 1.3 命令替换检测

```typescript
// 检测所有命令替换模式
const COMMAND_SUBSTITUTION_PATTERNS = [
  { pattern: /<\(/, message: 'process substitution <()' },
  { pattern: />\(/, message: 'process substitution >()' },
  { pattern: /=\(/, message: 'Zsh process substitution =()' },
  { pattern: /\$\(/, message: '$() command substitution' },
  { pattern: /\$\{/, message: '${} parameter substitution' },
  { pattern: /\$\[/, message: '$[] legacy arithmetic expansion' },
  { pattern: /~\[/, message: 'Zsh-style parameter expansion' },
  // ... 更多模式
]
```

### 1.4 Zsh 特定危险命令

```typescript
const ZSH_DANGEROUS_COMMANDS = new Set([
  'zmodload',     // 模块加载网关
  'emulate',      // 模拟模式（eval 等效）
  'sysopen',      // 文件打开
  'sysread',      // 文件读取
  'syswrite',     // 文件写入
  'zpty',         // 伪终端执行
  'ztcp',         // TCP 连接
  'zf_rm',        // 内置 rm
  'zf_mv',        // 内置 mv
  // ... 更多
])
```

### 1.5 安全 Heredoc 检测

```typescript
// 允许安全的 heredoc 在替换中使用
// 形式：$(cat <<'DELIM'\n...\nDELIM)
function isSafeHeredoc(command: string): boolean {
  // 1. 必须是单引号或转义的定界符（字面文本）
  // 2. 关闭定界符必须单独成行
  // 3. $() 必须在参数位置，不能在命令名位置
  // 4. 剩余文本必须通过所有验证器
  // 5. 无嵌套匹配
}
```

### 1.6 分段命令权限检查

```typescript
// 处理复合命令（&&、||、;、管道）
async function segmentedCommandPermissionResult(
  input,
  segments: string[],
  bashToolHasPermissionFn,
): Promise<PermissionResult> {
  // 1. 检查多个 cd 命令
  // 2. 检查 cd+git 跨管道段（防止裸仓库攻击）
  // 3. 逐段检查权限
  // 4. 任何段被拒绝 → 整体拒绝
  // 5. 所有段允许 → 整体允许
  // 6. 否则 → 询问用户
}
```

### 1.7 沙箱决策（shouldUseSandbox.ts）

```typescript
export function shouldUseSandbox(input): boolean {
  // 1. 沙箱未启用 → false
  // 2. 显式禁用沙箱且策略允许 → false
  // 3. 命令包含排除命令 → false
  // 4. 否则 → true（使用沙箱）
}

// 排除命令匹配（支持前缀、精确、通配符）
function containsExcludedCommand(command: string): boolean {
  // 1. 动态配置排除（ant-only）
  // 2. 用户配置排除
  // 3. 分段检查（&&、||、;）
  // 4. 剥离环境变量和安全包装器后匹配
}
```

### 1.8 执行流程

```
用户命令
  │
  ├─→ 空命令检查
  ├─→ 不完整命令检查
  ├─→ 安全 Heredoc 检测（快速路径）
  ├─→ 命令替换检测
  ├─→ Zsh 危险命令检测
  ├─→ Shell 元字符检查
  ├─→ 引号内容检查
  ├─→ 控制字符检查
  ├─→ Unicode 空白检查
  ├─→ IFS 注入检查
  ├─→ /proc/environ 访问检查
  ├─→ Git 提交替换检查
  ├─→ 路径验证
  ├─→ 权限规则匹配
  └─→ 沙箱决策
```

---

## 2. File 工具 - 文件读写编辑

### 2.1 FileReadTool 实现

```typescript
// src/tools/FileReadTool/FileReadTool.ts
class FileReadTool {
  async checkPermissions(input, context): Promise<PermissionDecision> {
    return checkReadPermissionForTool(
      input.path,
      context,
      'read'
    )
  }

  async *execute(input, context) {
    // 1. 路径展开（~、相对路径）
    const filePath = expandPath(input.path, context.cwd)
    
    // 2. 阻止设备路径（/dev/zero, /dev/random 等）
    if (isBlockedDevicePath(filePath)) {
      return { error: 'Blocked device path' }
    }
    
    // 3. macOS 截屏路径解析（空格字符差异）
    const actualPath = getAlternateScreenshotPath(filePath) ?? filePath
    
    // 4. 文件类型检测
    const extension = getFileExtensionForAnalytics(actualPath)
    
    // 5. 特殊文件处理
    if (isPDFExtension(extension)) {
      return yield readPDFPages(actualPath, input.pages)
    }
    if (extension === 'ipynb') {
      return yield readNotebook(actualPath)
    }
    if (IMAGE_EXTENSIONS.has(extension)) {
      return yield readAndProcessImage(actualPath)
    }
    
    // 6. Token 限制检查
    const tokenCount = roughTokenCountEstimationForFileType(actualPath)
    if (tokenCount > maxTokens) {
      throw new MaxFileReadTokenExceededError(tokenCount, maxTokens)
    }
    
    // 7. 读取文件内容
    const content = await readFileInRange(actualPath, input.offset, input.limit)
    
    // 8. 通知监听器
    fileReadListeners.forEach(listener => listener(actualPath, content))
    
    // 9. 返回结果
    yield renderToolResult(content)
  }
}
```

### 2.2 阻止的设备路径

```typescript
const BLOCKED_DEVICE_PATHS = new Set([
  // 无限输出
  '/dev/zero', '/dev/random', '/dev/urandom', '/dev/full',
  // 阻塞等待输入
  '/dev/stdin', '/dev/tty', '/dev/console',
  // 无意义读取
  '/dev/stdout', '/dev/stderr',
  // fd 别名
  '/dev/fd/0', '/dev/fd/1', '/dev/fd/2',
])

// /proc/self/fd/0-2 和 /proc/<pid>/fd/0-2
function isBlockedDevicePath(filePath: string): boolean {
  if (BLOCKED_DEVICE_PATHS.has(filePath)) return true
  if (filePath.startsWith('/proc/') && 
      (filePath.endsWith('/fd/0') || 
       filePath.endsWith('/fd/1') || 
       filePath.endsWith('/fd/2'))) {
    return true
  }
  return false
}
```

### 2.3 FileWriteTool 实现

```typescript
// src/tools/FileWriteTool/FileWriteTool.ts
class FileWriteTool {
  async checkPermissions(input, context): Promise<PermissionDecision> {
    // 1. 路径验证
    const pathResult = validatePath(input.path, context.cwd, context, 'write')
    if (!pathResult.allowed) return { behavior: 'deny' }
    
    // 2. 工作目录检查
    if (!pathInWorkingDirectory(input.path, context)) {
      return { behavior: 'ask' }  // 工作目录外需要询问
    }
    
    // 3. acceptEdits 模式下自动允许
    if (context.mode === 'acceptEdits') {
      return { behavior: 'allow' }
    }
    
    // 4. 否则询问
    return { behavior: 'ask' }
  }

  async *execute(input, context) {
    // 1. 验证路径
    // 2. 创建目录（如需要）
    // 3. 写入文件
    // 4. 更新文件状态缓存
    // 5. 记录文件操作分析
    // 6. 返回结果
  }
}
```

### 2.4 FileEditTool 实现

```typescript
// src/tools/FileEditTool/FileEditTool.ts
class FileEditTool {
  async checkPermissions(input, context): Promise<PermissionDecision> {
    // 类似 FileWriteTool，但更严格的验证
    // 1. 路径验证
    // 2. 编辑内容安全检查
    // 3. 工作目录检查
    // 4. acceptEdits 模式检查
  }

  async *execute(input, context) {
    // 1. 读取当前文件内容
    // 2. 应用编辑（支持多种格式）
    //    - SEARCH/REPLACE 块
    //    - 行号编辑
    //    - 正则替换
    // 3. 验证编辑结果
    // 4. 写入文件
    // 5. 返回 diff
  }
}
```

### 2.5 文件操作权限检查流程

```
文件路径
  │
  ├─→ 路径验证 (validatePath)
  │     ├─ 路径遍历检测
  │     ├─ UNC 路径检测
  │     ├─ Tilde 变体检测
  │     ├─ Shell 展开检测
  │     └─ Glob 模式检测
  │
  ├─→ isPathAllowed
  │     ├─ 拒绝规则检查
  │     ├─ 内部可编辑路径检查
  │     ├─ 综合安全检查
  │     ├─ 工作目录检查
  │     ├─ 沙箱允许列表检查
  │     └─ 允许规则检查
  │
  └─→ 权限模式检查
        ├─ acceptEdits → 自动允许
        └─ 其他 → 询问
```

---

## 3. AgentTool - 子代理派生

### 3.1 核心函数 runAgent

```typescript
// src/tools/AgentTool/runAgent.ts
export async function* runAgent({
  agentDefinition,        // 代理定义
  promptMessages,         // 提示消息
  toolUseContext,         // 工具使用上下文
  canUseTool,             // 权限检查函数
  isAsync,                // 是否异步
  canShowPermissionPrompts, // 是否可显示权限提示
  forkContextMessages,    // 派生上下文消息
  querySource,            // 查询来源
  override,               // 覆写配置
  model,                  // 模型别名
  maxTurns,               // 最大轮数
  availableTools,         // 可用工具
  allowedTools,           // 允许工具
  // ... 更多参数
}) {
  // 详见下文执行流程
}
```

### 3.2 子代理初始化流程

```typescript
async function initializeAgentMcpServers(
  agentDefinition,
  parentClients,
): Promise<{ clients, tools, cleanup }> {
  // 1. 无代理特定服务器 → 返回父代理客户端
  // 2. 插件限制检查（plugin-only 模式）
  // 3. 遍历代理服务器规格
  //    - 按名称引用 → 使用共享客户端
  //    - 内联定义 → 创建新客户端
  // 4. 连接服务器并获取工具
  // 5. 创建清理函数（仅清理新建的客户端）
  // 6. 返回合并的客户端、工具和清理函数
}
```

### 3.3 子代理执行流程

```
runAgent()
  │
  ├─→ 1. 创建代理 ID 和追踪
  ├─→ 2. 设置转录子目录
  ├─→ 3. 注册 Perfetto 追踪（如启用）
  ├─→ 4. 执行子代理启动钩子
  ├─→ 5. 注册 frontmatter 钩子
  ├─→ 6. 初始化代理特定 MCP 服务器
  ├─→ 7. 解析代理工具池
  ├─→ 8. 构建代理系统提示
  │     ├─ 增强用户上下文
  │     ├─ 增强系统上下文
  │     └─ 设置代理内存限制
  ├─→ 9. 创建独立 QueryEngine
  ├─→ 10. 克隆文件状态缓存（如需要）
  ├─→ 11. 调用 query() 启动代理循环
  │
  ├─→ 异步模式
  │     ├─ 在后台运行
  │     ├─ 通过通知返回结果
  │     └─ 不阻塞父代理
  │
  └─→ 同步模式
        ├─ 阻塞等待完成
        ├─ 记录转录
        └─ 返回结果给父代理
  │
  └─→ 12. 清理资源
        ├─ 清理 MCP 服务器
        ├─ 清除追踪
        ├─ 关闭转录目录
        └─ 清理钩子
```

### 3.4 子代理权限隔离

```typescript
// 每个子代理拥有独立权限上下文
{
  // 独立模型
  model: getAgentModel(agentConfig),
  
  // 独立工具池（可裁剪）
  tools: resolveAgentTools(agentConfig),
  
  // 独立 MCP 服务器
  mcpServers: agentConfig.mcpServers,
  
  // 独立权限上下文
  toolPermissionContext: {
    ...parentContext,
    mode: agentConfig.permissionMode,
    alwaysAllowRules: agentConfig.allowRules,
    alwaysDenyRules: agentConfig.denyRules,
  },
  
  // 独立转录文件
  transcriptFile: agentConfig.transcriptFile,
}
```

### 3.5 内置代理类型

```typescript
// src/tools/AgentTool/builtInAgents.ts
const builtInAgents = [
  'Explore',        // 代码探索代理
  'Plan',           // 计划代理
  'Verification',   // 验证代理
  'GeneralPurpose', // 通用代理
  'ClaudeCodeGuide', // 指南代理
]
```

---

## 4. MCPTool - MCP 协议集成

### 4.1 MCP 架构

```
MCP (Model Context Protocol)
  │
  ├─ MCPTool            # MCP 工具实现
  ├─ MCPServerConnection # 服务器连接
  ├─ MCPConfig          # 配置管理
  ├─ MCPClient          # 客户端实现
  └─ MCPSecurity        # 安全检查
```

### 4.2 MCP 工具执行

```typescript
class MCPTool {
  async checkPermissions(input, context): Promise<PermissionDecision> {
    // 1. 检查 MCP 服务器权限
    // 2. 检查工具权限
    // 3. 检查权限规则
    // 4. 返回权限决策
  }

  async *execute(input, context) {
    // 1. 获取 MCP 客户端
    // 2. 调用远程工具
    // 3. 处理响应
    // 4. 返回结果
  }
}
```

### 4.3 MCP 服务器连接

```typescript
// src/services/mcp/client.ts
async function connectToServer(
  name: string,
  config: ScopedMcpServerConfig
): Promise<MCPServerConnection> {
  // 1. 解析服务器配置
  // 2. 建立连接（stdio/sse/https）
  // 3. 初始化协议
  // 4. 获取工具列表
  // 5. 返回连接
}

async function fetchToolsForClient(
  client: MCPServerConnection
): Promise<Tools> {
  // 1. 调用 tools/list
  // 2. 解析工具 schema
  // 3. 创建 Tool 实例
  // 4. 返回工具列表
}
```

### 4.4 代理 MCP 继承

```typescript
// 子代理可继承或自定义 MCP 服务器
async function initializeAgentMcpServers(agentDef, parentClients) {
  // 1. 无自定义 → 返回父代理客户端
  // 2. 插件限制检查
  // 3. 处理每个服务器规格
  //    - 字符串引用 → 共享父客户端
  //    - 内联定义 → 新建客户端
  // 4. 连接并获取工具
  // 5. 创建清理函数
}
```

---

## 5. SkillTool - 可复用工作流

### 5.1 Skill 架构

```
Skill (技能)
  │
  ├─ skill.md           # 技能描述和指令
  ├─ scripts/           # 脚本文件
  ├─ references/        # 参考文档
  └─ assets/            # 资源文件
```

### 5.2 Skill 加载和激活

```typescript
// src/skills/loadSkillsDir.ts
async function loadSkillsDir(): Promise<Map<string, Skill>> {
  // 1. 扫描 skills/ 目录
  // 2. 解析每个 skill.md
  // 3. 提取元数据和指令
  // 4. 创建 Skill 实例
  // 5. 返回技能映射
}

async function activateConditionalSkillsForPaths(paths: string[]) {
  // 1. 检查路径是否匹配技能条件
  // 2. 激活符合条件的技能
  // 3. 注入技能指令到系统提示
}
```

### 5.3 Skill 工具执行

```typescript
class SkillTool {
  async checkPermissions(input, context): Promise<PermissionDecision> {
    // 1. 检查技能是否已激活
    // 2. 检查脚本执行权限
    // 3. 检查文件访问权限
    // 4. 返回权限决策
  }

  async *execute(input, context) {
    // 1. 加载技能定义
    // 2. 解析技能指令
    // 3. 执行脚本（如需要）
    // 4. 加载参考文档
    // 5. 构建提示词
    // 6. 返回结果
  }
}
```

---

## 6. WebFetch/WebSearch - 网络访问

### 6.1 WebFetch 工具

```typescript
class WebFetchTool {
  async checkPermissions(input, context): Promise<PermissionDecision> {
    // 1. URL 验证
    // 2. 域名安全检查
    // 3. 阻止内网地址
    // 4. 返回权限决策
  }

  async *execute(input, context) {
    // 1. 验证 URL
    // 2. 发送 HTTP 请求
    // 3. 处理响应
    // 4. 提取文本内容
    // 5. 返回结果
  }
}
```

### 6.2 WebSearch 工具

```typescript
class WebSearchTool {
  async checkPermissions(input, context): Promise<PermissionDecision> {
    // 1. 搜索查询验证
    // 2. 返回权限决策（通常自动允许）
  }

  async *execute(input, context) {
    // 1. 发送搜索请求
    // 2. 解析结果
    // 3. 返回搜索结果
  }
}
```

---

## 工具权限检查对比

| 工具 | checkPermissions 实现 | 关键检查项 |
|-----|----------------------|-----------|
| **BashTool** | bashPermissions.ts | 命令语义分析、危险模式、路径验证 |
| **FileReadTool** | checkReadPermissionForTool | 路径验证、设备阻止、工作目录 |
| **FileWriteTool** | validatePath + 工作目录检查 | 路径验证、工作目录、acceptEdits |
| **FileEditTool** | 类似 FileWriteTool | 路径验证、编辑内容、工作目录 |
| **AgentTool** | 代理配置检查 | 代理类型、权限模式、工具池 |
| **MCPTool** | 服务器权限检查 | MCP 服务器、工具权限 |
| **SkillTool** | 技能和脚本权限 | 技能激活、脚本执行、文件访问 |
| **WebFetch** | URL 验证 | URL 格式、域名安全、内网阻止 |
| **WebSearch** | 查询验证 | 查询格式（轻量检查） |

---

## 核心安全原则

1. **纵深防御**：每个工具都有多层权限检查
2. **默认拒绝**：未明确允许的都被拒绝
3. **上下文感知**：检查考虑工作目录、权限模式、规则
4. **路径规范化**：防止路径遍历和符号链接绕过
5. **语义分析**：不仅看命令字符串，还分析实际语义
6. **沙箱隔离**：高风险命令在沙箱中执行
7. **失败安全**：异常时默认拒绝

---

## 工具执行通用流程

```
工具调用
  │
  ├─→ 1. 输入验证（Schema 检查）
  ├─→ 2. 权限检查（checkPermissions）
  │     ├─ 工具特定验证
  │     ├─ 路径验证（如适用）
  │     ├─ 规则匹配
  │     └─ 权限模式检查
  │
  ├─→ 3. 权限决策
  │     ├─ allow → 继续执行
  │     ├─ deny → 拒绝并返回错误
  │     └─ ask → 显示用户提示
  │
  ├─→ 4. 执行工具（execute）
  │     ├─ 预处理
  │     ├─ 核心操作
  │     ├─ 后处理
  │     └─ 结果渲染
  │
  └─→ 5. 返回结果
```
