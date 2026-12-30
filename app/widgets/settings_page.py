"""Settings page: FFmpeg paths, hardware encoders, theme and task preferences."""

from __future__ import annotations

import os
import shutil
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
from paths import ensure_data_dir, ensure_temp_dir
from settings_store import DEFAULT_SETTINGS
from widgets.common import Card, ComboBox, Divider, field_row, set_role


class SettingsPage(QWidget):
    themeChanged = Signal(str)
    toolsChanged = Signal()
    presetsChanged = Signal()
    layoutReset = Signal()

    def __init__(self, tools, settings, preset_store=None, theme: str = "dark", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.tools = tools
        self.settings = settings
        self.preset_store = preset_store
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
        content_layout.addWidget(self._build_data_card())
        footer = QLabel("MediaConverter v0.2.1 · 基于 Python + PySide6 + FFmpeg 构建")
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

    def _build_data_card(self) -> Card:
        card = Card(padding=16, spacing=10)
        title = QLabel("数据、预设与布局")
        title.setProperty("role", "sectionTitle")
        card.body().addWidget(title)
        card.body().addWidget(Divider())

        row1 = QHBoxLayout()
        row1.setSpacing(8)
        export_btn = QPushButton("导出用户预设")
        export_btn.clicked.connect(self._export_presets)
        row1.addWidget(export_btn)
        import_btn = QPushButton("导入用户预设")
        import_btn.clicked.connect(self._import_presets)
        row1.addWidget(import_btn)
        cache_btn = QPushButton("清理临时缓存")
        cache_btn.clicked.connect(self._clear_cache)
        row1.addWidget(cache_btn)
        row1.addStretch(1)
        card.body().addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(8)
        reset_layout_btn = QPushButton("恢复默认界面布局")
        reset_layout_btn.clicked.connect(self._reset_layout)
        row2.addWidget(reset_layout_btn)
        reset_all_btn = QPushButton("恢复默认设置")
        reset_all_btn.setProperty("role", "danger")
        reset_all_btn.clicked.connect(self._reset_all_settings)
        row2.addWidget(reset_all_btn)
        row2.addStretch(1)
        card.body().addLayout(row2)

        hint = QLabel("导出/导入用于备份用户预设（JSON）；恢复默认设置会重置主题、任务选项、窗口位置与布局状态。")
        hint.setProperty("role", "muted")
        hint.setWordWrap(True)
        card.body().addWidget(hint)
        return card

    # ================================================================== data & preset handlers
    def _export_presets(self) -> None:
        if self.preset_store is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "导出用户预设", "MediaConverter-presets.json", "JSON 文件 (*.json)")
        if not path:
            return
        try:
            count = self.preset_store.export_to_file(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "导出预设", f"导出失败：{exc}")
            return
        QMessageBox.information(self, "导出预设", f"已导出 {count} 个用户预设到：\n{path}")

    def _import_presets(self) -> None:
        if self.preset_store is None:
            return
        path, _ = QFileDialog.getOpenFileName(self, "导入用户预设", "", "JSON 文件 (*.json);;所有文件 (*.*)")
        if not path:
            return
        try:
            count = self.preset_store.import_from_file(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "导入预设", f"导入失败：{exc}")
            return
        self.presetsChanged.emit()
        QMessageBox.information(self, "导入预设", f"已导入 {count} 个用户预设（同名覆盖，内置预设名跳过）。")

    def _clear_cache(self) -> None:
        removed = 0
        try:
            temp_dir = ensure_temp_dir()
            for name in os.listdir(temp_dir):
                target = temp_dir / name
                try:
                    if target.is_dir():
                        shutil.rmtree(target, ignore_errors=True)
                    else:
                        target.unlink(missing_ok=True)
                    removed += 1
                except OSError:
                    pass
            self.settings.set("last_output_dir", "")
        except OSError as exc:
            QMessageBox.warning(self, "清理缓存", f"清理失败：{exc}")
            return
        QMessageBox.information(self, "清理缓存", f"已清理临时缓存（{removed} 项）。")

    def _reset_layout(self) -> None:
        states = self.settings.get("section_states", {})
        if isinstance(states, dict):
            states.pop("convert_processing", None)
            states.pop("convert_audio_adv", None)
            states.pop("convert_watermark", None)
            states.pop("convert_subtitle", None)
            states.pop("audio_export_adv", None)
            self.settings.set("section_states", states)
        self.layoutReset.emit()
        QMessageBox.information(self, "恢复默认界面布局", "已恢复默认分隔条比例与折叠面板状态。")

    def _reset_all_settings(self) -> None:
        reply = QMessageBox.question(
            self,
            "恢复默认设置",
            "将重置主题、任务选项、FFmpeg 路径、窗口位置与布局等全部设置，确定继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self.settings.update(dict(DEFAULT_SETTINGS))
        self.theme = str(self.settings.get("theme", "dark"))
        self.theme_combo.blockSignals(True)
        self.theme_combo.setCurrentIndex(self.theme_combo.findData(self.theme))
        self.theme_combo.blockSignals(False)
        self.concurrency_combo.blockSignals(True)
        self.concurrency_combo.setCurrentIndex(0)
        self.concurrency_combo.blockSignals(False)
        self.after_combo.blockSignals(True)
        self.after_combo.setCurrentIndex(0)
        self.after_combo.blockSignals(False)
        self.tools.reset_cache()
        self.tools.locate("", "")
        self._refresh_info()
        self.themeChanged.emit(self.theme)
        self.toolsChanged.emit()
        self.layoutReset.emit()
        self.presetsChanged.emit()
        QMessageBox.information(self, "恢复默认设置", "已恢复默认设置。")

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
