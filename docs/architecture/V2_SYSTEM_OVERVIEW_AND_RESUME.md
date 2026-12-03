# Live2D AI Companion V2 系统架构与运作全景（含简历/面试指南）

> 本文档完整说明当前 V2 微内核架构下，系统如何完成「桌面 + QQ 多端实时交互、高缓存命中多模型推理、插件/MCP/副脑扩展、智能记忆 2.0、连续情感与自主心跳陪伴」的全链路运作，并在文末提供可直接用于简历与技术面试的表达模板。

---

## 1. 项目定位与架构总览

本项目是一个**跨桌面（Live2D + 语音/打字）与即时通讯（QQ 私聊/群聊）的个性化 AI 陪伴与 Agent 系统**。  
核心架构采用 **“微内核（Core Kernel）+ 扩展总线（ExtensionBus）+ 外部插件库（Ren-bot-plugin）”** 的分层设计：内核专注推理循环、协议适配、权限隔离与记忆/情感底座，业务能力主要通过插件或 MCP 接入。内核保留 code_agent 兼容桥，Web 控制台通过已启用插件实例读取可选功能。

```mermaid
flowchart TD
    subgraph Entry["1. 多端入口与身份鉴权"]
        D["桌面端 (PySide6 GUI / Live2D / TTS)"]
        QP["QQ 私聊 (NapCat Gateway)"]
        QG["QQ 群聊 (NapCat Gateway)"]
        AC["ActorContext + ChannelProfile\n身份识别与桌面同步边界"]
    end

    subgraph Kernel["2. 微内核主循环 (UnifiedAgentLoop)"]
        PC["PromptComposer\n4层字节稳定前缀缓存"]
        LOOP["事件驱动 Turn -> N x Step\n流式输出 / 抢话打断 / 断流中止"]
        EMO["流式首字 emo 驱动 Live2D\n|| 多气泡自然切分"]
    end

    subgraph ModelLayer["3. 异步多协议模型层与可观测性 (core/llm)"]
        AMC["AsyncModelClient\n5槽位路由 / 冷却 / 故障转移"]
        POOL["Persistent HTTP/2 Pool\n(httpx.AsyncClient 复用)"]
        USAGE["TokenUsageStore (SQLite)\n全协议 Token + KV Cache 命中率 + 成本"]
        T1["OpenAI Chat\n(DeepSeek / Grok)"]
        T2["OpenAI Responses\n(GPT-Luna / GPT-5)"]
        T3["Gemini Native v1beta\n(Gemini 3.8)"]
    end

    subgraph Ext["4. 扩展总线 (ExtensionBus)"]
        TS["Progressive tool_search\n核心工具常驻 + 按需动态解锁"]
        PAR["只读工具 asyncio.gather 并行\n写/高危工具 ActionGate 二次确认"]
        PLUG["Ren-bot-plugin 外部插件库"]
        MCP["MCP Servers 工具直投"]
        SUB["SubAgent 异步副脑\n(如 code_agent)"]
        CTX["ContextProvider 钩子\n(仅 Master 同步渠道放行)"]
    end

    subgraph Mind["5. 智能记忆 2.0 与活人感引擎"]
        SM["SmartMemoryManager\nL1核心记忆 + 主动 recall/note\n双时间线归档 + Sleep-Time反刍"]
        CM["CompanionMind\n连续情感态 + 内心生活片段"]
        HB["HeartbeatEngine\n自主心跳 + 离桌自动转 QQ 私聊"]
    end

    D --> AC
    QP --> AC
    QG --> AC
    AC --> LOOP
    PC --> LOOP
    SM --> PC
    CM --> PC
    CTX --> PC
    LOOP --> AMC
    AMC --> POOL
    AMC --> USAGE
    POOL --> T1
    POOL --> T2
    POOL --> T3
    LOOP --> TS
    TS --> PAR
    PAR --> PLUG
    PAR --> MCP
    PAR --> SUB
    LOOP --> EMO
    LOOP --> SM
    LOOP --> CM
    HB --> SM
    HB --> CM
    HB --> D
    HB --> QP
```

---

## 2. 一次对话是如何运作的？（端到端全链路）

