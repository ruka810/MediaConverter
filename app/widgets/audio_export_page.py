"""High-precision audio export & video soundtrack replacement page."""

from __future__ import annotations

import os
from typing import Optional

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from audio_tools import (
    AUDIO_CODECS,
    AUDIO_PRESET_NAMES,
    AUDIO_PRESETS,
    DITHERS,
    DITHER_KEYS,
    EXPORT_MODES,
    GAIN_MODES,
    RESAMPLE_DEFAULTS,
    TAIL_MODES,
    AudioExportRequest,
    AudioToolError,
    Peak,
    ResampleSettings,
    SyncResult,
    audio_duration,
    audio_stream_description,
    clock,
    compute_sync,
    find_audio_stream,
    find_video_stream,
    measure_peaks,
    rate_label,
    stream_bit_depth,
    stream_channels,
    validate_settings,
    video_duration,
)
from icons import apply_icon
from models import MediaInfo
from tasks import AudioExportWorker, CallableWorker
from widgets.common import (
    Card,
    CollapsibleSection,
    ComboBox,
    Divider,
    DoubleSpinBox,
    OutputDirRow,
    SpinBox,
    TaskControlBar,
    field_label,
    field_row,
    row_widget,
    set_role,
)
from widgets.drop_area import DropArea

AUDIO_FILTER = "音频 (*.wav *.flac *.aif *.aiff *.m4a *.mp3 *.ogg *.opus);;所有文件 (*.*)"
VIDEO_FILTER = "视频 (*.mp4 *.mkv *.mov *.webm *.avi *.m4v);;所有文件 (*.*)"

PEAK_HINT = "按目标采样率测量真峰值。建议留约 1 dB 余量，减少转成整数音频时削波的风险。"
SKIP_PEAK_HINT = "已跳过测量。可保持音量，或手动填写增减的 dB。"
SYNC_HINT = "正值让声音延迟，负值让声音提前。"


