"""Video to GIF page."""

from __future__ import annotations

import os
import uuid
from typing import Optional

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from command_builder import plan_gif
from formats import VIDEO_EXTENSIONS
from models import parse_time_to_seconds
from paths import ensure_temp_dir
from tasks import PlanRunController
from widgets.common import Card, ComboBox, Divider, OutputDirRow, SpinBox, TaskControlBar, field_row, repolish
from widgets.file_list import FileQueueList

GIF_INPUT_EXTS = VIDEO_EXTENSIONS


class GifPage(QWidget):
    def __init__(self, tools, settings, theme: str = "dark", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.tools = tools
        self.settings = settings
        self.theme = theme
        self._last_output_dir = ""
        self.runner = PlanRunController(tools, self)
        self.runner.busyChanged.connect(self._on_busy)
        self.runner.progressChanged.connect(self._on_progress)
        self.runner.statusChanged.connect(self._on_status)
        self.runner.outputAvailable.connect(self._on_output)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(14)
        self.files = FileQueueList(
            GIF_INPUT_EXTS,
            theme=theme,
            drop_title="拖拽视频文件到此处，或点击添加",
            drop_subtitle="支持 MP4 / MKV / MOV / AVI / WEBM / FLV 等常见视频格式，可批量生成 GIF",
            allow_reorder=False,
        )
        top.addWidget(self.files, 1)

        card = Card(padding=14, spacing=8)
        t = QLabel("GIF 参数")
        t.setProperty("role", "sectionTitle")
        card.body().addWidget(t)
        card.body().addWidget(Divider())

        self.start_edit = QLineEdit()
        self.start_edit.setPlaceholderText("如 00:00:05 或 5（留空=从头）")
        card.body().addWidget(field_row("起始时间", self.start_edit))

        self.duration_edit = QLineEdit()
        self.duration_edit.setPlaceholderText("秒数，如 5（留空=整段视频）")
        card.body().addWidget(field_row("持续时长", self.duration_edit))

        self.fps_spin = SpinBox()
        self.fps_spin.setRange(5, 30)
        self.fps_spin.setValue(12)
        self.fps_spin.setSuffix(" fps")
        card.body().addWidget(field_row("帧率", self.fps_spin))

        self.width_combo = ComboBox()
        self.width_combo.addItem("480 px（推荐）", "480")
        self.width_combo.addItem("原始宽度", "original")
        self.width_combo.addItem("240 px", "240")
        self.width_combo.addItem("320 px", "320")
        self.width_combo.addItem("640 px", "640")
        self.width_combo.addItem("自定义", "custom")
        self.width_combo.currentIndexChanged.connect(self._update_width_visible)
        card.body().addWidget(field_row("宽度", self.width_combo))

        self.width_spin = SpinBox()
        self.width_spin.setRange(64, 1920)
        self.width_spin.setValue(480)
        self.width_spin.setSingleStep(10)
        self.width_spin.setSuffix(" px")
        self.width_row = field_row("自定义宽度", self.width_spin)
        self.width_row.setVisible(False)
        card.body().addWidget(self.width_row)

        self.colors_spin = SpinBox()
        self.colors_spin.setRange(16, 256)
        self.colors_spin.setSingleStep(16)
        self.colors_spin.setValue(256)
        self.colors_spin.setSuffix(" 色")
        self.colors_spin.setToolTip("调色板颜色数量：越少文件越小，画质略降（推荐 128–256）")
        card.body().addWidget(field_row("颜色数", self.colors_spin))

        self.dither_combo = ComboBox()
        self.dither_combo.addItem("高质量（sierra2_4a）", "sierra2_4a")
        self.dither_combo.addItem("有序抖动（bayer，体积更小）", "bayer")
        self.dither_combo.addItem("无抖动", "none")
        card.body().addWidget(field_row("抖动方式", self.dither_combo))

        self.loop_check = QCheckBox("无限循环播放")
        self.loop_check.setChecked(True)
        card.body().addWidget(self.loop_check)

        self.output = OutputDirRow(theme)
        card.body().addWidget(self.output)
        card.body().addStretch(1)
        card.setFixedWidth(336)
        top.addWidget(card, 0)
        root.addLayout(top, 1)

        self.bar = TaskControlBar("开始生成 GIF", theme)
        self.bar.startRequested.connect(self._start)
        self.bar.cancelRequested.connect(self.runner.cancel)
        self.bar.openRequested.connect(self._open_output_dir)
        root.addWidget(self.bar)

    # ================================================================== UI helpers
    def _update_width_visible(self, *_args) -> None:
        self.width_row.setVisible(self.width_combo.currentData() == "custom")

    def _on_busy(self, busy: bool) -> None:
        self.bar.set_running(busy)
        if busy:
            self.bar.set_open_enabled(False)

    def _on_progress(self, pct: float) -> None:
        if pct >= 0:
            self.bar.set_progress(pct)

    def _on_status(self, text: str, error: bool) -> None:
        self.bar.set_status(text, error)

    def _on_output(self, folder: str) -> None:
        self._last_output_dir = folder
        self.bar.set_open_enabled(True)

    def _open_output_dir(self) -> None:
        if self._last_output_dir and os.path.isdir(self._last_output_dir):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._last_output_dir))
        else:
            QMessageBox.information(self, "打开输出目录", "还没有已完成的输出目录。")

    @staticmethod
    def _set_invalid(edit: QLineEdit, invalid: bool) -> None:
        if bool(edit.property("invalid")) != invalid:
            edit.setProperty("invalid", invalid)
            repolish(edit)

    # ================================================================== start
    def _start(self) -> None:
        if self.runner.is_busy():
            return
        paths = self.files.paths()
        if not paths:
            QMessageBox.information(self, "视频转 GIF", "请先添加至少一个视频文件。")
            return

        start_s = 0.0
        duration_s = 0.0
        try:
            start_s = parse_time_to_seconds(self.start_edit.text())
            self._set_invalid(self.start_edit, False)
        except (ValueError, TypeError):
            self._set_invalid(self.start_edit, True)
            QMessageBox.warning(self, "视频转 GIF", "起始时间格式无效，请输入 00:00:05 或秒数。")
            return
        try:
            duration_s = parse_time_to_seconds(self.duration_edit.text())
            self._set_invalid(self.duration_edit, False)
        except (ValueError, TypeError):
            self._set_invalid(self.duration_edit, True)
            QMessageBox.warning(self, "视频转 GIF", "持续时长格式无效，请输入秒数。")
            return

        width_mode = str(self.width_combo.currentData())
        if width_mode == "custom":
            width = int(self.width_spin.value())
        elif width_mode == "original":
            width = 0
        else:
            width = int(width_mode)

        out_dir = self.output.resolve(os.path.dirname(paths[0]), self)
        if not out_dir:
            return

        fps_value = int(self.fps_spin.value())
        loop_infinite = bool(self.loop_check.isChecked())
        colors_value = int(self.colors_spin.value())
        dither_value = str(self.dither_combo.currentData() or "sierra2_4a")
        temp_dir = str(ensure_temp_dir() / f"gif_{uuid.uuid4().hex[:8]}")
        plans = []
        for path in paths:
            try:
                info = self.tools.probe(path)
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "视频转 GIF", f"无法解析文件：{os.path.basename(path)}\n{exc}")
                return
            if not info.has_video:
                QMessageBox.warning(self, "视频转 GIF", f"文件不包含视频画面：{os.path.basename(path)}")
                return
            stem = os.path.splitext(os.path.basename(path))[0]
            candidate = os.path.join(out_dir, f"{stem}.gif")
            idx = 1
            while os.path.exists(candidate):
                candidate = os.path.join(out_dir, f"{stem} ({idx}).gif")
                idx += 1
            resolved_width = width if width > 0 else (info.width or 480)
            plan = plan_gif(
                path, candidate, start_s, duration_s, fps_value, resolved_width, loop_infinite,
                self.tools, info, colors=colors_value, dither=dither_value,
            )
            plans.append(plan)

        self.runner.start(plans, "正在生成 GIF")

    # ================================================================== lifecycle
    def is_busy(self) -> bool:
        return self.runner.is_busy()

    def shutdown(self) -> None:
        self.runner.shutdown()