下面以“你发出一句话 → 她思考/调工具 → 回复并记住”为例，拆解每一步发生的事情：

```mermaid
sequenceDiagram
    participant U as 用户 (桌面 / QQ)
    participant CS as ChatService
    participant AL as UnifiedAgentLoop
    participant PC as PromptComposer
    participant LLM as AsyncModelClient
    participant EB as ExtensionBus
    participant MEM as SmartMemory & CompanionMind

    U->>CS: 发送消息 (桌面输入 / QQ 私聊 / QQ 群聊)
    CS->>CS: 解析 ActorContext & memory_person_id<br/>判定是否 Master、是否同步桌面
    CS->>AL: 构造 TurnInput 并取消同会话未完成旧轮次 (Steering)
    AL->>MEM: 读取 L1 CoreMemoryBlock & 连续情感快照 (按权限)
    AL->>EB: 收集 ContextProvider (仅 Master 桌面/私聊)
    AL->>PC: 组装 4 层前缀稳定消息 (L0/L1/L2/L3)
    loop 最多 4 个可用工具的步骤，最后一批工具可追加一次纯文本总结
        AL->>LLM: astream(messages, 核心工具 + 本轮已解锁工具)
        alt 直接流式回复文本
            LLM-->>AL: text_delta (<emo=happy>第一句||第二句)
            AL-->>U: 首字解析 emo 驱动 Live2D + 按句/||流式推送气泡/TTS
        else 触发原生 Function Calling
            LLM-->>AL: tool_calls (可能一次返回多个)
            AL->>EB: 只读工具并发 gather / 高危工具经 ActionGate 确认
            EB-->>AL: ToolExecutionOutput (含 tool_search 解锁的新工具名)
            AL->>AL: 追加 assistant(tool_calls) + tool(result)，进入下一步
        end
    end
    alt 正常结束 (未取消、未断流)
        AL->>MEM: 更新 CompanionMind (仅 Master) & 写入 Sleep-Time 队列 (按人隔离)
        CS-->>U: 落盘聊天记录、记忆与渠道发送 (桌面 / QQ 多气泡)
    else 被抢话打断或中途断流
        AL-->>U: 安全关闭流式会话，拒绝将残缺半句写入记忆与情感态
    end
```

### 2.1 入口与多人身份隔离（谁在说话？能否同步桌面？）
核心文件：[services/security/actor.py](../../services/security/actor.py)、[services/agent_loop/profiles.py](../../services/agent_loop/profiles.py)、[services/chat_service.py](../../services/chat_service.py)

系统把每一条入站消息解析为明确的 `ActorContext`（`LOCAL` / `QQ_OWNER` / `QQ_OTHER` × `LOCAL_UI` / `PRIVATE` / `GROUP`），并映射为 5 种 `ChannelProfile`：

| 渠道与身份 | 说话人标识 | 角色语气与工具 | 是否同步桌面 / Master 私有态 |
|---|---|---|---|
| **桌面端** | Master (`owner`) | 完整陪伴人设 + 桌面流式气泡/TTS + 全工具 | **是**：共享 `CompanionMind`、Master 记忆/待办、本地插件上下文、副脑、心跳 |
| **Master QQ 私聊** | Master (`owner`) | 完整陪伴人设 + QQ 多气泡节奏 + 全工具 | **是**：与桌面共享记忆与情感态，离桌心跳自动路由至此 |
| **Master QQ 群聊** | Master (`owner`) | 与私聊一致的自然人设（简洁不刷屏）+ 群工具 | **识别 Master 并同步对话记忆**；但公开群聊**屏蔽**桌面画面/私有待办/高危副脑 |
| **其他 QQ 私聊** | 独立联系人 (`qq:<uid>`) | 自然人设 + 独立记忆与工具，**绝不称呼 Master** | **否**：完全隔离，不污染 `CompanionMind`、不泄露 Master 信息、不创建心跳挂念 |
| **其他 QQ 群聊** | 独立群成员 (`qq:<uid>`) | 自然人设 + 按人识别与回忆 + 群工具 | **否**：完全隔离，不更新 Master 活跃时间，不触碰桌面状态 |

---

### 2.2 4 层字节稳定 Prompt 组装（打满 KV Prefix Cache）
核心文件：[core/prompt_composer.py](../../core/prompt_composer.py)

