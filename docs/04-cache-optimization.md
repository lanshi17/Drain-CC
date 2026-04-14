# Claude Code 缓存与 Token 成本优化深度分析

## 目录

1. [Anthropic API 提示缓存机制](#1-anthropic-api-提示缓存机制)
2. [上下文压缩系统](#2-上下文压缩系统)
3. [缓存微压缩 (Cached Microcompact)](#3-缓存微压缩-cached-microcompact)
4. [提示缓存中断检测](#4-提示缓存中断检测)
5. [Token 估算系统](#5-token-估算系统)
6. [缓存共享策略](#6-缓存共享策略)
7. [成本优化总结](#7-成本优化总结)

---

## 1. Anthropic API 提示缓存机制

### 1.1 缓存基础

Anthropic API 提供**服务器端提示缓存**，通过 `cache_control` 标记实现：

```typescript
// src/services/api/claude.ts
// 缓存键组成（必须完全匹配）
{
  systemPrompt: SystemPrompt,      // 系统提示
  tools: Tool[],                   // 工具列表
  model: string,                   // 模型名称
  messages: Message[],             // 消息前缀
  thinkingConfig: ThinkingConfig   // 思考配置
}
```

### 1.2 缓存标记策略

```typescript
// 缓存控制标记
{
  type: 'text',
  text: '...',
  cache_control: { type: 'ephemeral' }  // 标记可缓存部分
}
```

**缓存类型：**
- **cache_creation_input_tokens**: 创建缓存时的输入 token（付费）
- **cache_read_input_tokens**: 读取缓存时的输入 token（折扣价，约 90% 便宜）

### 1.3 全局缓存策略

```typescript
// src/services/api/claude.ts
type GlobalCacheStrategy = 
  | 'system_prompt'  // 缓存系统提示和工具
  | 'tool_based'     // 基于工具的缓存
  | 'none'           // 不使用缓存

// 决策逻辑
const useGlobalCacheFeature = shouldUseGlobalCacheScope()
const needsToolBasedCacheMarker = 
  useGlobalCacheFeature &&
  filteredTools.some(t => t.isMcp === true && !willDefer(t))

const globalCacheStrategy: GlobalCacheStrategy = useGlobalCacheFeature
  ? needsToolBasedCacheMarker
    ? 'none'  // MCP 工具无法全局缓存
    : 'system_prompt'
  : 'none'
```

### 1.4 缓存范围（Cache Scope）

```typescript
// prompt_caching_scope beta 头
const PROMPT_CACHING_SCOPE_BETA_HEADER = 'prompt-caching-2025-07-31'

// 缓存范围类型
{
  type: 'global',     // 全局缓存（跨会话）
  ttl: '5m' | '1h',   // 5 分钟或 1 小时
}
```

### 1.5 缓存 TTL 管理

```typescript
// src/services/api/promptCacheBreakDetection.ts
const CACHE_TTL_5MIN_MS = 5 * 60 * 1000    // 5 分钟
const CACHE_TTL_1HOUR_MS = 60 * 60 * 1000  // 1 小时

// TTL 决策逻辑
function should1hCacheTTL(overageState, model): boolean {
  // 基于过量使用状态和模型决定
  // 过量使用时保持短 TTL
}
```

---

## 2. 上下文压缩系统

### 2.1 压缩架构概览

```
上下文压缩系统
  │
  ├─ compact.ts              # 核心压缩逻辑
  ├─ autoCompact.ts          # 自动压缩触发
  ├─ microCompact.ts         # 微压缩（逐工具移除）
  ├─ apiMicrocompact.ts      # API 层微压缩
  ├─ sessionMemoryCompact.ts # 会话内存压缩
  ├─ postCompactCleanup.ts   # 压缩后清理
  ├─ compactWarningHook.ts   # 压缩警告钩子
  ├─ grouping.ts             # 消息分组
  └─ prompt.ts               # 压缩提示词
```

### 2.2 压缩触发条件

```typescript
// src/services/compact/autoCompact.ts
// 阈值配置
const AUTOCOMPACT_BUFFER_TOKENS = 13_000      // 自动压缩缓冲区
const WARNING_THRESHOLD_BUFFER_TOKENS = 20_000  // 警告阈值
const ERROR_THRESHOLD_BUFFER_TOKENS = 20_000    // 错误阈值
const MANUAL_COMPACT_BUFFER_TOKENS = 3_000      // 手动压缩缓冲区

// 自动压缩阈值计算
function getAutoCompactThreshold(model: string): number {
  const effectiveContextWindow = getEffectiveContextWindowSize(model)
  return effectiveContextWindow - AUTOCOMPACT_BUFFER_TOKENS
}

// 例如：Sonnet 4 (200K 上下文)
// 自动压缩阈值 = 200,000 - 13,000 = 187,000 tokens
```

### 2.3 压缩触发判断

```typescript
async function shouldAutoCompact(messages, model, querySource): Promise<boolean> {
  // 1. 递归保护（避免死锁）
  if (querySource === 'session_memory' || querySource === 'compact') {
    return false
  }
  
  // 2. 检查是否启用
  if (!isAutoCompactEnabled()) return false
  
  // 3. 反应式模式（仅 API 触发时压缩）
  if (feature('REACTIVE_COMPACT')) {
    if (getFeatureValue('tengu_cobalt_raccoon', false)) {
      return false  // 抑制主动压缩
    }
  }
  
  // 4. 计算当前 token 使用
  const tokenUsage = tokenCountWithEstimation(messages)
  const threshold = getAutoCompactThreshold(model)
  
  return tokenUsage >= threshold
}
```

### 2.4 压缩流程

```typescript
// src/services/compact/compact.ts
async function compactConversation(
  messages: Message[],
  context: ToolUseContext,
  cacheSafeParams: CacheSafeParams,
): Promise<CompactionResult> {
  
  // 1. 执行 PreCompact 钩子
  const hookResult = await executePreCompactHooks(...)
  
  // 2. 构建压缩提示词
  const compactPrompt = getCompactPrompt(customInstructions)
  
  // 3. 流式获取摘要（带重试）
  for (;;) {
    summaryResponse = await streamCompactSummary({
      messages: messagesToSummarize,
      summaryRequest: createUserMessage({ content: compactPrompt }),
      cacheSafeParams,  // 共享父代理缓存
    })
    
    // prompt-too-long 重试逻辑
    if (summary.startsWith(PROMPT_TOO_LONG_ERROR_MESSAGE)) {
      messagesToSummarize = truncateHeadForPTLRetry(messagesToSummarize)
      continue
    }
    break
  }
  
  // 4. 清理文件状态缓存
  context.readFileState.clear()
  
  // 5. 创建压缩后附件（文件、代理、计划等）
  const attachments = await createPostCompactAttachments(...)
  
  // 6. 创建边界标记和摘要消息
  const boundaryMarker = createCompactBoundaryMessage(...)
  const summaryMessages = [createUserMessage({ content: summary })]
  
  // 7. 执行 SessionStart 钩子
  const hookMessages = await processSessionStartHooks('compact', ...)
  
  // 8. 返回结果
  return {
    boundaryMarker,
    summaryMessages,
    attachments,
    hookResults: hookMessages,
    compactionUsage: getTokenUsage(summaryResponse),
  }
}
```

### 2.5 压缩提示词

```typescript
// src/services/compact/prompt.ts
function getCompactPrompt(customInstructions?: string): string {
  return `
Summarize the conversation so far. Focus on:
1. Key decisions made
2. Code changes requested or made
3. Important context about the user's project
4. Any outstanding tasks or next steps

${customInstructions ? `Additional instructions: ${customInstructions}` : ''}

Be concise but comprehensive. The summary should allow continuing the conversation.
  `.trim()
}
```

### 2.6 压缩后消息重组

```typescript
// 压缩后消息顺序
function buildPostCompactMessages(result: CompactionResult): Message[] {
  return [
    result.boundaryMarker,     // 边界标记
    ...result.summaryMessages, // 摘要消息
    ...(result.messagesToKeep ?? []),  // 保留消息（如需要）
    ...result.attachments,     // 附件（文件状态、代理等）
    ...result.hookResults,     // 钩子结果
  ]
}
```

---

## 3. 缓存微压缩 (Cached Microcompact)

### 3.1 架构概览

```typescript
// src/services/compact/microCompact.ts
// 两种微压缩路径：

// 1. 缓存微压缩（ant-only，使用 cache editing API）
if (feature('CACHED_MICROCOMPACT')) {
  if (isCachedMicrocompactEnabled() && isModelSupported(model)) {
    return await cachedMicrocompactPath(messages)
  }
}

// 2. 基于时间的微压缩
const timeBasedResult = maybeTimeBasedMicrocompact(messages)
if (timeBasedResult) return timeBasedResult
```

### 3.2 缓存微压缩路径

```typescript
async function cachedMicrocompactPath(messages, querySource): Promise<MicrocompactResult> {
  const state = ensureCachedMCState()
  const config = getCachedMCConfig()
  
  // 1. 收集可压缩工具 ID
  const compactableToolIds = collectCompactableToolIds(messages)
  
  // 2. 注册工具结果（按用户消息分组）
  for (const message of messages) {
    if (message.type === 'user') {
      const groupIds = []
      for (const block of message.message.content) {
        if (block.type === 'tool_result' && 
            compactableToolIds.has(block.tool_use_id) &&
            !state.registeredTools.has(block.tool_use_id)) {
          registerToolResult(state, block.tool_use_id)
          groupIds.push(block.tool_use_id)
        }
      }
      registerToolMessage(state, groupIds)
    }
  }
  
  // 3. 确定要删除的工具结果
  const toolsToDelete = getToolResultsToDelete(state)
  
  if (toolsToDelete.length > 0) {
    // 4. 创建 cache_edits 块
    const cacheEdits = createCacheEditsBlock(state, toolsToDelete)
    pendingCacheEdits = cacheEdits
    
    // 5. 返回消息（不变），cache_edits 在 API 层添加
    return {
      messages,  // 消息不变
      compactionInfo: {
        pendingCacheEdits: {
          trigger: 'auto',
          deletedToolIds: toolsToDelete,
          baselineCacheDeletedTokens: baseline,
        },
      }
    }
  }
  
  return { messages }
}
```

### 3.3 可压缩工具列表

```typescript
const COMPACTABLE_TOOLS = new Set<string>([
  FILE_READ_TOOL_NAME,
  ...SHELL_TOOL_NAMES,           // Bash, PowerShell
  GREP_TOOL_NAME,
  GLOB_TOOL_NAME,
  WEB_SEARCH_TOOL_NAME,
  WEB_FETCH_TOOL_NAME,
  FILE_EDIT_TOOL_NAME,
  FILE_WRITE_TOOL_NAME,
])
```

### 3.4 Cache Editing API

```typescript
// src/services/api/claude.ts
// cache_edits 块结构
{
  type: 'tool_result',
  tool_use_id: 'tool_123',
  cache_edits: [
    {
      type: 'cache_edit',
      id: 'edit_123',
      operation: 'delete',  // 删除工具结果
    }
  ]
}

// API 响应中的缓存删除令牌
{
  usage: {
    cache_deleted_input_tokens: 1500,  // 累积值
    // ...
  }
}
```

### 3.5 基于时间的微压缩

```typescript
function maybeTimeBasedMicrocompact(messages, querySource): MicrocompactResult | null {
  const trigger = evaluateTimeBasedTrigger(messages, querySource)
  if (!trigger) return null
  
  const { gapMinutes, config } = trigger
  
  // 保留最近 N 个工具结果
  const keepRecent = Math.max(1, config.keepRecent)
  const compactableIds = collectCompactableToolIds(messages)
  const keepSet = new Set(compactableIds.slice(-keepRecent))
  const clearSet = new Set(compactableIds.filter(id => !keepSet.has(id)))
  
  if (clearSet.size === 0) return null
  
  // 清除旧工具结果（直接修改消息内容）
  const result = messages.map(message => {
    if (message.type !== 'user') return message
    
    const newContent = message.message.content.map(block => {
      if (block.type === 'tool_result' && clearSet.has(block.tool_use_id)) {
        return { 
          ...block, 
          content: TIME_BASED_MC_CLEARED_MESSAGE  // '[Old tool result content cleared]'
        }
      }
      return block
    })
    
    return { ...message, message: { ...message.message, content: newContent } }
  })
  
  return { messages: result }
}
```

### 3.6 时间触发配置

```typescript
// src/services/compact/timeBasedMCConfig.ts
function getTimeBasedMCConfig(): TimeBasedMCConfig {
  return {
    enabled: true,
    gapThresholdMinutes: 30,  // 30 分钟无活动触发
    keepRecent: 5,            // 保留最近 5 个工具结果
  }
}
```

---

## 4. 提示缓存中断检测

### 4.1 检测机制

```typescript
// src/services/api/promptCacheBreakDetection.ts
// 追踪上一次 API 调用的状态
type PreviousState = {
  systemHash: number           // 系统提示哈希
  toolsHash: number            // 工具列表哈希
  toolNames: string[]          // 工具名称
  perToolHashes: Record<string, number>  // 每个工具的哈希
  model: string                // 模型名称
  globalCacheStrategy: string  // 全局缓存策略
  cacheReadTokens: number      // 缓存读取令牌
  // ... 更多字段
}
```

### 4.2 状态比较

```typescript
function compareWithPreviousState(
  currentState: CurrentState,
  previousState: PreviousState
): PendingChanges | null {
  const changes: PendingChanges = {
    systemPromptChanged: false,
    toolSchemasChanged: false,
    modelChanged: false,
    // ...
  }
  
  // 比较系统提示
  if (currentState.systemHash !== previousState.systemHash) {
    changes.systemPromptChanged = true
  }
  
  // 比较工具列表
  if (currentState.toolsHash !== previousState.toolsHash) {
    changes.toolSchemasChanged = true
    // 计算添加/删除的工具
    changes.addedTools = diffToolNames(currentState.toolNames, previousState.toolNames)
  }
  
  // 比较模型
  if (currentState.model !== previousState.model) {
    changes.modelChanged = true
  }
  
  return hasAnyChange(changes) ? changes : null
}
```

### 4.3 缓存中断通知

```typescript
// 通知缓存中断（用于避免误报警告）
export function notifyCompaction(
  querySource: QuerySource,
  agentId?: AgentId
): void {
  // 压缩会改变消息结构，预期缓存读取下降
  // 通知检测器这是预期的，不是中断
}

// 通知缓存删除（微压缩后）
export function notifyCacheDeletion(querySource: QuerySource): void {
  // 微压缩删除了工具结果，缓存读取 legitimately 下降
  // 通知检测器不要触发警告
}
```

### 4.4 差异生成

```typescript
// 生成状态差异用于调试
function buildDiff(
  previousContent: string,
  currentContent: string
): string {
  return createPatch(
    'cache-break.diff',
    previousContent,
    currentContent,
    'Previous State',
    'Current State'
  )
}

// 差异文件保存到临时目录
const diffPath = getCacheBreakDiffPath()
await mkdir(dirname(diffPath), { recursive: true })
await writeFile(diffPath, diffContent)
```

---

## 5. Token 估算系统

### 5.1 粗略 Token 估算

```typescript
// src/services/tokenEstimation.ts
// 快速估算（不需要 API 调用）
function roughTokenCountEstimation(text: string): number {
  // 简单启发式：字符数 / 4
  // 实际 token 数因语言/模型而异
  return Math.ceil(text.length / 4)
}

// 文件类型特定估算
function roughTokenCountEstimationForFileType(
  content: string,
  extension: string
): number {
  // 不同文件类型的 token 密度不同
  const multiplier = getTokenDensityForExtension(extension)
  return Math.ceil((content.length / 4) * multiplier)
}
```

### 5.2 消息 Token 计数

```typescript
// src/utils/tokens.ts
function tokenCountWithEstimation(messages: Message[]): number {
  let total = 0
  
  for (const message of messages) {
    if (message.type === 'assistant' && message.message.usage) {
      // 使用 API 返回的精确值
      total += message.message.usage.input_tokens ?? 0
      total += message.message.usage.output_tokens ?? 0
      total += message.message.usage.cache_creation_input_tokens ?? 0
      total += message.message.usage.cache_read_input_tokens ?? 0
    } else {
      // 回退到估算
      total += roughTokenCountEstimationForMessages(message)
    }
  }
  
  return total
}
```

### 5.3 消息估算

```typescript
function roughTokenCountEstimationForMessages(messages: Message[]): number {
  let totalTokens = 0
  
  for (const message of messages) {
    if (!Array.isArray(message.message.content)) continue
    
    for (const block of message.message.content) {
      if (block.type === 'text') {
        totalTokens += roughTokenCountEstimation(block.text)
      } else if (block.type === 'tool_result') {
        totalTokens += calculateToolResultTokens(block)
      } else if (block.type === 'image' || block.type === 'document') {
        totalTokens += IMAGE_MAX_TOKEN_SIZE  // ~2000 tokens
      } else if (block.type === 'thinking') {
        totalTokens += roughTokenCountEstimation(block.thinking)
      } else if (block.type === 'tool_use') {
        totalTokens += roughTokenCountEstimation(
          block.name + jsonStringify(block.input ?? {})
        )
      }
    }
  }
  
  // 保守估计：增加 33%
  return Math.ceil(totalTokens * (4 / 3))
}
```

---

## 6. 缓存共享策略

### 6.1 缓存安全参数

```typescript
// src/utils/forkedAgent.ts
// 叉代理必须与父代理共享相同的缓存键
export type CacheSafeParams = {
  systemPrompt: SystemPrompt        // 系统提示（必须匹配）
  userContext: { [k: string]: string }  // 用户上下文
  systemContext: { [k: string]: string }  // 系统上下文
  toolUseContext: ToolUseContext    // 工具使用上下文
  forkContextMessages: Message[]    // 父上下文消息
}
```

### 6.2 创建缓存安全参数

```typescript
function createCacheSafeParams(context: REPLHookContext): CacheSafeParams {
  return {
    systemPrompt: context.systemPrompt,
    userContext: context.userContext,
    systemContext: context.systemContext,
    toolUseContext: context.toolUseContext,
    forkContextMessages: context.messages,
  }
}
```

### 6.3 压缩时的缓存共享

```typescript
// src/services/compact/compact.ts
// 3P default: true — forked-agent path reuses main conversation's prompt cache.
// Experiment (Jan 2026) confirmed: false path is 98% cache miss, costs ~0.76% of
// fleet cache_creation (~38B tok/day), concentrated in ephemeral envs.
const promptCacheSharingEnabled = getFeatureValue_CACHED_MAY_BE_STALE(
  'tengu_compact_cache_prefix',
  true  // 默认启用缓存共享
)

// 压缩摘要时使用缓存共享
summaryResponse = await streamCompactSummary({
  messages: messagesToSummarize,
  summaryRequest,
  cacheSafeParams,  // 关键：共享父代理缓存
})
```

### 6.4 缓存共享的好处

```
实验结果（2026 年 1 月）：
- 关闭缓存共享 → 98% 缓存未命中
- 浪费 ~0.76% 舰队 cache_creation
- 约 38B tokens/天（集中在 CCR/GHA/SDK 环境）

启用缓存共享后：
- 压缩 API 调用可复用父代理的缓存
- 显著降低 cache_creation_input_tokens
- 提高 cache_read_input_tokens 比例
```

---

## 7. 成本优化总结

### 7.1 优化层次架构

```
┌─────────────────────────────────────────────────────────┐
│  Layer 1: API 级缓存（Anthropic 提示缓存）                  │
│  - cache_control 标记                                     │
│  - cache_read vs cache_creation（90% 成本差异）            │
│  - 全局缓存策略（system_prompt / tool_based）              │
│  - TTL 管理（5min / 1h）                                  │
└────────────────────┬────────────────────────────────────┘
                     │
                     ▼
┌─────────────────────────────────────────────────────────┐
│  Layer 2: 叉代理缓存共享                                   │
│  - CacheSafeParams 确保缓存键匹配                          │
│  - 压缩时复用父代理缓存                                    │
│  - 避免 98% 缓存未命中                                     │
└────────────────────┬────────────────────────────────────┘
                     │
                     ▼
┌─────────────────────────────────────────────────────────┐
│  Layer 3: 缓存微压缩（Cached Microcompact）                │
│  - cache_edits API 删除工具结果                            │
│  - 不改变消息内容（保持缓存前缀）                            │
│  - 基于阈值自动触发                                        │
│  - 基于时间触发（30 分钟无活动）                           │
└────────────────────┬────────────────────────────────────┘
                     │
                     ▼
┌─────────────────────────────────────────────────────────┐
│  Layer 4: 上下文压缩（Compaction）                         │
│  - 自动压缩（187K/200K tokens 阈值）                       │
│  - 手动压缩（用户触发）                                    │
│  - 反应式压缩（API prompt-too-long）                       │
│  - 使用 LLM 生成摘要（成本 < 重复发送完整历史）              │
└────────────────────┬────────────────────────────────────┘
                     │
                     ▼
┌─────────────────────────────────────────────────────────│
│  Layer 5: Token 估算与阈值管理                             │
│  - roughTokenCountEstimation（快速本地估算）                │
│  - 自动压缩阈值（上下文窗口 - 13K buffer）                  │
│  - 警告/错误阈值管理                                       │
│  - 阻塞限制保护                                            │
└─────────────────────────────────────────────────────────┘
```

### 7.2 成本对比

| 策略 | Token 类型 | 相对成本 | 使用场景 |
|-----|-----------|---------|---------|
| **cache_creation** | 输入 | 100% | 首次创建缓存 |
| **cache_read** | 输入 | ~10% | 复用缓存（90% 节省） |
| **output** | 输出 | 100% | 生成响应 |
| **compaction** | 输入+输出 | 一次性 | 压缩上下文（避免重复发送完整历史） |

### 7.3 优化效果

```
假设场景：200K 上下文窗口，长时间会话

无优化：
- 每轮发送 ~180K tokens（接近满上下文）
- 100 轮 = 18M tokens
- 成本：18M × $X/token

有优化：
- 压缩后：~20K tokens（摘要）
- 100 轮 = 2M tokens + 压缩成本
- 压缩成本：~5K tokens/次 × 几次压缩
- 总成本：2M + 25K = 2.025M tokens
- 节省：~89%

API 缓存额外节省：
- cache_read vs cache_creation：90% 输入 token 节省
- 如果 80% 调用命中缓存：再节省 ~72%
```

### 7.4 关键优化指标

```typescript
// 压缩事件指标
logEvent('tengu_compact', {
  preCompactTokenCount,          // 压缩前 token 数
  postCompactTokenCount,         // 压缩后 token 数
  truePostCompactTokenCount,     // 真实结果上下文大小
  compactionInputTokens,         // 压缩 API 输入
  compactionOutputTokens,        // 压缩 API 输出
  compactionCacheReadTokens,     // 缓存读取令牌
  compactionCacheCreationTokens, // 缓存创建令牌
  compactionTotalTokens,         // 总 token
  willRetriggerNextTurn,         // 是否会再次触发
})

// 缓存微压缩指标
logEvent('tengu_cached_microcompact', {
  toolsDeleted,                  // 删除的工具数
  activeToolCount,               // 活动工具数
  threshold,                     // 触发阈值
})

// 基于时间的微压缩指标
logEvent('tengu_time_based_microcompact', {
  gapMinutes,                    // 无活动分钟数
  toolsCleared,                  // 清除的工具数
  tokensSaved,                   // 节省的 token 数
})
```

### 7.5 优化最佳实践

1. **最大化缓存命中率**
   - 保持系统提示和工具列表稳定
   - 使用 CacheSafeParams 确保叉代理缓存共享
   - 避免频繁修改工具描述

2. **及时压缩上下文**
   - 自动压缩在 93.5% 上下文时触发（200K - 13K）
   - 微压缩逐轮删除旧工具结果
   - 基于时间的微压缩清理长时间无活动的结果

3. **监控缓存中断**
   - 使用 promptCacheBreakDetection 追踪中断原因
   - 区分预期中断（压缩、微压缩）和意外中断
   - 生成差异文件用于调试

4. **Token 预算管理**
   - 粗略估算用于快速决策
   - 精确计数用于阈值判断
   - 保守估算（+33%）避免超限

---

## 总结

Claude Code 通过**五层缓存优化架构**显著降低 token 成本：

1. **API 级缓存**：利用 Anthropic 的 `cache_control` 实现 90% 输入 token 节省
2. **缓存共享**：叉代理复用父代理缓存，避免 98% 未命中
3. **缓存微压缩**：使用 `cache_edits` API 逐轮清理工具结果
4. **上下文压缩**：LLM 生成摘要替代完整历史（节省 ~89%）
5. **Token 估算**：快速本地估算用于阈值管理

**综合效果**：长时间会话可节省 **80-90%** 的 token 成本。
