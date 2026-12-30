"""GUI smoke test: launches the window, visits pages, runs real conversions through the UI."""

from __future__ import annotations

import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for p in (str(ROOT), str(ROOT / "app"), str(ROOT / "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

from PIL import Image  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from app.main import MainWindow  # noqa: E402
from ffmpeg_tools import FFmpegTools  # noqa: E402
from make_samples import make_samples  # noqa: E402
from models import JobStatus  # noqa: E402

TMP_DIR = ROOT / "tests" / "tmp"
SAMPLES_DIR = TMP_DIR / "samples"
GUI_OUT = TMP_DIR / "gui_out"
GUI_AUDIO_OUT = TMP_DIR / "gui_audio_out"
SHOTS_DIR = TMP_DIR / "gui_shots"

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(cond), detail))
    print(f"[{'PASS' if cond else 'FAIL'}] {name} {'' if cond else detail}")


def pump(ms: int = 50) -> None:
    app = QApplication.instance()
    if app is not None:
        app.processEvents()
    time.sleep(ms / 1000.0)


def wait_until(cond, timeout: float = 60.0) -> bool:
    app = QApplication.instance()
    deadline = time.time() + timeout
    while time.time() < deadline:
        if app is not None:
            app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


def set_custom_out(output_row, folder: str) -> None:
    idx = output_row.combo.findData("custom")
    output_row.combo.setCurrentIndex(idx)
    output_row.edit.setText(folder)
    pump(30)


def pick_format(panel, kind: str, key: str) -> None:
    combo = panel._format_combos[kind]
    idx = combo.findData(key)
    if idx >= 0:
        combo.setCurrentIndex(idx)
        panel._on_format_combo_activated(combo)


def grab(window: MainWindow, name: str) -> None:
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    path = SHOTS_DIR / name
    pix = window.grab()
    ok = pix.save(str(path))
    size = path.stat().st_size if path.exists() else 0
    check(f"截图 {name}", ok and size > 8000, f"size={size}")
    return


