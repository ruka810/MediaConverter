"""Parameter panel for the main conversion page."""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from audio_tools import DITHER_KEYS, DITHERS, RESAMPLE_DEFAULTS
from formats import (
    ALL_FORMATS,
    AUDIO_CODECS,
    AUDIO_FORMAT_KEYS,
    HQ_LOSSLESS_AUDIO_CODECS,
    IMAGE_FORMAT_KEYS,
    KIND_LABELS,
    PARAMETER_AUDIO_BITRATES,
    PARAMETER_SAMPLE_RATES,
    VIDEO_CODECS,
    VIDEO_FORMAT_KEYS,
)
from icons import apply_icon
from models import ConvertOptions, parse_time_to_seconds
from presets import BUILT_IN_PRESETS, PresetStore, preset_options
from widgets.common import (
    Card,
    CollapsibleSection,
    ComboBox,
    Divider,
    DoubleSpinBox,
    Slider,
    SpinBox,
    field_row,
    repolish,
)

ENCODER_SPEEDS = (
    ("极快 (ultrafast)", "ultrafast"),
    ("超快 (superfast)", "superfast"),
    ("很快 (veryfast)", "veryfast"),
    ("较快 (faster)", "faster"),
    ("快 (fast)", "fast"),
    ("中等 (medium)", "medium"),
    ("慢 (slow)", "slow"),
    ("较慢 (slower)", "slower"),
    ("很慢 (veryslow)", "veryslow"),
)

FORMAT_KINDS: dict[str, tuple[str, ...]] = {
    "video": VIDEO_FORMAT_KEYS,
    "audio": AUDIO_FORMAT_KEYS,
    "image": IMAGE_FORMAT_KEYS,
}


