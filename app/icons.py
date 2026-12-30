"""Theme-aware SVG icon rendering helpers."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

from paths import ICONS_DIR
from theme import color as theme_color

_cache: dict[tuple[str, str, int], QIcon] = {}


def make_icon(name: str, color: str, size: int = 18) -> QIcon:
    key = (name, color, size)
    cached = _cache.get(key)
    if cached is not None:
        return cached
    path = ICONS_DIR / f"{name}.svg"
    if path.is_file():
        svg = path.read_text(encoding="utf-8").replace("currentColor", color)
    else:
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
            f'stroke="{color}" stroke-width="2"><circle cx="12" cy="12" r="8"/></svg>'
        )
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pix = QPixmap(max(8, size * 2), max(8, size * 2))
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    renderer.render(painter)
    painter.end()
    pix.setDevicePixelRatio(2.0)
    icon = QIcon(pix)
    _cache[key] = icon
    return icon


def apply_icon(widget: Any, name: str, size: int = 18, theme: str = "dark", role: str = "text") -> None:
    setter = getattr(widget, "setIcon", None)
    if setter is None:
        return
    hex_color = theme_color(theme, role)
    setter(make_icon(name, hex_color, size))
    size_setter = getattr(widget, "setIconSize", None)
    if size_setter is not None:
        size_setter(QSize(size, size))
    widget.setProperty("iconName", name)
    widget.setProperty("iconSize", size)
    widget.setProperty("iconTheme", theme)
    widget.setProperty("iconRole", role)


def refresh_icons(theme: str) -> None:
    app = QApplication.instance()
    if app is None:
        return
    for widget in app.allWidgets():
        name = widget.property("iconName")
        if not name:
            continue
        try:
            size = int(widget.property("iconSize") or 18)
            role = str(widget.property("iconRole") or "text")
            apply_icon(widget, str(name), size, theme, role)
        except Exception:
            continue
