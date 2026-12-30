"""Other tools page: hosts GIF conversion and frame capture behind a segmented switch."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from icons import apply_icon
from widgets.frame_page import FramePage
from widgets.gif_page import GifPage


class OtherPage(QWidget):
    def __init__(self, tools, settings, theme: str = "dark", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.tools = tools
        self.settings = settings
        self.theme = theme
        self.mode = "gif"

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        header = QVBoxLayout()
        header.setSpacing(2)
        title = QLabel("其他功能")
        title.setProperty("role", "pageTitle")
        subtitle = QLabel("视频转 GIF、视频截帧等实用小工具")
        subtitle.setProperty("role", "pageSub")
        header.addWidget(title)
        header.addWidget(subtitle)
        root.addLayout(header)

        seg_bar = QFrame()
        seg_bar.setProperty("segmentBar", True)
        seg_layout = QHBoxLayout(seg_bar)
        seg_layout.setContentsMargins(4, 4, 4, 4)
        seg_layout.setSpacing(4)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: dict[str, QPushButton] = {}
        for idx, (key, label, icon_name) in enumerate(
            (("gif", "视频转 GIF", "gif"), ("frame", "视频截帧", "frame"))
        ):
            btn = QPushButton(f"  {label}")
            btn.setCheckable(True)
            btn.setProperty("segment", True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            apply_icon(btn, icon_name, 15, theme, "muted")
            self._group.addButton(btn, idx)
            self._buttons[key] = btn
            seg_layout.addWidget(btn)
            btn.clicked.connect(lambda _=False, k=key: self._switch(k))
        seg_layout.addStretch(1)
        root.addWidget(seg_bar)

        self.stack = QStackedWidget()
        self.gif_page = GifPage(tools, settings, theme=theme)
        self.frame_page = FramePage(tools, settings, theme=theme)
        self.stack.addWidget(self.gif_page)
        self.stack.addWidget(self.frame_page)
        root.addWidget(self.stack, 1)

        self._buttons["gif"].setChecked(True)
        self.stack.setCurrentWidget(self.gif_page)

    def _switch(self, key: str) -> None:
        if self.is_busy():
            self._buttons[self.mode].setChecked(True)
            return
        self.mode = key
        self.stack.setCurrentWidget(self.gif_page if key == "gif" else self.frame_page)
        self._buttons[key].setChecked(True)

    def is_busy(self) -> bool:
        return self.gif_page.is_busy() or self.frame_page.is_busy()

    def shutdown(self) -> None:
        self.gif_page.shutdown()
        self.frame_page.shutdown()
