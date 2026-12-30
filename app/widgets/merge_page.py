"""Merge & mux page: video merge, audio merge, video+audio mux."""

from __future__ import annotations

import os
import uuid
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
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from command_builder import plan_merge_audio, plan_merge_video, plan_mux
from formats import (
    ALL_FORMATS,
    AUDIO_EXTENSIONS,
    PARAMETER_AUDIO_BITRATES,
    PARAMETER_SAMPLE_RATES,
    VIDEO_EXTENSIONS,
)
from icons import apply_icon
from models import ConvertOptions
from paths import ensure_temp_dir
from tasks import PlanRunController
from widgets.common import Card, ComboBox, Divider, OutputDirRow, TaskControlBar, field_row
from widgets.file_list import FileQueueList

VIDEO_MERGE_EXTS = VIDEO_EXTENSIONS - {".gif"}
AUDIO_MERGE_EXTS = AUDIO_EXTENSIONS | VIDEO_EXTENSIONS


def _unique_output_file(out_dir: str, name_text: str, ext: str, default_stem: str) -> str:
    name = (name_text or "").strip() or default_stem
    suffix = "." + ext
    if name.lower().endswith(suffix):
        name = name[: -len(suffix)].strip()
    if not name:
        name = default_stem
    candidate = os.path.join(out_dir, f"{name}.{ext}")
    idx = 1
    while os.path.exists(candidate):
        candidate = os.path.join(out_dir, f"{name} ({idx}).{ext}")
        idx += 1
    return candidate


