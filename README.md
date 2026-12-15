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
  <img src="assets/readme/desktop.png" width="360" alt="Live2D 桌面形象预览">
</p>

---

## ✨ v2.0 全新亮点

- **🔀 一套仓库，两种形态自由切换（单机开箱 / 跨机分离）**
  - **单机一体（默认）**：大脑、Qt 托盘遥控窗、Web 控制台、Live2D 桌宠全在一台电脑运行，下载后双击 **`Live2D-Suzu.exe`** 即可使用；也支持 `--split-qt` 单机双进程防 UI 卡顿。
  - **跨机分离（7×24h 推荐）**：将 **AI 大脑**（记忆库、QQ 机器人、定时心跳、Web 控制台）部署在低功耗小主机 / NAS / 服务器上，主力电脑仅运行轻量 **桌面客户端 + Live2D 桌宠**；主电脑关机时大脑自动进入 Live2D 休眠，QQ 陪伴与日程任务照常在线。
- **🚀 角色化 EXE 一键启动器（含图形化模式切换向导）**
  - 同源打包出 4 个无黑框轻量单文件 EXE（不捆绑重型推理引擎）：
    - `Live2D-Suzu.exe`：默认单机一体（或按已保存的 `launch_mode.json` 启动）
    - `Live2D-Suzu-Brain.exe`：独立 24×7 无头大脑服务器
    - `Live2D-Suzu-Client.exe`：独立远程桌面客户端（自动维护 SSH 加密隧道 + Qt + Live2D）
    - `Live2D-Suzu-Setup.exe`：可视化切换单机 / 双进程 / 独立大脑 / 远程客户端配置
- **🖥️ 跨机设备路由与本机代理**
  - 统一配置默认目标电脑：**自动（主电脑在线优先，关机自动回退小主机）** / **仅主电脑** / **仅小主机**，支持对话或 QQ 临时指定（如“看看小主机内存”“截主电脑第 2 块屏”）。
  - 客户端托盘提供持久化授权开关（支持硬件监控、音量/亮度/锁屏、远程主动截屏；锁屏与勿扰自动跳过）以及 **`🔄 重启客户端`**（不断开 SSH 与 Live2D）和 **`🧠 重启远程大脑`**。
- **🌐 Companion Web 控制台 v2.0**
  - 单进程内置静态 SPA（默认 `http://127.0.0.1:8097/webui/`），集成 5 套主题、角色手账日记本、核心记忆与向量库管理、本地知识库、QQ 网关配置、感知与跨机路由、表情包图库、5 槽位模型路由、插件市场、Token 与 KV Cache 成本观测。
- **🧠 智能记忆 2.0 & 本地知识库**
  - SQLite 唯一事实源 + Chroma 向量语义检索（兼容本地 Ollama `bge-m3` 等嵌入模型）+ 人物画像 + 每日自动手账日记 + 本地文档切片检索。
- **🎭 Live2D 拟真交互 & 本地离线语音识别**
  - 支持多角色与多套服装热切换、情绪联动动作与表情、口型同步（Lip-sync）、Edge-TTS / GPT-SoVITS 语音合成，以及客户端本地 Sherpa-ONNX 离线语音输入。
- **🐧 QQ / NapCat 与 MCP 工具生态**
  - 支持 OneBot / NapCat 反向 WebSocket 与 HTTP Webhook 双接入、主人权限隔离、私聊拟人化回发、多模态识图与截图回发；原生兼容 MCP（`stdio` / `streamable_http`）工具扩展。

---

## 🏗️ 架构总览（单机 vs 跨机）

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

### 运行模式对比