class ParamPanel(QWidget):
    optionsChanged = Signal()

    def __init__(
        self,
        tools,
        settings,
        preset_store: PresetStore,
        theme: str = "dark",
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.tools = tools
        self.settings = settings
        self.preset_store = preset_store
        self.theme = theme
        self._options = ConvertOptions()
        self._loading = False
        self._last_fmt_key = self._options.target_format
        self._format_combos: dict[str, ComboBox] = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Two dock contents: presets/format pickers (left bottom) and parameters (right scroll).
        self.left_dock = QWidget()
        self._content_layout_left = QVBoxLayout(self.left_dock)
        self._content_layout_left.setContentsMargins(0, 0, 6, 6)
        self._content_layout_left.setSpacing(10)

        self.right_scroll = QScrollArea()
        self.right_scroll.setWidgetResizable(True)
        self.right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.right_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        right_content = QWidget()
        self._content_layout = QVBoxLayout(right_content)
        self._content_layout.setContentsMargins(0, 0, 6, 6)
        self._content_layout.setSpacing(10)
        self.right_scroll.setWidget(right_content)

        self._build_preset_card()
        self._build_format_card()
        self._build_gif_hint_card()
        self._build_video_card()
        self._build_audio_card()
        self._build_processing_card()
        self._build_watermark_card()
        self._build_subtitle_card()
        self._build_output_card()
        self._content_layout_left.addStretch(1)
        self._content_layout.addStretch(1)

        self._register_section(self.processing_section, "convert_processing", False)
        self._register_section(self.audio_adv_section, "convert_audio_adv", False)
        self._register_section(self.watermark_section, "convert_watermark", False)
        self._register_section(self.subtitle_section, "convert_subtitle", False)

        self._refresh_preset_combo()
        self.set_options(ConvertOptions(), emit=False)

    def _register_section(self, section: CollapsibleSection, key: str, default: bool) -> None:
        states = self.settings.get("section_states", {})
        expanded = bool(states.get(key, default)) if isinstance(states, dict) else default
        section.set_expanded(expanded)
        section.toggled.connect(lambda value, k=key: self._save_section_state(k, value))

    def _save_section_state(self, key: str, expanded: bool) -> None:
        states = self.settings.get("section_states", {})
        if not isinstance(states, dict):
            states = {}
        states[key] = bool(expanded)
        self.settings.set("section_states", states)

    def reset_layout(self) -> None:
        for section, key in (
            (self.processing_section, "convert_processing"),
            (self.audio_adv_section, "convert_audio_adv"),
            (self.watermark_section, "convert_watermark"),
            (self.subtitle_section, "convert_subtitle"),
        ):
            section.set_expanded(False)
            self._save_section_state(key, False)

    def refresh_presets(self) -> None:
        self._refresh_preset_combo()

    # ================================================================== build
    def _build_preset_card(self) -> None:
        card = Card(padding=12, spacing=8)
        title_row = QHBoxLayout()
        title = QLabel("转换预设")
        title.setProperty("role", "sectionTitle")
        title_row.addWidget(title)
        title_row.addStretch(1)
        self.preset_combo = ComboBox()
        self.preset_combo.setMinimumWidth(170)
        self.preset_combo.currentIndexChanged.connect(self._on_preset_selected)
        title_row.addWidget(self.preset_combo)
        card.body().addLayout(title_row)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.save_preset_btn = QPushButton("保存为预设")
        apply_icon(self.save_preset_btn, "plus", 14, self.theme, "muted")
        self.save_preset_btn.clicked.connect(self._on_save_preset)
        btn_row.addWidget(self.save_preset_btn)
        self.delete_preset_btn = QPushButton("删除预设")
        apply_icon(self.delete_preset_btn, "trash", 14, self.theme, "muted")
        self.delete_preset_btn.clicked.connect(self._on_delete_preset)
        btn_row.addWidget(self.delete_preset_btn)
        card.body().addLayout(btn_row)
        self._content_layout_left.addWidget(card)

    def _build_format_card(self) -> None:
        card = Card(padding=12, spacing=8)
        title = QLabel("输出格式")
        title.setProperty("role", "sectionTitle")
        card.body().addWidget(title)
        hint = QLabel("点击对应类别的下拉框，展开列表后单击选择格式（含全部常用与扩展格式）")
        hint.setProperty("role", "muted")
        hint.setWordWrap(True)
        card.body().addWidget(hint)

        for kind in ("video", "audio", "image"):
            combo = ComboBox()
            combo.setEditable(False)
            for key in FORMAT_KINDS[kind]:
                spec = ALL_FORMATS[key]
                combo.addItem(f"{spec.label} · {spec.desc}", key)
                item = combo.model().item(combo.count() - 1)
                if item is not None:
                    item.setToolTip(f"{spec.label}（{KIND_LABELS[kind]}）— {spec.desc}")
            combo.setPlaceholderText(f"点击选择{KIND_LABELS[kind]}格式（{len(FORMAT_KINDS[kind])} 种）…")
            combo.activated.connect(lambda _idx, c=combo: self._on_format_combo_activated(c))
            self._format_combos[kind] = combo
            card.body().addWidget(field_row(KIND_LABELS[kind], combo, 48))

        self.image_quality_spin = SpinBox()
        self.image_quality_spin.setRange(1, 100)
        self.image_quality_spin.setValue(85)
        self.image_quality_spin.setSuffix(" %")
        self.image_quality_spin.valueChanged.connect(self._on_any_change)
        self.image_quality_field = field_row("图片质量", self.image_quality_spin, 48)
        card.body().addWidget(self.image_quality_field)

        self.image_size_combo = ComboBox()
        self.image_size_combo.addItem("原始尺寸", "original")
        self.image_size_combo.addItem("自定义尺寸", "custom")
        self.image_size_combo.currentIndexChanged.connect(self._on_any_change)
        self.image_size_field = field_row("图片尺寸", self.image_size_combo, 48)
        card.body().addWidget(self.image_size_field)

        image_size_widget = QWidget()
        image_size_layout = QHBoxLayout(image_size_widget)
        image_size_layout.setContentsMargins(0, 0, 0, 0)
        image_size_layout.setSpacing(6)
        self.image_w_spin = SpinBox()
        self.image_w_spin.setRange(16, 16384)
        self.image_w_spin.setValue(1280)
        self.image_w_spin.valueChanged.connect(self._on_any_change)
        self.image_h_spin = SpinBox()
        self.image_h_spin.setRange(16, 16384)
        self.image_h_spin.setValue(720)
        self.image_h_spin.valueChanged.connect(self._on_any_change)
        image_size_layout.addWidget(self.image_w_spin, 1)
        x_hint = QLabel("×")
        x_hint.setProperty("role", "muted")
        image_size_layout.addWidget(x_hint)
        image_size_layout.addWidget(self.image_h_spin, 1)
        self.image_keep_check = QCheckBox("保持比例")
        self.image_keep_check.setChecked(True)
        self.image_keep_check.toggled.connect(self._on_any_change)
        image_size_layout.addWidget(self.image_keep_check)
        self.image_custom_field = field_row("宽 × 高", image_size_widget, 48)
        card.body().addWidget(self.image_custom_field)
        self._content_layout_left.addWidget(card)

    def _build_gif_hint_card(self) -> None:
        self.gif_hint_card = Card(padding=12, spacing=6)
        hint = QLabel(
            "GIF 动图将按默认 480 宽 / 12fps 生成。如需自定义起止时间、帧率、宽度与循环，"
            "请使用左侧导航中的「其他功能 → 视频转 GIF」。"
        )
        hint.setProperty("role", "muted")
        hint.setWordWrap(True)
        self.gif_hint_card.body().addWidget(hint)
        self.gif_hint_card.setVisible(False)
        self._content_layout_left.addWidget(self.gif_hint_card)

    def _build_video_card(self) -> None:
        self.video_card = Card(padding=12, spacing=8)
        title = QLabel("视频参数")
        title.setProperty("role", "sectionTitle")
        self.video_card.body().addWidget(title)
        self.video_card.body().addWidget(Divider())
        body = self.video_card.body()

        self.v_codec_combo = ComboBox()
        self.v_codec_combo.currentIndexChanged.connect(self._on_any_change)
        body.addWidget(field_row("编码器", self.v_codec_combo))

        self.res_combo = ComboBox()
        for label, data in (
            ("原始分辨率", "original"),
            ("4K · 2160p", "2160p"),
            ("2K · 1440p", "1440p"),
            ("1080p", "1080p"),
            ("720p", "720p"),
            ("480p", "480p"),
            ("自定义", "custom"),
        ):
            self.res_combo.addItem(label, data)
        self.res_combo.currentIndexChanged.connect(self._on_any_change)
        body.addWidget(field_row("分辨率", self.res_combo))

        self.res_custom_row = QWidget()
        res_lay = QHBoxLayout(self.res_custom_row)
        res_lay.setContentsMargins(0, 0, 0, 0)
        res_lay.setSpacing(6)
        self.res_w_spin = SpinBox()
        self.res_w_spin.setRange(64, 16384)
        self.res_w_spin.setValue(1920)
        self.res_w_spin.setSingleStep(2)
        self.res_w_spin.valueChanged.connect(self._on_any_change)
        self.res_h_spin = SpinBox()
        self.res_h_spin.setRange(64, 16384)
        self.res_h_spin.setValue(1080)
        self.res_h_spin.setSingleStep(2)
        self.res_h_spin.valueChanged.connect(self._on_any_change)
        res_lay.addWidget(self.res_w_spin, 1)
        x_label = QLabel("×")
        x_label.setProperty("role", "muted")
        res_lay.addWidget(x_label)
        res_lay.addWidget(self.res_h_spin, 1)
        self.res_custom_field = field_row("宽 × 高", self.res_custom_row)
        body.addWidget(self.res_custom_field)

        self.keep_aspect_check = QCheckBox("保持原始宽高比（缩放时自动适应）")
        self.keep_aspect_check.setChecked(True)
        self.keep_aspect_check.toggled.connect(self._on_any_change)
        body.addWidget(self.keep_aspect_check)

        self.fps_combo = ComboBox()
        for label, data in (
            ("原始帧率", "original"),
            ("24 fps", "24"),
            ("25 fps", "25"),
            ("30 fps", "30"),
            ("50 fps", "50"),
            ("60 fps", "60"),
            ("自定义", "custom"),
        ):
            self.fps_combo.addItem(label, data)
        self.fps_combo.currentIndexChanged.connect(self._on_any_change)
        body.addWidget(field_row("帧率", self.fps_combo))

        self.fps_spin_row = QWidget()
        fps_lay = QHBoxLayout(self.fps_spin_row)
        fps_lay.setContentsMargins(0, 0, 0, 0)
        fps_lay.setSpacing(6)
        self.fps_spin = SpinBox()
        self.fps_spin.setRange(1, 120)
        self.fps_spin.setValue(30)
        self.fps_spin.setSuffix(" fps")
        self.fps_spin.valueChanged.connect(self._on_any_change)
        fps_lay.addWidget(self.fps_spin, 1)
        self.fps_custom_field = field_row("自定义帧率", self.fps_spin_row)
        body.addWidget(self.fps_custom_field)

        self.quality_combo = ComboBox()
        self.quality_combo.addItem("质量优先 (CRF)", "crf")
        self.quality_combo.addItem("目标码率", "bitrate")
        self.quality_combo.addItem("目标体积", "target_size")
        self.quality_combo.currentIndexChanged.connect(self._on_any_change)
        body.addWidget(field_row("质量模式", self.quality_combo))

        self.crf_row = QWidget()
        crf_lay = QHBoxLayout(self.crf_row)
        crf_lay.setContentsMargins(0, 0, 0, 0)
        crf_lay.setSpacing(8)
        self.crf_slider = Slider(Qt.Orientation.Horizontal)
        self.crf_slider.setRange(0, 51)
        self.crf_slider.setValue(23)
        self.crf_slider.valueChanged.connect(self._on_crf_changed)
        self.crf_value_label = QLabel("23")
        self.crf_value_label.setProperty("role", "value")
        self.crf_value_label.setFixedWidth(32)
        self.crf_value_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        crf_lay.addWidget(self.crf_slider, 1)
        crf_lay.addWidget(self.crf_value_label)
        self.crf_value_label.setToolTip("CRF 值越小画质越好、体积越大（常用 18~28）")
        self.crf_slider.setToolTip("CRF 值越小画质越好、体积越大（常用 18~28）")
        self.crf_field = field_row("CRF 质量", self.crf_row)
        body.addWidget(self.crf_field)

        self.bitrate_row = QWidget()
        bitrate_lay = QHBoxLayout(self.bitrate_row)
        bitrate_lay.setContentsMargins(0, 0, 0, 0)
        self.v_bitrate_spin = SpinBox()
        self.v_bitrate_spin.setRange(50, 200000)
        self.v_bitrate_spin.setSingleStep(100)
        self.v_bitrate_spin.setValue(2000)
        self.v_bitrate_spin.setSuffix(" kbps")
        self.v_bitrate_spin.valueChanged.connect(self._on_any_change)
        bitrate_lay.addWidget(self.v_bitrate_spin, 1)
        self.bitrate_field = field_row("视频码率", self.bitrate_row)
        body.addWidget(self.bitrate_field)

        self.target_row = QWidget()
        target_lay = QHBoxLayout(self.target_row)
        target_lay.setContentsMargins(0, 0, 0, 0)
        self.target_size_spin = SpinBox()
        self.target_size_spin.setRange(1, 200000)
        self.target_size_spin.setValue(50)
        self.target_size_spin.setSuffix(" MB")
        self.target_size_spin.valueChanged.connect(self._on_any_change)
        target_lay.addWidget(self.target_size_spin, 1)
        self.target_field = field_row("目标体积", self.target_row)
        body.addWidget(self.target_field)

        self.speed_combo = ComboBox()
        for label, data in ENCODER_SPEEDS:
            self.speed_combo.addItem(label, data)
        self.speed_combo.currentIndexChanged.connect(self._on_any_change)
        body.addWidget(field_row("编码速度", self.speed_combo))

        self.hw_check = QCheckBox("启用硬件加速（自动匹配可用 GPU 编码器）")
        self.hw_check.toggled.connect(self._on_any_change)
        self.hw_check.setToolTip(
            self.tools.hw_desc() if self.tools.hw_available else "未检测到可用的硬件编码器（NVENC / AMF / QSV），将使用软件编码"
        )
        body.addWidget(self.hw_check)
        self._content_layout.addWidget(self.video_card)

    def _build_audio_card(self) -> None:
        self.audio_card = Card(padding=12, spacing=8)
        title = QLabel("音频参数")
        title.setProperty("role", "sectionTitle")
        self.audio_card.body().addWidget(title)
        self.audio_card.body().addWidget(Divider())
        body = self.audio_card.body()

        self.a_codec_combo = ComboBox()
        self.a_codec_combo.currentIndexChanged.connect(self._on_any_change)
        body.addWidget(field_row("编码器", self.a_codec_combo))

        self.bitrate_combo_row = QWidget()
        br_lay = QHBoxLayout(self.bitrate_combo_row)
        br_lay.setContentsMargins(0, 0, 0, 0)
        self.audio_bitrate_combo = ComboBox()
        for value in PARAMETER_AUDIO_BITRATES:
            self.audio_bitrate_combo.addItem(f"{value} kbps", str(value))
        self.audio_bitrate_combo.addItem("自定义", "custom")
        self.audio_bitrate_combo.currentIndexChanged.connect(self._on_any_change)
        br_lay.addWidget(self.audio_bitrate_combo, 1)
        self.bitrate_combo_field = field_row("音频码率", self.bitrate_combo_row)
        body.addWidget(self.bitrate_combo_field)

        self.bitrate_custom_row = QWidget()
        brc_lay = QHBoxLayout(self.bitrate_custom_row)
        brc_lay.setContentsMargins(0, 0, 0, 0)
        self.audio_bitrate_spin = SpinBox()
        self.audio_bitrate_spin.setRange(8, 2000)
        self.audio_bitrate_spin.setValue(192)
        self.audio_bitrate_spin.setSuffix(" kbps")
        self.audio_bitrate_spin.valueChanged.connect(self._on_any_change)
        brc_lay.addWidget(self.audio_bitrate_spin, 1)
        self.bitrate_custom_field = field_row("自定义码率", self.bitrate_custom_row)
        body.addWidget(self.bitrate_custom_field)

        self.lossless_hint = QLabel("当前为无损音频格式，无需设置码率")
        self.lossless_hint.setProperty("role", "muted")
        body.addWidget(self.lossless_hint)

        self.sample_rate_combo = ComboBox()
        self.sample_rate_combo.addItem("原始采样率", "original")
        for rate in PARAMETER_SAMPLE_RATES:
            self.sample_rate_combo.addItem(f"{rate} Hz", str(rate))
        self.sample_rate_combo.currentIndexChanged.connect(self._on_any_change)
        body.addWidget(field_row("采样率", self.sample_rate_combo))

        self.channels_combo = ComboBox()
        for label, data in (
            ("原始声道", "original"),
            ("单声道 (Mono)", "mono"),
            ("立体声 (Stereo)", "stereo"),
            ("5.1 声道", "5.1"),
        ):
            self.channels_combo.addItem(label, data)
        self.channels_combo.currentIndexChanged.connect(self._on_any_change)
        body.addWidget(field_row("声道", self.channels_combo))

        self.bit_depth_combo = ComboBox()
        self.bit_depth_combo.addItem("16 bit", 16)
        self.bit_depth_combo.addItem("24 bit", 24)
        self.bit_depth_combo.currentIndexChanged.connect(self._on_any_change)
        self.bit_depth_field = field_row("位深", self.bit_depth_combo)
        body.addWidget(self.bit_depth_field)

        self.audio_hq_hint = QLabel("位深与高级重采样仅对无损音频（FLAC / WAV / AIFF / ALAC / WavPack 等）生效")
        self.audio_hq_hint.setProperty("role", "muted")
        self.audio_hq_hint.setWordWrap(True)
        body.addWidget(self.audio_hq_hint)

        self.volume_spin = DoubleSpinBox()
        self.volume_spin.setRange(-30.0, 30.0)
        self.volume_spin.setSingleStep(1.0)
        self.volume_spin.setDecimals(1)
        self.volume_spin.setValue(0.0)
        self.volume_spin.setSuffix(" dB")
        self.volume_spin.valueChanged.connect(self._on_any_change)
        body.addWidget(field_row("音量增益", self.volume_spin))

        self.loudnorm_check = QCheckBox("响度标准化 (Loudnorm，适合手机/播客)")
        self.loudnorm_check.toggled.connect(self._on_any_change)
        body.addWidget(self.loudnorm_check)

        fade_row = QWidget()
        fade_lay = QHBoxLayout(fade_row)
        fade_lay.setContentsMargins(0, 0, 0, 0)
        fade_lay.setSpacing(6)
        self.fade_in_spin = DoubleSpinBox()
        self.fade_in_spin.setRange(0.0, 60.0)
        self.fade_in_spin.setSingleStep(0.5)
        self.fade_in_spin.setDecimals(1)
        self.fade_in_spin.setPrefix("淡入 ")
        self.fade_in_spin.setSuffix(" s")
        self.fade_in_spin.valueChanged.connect(self._on_any_change)
        self.fade_out_spin = DoubleSpinBox()
        self.fade_out_spin.setRange(0.0, 60.0)
        self.fade_out_spin.setSingleStep(0.5)
        self.fade_out_spin.setDecimals(1)
        self.fade_out_spin.setPrefix("淡出 ")
        self.fade_out_spin.setSuffix(" s")
        self.fade_out_spin.valueChanged.connect(self._on_any_change)
        fade_lay.addWidget(self.fade_in_spin, 1)
        fade_lay.addWidget(self.fade_out_spin, 1)
        body.addWidget(field_row("淡入淡出", fade_row))

        self.audio_adv_section = CollapsibleSection("高级重采样设置", expanded=False)
        body.addWidget(self.audio_adv_section)
        adv = self.audio_adv_section.body_layout

        self.res_filter_spin = SpinBox()
        self.res_filter_spin.setRange(4, 512)
        self.res_filter_spin.setValue(int(RESAMPLE_DEFAULTS[0]))
        self.res_filter_spin.setToolTip("filter_size：滤波器长度。值较大通常处理更慢，默认 128。")
        self.res_filter_spin.valueChanged.connect(self._on_any_change)
        adv.addWidget(field_row("滤波器长度 filter_size", self.res_filter_spin, 150))

        self.res_phase_spin = SpinBox()
        self.res_phase_spin.setRange(0, 16)
        self.res_phase_spin.setValue(int(RESAMPLE_DEFAULTS[1]))
        self.res_phase_spin.setToolTip("phase_shift：控制相位表的上限（2 的该次方），默认 12。")
        self.res_phase_spin.valueChanged.connect(self._on_any_change)
        adv.addWidget(field_row("相位表 phase_shift", self.res_phase_spin, 150))

        self.res_cutoff_spin = DoubleSpinBox()
        self.res_cutoff_spin.setRange(0.01, 1.0)
        self.res_cutoff_spin.setDecimals(3)
        self.res_cutoff_spin.setSingleStep(0.01)
        self.res_cutoff_spin.setValue(float(RESAMPLE_DEFAULTS[2]))
        self.res_cutoff_spin.setToolTip("cutoff：滤波截止比例。数值越低，越早衰减频带边缘，默认 0.97。")
        self.res_cutoff_spin.valueChanged.connect(self._on_any_change)
        adv.addWidget(field_row("滤波截止 cutoff", self.res_cutoff_spin, 150))

        self.res_dither_combo = ComboBox()
        for label in DITHER_KEYS:
            self.res_dither_combo.addItem(label, DITHERS[label])
        self.res_dither_combo.setToolTip("dither_method：转为整数位深时用微量噪声降低量化失真。")
        self.res_dither_combo.currentIndexChanged.connect(self._on_any_change)
        adv.addWidget(field_row("抖动方式 dither_method", self.res_dither_combo, 150))

        derived_row = QHBoxLayout()
        derived_row.setSpacing(8)
        self.res_derived_label = QLabel("osf=s16    output_sample_bits=16")
        self.res_derived_label.setProperty("role", "muted")
        derived_row.addWidget(self.res_derived_label, 1)
        self.res_reset_btn = QPushButton("恢复默认")
        apply_icon(self.res_reset_btn, "refresh", 14, self.theme, "muted")
        self.res_reset_btn.setProperty("role", "ghost")
        self.res_reset_btn.clicked.connect(self._reset_resample_advanced)
        derived_row.addWidget(self.res_reset_btn)
        adv.addLayout(derived_row)
        self._content_layout.addWidget(self.audio_card)

    def _reset_resample_advanced(self) -> None:
        self._loading = True
        self.res_filter_spin.setValue(int(RESAMPLE_DEFAULTS[0]))
        self.res_phase_spin.setValue(int(RESAMPLE_DEFAULTS[1]))
        self.res_cutoff_spin.setValue(float(RESAMPLE_DEFAULTS[2]))
        idx = self.res_dither_combo.findText(str(RESAMPLE_DEFAULTS[3]))
        if idx >= 0:
            self.res_dither_combo.setCurrentIndex(idx)
        self._loading = False
        self._on_any_change()

    def _build_processing_card(self) -> None:
        card = Card(padding=12, spacing=6)
        self.processing_section = CollapsibleSection("画面与声音处理", expanded=False)
        card.body().addWidget(self.processing_section)
        body = self.processing_section.body_layout

        self.trim_start_edit = QLineEdit()
        self.trim_start_edit.setPlaceholderText("如 00:00:05 或 5（留空=从头）")
        self.trim_start_edit.textChanged.connect(self._on_any_change)
        self.trim_start_row = field_row("起始时间", self.trim_start_edit)
        body.addWidget(self.trim_start_row)

        self.trim_end_edit = QLineEdit()
        self.trim_end_edit.setPlaceholderText("如 00:01:30 或 90（留空=到结尾）")
        self.trim_end_edit.textChanged.connect(self._on_any_change)
        self.trim_end_row = field_row("结束时间", self.trim_end_edit)
        body.addWidget(self.trim_end_row)

        self.speed_spin = DoubleSpinBox()
        self.speed_spin.setRange(0.25, 4.0)
        self.speed_spin.setSingleStep(0.25)
        self.speed_spin.setDecimals(2)
        self.speed_spin.setValue(1.0)
        self.speed_spin.setSuffix(" x")
        self.speed_spin.valueChanged.connect(self._on_any_change)
        self.speed_row = field_row("播放速度", self.speed_spin)
        body.addWidget(self.speed_row)

        self.rotate_combo = ComboBox()
        for label, data in (
            ("不旋转", "0"),
            ("顺时针 90°", "90"),
            ("旋转 180°", "180"),
            ("逆时针 90°", "270"),
        ):
            self.rotate_combo.addItem(label, data)
        self.rotate_combo.currentIndexChanged.connect(self._on_any_change)
        self.rotate_row = field_row("旋转", self.rotate_combo)
        body.addWidget(self.rotate_row)

        self.flip_row_widget = QWidget()
        flip_lay = QHBoxLayout(self.flip_row_widget)
        flip_lay.setContentsMargins(0, 0, 0, 0)
        flip_lay.setSpacing(10)
        self.flip_h_check = QCheckBox("水平翻转")
        self.flip_h_check.toggled.connect(self._on_any_change)
        self.flip_v_check = QCheckBox("垂直翻转")
        self.flip_v_check.toggled.connect(self._on_any_change)
        flip_lay.addWidget(self.flip_h_check)
        flip_lay.addWidget(self.flip_v_check)
        flip_lay.addStretch(1)
        self.flip_row = field_row("翻转", self.flip_row_widget)
        body.addWidget(self.flip_row)

        crop1 = QWidget()
        c1_lay = QHBoxLayout(crop1)
        c1_lay.setContentsMargins(0, 0, 0, 0)
        c1_lay.setSpacing(6)
        self.crop_w_spin = self._make_crop_spin()
        self.crop_h_spin = self._make_crop_spin()
        c1_lay.addWidget(self.crop_w_spin, 1)
        c1_lay.addWidget(self._small_label("宽"))
        c1_lay.addWidget(self.crop_h_spin, 1)
        c1_lay.addWidget(self._small_label("高"))
        self.crop_row1 = field_row("画面裁剪", crop1)
        body.addWidget(self.crop_row1)

        crop2 = QWidget()
        c2_lay = QHBoxLayout(crop2)
        c2_lay.setContentsMargins(0, 0, 0, 0)
        c2_lay.setSpacing(6)
        self.crop_x_spin = self._make_crop_spin()
        self.crop_y_spin = self._make_crop_spin()
        c2_lay.addWidget(self.crop_x_spin, 1)
        c2_lay.addWidget(self._small_label("X"))
        c2_lay.addWidget(self.crop_y_spin, 1)
        c2_lay.addWidget(self._small_label("Y"))
        self.crop_row2 = field_row("裁剪起点", crop2)
        body.addWidget(self.crop_row2)

        self.remove_audio_check = QCheckBox("去除音轨（输出无声视频）")
        self.remove_audio_check.toggled.connect(self._on_any_change)
        self.remove_audio_row = QWidget()
        ra_lay = QVBoxLayout(self.remove_audio_row)
        ra_lay.setContentsMargins(0, 0, 0, 0)
        ra_lay.addWidget(self.remove_audio_check)
        body.addWidget(self.remove_audio_row)

        self._content_layout.addWidget(card)

    def _make_crop_spin(self) -> SpinBox:
        spin = SpinBox()
        spin.setRange(0, 20000)
        spin.setValue(0)
        spin.valueChanged.connect(self._on_any_change)
        return spin

    def _small_label(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setProperty("role", "muted")
        return label

    def _build_watermark_card(self) -> None:
        card = Card(padding=12, spacing=6)
        self.watermark_section = CollapsibleSection("水印", expanded=False)
        card.body().addWidget(self.watermark_section)
        body = self.watermark_section.body_layout
        self._wm_rows: list[QWidget] = []

        self.wm_type_combo = ComboBox()
        for label, data in (("无水印", "none"), ("文字水印", "text"), ("图片水印", "image")):
            self.wm_type_combo.addItem(label, data)
        self.wm_type_combo.currentIndexChanged.connect(self._on_any_change)
        body.addWidget(field_row("水印类型", self.wm_type_combo))

        self.wm_text_edit = QLineEdit()
        self.wm_text_edit.setPlaceholderText("输入水印文字，如 © My Channel")
        self.wm_text_edit.textChanged.connect(self._on_any_change)
        self.wm_text_row = field_row("文字内容", self.wm_text_edit)
        body.addWidget(self.wm_text_row)
        self._wm_rows.append(self.wm_text_row)

        self.wm_size_spin = SpinBox()
        self.wm_size_spin.setRange(8, 200)
        self.wm_size_spin.setValue(28)
        self.wm_size_spin.setSuffix(" px")
        self.wm_size_spin.valueChanged.connect(self._on_any_change)
        self.wm_size_row = field_row("字号", self.wm_size_spin)
        body.addWidget(self.wm_size_row)
        self._wm_rows.append(self.wm_size_row)

        color_row_widget = QWidget()
        color_lay = QHBoxLayout(color_row_widget)
        color_lay.setContentsMargins(0, 0, 0, 0)
        color_lay.setSpacing(8)
        self.wm_color_swatch = QLabel()
        self.wm_color_swatch.setFixedSize(20, 20)
        color_lay.addWidget(self.wm_color_swatch)
        self.wm_color_btn = QPushButton("选择颜色")
        self.wm_color_btn.clicked.connect(self._pick_watermark_color)
        color_lay.addWidget(self.wm_color_btn)
        color_lay.addStretch(1)
        self.wm_color_row = field_row("颜色", color_row_widget)
        body.addWidget(self.wm_color_row)
        self._wm_rows.append(self.wm_color_row)

        opacity_widget = QWidget()
        op_lay = QHBoxLayout(opacity_widget)
        op_lay.setContentsMargins(0, 0, 0, 0)
        op_lay.setSpacing(8)
        self.wm_opacity_slider = Slider(Qt.Orientation.Horizontal)
        self.wm_opacity_slider.setRange(5, 100)
        self.wm_opacity_slider.setValue(70)
        self.wm_opacity_slider.valueChanged.connect(self._on_opacity_changed)
        self.wm_opacity_label = QLabel("70%")
        self.wm_opacity_label.setProperty("role", "value")
        self.wm_opacity_label.setFixedWidth(40)
        self.wm_opacity_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        op_lay.addWidget(self.wm_opacity_slider, 1)
        op_lay.addWidget(self.wm_opacity_label)
        self.wm_opacity_row = field_row("不透明度", opacity_widget)
        body.addWidget(self.wm_opacity_row)
        self._wm_rows.append(self.wm_opacity_row)

        self.wm_position_combo = ComboBox()
        for label, data in (
            ("右下角", "bottom-right"),
            ("左下角", "bottom-left"),
            ("右上角", "top-right"),
            ("左上角", "top-left"),
            ("居中", "center"),
        ):
            self.wm_position_combo.addItem(label, data)
        self.wm_position_combo.currentIndexChanged.connect(self._on_any_change)
        self.wm_position_row = field_row("位置", self.wm_position_combo)
        body.addWidget(self.wm_position_row)
        self._wm_rows.append(self.wm_position_row)

        wm_img_widget = QWidget()
        wi_lay = QHBoxLayout(wm_img_widget)
        wi_lay.setContentsMargins(0, 0, 0, 0)
        wi_lay.setSpacing(6)
        self.wm_image_edit = QLineEdit()
        self.wm_image_edit.setPlaceholderText("选择 png/jpg 图片（建议透明背景 PNG）")
        self.wm_image_edit.textChanged.connect(self._on_any_change)
        wi_lay.addWidget(self.wm_image_edit, 1)
        browse_img = QPushButton("浏览")
        browse_img.clicked.connect(self._browse_watermark_image)
        wi_lay.addWidget(browse_img)
        self.wm_image_row = field_row("图片文件", wm_img_widget)
        body.addWidget(self.wm_image_row)
        self._wm_rows.append(self.wm_image_row)

        self.wm_ratio_spin = SpinBox()
        self.wm_ratio_spin.setRange(5, 80)
        self.wm_ratio_spin.setValue(15)
        self.wm_ratio_spin.setSuffix(" %")
        self.wm_ratio_spin.valueChanged.connect(self._on_any_change)
        self.wm_ratio_row = field_row("宽度占比", self.wm_ratio_spin)
        body.addWidget(self.wm_ratio_row)
        self._wm_rows.append(self.wm_ratio_row)

        self._content_layout.addWidget(card)

    def _build_subtitle_card(self) -> None:
        card = Card(padding=12, spacing=6)
        self.subtitle_section = CollapsibleSection("字幕", expanded=False)
        card.body().addWidget(self.subtitle_section)
        body = self.subtitle_section.body_layout

        sub_widget = QWidget()
        sub_lay = QHBoxLayout(sub_widget)
        sub_lay.setContentsMargins(0, 0, 0, 0)
        sub_lay.setSpacing(6)
        self.subtitle_edit = QLineEdit()
        self.subtitle_edit.setPlaceholderText("选择 .srt / .ass / .ssa 字幕文件")
        self.subtitle_edit.textChanged.connect(self._on_any_change)
        sub_lay.addWidget(self.subtitle_edit, 1)
        sub_browse = QPushButton("浏览")
        sub_browse.clicked.connect(self._browse_subtitle)
        sub_lay.addWidget(sub_browse)
        body.addWidget(field_row("字幕文件", sub_widget))

        self.subtitle_mode_combo = ComboBox()
        for label, data in (("不处理", "off"), ("嵌入为软字幕", "soft"), ("烧录到画面", "burn")):
            self.subtitle_mode_combo.addItem(label, data)
        self.subtitle_mode_combo.currentIndexChanged.connect(self._on_any_change)
        body.addWidget(field_row("嵌入方式", self.subtitle_mode_combo))

        self.subtitle_hint = QLabel("")
        self.subtitle_hint.setProperty("role", "muted")
        self.subtitle_hint.setWordWrap(True)
        body.addWidget(self.subtitle_hint)

        self._content_layout.addWidget(card)

    def _build_output_card(self) -> None:
        card = Card(padding=12, spacing=8)
        title = QLabel("输出设置")
        title.setProperty("role", "sectionTitle")
        card.body().addWidget(title)
        card.body().addWidget(Divider())

        self.out_dir_combo = ComboBox()
        self.out_dir_combo.addItem("与源文件同目录", "source")
        self.out_dir_combo.addItem("自定义目录", "custom")
        self.out_dir_combo.currentIndexChanged.connect(self._on_any_change)
        card.body().addWidget(field_row("输出目录", self.out_dir_combo))

        dir_widget = QWidget()
        dir_lay = QHBoxLayout(dir_widget)
        dir_lay.setContentsMargins(0, 0, 0, 0)
        dir_lay.setSpacing(6)
        self.out_dir_edit = QLineEdit()
        self.out_dir_edit.setPlaceholderText("选择输出文件夹")
        self.out_dir_edit.textChanged.connect(self._on_any_change)
        dir_lay.addWidget(self.out_dir_edit, 1)
        browse_dir = QPushButton("浏览")
        browse_dir.clicked.connect(self._browse_output_dir)
        dir_lay.addWidget(browse_dir)
        self.out_dir_row = field_row("选择目录", dir_widget)
        card.body().addWidget(self.out_dir_row)

        self.collision_combo = ComboBox()
        self.collision_combo.addItem("自动重命名（保留已有文件）", "rename")
        self.collision_combo.addItem("覆盖已有文件", "overwrite")
        self.collision_combo.addItem("跳过已存在文件", "skip")
        self.collision_combo.currentIndexChanged.connect(self._on_any_change)
        card.body().addWidget(field_row("同名文件", self.collision_combo))
        self._content_layout_left.addWidget(card)

    # ================================================================== preset
    def _refresh_preset_combo(self, select_name: Optional[str] = None) -> None:
        self._loading = True
        self.preset_combo.clear()
        self.preset_combo.addItem("自定义", "")
        for name, _ in BUILT_IN_PRESETS:
            self.preset_combo.addItem(name, name)
        user_presets = self.preset_store.user_presets
        if user_presets:
            self.preset_combo.insertSeparator(self.preset_combo.count())
            for name, _ in user_presets:
                self.preset_combo.addItem(f"★ {name}", name)
        if select_name:
            idx = self.preset_combo.findData(select_name)
            self.preset_combo.setCurrentIndex(idx if idx >= 0 else 0)
        else:
            self.preset_combo.setCurrentIndex(0)
        self._loading = False

    def _on_preset_selected(self, _index: int) -> None:
        if self._loading:
            return
        name = self.preset_combo.currentData()
        if not name:
            return
        patch = self.preset_store.get(name)
        if patch is None:
            return
        opts = preset_options(patch)
        self.set_options(opts, emit=True)
        self._loading = True
        idx = self.preset_combo.findData(name)
        if idx >= 0:
            self.preset_combo.setCurrentIndex(idx)
        self._loading = False

    def _on_save_preset(self) -> None:
        name, ok = QInputDialog.getText(self, "保存预设", "请输入预设名称：")
        if not ok:
            return
        name = (name or "").strip()
        if not name:
            QMessageBox.warning(self, "保存预设", "预设名称不能为空。")
            return
        if self.preset_store.is_built_in(name):
            QMessageBox.warning(self, "保存预设", "不能覆盖内置预设，请换一个名称。")
            return
        try:
            self.preset_store.save_user_preset(name, self._options)
        except ValueError as exc:
            QMessageBox.warning(self, "保存预设", str(exc))
            return
        self._refresh_preset_combo(select_name=name)
        self._loading = True
        idx = self.preset_combo.findData(name)
        if idx >= 0:
            self.preset_combo.setCurrentIndex(idx)
        self._loading = False

    def _on_delete_preset(self) -> None:
        if self.preset_combo.currentIndex() <= 0:
            QMessageBox.information(self, "删除预设", "请先在预设下拉框中选择一个用户预设。")
            return
        name = self.preset_combo.currentData()
        if not name:
            return
        if self.preset_store.is_built_in(name):
            QMessageBox.information(self, "删除预设", "内置预设不可删除。")
            return
        reply = QMessageBox.question(
            self, "删除预设", f"确定删除预设「{name}」吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.preset_store.delete_user_preset(name)
            self._refresh_preset_combo()

    # ================================================================== populate / sync
    def _rebuild_combos(self, fmt: FormatSpec) -> None:
        # Video codec combo
        self.v_codec_combo.blockSignals(True)
        self.v_codec_combo.clear()
        if fmt.kind == "video" and fmt.key != "gif":
            default_label = VIDEO_CODECS[fmt.default_vcodec].label if fmt.default_vcodec in VIDEO_CODECS else ""
            self.v_codec_combo.addItem(f"自动（{default_label}）", "auto")
            for key in fmt.vcodecs:
                spec = VIDEO_CODECS.get(key)
                if spec is not None:
                    self.v_codec_combo.addItem(spec.label, key)
            idx = self.v_codec_combo.findData(self._options.v_codec)
            self.v_codec_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.v_codec_combo.blockSignals(False)

        # Audio codec combo
        self.a_codec_combo.blockSignals(True)
        self.a_codec_combo.clear()
        if fmt.kind == "video":
            if fmt.default_acodec in AUDIO_CODECS:
                self.a_codec_combo.addItem(f"自动（{AUDIO_CODECS[fmt.default_acodec].label}）", "auto")
            for key in fmt.acodecs:
                spec = AUDIO_CODECS.get(key)
                if spec is not None:
                    self.a_codec_combo.addItem(spec.label, key)
            idx = self.a_codec_combo.findData(self._options.a_codec)
            self.a_codec_combo.setCurrentIndex(idx if idx >= 0 else 0)
            self.a_codec_combo.setEnabled(True)
        elif fmt.kind == "audio":
            spec = AUDIO_CODECS.get(fmt.default_acodec)
            label = spec.label if spec else fmt.default_acodec
            self.a_codec_combo.addItem(label, fmt.default_acodec)
            self.a_codec_combo.setCurrentIndex(0)
            self.a_codec_combo.setEnabled(False)
        else:
            self.a_codec_combo.addItem("无需音频编码", "")
            self.a_codec_combo.setCurrentIndex(0)
            self.a_codec_combo.setEnabled(False)
        self.a_codec_combo.blockSignals(False)

    def _set_combo_data(self, combo: ComboBox, value: Any, fallback_index: int = 0) -> None:
        idx = combo.findData(value)
        combo.setCurrentIndex(idx if idx >= 0 else fallback_index)

    def _populate_controls(self) -> None:
        opts = self._options
        fmt = ALL_FORMATS.get(opts.target_format, ALL_FORMATS["mp4"])

        prev_loading = self._loading
        self._loading = True
        for kind, combo in self._format_combos.items():
            if kind == fmt.kind:
                idx = combo.findData(opts.target_format)
                combo.setCurrentIndex(idx if idx >= 0 else -1)
            else:
                combo.setCurrentIndex(-1)
        self._loading = prev_loading

        self.image_quality_spin.setValue(max(1, min(100, int(opts.image_quality or 85))))
        self._set_combo_data(self.image_size_combo, opts.image_resize_mode or "original")
        self.image_w_spin.setValue(max(16, min(16384, int(opts.image_width or 1280))))
        self.image_h_spin.setValue(max(16, min(16384, int(opts.image_height or 720))))
        self.image_keep_check.setChecked(bool(opts.image_keep_aspect))

        # video
        self._set_combo_data(self.v_codec_combo, opts.v_codec)
        self._set_combo_data(self.res_combo, opts.resolution_mode)
        self.res_w_spin.setValue(max(64, min(16384, int(opts.width or 1920))))
        self.res_h_spin.setValue(max(64, min(16384, int(opts.height or 1080))))
        self.keep_aspect_check.setChecked(bool(opts.keep_aspect))
        fps_mode = str(opts.fps_mode)
        self._set_combo_data(self.fps_combo, fps_mode)
        self.fps_spin.setValue(max(1, min(120, int(opts.fps or 30))))
        self._set_combo_data(self.quality_combo, opts.quality_mode)
        self.crf_slider.setValue(max(0, min(51, int(opts.crf))))
        self.crf_value_label.setText(str(self.crf_slider.value()))
        self.v_bitrate_spin.setValue(max(50, min(200000, int(opts.video_bitrate_kbps or 2000))))
        self.target_size_spin.setValue(max(1, min(200000, int(opts.target_size_mb or 50))))
        self._set_combo_data(self.speed_combo, opts.encoder_speed)
        self.hw_check.setChecked(bool(opts.hw_accel) and bool(self.tools.hw_available))

        # audio
        if fmt.kind == "audio":
            self._set_combo_data(self.a_codec_combo, fmt.default_acodec)
        else:
            self._set_combo_data(self.a_codec_combo, opts.a_codec)
        bitrate = max(8, min(2000, int(opts.audio_bitrate_kbps or 192)))
        self.audio_bitrate_spin.setValue(bitrate)
        if str(bitrate) in [str(v) for v in PARAMETER_AUDIO_BITRATES]:
            self._set_combo_data(self.audio_bitrate_combo, str(bitrate))
        else:
            self._set_combo_data(self.audio_bitrate_combo, "custom")
        self._set_combo_data(self.sample_rate_combo, str(opts.sample_rate))
        self._set_combo_data(self.channels_combo, opts.channels)
        bits_value = 24 if int(opts.audio_bit_depth or 16) == 24 else 16
        self._set_combo_data(self.bit_depth_combo, bits_value)
        self.res_filter_spin.setValue(max(4, min(512, int(opts.resample_filter_size or 128))))
        self.res_phase_spin.setValue(max(0, min(16, int(opts.resample_phase_shift or 12))))
        self.res_cutoff_spin.setValue(max(0.01, min(1.0, float(opts.resample_cutoff or 0.97))))
        self._set_combo_data(self.res_dither_combo, str(opts.resample_dither or "triangular"))
        self.volume_spin.setValue(max(-30.0, min(30.0, float(opts.volume_db or 0.0))))
        self.loudnorm_check.setChecked(bool(opts.loudnorm))
        self.fade_in_spin.setValue(max(0.0, min(60.0, float(opts.fade_in_s or 0.0))))
        self.fade_out_spin.setValue(max(0.0, min(60.0, float(opts.fade_out_s or 0.0))))

        # processing
        self.trim_start_edit.setText("" if opts.trim_start_s <= 0 else f"{opts.trim_start_s:g}")
        self.trim_end_edit.setText("" if opts.trim_end_s <= 0 else f"{opts.trim_end_s:g}")
        for edit in (self.trim_start_edit, self.trim_end_edit):
            edit.setProperty("invalid", False)
            repolish(edit)
        self.speed_spin.setValue(max(0.25, min(4.0, float(opts.speed or 1.0))))
        self._set_combo_data(self.rotate_combo, str(int(opts.rotate or 0)))
        self.flip_h_check.setChecked(bool(opts.flip_h))
        self.flip_v_check.setChecked(bool(opts.flip_v))
        self.crop_w_spin.setValue(max(0, min(20000, int(opts.crop_w or 0))))
        self.crop_h_spin.setValue(max(0, min(20000, int(opts.crop_h or 0))))
        self.crop_x_spin.setValue(max(0, min(20000, int(opts.crop_x or 0))))
        self.crop_y_spin.setValue(max(0, min(20000, int(opts.crop_y or 0))))
        self.remove_audio_check.setChecked(bool(opts.remove_audio))

        # watermark
        self._set_combo_data(self.wm_type_combo, opts.watermark_type)
        self.wm_text_edit.setText(opts.watermark_text or "")
        self.wm_size_spin.setValue(max(8, min(200, int(opts.watermark_font_size or 28))))
        self.wm_opacity_slider.setValue(int(max(0.05, min(1.0, float(opts.watermark_opacity or 0.7))) * 100))
        self.wm_opacity_label.setText(f"{self.wm_opacity_slider.value()}%")
        self._set_watermark_color(opts.watermark_color or "#FFFFFF")
        self._set_combo_data(self.wm_position_combo, opts.watermark_position)
        self.wm_image_edit.setText(opts.watermark_image or "")
        self.wm_ratio_spin.setValue(int(max(5, min(80, float(opts.watermark_width_ratio or 0.15) * 100))))

        # subtitle
        self.subtitle_edit.setText(opts.subtitle_path or "")
        self._set_combo_data(self.subtitle_mode_combo, opts.subtitle_mode or "off")

        # output
        self._set_combo_data(self.out_dir_combo, opts.output_dir_mode)
        self.out_dir_edit.setText(opts.custom_output_dir or "")
        self._set_combo_data(self.collision_combo, opts.collision_policy)

    def _set_watermark_color(self, hex_color: str) -> None:
        try:
            qc = QColor(hex_color)
            if not qc.isValid():
                raise ValueError
        except ValueError:
            qc = QColor("#FFFFFF")
            hex_color = "#FFFFFF"
        self.wm_color_swatch.setStyleSheet(
            f"background-color: {hex_color}; border-radius: 5px; border: 1px solid rgba(128,128,128,0.45);"
        )
        self.wm_color_btn.setText(hex_color.upper())

    def _read_time_edit(self, edit: QLineEdit, current: float) -> float:
        text = edit.text().strip()
        if not text:
            self._set_invalid(edit, False)
            return 0.0
        try:
            value = parse_time_to_seconds(text)
        except (ValueError, TypeError):
            self._set_invalid(edit, True)
            return current
        self._set_invalid(edit, False)
        return value

    @staticmethod
    def _set_invalid(widget: QWidget, invalid: bool) -> None:
        if bool(widget.property("invalid")) != invalid:
            widget.setProperty("invalid", invalid)
            repolish(widget)

    def _sync_from_controls(self) -> None:
        opts = self._options
        fmt = ALL_FORMATS.get(opts.target_format, ALL_FORMATS["mp4"])

        opts.v_codec = str(self.v_codec_combo.currentData() or "auto")
        opts.resolution_mode = str(self.res_combo.currentData() or "original")
        opts.width = int(self.res_w_spin.value())
        opts.height = int(self.res_h_spin.value())
        opts.keep_aspect = bool(self.keep_aspect_check.isChecked())
        opts.fps_mode = str(self.fps_combo.currentData() or "original")
        opts.fps = int(self.fps_spin.value())
        opts.quality_mode = str(self.quality_combo.currentData() or "crf")
        opts.crf = int(self.crf_slider.value())
        opts.video_bitrate_kbps = int(self.v_bitrate_spin.value())
        opts.target_size_mb = int(self.target_size_spin.value())
        opts.encoder_speed = str(self.speed_combo.currentData() or "medium")
        opts.hw_accel = bool(self.hw_check.isChecked()) and bool(self.tools.hw_available)

        if fmt.kind == "audio":
            opts.a_codec = str(self.a_codec_combo.currentData() or fmt.default_acodec)
        else:
            opts.a_codec = str(self.a_codec_combo.currentData() or "auto")
        if self.audio_bitrate_combo.currentData() == "custom":
            opts.audio_bitrate_kbps = int(self.audio_bitrate_spin.value())
        else:
            try:
                opts.audio_bitrate_kbps = int(self.audio_bitrate_combo.currentData() or 192)
            except (TypeError, ValueError):
                opts.audio_bitrate_kbps = 192
        opts.sample_rate = str(self.sample_rate_combo.currentData() or "original")
        opts.channels = str(self.channels_combo.currentData() or "original")
        opts.audio_bit_depth = 24 if int(self.bit_depth_combo.currentData() or 16) == 24 else 16
        opts.resample_filter_size = int(self.res_filter_spin.value())
        opts.resample_phase_shift = int(self.res_phase_spin.value())
        opts.resample_cutoff = float(self.res_cutoff_spin.value())
        opts.resample_dither = str(self.res_dither_combo.currentData() or "triangular")
        opts.volume_db = float(self.volume_spin.value())
        opts.loudnorm = bool(self.loudnorm_check.isChecked())
        opts.fade_in_s = float(self.fade_in_spin.value())
        opts.fade_out_s = float(self.fade_out_spin.value())

        opts.trim_start_s = self._read_time_edit(self.trim_start_edit, opts.trim_start_s)
        opts.trim_end_s = self._read_time_edit(self.trim_end_edit, opts.trim_end_s)
        opts.speed = float(self.speed_spin.value())
        opts.rotate = int(self.rotate_combo.currentData() or 0)
        opts.flip_h = bool(self.flip_h_check.isChecked())
        opts.flip_v = bool(self.flip_v_check.isChecked())
        opts.crop_w = int(self.crop_w_spin.value())
        opts.crop_h = int(self.crop_h_spin.value())
        opts.crop_x = int(self.crop_x_spin.value())
        opts.crop_y = int(self.crop_y_spin.value())
        opts.remove_audio = bool(self.remove_audio_check.isChecked())

        opts.watermark_type = str(self.wm_type_combo.currentData() or "none")
        opts.watermark_text = self.wm_text_edit.text()
        opts.watermark_font_size = int(self.wm_size_spin.value())
        opts.watermark_opacity = float(self.wm_opacity_slider.value()) / 100.0
        opts.watermark_position = str(self.wm_position_combo.currentData() or "bottom-right")
        opts.watermark_image = self.wm_image_edit.text().strip()
        opts.watermark_width_ratio = float(self.wm_ratio_spin.value()) / 100.0

        opts.subtitle_path = self.subtitle_edit.text().strip()
        opts.subtitle_mode = str(self.subtitle_mode_combo.currentData() or "off")

        opts.image_quality = int(self.image_quality_spin.value())
        opts.image_resize_mode = str(self.image_size_combo.currentData() or "original")
        opts.image_width = int(self.image_w_spin.value())
        opts.image_height = int(self.image_h_spin.value())
        opts.image_keep_aspect = bool(self.image_keep_check.isChecked())

        opts.output_dir_mode = str(self.out_dir_combo.currentData() or "source")
        opts.custom_output_dir = self.out_dir_edit.text().strip()
        opts.collision_policy = str(self.collision_combo.currentData() or "rename")

    # ================================================================== refresh
    def _refresh_dynamic(self) -> None:
        opts = self._options
        fmt = ALL_FORMATS.get(opts.target_format, ALL_FORMATS["mp4"])
        is_video_like = fmt.kind == "video" and fmt.key != "gif"
        is_gif = fmt.key == "gif"

        self.gif_hint_card.setVisible(is_gif)
        self.video_card.setVisible(is_video_like)
        self.audio_card.setVisible(fmt.kind in ("video", "audio") and not is_gif)

        is_image = fmt.kind == "image"
        processing_card = self.processing_section.parentWidget()
        if processing_card is not None:
            processing_card.setVisible(fmt.kind in ("video", "audio", "image") and not is_gif)
        wm_card = self.watermark_section.parentWidget()
        if wm_card is not None:
            wm_card.setVisible(is_video_like)
        sub_card = self.subtitle_section.parentWidget()
        if sub_card is not None:
            sub_card.setVisible(is_video_like)

        self.image_quality_field.setVisible(is_image and fmt.key in ("jpg", "webp", "pdf"))
        self.image_size_field.setVisible(is_image)
        self.image_custom_field.setVisible(is_image and self.image_size_combo.currentData() == "custom")

        # Video controls
        if is_video_like:
            res_mode = self.res_combo.currentData()
            self.res_custom_field.setVisible(res_mode == "custom")
            self.keep_aspect_check.setEnabled(res_mode != "original")
            self.fps_custom_field.setVisible(self.fps_combo.currentData() == "custom")
            qmode = self.quality_combo.currentData()
            self.crf_field.setVisible(qmode == "crf")
            self.bitrate_field.setVisible(qmode == "bitrate")
            self.target_field.setVisible(qmode == "target_size")
            hw_ok = bool(self.tools.hw_available)
            self.hw_check.setEnabled(hw_ok)
            if not hw_ok and self.hw_check.isChecked():
                self._loading = True
                self.hw_check.setChecked(False)
                self._loading = False
                self._options.hw_accel = False

        # Audio controls
        if fmt.kind in ("video", "audio") and not is_gif:
            a_data = self.a_codec_combo.currentData()
            if fmt.kind == "audio":
                resolved_a = fmt.default_acodec
            else:
                resolved_a = fmt.default_acodec if a_data in ("auto", None) else str(a_data)
            spec = AUDIO_CODECS.get(resolved_a or "")
            lossless = bool(spec and spec.lossless)
            self.lossless_hint.setVisible(lossless)
            self.bitrate_combo_field.setVisible(not lossless)
            self.bitrate_custom_field.setVisible(not lossless and self.audio_bitrate_combo.currentData() == "custom")

            hq_supported = bool(resolved_a and resolved_a in HQ_LOSSLESS_AUDIO_CODECS)
            self.bit_depth_combo.setEnabled(hq_supported)
            self.audio_adv_section.setEnabled(hq_supported)
            self.audio_hq_hint.setVisible(not hq_supported)
            bits_preview = 24 if int(self.bit_depth_combo.currentData() or 16) == 24 else 16
            osf_preview = "s16" if bits_preview == 16 else "s32"
            self.res_derived_label.setText(f"osf={osf_preview}    output_sample_bits={bits_preview}")

        # Processing rows: visual ops apply to video and image targets
        visual_ops = is_video_like or is_image
        for widget in (self.rotate_row, self.flip_row, self.crop_row1, self.crop_row2):
            widget.setVisible(visual_ops)
        self.remove_audio_row.setVisible(is_video_like)
        for widget in (self.trim_start_row, self.trim_end_row, self.speed_row):
            widget.setVisible(fmt.kind in ("video", "audio") and not is_gif)

        # Watermark rows
        wm_type = self.wm_type_combo.currentData()
        for widget in self._wm_rows:
            widget.setVisible(False)
        if wm_type == "text":
            for widget in (self.wm_text_row, self.wm_size_row, self.wm_color_row, self.wm_opacity_row, self.wm_position_row):
                widget.setVisible(True)
        elif wm_type == "image":
            for widget in (self.wm_image_row, self.wm_ratio_row, self.wm_opacity_row, self.wm_position_row):
                widget.setVisible(True)

        # Subtitle options availability
        if is_video_like:
            burn_ok = self.tools.has_filter("subtitles")
            soft_ok = bool(fmt.soft_sub)
            for mode, ok in (("soft", soft_ok), ("burn", burn_ok)):
                idx = self.subtitle_mode_combo.findData(mode)
                if idx >= 0:
                    item = self.subtitle_mode_combo.model().item(idx)
                    if item is not None:
                        item.setEnabled(ok)
            current = self.subtitle_mode_combo.currentData()
            if (current == "soft" and not soft_ok) or (current == "burn" and not burn_ok):
                self._loading = True
                self.subtitle_mode_combo.setCurrentIndex(self.subtitle_mode_combo.findData("off"))
                self._loading = False
                self._options.subtitle_mode = "off"
            hints: list[str] = []
            if not burn_ok:
                hints.append("当前 FFmpeg 不支持字幕烧录（缺少 libass），仅可使用软字幕嵌入。")
            if not soft_ok:
                hints.append(f"{fmt.label} 不支持软字幕嵌入，可选择 MP4/MKV 或使用烧录。")
            self.subtitle_hint.setText(" ".join(hints))
            self.subtitle_hint.setVisible(bool(hints))

        # Output
        self.out_dir_row.setVisible(self.out_dir_combo.currentData() == "custom")

    # ================================================================== handlers
    def _on_format_combo_activated(self, combo: ComboBox) -> None:
        if self._loading:
            return
        key = combo.currentData()
        if not key or key not in ALL_FORMATS:
            return
        self._apply_target_format(str(key))

    def _apply_target_format(self, key: str) -> None:
        if key not in ALL_FORMATS:
            return
        self._sync_from_controls()
        if self._options.target_format == key:
            return
        self._options.target_format = key
        fmt = ALL_FORMATS[key]
        self._loading = True
        if self._options.v_codec != "auto" and self._options.v_codec not in fmt.vcodecs:
            self._options.v_codec = "auto"
        if self._options.a_codec != "auto" and self._options.a_codec not in fmt.acodecs:
            self._options.a_codec = "auto"
        self._rebuild_combos(fmt)
        self._populate_controls()
        self._loading = False
        self._last_fmt_key = key
        self._refresh_dynamic()
        self._reset_preset_combo()
        self.optionsChanged.emit()

    def _on_any_change(self, *_args) -> None:
        if self._loading:
            return
        self._sync_from_controls()
        self._refresh_dynamic()
        self._reset_preset_combo()
        self.optionsChanged.emit()

    def _reset_preset_combo(self) -> None:
        if self.preset_combo.currentIndex() != 0:
            self._loading = True
            self.preset_combo.setCurrentIndex(0)
            self._loading = False

    def _on_crf_changed(self, value: int) -> None:
        self.crf_value_label.setText(str(value))
        self._on_any_change()

    def _on_opacity_changed(self, value: int) -> None:
        self.wm_opacity_label.setText(f"{value}%")
        self._on_any_change()

    def _pick_watermark_color(self) -> None:
        current = QColor(self._options.watermark_color or "#FFFFFF")
        chosen = QColorDialog.getColor(current, self, "选择水印颜色")
        if chosen.isValid():
            self._set_watermark_color(chosen.name().upper())
            self._options.watermark_color = chosen.name().upper()
            self._reset_preset_combo()
            self.optionsChanged.emit()

    def _browse_watermark_image(self) -> None:
        start_dir = self.wm_image_edit.text().strip() or ""
        path, _ = QFileDialog.getOpenFileName(
            self, "选择水印图片", start_dir, "图片文件 (*.png *.jpg *.jpeg *.bmp *.webp);;所有文件 (*.*)"
        )
        if path:
            self.wm_image_edit.setText(path)

    def _browse_subtitle(self) -> None:
        start_dir = self.subtitle_edit.text().strip() or ""
        path, _ = QFileDialog.getOpenFileName(
            self, "选择字幕文件", start_dir, "字幕文件 (*.srt *.ass *.ssa);;所有文件 (*.*)"
        )
        if path:
            self.subtitle_edit.setText(path)

    def _browse_output_dir(self) -> None:
        start_dir = self.out_dir_edit.text().strip() or ""
        path = QFileDialog.getExistingDirectory(self, "选择输出目录", start_dir)
        if path:
            self.out_dir_edit.setText(path)

    # ================================================================== public API
    def refresh_capabilities(self) -> None:
        if self.tools.hw_available:
            self.hw_check.setToolTip(self.tools.hw_desc())
        else:
            self.hw_check.setToolTip("未检测到可用的硬件编码器（NVENC / AMF / QSV），将使用软件编码")
        self._refresh_dynamic()

    def options(self) -> ConvertOptions:
        return self._options.copy()

    def set_options(self, opts: ConvertOptions, emit: bool = True) -> None:
        fmt_key = opts.target_format if opts.target_format in ALL_FORMATS else "mp4"
        opts.target_format = fmt_key
        self._options = opts.copy()
        self._last_fmt_key = fmt_key
        self._loading = True
        fmt = ALL_FORMATS[fmt_key]
        self._rebuild_combos(fmt)
        self._populate_controls()
        self._loading = False
        self._refresh_dynamic()
        if emit:
            self.optionsChanged.emit()
