# 架构文档

实现以代码和测试为准。这里只固定边界、入口和「已经做完 / 还没做」的状态，避免和审查稿里的当时快照混在一起。

| 文档 | 用途 |
| --- | --- |
| [dsh-tool-awareness.md](dsh-tool-awareness.md) | DSH 的对话回合、工具自知和插件披露；对照任的路由，列出可借鉴的点 |
| [memory.md](memory.md) | 记忆 / 知识库契约：谁是事实源、GUI 页、召回、写回、知识门控 |
| [shipped-features.md](shipped-features.md) | 已落地行为摘要（搜索确认、徽章、知识门控、自然聊、QQ 私聊拟人、GUI 接线、久坐弹窗） |
| [project_slimdown.md](project_slimdown.md) | 瘦身规则；不要一次重写 `ChatService` / Settings |
| [coupling-and-overdesign-review.md](coupling-and-overdesign-review.md) | 2026-08-18 审查原文 + 后续批次落地状态 |

---

## 当前接线（2026-08-18 之后）

### 当前默认对话路径

桌面和 QQ 的正常实例在 `ChatService.process()` 完成入口处理后进入 `UnifiedAgentLoop`。角色提示、渠道、流式输出、模型回退和按需工具见 [V2 系统总览](V2_SYSTEM_OVERVIEW_AND_RESUME.md)。纯工具推理步耗尽后，允许一次禁用工具的结果总结。模型出错会通知用户，本轮跳过记忆和情感写入。

### 兼容闲聊路径

设置 `SUZU_USE_UNIFIED_LOOP=0` 时，桌面和 QQ 私聊的编排如下。传感器回合也保留兼容入口。

1. `ChatService.process()` 装配 ctx、路由工具 / 日记 / 传感器
2. 普通直聊：Character Thought（HTTP `timeout_sec` + `max_tokens`）→ 词法表情（默认 1 条）→ `AdvancedMemorySystem.build_prompt`（知识门控）→ 主回复 → 禁词守卫 → 展示
3. QQ 私聊发出去时：`GatewaySender` 先已读、再「正在输入」、按字数短等，然后分段发送。群聊不走拟人。入口 `services/chat_support/qq_humanize.py`
4. 闲聊**不再**二次 polish（`qq_polish_mode` 已删）。传感器草稿像观察报告时仍可改写；工具直出文本的软化还在

入口：`services/chat_service.py`、`services/chat_support/character_thought.py`、`natural_chat_pipeline.py`、`forbidden_phrase_guard.py`、`modules/memory/knowledge_gate.py`。

`VISION_MODE` 默认 `separate`（先描述再说话）。一次看图就说：环境变量 `VISION_MODE=direct`。

### 独立运行的大脑和主动连接的 Qt（v2.0）

可选入口与下文的同机托管模式并存。大脑端运行 `python boot.py --init-desktop-key` 生成配对文件，再用 `python boot.py --brain-server`（或双击 `Live2D-Suzu-Brain.exe`）启动。客户端用同一份配对文件执行 `python boot.py --connect-qt --with-live2d`（或经 `deploy/split/client_supervisor.py` / `Live2D-Suzu-Client.exe` 自动维护 SSH 隧道）。默认端口为 `127.0.0.1:18098`（配对桌面流）、`127.0.0.1:8097`（WebUI / HTTP 控制）、`127.0.0.1:18096`（Live2D 通道）。完整跨机部署步骤见 [跨机分离部署指南](../../deploy/split/README.md)。

