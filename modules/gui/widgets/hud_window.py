"""Local Qt panel geometry. All coordinates are Qt logical pixels."""
from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from modules.gui.window_geom import clamp_pos, panel_pos_from_ball
from modules.paths import data_path

Edge = QtCore.Qt.Edge
Cursor = QtCore.Qt.CursorShape
BALL, COMPACT, EXPANDED = "ball", "compact", "expanded"
MIN_WIDTH, COMPACT_HEIGHT, FULL_MIN_HEIGHT = 360, 156, 280


def _bounds(area):
    # window_geom uses exclusive right/bottom coordinates.
    return area.left(), area.top(), area.right() + 1, area.bottom() + 1


def visible_rect(rect: QtCore.QRect, area: QtCore.QRect) -> QtCore.QRect:
    size = rect.size().boundedTo(area.size())
    x, y = clamp_pos(rect.x(), rect.y(), size.width(), size.height(), _bounds(area))
    return QtCore.QRect(QtCore.QPoint(x, y), size)


def anchored_rect(anchor: QtCore.QRect, size: QtCore.QSize, area: QtCore.QRect) -> QtCore.QRect:
    size = size.boundedTo(area.size())
    x, y = panel_pos_from_ball(anchor.getRect(), (size.width(), size.height()), _bounds(area))
    rect = QtCore.QRect(QtCore.QPoint(x, y), size)
    if anchor.center().y() >= area.center().y():
        rect.moveBottom(min(area.bottom(), max(area.top() + size.height() - 1, anchor.bottom())))
    return rect


def resized_rect(start, delta, edges, minimum):
    rect = QtCore.QRect(start)
    if edges & Edge.LeftEdge:
        rect.setLeft(min(rect.left() + delta.x(), rect.right() - minimum.width() + 1))
    if edges & Edge.RightEdge:
        rect.setWidth(max(minimum.width(), rect.width() + delta.x()))
    if edges & Edge.TopEdge:
        rect.setTop(min(rect.top() + delta.y(), rect.bottom() - minimum.height() + 1))
    if edges & Edge.BottomEdge:
        rect.setHeight(max(minimum.height(), rect.height() + delta.y()))
    return rect


class _ResizeEdge(QtWidgets.QWidget):
    """Use native resizing where supported, with a fallback for other Qt platforms."""

    def __init__(self, window, edges, cursor):
        super().__init__(window)
        self.edges = edges
        self._start = None
        self.setCursor(cursor)
        self.hide()

    def paintEvent(self, event):
        # Fully transparent pixels in a Windows layered window pass clicks through.
        painter = QtGui.QPainter(self)
        painter.fillRect(self.rect(), QtGui.QColor(0, 0, 0, 1))

    def mousePressEvent(self, event):
        if event.button() != QtCore.Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        window = self.window()
        handle = window.windowHandle()
        if not handle or not handle.startSystemResize(self.edges):
            self._start = (event.globalPosition().toPoint(), window.geometry())
        event.accept()

    def mouseMoveEvent(self, event):
        if self._start and event.buttons() & QtCore.Qt.MouseButton.LeftButton:
            origin, start = self._start
            window = self.window()
            window.setGeometry(resized_rect(
                start, event.globalPosition().toPoint() - origin, self.edges, window.minimumSize()
            ))
            event.accept()

    def mouseReleaseEvent(self, event):
        self._start = None
        self.window().settle()
        event.accept()


