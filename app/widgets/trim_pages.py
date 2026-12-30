"""Video trimming (preview timeline) and audio trimming (waveform + region mute + audition) pages."""

from __future__ import annotations

import os
import subprocess
import time
from typing import Optional

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from audio_tools import AudioToolCancelled, clock, find_audio_stream, audio_stream_description
from formats import (
    ALL_FORMATS,
    AUDIO_CODECS,
    AUDIO_EXTENSIONS,
    AUDIO_FORMAT_KEYS,
    PARAMETER_AUDIO_BITRATES,
    PARAMETER_SAMPLE_RATES,
    VIDEO_EXTENSIONS,
    VIDEO_FORMAT_KEYS,
)
from icons import apply_icon
from models import MediaInfo, format_duration
from paths import ensure_temp_dir
from tasks import CallableWorker, PlanRunController
from theme import palette as theme_palette
from trim_tools import (
    AudioTrimOptions,
    compute_waveform,
    extract_frame_png,
    find_ffplay,
    make_audio_preview_wav,
    plan_trim_audio,
    plan_trim_video,
    sanitize_filename,
    start_audio_playback,
    stop_audio_playback,
)
from widgets.trim_widgets import RangeTimeline, WaveformWidget
from widgets.common import (
    Card,
    ComboBox,
    Divider,
    DoubleSpinBox,
    OutputDirRow,
    SpinBox,
    TaskControlBar,
    field_row,
    repolish,
    set_role,
)
from widgets.drop_area import DropArea

VIDEO_TRIM_EXTS = VIDEO_EXTENSIONS - {".gif"}
AUDIO_TRIM_EXTS = AUDIO_EXTENSIONS | VIDEO_EXTENSIONS

try:  # Windows only audio audition
    import winsound  # type: ignore
except Exception:  # pragma: no cover
    winsound = None  # type: ignore

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def _unique_path(folder: str, stem: str, ext: str) -> str:
    candidate = os.path.join(folder, f"{stem}.{ext}")
    idx = 1
    while os.path.exists(candidate):
        candidate = os.path.join(folder, f"{stem} ({idx}).{ext}")
        idx += 1
    return candidate


def _resolve_output_path(folder: str, name_text: str, default_stem: str, ext: str, policy: str) -> Optional[str]:
    stem = sanitize_filename(name_text, default_stem)
    if stem.lower().endswith("." + ext):
        stem = sanitize_filename(stem[: -(len(ext) + 1)], default_stem)
    plain = os.path.join(folder, f"{stem}.{ext}")
    if policy == "skip" and os.path.exists(plain):
        QMessageBox.information(None, "保存位置", "已存在同名输出文件，按「跳过已存在文件」设置跳过。")
        return None
    if policy == "rename":
        return _unique_path(folder, stem, ext)
    return plain


def _ext_filter(exts) -> str:
    patterns = " ".join("*" + ext for ext in sorted(exts))
    return f"支持的文件 ({patterns});;所有文件 (*.*)"


# ====================================================================== custom painting widgets


class LegacyRangeTimeline(QWidget):
    """(legacy unused) Trim timeline with draggable start/end handles and a playhead."""

    rangeChanged = Signal(float, float)
    seeked = Signal(float)

    def __init__(self, theme: str = "dark", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._pal = theme_palette(theme)
        self.duration = 0.0
        self.start = 0.0
        self.end = 0.0
        self.playhead = 0.0
        self._drag: Optional[str] = None
        self.setMinimumHeight(64)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._margin = 14

    def set_duration(self, duration: float) -> None:
        self.duration = max(0.0, float(duration or 0.0))
        self.start = 0.0
        self.end = self.duration
        self.playhead = 0.0
        self.update()

    def set_range(self, start: float, end: float) -> None:
        if self.duration <= 0:
            self.start = max(0.0, start)
            self.end = max(self.start, end)
        else:
            self.start = max(0.0, min(start, self.duration))
            self.end = max(self.start, min(end, self.duration))
        self.update()

    def set_playhead(self, value: float) -> None:
        if self.duration > 0:
            value = max(0.0, min(self.duration, value))
        self.playhead = max(0.0, value)
        self.update()

    def _x_for_time(self, value: float) -> float:
        width = max(1.0, self.width() - 2 * self._margin)
        if self.duration <= 0:
            return self._margin
        return self._margin + width * max(0.0, min(self.duration, value)) / self.duration

    def _time_for_x(self, x: float) -> float:
        width = max(1.0, self.width() - 2 * self._margin)
        if self.duration <= 0:
            return 0.0
        return max(0.0, min(1.0, (x - self._margin) / width)) * self.duration

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0, 2, self.width(), self.height() - 4)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self._pal["surface2"]))
        painter.drawRoundedRect(rect, 8, 8)

        track_y = 22.0
        track_h = 8.0
        left = self._x_for_time(0.0)
        right = self._x_for_time(self.duration)
        # track line
        painter.setBrush(QColor(self._pal["border"]))
        painter.drawRoundedRect(QRectF(left, track_y, max(1.0, right - left), track_h), 4, 4)
        # kept range
        if self.duration > 0:
            sx = self._x_for_time(self.start)
            ex = self._x_for_time(self.end)
            accent = QColor(self._pal["accent"])
            sel = QColor(accent)
            sel.setAlpha(170)
            painter.setBrush(sel)
            painter.drawRoundedRect(QRectF(sx, track_y, max(2.0, ex - sx), track_h), 4, 4)
            # handles
            painter.setBrush(QColor(self._pal["accent"]))
            for hx in (sx, ex):
                painter.drawEllipse(QPointF(hx, track_y + track_h / 2), 7, 7)
                painter.setBrush(QColor(self._pal["surface"]))
                painter.drawEllipse(QPointF(hx, track_y + track_h / 2), 2.5, 2.5)
                painter.setBrush(QColor(self._pal["accent"]))
            # playhead
            px = self._x_for_time(self.playhead)
            pen = QPen(QColor(self._pal["text"]))
            pen.setWidth(2)
            painter.setPen(pen)
            painter.drawLine(QPointF(px, track_y - 6), QPointF(px, self.height() - 8))
            # labels
            painter.setPen(QColor(self._pal["text_muted"]))
            font = painter.font()
            font.setPointSize(8)
            painter.setFont(font)
            fm = painter.fontMetrics()
            labels = [("0:00", self._x_for_time(0)), (clock(self.duration), self._x_for_time(self.duration))]
            for text, lx in labels:
                tw = fm.horizontalAdvance(text)
                tx = lx - tw / 2 if lx > self.width() / 2 else lx
                tx = max(2.0, min(self.width() - tw - 2, tx))
                painter.drawText(QPointF(tx, self.height() - 8), text)
        painter.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self.duration <= 0 or event.button() != Qt.MouseButton.LeftButton:
            return
        x = event.position().x()
        sx = self._x_for_time(self.start)
        ex = self._x_for_time(self.end)
        if abs(x - sx) <= 9:
            self._drag = "start"
        elif abs(x - ex) <= 9:
            self._drag = "end"
        else:
            self._drag = "seek"
            self.playhead = self._time_for_x(x)
            self.update()
            self.seeked.emit(self.playhead)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self.duration <= 0 or self._drag is None:
            return
        x = event.position().x()
        t = self._time_for_x(x)
        if self._drag == "start":
            new_start = max(0.0, min(t, max(0.0, self.end - 0.05)))
            if new_start != self.start:
                self.start = new_start
                self.update()
                self.rangeChanged.emit(self.start, self.end)
        elif self._drag == "end":
            new_end = min(self.duration, max(t, min(self.duration, self.start + 0.05)))
            if new_end != self.end:
                self.end = new_end
                self.update()
                self.rangeChanged.emit(self.start, self.end)
        else:
            new_t = t
            if new_t != self.playhead:
                self.playhead = new_t
                self.update()
                self.seeked.emit(self.playhead)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag = None