- **客户端功能**：保留原生悬浮球、文字聊天、停止生成、新话题与断线重连；接入 `RemoteBrainBridge`（健康状态、久坐计时、角色徽章、模式、勿扰、TTS、换装与 WebUI 入口）、本机 Sherpa-ONNX 麦克风语音输入、可选自动拉起本机 `live2d-enhanced.exe`，并支持 **`🔄 重启客户端`**（不断开 SSH 隧道与 Live2D）及 **`🧠 重启远程大脑`**（独立 `--brain-server` 支持退出码 `100` 原地自拉起）。
- **Live2D 休眠**：远程客户端与 Live2D 断开后，大脑自动抑制渲染推送与本地无效语音播报，QQ 机器人、记忆与定时任务保持 24×7 运行。
- **跨机全局设备路由与客户端代理**：
  - 由 `services/device_routing.py`、`services/host_device_ops.py` 与客户端 `modules/gui/client_device.py` 协同实现，复用 `18098` HMAC 加密通道发送一次性、不入回放历史队列的 `device_request` / `device_response`。
  - 硬件监控（`system_monitor`）、音量/亮度/锁屏控制、主动截屏（`vision` / `qq_screenshot`）共用一个持久化全局默认目标（`auto` / `client` / `brain`，存于 `data/device_routing.json`），并支持对话/QQ 单次指定覆盖。
  - 客户端提供持久化权限开关（硬件与控制、远程主动截屏），主动截屏在锁屏、非交互桌面或勿扰模式下自动跳过；大脑端本机默认 `local_capture_allowed()` 仍为关闭，仅在显式路由至 `brain` 时按需截屏并自动过滤全黑/空白帧。
  - 后台停留视觉查岗仍由 `modules/gui/authorized_capture.py` 保持独立的一次性前台窗口单次运行授权。
- **回归测试**：`python -m pytest -q tests/test_attached_qt.py tests/test_qt_split.py tests/test_desktop_capture.py tests/test_device_routing.py tests/test_launcher.py`。

### 同一台电脑上的 Qt 和大脑

在项目根目录、平时运行项目的 Python 环境里启动。原来的快捷方式、启动脚本和单进程配置保持不变。两个模式共用核心实例锁，切换模式前先从托盘退出当前程序。

| 目的 | 命令 |
| --- | --- |
| 按原配置启动 | `python boot.py` |
| 尝试本机双进程 | `python boot.py --split-qt` |

双进程入口需要 PySide6 的 QtWebSockets 和 websockets 的同步客户端。已在 Python 3.10、3.12，PySide6 6.6.3.1 和 websockets 15.0.1 上验证。无需改端口或编辑运行设置。已有大脑运行时，新的启动会退出，退出码为 101。

#### 使用时会发生什么

- Qt 进程保留悬浮球、聊天窗口、原生设置页、热键和托盘。收起或隐藏聊天窗口时，大脑和 QQ 继续运行。拖动、调整大小、草稿和滚动都由本机控件处理。
- Qt 只启动一个无界面大脑。它负责模型、聊天调度、插件、记忆、日记、语音、原有 HTTP 和 WebSocket 服务。已有 Live2D 渲染器的启动方式保持不变。
- 托盘重启会重启大脑，保留 Qt 窗口和正在编辑的内容。需要重新加载 Qt 代码时，请退出后重新启动。退出托盘会通知子进程清理并退出。子进程异常退出时最多连续自动重试 3 次，启动日志见 `logs/launcher.log`。
- 进入本机双进程不会开启跨机访问。Qt 在 127.0.0.1 监听系统分配的临时端口，通过子进程输入管道传入本次连接的信息。双方通过随机挑战校验身份，原有 Web 和 Live2D 客户端不参与这个通道。

#### 断线与重连

1. 输入框正常编辑。已知离线时，发送保留草稿，新话题保留原记录。
2. 同一大脑重新连接后，根据序号补收最近 256 个事件内缺失的消息、状态和接收回执。超出范围会提示。点击停止仅取消对应的桌面轮次。
3. 已经提交却无法确认的操作会提示，输入框空闲时可恢复文本。不会覆盖后续编辑，也不会自动重发。按键、语音、确认弹窗和设置写入都不在重放队列内。
4. 大脑重启会丢弃旧连接的内存事件缓存。已显示的记录仍在窗口中，中断的模型生成无法跨进程续写。

#### 设置保存和故障恢复