class HudWindow(QtWidgets.QWidget):
    panelResized = QtCore.Signal(int)

    def __init__(self, settings_path=None):
        super().__init__()
        self.prefs = QtCore.QSettings(settings_path or data_path("qt_hud.ini"), QtCore.QSettings.Format.IniFormat)
        self.mode = ""
        self._compact_base = COMPACT_HEIGHT
        self._auto_height = 0
        self._switching = False
        self._settle = QtCore.QTimer(self, singleShot=True, interval=280)
        self._settle.timeout.connect(self.settle)
        left, right, top, bottom = Edge.LeftEdge, Edge.RightEdge, Edge.TopEdge, Edge.BottomEdge
        self.grips = [
            _ResizeEdge(self, left, Cursor.SizeHorCursor), _ResizeEdge(self, right, Cursor.SizeHorCursor),
            _ResizeEdge(self, top, Cursor.SizeVerCursor), _ResizeEdge(self, bottom, Cursor.SizeVerCursor),
            _ResizeEdge(self, left | top, Cursor.SizeFDiagCursor),
            _ResizeEdge(self, right | top, Cursor.SizeBDiagCursor),
            _ResizeEdge(self, left | bottom, Cursor.SizeBDiagCursor),
            _ResizeEdge(self, right | bottom, Cursor.SizeFDiagCursor),
        ]
        app = QtGui.QGuiApplication.instance()
        for screen in app.screens():
            self._watch_screen(screen)
        app.screenAdded.connect(self._watch_screen)
        app.screenRemoved.connect(self._schedule_settle)

    @property
    def is_expanded(self):
        return self.mode == EXPANDED

    def _watch_screen(self, screen):
        screen.availableGeometryChanged.connect(self._schedule_settle)
        screen.logicalDotsPerInchChanged.connect(self._schedule_settle)

    def _screen(self, name=""):
        screens = QtGui.QGuiApplication.screens()
        for screen in screens:
            if name and screen.name() == name:
                return screen
        if name or not self.mode:
            return QtGui.QGuiApplication.primaryScreen()
        rect = self.geometry()

        def overlap(screen):
            common = rect.intersected(screen.geometry())
            return common.width() * common.height()

        return max(screens, key=overlap)

    def _layout_grips(self):
        w, h, b, c = self.width(), self.height(), 7, 14
        for grip, rect in zip(self.grips, (
            (0, c, b, h-2*c), (w-b, c, b, h-2*c),
            (c, 0, w-2*c, b), (c, h-b, w-2*c, b),
            (0, 0, c, c), (w-c, 0, c, c), (0, h-c, c, c), (w-c, h-c, c, c),
        )):
            grip.setGeometry(*rect)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.mode in (COMPACT, EXPANDED):
            self._layout_grips()
            if event.oldSize().width() != self.width():
                self.panelResized.emit(self.width())
            self._schedule_settle()

    def moveEvent(self, event):
        super().moveEvent(event)
        # DraggableBall already notifies us at release. Keep its move path free of timers.
        if self.mode != BALL:
            self._schedule_settle()

    def _on_ball_drag_finished(self):
        self.settle()

    def hideEvent(self, event):
        self.remember()
        self.prefs.sync()
        super().hideEvent(event)

    def _schedule_settle(self):
        if self.mode and not self._switching:
            self._settle.start()

    def settle(self):
        if not self.mode or self._switching or self.isMinimized():
            return
        if QtGui.QGuiApplication.mouseButtons() & QtCore.Qt.MouseButton.LeftButton:
            self._settle.start()
            return
        rect = visible_rect(self.geometry(), self._screen().availableGeometry())
        if rect != self.geometry():
            self.setGeometry(rect)
        self.remember()

    def remember(self):
        if not self.mode or self.isMinimized() or self._switching:
            return
        self._settle.stop()
        screen = self._screen()
        rect = self.geometry().translated(-screen.availableGeometry().topLeft())
        if self.mode == COMPACT:
            # Automatic draft growth should never overwrite the user's preferred height.
            if rect.height() != self._auto_height:
                self._compact_base = rect.height()
            rect.setHeight(self._compact_base)
        self.prefs.setValue(self.mode + "/rect", rect)
        self.prefs.setValue(self.mode + "/screen", screen.name())

    def switch(self, mode, *, ball_size=70):
        if mode == self.mode:
            return
        self.remember()
        self._switching = True
        anchor = self.geometry()
        restore = mode == BALL or self.prefs.value("independent_position", False, type=bool)
        name = self.prefs.value(mode + "/screen", "") if restore else ""
        area = self._screen(name).availableGeometry()
        saved = self.prefs.value(mode + "/rect")
        self.mode = mode
        self._auto_height = 0
        if mode == BALL:
            self.setFixedSize(ball_size, ball_size)
            size = self.size()
        else:
            self.setMaximumSize(16777215, 16777215)
            minimum = FULL_MIN_HEIGHT if self.is_expanded else COMPACT_HEIGHT
            self.setMinimumSize(MIN_WIDTH, minimum)
            size = QtCore.QSize(anchor.width() if self.is_expanded else 604,
                                360 if self.is_expanded else COMPACT_HEIGHT)
            if isinstance(saved, QtCore.QRect) and saved.isValid():
                size = saved.size().expandedTo(self.minimumSize())
        if restore and isinstance(saved, QtCore.QRect) and saved.isValid():
            rect = visible_rect(QtCore.QRect(area.topLeft() + saved.topLeft(), size), area)
        elif mode == BALL:
            rect = QtCore.QRect(QtCore.QPoint(), size)
            rect.moveCenter(area.center())
        else:
            rect = anchored_rect(anchor, size, area)
        self.setGeometry(rect)
        if mode == COMPACT:
            self._compact_base = rect.height()
        if mode != BALL:
            self._layout_grips()
        for grip in self.grips:
            grip.setVisible(mode != BALL)
            if mode != BALL:
                grip.raise_()
        self._switching = False

    def fit_compact_input(self, preferred):
        if self.mode != COMPACT or self._switching:
            return
        if self.height() != self._auto_height:
            self._compact_base = self.height()
        height = max(self._compact_base, COMPACT_HEIGHT + preferred - 32)
        if height != self.height():
            target = anchored_rect(self.geometry(), QtCore.QSize(self.width(), height),
                                   self._screen().availableGeometry())
            self._auto_height = target.height()
            self.setGeometry(target)
