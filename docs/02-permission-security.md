# Claude Code 权限越界防护机制深度分析

## 概述

Claude Code 采用了**多层纵深防御 (Defense in Depth)** 架构来防止 LLM 权限越界，包含 **7 层防护机制**。

---

## 🛡️ 权限控制架构

```
┌─────────────────────────────────────────────────────────────┐
│                    用户交互层 (Interactive UI)                │
│  - 权限请求对话框                                              │
│  - 用户批准/拒绝                                               │
│  - Hook 拦截                                                  │
└────────────────────┬────────────────────────────────────────┘
                     │
                     ▼
┌─────────────────────────────────────────────────────────────┐
│               权限模式层 (Permission Modes)                   │
│  - default: 每次询问                                          │
│  - acceptEdits: 自动接受编辑                                   │
│  - auto: AI 分类器决策                                        │
│  - dontAsk: 自动拒绝                                          │
│  - bypassPermissions: 绕过 (需授权)                            │
└────────────────────┬────────────────────────────────────────┘
                     │
                     ▼
┌─────────────────────────────────────────────────────────────┐
│              权限规则层 (Permission Rules)                    │
│  ┌──────────────┬──────────────┬──────────────┐             │
│  │ alwaysAllow  │ alwaysDeny   │  alwaysAsk   │             │
│  │  (白名单)     │  (黑名单)     │  (强制询问)   │             │
│  └──────────────┴──────────────┴──────────────┘             │
│  规则来源: CLI参数 / 会话 / 配置文件 / 命令                    │
└────────────────────┬────────────────────────────────────────┘
                     │
                     ▼
┌─────────────────────────────────────────────────────────────┐
│           工具检查层 (tool.checkPermissions)                  │
│  - BashTool: 命令分类、危险命令检测                             │
│  - FileTools: 路径验证、沙箱检查                               │
│  - AgentTool: 子代理权限隔离                                   │
└────────────────────┬────────────────────────────────────────┘
                     │
                     ▼
┌─────────────────────────────────────────────────────────────┐
│            路径验证层 (Path Validation)                       │
│  - 工作目录检查                                                │
│  - 沙箱写允许列表                                             │
│  - 危险路径检测 (根目录、Home、UNC)                            │
│  - Shell 展开语法阻止                                         │
│  - Glob 模式限制                                              │
└────────────────────┬────────────────────────────────────────┘
                     │
                     ▼
┌─────────────────────────────────────────────────────────────┐
│          AI 分类器层 (Auto Mode Classifier)                   │
│  - Transcript Classifier: 上下文感知决策                       │
│  - Bash Classifier: 语义命令匹配                              │
│  - YOLO Classifier: 危险行为分类                               │
│  - acceptEdits 快速路径 (跳过分类器)                           │
│  - 安全工具允许列表 (跳过分类器)                                │
└────────────────────┬────────────────────────────────────────┘
                     │
                     ▼
┌─────────────────────────────────────────────────────────────┐
│            沙箱隔离层 (Sandbox Isolation)                     │
│  - 文件系统沙箱 (允许列表 + 拒绝列表)                           │
│  - 网络访问控制                                                │
│  - 进程隔离                                                   │
└─────────────────────────────────────────────────────────────┘
```

---

## 1️⃣ 权限模式层 (Permission Modes)

### 模式定义

```typescript
// src/utils/permissions/PermissionMode.ts
type PermissionMode = 
  | 'default'              // 标准模式：每次工具调用都询问用户
  | 'acceptEdits'          // 自动接受文件编辑（工作目录内）
  | 'auto'                 // AI 分类器自动决策
  | 'dontAsk'              // 不询问：自动拒绝所有请求
  | 'bypassPermissions'    // 绕过权限（需用户明确授权）
  | 'plan'                 // 计划模式：只读，不执行
```

### 模式转换保护

```typescript
// src/utils/permissions/permissions.ts
// dontAsk 模式转换：在最终返回时强制转换 'ask' → 'deny'
if (result.behavior === 'ask') {
  if (appState.toolPermissionContext.mode === 'dontAsk') {
    return {
      behavior: 'deny',
      decisionReason: { type: 'mode', mode: 'dontAsk' },
      message: DONT_ASK_REJECT_MESSAGE(tool.name),
    }
  }
}
```

---