- 聊天与停止指令保持原有顺序。语音、模式和换装由独立的串行队列处理。普通设置和知识库、向量、批量导入任务也分开排队。后者通过回调更新页面，导入文件继续使用已有工作线程。
- 原生设置页同步等待期间，重复打开设置或使用日记、记忆、插件等快捷入口只会将原窗口置前，不会销毁窗口或切换页面。保护从提交开始，覆盖前 100 毫秒的嵌套事件循环。超过 100 毫秒仍在等待时，只禁用设置窗口，聊天框仍可输入。
- 普通设置和模型目录请求默认 15 秒，慢任务默认 120 秒。Qt 从提交时起计时，发送剩余毫秒数 `timeout_ms` 和自收到本次 `online` 以来的毫秒数 `elapsed_ms`。大脑用本地时钟计算截止时间，接收和出队时都检查是否过期。重连后双方重新计时。旧连接的请求不再执行。
- 大脑用发出 `online` 的时刻估算传输耗时，所以预算会保守地扣除这次握手的回程延迟。新请求不传绝对单调时间戳。为兼容仍在运行的旧版同机托盘，仅在缺少 `timeout_ms` 时接受有效期内的旧 `deadline`，未来远程通道应禁用此兼容分支。
- 超时或断线会解除界面等待。已经开始执行的写入无法保证撤回，界面提示结果未确认时，先刷新核对。
- 模型、路由和提供商由大脑检查文件版本、原子写入和热加载，删除的自定义条目会从缓存移除。遇到其他窗口先保存的版本，Qt 会重新读取并提示核对。此流程复用模型目录服务，不扩大旧设置页的方法白名单。
- 请求按 UTF-8 编码限制为 1 MiB。路径和日期使用字符串，集合转换成数组。表达模式导入先检查全部批次，每批最多 200 条，按字节数继续拆分。每批单独提交，中断时不会自动重试已经提交的批次。每批沿用相同的 `replace` 参数。开启覆盖时只更新同 ID 的记录，跨批重复以最后一次写入为准，其他记录保留。
- 重启期间遇到实例锁占用，大脑最多等待 3 秒。冲突持续时托盘保留草稿并提示重试。正常重启清零失败次数。退出时未完成初始化的子进程最多等待 5 秒，正常运行的子进程保留 25 秒清理时间，必要时仅终止本次启动的子进程。

#### 兼容范围与验证

Qt 的设置适配层通过明确列出的操作访问大脑的记忆、日记、知识库和插件服务。原生角色编辑和部分设置仍读写本机文件，插件私有对象及其专属调试按钮没有跨进程代理。完整的异机设置和设备迁移留待后续阶段。需要直接调用插件私有对象时可使用原启动方式。

在具备 pytest 的环境中运行以下回归。测试子进程使用临时目录、离屏窗口和固定回复，不调用实际模型或 QQ。

```powershell
python -m pytest -q tests/test_qt_split.py tests/test_desktop_chat.py tests/test_chat_task_isolation.py tests/test_qt_hud_interaction.py tests/test_restart_lifecycle.py tests/test_headless_runtime.py
```

### 记忆 / 知识 GUI

- 设置 → 记忆：注入进程内 `brain.memory_core`，经 `MemoryGuiService` 读转写 / 向量；已初始化的 Core 不再 `initialize()` 第二套。
- 设置 → 知识：`KnowledgeManagerDialog` 走 `KnowledgeGuiService`（统计、搜索、重建、删除、导入）。
- 文件导入共用 `ingest_knowledge_paths()`：GUI worker、插件 `learn` / `gui_ingest`、门面 `learn_configured_dirs`。

独立打开记忆窗口（无 live core）仍可自己建一套，仅给测试 / 脱离主进程的场景。

### 设置壳

`modules/gui/dialogs/settings.py` 只负责导航、叠页和 `showEvent` 刷新目录。已经外提的页在 `modules/gui/settings_pages/`：久坐、ASR、信息源、颜色、依赖、提供商、模型路由。提供商 / 模型共用 `catalog_io.py` 读写 `data/custom_models.json`。模型编辑弹窗仍留在设置壳里（测试从那里 import）。QQ / MCP 仍和壳缠在一起，这轮没动。

### 插件 ctx

`process()` 现在同时写入：