| 运行模式 | 适用场景 | 依赖文件 | 启动 EXE | 命令行等效 |
| :--- | :--- | :--- | :--- | :--- |
| **单机一体（默认）** | 大多数用户，一台电脑开箱即用 | `requirements.txt` | `Live2D-Suzu.exe` | `python boot.py` |
| **单机双进程** | 单机用户，隔离 UI 与大脑防卡顿 | `requirements.txt` | `Live2D-Suzu.exe --split` | `python boot.py --split-qt` |
| **独立大脑服务器** | 小主机 / NAS / 云服务器 7×24h 挂机 | `requirements-brain.txt` | `Live2D-Suzu-Brain.exe` | `python boot.py --brain-server` |
| **独立远程客户端** | 主力机 / 笔记本连远程大脑与桌宠 | `requirements-client.txt` | `Live2D-Suzu-Client.exe` | `python boot.py --connect-qt --with-live2d` |

> 随时可以运行 **`Live2D-Suzu-Setup.exe`**（或 `Live2D-Suzu.exe --configure`）打开图形化窗口，在单机与跨机模式之间自由切换。

---

## ⚡ 快速开始

### 方式一：单机一体模式（最简单，推荐绝大多数用户）

1. **准备 Python 3.10 或 3.11 并安装依赖**：
   ```bash
   python -m venv .venv
   # Windows:
   .venv\Scripts\python.exe -m pip install -r requirements.txt
   # Linux / macOS:
   # .venv/bin/python -m pip install -r requirements.txt
   ```
2. **配置环境变量**：
   ```bash
   copy .env.example .env
   ```
   编辑 `.env` 填入至少一个 OpenAI 兼容模型密钥（如 DeepSeek / OpenAI / Gemini / Ollama）；也可留空，首次启动后直接在图形化设置中心 / Web 控制台填写并一键测速。