## 2️⃣ 权限规则层 (Permission Rules)

### 规则系统

```typescript
// src/utils/permissions/PermissionRule.ts
type PermissionBehavior = 'allow' | 'deny' | 'ask'

type PermissionRule = {
  source: PermissionRuleSource  // 规则来源
  ruleBehavior: PermissionBehavior
  ruleValue: {
    toolName: string            // 工具名称
    ruleContent?: string        // 可选内容（如命令前缀）
  }
}

// 规则来源优先级
const PERMISSION_RULE_SOURCES = [
  'cliArg',        // CLI 参数（最高优先级）
  'command',       // 命令级别
  'session',       // 会话期间
  'user',          // 用户配置
  'project',       // 项目配置
  'managed',       // 托管规则（最低优先级）
]
```

### 规则示例

```
Bash(*)                    // 允许所有 Bash 命令
Bash(git:*)                // 允许 git 开头的命令
FileRead(/path/to/dir/*)   // 允许读取目录
mcp__server1               // 允许 MCP 服务器所有工具
mcp__server1__*            // 通配符允许
Agent(Explore)             // 拒绝 Explore 子代理
```

### 规则匹配顺序

```typescript
// 1. 检查整个工具是否在白名单
toolAlwaysAllowedRule(context, tool)

// 2. 检查工具是否在黑名单
getDenyRuleForTool(context, tool)

// 3. 检查工具是否强制询问
getAskRuleForTool(context, tool)

// 4. 检查子代理拒绝规则
getDenyRuleForAgent(context, agentToolName, agentType)

// 5. 检查内容特定规则
tool.checkPermissions(input, context)
```

---

## 3️⃣ 危险模式检测 (Dangerous Patterns)

### 危险 Bash 模式

```typescript
// src/utils/permissions/dangerousPatterns.ts
export const CROSS_PLATFORM_CODE_EXEC = [
  // 解释器（可执行任意代码）
  'python', 'python3', 'node', 'deno', 'tsx', 
  'ruby', 'perl', 'php', 'lua',
  
  // 包运行器
  'npx', 'bunx', 'npm run', 'yarn run', 'pnpm run', 'bun run',
  
  // Shell
  'bash', 'sh',
  
  // 远程命令执行
  'ssh',
]

export const DANGEROUS_BASH_PATTERNS = [
  ...CROSS_PLATFORM_CODE_EXEC,
  'zsh', 'fish', 'eval', 'exec', 'env', 'xargs', 'sudo',
  
  // Anthropic 内部工具（ant-only）
  'fa run', 'coo', 'gh', 'gh api', 'curl', 'wget', 
  'git', 'kubectl', 'aws', 'gcloud', 'gsutil',
]
```

### 自动模式规则清理

```typescript
// 进入 auto 模式时，自动移除危险的允许规则
// src/utils/permissions/permissionSetup.ts
function stripDangerousRules(allowRules: PermissionRule[]): PermissionRule[] {
  return allowRules.filter(rule => 
    !isDangerousBashPermission(rule.ruleValue.ruleContent) &&
    !isOverlyBroadPowerShellAllowRule(rule.ruleValue.ruleContent)
  )
}
```

---

## 4️⃣ 路径验证层 (Path Validation)

### 核心验证逻辑

```typescript
// src/utils/permissions/pathValidation.ts
export function isPathAllowed(
  resolvedPath: string,
  context: ToolPermissionContext,
  operationType: 'read' | 'write' | 'create',
): PathCheckResult {
  
  // 1. 先检查拒绝规则（优先级最高）
  const denyRule = matchingRuleForInput(resolvedPath, context, 'deny')
  if (denyRule) return { allowed: false }
  
  // 2. 内部可编辑路径检查（.claude/ 下的文件）
  if (operationType !== 'read') {
    const internalEdit = checkEditableInternalPath(resolvedPath)
    if (internalEdit.behavior === 'allow') return { allowed: true }
  }
  
  // 2.5. 综合安全检查（Windows 模式、Claude 配置、危险文件）
  if (operationType !== 'read') {
    const safetyCheck = checkPathSafetyForAutoEdit(resolvedPath)
    if (!safetyCheck.safe) return { allowed: false }
  }
  
  // 3. 检查工作目录
  if (pathInAllowedWorkingPath(resolvedPath, context)) {
    if (operationType === 'read' || context.mode === 'acceptEdits') {
      return { allowed: true }
    }
  }
  
  // 3.5. 内部可读路径（项目临时目录、会话记忆等）
  if (operationType === 'read') {
    const internalRead = checkReadableInternalPath(resolvedPath)
    if (internalRead.behavior === 'allow') return { allowed: true }
  }
  
  // 3.7. 沙箱写允许列表
  if (operationType !== 'read' && isPathInSandboxWriteAllowlist(resolvedPath)) {
    return { allowed: true }
  }
  
  // 4. 检查允许规则
  const allowRule = matchingRuleForInput(resolvedPath, context, 'allow')
  if (allowRule) return { allowed: true }
  
  // 5. 默认拒绝
  return { allowed: false }
}
```

