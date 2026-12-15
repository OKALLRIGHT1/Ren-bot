# Project Status

接手只看**当前事实**。接线与收敛批次以 `docs/architecture/README.md` 为准。安全未闭环见 `docs/SECURITY_REMEDIATION_PLAN.md`。

## 当前结构（v2.0）

- **启动与分发（单机 / 跨机统一架构）**：
  - 入口：`boot.py` 支持 4 种模式——单机一体（默认）、单机双进程（`--split-qt`）、独立 24×7 无头大脑（`--brain-server`）、独立远程桌面客户端（`--connect-qt --with-live2d`）；`main.py` 仍可作守护入口。
  - Windows EXE 启动器：`launcher.py` + `Live2D-Suzu.spec` + `build_launchers.ps1` 同源构建 4 个角色化无黑框 EXE（`Live2D-Suzu.exe` / `Live2D-Suzu-Brain.exe` / `Live2D-Suzu-Client.exe` / `Live2D-Suzu-Setup.exe`，支持 `launch_mode.json` 图形化切换模式；成品发布于 GitHub Releases `v2.0.0`）。
  - 依赖分层：`requirements.txt`（单机全家桶）、`requirements-brain.txt`（无 PySide6 独立大脑）、`requirements-client.txt`（无 ChromaDB 轻量客户端）。
- **跨机大脑 / 客户端与设备路由**：
  - 配对通道：`integrations/desktop_server.py` ↔ `modules/gui/attached_chat.py`（127.0.0.1:18098，HMAC-SHA256 双向认证，跨机经 `deploy/split/client_supervisor.py` 维护 SSH 隧道）。
  - 客户端能力：`modules/gui/attached_tray.py` 集成 `RemoteBrainBridge`（健康、久坐、模式、换装、徽章）、本地 Sherpa-ONNX 麦克风语音输入、Live2D 自动拉起、一键 **`🔄 重启客户端`**（不断开 SSH 与 Live2D）与 **`🧠 重启远程大脑`**。
  - 跨机全局设备路由：`services/device_routing.py` + `services/host_device_ops.py` + `modules/gui/client_device.py`；机器数据、音量/亮度/锁屏控制、主动截屏共用全局默认目标（`auto` / `client` / `brain`，持久化于 `data/device_routing.json`），支持对话单次覆盖、持久化客户端授权开关、锁屏/勿扰跳过与空白黑屏过滤。
  - 独立大脑 Live2D 休眠：无 Live2D 连接时大脑自动抑制渲染/动作推送与无效语音播报，主电脑关机后 QQ 与后台任务照常运行。
- 默认桌面和 QQ 对话由 `ChatService.process()` 进入 `UnifiedAgentLoop`。传感器或关闭 V2 时走兼容编排。当前接线见 [V2 总览](docs/architecture/V2_SYSTEM_OVERVIEW_AND_RESUME.md)。
- 插件系统：`modules/plugin_manager.py` 和 `plugins/`。窄口：`knowledge` / `gateway` / `tts` / `app`；`brain` 仍在。**不再**注入 `ctx["chat_service"]` 或 `ctx["skills"]`。
- Qt 桌面设置中心：`modules/gui/`；记忆/知识页走 `services/gui_api/`。
- GUI HTTP/WS：`integrations/gui_http.py` / `integrations/gui_ws.py`，领域逻辑优先 `services/gui_api/`。
- Live2D 前端：独立仓库；本仓通过认证 GUI 通道通信。
- 桌面活动与久坐：Tauri 上报 `/gui/activity-ingest`；主程序只消费 `source=live2d-tauri`。连上增强版后，弹窗由桌面端渲染后端模板（话术/表情包），LLM 口头提醒只走气泡；顶部文案为「工作了多久」。未连接时增强版可独立弹窗。稍后/关闭经 `POST /gui/sedentary/ack` 回告冷却。
- 记忆：SQLite 为写入真相源。每轮都按当前这句话加上一句助手回复检索，回复路径不再调用精排模型。写回先记入 `memory_writeback_pending`，聊天线程只负责入队；成功就删掉该行，失败退避，五次后标失败。称呼始终可注入，其它事实只有用得上才带上。提示要求自然说出，不要说成「你说过」或「我记得」。单值事实内容冲突时标成 conflicted，不覆盖旧条；明确纠正才废止旧条。人和事的关系按实体边保存，点名可以召回。
- 跟进：任务问句带上原文摘要；关心按话题，同一话题约 20 小时内不重复，勿扰时不发。跟进和正文分成两段气泡。四字以内和「你好」这类短句不做 Character Thought（超时约 1.2 秒）。静音气泡下限约 1 秒。
- 表情：离开当前情绪时先停一步再切到另一组；安静约 90 秒后强度下降，约 5 分钟才回到平静。闲置动作间隔偏长，刚有活动时不播。久坐提醒三句轮换。
- 屏幕吐槽：模型如果把英文草稿、`<neutral>` 这类标签或「数字符」的过程说出来，这一句直接丢掉，不念。
- 工具：函数调用轮和执行共用 `plugin_executable_in_pass`。`delegate` 工具不在 react 轮暴露。确认按会话保存，5 分钟过期，挂起时只挡新的工具调用。
- 插件默认超时 30 秒。超时回写是「结果未知，不要重试」，因为底层线程不一定已经停掉。

