# Shipped Feature Notes

已落地、不再维护长篇 plan/spec 的行为摘要。需要实现细节时查代码与测试。

## 兼容路径的联网搜索：即时确认 + 确定性执行

默认 V2 对话由模型发起工具调用，确认语和两段式输出是旧搜索编排的行为。

- 搜索插件类型必须是 `delegate`（config 与 class 一致）。
- 路由识别为搜索后：先发一条**短暂**、带主题的确认语（本地模板，不再次调聊天模型），再执行 delegate。
- 确认语展示/播报，**不写入**聊天 transcript 与长期记忆。
- 搜索成功或失败都必须再发**第二条**明确结果；不能只停在「我去查一下」。
- 实现入口：`services/chat_support/search_flow_service.py` 与 ChatService 搜索路由。

## 助手徽章（Assistant Badge）

- 元数据在 `data/characters.json`；图片副本在 `data/assistant_badges/`（不存用户本机绝对路径）。
- 角色默认徽章；服装可选覆盖。解析顺序：服装 → 角色 → 无托管徽章（前端可回退缓存/内置脸）。
- 接口：`/characters/badge/current|import|update|clear` 等（见 `services/gui_api/assistant_badge_service.py`）。
- 限制：图片 ≤ 10 MiB；scale `0.5..3.0`；offset `-1.0..1.0`。Data URL 仅响应、不持久化。

## 嵌入模型目录

- 模型目录统一管理嵌入模型；运行时只选 `embedding_model_id`。
- 同模型同维度可复用索引；换模型/维度需重建，不自动清空知识数据。
- 详见 `docs/architecture/memory.md`。

## 知识库可用化 + 人设 current（2026-08-13）

已落地计划 `docs/superpowers/plans/2026-08-13-knowledge-and-persona-timeline.md` 的 **B0 + A0–A4**。未做 A5/A6 与 B1–B4。

- 闲聊默认不查知识库；明确说「设定 / 资料 / 知识库 / 文档里 / 词条」才自动注入，并带来源和资料约束。
- 普通文档按段落分块；未改文件且 `chunker_version` 一致才 skip；升级后的旧按行清单会自动重导。改过会替换旧块。
- 人设只取当前有效；纠正原子 supersede；人设不带会话号；没有通用 `valid_days` TTL。
- 关系 / 经历时间线 / 「以前怎么样」历史召回还没做。
- 契约见 `docs/architecture/memory.md`。

## 兼容路径的角色自然聊与接线收敛（2026-08-18）

已按 `docs/architecture/README.md` 落地 P0–P4b（插件窄口；`ctx["chat_service"]` 已撤）。

- 桌面 / QQ 私聊：Character Thought → 词法表情（默认 1 条）→ 主回复 → 禁词守卫。Thought 超时走 `chat_with_ai(..., timeout_sec=)`，`max_tokens` 已接线。
- 作用域内且要出声或出气泡时走非流式，守卫发生在 catchphrase / share 之前。
- 闲聊不再二次 polish；`qq_polish_mode` 与未接线的 `modules/memory/prompt_builder.py` 已删。传感器观察报告改写、工具直出软化仍在。
- `VISION_MODE` 默认 `separate`；一次视觉+说话用环境变量 `VISION_MODE=direct`。
- 设置 → 记忆 / 知识走 `MemoryGuiService` / `KnowledgeGuiService`，与聊天共用进程内 Memory Core；导入走 `ingest_knowledge_paths`。
- `ctx["knowledge"]` = `BrainKnowledgePort`；另有 `gateway` / `tts` / `app`。`ctx["brain"]` 仍在。**已撤** `ctx["chat_service"]`。提示词技能层已删除，不再注入 `ctx["skills"]`。架构 P5（拆闲聊编排）已做。

## QQ 私聊回发拟人（已读 / 正在输入）

私聊回发前会走 `gateway_sender`：已读 → `set_input_status` → 按字数短延迟 → 再 `send_private_msg`。群聊不走这套。

