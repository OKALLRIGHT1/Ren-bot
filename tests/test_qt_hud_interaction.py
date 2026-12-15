"""Exercise the actual frameless Qt panel with an isolated, offscreen QApplication."""
from unittest.mock import Mock

import pytest
from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtTest import QTest

from modules.gui.widgets import hud_window
from modules.gui.widgets.chat_input import ChatInput
from modules.gui.widgets.chat_transcript import ChatTranscript
from modules.gui.widgets.hud_window import (
    BALL, COMPACT, EXPANDED, HudWindow, Edge, anchored_rect, resized_rect, visible_rect,
)


def pump():
    for _ in range(8):
        QtWidgets.QApplication.processEvents()


@pytest.fixture
def ui(tmp_path, monkeypatch):
    from modules.gui.app import QtChatTrayApp
    from modules.gui.config import QtGuiConfig

    monkeypatch.setattr(hud_window, "data_path", lambda name: str(tmp_path / name))
    monkeypatch.setattr(QtChatTrayApp, "_maybe_hint_setup", lambda self: None)
    monkeypatch.setattr(QtChatTrayApp, "_build_tray", lambda self: Mock())
    gui = QtChatTrayApp(Mock(), cfg=QtGuiConfig(start_minimized_to_tray=False))
    pump()
    yield gui
    gui._work_session_timer.stop()
    gui._runtime_health_timer.stop()
    gui._win.close()
    gui._win.deleteLater()
    gui.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def test_negative_monitor_and_removed_monitor():
    left = QtCore.QRect(-1440, -90, 1440, 860)
    rect = anchored_rect(QtCore.QRect(-82, 685, 70, 70), QtCore.QSize(604, 360), left)
    assert rect.bottomRight() == QtCore.QPoint(-13, 754)
    assert left.contains(rect)
    primary = QtCore.QRect(0, 0, 1366, 728)
    assert primary.contains(visible_rect(rect, primary))
    assert visible_rect(QtCore.QRect(-900, 250, 1800, 1100), primary) == primary


def test_all_edges_and_corners_keep_opposite_edge_fixed(ui):
    win = ui._win
    assert win.mode == BALL and all(grip.isHidden() for grip in win.grips)
    ui._switch_to_panel()
    pump()
    assert win.mode == COMPACT
    assert len({grip.edges for grip in win.grips}) == 8
    pixmap = win.grab()
    image = pixmap.toImage()
    for point in (win.rect().topLeft(), win.rect().topRight(), win.rect().bottomLeft(), win.rect().bottomRight()):
        assert image.pixelColor(point * pixmap.devicePixelRatio()).alpha() > 0
    start = QtCore.QRect(100, 100, 480, 320)
    for grip in win.grips:
        assert grip.isVisible() and win.childAt(grip.geometry().center()) is grip
        e = grip.edges
        rect = resized_rect(start, QtCore.QPoint(15, 12), e, win.minimumSize())
        for edge, coord, shift in (
            (Edge.LeftEdge, "left", 15), (Edge.RightEdge, "right", 15),
            (Edge.TopEdge, "top", 12), (Edge.BottomEdge, "bottom", 12),
        ):
            assert getattr(rect, coord)() - getattr(start, coord)() == (shift if e & edge else 0)
    constrained = resized_rect(start, QtCore.QPoint(900, 900),
                               Edge.TopEdge | Edge.LeftEdge, win.minimumSize())
    assert constrained.size() == win.minimumSize()
    assert constrained.bottomRight() == start.bottomRight()


def test_three_geometries_survive_switches_and_restart(ui):
    win = ui._win
    win.move(30, 40)
    ui._switch_to_panel()
    pump()
    assert win.size() == QtCore.QSize(604, 156)
    win.prefs.setValue("independent_position", True)
    win.setGeometry(40, 35, 500, 190)
    pump()
    compact = win.geometry()
    ui._toggle_full()
    win.setGeometry(60, 75, 530, 466)
    pump()
    expanded = win.geometry()
    ui._toggle_full()
    pump()
    assert win.geometry() == compact
    ui._toggle_full()
    pump()
    assert win.geometry() == expanded
    ui._switch_to_ball()
    pump()
    assert win.pos() == QtCore.QPoint(30, 40)
    assert win.minimumSize() == win.maximumSize()
    second = HudWindow(win.prefs.fileName())
    second.switch(BALL)
    assert second.pos() == QtCore.QPoint(30, 40)
    second.switch(COMPACT)
    assert second.geometry() == compact
    second.switch(EXPANDED)
    assert second.geometry() == expanded
    second.deleteLater()


