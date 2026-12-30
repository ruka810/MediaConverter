"""Settings page: FFmpeg paths, hardware encoders, theme and task preferences."""

from __future__ import annotations

import os
from typing import Optional

from PySide6.QtCore import QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from icons import apply_icon
from paths import ensure_data_dir
from widgets.common import Card, ComboBox, Divider, field_row, set_role


class SettingsPage(QWidget):
    themeChanged = Signal(str)
    toolsChanged = Signal()

    def __init__(self, tools, settings, theme: str = "dark", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.tools = tools
        self.settings = settings
        self.theme = theme

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        header = QVBoxLayout()
        header.setSpacing(2)
        title = QLabel("设置")
        title.setProperty("role", "pageTitle")
        subtitle = QLabel("FFmpeg 路径、硬件编码器、界面主题与任务行为")
        subtitle.setProperty("role", "pageSub")
        header.addWidget(title)
        header.addWidget(subtitle)
        root.addLayout(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 6, 6)
        content_layout.setSpacing(12)
        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        content_layout.addWidget(self._build_ffmpeg_card())
        content_layout.addWidget(self._build_hw_card())
        content_layout.addWidget(self._build_appearance_card())
        content_layout.addWidget(self._build_task_card())
        footer = QLabel("MediaConverter v0.1.2 · 基于 Python + PySide6 + FFmpeg 构建")
        footer.setProperty("role", "muted")
        footer.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        content_layout.addSpacing(4)
        content_layout.addWidget(footer)
        content_layout.addStretch(1)

        self._refresh_info()

    # ================================================================== cards
    def _build_ffmpeg_card(self) -> Card:
        card = Card(padding=16, spacing=10)
        head = QHBoxLayout()
        title = QLabel("FFmpeg 工具")
        title.setProperty("role", "sectionTitle")
        head.addWidget(title)
        head.addStretch(1)
        self.ready_badge = QLabel("")
        head.addWidget(self.ready_badge)
        card.body().addLayout(head)
        card.body().addWidget(Divider())

        self.ffmpeg_path_label = QLabel("-")
        self.ffmpeg_path_label.setProperty("role", "muted")
        self.ffmpeg_path_label.setWordWrap(True)
        self.ffmpeg_path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        card.body().addWidget(field_row("FFmpeg", self.ffmpeg_path_label, 80))

        self.ffprobe_path_label = QLabel("-")
        self.ffprobe_path_label.setProperty("role", "muted")
        self.ffprobe_path_label.setWordWrap(True)
        self.ffprobe_path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        card.body().addWidget(field_row("FFprobe", self.ffprobe_path_label, 80))

        self.version_label = QLabel("-")
        self.version_label.setProperty("role", "muted")
        self.version_label.setWordWrap(True)
        card.body().addWidget(field_row("版本", self.version_label, 80))

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        redetect_btn = QPushButton("重新检测")
        apply_icon(redetect_btn, "refresh", 15, self.theme, "muted")
        redetect_btn.clicked.connect(self._redetect_ffmpeg)
        buttons.addWidget(redetect_btn)

        pick_btn = QPushButton("手动选择 ffmpeg.exe")
        apply_icon(pick_btn, "folder", 15, self.theme, "muted")
        pick_btn.clicked.connect(self._pick_ffmpeg)
        buttons.addWidget(pick_btn)

        data_btn = QPushButton("打开数据目录")
        apply_icon(data_btn, "external", 15, self.theme, "muted")
        data_btn.clicked.connect(self._open_data_dir)
        buttons.addWidget(data_btn)
        buttons.addStretch(1)
        card.body().addLayout(buttons)
        return card

    def _build_hw_card(self) -> Card:
        card = Card(padding=16, spacing=10)
        title = QLabel("硬件编码器")
        title.setProperty("role", "sectionTitle")
        card.body().addWidget(title)
        card.body().addWidget(Divider())

        self.hw_label = QLabel("")
        self.hw_label.setWordWrap(True)
        card.body().addWidget(self.hw_label)

        hint = QLabel("硬件加速仅用于 H.264 / H.265 编码；若硬件编码运行失败，会自动回退到软件编码重试。")
        hint.setProperty("role", "muted")
        hint.setWordWrap(True)
        card.body().addWidget(hint)

        btns = QHBoxLayout()
        redetect_hw = QPushButton("重新检测硬件编码器")
        apply_icon(redetect_hw, "refresh", 15, self.theme, "muted")
        redetect_hw.clicked.connect(self._redetect_hw)
        btns.addWidget(redetect_hw)
        btns.addStretch(1)
        card.body().addLayout(btns)
        return card

    def _build_appearance_card(self) -> Card:
        card = Card(padding=16, spacing=10)
        title = QLabel("界面")
        title.setProperty("role", "sectionTitle")
        card.body().addWidget(title)
        card.body().addWidget(Divider())

        self.theme_combo = ComboBox()
        self.theme_combo.addItem("深色主题", "dark")
        self.theme_combo.addItem("浅色主题", "light")
        idx = self.theme_combo.findData(str(self.settings.get("theme", "dark")))
        self.theme_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.theme_combo.currentIndexChanged.connect(self._on_theme_changed)
        card.body().addWidget(field_row("配色主题", self.theme_combo, 100))
        return card

    def _build_task_card(self) -> Card:
        card = Card(padding=16, spacing=10)
        title = QLabel("任务")
        title.setProperty("role", "sectionTitle")
        card.body().addWidget(title)
        card.body().addWidget(Divider())

        self.concurrency_combo = ComboBox()
        self.concurrency_combo.addItem("1 个（推荐，更稳定）", 1)
        self.concurrency_combo.addItem("2 个（同时转换，速度更快）", 2)
        try:
            current_c = int(self.settings.get("concurrency", 1))
        except (TypeError, ValueError):
            current_c = 1
        idx = self.concurrency_combo.findData(current_c)
        self.concurrency_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.concurrency_combo.currentIndexChanged.connect(self._on_concurrency_changed)
        card.body().addWidget(field_row("同时转换任务数", self.concurrency_combo, 110))

        self.after_combo = ComboBox()
        self.after_combo.addItem("无", "none")
        self.after_combo.addItem("打开输出目录", "open_dir")
        self.after_combo.addItem("弹窗提示", "notify")
        idx2 = self.after_combo.findData(str(self.settings.get("after_action", "none")))
        self.after_combo.setCurrentIndex(idx2 if idx2 >= 0 else 0)
        self.after_combo.currentIndexChanged.connect(self._on_after_changed)
        card.body().addWidget(field_row("队列全部完成后", self.after_combo, 110))
        return card

    # ================================================================== refresh
    def _refresh_info(self) -> None:
        if self.tools.is_ready:
            self.ffmpeg_path_label.setText(self.tools.ffmpeg_path)
            set_role(self.ready_badge, "badgeOk")
            self.ready_badge.setText("● 已就绪")
        else:
            self.ffmpeg_path_label.setText("未找到 FFmpeg，请点击「手动选择 ffmpeg.exe」指定路径")
            set_role(self.ready_badge, "badgeErr")
            self.ready_badge.setText("● 未找到 FFmpeg")
        self.ffprobe_path_label.setText(self.tools.ffprobe_path or "未找到 ffprobe（媒体信息解析不可用）")
        version = self.tools.version()
        self.version_label.setText(version or "-")

        if self.tools.hw_available:
            self.hw_label.setText("可用硬件编码器：" + self.tools.hw_desc())
            set_role(self.hw_label, "value")
        else:
            self.hw_label.setText("未检测到可用的硬件编码器（NVENC / AMF / QSV），将使用软件编码。")
            set_role(self.hw_label, "muted")

    def _detect_hw_and_save(self) -> None:
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            hw = self.tools.detect_hw()
        finally:
            QApplication.restoreOverrideCursor()
        self.settings.update({"hw_available": hw, "hw_detected": True})

    # ================================================================== handlers
    def _redetect_ffmpeg(self) -> None:
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.tools.reset_cache()
            self.tools.locate(
                str(self.settings.get("ffmpeg_path", "") or ""),
                str(self.settings.get("ffprobe_path", "") or ""),
            )
            if self.tools.is_ready:
                self._detect_hw_and_save()
            else:
                self.tools.hw_available = []
        finally:
            QApplication.restoreOverrideCursor()
        self._refresh_info()
        self.toolsChanged.emit()
        if not self.tools.is_ready:
            QMessageBox.warning(self, "FFmpeg 未找到", "仍未找到 FFmpeg，请使用「手动选择 ffmpeg.exe」指定其路径。")

    def _pick_ffmpeg(self) -> None:
        start_dir = os.path.dirname(self.tools.ffmpeg_path) if self.tools.ffmpeg_path else ""
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 ffmpeg.exe", start_dir, "FFmpeg 可执行文件 (ffmpeg.exe);;所有文件 (*.*)"
        )
        if not path:
            return
        self.settings.update({"ffmpeg_path": path, "ffprobe_path": ""})
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.tools.reset_cache()
            self.tools.locate(path, "")
            if self.tools.is_ready:
                self._detect_hw_and_save()
            else:
                self.tools.hw_available = []
        finally:
            QApplication.restoreOverrideCursor()
        self._refresh_info()
        self.toolsChanged.emit()
        if not self.tools.is_ready:
            QMessageBox.warning(self, "FFmpeg 无效", "所选文件无法作为 FFmpeg 使用，请重新选择。")

    def _redetect_hw(self) -> None:
        if not self.tools.is_ready:
            QMessageBox.warning(self, "硬件编码器", "尚未找到可用的 FFmpeg，请先配置 FFmpeg 路径。")
            return
        self._detect_hw_and_save()
        self._refresh_info()
        self.toolsChanged.emit()

    def _open_data_dir(self) -> None:
        folder = str(ensure_data_dir())
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def _on_theme_changed(self, _index: int) -> None:
        theme = str(self.theme_combo.currentData() or "dark")
        if theme == self.theme:
            return
        self.theme = theme
        self.settings.set("theme", theme)
        self.themeChanged.emit(theme)

    def _on_concurrency_changed(self, _index: int) -> None:
        try:
            value = int(self.concurrency_combo.currentData() or 1)
        except (TypeError, ValueError):
            value = 1
        self.settings.set("concurrency", value)

    def _on_after_changed(self, _index: int) -> None:
        self.settings.set("after_action", str(self.after_combo.currentData() or "none"))
