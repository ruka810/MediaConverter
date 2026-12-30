"""Video frame capture page."""

from __future__ import annotations

import os
import uuid
from typing import Optional

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from command_builder import plan_frame
from formats import VIDEO_EXTENSIONS
from models import parse_time_to_seconds
from paths import ensure_temp_dir
from tasks import CallableWorker, PlanRunController
from trim_tools import extract_frame_png, sanitize_filename
from widgets.common import Card, ComboBox, Divider, OutputDirRow, Slider, SpinBox, TaskControlBar, field_row, repolish
from widgets.file_list import FileQueueList

FRAME_INPUT_EXTS = VIDEO_EXTENSIONS


class FramePage(QWidget):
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
            FRAME_INPUT_EXTS,
            theme=theme,
            drop_title="拖拽视频文件到此处，或点击添加",
            drop_subtitle="支持常见视频格式；每个视频按右侧时间点分别截取画面",
            allow_reorder=False,
        )
        top.addWidget(self.files, 1)

        card = Card(padding=14, spacing=8)
        t = QLabel("截帧参数")
        t.setProperty("role", "sectionTitle")
        card.body().addWidget(t)
        card.body().addWidget(Divider())

        self.time_edit = QLineEdit("00:00:01")
        self.time_edit.setPlaceholderText("如 5 或 00:00:05；多个时间点用逗号分隔：5, 10, 00:00:15")
        card.body().addWidget(field_row("时间点", self.time_edit))
        tip = QLabel("多个时间点用英文或中文逗号分隔")
        tip.setProperty("role", "muted")
        card.body().addWidget(tip)

        self.format_combo = ComboBox()
        self.format_combo.addItem("PNG（无损）", "png")
        self.format_combo.addItem("JPG（体积小）", "jpg")
        self.format_combo.currentIndexChanged.connect(self._update_quality_visible)
        card.body().addWidget(field_row("图片格式", self.format_combo))

        quality_widget = QWidget()
        q_lay = QHBoxLayout(quality_widget)
        q_lay.setContentsMargins(0, 0, 0, 0)
        q_lay.setSpacing(8)
        self.quality_slider = Slider(Qt.Orientation.Horizontal)
        self.quality_slider.setRange(10, 100)
        self.quality_slider.setValue(90)
        self.quality_slider.valueChanged.connect(self._on_quality_changed)
        self.quality_label = QLabel("90")
        self.quality_label.setProperty("role", "value")
        self.quality_label.setFixedWidth(30)
        self.quality_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        q_lay.addWidget(self.quality_slider, 1)
        q_lay.addWidget(self.quality_label)
        self.quality_row = field_row("JPG 质量", quality_widget)
        card.body().addWidget(self.quality_row)

        self.prefix_edit = QLineEdit("")
        self.prefix_edit.setPlaceholderText("可选：文件名前缀，如 shot_（输出：前缀+原名_时间.png）")
        card.body().addWidget(field_row("文件名前缀", self.prefix_edit))

        self.preview_btn = QPushButton("预览首帧")
        self.preview_btn.setToolTip("用队列中第一个视频和第一个时间点预览截取画面")
        self.preview_btn.clicked.connect(self._preview_frame)
        card.body().addWidget(self.preview_btn)

        self.output = OutputDirRow(theme)
        card.body().addWidget(self.output)
        card.body().addStretch(1)
        card.setFixedWidth(336)
        top.addWidget(card, 0)
        root.addLayout(top, 1)

        self.bar = TaskControlBar("开始截帧", theme)
        self.bar.startRequested.connect(self._start)
        self.bar.cancelRequested.connect(self.runner.cancel)
        self.bar.openRequested.connect(self._open_output_dir)
        root.addWidget(self.bar)

        self._update_quality_visible()

    # ================================================================== UI helpers
    def _update_quality_visible(self, *_args) -> None:
        self.quality_row.setVisible(self.format_combo.currentData() == "jpg")

    def _on_quality_changed(self, value: int) -> None:
        self.quality_label.setText(str(value))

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
    def _parse_times(self) -> Optional[list[float]]:
        text = self.time_edit.text().strip()
        if not text:
            self._set_invalid(self.time_edit, True)
            return None
        parts = [p.strip() for p in text.replace("，", ",").replace(";", ",").split(",") if p.strip()]
        if not parts:
            self._set_invalid(self.time_edit, True)
            return None
        times: list[float] = []
        for part in parts:
            try:
                times.append(parse_time_to_seconds(part))
            except (ValueError, TypeError):
                self._set_invalid(self.time_edit, True)
                return None
        self._set_invalid(self.time_edit, False)
        return times

    def _start(self) -> None:
        if self.runner.is_busy():
            return
        paths = self.files.paths()
        if not paths:
            QMessageBox.information(self, "视频截帧", "请先添加至少一个视频文件。")
            return
        times = self._parse_times()
        if times is None:
            QMessageBox.warning(self, "视频截帧", "时间点格式无效，请输入秒数或 HH:MM:SS，多个时间点用逗号分隔。")
            return
        image_format = str(self.format_combo.currentData())
        quality = int(self.quality_slider.value())
        out_dir = self.output.resolve(os.path.dirname(paths[0]), self)
        if not out_dir:
            return
        temp_dir = str(ensure_temp_dir() / f"frame_{uuid.uuid4().hex[:8]}")
        plans = []
        for path in paths:
            try:
                info = self.tools.probe(path)
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "视频截帧", f"无法解析文件：{os.path.basename(path)}\n{exc}")
                return
            if not info.has_video:
                QMessageBox.warning(self, "视频截帧", f"文件不包含视频画面：{os.path.basename(path)}")
                return
            prefix = self.prefix_edit.text().strip()
            raw_stem = os.path.splitext(os.path.basename(path))[0]
            stem = sanitize_filename(f"{prefix}{raw_stem}", raw_stem)
            for t in times:
                tag = f"{int(t)}s" if abs(t - int(t)) < 1e-6 else f"{t:.2f}".rstrip("0").rstrip(".") + "s"
                candidate = os.path.join(out_dir, f"{stem}_{tag}.{image_format}")
                idx = 1
                while os.path.exists(candidate):
                    candidate = os.path.join(out_dir, f"{stem}_{tag} ({idx}).{image_format}")
                    idx += 1
                plans.append(plan_frame(path, t, candidate, image_format, self.tools, quality))
        self.runner.start(plans, "正在截帧")

    def _preview_frame(self) -> None:
        paths = self.files.paths()
        if not paths:
            QMessageBox.information(self, "视频截帧", "请先添加至少一个视频文件。")
            return
        times = self._parse_times()
        if times is None:
            QMessageBox.warning(self, "视频截帧", "时间点格式无效，请输入秒数或 HH:MM:SS。")
            return
        self.preview_btn.setEnabled(False)
        t = times[0]
        path = paths[0]
        worker = CallableWorker(lambda ev: extract_frame_png(self.tools, path, t, width=720))
        worker.succeeded.connect(self._on_preview_loaded)
        worker.failed.connect(lambda _m: self._on_preview_failed())
        worker.canceled.connect(self._on_preview_failed)
        self._preview_worker = worker
        worker.start()

    def _on_preview_failed(self) -> None:
        worker = getattr(self, "_preview_worker", None)
        self._preview_worker = None
        if worker is not None:
            worker.wait(300)
            worker.deleteLater()
        self.preview_btn.setEnabled(True)
        QMessageBox.warning(self, "视频截帧", "无法生成预览画面。")

    def _on_preview_loaded(self, raw) -> None:
        worker = getattr(self, "_preview_worker", None)
        self._preview_worker = None
        if worker is not None:
            worker.wait(300)
            worker.deleteLater()
        self.preview_btn.setEnabled(True)
        if not raw:
            QMessageBox.warning(self, "视频截帧", "无法生成预览画面。")
            return
        from PySide6.QtGui import QPixmap
        pix = QPixmap()
        if not pix.loadFromData(raw):
            QMessageBox.warning(self, "视频截帧", "预览图片解码失败。")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("截帧预览")
        lay = QVBoxLayout(dialog)
        label = QLabel()
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setPixmap(pix.scaled(720, 480, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        lay.addWidget(label)
        close_btn = QPushButton("关闭")
        close_btn.setProperty("role", "primary")
        close_btn.clicked.connect(dialog.accept)
        lay.addWidget(close_btn, 0, Qt.AlignmentFlag.AlignRight)
        dialog.exec()

    # ================================================================== lifecycle
    def is_busy(self) -> bool:
        return self.runner.is_busy()

    def shutdown(self) -> None:
        self.runner.shutdown()
