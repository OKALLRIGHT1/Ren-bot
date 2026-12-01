"""Crisp high-DPI QPainter vector icons for Plugin Library & Plugin Editor.

All icons are drawn in a normalized 24x24 Lucide-style coordinate space at 2x
device pixel ratio so they stay razor-sharp across standard and HiDPI displays,
with zero reliance on platform emoji fonts or single-character boxes.
"""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets


def is_dark_palette(palette: dict) -> bool:
    bg = str((palette or {}).get("bg_card") or "#FFFFFF").strip().lstrip("#")
    if len(bg) == 3:
        bg = "".join(ch * 2 for ch in bg)
    if len(bg) == 6:
        try:
            r = int(bg[0:2], 16)
            g = int(bg[2:4], 16)
            b = int(bg[4:6], 16)
            return (0.299 * r + 0.587 * g + 0.114 * b) < 128
        except ValueError:
            return False
    return False


# Soft squircle tile palettes: (light_bg, light_fg, dark_bg, dark_fg)
_TINT_PALETTES: dict[str, tuple[str, str, str, str]] = {
    "indigo": ("#EEF2FF", "#4F46E5", "rgba(129, 140, 248, 0.18)", "#A5B4FC"),
    "blue": ("#EFF6FF", "#2563EB", "rgba(96, 165, 250, 0.18)", "#93C5FD"),
    "sky": ("#E0F2FE", "#0284C7", "rgba(56, 189, 248, 0.18)", "#7DD3FC"),
    "emerald": ("#ECFDF5", "#059669", "rgba(52, 211, 153, 0.16)", "#6EE7B7"),
    "teal": ("#F0FDFA", "#0D9488", "rgba(45, 212, 191, 0.16)", "#5EEAD4"),
    "violet": ("#F5F3FF", "#7C3AED", "rgba(167, 139, 250, 0.18)", "#C4B5FD"),
    "rose": ("#FFF1F2", "#E11D48", "rgba(251, 113, 133, 0.18)", "#FDA4AF"),
    "amber": ("#FEF3C7", "#D97706", "rgba(251, 191, 36, 0.18)", "#FCD34D"),
    "orange": ("#FFF7ED", "#EA580C", "rgba(251, 146, 60, 0.18)", "#FDBA74"),
    "slate": ("#F3F4F6", "#4B5563", "rgba(148, 163, 184, 0.16)", "#94A3B8"),
}

_GROUP_DEFAULT_ICON: dict[str, tuple[str, str]] = {
    "companion": ("sparkles", "indigo"),
    "desktop": ("monitor", "emerald"),
    "qq": ("message", "blue"),
    "developer": ("terminal", "amber"),
}

# Ordered semantic rules: (keywords, icon_name, tint_name)
_SEMANTIC_RULES: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("pokemon", "showdown"), "pokeball", "rose"),
    (("weather", "forecast", "climate"), "cloud", "sky"),
    (("search", "web_reader", "wiki", "egg_search", "news", "daily", "info_gateway"), "globe", "sky"),
    (("knowledge", "diary", "book", "note", "doc"), "book", "indigo"),
    (("music", "voice", "audio", "song", "sing"), "music", "rose"),
    (("draw", "paint", "watermark", "art", "image"), "palette", "violet"),
    (("meme", "emoji", "sticker"), "smile", "amber"),
    (("timer", "reminder", "alarm", "clock", "life_"), "clock", "teal"),
    (("task", "todo", "plan"), "checklist", "emerald"),
    (("system_monitor", "llm_monitor", "delegate_status", "health", "monitor"), "activity", "orange"),
    (("backup", "user_files", "file_browser", "workspace", "files"), "folder", "blue"),
    (("vision", "screenshot", "camera", "screen"), "eye", "violet"),
    (("memory", "persona", "profile"), "sparkles", "indigo"),
    (("dice", "roll", "game"), "dice", "violet"),
    (("what_to_eat", "food", "coffee", "meal", "recipe"), "coffee", "amber"),
    (("mail", "email"), "mail", "blue"),
    (("code", "agent", "mcp", "console", "shell", "dev"), "terminal", "amber"),
    (("desktop", "open_app", "app_control", "smart_desk", "desk"), "monitor", "emerald"),
    (("qq", "bridge", "role_switch", "help", "chat"), "message", "blue"),
)


