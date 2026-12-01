"""GUI Settings Page for Autonomous Heartbeat, Away-to-QQ Fallback, and Sleep-Time Memory."""

from __future__ import annotations

import asyncio
from PySide6 import QtCore, QtWidgets

from services.companion_mind import (
    CompanionSettings,
    load_companion_settings,
    save_companion_settings,
)


class HeartbeatSettingsPage(QtWidgets.QWidget):
    def __init__(self, parent=None, main_app=None):
        super().__init__(parent)
        self.main_app = main_app
        self._build_ui()
        self.load_state()

    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 20)
        layout.setSpacing(14)

        # 1. Master Switch & Channel Routing Group
        channel_group = QtWidgets.QGroupBox("主动陪伴与投递渠道")
        ch_form = QtWidgets.QFormLayout(channel_group)
        ch_form.setSpacing(10)

        self.chk_enabled = QtWidgets.QCheckBox("开启主动陪伴心跳（允许她在有挂念或合适时机主动找你搭话）")
        ch_form.addRow(self.chk_enabled)

        self.chk_desktop = QtWidgets.QCheckBox("你在电脑前时，通过桌面气泡 / 语音主动搭话")
        ch_form.addRow(self.chk_desktop)

        self.chk_qq_fallback = QtWidgets.QCheckBox("你离开电脑时，自动转发到 Master QQ 私聊")
        ch_form.addRow(self.chk_qq_fallback)

        self.spin_away_min = QtWidgets.QSpinBox()
        self.spin_away_min.setRange(3, 180)
        self.spin_away_min.setSuffix(" 分钟")
        ch_form.addRow("判定离开桌面的无操作时长：", self.spin_away_min)

        self.edit_owner_qq = QtWidgets.QLineEdit()
        self.edit_owner_qq.setPlaceholderText("留空则自动使用 QQ 设置中的首个 Master QQ 号")
        ch_form.addRow("接收主动消息的 Master QQ 号：", self.edit_owner_qq)

        layout.addWidget(channel_group)

        # 2. Frequency, Budget & Quiet Hours Group
        budget_group = QtWidgets.QGroupBox("频率控制与夜间免打扰")
        bg_form = QtWidgets.QFormLayout(budget_group)
        bg_form.setSpacing(10)

        self.spin_interval_min = QtWidgets.QSpinBox()
        self.spin_interval_min.setRange(5, 180)
        self.spin_interval_min.setSuffix(" 分钟")
        bg_form.addRow("后台心跳评估间隔：", self.spin_interval_min)

        self.spin_daily_cap = QtWidgets.QSpinBox()
        self.spin_daily_cap.setRange(1, 15)
        self.spin_daily_cap.setSuffix(" 次/天")
        bg_form.addRow("每日最多主动搭话上限：", self.spin_daily_cap)

        self.spin_cooldown_min = QtWidgets.QSpinBox()
        self.spin_cooldown_min.setRange(15, 720)
        self.spin_cooldown_min.setSuffix(" 分钟")
        bg_form.addRow("两次主动搭话最短间隔：", self.spin_cooldown_min)

        self.chk_quiet_hours = QtWidgets.QCheckBox("开启夜间免打扰时段（免打扰期间绝不主动发消息）")
        bg_form.addRow(self.chk_quiet_hours)

        quiet_row = QtWidgets.QHBoxLayout()
        self.spin_quiet_start = QtWidgets.QSpinBox()
        self.spin_quiet_start.setRange(0, 23)
        self.spin_quiet_start.setSuffix(":00")
        self.spin_quiet_end = QtWidgets.QSpinBox()
        self.spin_quiet_end.setRange(0, 23)
        self.spin_quiet_end.setSuffix(":00")
        quiet_row.addWidget(self.spin_quiet_start)
        quiet_row.addWidget(QtWidgets.QLabel("至"))
        quiet_row.addWidget(self.spin_quiet_end)
        quiet_row.addStretch(1)
        bg_form.addRow("免打扰时间段：", quiet_row)

        layout.addWidget(budget_group)

        # 3. Sleep-Time Smart Memory Consolidation Group
        mem_group = QtWidgets.QGroupBox("智能记忆后台反刍（Sleep-Time）")
        mem_layout = QtWidgets.QVBoxLayout(mem_group)
        self.chk_sleep_consolidate = QtWidgets.QCheckBox(
            "空闲时自动整理核心记忆、归档过期状态并提炼挂念清单（零聊天延迟开销）"
        )
        mem_layout.addWidget(self.chk_sleep_consolidate)
        layout.addWidget(mem_group)

        # 4. Actions & Status Feedback
        btn_row = QtWidgets.QHBoxLayout()
        self.btn_save = QtWidgets.QPushButton("保存设置")
        self.btn_save.setObjectName("primaryBtn")
        self.btn_save.clicked.connect(self.save_state)

        self.btn_test = QtWidgets.QPushButton("立即评估一次心跳")
        self.btn_test.clicked.connect(self._trigger_test_heartbeat)

        self.lbl_status = QtWidgets.QLabel("")
        self.lbl_status.setWordWrap(True)

        btn_row.addWidget(self.btn_save)
        btn_row.addWidget(self.btn_test)
        btn_row.addStretch(1)
        layout.addLayout(btn_row)
        layout.addWidget(self.lbl_status)
        layout.addStretch(1)

        self.chk_enabled.toggled.connect(self._sync_enabled_widgets)
        self.chk_qq_fallback.toggled.connect(self._sync_enabled_widgets)
        self.chk_quiet_hours.toggled.connect(self._sync_enabled_widgets)

    def _sync_enabled_widgets(self) -> None:
        master = self.chk_enabled.isChecked()
        self.chk_desktop.setEnabled(master)
        self.chk_qq_fallback.setEnabled(master)
        self.spin_away_min.setEnabled(master and self.chk_qq_fallback.isChecked())
        self.edit_owner_qq.setEnabled(master and self.chk_qq_fallback.isChecked())
        self.spin_interval_min.setEnabled(master)
        self.spin_daily_cap.setEnabled(master)
        self.spin_cooldown_min.setEnabled(master)
        self.chk_quiet_hours.setEnabled(master)
        quiet_on = master and self.chk_quiet_hours.isChecked()
        self.spin_quiet_start.setEnabled(quiet_on)
        self.spin_quiet_end.setEnabled(quiet_on)

    def load_state(self) -> CompanionSettings:
        cfg = load_companion_settings()
        self.chk_enabled.setChecked(cfg.heartbeat_enabled)
        self.chk_desktop.setChecked(cfg.heartbeat_desktop_enabled)
        self.chk_qq_fallback.setChecked(cfg.heartbeat_qq_fallback_enabled)
        self.spin_away_min.setValue(cfg.heartbeat_away_minutes)
        self.edit_owner_qq.setText(cfg.heartbeat_qq_owner_id)
        self.spin_interval_min.setValue(cfg.heartbeat_interval_minutes)
        self.spin_daily_cap.setValue(cfg.heartbeat_daily_cap)
        self.spin_cooldown_min.setValue(cfg.heartbeat_min_cooldown_minutes)
        self.chk_quiet_hours.setChecked(cfg.heartbeat_quiet_hours_enabled)
        self.spin_quiet_start.setValue(cfg.heartbeat_quiet_start_hour)
        self.spin_quiet_end.setValue(cfg.heartbeat_quiet_end_hour)
        self.chk_sleep_consolidate.setChecked(cfg.sleep_time_consolidation_enabled)
        self._sync_enabled_widgets()
        return cfg

    def collect_patch(self) -> dict:
        return {
            "heartbeat_enabled": bool(self.chk_enabled.isChecked()),
            "heartbeat_desktop_enabled": bool(self.chk_desktop.isChecked()),
            "heartbeat_qq_fallback_enabled": bool(self.chk_qq_fallback.isChecked()),
            "heartbeat_away_minutes": int(self.spin_away_min.value()),
            "heartbeat_qq_owner_id": str(self.edit_owner_qq.text() or "").strip(),
            "heartbeat_interval_minutes": int(self.spin_interval_min.value()),
            "heartbeat_daily_cap": int(self.spin_daily_cap.value()),
            "heartbeat_min_cooldown_minutes": int(self.spin_cooldown_min.value()),
            "heartbeat_quiet_hours_enabled": bool(self.chk_quiet_hours.isChecked()),
            "heartbeat_quiet_start_hour": int(self.spin_quiet_start.value()),
            "heartbeat_quiet_end_hour": int(self.spin_quiet_end.value()),
            "sleep_time_consolidation_enabled": bool(self.chk_sleep_consolidate.isChecked()),
        }

    def save_state(self) -> CompanionSettings:
        cfg = save_companion_settings(self.collect_patch())
        self.lbl_status.setText("✅ 已保存主动陪伴与心跳设置（立即生效，无需重启）。")
        return cfg

    def _trigger_test_heartbeat(self) -> None:
        self.save_state()
        backend = getattr(self.main_app, "app", self.main_app)
        chat_svc = getattr(backend, "chat_service", None) if backend is not None else None
        engine = getattr(chat_svc, "heartbeat_engine", None) if chat_svc is not None else None
        loop = getattr(backend, "loop", None) if backend is not None else None
        if engine is None or loop is None:
            self.lbl_status.setText("ℹ️ 设置已保存；主程序运行中连接后可触发实时心跳评估。")
            return
        try:
            asyncio.run_coroutine_threadsafe(
                engine.evaluate_and_maybe_speak(force=True), loop
            )
            self.lbl_status.setText("✨ 已提交一次实时心跳评估任务。")
        except Exception as exc:
            self.lbl_status.setText(f"⚠️ 触发评估失败：{exc}")