传统聊天机器人的常见性能杀手，是把“当前时间精确到分钟、实时心情、动态 RAG 片段”直接拼在 System Prompt 最顶部——这会导致**每一轮请求的前缀都在变化，KV Cache 命中率归零**。

本系统将上下文严格拆分为 4 层：
1. **L0 静态核心（`system[0]`）**：角色人设 + 表达协议 + 节奏示例。**零动态变量，100% 字节稳定**。
2. **L1 稳定核心记忆（`system[1]`，仅私密陪伴态启用）**：经过后台反刍提炼的画像、近期生活脉络、相处默契与挂念清单。平时几乎不变；实际缓存命中率以用量账本中供应商返回的 cached tokens 为准。
3. **L2 对话历史窗口**：从最近消息中保留双方发言；超过窗口上限后，较早的消息不再随本轮请求发送。
4. **L3 动态语境快照（内嵌在最后一条 `user` 消息头部）**：包含粗粒度日期时段（仅在问“几点/倒计时”等时间敏感词时给精确分钟）、连续情感描述、被动召回记忆、扩展上下文与本轮工具目录提示。
   - **关键工程设计**：L3 **绝不作为历史之后的尾随 `role: system`** 发出，而是内嵌进最终 `user` 消息，同时在传输层（Gemini Native / OpenAI Responses）限定**仅提顶开头连续的 `system` 消息**。这样既避免了 DeepSeek 严格网关对中后段 `system` 报 400，又防止 Gemini `systemInstruction` 和 OpenAI Responses `instructions` 把动态 L3 提顶击穿缓存。

---

### 2.3 单一事件驱动 AgentLoop（流式、并发 FC、多气泡与打断）
核心文件：[services/agent_loop/runner.py](../../services/agent_loop/runner.py)

取消了老旧的“意图路由 → ReAct 文本 `[CMD:]` → 聊天主脑”多层割裂管道，统一收敛为单个 `Turn → N × Step` 异步循环：
- **流式首字表情与 Live2D 联动**：流式监听 `<emo=xxx>` 标签，一旦读到 `>` 立即触发 `live2d.emotion` 切换表情，无需等待整句生成完毕。
- **活人感多气泡（`||`）**：Prompt 允许模型把想连发的两三句短话用 `||` 分隔，桌面流式与 QQ `GatewaySender` 均支持按 `||` 分泡分段推送，打破“每次回复一大段客服文章”的机械感。
- **渐进式工具暴露（Progressive Discovery）**：每轮只向模型常驻暴露极少量核心工具（`memory_recall`、`memory_note`、`search`、`tool_search`、`delegate_subagent`），其余几十个插件与 MCP 工具折叠在目录摘要中；模型需要时调用 `tool_search` 按关键词（支持中文 2-gram 模糊匹配）动态解锁并在下一步立即调用，大幅节省 Token 并提升 Function Calling 准确率。
- **会话抢话（Steering）与断流保护**：同会话新消息到达时，通过 `asyncio.Event` 取消未完成的旧推理；若模型流中途断网抛错，传输层发出 `finish(finish_reason="error")`，主循环结束本轮并跳过记忆/情感落盘；模型在首字前全部失败同样跳过写入，杜绝把半句残文存成历史。

---

### 2.4 异步多协议模型底座、5 槽位路由与 Token 可观测性
核心文件：[core/llm/pool.py](../../core/llm/pool.py)、[core/llm/transports.py](../../core/llm/transports.py)、[core/llm/client.py](../../core/llm/client.py)、[core/llm/usage_store.py](../../core/llm/usage_store.py)、[modules/model_catalog.py](../../modules/model_catalog.py)