def test_long_draft_split_and_compact_recovery(ui):
    ui._switch_to_panel()
    pump()
    initial = ui._win.height()
    ui._input.setPlainText("多行草稿\n" * 10)
    pump()
    assert ui._win.height() == initial + 5 * ui._input.fontMetrics().lineSpacing()
    assert ui._input.verticalScrollBar().maximum() > 0
    ui._toggle_full()
    ui._win.resize(520, 480)
    pump()
    split = ui._composer
    split.moveSplitter(160, 1)
    pump()
    fixed = split.sizes()[1]
    assert fixed >= 100
    ui._input.clear()
    pump()
    assert abs(split.sizes()[1] - fixed) < 3
    ui._toggle_full()
    pump()
    assert ui._win.height() == initial
    ui._toggle_full()
    pump()
    assert abs(split.sizes()[1] - fixed) < 3
    QTest.mouseDClick(split.handle(1), QtCore.Qt.MouseButton.LeftButton)
    pump()
    assert split.sizes()[1] < 65


def test_failed_send_retains_input_and_stop_never_sends_draft(ui):
    ui._switch_to_panel()
    ui._input.setPlainText("要保留的内容")
    ui.on_send_callback = Mock(side_effect=TypeError("failed dispatch"))
    ui._on_send_clicked()
    ui.on_send_callback.assert_called_once()
    assert ui._input.toPlainText() == "要保留的内容"
    assert not ui._chat_busy
    ui._set_chat_busy(True)
    ui._on_send_or_stop()
    assert ui.on_send_callback.call_count == 1
    assert ui._input.toPlainText() == "要保留的内容"
    ui.on_send_callback = Mock(return_value=None)
    ui._on_send_clicked()
    assert not ui._input.toPlainText()
    assert ui._history.last_user_text() == "要保留的内容"


def test_composing_does_not_submit_or_change_input_history(ui):
    ui._switch_to_panel()
    editor = ui._input
    assert isinstance(editor, ChatInput)
    editor.remember("过去")
    editor.setPlainText("草稿")
    QtWidgets.QApplication.sendEvent(editor, QtGui.QInputMethodEvent("ni", []))
    QTest.keyClick(editor, QtCore.Qt.Key.Key_Up)
    QTest.keyClick(editor, QtCore.Qt.Key.Key_Return)
    ui.on_send_callback.assert_not_called()
    assert editor.toPlainText() == "草稿"
    event = QtGui.QInputMethodEvent()
    event.setCommitString("你")
    QtWidgets.QApplication.sendEvent(editor, event)
    QTest.keyClick(editor, QtCore.Qt.Key.Key_Return, QtCore.Qt.KeyboardModifier.ShiftModifier)
    assert "\n" in editor.toPlainText()
    QTest.keyClick(editor, QtCore.Qt.Key.Key_Return)
    assert ui.on_send_callback.call_count == 1


def test_reading_older_messages_survives_new_messages_and_collapse(ui):
    ui._switch_to_panel()
    ui._toggle_full()
    view = ui._history
    assert isinstance(view, ChatTranscript)
    for index in range(24):
        view.append_message("assistant", f"第 {index} 条，今天的消息")
    pump()
    bar = view.verticalScrollBar()
    assert bar.value() == bar.maximum() > 300
    bar.setValue(90)
    pump()
    view.append_message("assistant", "新消息")
    pump()
    assert bar.value() == 90 and view._jump.isVisible()
    ui._toggle_full()
    pump()
    view.append_message("assistant", "另一条")
    ui._toggle_full()
    pump()
    assert bar.value() == 90 and view._unread == 2
    ui._win.resize(360, 280)
    pump()
    assert view._jump.geometry().right() < 50
    assert "2 条新消息" in view._jump.toolTip()
    view._jump.click()
    pump()
    assert bar.value() == bar.maximum() and view._jump.isHidden()
    view.clear_messages()
    pump()
    assert view.last_user_text() == ""


def test_narrow_layout_keeps_input_and_buttons(ui):
    ui._switch_to_panel()
    ui._win.resize(360, 156)
    pump()
    assert ui._btn_mode.isHidden()
    assert ui._btn_settings.isHidden()
    for widget in (ui._input, ui._btn_more, ui._btn_send, ui._btn_expand):
        assert widget.isVisible()
        assert ui._win.rect().contains(widget.mapTo(ui._win, widget.rect().bottomRight()))
    ui._win.resize(604, 156)
    pump()
    assert ui._btn_mode.isVisible() and ui._btn_settings.isVisible()


def test_ball_drag_keeps_dead_zone_one_to_one_motion_and_click(ui):
    ball, win = ui._ball_btn, ui._win
    win.move(45, 55)
    start = win.pos()
    left = QtCore.Qt.MouseButton.LeftButton
    QTest.mousePress(ball, left)
    origin = ball._drag_start_pos
    for dx, dy in [(3, 2), (4, 2), (52, 39), (43, 24)]:
        delta = QtCore.QPoint(dx, dy)
        point = origin + delta
        event = QtGui.QMouseEvent(
            QtCore.QEvent.Type.MouseMove, QtCore.QPointF(ball.mapFromGlobal(point)),
            QtCore.QPointF(point), QtCore.Qt.MouseButton.NoButton, left,
            QtCore.Qt.KeyboardModifier.NoModifier,
        )
        QtWidgets.QApplication.sendEvent(ball, event)
        assert win.pos() == (start if dx + dy <= 5 else start + delta)
        assert not win._settle.isActive()
    QTest.mouseRelease(ball, left)
    assert win.mode == BALL
    released = win.geometry()
    QTest.mouseClick(ball, left)
    pump()
    assert win.mode == COMPACT and win.pos() == released.topLeft()
    ui._switch_to_ball()
    assert win.geometry() == released