def _ext_filter(exts) -> str:
    patterns = " ".join("*" + ext for ext in sorted(exts))
    return f"支持的文件 ({patterns});;所有文件 (*.*)"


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
        title = QLabel("合并与混流")
        title.setProperty("role", "pageTitle")
        subtitle = QLabel("音视频混流（最常用）：用新音频替换视频原声；也可把多个视频或音频合并为一个文件")
        subtitle.setProperty("role", "pageSub")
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
            (("mux", "音视频混流", "film"), ("video", "视频合并", "video"), ("audio", "音频合并", "audio"))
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
        self._video_ui = self._build_list_mode_page("video")
        self._audio_ui = self._build_list_mode_page("audio")
        self._mux_ui = self._build_mux_page()
        self.stack.addWidget(self._mux_ui["page"])
        self.stack.addWidget(self._video_ui["page"])
        self.stack.addWidget(self._audio_ui["page"])
        root.addWidget(self.stack, 1)

        self._mode_buttons["mux"].setChecked(True)
        self.stack.setCurrentWidget(self._mux_ui["page"])

    # ================================================================== build
    def _build_list_mode_page(self, kind: str) -> dict:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(14)
        if kind == "video":
            files = FileQueueList(
                VIDEO_MERGE_EXTS,
                theme=self.theme,
                drop_title="拖拽视频文件到此处，或点击添加（至少 2 个）",
                drop_subtitle="列表顺序即合并顺序，可拖拽列表项或用「上移 / 下移」调整",
                allow_reorder=True,
            )
        else:
            files = FileQueueList(
                AUDIO_MERGE_EXTS,
                theme=self.theme,
                drop_title="拖拽音频或视频文件到此处，或点击添加（至少 2 个）",
                drop_subtitle="按列表顺序依次拼接为一段音频；视频文件会自动提取其中的音轨",
                allow_reorder=True,
            )
        top.addWidget(files, 1)

        card = Card(padding=14, spacing=8)
        t = QLabel("合并选项")
        t.setProperty("role", "sectionTitle")
        card.body().addWidget(t)
        card.body().addWidget(Divider())

        fmt_combo = ComboBox()
        keys = ("mp4", "mkv", "mov") if kind == "video" else ("mp3", "wav", "ogg", "opus", "flac", "m4a", "wma", "aiff")
        for key in keys:
            fmt_combo.addItem(ALL_FORMATS[key].label, key)
        card.body().addWidget(field_row("输出格式", fmt_combo))
        ui: dict = {"page": page, "files": files, "format": fmt_combo}

        if kind == "video":
            reencode = QCheckBox("统一重新编码（不同分辨率/编码时使用）")
            reencode.setToolTip("不勾选时直接无损拼接（速度快，但要求各文件编码参数一致）；勾选后按第一个文件的分辨率/帧率统一转码")
            card.body().addWidget(reencode)
            ui["reencode"] = reencode
        else:
            bitrate_combo = ComboBox()
            for value in PARAMETER_AUDIO_BITRATES:
                bitrate_combo.addItem(f"{value} kbps", str(value))
            idx = bitrate_combo.findData("192")
            if idx >= 0:
                bitrate_combo.setCurrentIndex(idx)
            card.body().addWidget(field_row("音频码率", bitrate_combo))
            ui["bitrate"] = bitrate_combo

            sr_combo = ComboBox()
            sr_combo.addItem("保持原采样率", "original")
            for rate in PARAMETER_SAMPLE_RATES:
                sr_combo.addItem(f"{rate} Hz", str(rate))
            card.body().addWidget(field_row("采样率", sr_combo))
            ui["sample_rate"] = sr_combo

            ch_combo = ComboBox()
            ch_combo.addItem("保持原声道", "original")
            ch_combo.addItem("单声道 (Mono)", "mono")
            ch_combo.addItem("立体声 (Stereo)", "stereo")
            card.body().addWidget(field_row("声道", ch_combo))
            ui["channels"] = ch_combo

        output = OutputDirRow(self.theme)
        card.body().addWidget(output)
        ui["output"] = output

        name_edit = QLineEdit("merged")
        name_edit.setPlaceholderText("输出文件名（不含扩展名）")
        card.body().addWidget(field_row("文件名", name_edit))
        ui["name"] = name_edit
        card.body().addStretch(1)
        card.setFixedWidth(336)
        top.addWidget(card, 0)
        outer.addLayout(top, 1)

        bar = TaskControlBar("开始合并", self.theme)
        ui["bar"] = bar
        outer.addWidget(bar)
        if kind == "video":
            bar.startRequested.connect(self._start_video_merge)
        else:
            bar.startRequested.connect(self._start_audio_merge)
        bar.cancelRequested.connect(self.runner.cancel)
        bar.openRequested.connect(self._open_output_dir)
        return ui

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

        hint = QLabel(
            "将视频源的画面与音频源的声音合成为一个文件：画面直接复制不重新编码；视频原声会被替换；"
            "成品时长以画面为准——音频比画面长时自动裁到画面结束，比画面短时画面保持完整、后段静音。"
        )
        hint.setProperty("role", "muted")
        hint.setWordWrap(True)
        left_card.body().addWidget(hint)
        left_card.body().addStretch(1)
        top.addWidget(left_card, 1)

        card = Card(padding=14, spacing=8)
        t2 = QLabel("输出选项")
        t2.setProperty("role", "sectionTitle")
        card.body().addWidget(t2)
        card.body().addWidget(Divider())

        fmt_combo = ComboBox()
        for key in ("mp4", "mkv", "mov"):
            fmt_combo.addItem(ALL_FORMATS[key].label, key)
        card.body().addWidget(field_row("输出格式", fmt_combo))

        codec_combo = ComboBox()
        codec_combo.addItem("自动（AAC）", "auto")
        codec_combo.addItem("AAC", "aac")
        codec_combo.addItem("MP3", "libmp3lame")
        codec_combo.addItem("Opus", "libopus")
        codec_combo.addItem("FLAC（无损）", "flac")
        codec_combo.addItem("不重新编码", "copy")
        card.body().addWidget(field_row("音频编码", codec_combo))

        bitrate_combo = ComboBox()
        for value in PARAMETER_AUDIO_BITRATES:
            bitrate_combo.addItem(f"{value} kbps", str(value))
        idx = bitrate_combo.findData("192")
        if idx >= 0:
            bitrate_combo.setCurrentIndex(idx)
        card.body().addWidget(field_row("音频码率", bitrate_combo))

        output = OutputDirRow(self.theme)
        card.body().addWidget(output)

        name_edit = QLineEdit("muxed")
        name_edit.setPlaceholderText("输出文件名（不含扩展名）")
        card.body().addWidget(field_row("文件名", name_edit))
        card.body().addStretch(1)
        card.setFixedWidth(336)
        top.addWidget(card, 0)
        outer.addLayout(top, 1)

        bar = TaskControlBar("开始混流", self.theme)
        outer.addWidget(bar)
        bar.startRequested.connect(self._start_mux)
        bar.cancelRequested.connect(self.runner.cancel)
        bar.openRequested.connect(self._open_output_dir)
        return {
            "page": page,
            "video_edit": video_edit,
            "audio_edit": audio_edit,
            "format": fmt_combo,
            "audio_codec": codec_combo,
            "bitrate": bitrate_combo,
            "output": output,
            "name": name_edit,
            "bar": bar,
        }

    # ================================================================== mode & runner glue
    def _switch_mode(self, key: str) -> None:
        if self.runner.is_busy():
            # Revert to current mode while a task is running.
            self._mode_buttons[self.mode].setChecked(True)
            return
        self.mode = key
        self.stack.setCurrentWidget({"video": self._video_ui, "audio": self._audio_ui, "mux": self._mux_ui}[key]["page"])

    def _current_bar(self) -> Optional[TaskControlBar]:
        if self.mode == "video":
            return self._video_ui["bar"]
        if self.mode == "audio":
            return self._audio_ui["bar"]
        return self._mux_ui["bar"]

    def _on_busy_changed(self, busy: bool) -> None:
        for ui in (self._video_ui, self._audio_ui, self._mux_ui):
            ui["bar"].set_running(busy)
            if busy:
                ui["bar"].set_open_enabled(False)
        for key, btn in self._mode_buttons.items():
            btn.setEnabled((not busy) or key == self.mode)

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
        for ui in (self._video_ui, self._audio_ui, self._mux_ui):
            ui["bar"].set_open_enabled(True)
        self.settings.set("last_output_dir", folder) if folder else None

    def _open_output_dir(self) -> None:
        folder = self._last_output_dir
        if folder and os.path.isdir(folder):
            QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
        else:
            QMessageBox.information(self, "打开输出目录", "还没有已完成的输出目录。")

    # ================================================================== start handlers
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

    def _start_video_merge(self) -> None:
        if self.runner.is_busy():
            return
        ui = self._video_ui
        paths = ui["files"].paths()
        if len(paths) < 2:
            QMessageBox.information(self, "视频合并", "请至少添加 2 个视频文件。")
            return
        fmt_key = str(ui["format"].currentData())
        ext = ALL_FORMATS[fmt_key].ext
        out_dir = ui["output"].resolve(os.path.dirname(paths[0]), self)
        if not out_dir:
            return
        output = _unique_output_file(out_dir, ui["name"].text(), ext, "merged")
        infos = self._probe_required(paths, True, False, "视频合并")
        if infos is None:
            return
        temp_dir = str(ensure_temp_dir() / f"merge_{uuid.uuid4().hex[:8]}")
        try:
            plan = plan_merge_video(paths, output, bool(ui["reencode"].isChecked()), self.tools, infos, temp_dir)
        except ValueError as exc:
            QMessageBox.warning(self, "视频合并", str(exc))
            return
        self.runner.start([plan], "正在合并视频")

    def _start_audio_merge(self) -> None:
        if self.runner.is_busy():
            return
        ui = self._audio_ui
        paths = ui["files"].paths()
        if len(paths) < 2:
            QMessageBox.information(self, "音频合并", "请至少添加 2 个音频文件。")
            return
        fmt_key = str(ui["format"].currentData())
        ext = ALL_FORMATS[fmt_key].ext
        out_dir = ui["output"].resolve(os.path.dirname(paths[0]), self)
        if not out_dir:
            return
        output = _unique_output_file(out_dir, ui["name"].text(), ext, "merged")
        infos = self._probe_required(paths, False, True, "音频合并")
        if infos is None:
            return
        opts = ConvertOptions(
            audio_bitrate_kbps=int(ui["bitrate"].currentData() or 192),
            sample_rate=str(ui["sample_rate"].currentData() or "original"),
            channels=str(ui["channels"].currentData() or "original"),
        )
        try:
            plan = plan_merge_audio(paths, output, fmt_key, opts, self.tools, infos)
        except ValueError as exc:
            QMessageBox.warning(self, "音频合并", str(exc))
            return
        self.runner.start([plan], "正在合并音频")

    def _start_mux(self) -> None:
        if self.runner.is_busy():
            return
        ui = self._mux_ui
        video_path = ui["video_edit"].text().strip()
        audio_path = ui["audio_edit"].text().strip()
        if not video_path or not os.path.isfile(video_path):
            QMessageBox.information(self, "音视频混流", "请选择有效的视频源文件。")
            return
        if not audio_path or not os.path.isfile(audio_path):
            QMessageBox.information(self, "音视频混流", "请选择有效的音频源文件。")
            return
        fmt_key = str(ui["format"].currentData())
        ext = ALL_FORMATS[fmt_key].ext
        out_dir = ui["output"].resolve(os.path.dirname(video_path), self)
        if not out_dir:
            return
        output = _unique_output_file(out_dir, ui["name"].text(), ext, "muxed")
        infos = self._probe_required([video_path], True, False, "音视频混流")
        if infos is None:
            return
        v_info = infos[0]
        a_infos = self._probe_required([audio_path], False, True, "音视频混流")
        if a_infos is None:
            return
        temp_dir = str(ensure_temp_dir() / f"mux_{uuid.uuid4().hex[:8]}")
        try:
            plan = plan_mux(
                video_path, audio_path, output, fmt_key,
                str(ui["audio_codec"].currentData() or "auto"),
                int(ui["bitrate"].currentData() or 192),
                self.tools, v_info, a_infos[0], temp_dir,
            )
        except ValueError as exc:
            QMessageBox.warning(self, "音视频混流", str(exc))
            return
        self.runner.start([plan], "正在混流")

    # ================================================================== pickers
    def _browse_mux_video(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择视频源", "", _ext_filter(VIDEO_MERGE_EXTS))
        if path:
            self._mux_ui["video_edit"].setText(path)

    def _browse_mux_audio(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择音频源", "", _ext_filter(AUDIO_MERGE_EXTS))
        if path:
            self._mux_ui["audio_edit"].setText(path)

    # ================================================================== lifecycle
    def is_busy(self) -> bool:
        return self.runner.is_busy()

    def shutdown(self) -> None:
        self.runner.shutdown()