1. **三协议统一抽象**：一套异步底座覆盖 **OpenAI Chat Completions**（DeepSeek / Grok）、**OpenAI Responses API**（GPT-Luna / GPT-5）、**Gemini Native v1beta**（Gemini 3.8），持久化 `httpx.AsyncClient` HTTP/2 连接池复用，全协议支持 4xx `tools_unsupported` 自动降级与流式工具名分片拼接。
2. **精简 5 槽位模型路由 + 无损多级回退**：
   - 将历史 13+ 个细碎任务路由收敛为 **5 个核心槽位**：`default`（主对话 + 原生工具调用）、`summary`（轻量/后台：心跳评估、看门人、记忆反刍、摘要与写回，适合配便宜快模型）、`vision`（识图兜底）、`web_search`（联网搜索）、`image_gen`（画图）。
   - **无损兼容旧调用方**：`resolve_router_model_ids` 支持多级回退链——旧插件/模块调用 `gatekeeper` / `memory_writeback` / `translation` / `screen_classify` 时自动按 `旧配置覆盖 → summary → default` 路由；调用 `tool_reasoning` / `reply_polish` / `sensor_vision_talk` 时自动按 `旧配置覆盖 → default` 路由，绝不因精简导致旧模块报错。
3. **Token 消耗、KV Prefix Cache 可观测性与远程 WebUI 控制台（LLM FinOps）**：
   - 统一提取全协议 `prompt_tokens` / `cached_tokens` / `reasoning_tokens`（兼容 OpenAI `prompt_tokens_details` & `completion_tokens_details`、DeepSeek `prompt_cache_hit_tokens`、Responses `input_tokens_details` & `output_tokens_details`、Gemini `cachedContentTokenCount` & `thoughtsTokenCount`）/ `completion_tokens` / `total_tokens`；
   - 流式在发出 `finish` 前完成冷却清理、成功统计与 SQLite（WAL 模式）账本持久化，取消/断流请求不计为成功；
   - **内嵌多主题 Companion Control Center WebUI**（`webui/` 基于 React + TypeScript + Vite + Tailwind + ECharts 构建，产物由现有 `GuiHttpServer` 单进程托管于 `/webui/`，无需单独起第二个服务）：
     - **5 套一键切换主题 + 动态角色徽章**：默认清新浅色 **晴空水波（`Tomori Aquarium`）**，另有樱雾浅昼、午夜极光、暗夜玫瑰、赛博翠影，ECharts 图表与纸质手账书桌实时联动；左上角与首页头像实时读取 `/gui/characters/badge/current` 展示当前角色/服装配置徽章；
     - **陪伴首页（Companion Hub）**：顶部展示当前角色徽章、服装、实时连续情感状态（心情/精力/亲密感/今日小日常）与快捷控制胶囊（免打扰、主动心跳、立即评估心跳），中部「左观测（流量双轴图 + 24h×10min 请求健康热力图）· 右陪伴（心头挂念清单 Open Loops + L1 核心记忆块快照 + 模型渠道健康）」；
     - **一站式全功能管理**：集成 **角色日记本（物理纸质手账）**、**主动陪伴与心跳**（Master QQ 单一数据源同步自 QQ 网关配置）、**信息查询中心**（`/gui/info-sources/*`，支持默认天气城市热配置、多源 Token、天气/新番/节假日/汇率/资讯快捷查询及文档草稿解析）、**插件与能力中心**、**模型与 5 槽位路由**（含 `multimodal_chat_chain()` 多模态识图防误路由与 `openai_responses` `input_image` 透传）、**角色切换与外部托管服务**（Ollama / GPT-SoVITS / NapCat）、**用量与成本**、**请求流与实时日志**；
     - **桌面端减负**：PySide6 聊天窗口「更多 → 开发者」与设置页「Web 控制台」收敛为轻量一键打开入口与远程令牌管理器，彻底消除重复大表。
   - **内网穿透 / 公网安全鉴权**：同时校验对端 IP、`Host` 头与 `X-Forwarded-For` / `CF-Connecting-IP` 反代头——本地直连免密进场，经由 frp / Cloudflare Tunnel / 公网访问则强制要求令牌登录并签发 `HttpOnly + SameSite=Lax + HMAC-SHA256` 会话 Cookie（带防暴力破解限流与令牌轮换即时失效）。

---

## 3. 微内核扩展总线（ExtensionBus）与外部插件解耦

核心文件：[core/extension_bus.py](../../core/extension_bus.py)、[modules/plugin_manager.py](../../modules/plugin_manager.py)