class LegacyWaveformWidget(QWidget):
    """(legacy unused) Audio waveform with selection drag, trim shading and mute regions."""

    selectionChanged = Signal(float, float)

    def __init__(self, theme: str = "dark", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._pal = theme_palette(theme)
        self.duration = 0.0
        self.envelope: list[float] = []
        self.trim_start = 0.0
        self.trim_end = 0.0
        self.mute_regions: list[tuple[float, float]] = []
        self.selection: Optional[tuple[float, float]] = None
        self._drag_anchor: Optional[float] = None
        self.setMinimumHeight(210)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._margin = 10

    def set_data(self, duration: float, envelope: list[float]) -> None:
        self.duration = max(0.0, duration)
        self.envelope = list(envelope)
        self.update()

    def set_trim(self, start: float, end: float) -> None:
        self.trim_start = max(0.0, start)
        self.trim_end = max(self.trim_start, end)
        self.update()

    def set_mute_regions(self, regions: list[tuple[float, float]]) -> None:
        self.mute_regions = list(regions)
        self.update()

    def set_selection(self, selection: Optional[tuple[float, float]]) -> None:
        self.selection = selection
        self.update()

    def _x_for_time(self, value: float) -> float:
        width = max(1.0, self.width() - 2 * self._margin)
        if self.duration <= 0:
            return self._margin
        return self._margin + width * max(0.0, min(self.duration, value)) / self.duration

    def _time_for_x(self, x: float) -> float:
        width = max(1.0, self.width() - 2 * self._margin)
        if self.duration <= 0:
            return 0.0
        return max(0.0, min(1.0, (x - self._margin) / width)) * self.duration

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0, 0, self.width(), self.height())
        painter.setPen(QPen(QColor(self._pal["border_soft"])))
        painter.setBrush(QColor(self._pal["input_bg"]))
        painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)

        margin = self._margin
        draw_rect = QRectF(margin, 10, max(1.0, self.width() - 2 * margin), self.height() - 28)
        mid_y = draw_rect.center().y()
        max_half = max(1.0, draw_rect.height() / 2 - 2)

        accent = QColor(self._pal["accent"])
        wave_color = QColor(self._pal["text_muted"])
        wave_color.setAlpha(200)
        if self.envelope:
            n = len(self.envelope)
            bar_w = draw_rect.width() / n
            painter.setPen(QPen(wave_color, max(1.0, bar_w * 0.7)))
            for i, value in enumerate(self.envelope):
                x = draw_rect.left() + (i + 0.5) * bar_w
                half = max(1.0, value * max_half)
                painter.drawLine(QPointF(x, mid_y - half), QPointF(x, mid_y + half))
        else:
            painter.setPen(QColor(self._pal["text_muted"]))
            painter.drawText(draw_rect, Qt.AlignmentFlag.AlignCenter, "选择音频文件后显示波形")

        # dim outside trimmed range
        if self.duration > 0:
            shade = QColor(self._pal["bg"])
            shade.setAlpha(150)
            painter.setPen(Qt.PenStyle.NoPen)
            sx = self._x_for_time(self.trim_start)
            ex = self._x_for_time(self.trim_end)
            if sx > draw_rect.left():
                painter.setBrush(shade)
                painter.drawRect(QRectF(draw_rect.left(), draw_rect.top(), sx - draw_rect.left(), draw_rect.height()))
            if ex < draw_rect.right():
                painter.setBrush(shade)
                painter.drawRect(QRectF(ex, draw_rect.top(), draw_rect.right() - ex, draw_rect.height()))

            # muted regions in red
            red = QColor("#FF5C5C")
            red_fill = QColor(red)
            red_fill.setAlpha(90)
            for m_start, m_end in self.mute_regions:
                mx1 = self._x_for_time(max(m_start, 0.0))
                mx2 = self._x_for_time(min(m_end, self.duration))
                if mx2 > mx1:
                    painter.setBrush(red_fill)
                    painter.setPen(QPen(red, 1.2))
                    painter.drawRect(QRectF(mx1, draw_rect.top(), mx2 - mx1, draw_rect.height()))
            # mute labels
            painter.setPen(QColor("#FFB0B0"))
            font = painter.font()
            font.setPointSize(8)
            painter.setFont(font)
            for m_start, m_end in self.mute_regions:
                mx1 = self._x_for_time(max(m_start, 0.0))
                if 0 <= mx1 <= self.width():
                    painter.drawText(QPointF(mx1 + 4, draw_rect.bottom() - 4), "静音")

            # selection highlight
            if self.selection is not None:
                a, b = self.selection
                sel1 = self._x_for_time(min(a, b))
                sel2 = self._x_for_time(max(a, b))
                fill = QColor(accent)
                fill.setAlpha(55)
                painter.setBrush(fill)
                painter.setPen(QPen(accent, 1.5))
                painter.drawRect(QRectF(sel1, draw_rect.top(), max(1.0, sel2 - sel1), draw_rect.height()))

            # time labels
            painter.setPen(QColor(self._pal["text_muted"]))
            painter.drawText(QPointF(margin, self.height() - 8), "0:00")
            end_text = clock(self.duration)
            tw = painter.fontMetrics().horizontalAdvance(end_text)
            painter.drawText(QPointF(self.width() - margin - tw, self.height() - 8), end_text)
        painter.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self.duration <= 0 or event.button() != Qt.MouseButton.LeftButton:
            return
        t = self._time_for_x(event.position().x())
        self._drag_anchor = t
        self.selection = (t, t)
        self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_anchor is None or self.duration <= 0:
            return
        t = self._time_for_x(event.position().x())
        self.selection = (self._drag_anchor, t)
        self.update()
        self.selectionChanged.emit(min(self._drag_anchor, t), max(self._drag_anchor, t))

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._drag_anchor is None or self.duration <= 0:
            return
        t = self._time_for_x(event.position().x())
        a, b = min(self._drag_anchor, t), max(self._drag_anchor, t)
        self._drag_anchor = None
        if b - a < 1e-4:
            self.selection = None
            self.update()
            self.selectionChanged.emit(0.0, 0.0)
        else:
            self.selection = (a, b)
            self.update()
            self.selectionChanged.emit(a, b)


