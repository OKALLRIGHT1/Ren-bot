"""Multiline chat input: Enter sends, Shift+Enter inserts a newline."""

from __future__ import annotations

from typing import List

from PySide6 import QtCore, QtGui, QtWidgets


class ChatInput(QtWidgets.QPlainTextEdit):
    sendRequested = QtCore.Signal()
    firstShown = QtCore.Signal()
    preferredHeightChanged = QtCore.Signal(int)

    def __init__(self, parent=None, *, history_limit: int = 50):
        super().__init__(parent)
        self.setObjectName("chatInput")
        self._shown_once = False
        self.setTabChangesFocus(True)
        self.setUndoRedoEnabled(True)
        self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(3)
        self.setMinimumSize(48, 32)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Ignored)
        self.preferred_height = 32
        self._composing = False
        self._measure = QtCore.QTimer(self, singleShot=True, interval=0)
        self._measure.timeout.connect(self._adapt_height)
        self._history: List[str] = []
        self._history_index = -1
        self._draft = ""
        self._history_limit = max(8, int(history_limit))
        self.textChanged.connect(self._measure.start)

    def showEvent(self, event: QtGui.QShowEvent):
        super().showEvent(event)
        self._measure.start()
        if not self._shown_once:
            self._shown_once = True
            self.firstShown.emit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self._measure.start()

    def inputMethodEvent(self, event):
        self._composing = bool(event.preeditString())
        super().inputMethodEvent(event)

    def keyPressEvent(self, event: QtGui.QKeyEvent):
        key = event.key()
        if self._composing and key in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter,
                                       QtCore.Qt.Key.Key_Up, QtCore.Qt.Key.Key_Down):
            # Return and arrows belong to the input method while a candidate is pending.
            event.accept()
            return
        mods = event.modifiers()
        if key in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter):
            if mods & QtCore.Qt.KeyboardModifier.ShiftModifier:
                super().keyPressEvent(event)
                return
            self.sendRequested.emit()
            return
        if key in (QtCore.Qt.Key.Key_Up, QtCore.Qt.Key.Key_Down) and not mods and not self.textCursor().hasSelection():
            single_line = self.document().size().height() <= 1
            if key == QtCore.Qt.Key.Key_Up and (single_line or self.textCursor().atStart()):
                self._history_step(-1)
                return
            if key == QtCore.Qt.Key.Key_Down and (single_line or self.textCursor().atEnd()):
                self._history_step(1)
                return
        super().keyPressEvent(event)

    def take_text(self) -> str:
        text = self.toPlainText().strip()
        if text:
            self.remember(text)
        self.clear()
        self._history_index = -1
        self._draft = ""
        self._adapt_height()
        return text

    def remember(self, text: str) -> None:
        value = str(text or "").strip()
        if not value:
            return
        if self._history and self._history[-1] == value:
            return
        self._history.append(value)
        if len(self._history) > self._history_limit:
            self._history = self._history[-self._history_limit :]

    def _history_step(self, delta: int) -> None:
        if not self._history or (self._history_index < 0 and delta > 0):
            return
        if self._history_index < 0:
            self._draft = self.toPlainText()
            self._history_index = len(self._history)
        self._history_index = max(0, self._history_index + delta)
        if self._history_index >= len(self._history):
            self._history_index = -1
            self.setPlainText(self._draft)
        else:
            self.setPlainText(self._history[self._history_index])
        self.moveCursor(QtGui.QTextCursor.MoveOperation.End)

    def _adapt_height(self) -> None:
        # QPlainTextDocumentLayout reports visual lines, not pixels.
        lines = min(6, max(1, int(self.document().size().height())))
        height = 32 + (lines - 1) * self.fontMetrics().lineSpacing()
        if height != self.preferred_height:
            self.preferred_height = height
            self.preferredHeightChanged.emit(height)


class _Divider(QtWidgets.QSplitterHandle):
    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        color = self.palette().color(QtGui.QPalette.ColorRole.Text)
        color.setAlpha(155 if self.underMouse() else 85)
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawRoundedRect((self.width() - 38) // 2, (self.height() - 3) // 2, 38, 3, 1.5, 1.5)

    def mouseDoubleClickEvent(self, event):
        self.splitter().reset_input_size()
        event.accept()


class ComposerSplit(QtWidgets.QSplitter):
    """Automatic draft growth until the user chooses a split ratio."""

    def __init__(self, window, history, editor, shell):
        super().__init__(QtCore.Qt.Orientation.Vertical)
        self.hud = window
        self.editor = editor
        self.setChildrenCollapsible(False)
        self.setHandleWidth(10)
        history.setMinimumHeight(72)
        history.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Ignored)
        shell.setMinimumHeight(38)
        self.addWidget(history)
        self.addWidget(shell)
        self.handle(1).setToolTip("拖动调整输入区，双击恢复自动高度")
        self._ratio = self.hud.prefs.value("input_ratio", 0.0, type=float)
        self._refresh = QtCore.QTimer(self, singleShot=True, interval=0)
        self._refresh.timeout.connect(self.fit)
        self.splitterMoved.connect(self._remember)
        editor.preferredHeightChanged.connect(self.request_fit)

    def createHandle(self):
        return _Divider(self.orientation(), self)

    def request_fit(self):
        self._refresh.start()

    def showEvent(self, event):
        super().showEvent(event)
        self.request_fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.hud.is_expanded:
            self.request_fit()

    def _remember(self, *_):
        sizes = self.sizes()
        if sum(sizes) and self.hud.is_expanded:
            self._ratio = sizes[1] / sum(sizes)
            self.hud.prefs.setValue("input_ratio", self._ratio)

    def reset_input_size(self):
        self._ratio = 0.0
        self.hud.prefs.remove("input_ratio")
        self.fit()

    def fit(self):
        if not self.isVisible():
            return
        if not self.hud.is_expanded:
            self.hud.fit_compact_input(self.editor.preferred_height)
            return
        available = self.height() - self.handleWidth()
        desired = round(available * self._ratio) if self._ratio else self.editor.preferred_height + 6
        target = max(38, min(desired, available - self.widget(0).minimumHeight()))
        if self.sizes()[1] != target:
            self.setSizes([max(0, available - target), target])