def main() -> int:
    if GUI_OUT.exists():
        shutil.rmtree(GUI_OUT, ignore_errors=True)
    GUI_OUT.mkdir(parents=True, exist_ok=True)
    if GUI_AUDIO_OUT.exists():
        shutil.rmtree(GUI_AUDIO_OUT, ignore_errors=True)
    GUI_AUDIO_OUT.mkdir(parents=True, exist_ok=True)

    dialogs: list[tuple[str, str]] = []

    def _fake_warning(parent, title, text, *args, **kwargs):
        dialogs.append(("warning", f"{title}: {text}"))
        return QMessageBox.StandardButton.Ok

    def _fake_information(parent, title, text, *args, **kwargs):
        dialogs.append(("info", f"{title}: {text}"))
        return QMessageBox.StandardButton.Ok

    def _fake_question(parent, title, text, *args, **kwargs):
        dialogs.append(("question", f"{title}: {text}"))
        return QMessageBox.StandardButton.Yes

    orig_dialogs = (QMessageBox.warning, QMessageBox.information, QMessageBox.question)
    QMessageBox.warning = staticmethod(_fake_warning)
    QMessageBox.information = staticmethod(_fake_information)
    QMessageBox.question = staticmethod(_fake_question)

    tools = FFmpegTools()
    if not (tools.is_ready and tools.probe_ready):
        print("FFmpeg not available")
        return 1
    samples_dir = SAMPLES_DIR
    if not (samples_dir / "sample.mkv").is_file():
        make_samples(tools, str(samples_dir))
    mkvs = str(samples_dir / "sample.mkv")
    mkv2 = str(samples_dir / "sample2.mkv")

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = MainWindow()
    window.show()
    pump(400)

    # ---- visit every page & take screenshots
    names = ["convert", "audio", "merge", "other", "settings"]
    for idx, name in enumerate(names):
        window.nav_buttons[idx].setChecked(True)
        window.stack.setCurrentIndex(idx)
        pump(200)
        check(f"页面切换 {name}", window.stack.currentIndex() == idx)
        grab(window, f"page_{idx + 1}_{name}.png")

    # ---- mouse wheel must not change option widgets
    window.nav_buttons[0].setChecked(True)
    window.stack.setCurrentIndex(0)
    pump(150)
    conv_panel = window.convert_page.panel
    wheel_event = QWheelEvent(
        QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, -120),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase, False,
    )
    before_combo = conv_panel.v_codec_combo.currentIndex()
    QApplication.sendEvent(conv_panel.v_codec_combo, wheel_event)
    pump(50)
    check("滚轮不切换下拉选项", conv_panel.v_codec_combo.currentIndex() == before_combo,
          f"{before_combo} -> {conv_panel.v_codec_combo.currentIndex()}")
    before_spin = conv_panel.volume_spin.value()
    QApplication.sendEvent(conv_panel.volume_spin, wheel_event)
    pump(50)
    check("滚轮不改数值框数值", conv_panel.volume_spin.value() == before_spin,
          f"{before_spin} -> {conv_panel.volume_spin.value()}")

    # ---- settings: theme toggle
    sp = window.settings_page
    sp.theme_combo.setCurrentIndex(sp.theme_combo.findData("light"))
    pump(250)
    check("切换浅色主题", window.theme == "light" and window.settings_store.get("theme") == "light")
    window.nav_buttons[0].setChecked(True)
    window.stack.setCurrentIndex(0)
    pump(150)
    grab(window, "page_1_convert_light.png")
    sp.theme_combo.setCurrentIndex(sp.theme_combo.findData("dark"))
    pump(250)
    check("切回深色主题", window.theme == "dark")

    # ---- convert page end-to-end
    cp = window.convert_page
    panel = cp.panel
    check("左右与上下分区为可拖动分隔条",
          cp.body_splitter.count() == 2 and cp.left_splitter.count() == 2)
    window.resize(1480, 880)
    pump(200)
    cp.reset_layout()
    pump(120)
    before_sizes = list(cp.body_splitter.sizes())
    alt_left = 460 if before_sizes[0] > 560 else 760
    cp.body_splitter.setSizes([alt_left, max(alt_left + 100, sum(before_sizes) - alt_left)])
    pump(150)
    after_sizes = list(cp.body_splitter.sizes())
    check("拖动左右分隔条可调整宽度", after_sizes != before_sizes and after_sizes[0] > 0 and after_sizes[1] > 0,
          f"{before_sizes} -> {after_sizes}")
    cp.body_splitter.setSizes(before_sizes)
    pump(80)
    check("音视频图片各一个格式下拉框（点击选择，无需输入）",
          all((not panel._format_combos[k].isEditable()) and panel._format_combos[k].count() >= 15 for k in ("video", "audio", "image")),
          str({k: panel._format_combos[k].count() for k in ("video", "audio", "image")}))
    check("输出格式与输出设置都在左侧分区",
          panel.left_dock.isAncestorOf(panel.out_dir_combo) and not panel.right_scroll.isAncestorOf(panel.out_dir_combo))
    check("画面与声音处理默认折叠且位于音频参数之后",
          not panel.processing_section.is_expanded() and panel.right_scroll.isAncestorOf(panel.processing_section))
    check("音频参数含位深与高级重采样",
          panel.right_scroll.isAncestorOf(panel.bit_depth_combo)
          and panel.right_scroll.isAncestorOf(panel.audio_adv_section)
          and not panel.audio_adv_section.is_expanded())
    panel.out_dir_combo.setCurrentIndex(panel.out_dir_combo.findData("custom"))
    panel.out_dir_edit.setText(str(GUI_OUT))
    cp.add_paths([mkvs])
    pump(150)
    check("添加转换任务", len(cp.controller.jobs) == 1 and cp.controller.jobs[0].status == JobStatus.WAITING)
    check("队列下拉列表显示文件与状态",
          cp.queue_combo.count() == 2 and "sample.mkv" in cp.queue_combo.itemText(1) and "等待中" in cp.queue_combo.itemText(1),
          f"count={cp.queue_combo.count()} text={cp.queue_combo.itemText(1) if cp.queue_combo.count() > 1 else ''}")
    check("队列工具包含清空已完成按钮", hasattr(cp, "clear_done_btn") and cp.clear_done_btn.text() == "清空已完成")
    job = cp.controller.jobs[0]
    ok_probe = wait_until(lambda: job.info is not None, timeout=8)
    check("后台解析媒体信息", ok_probe, "媒体信息后台探测未完成")

    # bit depth + advanced resample availability follows lossless/lossy codec
    pick_format(panel, "audio", "flac")
    pump(100)
    check("无损格式启用位深与高级重采样", panel.bit_depth_combo.isEnabled() and panel.audio_adv_section.isEnabled())
    panel.bit_depth_combo.setCurrentIndex(panel.bit_depth_combo.findData(24))
    pump(100)
    check("位深 24bit 同步到任务选项", job.options.audio_bit_depth == 24 and "s32" in panel.res_derived_label.text(),
          f"bits={job.options.audio_bit_depth} label={panel.res_derived_label.text()}")
    pick_format(panel, "video", "mp4")
    pump(100)
    check("有损格式禁用位深与高级重采样", not panel.bit_depth_combo.isEnabled() and not panel.audio_adv_section.isEnabled())
    panel.bit_depth_combo.setCurrentIndex(panel.bit_depth_combo.findData(16))
    pump(60)

    # format search combo switches waiting job's target
    pick_format(panel, "video", "mkv")
    pump(80)
    check("等待任务跟随目标格式变化", job.options.target_format == "mkv", job.options.target_format)
    pick_format(panel, "video", "mp4")
    pump(80)
    check("目标格式切回 MP4", job.options.target_format == "mp4", job.options.target_format)

    # extended format via video search combo
    video_combo = panel._format_combos["video"]
    extra_idx = video_combo.findData("m2ts")
    check("视频格式搜索框包含扩展格式 m2ts", extra_idx > 0, str(extra_idx))
    if extra_idx > 0:
        pick_format(panel, "video", "m2ts")
        pump(100)
        check("搜索选择扩展格式", job.options.target_format == "m2ts", job.options.target_format)
    pick_format(panel, "video", "mp4")
    pump(100)
    check("切回视频格式 MP4", job.options.target_format == "mp4" and video_combo.currentData() == "mp4",
          job.options.target_format)

    cp._start_all()
    ok = wait_until(lambda: (not cp.controller.is_running()) and job.status in (JobStatus.DONE, JobStatus.FAILED), timeout=90)
    check("GUI 转换完成", ok and job.status == JobStatus.DONE, f"status={job.status} err={job.error[:200]}")
    check("GUI 转换输出存在", bool(job.output_path) and os.path.isfile(job.output_path), job.output_path)
    check("队列下拉显示完成状态", "已完成" in cp.queue_combo.itemText(1), cp.queue_combo.itemText(1))
    pump(200)
    grab(window, "page_1_convert_done.png")

    # ---- convert page: image target (PNG -> JPG with quality + size + rotate)
    cp._clear_queue()
    pump(100)
    pick_format(panel, "image", "jpg")
    pump(100)
    check("图片目标显示质量与尺寸设置",
          panel.image_quality_field.isVisible() and panel.image_size_field.isVisible())
    panel.image_quality_spin.setValue(60)
    panel.image_size_combo.setCurrentIndex(panel.image_size_combo.findData("custom"))
    panel.image_w_spin.setValue(320)
    panel.image_h_spin.setValue(240)
    panel.rotate_combo.setCurrentIndex(panel.rotate_combo.findData("90"))
    pump(100)
    cp.add_paths([str(samples_dir / "pic.png")])
    pump(100)
    check("添加图片任务", len(cp.controller.jobs) == 1, str(len(cp.controller.jobs)))
    if cp.controller.jobs:
        img_job = cp.controller.jobs[0]
        cp._start_all()
        ok = wait_until(lambda: (not cp.controller.is_running()) and img_job.status in (JobStatus.DONE, JobStatus.FAILED), timeout=30)
        check("GUI 图片转换完成", ok and img_job.status == JobStatus.DONE and img_job.output_path.lower().endswith(".jpg")
              and os.path.isfile(img_job.output_path), f"status={img_job.status} err={img_job.error[:200]}")
        if img_job.status == JobStatus.DONE and os.path.isfile(img_job.output_path):
            with Image.open(img_job.output_path) as im_out:
                check("GUI 图片缩放+旋转生效 (320x240 -> 旋转 240x320)", im_out.size == (240, 320), str(im_out.size))
    pick_format(panel, "video", "mp4")
    pump(100)
    cp._clear_queue()
    pump(100)
    grab(window, "page_1_convert_image_done.png")

    # ---- audio export page end-to-end (peak check + lossless FLAC export)
    ap = window.audio_page
    window.nav_buttons[1].setChecked(True)
    window.stack.setCurrentIndex(1)
    set_custom_out(ap.output, str(GUI_AUDIO_OUT))
    ap._load_source(str(samples_dir / "hot.wav"))
    pump(150)
    check("音频页读取源音频", ap.source_info is not None and "48 kHz" in ap.source_info_label.text(), ap.source_info_label.text())
    ap._check_peak()
    ok = wait_until(lambda: (ap._peak_worker is None) and ap._measured is not None, timeout=30)
    check("GUI 峰值检查与建议增益", ok and "建议降低 1 dB" in ap.peak_info_label.text(), ap.peak_info_label.text())
    pump(100)
    grab(window, "page_2_audio_peak.png")
    ap._start_export()
    expected_audio = str(GUI_AUDIO_OUT / "hot_96kHz_24bit.flac")
    ok = wait_until(lambda: (ap._export_worker is None) and os.path.isfile(expected_audio), timeout=90)
    check("GUI 无损音频导出 (96kHz/24bit FLAC)", ok and os.path.isfile(expected_audio), ap.bar.status_label.text())
    if os.path.isfile(expected_audio):
        info_audio = tools.probe(expected_audio)
        check("GUI 导出参数正确", info_audio.audio_codec == "flac" and info_audio.sample_rate == 96000 and info_audio.channels == 2,
              f"{info_audio.audio_codec}/{info_audio.sample_rate}/{info_audio.channels}")
    pump(200)
    grab(window, "page_2_audio_done.png")

    # ---- audio export page: replace video soundtrack through UI
    ap.mode_combo.setCurrentIndex(ap.mode_combo.findData("replace"))
    pump(150)
    check("音频页切换替换视频音轨模式", ap.video_container.isVisible())
    ap._load_video(str(samples_dir / "sample.mkv"))
    pump(200)
    ok_sync = wait_until(lambda: ap._sync is not None and ap._sync_worker is None, timeout=30)
    check("GUI 自动同步检查完成", ok_sync and bool(ap.sync_info_label.text()), ap.sync_info_label.text())
    pump(100)
    grab(window, "page_2_audio_replace.png")
    ap._start_export()
    expected_video = str(GUI_AUDIO_OUT / "sample_96kHz_24bit.mkv")
    ok = wait_until(lambda: (ap._export_worker is None) and os.path.isfile(expected_video), timeout=120)
    check("GUI 视频换轨导出 (MKV)", ok and os.path.isfile(expected_video), ap.bar.status_label.text())
    if os.path.isfile(expected_video):
        info_vid = tools.probe(expected_video)
        check("GUI 换轨成品参数 (H.264 画面 + FLAC 96k/24bit)",
              info_vid.video_codec == "h264" and info_vid.audio_codec == "flac"
              and info_vid.sample_rate == 96000 and info_vid.width == 640,
              f"{info_vid.video_codec}/{info_vid.audio_codec}/{info_vid.sample_rate}/{info_vid.width}")
        check("GUI 换轨同时保存独立 FLAC", os.path.isfile(str(GUI_AUDIO_OUT / "hot_96kHz_24bit (1).flac")))
    pump(200)
    grab(window, "page_2_audio_replace_done.png")

    # ---- Other tools page: GIF sub-page
    op = window.other_page
    window.nav_buttons[3].setChecked(True)
    window.stack.setCurrentIndex(3)
    op._switch("gif")
    pump(100)
    gp = window.gif_page
    set_custom_out(gp.output, str(GUI_OUT))
    gp.files.add_paths([mkvs])
    pump(100)
    gp._start()
    ok = wait_until(lambda: (not gp.is_busy()) and os.path.isfile(str(GUI_OUT / "sample.gif")), timeout=60)
    check("GUI 视频转 GIF", ok and os.path.isfile(str(GUI_OUT / "sample.gif")))
    grab(window, "page_3_gif_done.png")

    # ---- Other tools page: frame sub-page
    op._switch("frame")
    pump(100)
    fp = window.frame_page
    grab(window, "page_4_other_frame.png")
    set_custom_out(fp.output, str(GUI_OUT))
    fp.files.add_paths([mkvs])
    fp.time_edit.setText("1.5")
    pump(100)
    fp._start()
    frame_out = str(GUI_OUT / "sample_1.5s.png")
    ok = wait_until(lambda: (not fp.is_busy()) and os.path.isfile(frame_out), timeout=40)
    check("GUI 视频截帧", ok and os.path.isfile(frame_out), frame_out)
    grab(window, "page_4_frame_done.png")

    # ---- Mix & trim page: mux first (default), video trim, audio trim
    mp = window.merge_page
    window.nav_buttons[2].setChecked(True)
    window.stack.setCurrentIndex(2)
    pump(150)
    check("混流与裁剪页默认音视频混流且分段顺序正确",
          mp.mode == "mux" and mp._mode_buttons["mux"].isChecked() and list(mp._mode_buttons) == ["mux", "video", "audio"],
          f"mode={mp.mode} order={list(mp._mode_buttons)}")
    check("已移除视频/音频合并并换成视频裁剪/音频裁剪",
          hasattr(mp, "video_trim_page") and hasattr(mp, "audio_trim_page")
          and mp._mode_buttons["video"].text().strip() == "视频裁剪"
          and mp._mode_buttons["audio"].text().strip() == "音频裁剪")
    mux_ui = mp._mux_ui
    check("混流输出格式覆盖全部视频格式", mux_ui["format"].count() == 17, str(mux_ui["format"].count()))
    check("混流右侧参数增强完整",
          all(k in mux_ui for k in ("sample_rate", "channels", "bit_depth", "volume", "loudnorm", "fade_in", "fade_out", "offset", "tail", "keep_extra", "collision")))
    mux_ui["format"].setCurrentIndex(mux_ui["format"].findData("webm"))
    pump(100)
    codec_labels = [mux_ui["audio_codec"].itemText(i) for i in range(mux_ui["audio_codec"].count())]
    check("混流音频编码随输出格式联动", any("Opus" in text for text in codec_labels), str(codec_labels))
    mux_ui["format"].setCurrentIndex(mux_ui["format"].findData("mp4"))
    pump(100)

    # ---- mux page: split audio/video (video only / audio only / both)
    split_check = mux_ui["split_check"]
    split_mode = mux_ui["split_mode"]
    split_audio_fmt = mux_ui["split_audio_format"]
    check("混流页含分离音视频与三种保存内容",
          split_check.text().startswith("分离音视频") and split_mode.count() == 3
          and [split_mode.itemData(i) for i in range(3)] == ["video", "audio", "both"]
          and split_audio_fmt.count() == 16)
    split_check.setChecked(True)
    pump(120)
    check("分离模式禁用音频源并切换默认文件名",
          (not mux_ui["audio_edit"].isEnabled()) and (not mux_ui["audio_codec"].isEnabled())
          and mux_ui["name"].text() == "split")
    split_mode.setCurrentIndex(split_mode.findData("both"))
    pump(120)
    check("分离音频格式选择显示", mux_ui["split_audio_row"].isVisible() and split_audio_fmt.isEnabled())
    mux_ui["video_edit"].setText(mkvs)
    set_custom_out(mux_ui["output"], str(GUI_OUT))
    split_audio_fmt.setCurrentIndex(split_audio_fmt.findData("mp3"))
    mux_ui["name"].setText("gui_split")
    pump(100)
    mp._start_mux()
    split_video_out = GUI_OUT / "gui_split_video.mp4"
    split_audio_out = GUI_OUT / "gui_split_audio.mp3"
    ok = wait_until(lambda: (not mp.is_busy()) and os.path.isfile(split_video_out) and os.path.isfile(split_audio_out), timeout=60)
    check("GUI 分离音视频（都保存）", ok, mp._mux_ui["bar"].status_label.text())
    if ok:
        info_sv = tools.probe(str(split_video_out))
        info_sa = tools.probe(str(split_audio_out))
        check("分离产物：视频文件无音轨、音频文件无画面",
              info_sv.has_video and not info_sv.has_audio and info_sv.video_codec == "h264"
              and info_sa.has_audio and not info_sa.has_video and info_sa.audio_codec == "mp3",
              f"v={info_sv.video_codec}/a={info_sv.has_audio} | a={info_sa.audio_codec}/v={info_sa.has_video}")
    pump(120)
    grab(window, "page_3_merge_split_done.png")
    split_check.setChecked(False)
    pump(100)
    mux_ui["name"].setText("muxed")
    grab(window, "page_3_merge_mux_default.png")

    # ---- GUI video trim with preview timeline
    mp._switch_mode("video")
    pump(120)
    vt = mp.video_trim_page
    set_custom_out(vt.output, str(GUI_OUT))
    vt.name_edit.setText("gui_trim_video")
    vt._load_video(mkvs)
    pump(200)
    wait_until(lambda: vt._frame_worker is None and vt.source_info is not None, timeout=10)
    check("视频裁剪加载视频与预览", vt.source_info is not None and abs(vt.duration - 3.0) < 0.5 and vt.timeline.duration > 0,
          f"dur={vt.duration}")
    span0 = vt.timeline.view_end - vt.timeline.view_start
    zoom_event = QWheelEvent(
        QPointF(300, 20), QPointF(300, 20), QPoint(0, 0), QPoint(0, 120),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.ControlModifier,
        Qt.ScrollPhase.NoScrollPhase, False,
    )
    QApplication.sendEvent(vt.timeline, zoom_event)
    pump(80)
    check("视频裁剪 Ctrl+滚轮缩放时间轴", (vt.timeline.view_end - vt.timeline.view_start) < span0 - 1e-3,
          f"{span0} -> {vt.timeline.view_end - vt.timeline.view_start}")
    vt.timeline.reset_view()
    pump(40)
    space_event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(vt, space_event)
    pump(180)
    video_playing = vt._playing
    QApplication.sendEvent(vt, space_event)
    pump(150)
    check("视频裁剪空格键播放/停止", video_playing and not vt._playing, f"on={video_playing} playing={vt._playing}")
    pump(120)
    vt.start_spin.setValue(0.5)
    vt.end_spin.setValue(1.5)
    pump(120)
    check("视频裁剪时间轴与时长联动",
          abs(vt.timeline.start - 0.5) < 0.02 and abs(vt.timeline.end - 1.5) < 0.02
          and "01.000" in vt.clip_duration_label.text(),
          f"timeline={vt.timeline.start}-{vt.timeline.end} label={vt.clip_duration_label.text()}")
    vt._start_trim()
    trimmed_video = str(GUI_OUT / "gui_trim_video.mp4")
    ok = wait_until(lambda: (not mp.is_busy()) and os.path.isfile(trimmed_video), timeout=90)
    check("GUI 视频裁剪导出", ok and os.path.isfile(trimmed_video), vt.bar.status_label.text())
    if os.path.isfile(trimmed_video):
        info_tv = tools.probe(trimmed_video)
        check("视频裁剪成品时长 ~1s", abs((info_tv.duration or 0) - 1.0) < 0.35 and info_tv.has_video, str(info_tv.duration))
    pump(150)
    grab(window, "page_3_video_trim_done.png")

    # ---- GUI audio trim with waveform, mute region and trim-to-selection
    mp._switch_mode("audio")
    pump(120)
    atp = mp.audio_trim_page
    set_custom_out(atp.output, str(GUI_OUT))
    atp.name_edit.setText("gui_trim_audio")
    atp._load_audio(str(samples_dir / "hot.wav"))
    pump(150)
    ok = wait_until(lambda: atp._wave_worker is None and len(atp.envelope) > 100, timeout=15)
    check("音频裁剪加载波形", ok and abs(atp.duration - 3.0) < 0.5, f"buckets={len(atp.envelope)} dur={atp.duration}")
    span0 = atp.waveform.view_end - atp.waveform.view_start
    zoom_event2 = QWheelEvent(
        QPointF(300, 80), QPointF(300, 80), QPoint(0, 0), QPoint(0, 120),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.ControlModifier,
        Qt.ScrollPhase.NoScrollPhase, False,
    )
    QApplication.sendEvent(atp.waveform, zoom_event2)
    pump(80)
    check("音频裁剪 Ctrl+滚轮缩放波形", (atp.waveform.view_end - atp.waveform.view_start) < span0 - 1e-3,
          f"{span0} -> {atp.waveform.view_end - atp.waveform.view_start}")
    atp.waveform.reset_view()
    pump(40)
    space_event2 = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(atp, space_event2)
    pump(180)
    audio_playing = atp._playing
    QApplication.sendEvent(atp, space_event2)
    pump(150)
    check("音频裁剪空格键试听/停止", audio_playing and not atp._playing, f"on={audio_playing} playing={atp._playing}")
    pump(120)
    atp.waveform.set_selection((1.0, 2.0))
    atp._on_selection_changed(1.0, 2.0)
    pump(60)
    atp._mute_selection()
    pump(60)
    check("音频裁剪静音选区", len(atp.mute_regions) == 1, str(atp.mute_regions))
    atp._trim_to_selection()
    pump(80)
    check("音频裁剪裁剪为选区",
          abs(atp.trim_start - 1.0) < 0.02 and abs(atp.trim_end - 2.0) < 0.02 and len(atp.mute_regions) == 1,
          f"{atp.trim_start}-{atp.trim_end}")
    pump(100)
    grab(window, "page_3_audio_trim_selection.png")
    atp._start_trim()
    trimmed_audio = str(GUI_OUT / "gui_trim_audio.mp3")
    ok = wait_until(lambda: (not mp.is_busy()) and os.path.isfile(trimmed_audio), timeout=60)
    check("GUI 音频裁剪导出（含静音区间）", ok and os.path.isfile(trimmed_audio), atp.bar.status_label.text())
    if os.path.isfile(trimmed_audio):
        info_ta = tools.probe(trimmed_audio)
        check("音频裁剪成品时长 ~1s", abs((info_ta.duration or 0) - 1.0) < 0.35 and info_ta.audio_codec == "mp3",
              f"{info_ta.duration}/{info_ta.audio_codec}")
    pump(150)
    grab(window, "page_3_audio_trim_done.png")

    # ---- settings page reflects tools
    window.nav_buttons[4].setChecked(True)
    window.stack.setCurrentIndex(4)
    pump(150)
    check("设置页显示已就绪", "已就绪" in sp.ready_badge.text(), sp.ready_badge.text())

    # ---- window size memory: closing saves geometry, next start restores it
    window.resize(1370, 830)
    pump(180)
    window.close()
    pump(150)
    reopened = MainWindow()
    reopened.show()
    pump(350)
    check("下次启动恢复上次关闭时的窗口大小",
          abs(reopened.width() - 1370) <= 2 and abs(reopened.height() - 830) <= 2,
          f"{reopened.width()}x{reopened.height()}")
    reopened.close()
    pump(150)
    QMessageBox.warning, QMessageBox.information, QMessageBox.question = orig_dialogs
    unexpected = [d for d in dialogs if d[0] == "warning"]
    if unexpected:
        print("Dialogs captured:", unexpected)

    failed = [name for name, ok, _ in RESULTS if not ok]
    print(f"\nGUI Result: {len(RESULTS) - len(failed)} passed, {len(failed)} failed")
    if failed:
        print("Failed:", ", ".join(failed))
        return 1
    print("Screenshots:", SHOTS_DIR)
    return 0


if __name__ == "__main__":
    sys.exit(main())