## 当前重点

- 主程序与 Live2D 前后端分离：`docs/superpowers/specs/2026-07-16-frontend-backend-separation-design.md` 与对应 07-16 计划。
- QQ / NapCat 走 `integrations/chat_gateway/`；QQ 来源默认不驱动本地 Live2D/TTS。私聊回发会已读 + 正在输入 + 短延迟（`NAPCAT_HUMANIZE_*`）。
- Agent 工具经插件 + `ActionGate`；见 `docs/agent-runtime.md` 与安全文档。
- 知识/人设未做部分（A5/A6、B1–B4）：`docs/superpowers/plans/2026-08-13-knowledge-and-persona-timeline.md`。
- 近史 Task 12 Planner 未做：`docs/superpowers/plans/2026-08-05-conversation-continuity.md`。
- 工具轮部分 function call（兼容路径默认 dual；P4b 已撤 `ctx["chat_service"]`；第三波 schema 见计划 P7）：`docs/superpowers/plans/2026-08-21-tool-calling-function-call.md`。
- 灾害预警属于可选插件计划，验收入口为 `plugins/disaster_warning/plugin.py`，当前审查的安装未包含该插件。
- Web 控制台位于 `/webui/`：内置 5 套主题（默认清新浅色「晴空水波」），覆盖角色日记手账、陪伴与心跳、信息查询中心、**核心记忆与向量管理**（`MemoryTab`）、**本地知识库**（`KnowledgeTab`）、**QQ 网关配置**（`QqGatewayTab`）、**感知规则与跨机默认电脑路由**（`SensorsRulesTab`）、**表达库与表情包缩略图管理**（`ExpressionMemeTab` + `/gui/meme-pack/file`）、模型 5 槽位路由与 Token 可观测面板。
- 视觉与陪伴闭环：屏幕视觉查岗显式走 `multimodal_chat_chain()`（跳过纯文本旧缓存，`openai_responses` 透传 `input_image`）；`SmartMemoryManager` 待反刍对话持久化到 `_sleep_queue`（重启不丢、单轮空闲 1 小时可整理）；`CompanionMind` + `HeartbeatEngine` 支持按角色/星期/实况天气生成每日 4 时段独立小日常（`day_scenes`）、首次轻问候、跨端 QQ 离席衔接与表情包联动；久坐弹窗与主动提醒融入当前角色口吻。
- 启动隔离：静音模式下不探测 GPT-SoVITS；已禁用插件仅暴露元数据、不加载执行代码；每日日记生成带分段与总超时保护（20s / 55s）。
- 减重规则：`docs/architecture/project_slimdown.md`。体量请现测，不要信旧表。

## 文档树

### 用户 / 运维

- `README.md`：v2.0 介绍、单机/跨机模式与 Releases 下载
- `deploy/split/README.md`：跨机分离部署指南（独立大脑 + 远程客户端）
- `MCP_QQ_SETUP_GUIDE.md`：QQ / NapCat / MCP
- `docs/TROUBLESHOOTING.md`：排查
- `docs/ESP32_TFT_QUICKSTART.md` / `docs/EMBEDDED_ASSISTANT_PLAN.md`：硬件（暂缓，保留）

### 开发（长期事实）

- `docs/architecture/README.md`：**接线与批次入口**
- `docs/architecture/memory.md`：记忆/知识契约
- `docs/architecture/shipped-features.md`：已落地行为
- `docs/architecture/project_slimdown.md`：瘦身门槛
- `docs/architecture/coupling-and-overdesign-review.md`：审查原文（P0–P4b 已标落地）
- `PLUGINS_GUIDE.md` / `docs/agent-runtime.md` / `docs/SECURITY_REMEDIATION_PLAN.md`

### 仍进行中的计划 / 设计

- `docs/superpowers/specs/2026-07-16-frontend-backend-separation-design.md`
- `docs/superpowers/plans/2026-07-16-frontend-backend-connection-profiles.md`
- `docs/superpowers/plans/2026-08-05-conversation-continuity.md`（Task 12 未做）
- `docs/superpowers/plans/2026-08-13-knowledge-and-persona-timeline.md`（A5/A6、B1–B4 未做）
- `docs/superpowers/plans/2026-08-21-tool-calling-function-call.md`（兼容路径的工具轮 FC，默认 dual）
- `docs/superpowers/plans/2026-08-27-qwen3-asr.md`（Qwen3-0.6B 适配已接入；各部署需检查 sherpa API、模型、VAD 和实际录音）
- `docs/superpowers/specs/2026-08-03-runtime-health-and-rust-screen-design.md`（已落地设计说明）

已做完并删掉的勾选表：08-03 运行健康/Rust 屏实施计划、08-04 健康 GUI 计划与设计、08-11 自然聊计划、08-12 屏幕会话次数计划；另删同日重复审查 `docs/CODE_REVIEW_COUPLING.md`。

## 维护规则

1. 长期事实写 `docs/architecture/` 或本文件，不要堆流水账。
2. 一次性 plan / review / 勾选表：做完即删，或只留 architecture 摘要。
3. 安全边界变化同步 `docs/SECURITY_REMEDIATION_PLAN.md`。
4. 用户向说明只写 `README.md` 和 setup/troubleshooting。
5. 硬件文档在砍掉硬件方向前保留。
