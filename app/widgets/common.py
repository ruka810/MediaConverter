"""Shared UI building blocks."""

from __future__ import annotations

import os
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from icons import apply_icon


class ComboBox(QComboBox):
    """ComboBox that ignores mouse wheel so scrolling a page never changes options."""

    def __init__(self, parent=None):
        super().__init__(parent)
        # Long item descriptions must not force wide layouts; elide visually, keep full width in popup.
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(8)

    def wheelEvent(self, event) -> None:  # noqa: N802
        event.ignore()


class SpinBox(QSpinBox):
    """SpinBox that ignores mouse wheel (use arrows or keyboard instead)."""

    def wheelEvent(self, event) -> None:  # noqa: N802
        event.ignore()


class DoubleSpinBox(QDoubleSpinBox):
    """DoubleSpinBox that ignores mouse wheel."""

    def wheelEvent(self, event) -> None:  # noqa: N802
        event.ignore()


class Slider(QSlider):
    """Slider that ignores mouse wheel."""

    def wheelEvent(self, event) -> None:  # noqa: N802
        event.ignore()


def repolish(widget: QWidget) -> None:
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)
    widget.update()


def set_role(widget: QWidget, role: str) -> None:
    widget.setProperty("role", role)
    repolish(widget)


class Card(QFrame):
    def __init__(self, parent: Optional[QWidget] = None, padding: int = 14, spacing: int = 10):
        super().__init__(parent)
        self.setProperty("card", True)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(padding, padding, padding, padding)
        self._layout.setSpacing(spacing)

    def body(self) -> QVBoxLayout:
        return self._layout


class Divider(QFrame):
    def __init__(self, parent: Optional[QWidget] = None, margins: tuple[int, int, int, int] = (0, 0, 0, 0)):
        super().__init__(parent)
        self.setProperty("divider", True)
        self.setFixedHeight(1)


def field_label(text: str, width: int = 86) -> QLabel:
    label = QLabel(text)
    label.setProperty("role", "fieldLabel")
    label.setFixedWidth(width)
    label.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
    return label


def field_row(text: str, widget: QWidget, label_width: int = 86) -> QWidget:
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)
    layout.addWidget(field_label(text, label_width))
    layout.addWidget(widget, 1)
    return row


def row_widget(*widgets: QWidget, spacing: int = 8) -> QWidget:
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(spacing)
    for widget in widgets:
        layout.addWidget(widget, 1)
    return row