def resolve_plugin_icon_spec(
    trigger: str = "",
    group: str = "",
    palette: dict | None = None,
    *,
    name: str = "",
    muted: bool = False,
) -> tuple[str, str, str]:
    """Return (icon_name, tile_bg_css, stroke_fg_hex) for a plugin."""
    dark = is_dark_palette(palette or {})
    haystack = f"{trigger} {name}".strip().lower()
    icon_name, tint = _GROUP_DEFAULT_ICON.get(group, ("sparkles", "slate"))
    for keywords, candidate_icon, candidate_tint in _SEMANTIC_RULES:
        if any(kw in haystack for kw in keywords):
            icon_name = candidate_icon
            tint = candidate_tint
            break

    if muted:
        if dark:
            return icon_name, "rgba(148, 163, 184, 0.10)", "#6B7280"
        return icon_name, "#F1F3F5", "#9CA3AF"

    light_bg, light_fg, dark_bg, dark_fg = _TINT_PALETTES.get(
        tint, _TINT_PALETTES["slate"]
    )
    return icon_name, (dark_bg if dark else light_bg), (dark_fg if dark else light_fg)


def _draw_vector_glyph(
    painter: QtGui.QPainter, name: str, color: QtGui.QColor, stroke: float = 1.85
) -> None:
    """Draw a vector icon in a 24x24 virtual canvas."""
    pen = QtGui.QPen(color, stroke)
    pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)

    def line(x1: float, y1: float, x2: float, y2: float) -> None:
        painter.drawLine(QtCore.QPointF(x1, y1), QtCore.QPointF(x2, y2))

    def circle(cx: float, cy: float, r: float, fill: bool = False) -> None:
        if fill:
            painter.save()
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawEllipse(QtCore.QPointF(cx, cy), r, r)
            painter.restore()
        else:
            painter.drawEllipse(QtCore.QPointF(cx, cy), r, r)

    def polyline(pts: list[tuple[float, float]], close: bool = False) -> None:
        path = QtGui.QPainterPath()
        path.moveTo(pts[0][0], pts[0][1])
        for x, y in pts[1:]:
            path.lineTo(x, y)
        if close:
            path.closeSubpath()
        painter.drawPath(path)

    if name == "search":
        circle(10.5, 10.5, 6.5)
        line(15.5, 15.5, 20.5, 20.5)
    elif name == "import":
        line(12, 3.5, 12, 14.5)
        polyline([(7.5, 10.5), (12, 15), (16.5, 10.5)])
        polyline([(4.5, 16.5), (4.5, 19.5), (19.5, 19.5), (19.5, 16.5)])
    elif name == "refresh":
        painter.drawArc(QtCore.QRectF(4.5, 4.5, 15.0, 15.0), 40 * 16, 290 * 16)
        polyline([(15.5, 4.5), (19.8, 4.5), (19.8, 8.8)])
    elif name == "sliders":
        line(4, 7, 20, 7)
        line(4, 17, 20, 17)
        circle(9, 7, 2.3, fill=True)
        circle(15, 17, 2.3, fill=True)
    elif name == "bolt":
        polyline([(13, 2.8), (5, 13.5), (11.5, 13.5), (10.5, 21.2), (19, 10.5), (12.5, 10.5)], close=True)
    elif name == "info":
        circle(12, 12, 8.5)
        line(12, 11.2, 12, 16.2)
        circle(12, 8.0, 1.0, fill=True)
    elif name == "book":
        path = QtGui.QPainterPath()
        path.moveTo(12, 6.5)
        path.cubicTo(10, 4.8, 6.5, 4.8, 4, 5.8)
        path.lineTo(4, 18.2)
        path.cubicTo(6.5, 17.2, 10, 17.2, 12, 19)
        path.cubicTo(14, 17.2, 17.5, 17.2, 20, 18.2)
        path.lineTo(20, 5.8)
        path.cubicTo(17.5, 4.8, 14, 4.8, 12, 6.5)
        painter.drawPath(path)
        line(12, 6.5, 12, 19)
    elif name == "activity":
        polyline([(3, 12), (7, 12), (9.5, 5.5), (14.5, 18.5), (17, 12), (21, 12)])
    elif name == "sparkles":
        path = QtGui.QPainterPath()
        path.moveTo(12, 3.2)
        path.quadTo(12.8, 11.2, 20.8, 12)
        path.quadTo(12.8, 12.8, 12, 20.8)
        path.quadTo(11.2, 12.8, 3.2, 12)
        path.quadTo(11.2, 11.2, 12, 3.2)
        painter.drawPath(path)
    elif name == "globe":
        circle(12, 12, 8.5)
        painter.drawEllipse(QtCore.QRectF(8.2, 3.5, 7.6, 17.0))
        line(3.8, 9.2, 20.2, 9.2)
        line(3.8, 14.8, 20.2, 14.8)
    elif name == "cloud":
        path = QtGui.QPainterPath()
        path.moveTo(7.2, 17.8)
        path.lineTo(17.2, 17.8)
        path.cubicTo(19.8, 17.8, 21.0, 15.8, 20.8, 13.6)
        path.cubicTo(20.6, 11.4, 18.8, 10.2, 16.8, 10.4)
        path.cubicTo(16.2, 7.2, 13.4, 5.5, 10.5, 6.2)
        path.cubicTo(8.0, 6.8, 6.6, 9.0, 6.8, 11.2)
        path.cubicTo(4.6, 11.6, 3.4, 13.3, 3.6, 15.2)
        path.cubicTo(3.8, 16.8, 5.2, 17.8, 7.2, 17.8)
        painter.drawPath(path)
    elif name == "monitor":
        painter.drawRoundedRect(QtCore.QRectF(3.5, 4.5, 17.0, 11.5), 2.2, 2.2)
        line(8.5, 19.5, 15.5, 19.5)
        line(12, 16, 12, 19.5)
    elif name == "message":
        path = QtGui.QPainterPath()
        path.addRoundedRect(QtCore.QRectF(3.5, 4.5, 17.0, 12.5), 4.0, 4.0)
        painter.drawPath(path)
        polyline([(7.5, 17.0), (5.5, 20.2), (10.5, 17.0)])
        circle(9.0, 10.8, 0.9, fill=True)
        circle(12.0, 10.8, 0.9, fill=True)
        circle(15.0, 10.8, 0.9, fill=True)
    elif name == "terminal":
        painter.drawRoundedRect(QtCore.QRectF(3.5, 4.5, 17.0, 15.0), 2.6, 2.6)
        polyline([(7.5, 9.5), (10.5, 12.2), (7.5, 14.8)])
        line(12.5, 15.0, 16.5, 15.0)
    elif name == "music":
        polyline([(9.5, 16.5), (9.5, 6.2), (18.5, 4.5), (18.5, 14.8)])
        circle(7.3, 17.0, 2.3)
        circle(16.3, 15.3, 2.3)
    elif name == "palette":
        painter.drawArc(QtCore.QRectF(3.5, 3.5, 17.0, 17.0), -20 * 16, 290 * 16)
        path = QtGui.QPainterPath()
        path.moveTo(19.9, 14.8)
        path.cubicTo(19.0, 16.8, 16.2, 16.0, 15.5, 17.4)
        path.cubicTo(14.8, 18.8, 15.8, 20.4, 13.0, 20.5)
        painter.drawPath(path)
        circle(8.5, 9.5, 1.1, fill=True)
        circle(12.0, 7.5, 1.1, fill=True)
        circle(15.5, 9.5, 1.1, fill=True)
        circle(8.2, 13.5, 1.1, fill=True)
    elif name == "smile":
        circle(12, 12, 8.5)
        circle(9.2, 10.0, 1.0, fill=True)
        circle(14.8, 10.0, 1.0, fill=True)
        painter.drawArc(QtCore.QRectF(8.2, 9.8, 7.6, 6.2), 200 * 16, 140 * 16)
    elif name == "clock":
        circle(12, 12, 8.5)
        polyline([(12, 7.2), (12, 12.2), (15.5, 14.0)])
    elif name == "checklist":
        painter.drawRoundedRect(QtCore.QRectF(4.0, 4.0, 16.0, 16.0), 3.0, 3.0)
        polyline([(8.0, 12.2), (10.8, 15.0), (16.2, 9.2)])
    elif name == "folder":
        polyline(
            [(3.5, 7.2), (3.5, 18.5), (20.5, 18.5), (20.5, 8.5), (12.0, 8.5), (9.8, 6.0), (4.8, 6.0), (3.5, 7.2)]
        )
    elif name == "eye":
        path = QtGui.QPainterPath()
        path.moveTo(3.2, 12.0)
        path.cubicTo(6.0, 6.8, 18.0, 6.8, 20.8, 12.0)
        path.cubicTo(18.0, 17.2, 6.0, 17.2, 3.2, 12.0)
        painter.drawPath(path)
        circle(12, 12, 2.6)
    elif name == "dice":
        painter.drawRoundedRect(QtCore.QRectF(4.2, 4.2, 15.6, 15.6), 3.2, 3.2)
        circle(8.8, 8.8, 1.1, fill=True)
        circle(15.2, 8.8, 1.1, fill=True)
        circle(12.0, 12.0, 1.1, fill=True)
        circle(8.8, 15.2, 1.1, fill=True)
        circle(15.2, 15.2, 1.1, fill=True)
    elif name == "coffee":
        painter.drawRoundedRect(QtCore.QRectF(4.5, 8.5, 11.5, 9.0), 2.5, 2.5)
        painter.drawArc(QtCore.QRectF(14.5, 10.0, 5.0, 5.2), -90 * 16, 180 * 16)
        line(4.0, 19.5, 17.5, 19.5)
        line(8.2, 4.5, 8.2, 6.4)
        line(12.2, 4.5, 12.2, 6.4)
    elif name == "mail":
        painter.drawRoundedRect(QtCore.QRectF(3.5, 5.5, 17.0, 13.0), 2.2, 2.2)
        polyline([(4.2, 6.5), (12.0, 12.6), (19.8, 6.5)])
    elif name == "package":
        polyline([(12, 3.5), (19.5, 7.8), (19.5, 16.2), (12, 20.5), (4.5, 16.2), (4.5, 7.8)], close=True)
        polyline([(4.5, 7.8), (12, 12.0), (19.5, 7.8)])
        line(12, 12.0, 12, 20.5)
    elif name == "puzzle":
        painter.drawRoundedRect(QtCore.QRectF(4.0, 4.0, 7.0, 7.0), 1.8, 1.8)
        painter.drawRoundedRect(QtCore.QRectF(13.0, 4.0, 7.0, 7.0), 1.8, 1.8)
        painter.drawRoundedRect(QtCore.QRectF(4.0, 13.0, 7.0, 7.0), 1.8, 1.8)
        circle(16.5, 16.5, 3.5)
    elif name == "lock":
        painter.drawRoundedRect(QtCore.QRectF(5.2, 10.5, 13.6, 9.2), 2.4, 2.4)
        painter.drawArc(QtCore.QRectF(8.0, 4.5, 8.0, 11.5), 0, 180 * 16)
    elif name == "chevron_right":
        polyline([(9.5, 6.5), (15.0, 12.0), (9.5, 17.5)])
    elif name == "pokeball":
        circle(12, 12, 8.5)
        line(3.6, 12.0, 9.2, 12.0)
        line(14.8, 12.0, 20.4, 12.0)
        circle(12, 12, 2.8)
    else:
        circle(12, 12, 7.5)


