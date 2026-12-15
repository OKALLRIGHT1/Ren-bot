<p align="center">
  <img src="assets/avatar.png" width="128" alt="Live2D-Suzu">
</p>

<h1 align="center">Live2D-Suzu (Ren-bot) v2.0</h1>

<p align="center">
  <strong>支持「单机一体」与「跨机大脑 / 桌面客户端分离」的本地 AI 桌面伴侣与个人智能助理</strong><br>
  持久记忆 · 多模态感知 · Live2D 拟真桌宠 · QQ/NapCat 7×24h 陪伴 · Companion Web 控制台 · 跨机设备路由
</p>

<p align="center">
  <a href="https://github.com/OKALLRIGHT1/Ren-bot/releases/latest"><strong>📦 前往 Releases 下载 v2.0.0 EXE 启动器与 Live2D 桌宠渲染器</strong></a>
</p>

<p align="center">
  <a href="#-快速开始">快速开始</a> ·
  <a href="#-深度指南可展开查看">跨机分离部署</a> ·
  <a href="#-深度指南可展开查看">QQ / MCP 接入</a> ·
  <a href="#-深度指南可展开查看">插件体系</a> ·
  <a href="#-深度指南可展开查看">V2 架构</a> ·
  <a href="#-深度指南可展开查看">常见问题排查</a>
</p>

<p align="center">
  <img src="assets/readme/desktop.png" width="360" alt="Live2D 桌面形象预览">
</p>

---

## ✨ v2.0 核心特性

- **🔀 一套仓库，两种形态自由切换（单机开箱 / 跨机分离）**
  - **单机一体（默认）**：大脑、Qt 托盘遥控窗、Web 控制台、Live2D 桌宠全在一台电脑运行，下载后双击 **`Live2D-Suzu.exe`** 即可使用；也支持 `--split-qt` 单机双进程防 UI 卡顿。
  - **跨机分离（7×24h 推荐）**：将 **AI 大脑**（记忆库、QQ 机器人、定时心跳、Web 控制台）部署在低功耗小主机 / NAS / 服务器上，主力电脑仅运行轻量 **桌面客户端 + Live2D 桌宠**；主电脑关机时大脑自动进入 Live2D 休眠，QQ 陪伴与日程任务照常在线。