主程序通过 `ExtensionBus` 统一纳管四种扩展：
1. **旧插件零改造适配**：自动读取插件的 `tool_schema` / `access_control` / `self_callable`，将其包装成标准 `ToolSpec`；GUI 启用、禁用、热重载插件时，同步工具、上下文提供器和副脑。
2. **MCP 工具一等公民直投**：将 `mcp_tools` 中允许的 MCP Server 工具直接投影为原生 `on_demand` ToolSpec（自动执行 `mcp.server.tool → mcp__server__tool` 名称清洗，满足 OpenAI/Gemini 正则规范）。
3. **并发调度与安全网关（ActionGate）**：连续的只读无副作用工具（`concurrency_safe=True`）自动通过 `asyncio.gather` 并行执行；遇到高危/写操作自动切回串行并交由 `ActionGate` 校验，需要确认时暂停当前 Turn 并返回确认卡片/提示。
4. **异步副脑协议（SubAgent）**：代码分析、大范围修改等重任务通过 `delegate_subagent` 异步派发给外部副脑插件（如 `code_agent`），主脑立刻恢复轻快陪聊，副脑在后台完成后通过事件回流结果。

---

## 4. 智能记忆 2.0（Smart Memory 2.0）

核心文件：[modules/memory_core/smart_memory.py](../../modules/memory_core/smart_memory.py)、[modules/memory_core/service.py](../../modules/memory_core/service.py)

为解决传统 RAG 记忆“机械堆砌、记不住状态变化、阻塞聊天延迟”的痛点，系统采用三层记忆协同：
1. **常驻核心记忆块（`CoreMemoryBlock`）**：类似人类的“长期印象”（画像习惯、近期生活脉络、相处默契、心里记挂的事），驻留于 L1 前缀。
2. **主动记忆工具（Agentic Memory）**：
   - `memory_recall`：模型聊到旧事不确定时自主翻阅长期记忆/活动时长，而不是盲猜编造；
   - `memory_note`：聊到重要偏好、日程变化时顺手记录，并支持**双时间线失效机制（Bi-Temporal Invalidation）**——传入 `supersede_topic` 时将旧状态记录标记为 `status="superseded"` + `valid_until=UTC_NOW`，自动归档历史，彻底解决“感冒已经好了还天天问发烧”的尴尬；对 Master 还可顺手写入 `OpenLoopItem`（挂念清单）。
3. **后台空闲反刍（Sleep-Time Consolidation）**：
   - 聊天期间 **0ms 额外摘要开销**，将每轮对话按 `person_id::character_id` 入队并持久化至 `_sleep_queue`（缓冲上限 100 条，重启不丢）；
   - 空闲期后台每次增量抽取最早 20 条交由摘要模型更新 L1 核心记忆、自动归档过期主题、闭环已聊完的挂念（单轮对话空闲满 1 小时也可触发整理）；
   - **并发安全**：采用对象身份 `id(turn)` 差集摘除，已处理批次不会清掉整理期间新到的对话；缓冲已满时仍受容量淘汰限制；若摘要模型报错或输出无效结构则保留待处理队列并进入冷却退避。

---

## 5. 活人感引擎：连续情感态 & 自主心跳

核心文件：[services/companion_mind.py](../../services/companion_mind.py)、[modules/gui/settings_pages/heartbeat_page.py](../../modules/gui/settings_pages/heartbeat_page.py)

1. **连续情感态与每日独立小日常（`CompanionMind`）**：
   - 维护持久化四维连续状态：`valence`（情绪效价）、`arousal`（唤醒度）、`energy`（精力，随清晨/白天/傍晚/深夜作息波动）、`closeness`（亲密度）；
   - 每天按角色人设、星期与实况天气生成 4 个时段的独立小日常（`day_scenes`，按角色与日期隔离），融进对话提示词、首页陪伴卡片与主动提醒；
   - 采用 **3 小时半衰期自然衰减 + 动量平滑**，情绪不会 5 分钟就突然清零重置，也不会因非 Master 消息被污染。