### 安全验证清单

| 验证项 | 检测内容 | 示例 |
|-------|---------|------|
| **路径遍历** | `../` 攻击 | `/etc/passwd` → `../../etc/passwd` |
| **UNC 路径** | Windows 网络路径 | `\\server\share\file` |
| **Tilde 变体** | Shell 展开绕过 | `~root/.ssh/id_rsa` |
| **Shell 展开** | 环境变量/命令替换 | `$HOME/.ssh`, `$(pwd)` |
| **Glob 模式写** | 写入操作中的通配符 | `/dir/*.txt` |
| **危险删除** | 根目录/Home 删除 | `rm -rf /`, `rm -rf ~` |
| **Windows 驱动** | 驱动根目录/子目录 | `C:\`, `C:\Windows` |

---

## 5️⃣ AI 分类器层 (Auto Mode Classifier)

### 分类器决策流程

```typescript
// src/utils/permissions/permissions.ts
// 进入 auto 模式时的决策树：

// 1. 非分类器可批准的安全检查 → 直接拒绝
if (result.decisionReason?.type === 'safetyCheck' && 
    !result.decisionReason.classifierApprovable) {
  return { behavior: 'deny' }
}

// 2. 需要用户交互的工具 → 跳过分类器
if (tool.requiresUserInteraction?.() && result.behavior === 'ask') {
  return result
}

// 3. acceptEdits 快速路径 → 跳过分类器
const acceptEditsResult = await tool.checkPermissions(input, {
  mode: 'acceptEdits'
})
if (acceptEditsResult.behavior === 'allow') {
  return { behavior: 'allow' }  // 跳过分类器
}

// 4. 安全工具允许列表 → 跳过分类器
if (isAutoModeAllowlistedTool(tool.name)) {
  return { behavior: 'allow' }  // 跳过分类器
}

// 5. 运行分类器
const action = formatActionForClassifier(tool.name, input)
const classifierResult = await classifyYoloAction(
  context.messages,  // 完整对话上下文
  action,             // 要执行的操作
  tools,              // 可用工具列表
  toolPermissionContext,
  abortSignal
)
```

### 分类器类型

| 分类器 | 功能 | 文件 |
|-------|------|------|
| **Transcript Classifier** | 基于完整对话上下文的语义决策 | `classifierDecision.ts` |
| **Bash Classifier** | 语义 Shell 命令匹配 | `bashClassifier.ts` |
| **YOLO Classifier** | 危险行为分类（auto 模式） | `yoloClassifier.ts` |

### 分类器失败保护

```typescript
// 30 分钟刷新周期（fail-closed）
const CLASSIFIER_FAIL_CLOSED_REFRESH_MS = 30 * 60 * 1000

// 分类器不可用时构建安全失败
function buildClassifierUnavailableMessage(): string {
  return 'Classifier is currently unavailable. Please try again later.'
}
```

---

## 6️⃣ 拒绝追踪 (Denial Tracking)

### 连续拒绝保护

```typescript
// src/utils/permissions/denialTracking.ts
type DenialTrackingState = {
  consecutiveDenials: number    // 连续拒绝次数
  totalDenials: number          // 总拒绝次数
  lastDenialTime: number        // 上次拒绝时间戳
}

const DENIAL_LIMITS = {
  MAX_CONSECUTIVE_DENIALS: 3,   // 最大连续拒绝
  FALLBACK_WINDOW_MS: 5 * 60 * 1000,  // 5 分钟窗口
}