- **🚀 角色化 EXE 一键启动器（含图形化模式切换向导）**
  - 同源构建 4 个无黑框轻量单文件 EXE，可直接从 [GitHub Releases](https://github.com/OKALLRIGHT1/Ren-bot/releases/latest) 下载：
    - `Live2D-Suzu.exe`：默认单机一体（或按已保存的 `launch_mode.json` 启动）
    - `Live2D-Suzu-Brain.exe`：独立 24×7 无头大脑服务器
    - `Live2D-Suzu-Client.exe`：独立远程桌面客户端（自动维护 SSH 加密隧道 + Qt + Live2D）
    - `Live2D-Suzu-Setup.exe`：可视化切换单机 / 双进程 / 独立大脑 / 远程客户端配置
- **🖥️ 跨机全局设备路由与客户端双向重启**
  - 硬件监控、音量/亮度/锁屏控制、主动截屏共用一个全局默认目标（**自动优先主电脑** / **仅主电脑** / **仅小主机**），支持聊天或 QQ 单次临时指定（如“看看小主机内存”“截主电脑第 2 块屏”）。
  - 客户端托盘提供持久化授权开关（锁屏、勿扰、全黑画面自动跳过），支持 **`🔄 重启客户端`**（不断开 SSH 隧道与 Live2D）和 **`🧠 重启远程大脑`**。
- **🌐 Companion Web 控制台 v2.0**
  - 单进程托管在 `http://127.0.0.1:8097/webui/`，内置 5 套主题、角色手账日记本、核心记忆与向量管理、本地知识库、QQ 网关、感知规则与跨机路由、表情包图库、5 槽位模型路由、Token 与 KV Cache 成本观测。
- **🧠 智能记忆 2.0 · Live2D 拟真交互 · 离线语音 · QQ / MCP 生态**
  - SQLite 唯一事实源 + Chroma 向量检索（兼容本地 Ollama `bge-m3`）+ Sleep-Time 空闲整理 + 每日手账日记；多角色服装切换、情绪动作口型同步、客户端本地 Sherpa-ONNX（Qwen3-ASR / Zipformer）语音输入；原生接入 QQ/NapCat 与 MCP 工具。

---

## 🏗️ 运行模式对比

```mermaid
flowchart LR
  subgraph Single["模式 A：单机一体（默认）"]
    S1["Live2D-Suzu.exe"] --> S2["Brain + Qt + WebUI + Live2D (同一台电脑)"]
  end

  subgraph Split["模式 B：跨机分离（7x24h 小主机 + 主力电脑）"]
    B["小主机 / 服务器\nLive2D-Suzu-Brain.exe\n(--brain-server)"]
    C["主力电脑\nLive2D-Suzu-Client.exe\n(SSH 隧道 + Qt + Live2D)"]
    QQ["QQ / NapCat 24h"] <--> B
    B <-->|"127.0.0.1:18098 HMAC 配对\n127.0.0.1:8097 WebUI\n127.0.0.1:18096 Live2D"| C
  end
```

| 运行模式 | 适用场景 | 依赖文件 | 启动 EXE | 命令行等效 |
| :--- | :--- | :--- | :--- | :--- |
| **单机一体（默认）** | 大多数用户，一台电脑开箱即用 | `requirements.txt` | `Live2D-Suzu.exe` | `python boot.py` |
| **单机双进程** | 单机用户，隔离 UI 与大脑防卡顿 | `requirements.txt` | `Live2D-Suzu.exe --split` | `python boot.py --split-qt` |
| **独立大脑服务器** | 小主机 / NAS / 云服务器 7×24h 挂机 | `requirements-brain.txt` | `Live2D-Suzu-Brain.exe` | `python boot.py --brain-server` |
| **独立远程客户端** | 主力机 / 笔记本连远程大脑与桌宠 | `requirements-client.txt` | `Live2D-Suzu-Client.exe` | `python boot.py --connect-qt --with-live2d` |

> 随时可运行 **`Live2D-Suzu-Setup.exe`**（或 `Live2D-Suzu.exe --configure`）在图形窗口中自由切换模式。

---

## ⚡ 快速开始

### 单机一体模式（推荐大多数用户）

1. **安装 Python 3.10 或 3.11 依赖**：
   ```bash
   python -m venv .venv
   # Windows:
   .venv\Scripts\python.exe -m pip install -r requirements.txt
   # Linux / macOS:
   # .venv/bin/python -m pip install -r requirements.txt
   ```
2. **准备配置文件**：
   ```bash
   copy .env.example .env
   ```
   编辑 `.env` 填入至少一个 OpenAI 兼容模型密钥（如 DeepSeek / OpenAI / Gemini / Ollama）；也可留空，启动后在设置中心或 Web 控制台可视化填入并一键测速。
3. **下载 EXE 启动器与 Live2D 桌面渲染器（无需自行编译）**：
   前往 [GitHub Releases (v2.0.0)](https://github.com/OKALLRIGHT1/Ren-bot/releases/latest) 直接下载：
   - **启动器**：`Live2D-Suzu.exe`（按需下载 `Live2D-Suzu-Setup.exe`）放到项目根目录；
   - **Live2D 渲染器（可选）**：`live2d-enhanced.exe` 放到项目根目录或 `frontend/` 目录（也可通过 `.env` 的 `SUZU_LIVE2D_EXE` 指定路径）。不放也能正常使用聊天、WebUI 与 QQ 机器人。
4. **启动**：
   - 双击 **`Live2D-Suzu.exe`**（或命令行运行 `.venv\Scripts\python.exe boot.py`）。
   - 启动后可通过托盘菜单或浏览器访问 `http://127.0.0.1:8097/webui/` 打开 Web 控制台。

---

## 📚 深度指南（可展开查看）

<details>
<summary><strong>🔀 跨机分离部署指南（7×24h 独立大脑 + 远程桌面客户端）</strong></summary>

### 1. 大脑端（小主机 / NAS / 服务器）
1. 安装精简大脑依赖（无需 PySide6）：
   ```bash
   python -m venv .venv
   .venv\Scripts\python.exe -m pip install -r requirements-brain.txt
   ```
2. 复制跨机模板并填入模型密钥：
   ```bash
   copy deploy\split\brain.env.example .env
   ```
   如需限定主电脑设备名用于硬件/截屏代理校验，在大脑 `.env` 中设置 `SUZU_VISION_CLIENT_HOST=<主电脑hostname>`（留空则允许已配对客户端）。
3. 生成唯一配对密钥（默认位于 `data/desktop.key`，切勿公开）：
   ```bash
   .venv\Scripts\python.exe boot.py --init-desktop-key
   ```
4. 从 [GitHub Releases](https://github.com/OKALLRIGHT1/Ren-bot/releases/latest) 下载 **`Live2D-Suzu-Brain.exe`** 放根目录双击启动，或运行：
   ```powershell
   .\deploy\split\split.ps1 -Mode Brain -Python .venv\Scripts\python.exe
   ```

### 2. 客户端（主力电脑 / 笔记本）
1. 安装轻量客户端依赖（无需 ChromaDB / Playwright）：
   ```bash
   python -m venv .venv
   .venv\Scripts\python.exe -m pip install -r requirements-client.txt
   ```
2. 将大脑生成的 `data/desktop.key` 安全复制到主力电脑的 `data/desktop.key`。
3. 配置到大脑主机的 SSH 免密登录（`~/.ssh/config` 配置别名，如 `my-brain-host`）。
4. 从 [GitHub Releases](https://github.com/OKALLRIGHT1/Ren-bot/releases/latest) 下载 **`Live2D-Suzu-Client.exe`**、**`Live2D-Suzu-Setup.exe`** 与 **`live2d-enhanced.exe`**（放根目录或 `frontend/`）。
5. 运行 **`Live2D-Suzu-Setup.exe`** 选中「独立远程客户端」并填好 SSH 别名，之后每次双击 **`Live2D-Suzu-Client.exe`** 即可自动维护 SSH 隧道（转发 `18098 / 18097 / 18096`）、拉起 Qt 遥控窗与 Live2D 桌宠。

### 3. 跨机日常操作
- **默认电脑切换**：托盘右键 / `...` 菜单 -> **「🖥️ 默认设备与快捷调用」**，或 WebUI「感知与规则」页顶部，支持在 `自动（主电脑优先）` / `仅主电脑` / `仅小主机` 间一键切换，并提供免 Token 实时硬件查询与一键截屏入口。
- **一键重启**：托盘菜单提供 **`🔄 重启客户端`**（不断开 SSH 与 Live2D）与 **`🧠 重启远程大脑`**（约 5–10 秒自动重连）。

</details>

<details>
<summary><strong>🐧 QQ / NapCat 与 MCP 工具接入指南</strong></summary>

### 1. QQ / NapCat 接入
- 建议使用 **QQ 副号 + NapCat**，先仅开私聊确认稳定后再按需开启群聊（默认群聊仅响应 `@我`）。
- 在设置中心或 WebUI「QQ 网关」页面配置（同机推荐值）：
  - **Webhook / 反向 WS 入站**：`127.0.0.1:8095`，路径 `/chat/napcat`（若端口冲突可改为 `18095`）
  - **NapCat API Base**：`http://127.0.0.1:3000`，并填写对应 Access Token / API Token
  - **Master QQ**：填写你的主人 QQ 号（自动同步到主动心跳与高危权限隔离）
- **拟人化与边界**：
  - QQ 来源消息默认**不驱动本地桌面 Live2D / TTS**，避免打扰桌面；
  - 私聊回发自动执行「已读 → 正在输入 → 按字数短等 → 分段发送」，按 `person_id` 隔离记忆。

### 2. MCP 工具接入
- 支持标准 MCP `stdio`（本地子进程）与 `streamable_http`（远程 HTTP 服务）两种传输模式。
- 在设置页添加 MCP Server 后，内核会经 `ExtensionBus` 统一发现工具，并在聊天中通过渐进式工具发现（`tool_search`）按需加载和调用，每次调用保持独立会话防止僵尸连接。

</details>

<details>
<summary><strong>🔌 核心插件体系与开发要点</strong></summary>

- 主仓库内置 **5 个核心插件**（位于 `plugins/`），更多业务插件可作为外部扩展热插拔加载：
  - `search`：联网搜索（`delegate` 异步委派）
  - `web_reader`：网页正文抓取与摘要
  - `memory_tools`：长期记忆检索与画像查询
  - `vision`：屏幕视觉分析与 QQ 远程截屏（v2.0 支持跨机路由到默认电脑或指定主机）
  - `meme_pack`：专属表情包库（支持 WebUI 缩略图墙管理与情感联动发图）
- **插件权限与安全**：支持按来源（本地桌面 / Master QQ / 群聊）配置访问控制，敏感操作经 `ActionGate` 会话级确认；插件密钥采用本机 Windows DPAPI 加密存储（`data/plugin_secrets.db`）。
- **新增自定义插件**：在 `plugins/<your_plugin>/` 下放置 `config.json` 与 `plugin.py`（实现 `Plugin.run(args, ctx)` 及可选 `get_tool_schema()`），重启或在 WebUI 插件页重载即可生效。

</details>

<details>
<summary><strong>🏗️ V2 微内核架构、记忆 2.0 与自主心跳全景</strong></summary>

1. **微内核主循环（`UnifiedAgentLoop`）**：
   - 单一事件驱动推理循环，支持流式首字情绪标签驱动 Live2D、多气泡（`||`）自然切分、同会话抢话打断与断流安全中止（防止残缺回复污染记忆）。
   - **4 层字节稳定 `PromptComposer`**：将动态时间/心情/RAG 快照剥离至最后一条 `user` 消息头部，保障 OpenAI Chat / Responses / Gemini / DeepSeek 跨协议 KV Prefix Cache 命中率。
2. **多模型 5 槽位路由与成本观测**：
   - 统一封装 OpenAI Chat、OpenAI Responses 与 Gemini Native 协议，按任务（主对话 / 轻量后台 / 识图 / 搜索 / 画图）配置独立主备链，并由 SQLite `TokenUsageStore` 统计 `cached_tokens` 命中率与成本归因。
3. **智能记忆 2.0 与本地知识库**：
   - SQLite 作为唯一事实源 + Chroma 向量语义召回（兼容本地 Ollama `bge-m3`）；支持双时间线状态失效、后台空闲期 Sleep-Time 增量反刍（零聊天阻塞）与每日自动手账日记。
4. **连续情感态（`CompanionMind`）与自主心跳（`HeartbeatEngine`）**：
   - 维护效价 / 唤醒度 / 精力 / 亲密度四维连续情感（3 小时半衰期平滑衰减）与每日 4 时段独立小日常；Master 离桌超时后自动将主动关怀无缝转发至 Master QQ 私聊，严格受免打扰与夜间静默护栏保护。
5. **安全边界**：
   - 默认仅绑定 `127.0.0.1` 回环地址；桌面配对采用 HMAC-SHA256 挑战认证；高危操作受 `ActionGate` 限制；远程截屏不入回放队列，并在锁屏/勿扰/全黑画面时自动跳过。

</details>

<details>
<summary><strong>🛠️ 常见问题排查（Troubleshooting）</strong></summary>

- **Q1：Live2D 没反应或离线时后台刷报错？**
  - 检查 `live2d-enhanced.exe` 是否已启动且端口与 `.env` 的 `GUI_WS_PORT`（默认单机 `8096` / 跨机 `18096`）一致；v2.0 在 Live2D 未连接时大脑会自动进入休眠并跳过语音播报，属正常保护行为。
- **Q2：QQ / NapCat 收不到或发不出消息？**
  - 检查 NapCat 上报地址是否指向大脑的 Webhook/反向 WS 端口，确认 Token 一致且在 QQ 网关设置中开启了「允许副号回发消息」与「允许私聊」。
- **Q3：知识库向量检索或嵌入报错？**
  - 若使用本地 Ollama 嵌入，先确认 `ollama serve` 正在 `127.0.0.1:11434` 运行并已拉取 `bge-m3`（`ollama pull bge-m3`）；切换嵌入模型维度后需在 WebUI「知识库 / 记忆中心」触发一次重建索引。
- **Q4：远程客户端显示已连接但截屏/看硬件失败？**
  - 打开主电脑客户端托盘右键 -> **「🖥️ 默认设备与快捷调用」**，确认「允许读取本机硬件与控制」「允许远程主动截屏」处于勾选状态；若大脑 `.env` 配置了 `SUZU_VISION_CLIENT_HOST`，需与主电脑 `hostname` 命令输出一致；主电脑锁屏或处于勿扰模式时主动截屏会按隐私策略自动跳过。
- **Q5：本地离线语音识别（Qwen3-ASR / Zipformer）未生效？**
  - 确认 `sherpa_model/` 目录下存在完整模型文件（或已设置 `SUZU_ASR_MODEL_DIR` 与 `SUZU_ASR_ENGINE=qwen3|zipformer`），并已安装 `sherpa-onnx>=1.12.34` 与 `sounddevice`。
- **Q6：日志在哪看？**
  - 启动器日志位于 `logs/launcher.log`，主程序与后端日志位于 `logs/` 目录，也可直接在 Web 控制台「日志中心」实时查看。

</details>

<details>
<summary><strong>🔧 开发者：自行编译 EXE 启动器、构建 WebUI 与运行测试</strong></summary>

- **重新编译 4 个 Windows EXE 启动器**（输出至 `dist/launchers/`，加 `-CopyToRoot` 同步到根目录）：
  ```powershell
  .\build_launchers.ps1 -Python python -CopyToRoot
  ```
- **重新构建 Companion Web 控制台前端**（输出至 `webui/dist`，刷新 `/webui/` 即生效）：
  ```bash
  cd webui
  npm install
  npm run build
  ```
- **运行核心单元测试**：
  ```bash
  pytest tests/test_launcher.py tests/test_device_routing.py tests/test_desktop_capture.py tests/test_attached_qt.py
  ```

</details>

---

## 📂 仓库结构

```text
live2d-llm/
├── boot.py                  # 主程序入口（单机 / --split-qt / --brain-server / --connect-qt）
├── launcher.py              # v2.0 统一 EXE 启动器源码（角色自识别 + 图形化模式向导）
├── build_launchers.ps1      # 一键编译 4 个 Windows EXE 启动器
├── Live2D-Suzu.spec         # PyInstaller 打包配置
├── requirements.txt         # 单机一体完整依赖
├── requirements-brain.txt   # 独立大脑轻量依赖（无 PySide6）
├── requirements-client.txt  # 独立远程客户端轻量依赖（无 ChromaDB / Playwright）
├── core/                    # 应用主循环、进程生命周期、单实例锁
├── integrations/            # DesktopServer、GuiHTTP、GuiWS、QQ/NapCat 网关
├── modules/                 # Qt 界面、Live2D 传输、视觉/ASR、记忆核心、模型目录
├── services/                # 聊天/工具路由、跨机设备路由、主机硬件与截屏封装
├── plugins/                 # 5 个内置核心插件（search / web_reader / memory_tools / vision / meme_pack）
├── webui/                   # Companion Web 控制台前端（React + TypeScript + Vite）
├── deploy/split/            # 跨机分离通用启动脚本、SSH 监督器与 .env 模板
└── tests/                   # 自动化单元测试套件
```

## 📄 License

本项目基于 [LICENSE](LICENSE) 开源许可发布。
