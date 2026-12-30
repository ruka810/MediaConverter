"""Mux & trim page: audio/video mux, video trimming (preview timeline) and audio trimming (waveform + mute)."""

from __future__ import annotations

import os
import time
from typing import Optional

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from command_builder import plan_mux, plan_split_audio_only, plan_split_video_only
from formats import (
    ALL_FORMATS,
    AUDIO_CODECS,
    AUDIO_EXTENSIONS,
    AUDIO_FORMAT_KEYS,
    HQ_LOSSLESS_AUDIO_CODECS,
    PARAMETER_AUDIO_BITRATES,
    PARAMETER_SAMPLE_RATES,
    VIDEO_EXTENSIONS,
    VIDEO_FORMAT_KEYS,
)
from icons import apply_icon
from models import ConvertOptions
from paths import ensure_temp_dir
from tasks import PlanRunController
from trim_tools import sanitize_filename
from widgets.common import (
    Card,
    ComboBox,
    Divider,
    DoubleSpinBox,
    OutputDirRow,
    SpinBox,
    TaskControlBar,
    field_row,
)
from widgets.trim_pages import AudioTrimPage, VideoTrimPage

MUX_AUDIO_EXTS = AUDIO_EXTENSIONS | VIDEO_EXTENSIONS


def _ext_filter(exts) -> str:
    patterns = " ".join("*" + ext for ext in sorted(exts))
    return f"支持的文件 ({patterns});;所有文件 (*.*)"


def _resolve_out(folder: str, name_text: str, default_stem: str, ext: str, policy: str) -> Optional[str]:
    stem = sanitize_filename(name_text, default_stem)
    if stem.lower().endswith("." + ext):
        stem = sanitize_filename(stem[: -(len(ext) + 1)], default_stem)
    plain = os.path.join(folder, f"{stem}.{ext}")
    if policy == "skip" and os.path.exists(plain):
        QMessageBox.information(None, "保存位置", "已存在同名输出文件，按「跳过已存在文件」设置跳过。")
        return None
    if policy == "rename":
        candidate = plain
        idx = 1
        while os.path.exists(candidate):
            candidate = os.path.join(folder, f"{stem} ({idx}).{ext}")
            idx += 1
        return candidate
    return plain