2. **自主心跳与离桌无缝转 QQ（`HeartbeatEngine`）**：
   - 后台按配置的心跳评估间隔（支持 5–180 分钟热生效，与记忆反刍独立调度）评估是否“值得主动搭一句话”；当天尚未主动开口时放宽首次轻问候（`first_check_in`）；
   - **智能跨端路由与表情包联动**：分别追踪 Master 的**桌面活跃时间**与**全渠道活跃时间**。Master 在电脑前 → 走桌面气泡 + 语音；离开电脑超过设定阈值 → 自动带入“桌面上次活跃时长”衔接线索转发到 Master QQ 私聊，并在发送成功后低概率补发贴合心情的表情包；
   - **强防打扰护栏**：本地快速门槛 + 每日上限 + 最短冷却 + 免打扰模式（`DND_MODE`）+ 夜间静默时段；并在 **生成前检查资格，最终投递前复核状态**（含渠道变更检测 `channel_changed`、开关、夜间静默与是否刚开口说话）。
   - **统一配置**：Master QQ 自动同步自 QQ 网关配置（单一数据源）；所有心跳策略可在 WebUI「主动陪伴与心跳」及桌面设置页实时热生效。

---

## 6. 简历写法与面试准备指南

### 6.1 简历项目描述（精简版 · 适合一页简历）

> **多端 AI 陪伴与插件化 Agent 系统（Live2D Companion & QQ Bot）** | 独立设计与架构重构  
> **技术栈**：Python (`asyncio`, `httpx`, `PySide6`, `SQLite`)、OpenAI Chat / Responses / Gemini Native、Function Calling、MCP、Live2D
> - **微内核 Agent 架构重构**：设计并落地单一事件驱动 `UnifiedAgentLoop` 与 `ExtensionBus` 扩展总线，统一纳管外部插件库、MCP Server 工具与异步 SubAgent 副脑，将工具注册、失效和会话调用集中到扩展总线；引入渐进式工具发现（`tool_search`）、只读工具 `asyncio.gather` 并发执行及高危操作 `ActionGate` 权限确认。
> - **多协议异步推理、路由降本与可观测性**：基于 `httpx` HTTP/2 连接池统一封装 OpenAI Chat、OpenAI Responses 与 Gemini Native 三协议流式/非流式传输，支持 5 槽位任务路由（主对话 / 轻量后台 / 识图 / 搜索 / 画图）与无损多级旧路由回退；设计 4 层字节稳定 `PromptComposer` 保障 KV Prefix Cache 命中率，并落地 SQLite Token 账本与开发者监控面板（支持全协议 `cached_tokens` 命中率、按模型/场景成本归因与单价省钱估算）。
> - **智能记忆 2.0 与自主陪伴引擎**：实现常驻核心记忆块、双时间线状态失效（`valid_until` / `superseded`）与后台空闲期 Sleep-Time 增量记忆反刍（零聊天延迟、并发写保护）；构建连续情感状态机与自主心跳引擎，支持离桌自动路由至 QQ 私聊、多层免打扰防误触及 GUI 实时配置；建立基于 `ActorContext` 的多人身份与桌面同步隔离体系，配套 255+ 自动化单元测试保障核心链路稳定性。

---

### 6.2 简历项目描述（详细展开版 · 适合 AI Agent / 后端开发岗）

> 可在精简版基础上补充以下量化/细节表述（均对应真实代码与测试）：
> - **流式体验与容错**：实现流式首字情绪标签解析实时驱动 Live2D 表情、多气泡（`||`）自然切分、同会话抢话取消（`asyncio.Event`）及中途断流安全中止（防止截断半句污染记忆与情感状态），并在流结束前完成精准 Token 用量记账（兼容 `prompt_tokens` 与 Responses API `input_tokens`）。
> - **多端安全与隐私隔离**：通过 `ActorContext` + `ChannelProfile` 精细区分本地桌面、Master QQ 私聊、Master 群聊与外部联系人/群成员，做到“群聊与私聊一致的自然交互与按人区分记忆，同时严格限定仅 Master 同步桌面状态、待办与高危副脑”。
> - **工程化与质量保障**：主仓库与外部插件仓库解耦维护，编写 253 项自动化单测覆盖多协议转换、并发工具调度、双时间线记忆失效、Sleep-Time 并发增量整理、多人隔离、断流中止及心跳路由调度。

---

### 6.3 面试官高频追问 & 答题要点（可直接背诵思路）

