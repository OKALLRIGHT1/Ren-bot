"""Lightweight PySide6 Launcher & Remote Token Manager for the WebUI Console.

Heavy analytics tables, charts, plugin controls, and multi-theme UI live in webui/
so PySide6 stays clean and single-source.
"""

from __future__ import annotations

import webbrowser
from typing import Callable, Optional, Sequence

from PySide6 import QtWidgets

from core.llm.usage_store import TokenUsageStore, get_token_usage_store
from services.gui_api.monitor_service import MonitorService


class TokenUsageSettingsPage(QtWidgets.QWidget):
    """Developer launcher page for the React WebUI Console & Remote Access Token."""

    def __init__(
        self,
        parent=None,
        *,
        store: Optional[TokenUsageStore] = None,
        configured_models_getter: Optional[Callable[[], Sequence[str]]] = None,
    ) -> None:
        super().__init__(parent)
        self.store = store or get_token_usage_store()
        self.monitor_service = MonitorService(
            store=self.store,
            configured_models_getter=configured_models_getter,
        )
        self._build_ui()
        self.refresh_all()

    def _webui_url(self) -> str:
        try:
            from config import GUI_HTTP_PORT
            from modules.runtime_settings import load_runtime_settings

            rt = load_runtime_settings()
            port = int(rt.get("gui_http_port") or GUI_HTTP_PORT or 8097)
        except Exception:
            port = 8097
        return f"http://127.0.0.1:{port}/webui/"

    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 16)
        layout.setSpacing(14)

        # 1. Primary Launch Card
        launch_card = QtWidgets.QGroupBox("Web 监控与总控台（已随主程序自动启动）")
        l_layout = QtWidgets.QVBoxLayout(launch_card)
        l_layout.setSpacing(10)

        desc = QtWidgets.QLabel(
            "Token 消耗大屏、KV Prefix Cache 命中率、请求健康热力图、插件管理、模型与 5 槽位路由、"
            "主动心跳配置与多套皮肤主题均已统一收口至 Web 控制台，无需再在桌面端维护重复表格。"
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("color:#6B7280;")
        l_layout.addWidget(desc)

        self.lbl_summary_strip = QtWidgets.QLabel("正在读取今日概览...")
        self.lbl_summary_strip.setStyleSheet("font-weight:600; font-size:13px;")
        l_layout.addWidget(self.lbl_summary_strip)

        btn_row = QtWidgets.QHBoxLayout()
        self.btn_open_webui = QtWidgets.QPushButton("🌐 在浏览器打开 Web 控制台")
        self.btn_open_webui.setObjectName("primaryBtn")
        self.btn_open_webui.setMinimumHeight(36)
        self.btn_open_webui.clicked.connect(self._open_webui)

        self.btn_copy_url = QtWidgets.QPushButton("复制本地地址")
        self.btn_copy_url.setMinimumHeight(36)
        self.btn_copy_url.clicked.connect(self._copy_url)

        self.btn_refresh = QtWidgets.QPushButton("刷新概览")
        self.btn_refresh.setMinimumHeight(36)
        self.btn_refresh.clicked.connect(self.refresh_all)

        btn_row.addWidget(self.btn_open_webui)
        btn_row.addWidget(self.btn_copy_url)
        btn_row.addWidget(self.btn_refresh)
        btn_row.addStretch(1)
        l_layout.addLayout(btn_row)
        layout.addWidget(launch_card)

        # 2. Remote Access & Token Security Card
        sec_card = QtWidgets.QGroupBox("内网穿透 / 公网远程访问安全")
        s_layout = QtWidgets.QVBoxLayout(sec_card)
        s_layout.setSpacing(10)

        sec_hint = QtWidgets.QLabel(
            "• 本地访问（127.0.0.1 / localhost）自动免密进入。\n"
            "• 通过 frp / Cloudflare Tunnel / 局域网 / 公网域名访问时，必须使用下方访问令牌登录。"
        )
        sec_hint.setWordWrap(True)
        sec_hint.setStyleSheet("color:#6B7280;")
        s_layout.addWidget(sec_hint)

        tok_row = QtWidgets.QHBoxLayout()
        tok_row.addWidget(QtWidgets.QLabel("远程登录令牌："))
        self.edit_token = QtWidgets.QLineEdit()
        self.edit_token.setReadOnly(True)
        self.btn_copy_token = QtWidgets.QPushButton("复制令牌")
        self.btn_copy_token.clicked.connect(self._copy_token)
        self.btn_regen_token = QtWidgets.QPushButton("重新生成")
        self.btn_regen_token.clicked.connect(self._regen_token)
        tok_row.addWidget(self.edit_token, 1)
        tok_row.addWidget(self.btn_copy_token)
        tok_row.addWidget(self.btn_regen_token)
        s_layout.addLayout(tok_row)

        self.chk_listen_all = QtWidgets.QCheckBox(
            "允许局域网 / 公网直连监听 0.0.0.0（需重启生效；若使用本机 frp / Cloudflare Tunnel 建议保持关闭）"
        )
        self.chk_listen_all.toggled.connect(self._on_listen_toggled)
        s_layout.addWidget(self.chk_listen_all)

        layout.addWidget(sec_card)

        self.lbl_status = QtWidgets.QLabel("")
        self.lbl_status.setStyleSheet("color:#6B7280;")
        self.lbl_status.setWordWrap(True)
        layout.addWidget(self.lbl_status)
        layout.addStretch(1)

    def refresh_all(self) -> None:
        summary = self.store.query_summary(days=1)
        t = summary["totals"]
        self.lbl_summary_strip.setText(
            f"今日脉冲：{t['calls']:,} 次调用 · 总计 {t['total_tokens']:,} Token · "
            f"KV Cache 命中率 {t['cache_hit_rate']*100:.1f}% · 地址 {self._webui_url()}"
        )
        info = self.monitor_service.get_remote_access_config()
        self.edit_token.setText(str(info.get("token") or ""))
        self.chk_listen_all.blockSignals(True)
        self.chk_listen_all.setChecked(bool(info.get("remote_enabled")))
        self.chk_listen_all.blockSignals(False)

    def _open_webui(self) -> None:
        url = self._webui_url()
        webbrowser.open(url)
        self.lbl_status.setText(f"🌐 已在浏览器打开：{url}")

    def _copy_url(self) -> None:
        url = self._webui_url()
        QtWidgets.QApplication.clipboard().setText(url)
        self.lbl_status.setText(f"✅ 已复制本地控制台地址：{url}")

    def _copy_token(self) -> None:
        QtWidgets.QApplication.clipboard().setText(self.edit_token.text())
        self.lbl_status.setText("✅ 已复制远程访问令牌。")

    def _regen_token(self) -> None:
        updated = self.monitor_service.save_remote_access_config({"regenerate_token": True})
        self.edit_token.setText(str(updated.get("token") or ""))
        self.lbl_status.setText("🔑 已重置远程访问令牌，所有旧远程登录会话已即时失效。")

    def _on_listen_toggled(self, checked: bool) -> None:
        self.monitor_service.save_remote_access_config({"remote_enabled": bool(checked)})
        mode = "0.0.0.0（重启后允许局域网/公网直连）" if checked else "127.0.0.1（仅本机及本机隧道）"
        self.lbl_status.setText(f"✅ 已保存监听模式：{mode}")