class MergePage(QWidget):
    def __init__(self, tools, settings, theme: str = "dark", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.tools = tools
        self.settings = settings
        self.theme = theme
        self._last_output_dir = ""
        self.mode = "mux"
        self.runner = PlanRunController(tools, self)
        self.runner.busyChanged.connect(self._on_busy_changed)
        self.runner.progressChanged.connect(self._on_progress)
        self.runner.statusChanged.connect(self._on_status)
        self.runner.outputAvailable.connect(self._on_output_available)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        header = QVBoxLayout()
        header.setSpacing(2)
        title = QLabel("混流与裁剪")
        title.setProperty("role", "pageTitle")
        subtitle = QLabel("音视频混流：用新音频替换视频原声并合成新文件；视频裁剪：预览画面、拖动时间轴精确裁剪；音频裁剪：波形预览、选区静音与试听")
        subtitle.setProperty("role", "pageSub")
        subtitle.setWordWrap(True)
        header.addWidget(title)
        header.addWidget(subtitle)
        root.addLayout(header)

        seg_bar = QFrame()
        seg_bar.setProperty("segmentBar", True)
        seg_layout = QHBoxLayout(seg_bar)
        seg_layout.setContentsMargins(4, 4, 4, 4)
        seg_layout.setSpacing(4)
        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        self._mode_buttons: dict[str, QPushButton] = {}
        for idx, (key, label, icon_name) in enumerate(
            (("mux", "音视频混流", "film"), ("video", "视频裁剪", "video"), ("audio", "音频裁剪", "audio"))
        ):
            btn = QPushButton(f"  {label}")
            btn.setCheckable(True)
            btn.setProperty("segment", True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            apply_icon(btn, icon_name, 15, theme, "muted")
            self._mode_group.addButton(btn, idx)
            self._mode_buttons[key] = btn
            seg_layout.addWidget(btn)
            btn.clicked.connect(lambda _=False, k=key: self._switch_mode(k))
        seg_layout.addStretch(1)
        root.addWidget(seg_bar)

        self.stack = QStackedWidget()
        self._mux_ui = self._build_mux_page()
        self.video_trim_page = VideoTrimPage(tools, settings, theme=theme)
        self.audio_trim_page = AudioTrimPage(tools, settings, theme=theme)
        self.stack.addWidget(self._mux_ui["page"])
        self.stack.addWidget(self.video_trim_page)
        self.stack.addWidget(self.audio_trim_page)
        root.addWidget(self.stack, 1)

        self._mode_buttons["mux"].setChecked(True)
        self.stack.setCurrentWidget(self._mux_ui["page"])
        self._populate_mux_audio_codecs(str(self._mux_ui["format"].currentData() or "mp4"))

    # ================================================================== mux UI
    def _build_mux_page(self) -> dict:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(14)
        left_card = Card(padding=14, spacing=10)
        t = QLabel("音视频混流（Mux）")
        t.setProperty("role", "sectionTitle")
        left_card.body().addWidget(t)
        left_card.body().addWidget(Divider())

        video_widget = QWidget()
        v_lay = QHBoxLayout(video_widget)
        v_lay.setContentsMargins(0, 0, 0, 0)
        v_lay.setSpacing(6)
        video_edit = QLineEdit()
        video_edit.setPlaceholderText("选择提供画面的视频文件")
        v_lay.addWidget(video_edit, 1)
        v_browse = QPushButton("浏览")
        apply_icon(v_browse, "folder", 14, self.theme, "muted")
        v_browse.clicked.connect(self._browse_mux_video)
        v_lay.addWidget(v_browse)
        left_card.body().addWidget(field_row("视频源", video_widget, 72))

        audio_widget = QWidget()
        a_lay = QHBoxLayout(audio_widget)
        a_lay.setContentsMargins(0, 0, 0, 0)
        a_lay.setSpacing(6)
        audio_edit = QLineEdit()
        audio_edit.setPlaceholderText("选择提供声音的音频或视频文件")
        a_lay.addWidget(audio_edit, 1)
        a_browse = QPushButton("浏览")
        apply_icon(a_browse, "folder", 14, self.theme, "muted")
        a_browse.clicked.connect(self._browse_mux_audio)
        a_lay.addWidget(a_browse)
        left_card.body().addWidget(field_row("音频源", audio_widget, 72))

        split_check = QCheckBox("分离音视频：把视频源拆成独立的画面文件与音频文件（不使用音频源）")
        left_card.body().addWidget(split_check)
        split_mode_combo = ComboBox()
        split_mode_combo.addItem("只保存视频（无声画面）", "video")
        split_mode_combo.addItem("只保存音频（提取音轨）", "audio")
        split_mode_combo.addItem("音视频都保存（各自独立文件）", "both")
        split_mode_combo.setEnabled(False)
        left_card.body().addWidget(field_row("保存内容", split_mode_combo, 72))

        hint = QLabel(
            "将视频源的画面与音频源的声音合成为一个文件：视频原声会被替换；画面编码与目标容器兼容时直接复制，"
            "不兼容时自动按该格式默认编码重新编码。音轨长度选「裁到画面结束」时成品时长以画面为准（过长音频自动裁剪、"
            "不留黑画面尾巴）；选「保留完整音轨」时成品时长取音频与画面的较长者。"
        )
        hint.setProperty("role", "muted")
        hint.setWordWrap(True)
        left_card.body().addWidget(hint)
        tips = QLabel(
            "音频可调：编码、码率、采样率、声道、位深（无损时）、音量增益、响度标准化、淡入淡出、偏移（毫秒）；\n"
            "勾选「保留原视频字幕与元数据」会保留原视频的字幕、附件、元数据和章节。"
        )
        tips.setProperty("role", "muted")
        tips.setWordWrap(True)
        left_card.body().addWidget(tips)
        left_card.body().addStretch(1)
        top.addWidget(left_card, 1)

        card = Card(padding=14, spacing=8)
        t2 = QLabel("输出选项")
        t2.setProperty("role", "sectionTitle")
        card.body().addWidget(t2)
        card.body().addWidget(Divider())

        fmt_combo = ComboBox()
        for key in (k for k in VIDEO_FORMAT_KEYS if k != "gif"):
            spec = ALL_FORMATS[key]
            fmt_combo.addItem(spec.label, key)
            item = fmt_combo.model().item(fmt_combo.count() - 1)
            if item is not None:
                item.setToolTip(f"{spec.label} — {spec.desc}")
        card.body().addWidget(field_row("输出格式", fmt_combo, 74))

        split_audio_format = ComboBox()
        for key in AUDIO_FORMAT_KEYS:
            spec_a = ALL_FORMATS[key]
            split_audio_format.addItem(spec_a.label, key)
            item_a = split_audio_format.model().item(split_audio_format.count() - 1)
            if item_a is not None:
                item_a.setToolTip(f"{spec_a.label} — {spec_a.desc}")
        idx_a = split_audio_format.findData("m4a")
        if idx_a >= 0:
            split_audio_format.setCurrentIndex(idx_a)
        split_audio_format.currentIndexChanged.connect(self._on_split_changed)
        split_audio_row = field_row("分离音频格式", split_audio_format, 74)
        card.body().addWidget(split_audio_row)

        codec_combo = ComboBox()
        codec_combo.currentIndexChanged.connect(self._on_mux_audio_codec_changed)
        card.body().addWidget(field_row("音频编码", codec_combo, 74))

        bitrate_combo = ComboBox()
        for value in PARAMETER_AUDIO_BITRATES:
            bitrate_combo.addItem(f"{value} kbps", str(value))
        idx = bitrate_combo.findData("192")
        if idx >= 0:
            bitrate_combo.setCurrentIndex(idx)
        card.body().addWidget(field_row("音频码率", bitrate_combo, 74))

        sample_rate_combo = ComboBox()
        sample_rate_combo.addItem("原始采样率", "original")
        for rate in PARAMETER_SAMPLE_RATES:
            sample_rate_combo.addItem(f"{rate} Hz", str(rate))
        card.body().addWidget(field_row("采样率", sample_rate_combo, 74))

        channels_combo = ComboBox()
        channels_combo.addItem("原始声道", "original")
        channels_combo.addItem("单声道 (Mono)", "mono")
        channels_combo.addItem("立体声 (Stereo)", "stereo")
        channels_combo.addItem("5.1 声道", "5.1")
        card.body().addWidget(field_row("声道", channels_combo, 74))

        bit_depth_combo = ComboBox()
        bit_depth_combo.addItem("16 bit", 16)
        bit_depth_combo.addItem("24 bit", 24)
        card.body().addWidget(field_row("位深", bit_depth_combo, 74))

        volume_spin = DoubleSpinBox()
        volume_spin.setRange(-30.0, 30.0)
        volume_spin.setSingleStep(1.0)
        volume_spin.setDecimals(1)
        volume_spin.setValue(0.0)
        volume_spin.setSuffix(" dB")
        card.body().addWidget(field_row("音量增益", volume_spin, 74))

        loudnorm_check = QCheckBox("响度标准化 (Loudnorm)")
        card.body().addWidget(loudnorm_check)

        fade_row_widget = QWidget()
        fade_lay = QHBoxLayout(fade_row_widget)
        fade_lay.setContentsMargins(0, 0, 0, 0)
        fade_lay.setSpacing(6)
        fade_in_spin = DoubleSpinBox()
        fade_in_spin.setRange(0.0, 60.0)
        fade_in_spin.setSingleStep(0.5)
        fade_in_spin.setDecimals(1)
        fade_in_spin.setPrefix("淡入 ")
        fade_in_spin.setSuffix(" s")
        fade_out_spin = DoubleSpinBox()
        fade_out_spin.setRange(0.0, 60.0)
        fade_out_spin.setSingleStep(0.5)
        fade_out_spin.setDecimals(1)
        fade_out_spin.setPrefix("淡出 ")
        fade_out_spin.setSuffix(" s")
        fade_lay.addWidget(fade_in_spin, 1)
        fade_lay.addWidget(fade_out_spin, 1)
        card.body().addWidget(field_row("淡入淡出", fade_row_widget, 74))

        offset_spin = SpinBox()
        offset_spin.setRange(-86400000, 86400000)
        offset_spin.setSingleStep(10)
        offset_spin.setValue(0)
        offset_spin.setSuffix(" ms")
        offset_spin.setToolTip("正值让声音延迟，负值让声音提前")
        card.body().addWidget(field_row("音频偏移", offset_spin, 74))

        tail_combo = ComboBox()
        tail_combo.addItem("裁到画面结束（推荐）", "trim")
        tail_combo.addItem("保留完整音轨", "keep")
        card.body().addWidget(field_row("音轨长度", tail_combo, 74))

        keep_extra_check = QCheckBox("保留原视频字幕、附件与元数据")
        keep_extra_check.setChecked(True)
        card.body().addWidget(keep_extra_check)

        collision_combo = ComboBox()
        collision_combo.addItem("自动重命名（保留已有文件）", "rename")
        collision_combo.addItem("覆盖已有文件", "overwrite")
        collision_combo.addItem("跳过已存在文件", "skip")
        card.body().addWidget(field_row("同名文件", collision_combo, 74))

        output = OutputDirRow(self.theme, label_width=74)
        card.body().addWidget(output)

        name_edit = QLineEdit("muxed")
        name_edit.setPlaceholderText("输出文件名（不含扩展名）")
        card.body().addWidget(field_row("文件名", name_edit, 74))
        card.body().addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setFixedWidth(368)
        scroll.setWidget(card)
        top.addWidget(scroll, 0)
        outer.addLayout(top, 1)

        bar = TaskControlBar("开始混流", self.theme)
        outer.addWidget(bar)
        bar.startRequested.connect(self._start_mux)
        bar.cancelRequested.connect(self.runner.cancel)
        bar.openRequested.connect(self._open_output_dir)
        fmt_combo.currentIndexChanged.connect(self._on_mux_format_changed)
        split_check.toggled.connect(self._on_split_changed)
        split_mode_combo.currentIndexChanged.connect(self._on_split_changed)
        return {
            "page": page,
            "video_edit": video_edit,
            "audio_edit": audio_edit,
            "audio_browse": a_browse,
            "split_check": split_check,
            "split_mode": split_mode_combo,
            "split_audio_format": split_audio_format,
            "split_audio_row": split_audio_row,
            "format": fmt_combo,
            "audio_codec": codec_combo,
            "bitrate": bitrate_combo,
            "sample_rate": sample_rate_combo,
            "channels": channels_combo,
            "bit_depth": bit_depth_combo,
            "volume": volume_spin,
            "loudnorm": loudnorm_check,
            "fade_in": fade_in_spin,
            "fade_out": fade_out_spin,
            "offset": offset_spin,
            "tail": tail_combo,
            "keep_extra": keep_extra_check,
            "collision": collision_combo,
            "output": output,
            "name": name_edit,
            "bar": bar,
        }

    # ================================================================== mux states
    def _populate_mux_audio_codecs(self, fmt_key: str) -> None:
        fmt = ALL_FORMATS.get(fmt_key) or ALL_FORMATS["mp4"]
        combo = self._mux_ui["audio_codec"]
        prev = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        default_spec = AUDIO_CODECS.get(fmt.default_acodec)
        combo.addItem(f"自动（{default_spec.label}）" if default_spec else "自动", "auto")
        for key in fmt.acodecs:
            spec = AUDIO_CODECS.get(key)
            if spec is not None:
                combo.addItem(spec.label, key)
        idx = combo.findData(prev)
        combo.setCurrentIndex(idx if idx >= 0 else 0)
        combo.blockSignals(False)
        self._update_mux_audio_controls()

    def _on_mux_format_changed(self, _index: int = 0) -> None:
        if not hasattr(self, "_mux_ui"):
            return
        fmt_key = str(self._mux_ui["format"].currentData() or "mp4")
        self._populate_mux_audio_codecs(fmt_key)

    def _on_mux_audio_codec_changed(self, _index: int = 0) -> None:
        self._update_mux_audio_controls()

    def _on_split_changed(self, *_args) -> None:
        ui = getattr(self, "_mux_ui", None)
        if not ui:
            return
        split = bool(ui["split_check"].isChecked())
        name = ui["name"].text().strip()
        if split and name in ("", "muxed"):
            ui["name"].setText("split")
        elif not split and name == "split":
            ui["name"].setText("muxed")
        self._update_mux_audio_controls()

    def _update_mux_audio_controls(self) -> None:
        ui = getattr(self, "_mux_ui", None)
        if not ui:
            return
        split = bool(ui["split_check"].isChecked())
        split_mode = str(ui["split_mode"].currentData() or "video")
        ui["split_mode"].setEnabled(split)
        ui["audio_edit"].setEnabled(not split)
        ui["audio_browse"].setEnabled(not split)
        ui["audio_codec"].setEnabled(not split)
        show_split_audio = split and split_mode in ("audio", "both")
        ui["split_audio_row"].setVisible(show_split_audio)
        for key in ("volume", "loudnorm", "fade_in", "fade_out", "offset", "tail", "keep_extra"):
            ui[key].setEnabled(not split)
        if split:
            afmt = ALL_FORMATS.get(str(ui["split_audio_format"].currentData() or "m4a")) or ALL_FORMATS["m4a"]
            resolved = afmt.default_acodec
            spec = AUDIO_CODECS.get(resolved or "")
            lossless = bool(spec and spec.lossless)
            hq = bool(resolved and resolved in HQ_LOSSLESS_AUDIO_CODECS)
            ui["bitrate"].setEnabled(not lossless)
            ui["bit_depth"].setEnabled(hq)
            ui["sample_rate"].setEnabled(True)
            ui["channels"].setEnabled(True)
            return
        fmt = ALL_FORMATS.get(str(ui["format"].currentData() or "mp4")) or ALL_FORMATS["mp4"]
        akey = str(ui["audio_codec"].currentData() or "auto")
        resolved = fmt.default_acodec if akey == "auto" else akey
        if akey == "auto" or (resolved not in fmt.acodecs and resolved != "copy"):
            resolved = fmt.default_acodec
        spec = AUDIO_CODECS.get(resolved or "")
        lossless = bool(spec and spec.lossless)
        is_copy = akey == "copy"
        hq_supported = bool(resolved and resolved in HQ_LOSSLESS_AUDIO_CODECS and not is_copy)
        ui["bitrate"].setEnabled(not is_copy and not lossless)
        ui["bit_depth"].setEnabled(hq_supported)
        for key in ("sample_rate", "channels", "volume", "loudnorm", "fade_in", "fade_out", "offset"):
            ui[key].setEnabled(not is_copy)

    # ================================================================== mode switching & runner glue
    def _switch_mode(self, key: str) -> None:
        if self.is_busy():
            self._mode_buttons[self.mode].setChecked(True)
            return
        self.mode = key
        page = {
            "mux": self._mux_ui["page"],
            "video": self.video_trim_page,
            "audio": self.audio_trim_page,
        }[key]
        self.stack.setCurrentWidget(page)
        self._mode_buttons[key].setChecked(True)

    def _current_bar(self) -> Optional[TaskControlBar]:
        if self.mode == "mux":
            return self._mux_ui["bar"]
        return None

    def _on_busy_changed(self, busy: bool) -> None:
        self._mux_ui["bar"].set_running(busy)
        if busy:
            self._mux_ui["bar"].set_open_enabled(False)
        for key, btn in self._mode_buttons.items():
            btn.setEnabled((not busy) or key == "mux")

    def _on_progress(self, pct: float) -> None:
        bar = self._current_bar()
        if bar is not None and pct >= 0:
            bar.set_progress(pct)

    def _on_status(self, text: str, error: bool) -> None:
        bar = self._current_bar()
        if bar is not None:
            bar.set_status(text, error)

    def _on_output_available(self, folder: str) -> None:
        self._last_output_dir = folder
        self._mux_ui["bar"].set_open_enabled(True)

    def _open_output_dir(self) -> None:
        folder = self._last_output_dir
        if folder and os.path.isdir(folder):
            QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
        else:
            QMessageBox.information(self, "打开输出目录", "还没有已完成的输出目录。")

    # ================================================================== start mux
    def _probe_required(self, paths: list[str], need_video: bool, need_audio: bool, title: str):
        infos = []
        for path in paths:
            try:
                info = self.tools.probe(path)
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, title, f"无法解析文件：{os.path.basename(path)}\n{exc}")
                return None
            if need_video and not info.has_video:
                QMessageBox.warning(self, title, f"文件不包含视频流：{os.path.basename(path)}")
                return None
            if need_audio and not info.has_audio:
                QMessageBox.warning(self, title, f"文件不包含音轨：{os.path.basename(path)}")
                return None
            infos.append(info)
        return infos

    def _start_mux(self) -> None:
        if self.is_busy():
            return
        ui = self._mux_ui
        video_path = ui["video_edit"].text().strip()
        if not video_path or not os.path.isfile(video_path):
            QMessageBox.information(self, "音视频混流", "请选择有效的视频源文件。")
            return
        infos = self._probe_required([video_path], True, False, "音视频混流")
        if infos is None:
            return
        v_info = infos[0]
        if bool(ui["split_check"].isChecked()):
            self._start_split(ui, video_path, v_info)
            return
        audio_path = ui["audio_edit"].text().strip()
        if not audio_path or not os.path.isfile(audio_path):
            QMessageBox.information(self, "音视频混流", "请选择有效的音频源文件。")
            return
        fmt_key = str(ui["format"].currentData())
        ext = ALL_FORMATS[fmt_key].ext
        out_dir = ui["output"].resolve(os.path.dirname(video_path), self)
        if not out_dir:
            return
        default_stem = os.path.splitext(os.path.basename(video_path))[0] + "_muxed"
        policy = str(ui["collision"].currentData() or "rename")
        output = _resolve_out(out_dir, ui["name"].text() or default_stem, default_stem, ext, policy)
        if not output:
            return
        a_infos = self._probe_required([audio_path], False, True, "音视频混流")
        if a_infos is None:
            return
        temp_dir = str(ensure_temp_dir() / f"mux_{int(time.time() * 1000)}")
        audio_opts = ConvertOptions(
            target_format=fmt_key,
            audio_bitrate_kbps=int(ui["bitrate"].currentData() or 192),
            sample_rate=str(ui["sample_rate"].currentData() or "original"),
            channels=str(ui["channels"].currentData() or "original"),
            audio_bit_depth=24 if int(ui["bit_depth"].currentData() or 16) == 24 else 16,
            volume_db=float(ui["volume"].value()),
            loudnorm=bool(ui["loudnorm"].isChecked()),
            fade_in_s=float(ui["fade_in"].value()),
            fade_out_s=float(ui["fade_out"].value()),
        )
        try:
            plan = plan_mux(
                video_path, audio_path, output, fmt_key,
                str(ui["audio_codec"].currentData() or "auto"),
                int(ui["bitrate"].currentData() or 192),
                self.tools, v_info, a_infos[0], temp_dir,
                audio_options=audio_opts,
                offset_ms=int(ui["offset"].value()),
                trim_to_video=str(ui["tail"].currentData() or "trim") == "trim",
                keep_extra=bool(ui["keep_extra"].isChecked()),
            )
        except ValueError as exc:
            QMessageBox.warning(self, "音视频混流", str(exc))
            return
        self.runner.start([plan], "正在混流")

    def _start_split(self, ui: dict, video_path: str, v_info) -> None:
        mode = str(ui["split_mode"].currentData() or "video")
        if mode in ("audio", "both") and not v_info.has_audio:
            QMessageBox.warning(self, "分离音视频", "视频源不包含音轨，无法分离音频。")
            return
        fmt_key = str(ui["format"].currentData())
        vfmt = ALL_FORMATS[fmt_key]
        afmt_key = str(ui["split_audio_format"].currentData() or "m4a")
        afmt = ALL_FORMATS[afmt_key]
        out_dir = ui["output"].resolve(os.path.dirname(video_path), self)
        if not out_dir:
            return
        policy = str(ui["collision"].currentData() or "rename")
        source_stem = os.path.splitext(os.path.basename(video_path))[0]
        base_name = ui["name"].text().strip() or f"{source_stem}_split"
        stem = sanitize_filename(base_name, f"{source_stem}_split")
        if stem.lower().endswith("." + vfmt.ext):
            stem = sanitize_filename(stem[: -(len(vfmt.ext) + 1)], f"{source_stem}_split")
        audio_opts = ConvertOptions(
            target_format=afmt_key,
            audio_bitrate_kbps=int(ui["bitrate"].currentData() or 192),
            sample_rate=str(ui["sample_rate"].currentData() or "original"),
            channels=str(ui["channels"].currentData() or "original"),
            audio_bit_depth=24 if int(ui["bit_depth"].currentData() or 16) == 24 else 16,
        )
        plans = []
        if mode in ("video", "both"):
            video_out = _resolve_out(out_dir, f"{stem}_video", f"{source_stem}_video", vfmt.ext, policy)
            if not video_out:
                return
            try:
                plans.append(plan_split_video_only(video_path, video_out, fmt_key, self.tools, v_info))
            except ValueError as exc:
                QMessageBox.warning(self, "分离音视频", str(exc))
                return
        if mode in ("audio", "both"):
            audio_out = _resolve_out(out_dir, f"{stem}_audio", f"{source_stem}_audio", afmt.ext, policy)
            if not audio_out:
                return
            try:
                plans.append(plan_split_audio_only(video_path, audio_out, afmt_key, audio_opts, self.tools, v_info))
            except ValueError as exc:
                QMessageBox.warning(self, "分离音视频", str(exc))
                return
        if plans:
            self.runner.start(plans, "正在分离音视频")

    # ================================================================== pickers
    def _browse_mux_video(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择视频源", "", _ext_filter(VIDEO_EXTENSIONS - {".gif"}))
        if path:
            self._mux_ui["video_edit"].setText(path)

    def _browse_mux_audio(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择音频源", "", _ext_filter(MUX_AUDIO_EXTS))
        if path:
            self._mux_ui["audio_edit"].setText(path)

    # ================================================================== lifecycle
    def is_busy(self) -> bool:
        return self.runner.is_busy() or self.video_trim_page.is_busy() or self.audio_trim_page.is_busy()

    def shutdown(self) -> None:
        self.runner.shutdown()
        self.video_trim_page.shutdown()
        self.audio_trim_page.shutdown()