def test_history_recalls_previous_then_restores_draft_without_losing_emoji(ui):
    ui._switch_to_panel()
    editor = ui._input
    editor.remember("上一条")
    editor.remember("新消息")
    editor.insertPlainText("草稿🌙")
    for key, expected in [(QtCore.Qt.Key.Key_Up, "新消息"), (QtCore.Qt.Key.Key_Up, "上一条"),
                          (QtCore.Qt.Key.Key_Down, "新消息"), (QtCore.Qt.Key.Key_Down, "草稿🌙")]:
        QTest.keyClick(editor, key)
        assert editor.toPlainText() == expected
    editor.setPlainText("第一行\n第二行")
    editor.moveCursor(QtGui.QTextCursor.MoveOperation.End)
    QTest.keyClick(editor, QtCore.Qt.Key.Key_Up)
    assert editor.toPlainText() == "第一行\n第二行"
    assert editor.textCursor().blockNumber() == 0


def test_wrapped_draft_survives_ball_and_manual_height(ui):
    ui._switch_to_panel()
    ui._win.resize(360, 176)
    pump()
    editor = ui._input
    draft = "窄窗口自动换行测试" * 45
    editor.setPlainText(draft)
    pump()
    assert editor.preferred_height > 32 and editor.verticalScrollBar().maximum() > 0
    assert ui._win.height() > 176
    ui._switch_to_ball()
    pump()
    ui._switch_to_panel()
    pump()
    assert editor.toPlainText() == draft
    editor.clear()
    pump()
    assert ui._win.size() == QtCore.QSize(360, 176)


def test_send_callbacks_with_and_without_context(ui):
    ui._switch_to_panel()
    calls = []
    ui.on_send_callback = lambda text, ctx: calls.append((text, ctx))
    ui._input.setPlainText("有上下文参数")
    ui._on_send_clicked()
    ui.on_send_callback = lambda text: calls.append(text)
    ui._input.setPlainText("只有文本")
    ui._on_send_clicked()
    assert calls == [("有上下文参数", None), "只有文本"]
    ui.on_send_callback = lambda text: False
    ui._input.setPlainText("没接收")
    ui._on_send_clicked()
    assert ui._input.toPlainText() == "没接收"
    assert ui._history.last_user_text() == "只有文本"


def test_reading_anchor_follows_wrapping_rows(ui):
    ui.ensure_history_visible()
    ui._win.resize(604, 420)
    view = ui._history
    for index in range(15):
        view.append_message("assistant", f"{index} " + "这是一条换行测试。" * 7)
    pump()
    bar = view.verticalScrollBar()
    bar.setValue(bar.maximum() // 2)
    pump()
    row, offset = view._anchor
    ui._win.resize(380, 420)
    pump()
    assert bar.value() == row.y() + offset
    view.append_message("assistant", "新消息")
    pump()
    assert view._unread == 1


def test_manual_resize_during_long_draft_does_not_snap_back(ui):
    ui._switch_to_panel()
    ui._input.setPlainText("长文本\n" * 12)
    pump()
    ui._win.resize(470, 165)
    pump()
    assert ui._win.height() == 165
    assert ui._input.verticalScrollBar().maximum() > 0
    ui._input.clear()
    pump()
    assert ui._win.height() == 165


def test_dragging_resize_handle_in_fallback_mode(ui, monkeypatch):
    ui._switch_to_panel()
    win = ui._win
    win.setGeometry(45, 65, 440, 210)
    pump()
    grip = next(g for g in win.grips if g.edges == Edge.RightEdge | Edge.BottomEdge)
    monkeypatch.setattr(QtGui.QWindow, "startSystemResize", lambda *args: False)
    left = QtCore.Qt.MouseButton.LeftButton
    QTest.mousePress(grip, left)
    target = grip.rect().center() + QtCore.QPoint(72, 53)
    event = QtGui.QMouseEvent(
        QtCore.QEvent.Type.MouseMove, QtCore.QPointF(target), QtCore.QPointF(grip.mapToGlobal(target)),
        QtCore.Qt.MouseButton.NoButton, left, QtCore.Qt.KeyboardModifier.NoModifier,
    )
    QtWidgets.QApplication.sendEvent(grip, event)
    QTest.mouseRelease(grip, left)
    pump()
    assert win.geometry() == QtCore.QRect(45, 65, 512, 263)