| 键 | 含义 | 可否删除 |
| --- | --- | --- |
| `gateway` | `ChatGatewayPort` | 窄口：QQ 发文本 / 发图 / 拉回复消息。插件优先用它 |
| `tts` | `TtsPort` | 窄口：开关 TTS |
| `app` | `AppPort` | 窄口：换角、本机根目录、点歌事件 |
| `plugin_manager` | 已加载插件表 | 帮助页等只列插件时用 |
| `agent_runtime` | AgentRuntime | `/agent` 自检 |
| `mcp_bridge` | MCP 桥 | `mcp_tools` 优先用它 |
| `knowledge` | `BrainKnowledgePort` | 窄口：导入 / 检索 / 统计 |
| `brain` | AdvancedMemory 门面 | **否**。`search` 跟进话题、`memory_tools`、跨通道回退仍靠它 |
| `chat_service` | 整颗 ChatService | **已撤。** 插件不得再读此键 |

入口：`services/plugin_ports/`。生产 `process()` 注入 `gateway` / `tts` / `app`。`resolve_*` 仍可从测试里的 `chat_service` 拼端口，主路径不注入该键。

提示词技能层已删除。`modules/skill_manager.py` 和 `skills/` 不再存在，聊天不再注入 `ctx["skills"]`。执行能力一律写在 `plugins/`。

---

## 收敛批次

| 批次 | 状态 | 做什么 |
| --- | --- | --- |
| P0 | 已做 | Thought 真超时与 max tokens；禁词先于展示；`VISION_MODE=separate`；表情条数=1 |
| P1 | 已做 | 闲聊表情改词法；短期记忆窗口取一次下传 Thought/表情；禁词重试独立 caller |
| P2 | 已做 | 记忆/知识对话框接 `gui_api`；共用 ingest |
| P3 | 已做 | 删闲聊 polish 双轨；删未接线的 `modules/memory/prompt_builder.py` |
| P4a | 已做 | 加 `ctx["knowledge"]`，不删旧键 |
| P4b | 已做 | 窄口齐；`process()` **不再**写入 `ctx["chat_service"]`。提示词技能层后来已整层删除 |
| P5 | 已做 | 普通直聊 / Direct / 非流式工具 / 流式残留已有完整编排入口；Prompt 走 `PromptParts`；插件端口与 `AgentRuntime` 不再包整颗 `ChatService`。勾选表只留在本地，不再当进行中计划 |

审查稿 7.5 的「按字面立刻删键会破发」是当时的风险；P4b 已经先补端口再撤键。`brain` 仍在。P5 的兼容编排已完成：兼容路径的普通直聊走 `run_plain_chat()`；Direct 走 `run_direct_turn()`；非流式工具走 `run_non_stream_tool_turn()`；流式残留走 `run_stream_turn()`；闲聊与工具路径 Prompt 共用 `assemble_chat_context_messages()`；任务跟进 / 主动关心走 `FollowupService`；后台委托走 `run_background_delegate_task()`；屏幕/点歌走 `SensorEventService` / `run_music_event`；QQ 发送者/资料走 `GatewayContextService`；日记回填走 `DiaryService`；回复门控走 `reply_gatekeeper.should_reply`；插件端口不再保存整颗 `ChatService`；`AgentRuntime` 不再持有 `ChatService`。

**工具轮下一步（不是拆 ChatService）：** 第三波 schema 已在 `music_player` / `mode_preset` / `local_knowledge` / `diary_export`。direct（邮件、QQ 点歌、`user_files`）不改 type。HIGH（锁屏 / 执行代码 / 备份）没有确认测试不加 schema。计划：`docs/superpowers/plans/2026-08-21-tool-calling-function-call.md` §0.4 / PR8。

仍进行中的大计划只留：`2026-07-16` 前后端分离、`2026-08-05` 连续性 Task 12、`2026-08-13` 知识/人设未做批次、`2026-08-21` 兼容工具轮部分 function call（默认 `dual`，可回 `cmd`）、`2026-08-27` 本机 ASR 换 Qwen3-0.6B（代码已接，每台机器独立检查 API 和模型）。做完的实施勾选表不要再加回 `superpowers/plans/`。