class AudioExportPage(QWidget):
    def __init__(self, tools, settings, theme: str = "dark", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.tools = tools
        self.settings = settings
        self.theme = theme

        self.source_info: Optional[MediaInfo] = None
        self.video_info: Optional[MediaInfo] = None
        self._measured: Optional[tuple[str, ResampleSettings, Peak]] = None
        self._sync: Optional[SyncResult] = None
        self._last_output_dir = ""

        self._peak_worker: Optional[CallableWorker] = None
        self._sync_worker: Optional[CallableWorker] = None
        self._export_worker: Optional[AudioExportWorker] = None
        self._suppress = False

        self._build_ui()
        self._refresh_all()

    # ================================================================== build
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        header = QVBoxLayout()
        header.setSpacing(2)
        title = QLabel("音频导出与换轨")
        title.setProperty("role", "pageTitle")
        subtitle = QLabel("精准导出无损音频（采样率 / 位深 / 抖动 / 重采样）、检查峰值与建议音量，并用新音频替换视频音轨")
        subtitle.setProperty("role", "pageSub")
        header.addWidget(title)
        header.addWidget(subtitle)
        root.addLayout(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 6, 6)
        layout.setSpacing(10)
        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        layout.addWidget(self._build_source_card())
        layout.addWidget(self._build_format_card())
        layout.addWidget(self._build_peak_card())
        layout.addWidget(self._build_mode_card())
        layout.addWidget(self._build_output_card())
        layout.addStretch(1)

        self.bar = TaskControlBar("导出", self.theme)
        self.bar.startRequested.connect(self._start_export)
        self.bar.cancelRequested.connect(self._cancel_current)
        self.bar.openRequested.connect(self._open_output_dir)
        root.addWidget(self.bar)

    @staticmethod
    def _card_title(text: str) -> QLabel:
        label = QLabel(text)
        label.setProperty("role", "sectionTitle")
        return label

    @staticmethod
    def _muted(text: str = "", wrap: bool = True) -> QLabel:
        label = QLabel(text)
        label.setProperty("role", "muted")
        label.setWordWrap(wrap)
        return label

    def _build_source_card(self) -> Card:
        card = Card(padding=14, spacing=8)
        card.body().addWidget(self._card_title("1. 选择源音频"))
        card.body().addWidget(Divider())
        self.source_drop = DropArea(
            title="拖拽缩混音频到此处，或点击选择音频",
            subtitle="支持 WAV / FLAC / AIFF / M4A / MP3 / OGG / OPUS 等格式",
            compact=True,
            theme=self.theme,
        )
        self.source_drop.filesDropped.connect(self._on_source_drop)
        self.source_drop.clicked.connect(self._pick_source)
        card.body().addWidget(self.source_drop)
        self.source_info_label = self._muted("把缩混音频拖到上方输入框，或点击选择音频。")
        card.body().addWidget(self.source_info_label)
        return card

    def _build_format_card(self) -> Card:
        card = Card(padding=14, spacing=8)
        card.body().addWidget(self._card_title("2. 设置输出规格"))
        card.body().addWidget(Divider())

        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(field_label("输出规格", 72))
        self.preset_combo = ComboBox()
        for name in AUDIO_PRESET_NAMES:
            self.preset_combo.addItem(name, name)
        self.preset_combo.setCurrentIndex(self.preset_combo.findText("Hi-Res 96"))
        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)
        row.addWidget(self.preset_combo, 1)

        rate_caption = self._muted("目标 Hz", wrap=False)
        row.addWidget(rate_caption)
        self.rate_spin = SpinBox()
        self.rate_spin.setRange(8000, 192000)
        self.rate_spin.setSingleStep(100)
        self.rate_spin.setValue(96000)
        self.rate_spin.setSuffix(" Hz")
        self.rate_spin.setFixedWidth(122)
        self.rate_spin.valueChanged.connect(self._on_settings_changed)
        row.addWidget(self.rate_spin)

        bits_caption = self._muted("位深", wrap=False)
        row.addWidget(bits_caption)
        self.bits_combo = ComboBox()
        self.bits_combo.addItem("16 bit", 16)
        self.bits_combo.addItem("24 bit", 24)
        self.bits_combo.setCurrentIndex(1)
        self.bits_combo.setFixedWidth(88)
        self.bits_combo.currentIndexChanged.connect(self._on_settings_changed)
        row.addWidget(self.bits_combo)
        card.body().addLayout(row)

        self.detail_label = self._muted("")
        card.body().addWidget(self.detail_label)

        self.adv_section = CollapsibleSection("高级重采样设置", expanded=False)
        card.body().addWidget(self.adv_section)
        _states = self.settings.get("section_states", {})
        self.adv_section.set_expanded(bool(_states.get("audio_export_adv", False)) if isinstance(_states, dict) else False)
        self.adv_section.toggled.connect(self._on_adv_toggled)
        body = self.adv_section.body_layout

        self.filter_size_spin = SpinBox()
        self.filter_size_spin.setRange(4, 512)
        self.filter_size_spin.setValue(RESAMPLE_DEFAULTS[0])
        self.filter_size_spin.setToolTip("filter_size：滤波器长度。值较大通常处理更慢，默认 128。")
        self.filter_size_spin.valueChanged.connect(self._on_settings_changed)
        body.addWidget(field_row("滤波器长度 filter_size", self.filter_size_spin, 150))

        self.phase_shift_spin = SpinBox()
        self.phase_shift_spin.setRange(0, 16)
        self.phase_shift_spin.setValue(RESAMPLE_DEFAULTS[1])
        self.phase_shift_spin.setToolTip("phase_shift：控制相位表的上限（2 的该次方），默认 12。")
        self.phase_shift_spin.valueChanged.connect(self._on_settings_changed)
        body.addWidget(field_row("相位表 phase_shift", self.phase_shift_spin, 150))

        self.cutoff_spin = DoubleSpinBox()
        self.cutoff_spin.setRange(0.01, 1.0)
        self.cutoff_spin.setDecimals(3)
        self.cutoff_spin.setSingleStep(0.01)
        self.cutoff_spin.setValue(RESAMPLE_DEFAULTS[2])
        self.cutoff_spin.setToolTip("cutoff：滤波截止比例。数值越低，越早衰减频带边缘，默认 0.97。")
        self.cutoff_spin.valueChanged.connect(self._on_settings_changed)
        body.addWidget(field_row("滤波截止 cutoff", self.cutoff_spin, 150))

        self.dither_combo = ComboBox()
        for label in DITHER_KEYS:
            self.dither_combo.addItem(label, DITHERS[label])
        self.dither_combo.setToolTip("dither_method：转为整数位深时用微量噪声降低量化失真。")
        self.dither_combo.currentIndexChanged.connect(self._on_settings_changed)
        body.addWidget(field_row("抖动方式 dither_method", self.dither_combo, 150))

        derived_row = QHBoxLayout()
        derived_row.setSpacing(8)
        self.derived_label = self._muted("", wrap=False)
        derived_row.addWidget(self.derived_label, 1)
        self.reset_adv_btn = QPushButton("恢复默认")
        apply_icon(self.reset_adv_btn, "refresh", 14, self.theme, "muted")
        self.reset_adv_btn.setProperty("role", "ghost")
        self.reset_adv_btn.clicked.connect(self._reset_advanced)
        derived_row.addWidget(self.reset_adv_btn)
        body.addLayout(derived_row)
        return card

    def _build_peak_card(self) -> Card:
        card = Card(padding=14, spacing=8)
        card.body().addWidget(self._card_title("3. 检查峰值与设置音量"))
        card.body().addWidget(Divider())

        row = QHBoxLayout()
        row.setSpacing(8)
        self.analyze_check = QCheckBox("检查峰值")
        self.analyze_check.setChecked(True)
        self.analyze_check.toggled.connect(self._on_analyze_toggled)
        row.addWidget(self.analyze_check)

        self.peak_btn = QPushButton("现在检查")
        apply_icon(self.peak_btn, "refresh", 14, self.theme, "muted")
        self.peak_btn.clicked.connect(self._check_peak)
        row.addWidget(self.peak_btn)

        row.addSpacing(10)
        row.addWidget(self._muted("音量处理", wrap=False))
        self.gain_mode_combo = ComboBox()
        for label, data in GAIN_MODES:
            self.gain_mode_combo.addItem(label, data)
        self.gain_mode_combo.setCurrentIndex(self.gain_mode_combo.findData("recommended"))
        self.gain_mode_combo.currentIndexChanged.connect(self._refresh_controls)
        row.addWidget(self.gain_mode_combo)

        self.gain_spin = DoubleSpinBox()
        self.gain_spin.setRange(-60.0, 24.0)
        self.gain_spin.setSingleStep(0.5)
        self.gain_spin.setDecimals(1)
        self.gain_spin.setValue(0.0)
        self.gain_spin.setSuffix(" dB")
        self.gain_spin.setFixedWidth(104)
        self.gain_spin.valueChanged.connect(self._refresh_controls)
        row.addWidget(self.gain_spin)
        row.addStretch(1)
        card.body().addLayout(row)

        self.peak_info_label = self._muted(PEAK_HINT)
        card.body().addWidget(self.peak_info_label)
        return card

    def _build_mode_card(self) -> Card:
        card = Card(padding=14, spacing=8)
        card.body().addWidget(self._card_title("4. 选择导出方式"))
        card.body().addWidget(Divider())

        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(field_label("导出方式", 72))
        self.mode_combo = ComboBox()
        for label, data in EXPORT_MODES:
            self.mode_combo.addItem(label, data)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        row.addWidget(self.mode_combo)

        self.codec_combo = ComboBox()
        for codec in AUDIO_CODECS:
            self.codec_combo.addItem(codec, codec.lower())
        self.codec_combo.currentIndexChanged.connect(self._on_mode_changed)
        row.addWidget(self.codec_combo)

        self.keep_flac_check = QCheckBox("同时保存独立 FLAC")
        self.keep_flac_check.setChecked(True)
        row.addWidget(self.keep_flac_check)
        row.addStretch(1)
        card.body().addLayout(row)

        self.mode_info_label = self._muted("")
        card.body().addWidget(self.mode_info_label)

        self.confirm_check = QCheckBox("导出前显示确认摘要")
        self.confirm_check.setChecked(bool(self.settings.get("audio_export_confirm", True)))
        self.confirm_check.toggled.connect(self._on_confirm_toggled)
        card.body().addWidget(self.confirm_check)

        self.video_container = QWidget()
        v_layout = QVBoxLayout(self.video_container)
        v_layout.setContentsMargins(0, 4, 0, 0)
        v_layout.setSpacing(8)

        self.video_drop = DropArea(
            title="拖拽需要替换音轨的视频到此处，或点击选择视频",
            subtitle="支持 MP4 / MKV / MOV / WEBM / AVI / M4V；画面流直接复制，不重新编码",
            compact=True,
            theme=self.theme,
        )
        self.video_drop.filesDropped.connect(self._on_video_drop)
        self.video_drop.clicked.connect(self._pick_video)
        v_layout.addWidget(self.video_drop)

        self.video_info_label = self._muted("")
        v_layout.addWidget(self.video_info_label)

        self.replace_container_combo = ComboBox()
        self.replace_container_combo.addItem("MKV（FLAC 无损音轨）", "mkv")
        self.replace_container_combo.addItem("MP4（ALAC 无损音轨）", "mp4")
        self.replace_container_combo.currentIndexChanged.connect(self._on_replace_container_changed)
        self.replace_container_row = field_row("换轨容器", self.replace_container_combo, 110)
        v_layout.addWidget(self.replace_container_row)

        sync_row = QHBoxLayout()
        sync_row.setSpacing(8)
        sync_row.addWidget(field_label("音频偏移（毫秒）", 130))
        self.offset_spin = SpinBox()
        self.offset_spin.setRange(-86400000, 86400000)
        self.offset_spin.setSingleStep(10)
        self.offset_spin.setValue(0)
        self.offset_spin.setSuffix(" ms")
        self.offset_spin.setFixedWidth(130)
        self.offset_spin.valueChanged.connect(self._on_offset_changed)
        sync_row.addWidget(self.offset_spin)

        self.sync_btn = QPushButton("检查同步")
        apply_icon(self.sync_btn, "refresh", 14, self.theme, "muted")
        self.sync_btn.clicked.connect(self._start_sync)
        sync_row.addWidget(self.sync_btn)

        self.apply_sync_btn = QPushButton("使用建议偏移")
        self.apply_sync_btn.clicked.connect(self._apply_sync)
        sync_row.addWidget(self.apply_sync_btn)
        sync_row.addStretch(1)
        v_layout.addLayout(sync_row)

        self.sync_info_label = self._muted(SYNC_HINT)
        v_layout.addWidget(self.sync_info_label)

        tail_row = QHBoxLayout()
        tail_row.setSpacing(8)
        tail_row.addWidget(field_label("音轨长度", 130))
        self.tail_combo = ComboBox()
        for label, data in TAIL_MODES:
            self.tail_combo.addItem(label, data)
        self.tail_combo.currentIndexChanged.connect(self._update_timing)
        tail_row.addWidget(self.tail_combo)
        tail_row.addStretch(1)
        v_layout.addLayout(tail_row)

        self.timing_label = self._muted(SYNC_HINT)
        v_layout.addWidget(self.timing_label)
        card.body().addWidget(self.video_container)
        return card

    def _build_output_card(self) -> Card:
        card = Card(padding=14, spacing=8)
        card.body().addWidget(self._card_title("5. 保存位置"))
        card.body().addWidget(Divider())
        self.output = OutputDirRow(self.theme)
        card.body().addWidget(self.output)
        self.collision_combo = ComboBox()
        self.collision_combo.addItem("自动重命名（保留已有文件）", "rename")
        self.collision_combo.addItem("覆盖已有文件", "overwrite")
        self.collision_combo.addItem("跳过已存在文件", "skip")
        card.body().addWidget(field_row("同名文件", self.collision_combo))
        hint = self._muted("文件名自动带规格后缀，例如「曲名_96kHz_24bit.flac」；替换视频音轨时输出 MKV（视频流直接复制、新音轨为 FLAC）。")
        card.body().addWidget(hint)
        return card

    # ================================================================== state helpers
    def _any_busy(self) -> bool:
        return self._export_worker is not None or self._peak_worker is not None or self._sync_worker is not None

    def _read_settings(self) -> ResampleSettings:
        return validate_settings(
            int(self.rate_spin.value()),
            int(self.bits_combo.currentData()),
            int(self.filter_size_spin.value()),
            int(self.phase_shift_spin.value()),
            float(self.cutoff_spin.value()),
            self.dither_combo.currentText(),
        )

    def _current_peak(self, settings: Optional[ResampleSettings]) -> Optional[Peak]:
        if settings is None or self.source_info is None or self._measured is None:
            return None
        path, measured_settings, peak = self._measured
        if path == self.source_info.path and measured_settings == settings:
            return peak
        return None

    def _default_dialog_dir(self) -> str:
        for info in (self.source_info, self.video_info):
            if info is not None and info.path:
                return os.path.dirname(info.path)
        return ""

    def _refresh_all(self) -> None:
        self._refresh_mode_ui()
        self._on_settings_changed()
        self._update_timing()
        self._refresh_peak_label()
        self._refresh_controls()

    # ================================================================== handlers: settings
    def _on_preset_changed(self, *_args) -> None:
        if self._suppress:
            return
        name = self.preset_combo.currentText()
        entry = next((p for p in AUDIO_PRESETS if p[0] == name), None)
        if entry is not None and entry[1] is not None and entry[2] is not None:
            self._suppress = True
            self.rate_spin.setValue(int(entry[1]))
            idx = self.bits_combo.findData(int(entry[2]))
            if idx >= 0:
                self.bits_combo.setCurrentIndex(idx)
            self._suppress = False
        self._on_settings_changed()

    def _reset_advanced(self) -> None:
        self._suppress = True
        self.filter_size_spin.setValue(RESAMPLE_DEFAULTS[0])
        self.phase_shift_spin.setValue(RESAMPLE_DEFAULTS[1])
        self.cutoff_spin.setValue(RESAMPLE_DEFAULTS[2])
        idx = self.dither_combo.findText(RESAMPLE_DEFAULTS[3])
        if idx >= 0:
            self.dither_combo.setCurrentIndex(idx)
        self._suppress = False
        self._on_settings_changed()

    def _on_settings_changed(self, *_args) -> None:
        if self._suppress:
            return
        preset_name = self.preset_combo.currentText()
        entry = next((p for p in AUDIO_PRESETS if p[0] == preset_name), None)
        detail = entry[3] if entry else ""
        try:
            settings: Optional[ResampleSettings] = self._read_settings()
        except AudioToolError:
            settings = None
        replace_mode = self.mode_combo.currentData() == "replace"
        if settings is not None:
            if self.source_info is not None:
                src_audio = find_audio_stream(self.source_info) or {}
                try:
                    src_rate = int(src_audio.get("sample_rate") or 0)
                except (TypeError, ValueError):
                    src_rate = 0
                if src_rate and src_rate < settings.rate:
                    detail += " 升采样可以匹配文件规格，原有频带的信息量保持原样。"
            if replace_mode:
                if settings.rate >= 48000 and settings.bits == 24:
                    detail += " 视频音轨达到 B 站公布的门槛，投稿时勾选 Hi-Res。"
                else:
                    detail += " 该视频音轨低于 B 站的 48 kHz / 24 bit 门槛。"
            self.derived_label.setText(f"osf={settings.sample_format}    output_sample_bits={settings.bits}")
        else:
            self.derived_label.setText("请检查参数范围。")
        self.detail_label.setText(detail)
        self._refresh_peak_label()
        self._refresh_controls()

    # ================================================================== handlers: peak / gain
    def _on_analyze_toggled(self, _checked: bool) -> None:
        if self._suppress:
            return
        analyze = self.analyze_check.isChecked()
        current_mode = self.gain_mode_combo.currentData()
        self._suppress = True
        self.gain_mode_combo.clear()
        items = GAIN_MODES if analyze else (GAIN_MODES[0], GAIN_MODES[2])
        for label, data in items:
            self.gain_mode_combo.addItem(label, data)
        if current_mode == "recommended" and not analyze:
            current_mode = "keep"
        idx = self.gain_mode_combo.findData(current_mode)
        self.gain_mode_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self._suppress = False
        self._refresh_peak_label()
        self._refresh_controls()

    def _refresh_peak_label(self) -> None:
        if not self.analyze_check.isChecked():
            self.peak_info_label.setText(SKIP_PEAK_HINT)
            set_role(self.peak_info_label, "muted")
            return
        try:
            settings = self._read_settings()
        except AudioToolError:
            settings = None
        peak = self._current_peak(settings)
        if peak is None:
            self.peak_info_label.setText(PEAK_HINT)
            set_role(self.peak_info_label, "muted")
            return
        parts = [f"采样峰值 {peak.sample:g} dBFS", f"真峰值 {peak.true:g} dBTP"]
        if peak.loudness is not None:
            parts.append(f"综合响度 {peak.loudness:g} LUFS")
        text = "，".join(parts)
        if peak.recommended_gain:
            text += f"。建议降低 {-peak.recommended_gain:g} dB。"
        else:
            text += "。可保持原音量。"
        self.peak_info_label.setText(text)
        set_role(self.peak_info_label, "value")

    def _check_peak(self) -> None:
        if self._any_busy():
            return
        if self.source_info is None:
            QMessageBox.information(self, "操作提示", "请先选择源音频。")
            return
        try:
            settings = self._read_settings()
        except AudioToolError as exc:
            self._show_error(exc)
            return
        if not self.analyze_check.isChecked():
            return
        source = self.source_info
        self.bar.set_status("正在测量目标采样率下的峰值…", False)
        worker = CallableWorker(lambda ev: measure_peaks(self.tools, source.path, settings, ev))
        worker.succeeded.connect(lambda peak, s=source, st=settings: self._on_peak_done(s, st, peak))
        worker.failed.connect(lambda msg: self._on_bg_failed("peak", msg))
        worker.canceled.connect(lambda: self._on_bg_canceled("peak"))
        self._peak_worker = worker
        self._refresh_controls()
        worker.start()

    def _on_peak_done(self, source: MediaInfo, settings: ResampleSettings, peak: Peak) -> None:
        self._detach_worker("_peak_worker")
        self._measured = (source.path, settings, peak)
        self.bar.set_status("峰值检查完成。选择音量处理方式后可导出。", False)
        self._refresh_peak_label()
        self._refresh_controls()

    def _read_gain(self, peak: Optional[Peak]) -> float:
        mode = self.gain_mode_combo.currentData()
        if mode == "recommended" and peak is not None:
            return float(peak.recommended_gain)
        if mode != "manual":
            return 0.0
        gain = float(self.gain_spin.value())
        if not -60.0 <= gain <= 24.0:
            raise AudioToolError("手动增益的范围为 −60 至 +24 dB。")
        return gain

    # ================================================================== handlers: mode / sync / timing
    def _refresh_mode_ui(self) -> None:
        replace = self.mode_combo.currentData() == "replace"
        container = str(self.replace_container_combo.currentData() or "mkv")
        self.codec_combo.setVisible(not replace)
        self.replace_container_row.setVisible(replace)
        self.keep_flac_check.setVisible(replace and container == "mkv")
        self.video_container.setVisible(replace)
        if replace:
            if container == "mp4":
                self.mode_info_label.setText("直接复制画面，封装为 MP4，新音轨为 ALAC 无损；MP4 容器下不另存独立 FLAC。")
            else:
                self.mode_info_label.setText("直接复制画面，封装新的 FLAC 音轨为 MKV，适合生成投稿用文件；可同时保存独立 FLAC。")
        else:
            self.mode_info_label.setText("FLAC 是压缩无损格式，文件通常更小。WAV 适合导入剪辑或混音工程。")

    def _on_replace_container_changed(self, *_args) -> None:
        if self._suppress:
            return
        self._refresh_mode_ui()
        self._refresh_controls()

    def _on_confirm_toggled(self, checked: bool) -> None:
        self.settings.set("audio_export_confirm", bool(checked))

    def _on_adv_toggled(self, expanded: bool) -> None:
        states = self.settings.get("section_states", {})
        if not isinstance(states, dict):
            states = {}
        states["audio_export_adv"] = bool(expanded)
        self.settings.set("section_states", states)

    def _on_mode_changed(self, *_args) -> None:
        if self._suppress:
            return
        self._refresh_mode_ui()
        self._on_settings_changed()
        self._update_timing()
        replace = self.mode_combo.currentData() == "replace"
        if replace:
            if self.video_info is None:
                self.sync_info_label.setText("把视频拖到上方输入框，或点击选择视频。")
            elif self.source_info is not None and self._sync is None:
                QTimer.singleShot(0, self._auto_sync)
        else:
            self.sync_info_label.setText(SYNC_HINT)
        self._refresh_controls()

    def _reset_sync_ui(self) -> None:
        self.sync_info_label.setText(SYNC_HINT)

    def _auto_sync(self) -> None:
        if self._any_busy():
            return
        if self.mode_combo.currentData() == "replace" and self.source_info is not None and self.video_info is not None and self._sync is None:
            self._start_sync()

    def _start_sync(self) -> None:
        if self._any_busy():
            return
        if self.source_info is None or self.video_info is None:
            QMessageBox.information(self, "操作提示", "请先选择源音频和需要替换音轨的视频。")
            return
        source, video = self.source_info, self.video_info
        self._sync = None
        self.sync_info_label.setText("自动比对可寻找约 ±10 秒的偏移。")
        self.bar.set_status("正在比较原音轨与新音频的波形…", False)
        worker = CallableWorker(lambda ev: compute_sync(self.tools, source, video, ev))
        worker.succeeded.connect(self._on_sync_done)
        worker.failed.connect(lambda msg: self._on_bg_failed("sync", msg))
        worker.canceled.connect(lambda: self._on_bg_canceled("sync"))
        self._sync_worker = worker
        self._refresh_controls()
        worker.start()

    def _on_sync_done(self, result: SyncResult) -> None:
        self._detach_worker("_sync_worker")
        self._sync = result
        self.sync_info_label.setText(result.note)
        self.bar.set_status("同步检查完成。请核对建议偏移。", False)
        self._refresh_controls()

    def _apply_sync(self) -> None:
        if self._sync is not None and self._sync.offset_ms is not None:
            self._suppress = True
            self.offset_spin.setValue(int(self._sync.offset_ms))
            self._suppress = False
            self.bar.set_status("已填写建议偏移。", False)
            self._update_timing()
            self._refresh_controls()

    def _on_offset_changed(self, *_args) -> None:
        if self._suppress:
            return
        self._update_timing()

    def _update_timing(self, *_args) -> None:
        replace = self.mode_combo.currentData() == "replace"
        if not replace or self.video_info is None:
            self.timing_label.setText(SYNC_HINT)
            return
        video_time = video_duration(self.video_info)
        audio_time = audio_duration(self.source_info) if self.source_info is not None else None
        text = f"画面 {clock(video_time)}。正值让声音延迟，负值让声音提前。"
        if audio_time is not None and video_time is not None:
            difference = audio_time + self.offset_spin.value() / 1000.0 - video_time
            if difference > 0.001:
                text += f" 换轨后音频比画面长 {difference:.3f} 秒，可选择裁尾。"
            elif difference < -0.001:
                text += f" 换轨后音频比画面短 {-difference:.3f} 秒。"
        self.timing_label.setText(text)

    # ================================================================== handlers: source / video
    def _pick_source(self) -> None:
        if self._any_busy():
            return
        path, _ = QFileDialog.getOpenFileName(self, "选择一首缩混音频", self._default_dialog_dir(), AUDIO_FILTER)
        if path:
            self._load_source(path)

    def _on_source_drop(self, paths: list[str]) -> None:
        if self._any_busy():
            self.bar.set_status("当前操作还没结束，请稍后再拖入。", False)
            return
        if len(paths) != 1 or not os.path.isfile(paths[0]):
            QMessageBox.warning(self, "操作提示", "请一次拖入一个音频文件。")
            return
        self._load_source(paths[0])

    def _load_source(self, path: str) -> None:
        try:
            info = self.tools.probe(path)
        except Exception as exc:  # noqa: BLE001
            self._show_error(str(exc))
            return
        if find_audio_stream(info) is None:
            self._show_error("该文件没有可读取的音轨。")
            return
        self.source_info = info
        self._measured = None
        self._sync = None
        self._suppress = True
        self.offset_spin.setValue(0)
        self._suppress = False
        name = os.path.basename(path)
        self.source_drop.title_label.setText(f"已选择：{name}（点击可重新选择）")
        self.source_info_label.setText(f"{name} · {audio_stream_description(info)}")
        self._reset_sync_ui()
        self.bar.set_status("已读取音频。请选择规格和导出方式。", False)
        self._on_settings_changed()
        self._update_timing()
        self._refresh_peak_label()
        self._refresh_controls()
        if self.mode_combo.currentData() == "replace" and self.video_info is not None:
            QTimer.singleShot(0, self._auto_sync)

    def _pick_video(self) -> None:
        if self._any_busy():
            return
        path, _ = QFileDialog.getOpenFileName(self, "选择需要替换音轨的视频", self._default_dialog_dir(), VIDEO_FILTER)
        if path:
            self._load_video(path)

    def _on_video_drop(self, paths: list[str]) -> None:
        if self._any_busy():
            self.bar.set_status("当前操作还没结束，请稍后再拖入。", False)
            return
        if len(paths) != 1 or not os.path.isfile(paths[0]):
            QMessageBox.warning(self, "操作提示", "请一次拖入一个视频文件。")
            return
        self._load_video(paths[0])

    def _load_video(self, path: str) -> None:
        try:
            info = self.tools.probe(path)
        except Exception as exc:  # noqa: BLE001
            self._show_error(str(exc))
            return
        video_stream = find_video_stream(info)
        if video_stream is None:
            self._show_error("该文件没有可复制的画面流。")
            return
        self.video_info = info
        self._sync = None
        self._suppress = True
        self.offset_spin.setValue(0)
        self._suppress = False
        name = os.path.basename(path)
        self.video_drop.title_label.setText(f"已选择：{name}（点击可重新选择）")
        width = video_stream.get("width")
        height = video_stream.get("height")
        self.video_info_label.setText(
            f"{name} · {width}×{height} · 画面 {clock(video_duration(info))} · 画面流将直接复制"
        )
        self._reset_sync_ui()
        self.bar.set_status("已读取视频，将直接复制画面。", False)
        self._on_settings_changed()
        self._update_timing()
        self._refresh_controls()
        if self.source_info is not None and self.mode_combo.currentData() == "replace":
            QTimer.singleShot(0, self._auto_sync)

    # ================================================================== background helpers
    def _detach_worker(self, attr: str) -> None:
        worker = getattr(self, attr)
        setattr(self, attr, None)
        if worker is not None:
            worker.wait(500)
            worker.deleteLater()

    def _on_bg_failed(self, kind: str, message: str) -> None:
        attr = {"peak": "_peak_worker", "sync": "_sync_worker"}[kind]
        self._detach_worker(attr)
        self.bar.set_status("请查看提示后重试。", True)
        self._refresh_controls()
        QMessageBox.warning(self, "操作提示", message or "操作失败。")

    def _on_bg_canceled(self, kind: str) -> None:
        attr = {"peak": "_peak_worker", "sync": "_sync_worker"}[kind]
        self._detach_worker(attr)
        self.bar.set_status("操作已取消。", False)
        self._refresh_controls()

    def _cancel_current(self) -> None:
        worker = self._export_worker or self._peak_worker or self._sync_worker
        if worker is not None:
            self.bar.cancel_btn.setEnabled(False)
            self.bar.set_status("正在取消…", False)
            worker.cancel()

    # ================================================================== controls state
    def _refresh_controls(self, *_args) -> None:
        busy = self._any_busy()
        replace = self.mode_combo.currentData() == "replace"
        analyze = self.analyze_check.isChecked()
        editable = not busy

        self.bar.set_running(busy)
        can_export = self.source_info is not None and (not replace or self.video_info is not None)
        self.bar.start_btn.setEnabled(editable and can_export)
        self.bar.cancel_btn.setEnabled(busy)

        preset_custom = self.preset_combo.currentText() == "自定义"
        self.preset_combo.setEnabled(editable)
        self.rate_spin.setEnabled(editable and preset_custom)
        self.bits_combo.setEnabled(editable and preset_custom)
        for widget in (self.filter_size_spin, self.phase_shift_spin, self.cutoff_spin, self.dither_combo, self.reset_adv_btn):
            widget.setEnabled(editable)

        self.analyze_check.setEnabled(editable)
        self.peak_btn.setEnabled(editable and analyze and self.source_info is not None)
        self.gain_mode_combo.setEnabled(editable)
        self.gain_spin.setEnabled(editable and self.gain_mode_combo.currentData() == "manual")

        self.mode_combo.setEnabled(editable)
        self.codec_combo.setEnabled(editable)
        self.keep_flac_check.setEnabled(editable)
        self.offset_spin.setEnabled(editable)
        self.tail_combo.setEnabled(editable)
        self.sync_btn.setEnabled(editable and self.source_info is not None and self.video_info is not None)
        self.apply_sync_btn.setEnabled(
            editable and self._sync is not None and self._sync.offset_ms is not None
        )
        self.output.setEnabled(editable)
        self.collision_combo.setEnabled(editable)

    # ================================================================== export
    def _unique_path(self, folder: str, stem: str, mid: str, ext: str, reserved: set[str]) -> str:
        candidate = os.path.join(folder, f"{stem}{mid}.{ext}")
        idx = 1
        while os.path.exists(candidate) or candidate in reserved:
            candidate = os.path.join(folder, f"{stem}{mid} ({idx}).{ext}")
            idx += 1
        return candidate

    def _resolve_output_paths(
        self,
        settings: ResampleSettings,
        replace: bool,
    ) -> Optional[tuple[Optional[str], Optional[str]]]:
        assert self.source_info is not None
        base_input = self.video_info.path if (replace and self.video_info is not None) else self.source_info.path
        folder = self.output.resolve(os.path.dirname(base_input) or ".", self)
        if not folder:
            return None
        policy = str(self.collision_combo.currentData() or "rename")
        source_stem = os.path.splitext(os.path.basename(self.source_info.path))[0].strip() or "audio"
        audio_ext = "flac" if replace else str(self.codec_combo.currentData() or "flac")
        audio_name = f"{source_stem}_{settings.label}.{audio_ext}"

        if not replace:
            if policy == "skip" and os.path.exists(os.path.join(folder, audio_name)):
                QMessageBox.information(self, "保存位置", "已存在同名输出文件，按「跳过已存在文件」设置跳过。")
                return None
            if policy == "rename":
                path = self._unique_path(folder, source_stem, "_" + settings.label, audio_ext, set())
            else:
                path = os.path.join(folder, audio_name)
            return path, None

        assert self.video_info is not None
        container = str(self.replace_container_combo.currentData() or "mkv")
        video_stem = os.path.splitext(os.path.basename(self.video_info.path))[0].strip() or "video"
        video_name = f"{video_stem}_{settings.label}.{container}"
        keep_audio = self.keep_flac_check.isChecked() and container == "mkv"
        if policy == "skip":
            targets = [os.path.join(folder, video_name)]
            if keep_audio:
                targets.append(os.path.join(folder, audio_name))
            if any(os.path.exists(p) for p in targets):
                QMessageBox.information(self, "保存位置", "已存在同名输出文件，按「跳过已存在文件」设置跳过。")
                return None
            return (os.path.join(folder, audio_name) if keep_audio else None), os.path.join(folder, video_name)
        if policy == "overwrite":
            return (os.path.join(folder, audio_name) if keep_audio else None), os.path.join(folder, video_name)
        video_path = self._unique_path(folder, video_stem, "_" + settings.label, container, set())
        reserved = {video_path}
        audio_path = None
        if keep_audio:
            audio_path = self._unique_path(folder, source_stem, "_" + settings.label, audio_ext, reserved)
        return audio_path, video_path

    def _start_export(self) -> None:
        if self._any_busy():
            return
        if self.source_info is None:
            QMessageBox.information(self, "操作提示", "请先选择源音频。")
            return
        try:
            settings = self._read_settings()
            analyze = self.analyze_check.isChecked()
            peak = self._current_peak(settings) if analyze else None
            if analyze and peak is None:
                self._check_peak()
                return
            gain = self._read_gain(peak)
            replace = self.mode_combo.currentData() == "replace"
            video_info = self.video_info if replace else None
            if replace and video_info is None:
                QMessageBox.information(self, "操作提示", "请先选择需要替换音轨的视频文件。")
                return
            offset = int(self.offset_spin.value()) if replace else 0
            trim = replace and self.tail_combo.currentData() == "trim"
            if replace:
                video_time = video_duration(video_info)
                audio_time = audio_duration(self.source_info)
                if trim and video_time is None:
                    raise AudioToolError("读不到画面时长。请选择保留完整音轨。")
                if audio_time is not None and audio_time + offset / 1000.0 <= 0:
                    raise AudioToolError("当前提前量会截掉整条音轨，请减小偏移。")
                if trim and video_time is not None and offset / 1000.0 >= video_time:
                    raise AudioToolError("当前延迟会把整首歌推到画面结束以后，请减小偏移。")
            resolved = self._resolve_output_paths(settings, replace)
            if resolved is None:
                return
            audio_path, video_path = resolved
        except AudioToolError as exc:
            self._show_error(exc)
            return

        container = str(self.replace_container_combo.currentData() or "mkv")
        replace_audio_codec = "alac" if replace and container == "mp4" else "flac"
        channels = stream_channels(find_audio_stream(self.source_info))
        lines = [f"{rate_label(settings.rate)} / {settings.bits} bit / {channels} 声道", f"音量调整 {gain:+g} dB"]
        if peak is not None and max(peak.sample, peak.true) + gain >= 0:
            lines.append("当前音量可能削波。可返回并应用建议增益。")
        if replace:
            tail_label = self.tail_combo.currentText()
            container_label = "MP4（ALAC 无损音轨）" if container == "mp4" else "MKV（FLAC 无损音轨）"
            lines.append(f"复制画面，封装为 {container_label}。音频偏移 {offset:+d} 毫秒，{tail_label}。")
            if self._sync is not None and self._sync.offset_ms is not None and abs(self._sync.offset_ms - offset) > 1:
                lines.append(f"当前偏移与波形建议 {self._sync.offset_ms:+d} 毫秒不同，请确认。")
        lines.extend(str(p) for p in (audio_path, video_path) if p)
        if self.confirm_check.isChecked():
            reply = QMessageBox.question(
                self,
                "确认导出",
                "\n\n".join(lines),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        request = AudioExportRequest(
            source_info=self.source_info,
            settings=settings,
            gain_db=gain,
            audio_codec=("flac" if replace else str(self.codec_combo.currentData() or "flac")),
            audio_output_path=audio_path,
            video_info=video_info,
            video_output_path=video_path,
            offset_ms=offset,
            trim=trim,
            replace_audio_codec=replace_audio_codec,
        )
        self.bar.set_status("正在转换和验证成品…", False)
        worker = AudioExportWorker(self.tools, request)
        worker.progress.connect(self._on_export_progress)
        worker.status.connect(self._on_export_status)
        worker.succeeded.connect(self._on_export_done)
        worker.failed.connect(self._on_export_failed)
        worker.canceled.connect(self._on_export_canceled)
        self._export_worker = worker
        self._refresh_controls()
        self.bar.set_progress(0)
        worker.start()

    def _on_export_progress(self, pct: float) -> None:
        self.bar.set_progress(pct)

    def _on_export_status(self, text: str) -> None:
        self.bar.set_status(text, False)

    def _on_export_done(self, paths: list) -> None:
        self._detach_worker("_export_worker")
        if paths:
            self._last_output_dir = os.path.dirname(str(paths[0]))
            self.bar.set_open_enabled(bool(self._last_output_dir) and os.path.isdir(self._last_output_dir))
        self.settings.set("last_output_dir", self._last_output_dir) if self._last_output_dir else None
        self.bar.set_status("导出完成，已核对音轨规格并完整解码。", False)
        self._refresh_controls()

    def _on_export_failed(self, message: str) -> None:
        self._detach_worker("_export_worker")
        self.bar.set_status("请查看提示后重试。", True)
        self._refresh_controls()
        QMessageBox.warning(self, "操作提示", message or "导出失败。")

    def _on_export_canceled(self) -> None:
        self._detach_worker("_export_worker")
        self.bar.set_status("操作已取消。", False)
        self._refresh_controls()

    # ================================================================== misc
    def _show_error(self, message) -> None:
        self.bar.set_status("请查看提示后重试。", True)
        QMessageBox.warning(self, "操作提示", str(message))

    def _open_output_dir(self) -> None:
        if self._last_output_dir and os.path.isdir(self._last_output_dir):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._last_output_dir))
        else:
            QMessageBox.information(self, "打开输出目录", "还没有已完成的输出目录。")

    def is_busy(self) -> bool:
        return self._any_busy()

    def shutdown(self) -> None:
        for attr in ("_export_worker", "_peak_worker", "_sync_worker"):
            worker = getattr(self, attr)
            if worker is not None:
                worker.cancel()
                worker.wait(4000)
        self._export_worker = None
        self._peak_worker = None
        self._sync_worker = None