def render_vector_pixmap(
    name: str,
    color_hex: str,
    size: int = 16,
    *,
    stroke: float = 1.85,
) -> QtGui.QPixmap:
    """Render a crisp 2x HiDPI QPixmap of the named vector glyph."""
    dpr = 2
    px = max(8, int(size))
    pixmap = QtGui.QPixmap(px * dpr, px * dpr)
    pixmap.fill(QtCore.Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(pixmap)
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
    scale = (px * dpr) / 24.0
    painter.scale(scale, scale)
    color = QtGui.QColor(color_hex)
    if not color.isValid():
        color = QtGui.QColor("#6B7280")
    _draw_vector_glyph(painter, name, color, stroke=stroke)
    painter.end()
    pixmap.setDevicePixelRatio(float(dpr))
    return pixmap


def make_vector_icon(
    name: str,
    color_hex: str,
    size: int = 16,
    *,
    stroke: float = 1.85,
) -> QtGui.QIcon:
    return QtGui.QIcon(render_vector_pixmap(name, color_hex, size=size, stroke=stroke))


def build_plugin_icon_tile(
    *,
    trigger: str,
    group: str,
    palette: dict,
    name: str = "",
    icon_path: str | None = None,
    size: int = 38,
    radius: int = 10,
    muted: bool = False,
    parent: QtWidgets.QWidget | None = None,
) -> QtWidgets.QLabel:
    """Create a polished rounded-squircle plugin icon tile (custom image or crisp vector)."""
    from modules.gui.utils import resolve_icon

    label = QtWidgets.QLabel(parent)
    label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
    label.setFixedSize(size, size)

    update_plugin_icon_tile(
        label,
        trigger=trigger,
        group=group,
        palette=palette,
        name=name,
        icon_path=icon_path,
        size=size,
        radius=radius,
        muted=muted,
    )
    return label


def update_plugin_icon_tile(
    label: QtWidgets.QLabel,
    *,
    trigger: str,
    group: str,
    palette: dict,
    name: str = "",
    icon_path: str | None = None,
    size: int = 38,
    radius: int = 10,
    muted: bool = False,
) -> None:
    """Apply or refresh the icon pixmap & tile styling on an existing QLabel."""
    from modules.gui.utils import resolve_icon

    glyph_size = max(16, int(size * 0.48))
    if icon_path:
        pm = resolve_icon(icon_path).pixmap(size - 10, size - 10)
        if not pm.isNull():
            if muted:
                img = pm.toImage().convertToFormat(QtGui.QImage.Format.Format_ARGB32)
                gray = img.convertToFormat(QtGui.QImage.Format.Format_Grayscale8).convertToFormat(
                    QtGui.QImage.Format.Format_ARGB32
                )
                faded = QtGui.QPixmap(pm.size())
                faded.fill(QtCore.Qt.GlobalColor.transparent)
                p = QtGui.QPainter(faded)
                p.setOpacity(0.45)
                p.drawImage(0, 0, gray)
                p.end()
                pm = faded
            label.setPixmap(pm)
            label.setText("")
            bg = "rgba(148, 163, 184, 0.10)" if is_dark_palette(palette) else "#F4F5F7"
            label.setStyleSheet(
                f"background-color: {bg}; border-radius: {radius}px; border: none;"
            )
            return

    icon_name, bg_css, fg_hex = resolve_plugin_icon_spec(
        trigger=trigger,
        group=group,
        palette=palette,
        name=name,
        muted=muted,
    )
    pm = render_vector_pixmap(icon_name, fg_hex, size=glyph_size, stroke=1.9)
    label.setText("")
    label.setPixmap(pm)
    label.setStyleSheet(
        f"background-color: {bg_css}; border-radius: {radius}px; border: none;"
    )