1. **Q：你的 4 层 Prompt 设计是怎么提升 KV Prefix Cache 命中率的？踩过什么坑？**
   - **答法**：把时间、实时心情、RAG 召回全部从 System 顶部剥离，L0/L1 保持字节稳定；**真实踩坑点**是早期把 L3 动态快照做成尾随 `role: system`，结果发现 Gemini Native (`systemInstruction`) 和 OpenAI Responses (`instructions`) 会把所有 `system` 消息统一提顶，直接击穿前缀缓存，且 DeepSeek 严格网关对中后段 `system` 易报 400。最终将 L3 内嵌到最后一条 `user` 消息头部，并在传输层限制只提顶开头连续的 `system`，彻底解决跨厂商缓存与协议兼容问题。

2. **Q：插件和 MCP 工具一多，全塞进 `tools` 参数里上下文爆炸、模型选错怎么办？**
   - **答法**：采用 Progressive Discovery（渐进式发现）：每轮仅常驻 4–5 个高频核心工具（记忆、搜索、`tool_search`、副脑），其余插件与 MCP 工具折叠成一行目录提示；模型通过 `tool_search`（支持英文关键词 + 中文 2-gram 模糊打分）按需解锁目标工具，下一 Step 动态加入 `tools` 列表并执行。同时对 MCP 工具名做 `mcp__server__tool` 正则清洗以满足不同厂商的严格函数名校验。

3. **Q：后台 Sleep-Time 整理记忆时，如果用户刚好发新消息进来，会不会被覆盖或丢失？**
   - **答法**：早期粗暴清空整个缓冲队列确实会丢消息。后来改造成**有界增量批处理**：每次只取队列最早 20 条送去异步摘要，加锁记录该批对象引用 `id(turn)`，待模型返回并成功写回 L1 核心记忆后，仅通过集合差集移除已处理的这批记录，期间新到达的对话和剩余排队消息完整保留到下一批；如果模型异常或返回非法 JSON 则保留队列并进入冷却退避，避免死循环刷接口。

4. **Q：你们如何同时做好“群聊/他人私聊都能自然交互”和“主人隐私与高危操作绝对不泄露”？**
   - **答法**：把「交互模式」和「主体权限」解耦。用统一的 `ActorContext` 识别主体身份（`LOCAL` / `QQ_OWNER` / `QQ_OTHER`）与渠道（桌面 / 私聊 / 群聊），按 `person_id` 隔离记忆，按 `has_owner_task_access` 守住 Master 私有边界（本地桌面传感器上下文、Master 待办、高危 `SubAgent`、`ActionGate` 权限以及 `CompanionMind` 全局状态与桌面活跃计时）。这样既能让她在群里和他人私聊里分清每个人、保持自然人设，又能保证只有 Master 的消息才同步桌面且绝不在公开群聊泄露隐私。

5. **Q：流式请求在多模型路由下有哪些容易忽略的边界 Bug？**
   - **答法**：举 3 个亲手修过的真实坑：① **消费端提前 `break` 导致漏记账**——把冷却清理、成功统计与 `usage` 登记前置到 `yield finish` 之前，且取消的请求不记成功；② **流式函数名分片截断**——某些代理会把工具名拆成多个 SSE delta，需要安全拼接同时防部分非标代理重复回传全名；③ **中途断流污染记忆**——已吐出部分文本后断网时显式发出 `finish(finish_reason="error")`，主循环将其判为中断，关闭 UI 流并跳过记忆/情感写入。

6. **Q：你怎么验证你的 Prefix Cache 优化和模型路由降本真的有效？**
   - **答法**：在内核统一调用层落地了持久化 SQLite Token 账本（`TokenUsageStore`）与开发者监控面板，统一提取三大协议的缓存命中字段（OpenAI `prompt_tokens_details.cached_tokens`、DeepSeek `prompt_cache_hit_tokens`、Responses `input_tokens_details.cached_tokens`、Gemini `cachedContentTokenCount`），按模型、按 `caller`（陪聊 / 心跳 / 反刍 / 看门人）和按日聚合展示真实缓存命中率与估算节省金额；同时把高频低复杂度后台任务（心跳、看门人、记忆反刍、摘要）统一归口到「轻量/后台（`summary`）」便宜模型路由，并通过多级回退链兼容所有历史插件，实现可量化的成本治理。
