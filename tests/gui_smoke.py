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

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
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
    before_sizes = list(cp.body_splitter.sizes())
    cp.body_splitter.setSizes([420, 820])
    pump(100)
    after_sizes = list(cp.body_splitter.sizes())
    check("拖动左右分隔条可调整宽度", after_sizes != before_sizes and after_sizes[0] < after_sizes[1],
          f"{before_sizes} -> {after_sizes}")
    cp.body_splitter.setSizes([650, 600])
    pump(100)
    check("音视频图片各一个格式搜索框",
          all(panel._format_combos[k].isEditable() and panel._format_combos[k].count() >= 15 for k in ("video", "audio", "image")),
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
    check("队列下拉列表显示文件", cp.queue_combo.count() == 2 and "sample.mkv" in cp.queue_combo.itemText(1),
          f"count={cp.queue_combo.count()}")
    job = cp.controller.jobs[0]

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
    pump(200)
    grab(window, "page_1_convert_done.png")

    # ---- convert page: image target (PNG -> JPG)
    cp._clear_queue()
    pump(100)
    pick_format(panel, "image", "jpg")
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

    # ---- Merge page: mux first (default), then video merge
    mp = window.merge_page
    window.nav_buttons[2].setChecked(True)
    window.stack.setCurrentIndex(2)
    pump(150)
    check("合并页默认音视频混流且排在最前",
          mp.mode == "mux" and mp._mode_buttons["mux"].isChecked() and list(mp._mode_buttons) == ["mux", "video", "audio"],
          f"mode={mp.mode} order={list(mp._mode_buttons)}")
    grab(window, "page_3_merge_mux_default.png")
    mp._switch_mode("video")
    pump(100)
    v_ui = mp._video_ui
    set_custom_out(v_ui["output"], str(GUI_OUT))
    v_ui["files"].add_paths([mkvs, mkv2])
    v_ui["name"].setText("gui_merged")
    pump(100)
    mp._start_video_merge()
    merged_out = str(GUI_OUT / "gui_merged.mp4")
    ok = wait_until(lambda: (not mp.is_busy()) and os.path.isfile(merged_out), timeout=60)
    check("GUI 视频合并", ok and os.path.isfile(merged_out), merged_out)
    grab(window, "page_2_merge_done.png")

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