- 入口：`services/chat_support/qq_humanize.py`、`GatewaySender.send_reply`、`NapCatOneBotAdapter.set_input_status` / `mark_private_read`。
- 这和 `QQ_PRIVATE_CONTINUOUS_*` 不是同一件事：后者是等对方打完字再合并入站。
- NapCat `heartInterval` 只是 OneBot WebSocket 探活，改它不会让对面看起来更像真人。
- 登录连上后可设一次在线（`set_online_status` status=10）。签名、说说仍不改。
- 开关默认开：`NAPCAT_HUMANIZE_ENABLED` / `MARK_READ` / `TYPING` / `SET_ONLINE`。
- 打字等待默认 90ms/字，夹在 0.45–2.2s；私聊多段间隔默认 0.45–1.05s。测试注入 `sleep_fn` / `rng`，`humanize_config=None` 时整套跳过。

## 运行健康 + Rust 纯文本屏幕

- 进程内 `RuntimeHealthCenter` 只观测；Qt 顶栏与详情窗读同一 `snapshot()`，不经 HTTP 回环。
- 屏幕吐槽走 Tauri 文本事件，不在 Python 里截图/视觉升级。
- 同页挂机不得说「打开了 N 次」：会话去抖（默认离开 ≥ 90s 再回才 +1）。

## 久坐弹窗：桌面端显示、模板在窗、LLM 在气泡

- 活动仍只由 Tauri 采集并 `POST /gui/activity-ingest`（`source=live2d-tauri`）。
- 连上声明 `live2d.protocol.v1` 的增强版后：Python 负责判定（免打扰、宽限、冷却、in-flight）、选表情包、套 `SEDENTARY_POPUP_*` 模板，经 GUI WS 下发 `sedentary_popup`；**不把服务器文件路径交给桌面**，图片用 data URL。
- 增强版已连接时不再本地抢弹；稍后/关闭 `POST /gui/sedentary/ack`，与 Python `_sedentary_user_suppressed_until` 对齐。未连接时 Rust 仍可独立弹窗，Python 无前端则 Qt 兜底。
- 弹窗正文只用模板，不用 LLM。角色口头提醒仍走 `send_active_alert` → 气泡 + TTS。
- 顶部工作时长文案为「工作了多久」。控制中心连上后端后以 `GET/POST /gui/sedentary` 为准。

## v2.0 跨机大脑 / 客户端分离、统一 EXE 与跨机设备路由（2026-12-15）

- **单仓库四模式 & 统一 EXE 启动器**：`launcher.py` + `build_launchers.ps1` 同源打包 `Live2D-Suzu.exe`（单机一体默认）、`Live2D-Suzu-Brain.exe`（独立大脑）、`Live2D-Suzu-Client.exe`（远程客户端 + SSH 监督）、`Live2D-Suzu-Setup.exe`（图形化模式向导，写入 `launch_mode.json`）；依赖拆分为 `requirements.txt` / `requirements-brain.txt` / `requirements-client.txt`。
- **远程客户端完备化与双向重启**：`modules/gui/attached_tray.py` 通过 `RemoteBrainBridge` 补齐健康中心、久坐计时、角色徽章、模式、勿扰、TTS、换装、本地 Sherpa-ONNX 语音输入与 Live2D 自动拉起；`deploy/split/client_supervisor.py` 监听退出码 `100` 实现客户端无缝重启且不断开 SSH 隧道；独立 `--brain-server` 支持原地自拉起重启。
- **跨机全局设备路由**：`services/device_routing.py`、`services/host_device_ops.py`、`modules/gui/client_device.py` 与 `integrations/desktop_server.py` 扩展 `device_capabilities` / `device_request` / `device_response`（不入回放历史、按 `SUZU_VISION_CLIENT_HOST` 绑定与会话 grant 校验）。硬件查询、音量/亮度/锁屏、主动截屏共用持久化全局默认目标（`auto` / `client` / `brain`）并支持对话临时覆盖；客户端托盘和 WebUI 均可一键切换与实时查询硬件状态。
- **Web 控制台 v2.0 补全**：新增记忆管理（`MemoryTab`）、知识库（`KnowledgeTab`）、QQ 网关（`QqGatewayTab`）、感知规则与跨机设备路由（`SensorsRulesTab`）、表达库与表情包缩略图墙（`ExpressionMemeTab` + `/gui/meme-pack/file`）。
- **Live2D 离线休眠**：`modules/live2d_transport.py`、`modules/emotion_controller.py` 与 `core/application.py` 在无 Live2D 客户端连接时自动抑制动作/渲染推送与无效语音播报，避免后台报错与空耗。