class ImagePreviewLabel(QLabel):
    def __init__(self, theme: str = "dark", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._pix: Optional[QPixmap] = None
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumHeight(230)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        pal = theme_palette(theme)
        self.setStyleSheet(
            f"background-color: {pal['input_bg']}; border: 1px solid {pal['border_soft']};"
            f" border-radius: 10px; color: {pal['text_muted']};"
        )
        self.setText("选择视频后可预览画面，点击时间轴或拖动起点/终点圆点精确裁剪")

    def set_image(self, pix: QPixmap) -> None:
        self._pix = pix
        self._rescale()

    def clear_image(self, text: str = "") -> None:
        self._pix = None
        self.setText(text)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._rescale()

    def _rescale(self) -> None:
        if self._pix is None or self._pix.isNull():
            return
        target = self.size() - self.size() * 0.02
        scaled = self._pix.scaled(target, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.setPixmap(scaled)


# ====================================================================== video trim page


class VideoTrimPage(QWidget):
    def __init__(self, tools, settings, theme: str = "dark", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.tools = tools
        self.settings = settings
        self.theme = theme
        self.source_path = ""
        self.source_info: Optional[MediaInfo] = None
        self.duration = 0.0
        self.start_s = 0.0
        self.end_s = 0.0
        self._suppress = False
        self._frame_worker: Optional[CallableWorker] = None
        self._pending_frame_time: Optional[float] = None
        self._frame_timer = QTimer(self)
        self._frame_timer.setSingleShot(True)
        self._frame_timer.timeout.connect(self._start_frame_load)
        self._playing = False
        self._play_from = 0.0
        self._play_end = 0.0
        self._play_t0 = 0.0
        self._audio_procs = None
        self._play_timer = QTimer(self)
        self._play_timer.setInterval(70)
        self._play_timer.timeout.connect(self._play_tick)
        self._last_output_dir = ""
        self.runner = PlanRunController(tools, self)
        self.runner.busyChanged.connect(self._on_busy)
        self.runner.progressChanged.connect(self._on_progress)
        self.runner.statusChanged.connect(self._on_status)
        self.runner.outputAvailable.connect(self._on_output)
        self._build_ui()

    # ---------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        body = QHBoxLayout()
        body.setSpacing(14)
        left = QVBoxLayout()
        left.setSpacing(8)

        self.drop_area = DropArea(
            title="拖拽视频文件到此处，或点击选择视频文件",
            subtitle="像剪辑软件一样预览画面、拖动时间轴手柄精确裁剪片段，输出时重新编码以保证精确到帧",
            compact=True,
            theme=self.theme,
        )
        self.drop_area.setMaximumHeight(84)
        self.drop_area.filesDropped.connect(self._on_drop)
        self.drop_area.clicked.connect(self._pick_video)
        left.addWidget(self.drop_area)

        self.file_label = QLabel("尚未选择视频文件")
        self.file_label.setProperty("role", "muted")
        self.file_label.setWordWrap(True)
        left.addWidget(self.file_label)

        self.preview = ImagePreviewLabel(theme=self.theme)
        left.addWidget(self.preview, 1)

        self.timeline = RangeTimeline(theme=self.theme)
        self.timeline.rangeChanged.connect(self._on_timeline_range)
        self.timeline.seeked.connect(self._on_seek)
        left.addWidget(self.timeline)

        row1 = QHBoxLayout()
        row1.setSpacing(8)
        self.playhead_label = QLabel("当前画面：00:00.000")
        self.playhead_label.setProperty("role", "muted")
        row1.addWidget(self.playhead_label)
        row1.addStretch(1)
        self.set_start_btn = QPushButton("设为起点")
        self.set_start_btn.clicked.connect(lambda: self._set_from_playhead(True))
        row1.addWidget(self.set_start_btn)
        self.set_end_btn = QPushButton("设为终点")
        self.set_end_btn.clicked.connect(lambda: self._set_from_playhead(False))
        row1.addWidget(self.set_end_btn)
        self.play_btn = QPushButton("播放预览（空格）")
        self.play_btn.setToolTip("播放/停止（空格）")
        apply_icon(self.play_btn, "play", 14, self.theme, "text")
        self.play_btn.clicked.connect(self._toggle_preview_play)
        row1.addWidget(self.play_btn)
        self.stop_play_btn = QPushButton("停止预览")
        self.stop_play_btn.setProperty("role", "danger")
        self.stop_play_btn.clicked.connect(self._stop_preview_play)
        row1.addWidget(self.stop_play_btn)
        left.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(8)
        row2.addWidget(self._caption("裁剪起点", 60))
        self.start_spin = DoubleSpinBox()
        self.start_spin.setRange(0.0, 999999.0)
        self.start_spin.setDecimals(3)
        self.start_spin.setSingleStep(0.1)
        self.start_spin.setSuffix(" s")
        self.start_spin.valueChanged.connect(self._on_spin_changed)
        row2.addWidget(self.start_spin, 1)
        row2.addWidget(self._caption("裁剪终点", 60))
        self.end_spin = DoubleSpinBox()
        self.end_spin.setRange(0.0, 999999.0)
        self.end_spin.setDecimals(3)
        self.end_spin.setSingleStep(0.1)
        self.end_spin.setSuffix(" s")
        self.end_spin.valueChanged.connect(self._on_spin_changed)
        row2.addWidget(self.end_spin, 1)
        self.clip_duration_label = QLabel("片段时长：—")
        self.clip_duration_label.setProperty("role", "value")
        self.clip_duration_label.setMinimumWidth(128)
        row2.addWidget(self.clip_duration_label)
        left.addLayout(row2)

        hint = QLabel("操作：点击/拖动时间轴移动播放头；拖动起点/终点圆点或修改秒数精确裁剪；空格 = 播放/停止（画面上方实时预览 + 声音）；Ctrl+滚轮缩放时间轴、普通滚轮平移、双击时间轴重置缩放。")
        hint.setProperty("role", "muted")
        hint.setWordWrap(True)
        left.addWidget(hint)

        body.addLayout(left, 1)

        # right options
        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        right_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        right_scroll.setFixedWidth(336)
        card = Card(padding=14, spacing=8)
        title = QLabel("输出选项")
        title.setProperty("role", "sectionTitle")
        card.body().addWidget(title)
        card.body().addWidget(Divider())

        self.format_combo = ComboBox()
        for key in (k for k in VIDEO_FORMAT_KEYS if k != "gif"):
            spec = ALL_FORMATS[key]
            self.format_combo.addItem(spec.label, key)
            item = self.format_combo.model().item(self.format_combo.count() - 1)
            if item is not None:
                item.setToolTip(f"{spec.label} — {spec.desc}")
        card.body().addWidget(field_row("输出格式", self.format_combo))

        self.quality_combo = ComboBox()
        self.quality_combo.addItem("高质量（CRF 18）", "high")
        self.quality_combo.addItem("平衡（CRF 23）", "balanced")
        self.quality_combo.addItem("小体积（CRF 28）", "small")
        self.quality_combo.setCurrentIndex(1)
        card.body().addWidget(field_row("画质", self.quality_combo))

        self.output = OutputDirRow(self.theme, label_width=74)
        card.body().addWidget(self.output)

        self.name_edit = QLineEdit("trimmed")
        self.name_edit.setPlaceholderText("输出文件名（不含扩展名）")
        card.body().addWidget(field_row("文件名", self.name_edit))

        self.collision_combo = ComboBox()
        self.collision_combo.addItem("自动重命名（保留已有文件）", "rename")
        self.collision_combo.addItem("覆盖已有文件", "overwrite")
        self.collision_combo.addItem("跳过已存在文件", "skip")
        card.body().addWidget(field_row("同名文件", self.collision_combo))

        note = QLabel("裁剪会精确到帧并重新编码画面与音频（格式与参数按输出格式默认设置）。")
        note.setProperty("role", "muted")
        note.setWordWrap(True)
        card.body().addWidget(note)
        card.body().addStretch(1)
        right_scroll.setWidget(card)
        body.addWidget(right_scroll, 0)

        root.addLayout(body, 1)

        self.bar = TaskControlBar("开始裁剪视频", self.theme)
        self.bar.startRequested.connect(self._start_trim)
        self.bar.cancelRequested.connect(self.runner.cancel)
        self.bar.openRequested.connect(self._open_output_dir)
        root.addWidget(self.bar)

        for btn in self.findChildren(QPushButton):
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._set_controls_enabled(False)
        self._update_play_buttons()

    @staticmethod
    def _caption(text: str, width: int = 64) -> QLabel:
        label = QLabel(text)
        label.setProperty("role", "fieldLabel")
        label.setFixedWidth(width)
        return label

    def _set_controls_enabled(self, enabled: bool) -> None:
        for widget in (
            self.timeline, self.start_spin, self.end_spin, self.set_start_btn, self.set_end_btn,
            self.play_btn, self.stop_play_btn,
        ):
            widget.setEnabled(enabled)
        self.bar.start_btn.setEnabled(enabled and not self.runner.is_busy() and self.source_info is not None)
        if hasattr(self, "play_btn"):
            self._update_play_buttons()

    # ---------------------------------------------------------------- loading
    def _pick_video(self) -> None:
        if self.runner.is_busy():
            return
        start_dir = os.path.dirname(self.source_path) if self.source_path else ""
        path, _ = QFileDialog.getOpenFileName(self, "选择要裁剪的视频", start_dir, _ext_filter(VIDEO_TRIM_EXTS))
        if path:
            self._load_video(path)

    def _on_drop(self, paths: list[str]) -> None:
        if self.runner.is_busy():
            return
        if len(paths) != 1 or not os.path.isfile(paths[0]):
            QMessageBox.warning(self, "视频裁剪", "请一次拖入一个视频文件。")
            return
        self._load_video(paths[0])

    def _load_video(self, path: str) -> None:
        try:
            info = self.tools.probe(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "视频裁剪", str(exc))
            return
        if not info.has_video:
            QMessageBox.warning(self, "视频裁剪", "该文件没有可预览/裁剪的画面流。")
            return
        self.source_path = path
        self.source_info = info
        self.duration = float(info.duration or 0.0)
        self.start_s = 0.0
        self.end_s = self.duration
        self._suppress = True
        self.start_spin.setRange(0.0, max(0.1, self.duration or 999999.0))
        self.end_spin.setRange(0.0, max(0.1, self.duration or 999999.0))
        self.start_spin.setValue(0.0)
        self.end_spin.setValue(self.duration)
        self._suppress = False
        self.timeline.set_duration(self.duration)
        self.timeline.set_range(self.start_s, self.end_s)
        self.timeline.set_playhead(0.0)
        self.playhead_label.setText("当前画面：00:00.000")
        name = os.path.basename(path)
        self.file_label.setText(
            f"已选择：{name} · {info.resolution_text} · 时长 {format_duration(self.duration)}"
            f"（{clock(self.duration)}）"
        )
        self.drop_area.title_label.setText(f"已选择：{name}（点击可重新选择）")
        self._update_clip_duration()
        self._set_controls_enabled(True)
        self.bar.set_status("已读取视频。拖动时间轴或修改起止时间后点击「开始裁剪视频」。", False)
        self._request_frame(0.0, delay_ms=10)

    # ---------------------------------------------------------------- preview / timeline
    def _on_timeline_range(self, start: float, end: float) -> None:
        self.start_s = start
        self.end_s = end
        self._suppress = True
        self.start_spin.setValue(start)
        self.end_spin.setValue(end)
        self._suppress = False
        self._update_clip_duration()

    def _on_spin_changed(self, *_args) -> None:
        if self._suppress:
            return
        start = float(self.start_spin.value())
        end = float(self.end_spin.value())
        if end <= start:
            self.bar.set_status("结束时间必须大于起始时间。", True)
            return
        self.start_s = start
        self.end_s = end
        self.timeline.set_range(start, end)
        self._update_clip_duration()

    def _update_clip_duration(self) -> None:
        delta = max(0.0, self.end_s - self.start_s)
        self.clip_duration_label.setText(f"片段时长：{clock(delta)}")

    def _on_seek(self, value: float, fast: bool = False) -> None:
        self.playhead_label.setText(f"当前画面：{clock(value)}")
        self._request_frame(value, delay_ms=15 if fast else 130)

    def _set_from_playhead(self, as_start: bool) -> None:
        if self.source_info is None or self.duration <= 0:
            return
        t = float(self.timeline.playhead)
        if as_start:
            if t >= self.end_s - 0.05:
                self.bar.set_status("起点必须早于终点至少 0.05 秒。", True)
                return
            self.start_s = t
            self.timeline.set_range(t, self.end_s)
            self._suppress = True
            self.start_spin.setValue(t)
            self._suppress = False
        else:
            if t <= self.start_s + 0.05:
                self.bar.set_status("终点必须晚于起点至少 0.05 秒。", True)
                return
            self.end_s = t
            self.timeline.set_range(self.start_s, t)
            self._suppress = True
            self.end_spin.setValue(t)
            self._suppress = False
        self._update_clip_duration()
        self._request_frame(t, delay_ms=10)

    def _request_frame(self, time_s: float, delay_ms: int = 130) -> None:
        if not self.source_path:
            return
        self._pending_frame_time = max(0.0, float(time_s))
        self._frame_timer.start(delay_ms)

    def _start_frame_load(self) -> None:
        if self._frame_worker is not None or not self.source_path:
            return
        if self._pending_frame_time is None:
            return
        time_s = self._pending_frame_time
        self._pending_frame_time = None
        path = self.source_path
        worker = CallableWorker(lambda ev: extract_frame_png(self.tools, path, time_s, width=560))
        worker.succeeded.connect(self._on_frame_loaded)
        worker.failed.connect(lambda _msg: self._detach_frame_worker())
        worker.canceled.connect(self._detach_frame_worker)
        self._frame_worker = worker
        worker.start()

    def _detach_frame_worker(self) -> None:
        worker = self._frame_worker
        self._frame_worker = None
        if worker is not None:
            worker.wait(300)
            worker.deleteLater()
        if self._pending_frame_time is not None:
            self._frame_timer.start(10)

    def _on_frame_loaded(self, raw) -> None:
        self._detach_frame_worker()
        if not raw:
            return
        pix = QPixmap()
        if pix.loadFromData(raw):
            self.preview.set_image(pix)

    # ---------------------------------------------------------------- playback preview (in-app frames + live audio)
    def _is_playing(self) -> bool:
        return bool(getattr(self, "_playing", False))

    def _update_play_buttons(self) -> None:
        if not hasattr(self, "play_btn"):
            return
        self.play_btn.setText("停止预览（空格）" if self._is_playing() else "播放预览（空格）")
        self.stop_play_btn.setEnabled(self._is_playing())

    def _toggle_preview_play(self) -> None:
        if self._is_playing():
            self._stop_preview_play()
            return
        if not self.source_path or self.source_info is None:
            QMessageBox.information(self, "视频裁剪", "请先选择视频文件。")
            return
        if self.end_s - self.start_s < 0.05:
            QMessageBox.warning(self, "视频裁剪", "裁剪片段太短，无法预览。")
            return
        self._stop_preview_play()
        current = float(self.timeline.playhead)
        play_from = current if self.start_s <= current < self.end_s - 0.02 else self.start_s
        self._play_from = play_from
        self._play_end = self.end_s
        self._play_t0 = time.monotonic()
        self._playing = True
        self._audio_procs = None
        audio_ok = False
        ffplay = find_ffplay(self.tools)
        if self.source_info.has_audio:
            if ffplay:
                procs = start_audio_playback(self.tools, ffplay, self.source_path, play_from, self.end_s, [])
                if procs is not None:
                    self._audio_procs = procs
                    audio_ok = True
            if not audio_ok:
                self.bar.set_status("正在播放画面预览（未找到 ffplay，暂无声音）… 空格停止", False)
            else:
                self.bar.set_status("正在播放预览（画面 + 声音）… 空格或「停止预览」停止", False)
        else:
            self.bar.set_status("正在播放画面预览（该视频无音轨）… 空格停止", False)
        self.timeline.setFocus()
        self._play_timer.start()
        self._update_play_buttons()

    def _play_tick(self) -> None:
        if not self._is_playing():
            return
        elapsed = max(0.0, time.monotonic() - self._play_t0)
        t = self._play_from + elapsed
        if t >= self._play_end:
            self.timeline.set_playhead(self._play_end, ensure_visible=True)
            self._on_seek(self._play_end, fast=True)
            self._stop_preview_play(finished=True)
            return
        self.timeline.set_playhead(t, ensure_visible=True)
        self._on_seek(t, fast=True)

    def _stop_preview_play(self, finished: bool = False) -> None:
        was = self._is_playing()
        self._playing = False
        if hasattr(self, "_play_timer"):
            self._play_timer.stop()
        stop_audio_playback(getattr(self, "_audio_procs", None))
        self._audio_procs = None
        self._update_play_buttons()
        if was and hasattr(self, "bar"):
            self.bar.set_status("预览播放结束。" if finished else "已停止预览。", False)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Space:
            self._toggle_preview_play()
            event.accept()
            return
        super().keyPressEvent(event)

    # ---------------------------------------------------------------- export
    def _start_trim(self) -> None:
        if self.runner.is_busy() or self.source_info is None:
            return
        start = float(self.start_spin.value())
        end = float(self.end_spin.value())
        if end - start < 0.05:
            QMessageBox.warning(self, "视频裁剪", "请设置有效的裁剪范围（结束时间需大于起始时间至少 0.05 秒）。")
            return
        fmt_key = str(self.format_combo.currentData() or "mp4")
        spec = ALL_FORMATS[fmt_key]
        out_dir = self.output.resolve(os.path.dirname(self.source_path), self)
        if not out_dir:
            return
        default_stem = os.path.splitext(os.path.basename(self.source_path))[0] + "_trimmed"
        policy = str(self.collision_combo.currentData() or "rename")
        output_path = _resolve_output_path(out_dir, self.name_edit.text() or default_stem, default_stem, spec.ext, policy)
        if not output_path:
            return
        temp_dir = str(ensure_temp_dir() / f"trimv_{int(time.time() * 1000)}")
        try:
            plan = plan_trim_video(
                self.source_path, output_path, start, end, fmt_key,
                str(self.quality_combo.currentData() or "balanced"),
                self.tools, self.source_info, temp_dir,
            )
        except (ValueError, Exception) as exc:  # noqa: BLE001
            QMessageBox.warning(self, "视频裁剪", str(exc))
            return
        self._stop_preview_play()
        self.runner.start([plan], "正在裁剪视频")

    # ---------------------------------------------------------------- runner glue
    def _on_busy(self, busy: bool) -> None:
        self.bar.set_running(busy)
        if busy:
            self.bar.set_open_enabled(False)
        self._set_controls_enabled(self.source_info is not None and not busy)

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

    def is_busy(self) -> bool:
        return self.runner.is_busy() or self._is_playing()

    def shutdown(self) -> None:
        self._stop_preview_play()
        self._frame_timer.stop()
        if self._frame_worker is not None:
            self._frame_worker.cancel()
            self._frame_worker.wait(2000)
            self._frame_worker = None
        self.runner.shutdown()


# ====================================================================== audio trim page


class AudioTrimPage(QWidget):
    def __init__(self, tools, settings, theme: str = "dark", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.tools = tools
        self.settings = settings
        self.theme = theme
        self.source_path = ""
        self.source_info: Optional[MediaInfo] = None
        self.duration = 0.0
        self.envelope: list[float] = []
        self.trim_start = 0.0
        self.trim_end = 0.0
        self.mute_regions: list[tuple[float, float]] = []
        self.selection: Optional[tuple[float, float]] = None
        self._suppress = False
        self._wave_worker: Optional[CallableWorker] = None
        self._preview_worker: Optional[CallableWorker] = None
        self._preview_path = ""
        self._previewing = False
        self._playing = False
        self._play_from = 0.0
        self._play_end = 0.0
        self._play_t0 = 0.0
        self._audio_procs = None
        self._play_timer = QTimer(self)
        self._play_timer.setInterval(50)
        self._play_timer.timeout.connect(self._play_tick)
        self._last_output_dir = ""
        self.runner = PlanRunController(tools, self)
        self.runner.busyChanged.connect(self._on_busy)
        self.runner.progressChanged.connect(self._on_progress)
        self.runner.statusChanged.connect(self._on_status)
        self.runner.outputAvailable.connect(self._on_output)
        self._build_ui()

    # ---------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        body = QHBoxLayout()
        body.setSpacing(14)
        left = QVBoxLayout()
        left.setSpacing(8)

        self.drop_area = DropArea(
            title="拖拽音频（或视频）文件到此处，或点击选择文件",
            subtitle="显示音频波形：拖拽选择区域后可裁剪为片段或直接静音；支持试听当前裁剪与静音效果",
            compact=True,
            theme=self.theme,
        )
        self.drop_area.setMaximumHeight(84)
        self.drop_area.filesDropped.connect(self._on_drop)
        self.drop_area.clicked.connect(self._pick_audio)
        left.addWidget(self.drop_area)

        self.file_label = QLabel("尚未选择音频文件")
        self.file_label.setProperty("role", "muted")
        self.file_label.setWordWrap(True)
        left.addWidget(self.file_label)

        self.waveform = WaveformWidget(theme=self.theme)
        self.waveform.selectionChanged.connect(self._on_selection_changed)
        self.waveform.trimRangeChanged.connect(self._on_waveform_trim)
        self.waveform.seeked.connect(self._on_waveform_seek)
        left.addWidget(self.waveform, 1)

        action_row = QHBoxLayout()
        action_row.setSpacing(6)
        self.selection_label = QLabel("选区：未选择（在波形上按住左键拖动选择区域）")
        self.selection_label.setProperty("role", "muted")
        action_row.addWidget(self.selection_label, 1)
        self.trim_to_sel_btn = QPushButton("裁剪为选区")
        self.trim_to_sel_btn.clicked.connect(self._trim_to_selection)
        action_row.addWidget(self.trim_to_sel_btn)
        self.mute_sel_btn = QPushButton("静音选区")
        self.mute_sel_btn.clicked.connect(self._mute_selection)
        action_row.addWidget(self.mute_sel_btn)
        self.clear_sel_btn = QPushButton("清除选区")
        self.clear_sel_btn.clicked.connect(self._clear_selection)
        action_row.addWidget(self.clear_sel_btn)
        self.undo_mute_btn = QPushButton("撤销静音")
        self.undo_mute_btn.clicked.connect(self._undo_mute)
        action_row.addWidget(self.undo_mute_btn)
        self.clear_mute_btn = QPushButton("清除静音")
        self.clear_mute_btn.clicked.connect(self._clear_mute)
        action_row.addWidget(self.clear_mute_btn)
        left.addLayout(action_row)

        self.mute_label = QLabel("静音区间：无")
        self.mute_label.setProperty("role", "muted")
        self.mute_label.setWordWrap(True)
        left.addWidget(self.mute_label)

        row2 = QHBoxLayout()
        row2.setSpacing(8)
        row2.addWidget(self._caption("裁剪起点", 60))
        self.start_spin = DoubleSpinBox()
        self.start_spin.setRange(0.0, 999999.0)
        self.start_spin.setDecimals(3)
        self.start_spin.setSingleStep(0.1)
        self.start_spin.setSuffix(" s")
        self.start_spin.valueChanged.connect(self._on_spin_changed)
        row2.addWidget(self.start_spin, 1)
        row2.addWidget(self._caption("裁剪终点", 60))
        self.end_spin = DoubleSpinBox()
        self.end_spin.setRange(0.0, 999999.0)
        self.end_spin.setDecimals(3)
        self.end_spin.setSingleStep(0.1)
        self.end_spin.setSuffix(" s")
        self.end_spin.valueChanged.connect(self._on_spin_changed)
        row2.addWidget(self.end_spin, 1)
        self.clip_duration_label = QLabel("片段时长：—")
        self.clip_duration_label.setProperty("role", "value")
        self.clip_duration_label.setMinimumWidth(128)
        row2.addWidget(self.clip_duration_label)
        left.addLayout(row2)

        row3 = QHBoxLayout()
        row3.setSpacing(8)
        self.audition_btn = QPushButton("播放试听（空格）")
        self.audition_btn.setToolTip("播放/停止试听（空格），实时应用裁剪与静音")
        apply_icon(self.audition_btn, "play", 14, self.theme, "text")
        self.audition_btn.clicked.connect(self._toggle_audition)
        row3.addWidget(self.audition_btn)
        self.audition_stop_btn = QPushButton("停止试听")
        self.audition_stop_btn.setEnabled(False)
        self.audition_stop_btn.clicked.connect(self._stop_audition)
        row3.addWidget(self.audition_stop_btn)
        hint = QLabel("操作：波形上点击移动播放头、拖动裁剪/终点圆点精确调整；拖动波形选区后点「静音选区」或「裁剪为选区」；空格＝播放/停止试听（实时应用裁剪与静音）；Ctrl+滚轮缩放波形、普通滚轮平移、双击重置。")
        hint.setProperty("role", "muted")
        hint.setWordWrap(True)
        row3.addWidget(hint, 1)
        left.addLayout(row3)

        body.addLayout(left, 1)

        # right options
        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        right_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        right_scroll.setFixedWidth(336)
        card = Card(padding=14, spacing=8)
        title = QLabel("输出选项")
        title.setProperty("role", "sectionTitle")
        card.body().addWidget(title)
        card.body().addWidget(Divider())

        self.format_combo = ComboBox()
        for key in AUDIO_FORMAT_KEYS:
            spec = ALL_FORMATS[key]
            self.format_combo.addItem(spec.label, key)
            item = self.format_combo.model().item(self.format_combo.count() - 1)
            if item is not None:
                item.setToolTip(f"{spec.label} — {spec.desc}")
        self.format_combo.currentIndexChanged.connect(self._on_format_changed)
        card.body().addWidget(field_row("输出格式", self.format_combo))

        self.bitrate_combo = ComboBox()
        for value in PARAMETER_AUDIO_BITRATES:
            self.bitrate_combo.addItem(f"{value} kbps", str(value))
        idx = self.bitrate_combo.findData("192")
        if idx >= 0:
            self.bitrate_combo.setCurrentIndex(idx)
        card.body().addWidget(field_row("音频码率", self.bitrate_combo))

        self.sample_rate_combo = ComboBox()
        self.sample_rate_combo.addItem("原始采样率", "original")
        for rate in PARAMETER_SAMPLE_RATES:
            self.sample_rate_combo.addItem(f"{rate} Hz", str(rate))
        card.body().addWidget(field_row("采样率", self.sample_rate_combo))

        self.channels_combo = ComboBox()
        self.channels_combo.addItem("原始声道", "original")
        self.channels_combo.addItem("单声道 (Mono)", "mono")
        self.channels_combo.addItem("立体声 (Stereo)", "stereo")
        self.channels_combo.addItem("5.1 声道", "5.1")
        card.body().addWidget(field_row("声道", self.channels_combo))

        self.bit_depth_combo = ComboBox()
        self.bit_depth_combo.addItem("16 bit", 16)
        self.bit_depth_combo.addItem("24 bit", 24)
        card.body().addWidget(field_row("位深", self.bit_depth_combo))

        self.output = OutputDirRow(self.theme, label_width=74)
        card.body().addWidget(self.output)

        self.name_edit = QLineEdit("trimmed")
        self.name_edit.setPlaceholderText("输出文件名（不含扩展名）")
        card.body().addWidget(field_row("文件名", self.name_edit))

        self.collision_combo = ComboBox()
        self.collision_combo.addItem("自动重命名（保留已有文件）", "rename")
        self.collision_combo.addItem("覆盖已有文件", "overwrite")
        self.collision_combo.addItem("跳过已存在文件", "skip")
        card.body().addWidget(field_row("同名文件", self.collision_combo))

        note = QLabel("裁剪只保留起止时间范围；静音选区会把对应时段直接置为 0 音量（可添加多个静音区间）。")
        note.setProperty("role", "muted")
        note.setWordWrap(True)
        card.body().addWidget(note)
        card.body().addStretch(1)
        right_scroll.setWidget(card)
        body.addWidget(right_scroll, 0)

        root.addLayout(body, 1)

        self.bar = TaskControlBar("开始裁剪音频", self.theme)
        self.bar.startRequested.connect(self._start_trim)
        self.bar.cancelRequested.connect(self.runner.cancel)
        self.bar.openRequested.connect(self._open_output_dir)
        root.addWidget(self.bar)

        for btn in self.findChildren(QPushButton):
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._set_controls_enabled(False)
        self._update_audition_buttons()
        self._on_format_changed()

    @staticmethod
    def _caption(text: str, width: int = 64) -> QLabel:
        label = QLabel(text)
        label.setProperty("role", "fieldLabel")
        label.setFixedWidth(width)
        return label

    def _on_format_changed(self, *_args) -> None:
        fmt_key = str(self.format_combo.currentData() or "mp3")
        fmt = ALL_FORMATS.get(fmt_key) or ALL_FORMATS["mp3"]
        spec = AUDIO_CODECS.get(fmt.default_acodec)
        lossless = bool(spec and spec.lossless)
        self.bitrate_combo.setEnabled(not lossless)
        self.bit_depth_combo.setEnabled(lossless)

    def _set_controls_enabled(self, enabled: bool) -> None:
        for widget in (
            self.start_spin, self.end_spin, self.audition_btn, self.undo_mute_btn, self.clear_mute_btn,
        ):
            widget.setEnabled(enabled)
        has_sel = enabled and self.selection is not None
        self.trim_to_sel_btn.setEnabled(has_sel)
        self.mute_sel_btn.setEnabled(has_sel)
        self.clear_sel_btn.setEnabled(has_sel)
        self.bar.start_btn.setEnabled(enabled and self.source_info is not None and not self.runner.is_busy())
        if hasattr(self, "audition_btn"):
            self._update_audition_buttons()

    # ---------------------------------------------------------------- loading
    def _pick_audio(self) -> None:
        if self.runner.is_busy():
            return
        start_dir = os.path.dirname(self.source_path) if self.source_path else ""
        path, _ = QFileDialog.getOpenFileName(self, "选择要裁剪的音频", start_dir, _ext_filter(AUDIO_TRIM_EXTS))
        if path:
            self._load_audio(path)

    def _on_drop(self, paths: list[str]) -> None:
        if self.runner.is_busy():
            return
        if len(paths) != 1 or not os.path.isfile(paths[0]):
            QMessageBox.warning(self, "音频裁剪", "请一次拖入一个音频（或视频）文件。")
            return
        self._load_audio(paths[0])

    def _load_audio(self, path: str) -> None:
        self._stop_audition()
        try:
            info = self.tools.probe(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "音频裁剪", str(exc))
            return
        if find_audio_stream(info) is None:
            QMessageBox.warning(self, "音频裁剪", "该文件没有可裁剪的音轨。")
            return
        self.source_path = path
        self.source_info = info
        self.duration = float(info.duration or 0.0)
        self.envelope = []
        self.mute_regions = []
        self.selection = None
        self.trim_start = 0.0
        self.trim_end = self.duration
        self._suppress = True
        self.start_spin.setRange(0.0, max(0.1, self.duration or 999999.0))
        self.end_spin.setRange(0.0, max(0.1, self.duration or 999999.0))
        self.start_spin.setValue(0.0)
        self.end_spin.setValue(self.duration)
        self._suppress = False
        self.waveform.set_data(self.duration, [])
        self.waveform.set_trim(0.0, self.duration)
        self.waveform.set_mute_regions([])
        self.waveform.set_selection(None)
        self.waveform.set_playhead(0.0)
        self._update_selection_label()
        self._update_mute_label()
        self._update_clip_duration()
        name = os.path.basename(path)
        self.file_label.setText(f"已选择：{name} · {audio_stream_description(info)}")
        self.drop_area.title_label.setText(f"已选择：{name}（点击可重新选择）")
        self._set_controls_enabled(False)
        self.bar.set_status("正在读取音频波形…", False)

        if self._wave_worker is not None:
            self._wave_worker.cancel()
            self._wave_worker.wait(1000)
            self._wave_worker = None
        duration_hint = self.duration
        worker = CallableWorker(lambda ev: compute_waveform(self.tools, path, 800, ev, duration_hint))
        worker.succeeded.connect(self._on_waveform_done)
        worker.failed.connect(self._on_waveform_failed)
        worker.canceled.connect(lambda: None)
        self._wave_worker = worker
        worker.start()

    def _on_waveform_done(self, result) -> None:
        worker = self._wave_worker
        self._wave_worker = None
        if worker is not None:
            worker.wait(300)
            worker.deleteLater()
        envelope, duration = result
        self.envelope = list(envelope or [])
        if duration and duration > 0 and self.duration <= 0:
            self.duration = duration
        self.waveform.set_data(self.duration or duration, self.envelope)
        self.waveform.set_trim(self.trim_start, self.trim_end)
        self._set_controls_enabled(True)
        self.bar.set_status("已读取音频波形。在波形上拖动选择区域，可裁剪或静音。", False)

    def _on_waveform_failed(self, message: str) -> None:
        worker = self._wave_worker
        self._wave_worker = None
        if worker is not None:
            worker.wait(300)
            worker.deleteLater()
        self.bar.set_status("读取波形失败。", True)
        QMessageBox.warning(self, "音频裁剪", message or "读取波形失败。")

    # ---------------------------------------------------------------- selection / mute / trim
    def _update_clip_duration(self) -> None:
        delta = max(0.0, self.trim_end - self.trim_start)
        self.clip_duration_label.setText(f"片段时长：{clock(delta)}")

    def _update_selection_label(self) -> None:
        if self.selection is None:
            self.selection_label.setText("选区：未选择（在波形上按住左键拖动选择区域）")
        else:
            a, b = self.selection
            self.selection_label.setText(f"选区：{clock(a)} – {clock(b)}（时长 {clock(b - a)}）")
        self._set_controls_enabled(self.source_info is not None and not self.runner.is_busy())

    def _update_mute_label(self) -> None:
        if not self.mute_regions:
            self.mute_label.setText("静音区间：无")
        else:
            parts = [f"{clock(a)}–{clock(b)}" for a, b in self.mute_regions]
            self.mute_label.setText("静音区间：" + "；".join(parts))
        self._set_controls_enabled(self.source_info is not None and not self.runner.is_busy())

    def _on_selection_changed(self, a: float, b: float) -> None:
        if b - a < 1e-4:
            self.selection = None
        else:
            self.selection = (a, b)
        self._update_selection_label()

    def _trim_to_selection(self) -> None:
        if self.selection is None:
            return
        a, b = self.selection
        if b - a < 0.05:
            QMessageBox.information(self, "音频裁剪", "选区太短（至少约 0.05 秒）。")
            return
        self._stop_audition()
        self.trim_start = a
        self.trim_end = b
        self._suppress = True
        self.start_spin.setValue(a)
        self.end_spin.setValue(b)
        self._suppress = False
        self.waveform.set_trim(a, b)
        self._update_clip_duration()
        self.bar.set_status(f"已按选区设置裁剪范围：{clock(a)} – {clock(b)}", False)

    def _mute_selection(self) -> None:
        if self.selection is None:
            return
        a, b = self.selection
        if b - a < 0.02:
            QMessageBox.information(self, "音频裁剪", "选区太短（至少约 0.02 秒）。")
            return
        self._stop_audition()
        # merge with existing overlapping intervals
        regions = sorted([*self.mute_regions, (a, b)])
        merged: list[tuple[float, float]] = []
        for s, e in regions:
            if merged and s <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], e))
            else:
                merged.append((s, e))
        self.mute_regions = merged
        self.waveform.set_mute_regions(self.mute_regions)
        self._update_mute_label()
        self.bar.set_status(f"已将选区 {clock(a)} – {clock(b)} 设为静音。", False)

    def _clear_selection(self) -> None:
        self.selection = None
        self.waveform.set_selection(None)
        self._update_selection_label()

    def _undo_mute(self) -> None:
        if not self.mute_regions:
            return
        self._stop_audition()
        self.mute_regions.pop()
        self.waveform.set_mute_regions(self.mute_regions)
        self._update_mute_label()
        self.bar.set_status("已撤销最后一个静音区间。", False)

    def _clear_mute(self) -> None:
        if not self.mute_regions:
            return
        self._stop_audition()
        self.mute_regions = []
        self.waveform.set_mute_regions([])
        self._update_mute_label()
        self.bar.set_status("已清除全部静音区间。", False)

    def _on_spin_changed(self, *_args) -> None:
        if self._suppress:
            return
        start = float(self.start_spin.value())
        end = float(self.end_spin.value())
        if end <= start:
            self.bar.set_status("结束时间必须大于起始时间。", True)
            return
        self.trim_start = start
        self.trim_end = end
        self.waveform.set_trim(start, end)
        self._update_clip_duration()

    # ---------------------------------------------------------------- audition
    def _toggle_audition(self) -> None:
        if self._previewing:
            self._stop_audition()
            return
        if self.source_info is None:
            QMessageBox.information(self, "音频裁剪", "请先选择音频文件。")
            return
        if winsound is None:
            QMessageBox.warning(self, "音频裁剪", "当前系统不支持试听（仅支持 Windows）。")
            return
        if self.end_spin.value() - self.start_spin.value() < 0.05:
            QMessageBox.warning(self, "音频裁剪", "裁剪范围太短，无法试听。")
            return
        if self._preview_worker is not None:
            return
        start = float(self.start_spin.value())
        end = float(self.end_spin.value())
        path = self.source_path
        regions = list(self.mute_regions)
        preview_path = str(ensure_temp_dir() / f"audition_{int(time.time() * 1000)}.wav")
        self._preview_path = preview_path
        self.audition_btn.setEnabled(False)
        self.bar.set_status("正在生成试听音频…", False)
        worker = CallableWorker(lambda ev: make_audio_preview_wav(self.tools, path, start, end, regions, preview_path))
        worker.succeeded.connect(self._on_preview_ready)
        worker.failed.connect(self._on_preview_failed)
        worker.canceled.connect(lambda: self._detach_preview_worker())
        self._preview_worker = worker
        worker.start()

    def _detach_preview_worker(self) -> None:
        worker = self._preview_worker
        self._preview_worker = None
        if worker is not None:
            worker.wait(300)
            worker.deleteLater()
        self.audition_btn.setEnabled(self.source_info is not None and not self.runner.is_busy())

    def _on_preview_ready(self, _result) -> None:
        self._detach_preview_worker()
        if winsound is None or not self._preview_path or not os.path.isfile(self._preview_path):
            return
        try:
            winsound.PlaySound(
                self._preview_path,
                winsound.SND_FILENAME | winsound.SND_ASYNC,
            )
            self._previewing = True
            self.audition_stop_btn.setEnabled(True)
            self.bar.set_status("正在试听（可按「停止试听」结束）。", False)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "音频裁剪", f"无法播放试听音频：{exc}")

    def _on_preview_failed(self, message: str) -> None:
        self._detach_preview_worker()
        self.bar.set_status("生成试听失败。", True)
        QMessageBox.warning(self, "音频裁剪", message or "生成试听失败。")

    def _stop_audition(self) -> None:
        if winsound is not None:
            try:
                winsound.PlaySound(None, 0)
            except Exception:
                pass
        self._previewing = False
        if hasattr(self, "audition_stop_btn"):
            self.audition_stop_btn.setEnabled(False)

    # ---------------------------------------------------------------- export
    def _start_trim(self) -> None:
        if self.runner.is_busy() or self.source_info is None:
            return
        start = float(self.start_spin.value())
        end = float(self.end_spin.value())
        if end - start < 0.05:
            QMessageBox.warning(self, "音频裁剪", "请设置有效的裁剪范围（结束时间需大于起始时间至少 0.05 秒）。")
            return
        fmt_key = str(self.format_combo.currentData() or "mp3")
        spec = ALL_FORMATS[fmt_key]
        out_dir = self.output.resolve(os.path.dirname(self.source_path), self)
        if not out_dir:
            return
        default_stem = os.path.splitext(os.path.basename(self.source_path))[0] + "_trimmed"
        policy = str(self.collision_combo.currentData() or "rename")
        output_path = _resolve_output_path(out_dir, self.name_edit.text() or default_stem, default_stem, spec.ext, policy)
        if not output_path:
            return
        opts = AudioTrimOptions(
            target_format=fmt_key,
            audio_bitrate_kbps=int(self.bitrate_combo.currentData() or 192),
            sample_rate=str(self.sample_rate_combo.currentData() or "original"),
            channels=str(self.channels_combo.currentData() or "original"),
            bit_depth=24 if int(self.bit_depth_combo.currentData() or 16) == 24 else 16,
        )
        temp_dir = str(ensure_temp_dir() / f"trima_{int(time.time() * 1000)}")
        try:
            plan = plan_trim_audio(
                self.source_path, output_path, start, end, list(self.mute_regions),
                opts, self.tools, self.source_info, temp_dir,
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "音频裁剪", str(exc))
            return
        self._stop_audition()
        self.runner.start([plan], "正在裁剪音频")

    # ---------------------------------------------------------------- runner glue
    def _on_busy(self, busy: bool) -> None:
        self.bar.set_running(busy)
        if busy:
            self.bar.set_open_enabled(False)
        self._set_controls_enabled(self.source_info is not None and not busy)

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

    # ---------------------------------------------------------------- direct playback (live audio + playhead)
    def _update_audition_buttons(self) -> None:
        if not hasattr(self, "audition_btn"):
            return
        self.audition_btn.setText("停止试听（空格）" if self._playing else "播放试听（空格）")
        self.audition_stop_btn.setEnabled(self._playing)

    def _toggle_audition(self) -> None:
        if self._playing:
            self._stop_audition()
            return
        if self.source_info is None:
            QMessageBox.information(self, "音频裁剪", "请先选择音频文件。")
            return
        if self.trim_end - self.trim_start < 0.05:
            QMessageBox.warning(self, "音频裁剪", "裁剪范围太短，无法试听。")
            return
        self._stop_audition()
        current = float(self.waveform.playhead)
        play_from = current if self.trim_start <= current < self.trim_end - 0.02 else self.trim_start
        self._play_from = play_from
        self._play_end = self.trim_end
        self._play_t0 = time.monotonic()
        self._audio_procs = None
        ffplay = find_ffplay(self.tools)
        audio_ok = False
        if ffplay:
            procs = start_audio_playback(
                self.tools, ffplay, self.source_path, play_from, self.trim_end, list(self.mute_regions)
            )
            if procs is not None:
                self._audio_procs = procs
                audio_ok = True
        self._playing = True
        if audio_ok:
            self.bar.set_status("正在试听（实时应用裁剪与静音）… 空格或「停止试听」停止", False)
        else:
            self.bar.set_status("未找到 ffplay，仅显示播放位置（无声音）；请确认 FFmpeg 目录含 ffplay.exe。", False)
        self.waveform.setFocus()
        self._play_timer.start()
        self._update_audition_buttons()

    def _play_tick(self) -> None:
        if not self._playing:
            return
        elapsed = max(0.0, time.monotonic() - self._play_t0)
        t = self._play_from + elapsed
        if t >= self._play_end:
            self.waveform.set_playhead(self._play_end, ensure_visible=True)
            self._stop_audition(finished=True)
            return
        self.waveform.set_playhead(t, ensure_visible=True)

    def _stop_audition(self, finished: bool = False) -> None:
        was = self._playing
        self._playing = False
        if hasattr(self, "_play_timer"):
            self._play_timer.stop()
        stop_audio_playback(getattr(self, "_audio_procs", None))
        self._audio_procs = None
        self._update_audition_buttons()
        if was and hasattr(self, "bar"):
            self.bar.set_status("试听结束。" if finished else "已停止试听。", False)

    def _on_waveform_trim(self, start: float, end: float) -> None:
        self.trim_start = start
        self.trim_end = end
        self._suppress = True
        self.start_spin.setValue(start)
        self.end_spin.setValue(end)
        self._suppress = False
        self._update_clip_duration()

    def _on_waveform_seek(self, value: float) -> None:
        self.waveform.set_playhead(value)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Space:
            self._toggle_audition()
            event.accept()
            return
        super().keyPressEvent(event)

    # ---------------------------------------------------------------- lifecycle
    def is_busy(self) -> bool:
        return self.runner.is_busy() or self._preview_worker is not None or self._playing

    def shutdown(self) -> None:
        self._stop_audition()
        for attr in ("_wave_worker", "_preview_worker"):
            worker = getattr(self, attr)
            if worker is not None:
                worker.cancel()
                worker.wait(2000)
                setattr(self, attr, None)
        self.runner.shutdown()
        if self._preview_path and os.path.isfile(self._preview_path):
            try:
                os.remove(self._preview_path)
            except OSError:
                pass