class CollapsibleSection(QWidget):
    """A titled section with a show/hide toggle."""

    toggled = Signal(bool)

    def __init__(self, title: str, expanded: bool = True, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._title = title
        self._expanded = expanded
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(6)

        self._header = QPushButton()
        self._header.setProperty("role", "ghost")
        self._header.setCursor(Qt.CursorShape.PointingHandCursor)
        self._header.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._header.clicked.connect(self._toggle)
        outer.addWidget(self._header)

        self._body = QWidget()
        self.body_layout = QVBoxLayout(self._body)
        self.body_layout.setContentsMargins(0, 0, 0, 2)
        self.body_layout.setSpacing(8)
        outer.addWidget(self._body)
        self._body.setVisible(expanded)
        self._refresh_header()

    def _refresh_header(self) -> None:
        arrow = "▾" if self._expanded else "▸"
        self._header.setText(f"{arrow}  {self._title}")
        self._header.setProperty("role", "sectionTitle")
        self._header.setStyleSheet("text-align: left; padding: 4px 2px;")

    def _toggle(self) -> None:
        self._expanded = not self._expanded
        self._body.setVisible(self._expanded)
        self._refresh_header()
        self.toggled.emit(self._expanded)

    def is_expanded(self) -> bool:
        return self._expanded

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = expanded
        self._body.setVisible(expanded)
        self._refresh_header()

    def add_widget(self, widget: QWidget) -> None:
        self.body_layout.addWidget(widget)

    def add_layout(self, layout) -> None:
        self.body_layout.addLayout(layout)


class OutputDirRow(QWidget):
    """Reusable output directory selector (same-as-source or custom folder)."""

    changed = Signal()

    def __init__(self, theme: str = "dark", label_width: int = 86, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.theme = theme
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.combo = ComboBox()
        self.combo.addItem("与源文件同目录", "source")
        self.combo.addItem("自定义目录", "custom")
        self.combo.currentIndexChanged.connect(self._on_changed)
        layout.addWidget(field_row("输出目录", self.combo, label_width))

        self.dir_container = QWidget()
        dir_layout = QHBoxLayout(self.dir_container)
        dir_layout.setContentsMargins(0, 0, 0, 0)
        dir_layout.setSpacing(6)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("选择输出文件夹")
        self.edit.textChanged.connect(self._on_changed)
        dir_layout.addWidget(self.edit, 1)
        browse = QPushButton("浏览")
        apply_icon(browse, "folder", 14, theme, "muted")
        browse.clicked.connect(self._browse)
        dir_layout.addWidget(browse)
        self._dir_field = field_row("保存到", self.dir_container, label_width)
        layout.addWidget(self._dir_field)
        self._dir_field.setVisible(False)

    def _on_changed(self, *_args) -> None:
        self._dir_field.setVisible(self.combo.currentData() == "custom")
        self.changed.emit()

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择输出目录", self.edit.text().strip() or "")
        if path:
            self.edit.setText(path)

    def mode(self) -> str:
        return str(self.combo.currentData() or "source")

    def directory(self) -> str:
        return self.edit.text().strip()

    def resolve(self, source_dir: str, parent: Optional[QWidget] = None) -> Optional[str]:
        if self.mode() == "custom":
            target = self.directory()
            if not target:
                QMessageBox.warning(parent or self, "输出目录", "已选择「自定义目录」但未填写目录路径，请先选择输出文件夹。")
                return None
            try:
                os.makedirs(target, exist_ok=True)
            except OSError as exc:
                QMessageBox.warning(parent or self, "输出目录", f"无法创建输出目录：\n{exc}")
                return None
            return target
        return source_dir


class TaskControlBar(QWidget):
    """Reusable bottom bar for single-task pages: status, progress, start/cancel/open."""

    startRequested = Signal()
    cancelRequested = Signal()
    openRequested = Signal()

    def __init__(self, start_text: str = "开始转换", theme: str = "dark", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.theme = theme
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.status_label = QLabel("就绪")
        self.status_label.setProperty("role", "muted")
        self.status_label.setMinimumWidth(120)
        layout.addWidget(self.status_label, 0)

        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(10)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setMinimumWidth(160)
        layout.addWidget(self.progress, 1)

        self.open_btn = QPushButton("打开输出目录")
        apply_icon(self.open_btn, "folder", 16, theme)
        self.open_btn.clicked.connect(self.openRequested.emit)
        self.open_btn.setEnabled(False)
        layout.addWidget(self.open_btn)

        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.setProperty("role", "danger")
        apply_icon(self.cancel_btn, "stop", 15, theme, "danger")
        self.cancel_btn.clicked.connect(self.cancelRequested.emit)
        self.cancel_btn.setEnabled(False)
        layout.addWidget(self.cancel_btn)

        self.start_btn = QPushButton(start_text)
        self.start_btn.setProperty("role", "primary")
        apply_icon(self.start_btn, "play", 16, theme, "on_accent")
        self.start_btn.clicked.connect(self.startRequested.emit)
        layout.addWidget(self.start_btn)

    def set_status(self, text: str, error: bool = False) -> None:
        self.status_label.setText(text)
        set_role(self.status_label, "badgeErr" if error else "muted")

    def set_progress(self, percent: float) -> None:
        if percent is None or percent < 0:
            self.progress.setRange(0, 0)
        else:
            self.progress.setRange(0, 100)
            self.progress.setValue(int(max(0.0, min(100.0, percent))))

    def set_running(self, running: bool) -> None:
        self.start_btn.setEnabled(not running)
        self.cancel_btn.setEnabled(running)
        if not running:
            self.progress.setRange(0, 100)

    def set_open_enabled(self, enabled: bool) -> None:
        self.open_btn.setEnabled(enabled)
