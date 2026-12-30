"""Drag & drop file input area."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from icons import make_icon
from widgets.common import repolish
from theme import color as theme_color


class DropArea(QFrame):
    filesDropped = Signal(list)
    clicked = Signal()

    def __init__(
        self,
        title: str = "拖拽文件到此处，或点击选择",
        subtitle: str = "支持常见视频 / 音频 / 图片文件和文件夹",
        compact: bool = False,
        theme: str = "dark",
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setProperty("drop", True)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(64 if compact else 88)

        icon_label = QLabel()
        icon_label.setFixedSize(QSize(40 if compact else 48, 40 if compact else 48))
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label.setPixmap(make_icon("plus", theme_color(theme, "accent"), 26 if compact else 30).pixmap(QSize(26 if compact else 30, 26 if compact else 30)))

        self.title_label = QLabel(title)
        self.title_label.setStyleSheet("font-weight: 600; font-size: 13px;")
        self.subtitle_label = QLabel(subtitle)
        self.subtitle_label.setProperty("role", "muted")
        self.subtitle_label.setWordWrap(True)

        text_box = QVBoxLayout()
        text_box.setContentsMargins(0, 0, 0, 0)
        text_box.setSpacing(2)
        text_box.addWidget(self.title_label)
        text_box.addWidget(self.subtitle_label)

        layout = QVBoxLayout(self)
        if compact:
            layout.setContentsMargins(14, 8, 14, 8)
            layout.setSpacing(10)
            row = QHBoxLayout()
            row.setSpacing(10)
            row.addWidget(icon_label, 0)
            row.addLayout(text_box, 1)
            layout.addLayout(row)
        else:
            layout.setContentsMargins(16, 10, 16, 10)
            layout.setSpacing(4)
            layout.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignHCenter)
            layout.addWidget(self.title_label, 0, Qt.AlignmentFlag.AlignHCenter)
            layout.addWidget(self.subtitle_label, 0, Qt.AlignmentFlag.AlignHCenter)

    def _set_drag(self, active: bool) -> None:
        self.setProperty("drag", active)
        repolish(self)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._set_drag(True)
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self._set_drag(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        self._set_drag(False)
        paths: list[str] = []
        for url in event.mimeData().urls():
            local = url.toLocalFile()
            if local:
                paths.append(local)
        if paths:
            event.acceptProposedAction()
            self.filesDropped.emit(paths)
        else:
            event.ignore()