// 超过限制时回退到询问模式
function shouldFallbackToPrompting(state: DenialTrackingState): boolean {
  if (state.consecutiveDenials >= DENIAL_LIMITS.MAX_CONSECUTIVE_DENIALS) {
    const timeSinceLastDenial = Date.now() - state.lastDenialTime
    if (timeSinceLastDenial < DENIAL_LIMITS.FALLBACK_WINDOW_MS) {
      return true  // 回退到询问
    }
  }
  return false
}
```

---

## 7️⃣ 沙箱隔离层 (Sandbox Isolation)

### 沙箱配置

```typescript
// src/utils/sandbox/sandbox-adapter.ts
class SandboxManager {
  static isSandboxingEnabled: boolean
  
  // 文件系统配置
  static getFsWriteConfig(): {
    allowOnly: string[]       // 允许写入的目录
    denyWithinAllow: string[] // 允许目录中的拒绝目录
  }
}
```

### 沙箱允许列表

```typescript
// 沙箱写允许列表检查
export function isPathInSandboxWriteAllowlist(resolvedPath: string): boolean {
  if (!SandboxManager.isSandboxingEnabled) return false
  
  const { allowOnly, denyWithinAllow } = SandboxManager.getFsWriteConfig()
  
  return pathsToCheck.every(p => {
    // 先检查拒绝列表
    for (const denyPath of resolvedDeny) {
      if (pathInWorkingPath(p, denyPath)) return false
    }
    // 再检查允许列表
    return resolvedAllow.some(allowPath => pathInWorkingPath(p, allowPath))
  })
}
```

---

## 子代理权限隔离

### 独立权限上下文

```typescript
// src/tools/AgentTool/runAgent.ts
// 每个子代理拥有：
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

### 子代理权限继承

```typescript
// 子代理从父代理继承权限时的过滤
function filterInheritedPermissions(
  parentContext: ToolPermissionContext,
  agentConfig: AgentConfig
): ToolPermissionContext {
  return {
    ...parentContext,
    // 拒绝继承危险规则
    alwaysAllowRules: stripDangerousRules(parentContext.alwaysAllowRules),
    // 可添加自己的规则
    alwaysAllowRules: [
      ...parentRules,
      ...agentConfig.additionalAllowRules,
    ],
  }
}
```

---

## Hook 系统

### PermissionRequest Hook

```typescript
// 工具调用前的 Hook 拦截
async function runPermissionRequestHooksForHeadlessAgent(
  tool: Tool,
  input: { [key: string]: unknown },
  toolUseID: string,
  context: ToolUseContext,
): Promise<PermissionDecision | null> {
  
  for await (const hookResult of executePermissionRequestHooks(
    tool.name,
    toolUseID,
    input,
    context,
    permissionMode,
    suggestions,
    abortSignal,
  )) {
    const decision = hookResult.permissionRequestResult
    
    // Hook 可以允许或拒绝
    if (decision.behavior === 'allow') {
      return { behavior: 'allow', updatedInput: decision.updatedInput }
    }
    if (decision.behavior === 'deny') {
      return { behavior: 'deny', message: decision.message }
    }
  }
  
  return null  // Hook 未决定，继续正常流程
}
```

---

## 权限检查执行流程

```
用户请求
  │
  ▼
┌─────────────────────────────────────────┐
│  hasPermissionsToUseTool()              │
│  (src/utils/permissions/permissions.ts) │
└────────────┬────────────────────────────┘
             │
             ▼
  ┌──────────────────────┐
  │ Step 1: Hook 拦截     │ ← PermissionRequest Hooks
  └──────┬───────────────┘
         │
         ▼
  ┌──────────────────────┐
  │ Step 2: 权限模式检查   │ ← dontAsk → 自动拒绝
  └──────┬───────────────┘
         │
         ▼
  ┌──────────────────────┐
  │ Step 3: 工具白名单     │ ← toolAlwaysAllowedRule
  └──────┬───────────────┘
         │
         ▼
  ┌──────────────────────┐
  │ Step 4: 工具黑名单     │ ← getDenyRuleForTool
  └──────┬───────────────┘
         │
         ▼
  ┌──────────────────────┐
  │ Step 5: 强制询问       │ ← getAskRuleForTool
  └──────┬───────────────┘
         │
         ▼
  ┌──────────────────────┐
  │ Step 6: 工具特定检查   │ ← tool.checkPermissions()
  └──────┬───────────────┘
         │
         ▼
  ┌──────────────────────┐
  │ Step 7: acceptEdits   │ ← 快速路径（跳过分类器）
  └──────┬───────────────┘
         │
         ▼
  ┌──────────────────────┐
  │ Step 8: 安全工具列表   │ ← isAutoModeAllowlistedTool
  └──────┬───────────────┘
         │
         ▼
  ┌──────────────────────┐
  │ Step 9: AI 分类器     │ ← classifyYoloAction
  └──────┬───────────────┘
         │
         ▼
  ┌──────────────────────┐
  │ Step 10: 用户询问     │ ← 显示权限对话框
  └──────┬───────────────┘
         │
         ▼
  允许 / 拒绝
```