3. **下载 EXE 启动器与 Live2D 桌面渲染器（无需自行编译）**：
   前往 [GitHub Releases (v2.0.0)](https://github.com/OKALLRIGHT1/Ren-bot/releases/latest) 直接下载：
   - **启动器**：下载 `Live2D-Suzu.exe`（以及按需下载 `Live2D-Suzu-Setup.exe`）放入项目根目录；
   - **Live2D 桌面渲染器（可选）**：下载 `live2d-enhanced.exe` 放入项目根目录或 `frontend/` 目录（也可在 `.env` 中通过 `SUZU_LIVE2D_EXE` 指定路径）。未放置时程序照常运行聊天、WebUI 与 QQ 机器人。
4. **启动程序**：
   - **Windows EXE 启动（推荐）**：直接双击 **`Live2D-Suzu.exe`**（如需自己重新编译 EXE，见下方「方式三」）
   - **命令行启动**：
     ```bash
     .venv\Scripts\python.exe boot.py
     ```
5. 启动后，通过任务栏托盘菜单或浏览器访问 `http://127.0.0.1:8097/webui/` 打开 Web 控制台。

---

### 方式二：跨机分离部署（小主机 24×7 大脑 + 主力电脑桌面客户端）

1. **大脑端（小主机 / NAS / 服务器）**：
   - 安装精简后端依赖（无需 PySide6）：`pip install -r requirements-brain.txt`
   - 复制配置模板：`copy deploy\split\brain.env.example .env`
   - 生成唯一配对密钥：`python boot.py --init-desktop-key`（生成 `data/desktop.key`，请勿泄露）
   - 从 [GitHub Releases](https://github.com/OKALLRIGHT1/Ren-bot/releases/latest) 下载 **`Live2D-Suzu-Brain.exe`** 放入根目录并双击启动独立大脑。
2. **客户端（主力电脑）**：
   - 安装轻量客户端依赖（无需 ChromaDB / Playwright）：`pip install -r requirements-client.txt`
   - 将大脑生成的 `data/desktop.key` 安全复制到主力电脑的 `data/desktop.key`
   - 配置到大脑主机的 SSH 免密登录（`~/.ssh/config`）
   - 从 [GitHub Releases](https://github.com/OKALLRIGHT1/Ren-bot/releases/latest) 下载 **`Live2D-Suzu-Client.exe`**、**`Live2D-Suzu-Setup.exe`** 与 **`live2d-enhanced.exe`**（放根目录或 `frontend/`）
   - 运行 **`Live2D-Suzu-Setup.exe`** 选择「独立远程客户端」并填入 SSH 别名，之后每次双击 **`Live2D-Suzu-Client.exe`** 即可自动拉起加密隧道、Qt 遥控窗与 Live2D 桌宠。

完整跨机步骤、端口说明与排障指南详见 [deploy/split/README.md](deploy/split/README.md)。

---

### 方式三：自行编译 Windows EXE 启动器

项目内置了轻量 PyInstaller 打包脚本，只需在装有 `pyinstaller` 的环境中执行一次即可生成全部 4 个 EXE：

```powershell
.\build_launchers.ps1 -Python python -CopyToRoot
```

生成结果位于 `dist/launchers/`（加 `-CopyToRoot` 会同时复制到仓库根目录）：
- `Live2D-Suzu.exe`
- `Live2D-Suzu-Brain.exe`
- `Live2D-Suzu-Client.exe`
- `Live2D-Suzu-Setup.exe`

---

## 🛠️ Web 前端构建与开发测试

- **重新构建 Web 控制台前端**：
  ```bash
  cd webui
  npm install
  npm run build
  ```
  构建产物输出至 `webui/dist`，由后端自动托管，刷新 `/webui/` 即可生效。
- **运行核心单元测试**：
  ```bash
  pytest tests/test_launcher.py tests/test_device_routing.py tests/test_desktop_capture.py tests/test_attached_qt.py
  ```

---

## 🛡️ 安全与隐私设计

- **默认仅监听回环地址 (`127.0.0.1`)**：桌面协议、WebUI 与 Live2D 通道默认不暴露局域网/公网明文端口；跨机通信通过 SSH 隧道 + HMAC-SHA256 双向认证保护。
- **API 与插件密钥保护**：支持 Windows DPAPI 加密存储与本地登录会话保护，`.gitignore` 默认隔离 `.env`、`*.key`、`data/`、`memory/` 与个人部署配置。
- **客户端隐私兜底**：远程主动截屏与视觉查岗均支持本机一键关闭，并在系统锁屏、非交互桌面、勿扰模式（DND）或敏感窗口时自动跳过，且截图不写入聊天回放日志。

---

## 📂 仓库结构

```text
live2d-llm/
├── boot.py                  # 主程序入口（支持单机 / --split-qt / --brain-server / --connect-qt）
├── launcher.py              # v2.0 统一 EXE 启动器源码（角色自识别 + 图形化模式向导）
├── build_launchers.ps1      # 一键编译 4 个 Windows EXE 启动器
├── Live2D-Suzu.spec         # PyInstaller 打包配置
├── requirements.txt         # 单机一体完整依赖
├── requirements-brain.txt   # 独立大脑轻量依赖（无 GUI）
├── requirements-client.txt  # 独立远程客户端轻量依赖（无向量库/LLM 后端）
├── core/                    # 应用主循环、进程生命周期、单实例锁
├── integrations/            # DesktopServer、GuiHTTP、GuiWS、QQ/NapCat 网关
├── modules/                 # Qt 界面、Live2D 传输、视觉/ASR、记忆核心、模型目录
├── services/                # 聊天/工具路由、跨机设备路由、主机硬件与截屏封装
├── plugins/                 # 5 个内置核心插件（search / web_reader / memory_tools / vision / meme_pack）
├── webui/                   # Companion Web 控制台前端（React + TypeScript + Vite）
├── deploy/split/            # 跨机分离通用部署模板与 SSH 客户端监督器
├── docs/architecture/       # 系统架构文档（V2_SYSTEM_OVERVIEW_AND_RESUME.md）
└── tests/                   # 自动化单元测试套件
```

更多底层架构细节请参阅 [V2 系统总览](docs/architecture/V2_SYSTEM_OVERVIEW_AND_RESUME.md)。

---

## 📄 License

本项目基于 [LICENSE](LICENSE) 开源许可发布。
