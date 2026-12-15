# 跨机分离部署指南（独立大脑 + 远程桌面客户端）

适合希望将 **AI 大脑（记忆、QQ/NapCat、定时心跳、Web 控制台）** 24×7 运行在小主机 / NAS / 服务器上，同时在 **主力电脑** 上使用 **Qt 桌面遥控窗 + Live2D 桌宠 + 本机语音输入 + 跨机硬件/截屏代理** 的用户。

> 如果你只需要在**一台电脑**上使用，无需本指南，直接按根目录 `README.md` 的「单机一体模式」安装并双击 `Live2D-Suzu.exe` 即可。

---

## 架构概览

- **大脑端（小主机 / 服务器）**：仅绑定 `127.0.0.1` 回环端口，不暴露公网或局域网明文端口。
  - `127.0.0.1:18098`：HMAC-SHA256 双向认证的桌面协议（聊天、状态、跨机硬件/控制/截屏代理）
  - `127.0.0.1:8097`：Web 控制台与 HTTP 控制 API
  - `127.0.0.1:18096`：Live2D 渲染器 WebSocket 通道（主电脑关机时大脑自动进入 Live2D 休眠，不产生无效音频与错误日志）
- **客户端（主力电脑）**：通过 SSH 端口转发加密接入大脑；客户端离线或主电脑关机后，大脑与 QQ 机器人继续 24 小时运行。

---

## 第一步：在大脑主机上初始化

1. 安装精简大脑依赖（无需安装 PySide6）：
   ```bash
   python -m venv .venv
   .venv\Scripts\python.exe -m pip install -r requirements-brain.txt
   ```
2. 复制模板并填写模型 API Key：
   ```bash
   copy deploy\split\brain.env.example .env
   ```
3. 生成唯一配对密钥（默认位于 `data/desktop.key`，切勿公开或提交到 Git）：
   ```bash
   .venv\Scripts\python.exe boot.py --init-desktop-key
   ```
4. 启动独立大脑：
   - **EXE 方式（推荐）**：从 [GitHub Releases (v2.0.0)](https://github.com/OKALLRIGHT1/Ren-bot/releases/latest) 下载 `Live2D-Suzu-Brain.exe` 放入根目录并双击（或 `Live2D-Suzu.exe --mode brain`）
   - **命令行方式**：
     ```powershell
     .\deploy\split\split.ps1 -Mode Brain -Python .venv\Scripts\python.exe
     ```

---

## 第二步：在主力电脑上配对客户端

1. 安装轻量客户端依赖（无需安装 ChromaDB / Playwright）：
   ```bash
   python -m venv .venv
   .venv\Scripts\python.exe -m pip install -r requirements-client.txt
   ```
2. 将大脑生成的 `desktop.key` 通过安全通道（如 `scp`）复制到主力电脑的 `data/desktop.key`。
3. 配置到大脑主机的 SSH 免密登录（在 `~/.ssh/config` 中配置别名，如 `my-brain-host`）。
4. 启动远程桌面客户端：
   - **EXE 方式（推荐）**：从 [GitHub Releases (v2.0.0)](https://github.com/OKALLRIGHT1/Ren-bot/releases/latest) 下载 `Live2D-Suzu-Client.exe`、`Live2D-Suzu-Setup.exe` 与 `live2d-enhanced.exe`，先运行 `Live2D-Suzu-Setup.exe` 填好 SSH 别名，之后直接双击 `Live2D-Suzu-Client.exe`
   - **命令行方式**：
     ```powershell
     .\deploy\split\split.ps1 -Mode Client -Target my-brain-host -WithLive2D -Python .venv\Scripts\python.exe
     ```

---

## 跨机功能一览

- **默认电脑切换（硬件数据 / 音量亮度锁屏 / 主动截屏共用）**：
  - 在客户端托盘右键或窗口 `...` 菜单 -> **「🖥️ 默认设备与快捷调用」** 中，可随时切换 `自动（主电脑在线优先，离线切小主机）` / `仅主电脑` / `仅小主机`，并一键查看硬件状态或截屏分析。
  - 在 Web 控制台「感知与规则」页顶部也可同步切换。
- **一键重启**：
  - 托盘菜单支持 **`🔄 重启客户端`**（不断开 SSH 隧道与 Live2D 桌宠）和 **`🧠 重启远程大脑`**（约 5–10 秒自动重连）。