---

## 关键安全特性

### 1. 纵深防御 (Defense in Depth)

- **多层检查**：规则 → 路径 → 分类器 → 用户 → 沙箱
- **独立失效保护**：每层都可独立拒绝，不会因单层失效导致越界

### 2. Fail-Closed 设计

```typescript
// 分类器不可用时自动拒绝
if (!classifierAvailable) {
  return { 
    behavior: 'deny',
    message: buildClassifierUnavailableMessage()
  }
}

// Hook 失败时回退到自动拒绝
catch (error) {
  logError(new Error('PermissionRequest hook failed'))
  // 不抛出异常，回退到 auto-deny
}
```

### 3. TOCTOU 防护

```typescript
// 阻止 Shell 展开语法（TOCTOU 漏洞）
if (cleanPath.includes('$') || cleanPath.includes('%') || 
    cleanPath.startsWith('=')) {
  return {
    allowed: false,
    reason: 'Shell expansion syntax in paths requires manual approval',
  }
}

// 阻止 Tilde 变体
if (cleanPath.startsWith('~') && !cleanPath.startsWith('~/')) {
  return {
    allowed: false,
    reason: 'Tilde expansion variants require manual approval',
  }
}
```

### 4. 路径规范化

```typescript
// 解析所有符号链接（防止符号链接绕过）
const { resolvedPath, isCanonical } = safeResolvePath(fs, absolutePath)

// 检查所有可能的路径表示
const pathsToCheck = getPathsForPermissionCheck(resolvedPath)
```

### 5. 连续拒绝保护

```typescript
// 防止 LLM 不断尝试被拒绝的操作
if (shouldFallbackToPrompting(denialState)) {
  return { 
    behavior: 'deny',
    message: 'Too many consecutive denials. User approval required.'
  }
}
```

---

## 权限模式转换保护

### 不可绕过的转换

```typescript
// dontAsk 模式在最终返回时强制转换（防止早期 bypass）
export const hasPermissionsToUseTool: CanUseToolFn = async (...) => {
  const result = await hasPermissionsToUseToolInner(...)
  
  // 在所有检查后，强制应用 dontAsk 模式
  if (result.behavior === 'ask' && mode === 'dontAsk') {
    return { behavior: 'deny' }  // 无法绕过
  }
  
  return result
}
```

### acceptEdits 模式保护

```typescript
// Agent 和 REPL 工具不允许 acceptEdits 快速路径
if (tool.name === AGENT_TOOL_NAME || tool.name === REPL_TOOL_NAME) {
  // 必须经过分类器检查
  skip acceptEdits fast path
}
```

---

## 总结

Claude Code 的权限防护采用 **7 层纵深防御**：

| 层级 | 防护机制 | 防绕过 |
|-----|---------|-------|
| 1 | Hook 拦截 | ✅ 可中断执行 |
| 2 | 权限模式 | ✅ 强制转换（dontAsk） |
| 3 | 权限规则 | ✅ 多来源、优先级 |
| 4 | 路径验证 | ✅ 规范化 + TOCTOU 防护 |
| 5 | AI 分类器 | ✅ 失败时 fail-closed |
| 6 | 拒绝追踪 | ✅ 连续拒绝回退 |
| 7 | 沙箱隔离 | ✅ 文件系统级隔离 |

**核心原则**：
1. **默认拒绝**：未明确允许的都拒绝
2. **多层独立**：每层都可独立拒绝
3. **失败安全**：异常/不可用时默认拒绝
4. **不可绕过**：关键检查无法被早期返回绕过
5. **上下文感知**：AI 分类器查看完整对话历史
