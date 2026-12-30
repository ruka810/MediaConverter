"""Headless smoke test for core conversion logic (no Qt needed)."""

from __future__ import annotations

import array
import io
import math
import os
import shutil
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))
TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from PIL import Image  # noqa: E402

from audio_tools import (  # noqa: E402
    AudioToolError,
    _run_capture as audio_run_capture,
    audio_duration,
    build_audio_export_args,
    build_replace_video_args,
    compute_sync,
    find_audio_stream,
    find_video_stream,
    measure_peaks,
    stream_bit_depth,
    validate_settings,
    verify_audio_decodes,
    verify_audio_output,
    verify_replaced_video,
    video_duration,
)
from command_builder import (  # noqa: E402
    plan_convert,
    plan_frame,
    plan_gif,
    plan_merge_audio,
    plan_merge_video,
    plan_mux,
    plan_split_audio_only,
    plan_split_video_only,
    resolve_output_path,
)
from ffmpeg_tools import FFmpegTools  # noqa: E402
from image_convert import convert_image  # noqa: E402
from make_samples import make_samples  # noqa: E402
from models import ConvertOptions  # noqa: E402
from presets import PresetStore, find_built_in, preset_options  # noqa: E402
from settings_store import SettingsStore  # noqa: E402
from trim_tools import (  # noqa: E402
    AudioTrimOptions,
    compute_waveform,
    extract_frame_png,
    make_audio_preview_wav,
    plan_trim_audio,
    plan_trim_video,
    sanitize_filename,
)

TMP_DIR = TESTS_DIR / "tmp"
SAMPLES_DIR = TMP_DIR / "samples"
OUT_DIR = TMP_DIR / "out"


class Smoke:
    def __init__(self) -> None:
        self.passed = 0
        self.failed: list[str] = []

    def check(self, name: str, cond: bool, detail: str = "") -> None:
        if cond:
            print(f"[PASS] {name}")
            self.passed += 1
        else:
            print(f"[FAIL] {name} {detail}")
            self.failed.append(name)

    def skip(self, name: str, reason: str) -> None:
        print(f"[SKIP] {name} ({reason})")


def run_plan(tools: FFmpegTools, plan) -> tuple[int, str, bool]:
    if plan.kind == "image":
        ops = plan.extra.get("image_transform") or {}
        try:
            convert_image(
                plan.input_path, plan.actual_output_path, plan.image_format, plan.image_quality,
                resize=ops.get("resize"),
                keep_aspect=bool(ops.get("keep_aspect", True)),
                rotate=int(ops.get("rotate", 0) or 0),
                flip_h=bool(ops.get("flip_h", False)),
                flip_v=bool(ops.get("flip_v", False)),
                crop=ops.get("crop"),
            )
        except Exception as exc:  # noqa: BLE001
            return 1, str(exc), False
        return 0, "", False

    cancel_event = plan.extra.get("cancel_event")
    rc, tail, canceled = tools.run_with_progress(plan.args, plan.duration, lambda *a: None, cancel_event)
    if rc == 0 and not canceled:
        if plan.actual_output_path != plan.output_path:
            os.replace(plan.actual_output_path, plan.output_path)
    return rc, tail, canceled


def main() -> int:
    s = Smoke()

    if TMP_DIR.exists():
        shutil.rmtree(TMP_DIR, ignore_errors=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    tools = FFmpegTools()
    s.check("ffmpeg located", tools.is_ready, tools.ffmpeg_path)
    s.check("ffprobe located", tools.probe_ready, tools.ffprobe_path)
    print("  ffmpeg version:", tools.version())
    if not (tools.is_ready and tools.probe_ready):
        return 1

    hw = tools.detect_hw()
    print("  hardware encoders:", hw if hw else "none detected (software encoding only)")

    print("Generating samples...")
    samples = make_samples(tools, str(SAMPLES_DIR))
    s.check("samples generated", all(os.path.isfile(p) for p in samples.values()))

    info_mkv = tools.probe(samples["mkv"])
    s.check("probe mkv", info_mkv.has_video and info_mkv.has_audio and abs(info_mkv.duration - 3.0) < 0.4,
            f"dur={info_mkv.duration} v={info_mkv.video_codec} a={info_mkv.audio_codec}")

    def make_opts(**kwargs) -> ConvertOptions:
        base = ConvertOptions(custom_output_dir=str(OUT_DIR), output_dir_mode="custom", collision_policy="overwrite")
        return base.merged_with(kwargs)

    def out_path(name: str) -> str:
        return str(OUT_DIR / name)

    # 1) mkv -> mp4
    opts = make_opts(target_format="mp4")
    plan = plan_convert(samples["mkv"], opts, info_mkv, tools, str(TMP_DIR / "work"), output_path=out_path("t_mkv_to_mp4.mp4"))
    rc, tail, _ = run_plan(tools, plan)
    ok = rc == 0 and os.path.isfile(out_path("t_mkv_to_mp4.mp4"))
    s.check("mkv -> mp4", ok, tail[-300:])
    if ok:
        info = tools.probe(out_path("t_mkv_to_mp4.mp4"))
        s.check("mkv -> mp4 params", info.video_codec == "h264" and info.audio_codec == "aac"
                and info.width == 640 and info.height == 360 and abs(info.duration - 3.0) < 0.4,
                f"{info.video_codec}/{info.audio_codec}/{info.width}x{info.height}/{info.duration}")

    # 2) wav -> mp3 with custom sample rate / mono / 96k
    info_wav = tools.probe(samples["wav"])
    opts = make_opts(target_format="mp3", audio_bitrate_kbps=96, sample_rate="22050", channels="mono")
    plan = plan_convert(samples["wav"], opts, info_wav, tools, str(TMP_DIR / "work"), output_path=out_path("t_wav_to_mp3.mp3"))
    rc, tail, _ = run_plan(tools, plan)
    ok = rc == 0 and os.path.isfile(out_path("t_wav_to_mp3.mp3"))
    s.check("wav -> mp3", ok, tail[-300:])
    if ok:
        info = tools.probe(out_path("t_wav_to_mp3.mp3"))
        s.check("wav -> mp3 params (22050/mono/96k)",
                info.audio_codec == "mp3" and info.sample_rate == 22050 and info.channels == 1
                and 75000 <= info.bitrate <= 115000 and abs(info.duration - 3.0) < 0.4,
                f"sr={info.sample_rate} ch={info.channels} br={info.bitrate} dur={info.duration}")

    # 3) mp3 -> ogg
    info_mp3 = tools.probe(samples["mp3"])
    opts = make_opts(target_format="ogg")
    plan = plan_convert(samples["mp3"], opts, info_mp3, tools, str(TMP_DIR / "work"), output_path=out_path("t_mp3_to_ogg.ogg"))
    rc, tail, _ = run_plan(tools, plan)
    ok = rc == 0 and os.path.isfile(out_path("t_mp3_to_ogg.ogg"))
    s.check("mp3 -> ogg", ok, tail[-300:])
    if ok:
        info = tools.probe(out_path("t_mp3_to_ogg.ogg"))
        s.check("mp3 -> ogg params", info.audio_codec == "vorbis" and abs(info.duration - 3.0) < 0.4,
                f"codec={info.audio_codec} dur={info.duration}")

    # 4) mp4 -> mkv copy (remux)
    info_t_mp4 = tools.probe(out_path("t_mkv_to_mp4.mp4"))
    opts = make_opts(target_format="mkv", v_codec="copy", a_codec="copy")
    plan = plan_convert(out_path("t_mkv_to_mp4.mp4"), opts, info_t_mp4, tools, str(TMP_DIR / "work"), output_path=out_path("t_mp4_to_mkv.mkv"))
    rc, tail, _ = run_plan(tools, plan)
    ok = rc == 0 and os.path.isfile(out_path("t_mp4_to_mkv.mkv"))
    s.check("mp4 -> mkv remux (copy)", ok, tail[-300:])
    if ok:
        info = tools.probe(out_path("t_mp4_to_mkv.mkv"))
        s.check("mp4 -> mkv remux params", info.video_codec == "h264" and info.audio_codec == "aac"
                and abs(info.duration - 3.0) < 0.4, f"{info.video_codec}/{info.audio_codec}/{info.duration}")

    # 5) trim + speed + rotate
    opts = make_opts(target_format="mp4", trim_start_s=0.5, trim_end_s=2.5, speed=2.0, rotate=90)
    plan = plan_convert(samples["mkv"], opts, info_mkv, tools, str(TMP_DIR / "work"), output_path=out_path("t_trim_speed_rotate.mp4"))
    rc, tail, _ = run_plan(tools, plan)
    ok = rc == 0 and os.path.isfile(out_path("t_trim_speed_rotate.mp4"))
    s.check("trim + speed + rotate", ok, tail[-300:])
    if ok:
        info = tools.probe(out_path("t_trim_speed_rotate.mp4"))
        s.check("trim + speed + rotate params",
                info.width == 360 and info.height == 640 and abs(info.duration - 1.0) < 0.35,
                f"{info.width}x{info.height} dur={info.duration}")

    # 6) target size
    opts = make_opts(target_format="mp4", quality_mode="target_size", target_size_mb=1, audio_bitrate_kbps=128)
    plan = plan_convert(samples["mkv"], opts, info_mkv, tools, str(TMP_DIR / "work"), output_path=out_path("t_target_size.mp4"))
    rc, tail, _ = run_plan(tools, plan)
    ok = rc == 0 and os.path.isfile(out_path("t_target_size.mp4"))
    s.check("target size compression", ok, tail[-300:])
    if ok:
        size = os.path.getsize(out_path("t_target_size.mp4"))
        s.check("target size ~1MB", 150_000 <= size <= 1_150_000, f"size={size}")

    # 7) video -> gif via convert page plan
    opts = make_opts(target_format="gif")
    plan = plan_convert(samples["mkv"], opts, info_mkv, tools, str(TMP_DIR / "work"), output_path=out_path("t_convert.gif"))
    rc, tail, _ = run_plan(tools, plan)
    ok = rc == 0 and os.path.isfile(out_path("t_convert.gif"))
    s.check("video -> gif (convert plan)", ok, tail[-300:])
    if ok:
        with Image.open(out_path("t_convert.gif")) as gif:
            s.check("gif animated & size", gif.is_animated and gif.n_frames > 2 and gif.size == (480, 270),
                    f"frames={getattr(gif, 'n_frames', 0)} size={gif.size}")

    # 8) frame capture
    plan = plan_frame(samples["mkv"], 1.5, out_path("t_frame.png"), "png", tools)
    rc, tail, _ = run_plan(tools, plan)
    ok = rc == 0 and os.path.isfile(out_path("t_frame.png"))
    s.check("frame capture", ok, tail[-300:])
    if ok:
        with Image.open(out_path("t_frame.png")) as frame:
            s.check("frame size 640x360", frame.size == (640, 360), str(frame.size))

    # 9) merge videos (copy)
    info_mkv2 = tools.probe(samples["mkv2"])
    plan = plan_merge_video([samples["mkv"], samples["mkv2"]], out_path("t_merged.mkv"), False, tools, [info_mkv, info_mkv2], str(TMP_DIR / "work"))
    rc, tail, _ = run_plan(tools, plan)
    ok = rc == 0 and os.path.isfile(out_path("t_merged.mkv"))
    s.check("video merge (copy)", ok, tail[-300:])
    if ok:
        info = tools.probe(out_path("t_merged.mkv"))
        s.check("video merge duration ~5s", abs(info.duration - 5.0) < 0.6 and info.video_codec == "h264",
                f"dur={info.duration} codec={info.video_codec}")

    # 9b) merge videos (re-encode)
    plan = plan_merge_video([samples["mkv"], samples["mkv2"]], out_path("t_merged_reencode.mp4"), True, tools, [info_mkv, info_mkv2], str(TMP_DIR / "work"))
    rc, tail, _ = run_plan(tools, plan)
    ok = rc == 0 and os.path.isfile(out_path("t_merged_reencode.mp4"))
    s.check("video merge (re-encode)", ok, tail[-300:])
    if ok:
        info = tools.probe(out_path("t_merged_reencode.mp4"))
        s.check("video merge reencode params", abs(info.duration - 5.0) < 0.6 and info.video_codec == "h264" and info.audio_codec == "aac",
                f"dur={info.duration} {info.video_codec}/{info.audio_codec}")

    # 10) merge audio
    info_wav2 = tools.probe(samples["wav2"])
    aopts = ConvertOptions(audio_bitrate_kbps=192, sample_rate="44100", channels="stereo")
    plan = plan_merge_audio([samples["wav"], samples["wav2"]], out_path("t_merge_audio.mp3"), "mp3", aopts, tools, [info_wav, info_wav2])
    rc, tail, _ = run_plan(tools, plan)
    ok = rc == 0 and os.path.isfile(out_path("t_merge_audio.mp3"))
    s.check("audio merge", ok, tail[-300:])
    if ok:
        info = tools.probe(out_path("t_merge_audio.mp3"))
        s.check("audio merge params", abs(info.duration - 5.0) < 0.6 and info.audio_codec == "mp3"
                and info.sample_rate == 44100 and info.channels == 2,
                f"dur={info.duration} {info.audio_codec} sr={info.sample_rate} ch={info.channels}")

    # 11) mux video + audio
    plan = plan_mux(samples["mkv"], samples["mp3"], out_path("t_mux.mp4"), "mp4", "aac", 192, tools, info_mkv, info_mp3, str(TMP_DIR / "work"))
    rc, tail, _ = run_plan(tools, plan)
    ok = rc == 0 and os.path.isfile(out_path("t_mux.mp4"))
    s.check("mux video + audio", ok, tail[-300:])
    if ok:
        info = tools.probe(out_path("t_mux.mp4"))
        s.check("mux params", info.video_codec == "h264" and info.audio_codec == "aac" and abs(info.duration - 3.0) < 0.4,
                f"{info.video_codec}/{info.audio_codec}/{info.duration}")

    # 12) text watermark
    opts = make_opts(target_format="mp4", watermark_type="text", watermark_text="测试水印 Test",
                     watermark_font_size=24, watermark_opacity=0.7, watermark_position="bottom-right")
    plan = plan_convert(samples["mkv"], opts, info_mkv, tools, str(TMP_DIR / "work_wm1"), output_path=out_path("t_wm_text.mp4"))
    rc, tail, _ = run_plan(tools, plan)
    s.check("text watermark", rc == 0 and os.path.isfile(out_path("t_wm_text.mp4")), tail[-300:])

    # 12b) image watermark
    opts = make_opts(target_format="mp4", watermark_type="image", watermark_image=samples["logo"],
                     watermark_width_ratio=0.2, watermark_position="top-left")
    plan = plan_convert(samples["mkv"], opts, info_mkv, tools, str(TMP_DIR / "work_wm2"), output_path=out_path("t_wm_image.mp4"))
    rc, tail, _ = run_plan(tools, plan)
    s.check("image watermark", rc == 0 and os.path.isfile(out_path("t_wm_image.mp4")), tail[-300:])

    # 13) soft subtitle embed
    opts = make_opts(target_format="mp4", subtitle_path=samples["srt"], subtitle_mode="soft")
    plan = plan_convert(samples["mkv"], opts, info_mkv, tools, str(TMP_DIR / "work"), output_path=out_path("t_soft_sub.mp4"))
    rc, tail, _ = run_plan(tools, plan)
    ok = rc == 0 and os.path.isfile(out_path("t_soft_sub.mp4"))
    s.check("soft subtitle embed", ok, tail[-300:])
    if ok:
        info = tools.probe(out_path("t_soft_sub.mp4"))
        streams = info.raw.get("streams") or []
        subs = [st for st in streams if st.get("codec_type") == "subtitle"]
        s.check("soft subtitle stream present (mov_text)",
                len(subs) == 1 and subs[0].get("codec_name") == "mov_text",
                str([st.get("codec_name") for st in subs]))

    # 14) burn subtitle (if libass available)
    if tools.has_filter("subtitles"):
        opts = make_opts(target_format="mp4", subtitle_path=samples["srt"], subtitle_mode="burn")
        plan = plan_convert(samples["mkv"], opts, info_mkv, tools, str(TMP_DIR / "work"), output_path=out_path("t_burn_sub.mp4"))
        rc, tail, _ = run_plan(tools, plan)
        s.check("burn subtitle", rc == 0 and os.path.isfile(out_path("t_burn_sub.mp4")), tail[-300:])
    else:
        s.skip("burn subtitle", "subtitles filter not available")

    # 14b) audio export / peak / replacement (replaces the old audio script)
    print("-- audio export / replacement tests --")
    info_hot = tools.probe(samples["hot"])
    settings_hi = validate_settings(96000, 24, 128, 12, 0.97, "三角抖动（推荐）")
    peak = measure_peaks(tools, samples["hot"], settings_hi)
    s.check(
        "peak measurement (sample / true / loudness)",
        -0.8 < peak.sample < -0.05 and peak.true >= peak.sample - 0.1 and peak.loudness is not None,
        f"sample={peak.sample} true={peak.true} loud={peak.loudness}",
    )
    s.check("recommended gain leaves 1 dB headroom", peak.recommended_gain == -1.0, str(peak.recommended_gain))

    audio_dir = OUT_DIR / "audio_export"
    audio_dir.mkdir(parents=True, exist_ok=True)
    gain = peak.recommended_gain

    flac_out = str(audio_dir / "hot_96kHz_24bit.flac")
    args = build_audio_export_args(tools, samples["hot"], settings_hi, gain, "flac", flac_out)
    rc, tail, _ = tools.run_with_progress(args, audio_duration(info_hot) or 0.0, lambda *a: None)
    ok = rc == 0 and os.path.isfile(flac_out)
    s.check("export FLAC 96kHz/24bit with recommended gain", ok, tail[-300:])
    if ok:
        info_flac = verify_audio_output(tools, flac_out, settings_hi, info_hot, "flac")
        stream = find_audio_stream(info_flac) or {}
        s.check(
            "FLAC export params (96k / 24bit / 2ch)",
            stream.get("codec_name") == "flac" and int(stream.get("sample_rate") or 0) == 96000
            and stream_bit_depth(stream) == 24 and stream.get("channels") == 2,
            f"{stream.get('codec_name')} sr={stream.get('sample_rate')} bits={stream_bit_depth(stream)} ch={stream.get('channels')}",
        )
        verify_audio_decodes(tools, flac_out)
        peak_after = measure_peaks(tools, flac_out, settings_hi)
        s.check("gain applied (output true peak <= -0.6 dBTP)", peak_after.true <= -0.6, f"true={peak_after.true} sample={peak_after.sample}")

    settings_cd = validate_settings(44100, 16, 128, 12, 0.97, "关闭抖动")
    wav_out = str(audio_dir / "hot_44.1kHz_16bit.wav")
    args = build_audio_export_args(tools, samples["hot"], settings_cd, 0.0, "wav", wav_out)
    rc, tail, _ = tools.run_with_progress(args, audio_duration(info_hot) or 0.0, lambda *a: None)
    ok = rc == 0 and os.path.isfile(wav_out)
    s.check("export WAV 44.1kHz/16bit (dither off)", ok, tail[-300:])
    if ok:
        info_wav_out = verify_audio_output(tools, wav_out, settings_cd, info_hot, "wav")
        st = find_audio_stream(info_wav_out) or {}
        s.check(
            "WAV export params (pcm_s16le / 44100 / 16bit)",
            st.get("codec_name") == "pcm_s16le" and int(st.get("sample_rate") or 0) == 44100 and stream_bit_depth(st) == 16,
            f"{st.get('codec_name')} sr={st.get('sample_rate')} bits={stream_bit_depth(st)}",
        )

    mismatch_raised = False
    try:
        verify_audio_output(tools, wav_out, settings_hi, info_hot, "wav")
    except AudioToolError:
        mismatch_raised = True
    s.check("spec verification rejects mismatched output", mismatch_raised)

    # video soundtrack replacement
    replace_settings = validate_settings(48000, 24, 128, 12, 0.97, "三角抖动（推荐）")
    sub_video = out_path("t_soft_sub.mp4")
    info_sub_video = tools.probe(sub_video)
    src_video_stream = find_video_stream(info_sub_video) or {}

    def run_replace(tag: str, offset_ms: int, trim: bool):
        work_dir = TMP_DIR / f"work_replace_{tag}"
        work_dir.mkdir(parents=True, exist_ok=True)
        staged_audio = str(work_dir / "audio.flac")
        dest_audio = str(audio_dir / f"hot_{tag}_48kHz_24bit.flac")
        dest_video = str(audio_dir / f"soft_{tag}.mkv")
        args = build_audio_export_args(tools, samples["hot"], replace_settings, 0.0, "flac", staged_audio)
        rc1, tail1, _ = tools.run_with_progress(args, audio_duration(info_hot) or 0.0, lambda *a: None)
        if rc1 != 0:
            return False, tail1, dest_video, dest_audio
        verify_audio_output(tools, staged_audio, replace_settings, info_hot, "flac")
        args = build_replace_video_args(
            tools, sub_video, staged_audio, replace_settings, info_sub_video, dest_video, offset_ms, trim,
        )
        rc2, tail2, _ = tools.run_with_progress(args, video_duration(info_sub_video) or 0.0, lambda *a: None)
        if rc2 != 0:
            return False, tail2, dest_video, dest_audio
        verify_replaced_video(tools, dest_video, replace_settings, info_hot, info_sub_video)
        verify_audio_decodes(tools, dest_video)
        os.replace(staged_audio, dest_audio)
        return True, "", dest_video, dest_audio

    ok, msg, vid_base, aud_base = run_replace("base", 0, False)
    s.check("replace video soundtrack (copy video + FLAC track + standalone FLAC)", ok and os.path.isfile(vid_base) and os.path.isfile(aud_base), msg[-300:])
    if ok:
        info_base = tools.probe(vid_base)
        v_out = find_video_stream(info_base) or {}
        a_out = find_audio_stream(info_base) or {}
        subs_out = [st for st in (info_base.raw.get("streams") or []) if st.get("codec_type") == "subtitle"]
        s.check(
            "replaced video keeps picture + subtitle, new FLAC audio 48kHz/24bit",
            v_out.get("codec_name") == src_video_stream.get("codec_name")
            and v_out.get("width") == src_video_stream.get("width") and v_out.get("height") == src_video_stream.get("height")
            and a_out.get("codec_name") == "flac" and int(a_out.get("sample_rate") or 0) == 48000
            and stream_bit_depth(a_out) == 24 and a_out.get("channels") == 2 and len(subs_out) >= 1,
            f"v={v_out.get('codec_name')} {v_out.get('width')}x{v_out.get('height')} a={a_out.get('codec_name')} sr={a_out.get('sample_rate')} bits={stream_bit_depth(a_out)} subs={len(subs_out)}",
        )
        s.check("replaced video duration ~3s", abs((info_base.duration or 0) - 3.0) < 0.5, str(info_base.duration))

    # replace video into MP4 container with ALAC 48kHz/24bit
    alac_dir = TMP_DIR / "work_alac"
    alac_dir.mkdir(parents=True, exist_ok=True)
    alac_audio = str(alac_dir / "audio.m4a")
    args = build_audio_export_args(tools, samples["hot"], replace_settings, 0.0, "alac", alac_audio)
    rc, tail, _ = tools.run_with_progress(args, audio_duration(info_hot) or 0.0, lambda *a: None)
    ok = rc == 0 and os.path.isfile(alac_audio)
    if ok:
        verify_audio_output(tools, alac_audio, replace_settings, info_hot, "alac")
        mp4_out = str(audio_dir / "soft_alac.mp4")
        args = build_replace_video_args(
            tools, sub_video, alac_audio, replace_settings, info_sub_video, mp4_out, 0, False, audio_codec="alac",
        )
        rc2, tail2, _ = tools.run_with_progress(args, video_duration(info_sub_video) or 0.0, lambda *a: None)
        if rc2 == 0 and os.path.isfile(mp4_out):
            verify_replaced_video(tools, mp4_out, replace_settings, info_hot, info_sub_video, audio_codec="alac")
            verify_audio_decodes(tools, mp4_out)
            info_alac = tools.probe(mp4_out)
            alac_stream = find_audio_stream(info_alac) or {}
            s.check(
                "replace video to MP4 with ALAC 48kHz/24bit",
                info_alac.video_codec == "h264" and info_alac.audio_codec == "alac"
                and int(alac_stream.get("sample_rate") or 0) == 48000 and stream_bit_depth(alac_stream) == 24,
                f"{info_alac.video_codec}/{info_alac.audio_codec}/{alac_stream.get('sample_rate')}/bits={stream_bit_depth(alac_stream)}",
            )
        else:
            s.check("replace video to MP4 with ALAC 48kHz/24bit", False, tail2[-200:])
    else:
        s.check("replace video to MP4 with ALAC 48kHz/24bit", False, tail[-200:])

    # mux preserves subtitles/metadata of the video when keep_extra is on
    info_mp3_mux = tools.probe(samples["mp3"])
    plan = plan_mux(
        sub_video, samples["mp3"], out_path("t_mux_preserve.mkv"), "mkv", "aac", 192,
        tools, info_sub_video, info_mp3_mux, str(TMP_DIR / "work"), keep_extra=True, trim_to_video=True,
    )
    rc, tail, _ = run_plan(tools, plan)
    ok = rc == 0 and os.path.isfile(out_path("t_mux_preserve.mkv"))
    if ok:
        info_mp = tools.probe(out_path("t_mux_preserve.mkv"))
        subs_mp = [st for st in (info_mp.raw.get("streams") or []) if st.get("codec_type") == "subtitle"]
        s.check(
            "mux keeps original subtitles (keep_extra)",
            len(subs_mp) >= 1 and info_mp.video_codec == "h264" and info_mp.audio_codec == "aac"
            and abs((info_mp.duration or 0) - 3.0) < 0.5,
            f"subs={len(subs_mp)} {info_mp.video_codec}/{info_mp.audio_codec}/{info_mp.duration}",
        )
    else:
        s.check("mux keeps original subtitles (keep_extra)", False, tail[-200:])

    ok_delay, msg_delay, vid_delay, _ = run_replace("delay500", 500, False)
    if ok_delay:
        info_delay = tools.probe(vid_delay)
        s.check("replace with +500 ms delay extends tail", abs((info_delay.duration or 0) - 3.5) < 0.5, f"dur={info_delay.duration}")
    else:
        s.check("replace with +500 ms delay", False, msg_delay[-300:])

    ok_trim, msg_trim, vid_trim, _ = run_replace("trim500", -500, True)
    if ok_trim:
        info_trim = tools.probe(vid_trim)
        s.check("replace with -500 ms & trim-to-picture stays ~3s", abs((info_trim.duration or 0) - 3.0) < 0.5, f"dur={info_trim.duration}")
    else:
        s.check("replace with -500 ms & trim-to-picture", False, msg_trim[-300:])

    # waveform auto-sync (+500 ms) on the generated song/video pair
    info_song = tools.probe(samples["song"])
    info_sync_video = tools.probe(samples["sync_video"])
    t_sync = time.time()
    sync_result = compute_sync(tools, info_song, info_sync_video)
    sync_elapsed = time.time() - t_sync
    print(f"  sync analysis elapsed: {sync_elapsed:.1f}s")
    s.check(
        "auto waveform sync suggests +500 ms",
        sync_result.offset_ms is not None and abs(sync_result.offset_ms - 500) <= 20 and "波形匹配" in sync_result.note,
        f"offset={sync_result.offset_ms} note={sync_result.note} elapsed={sync_elapsed:.1f}s",
    )

    # 15) image convert (Pillow)
    info_png = tools.probe(samples["png"])
    opts = make_opts(target_format="webp")
    plan = plan_convert(samples["png"], opts, info_png, tools, str(TMP_DIR / "work"), output_path=out_path("t_pic.webp"))
    plan.image_quality = 80
    s.check("image plan kind", plan.kind == "image", plan.kind)
    rc, tail, _ = run_plan(tools, plan)
    ok = rc == 0 and os.path.isfile(out_path("t_pic.webp"))
    s.check("png -> webp", ok, tail[-300:])
    if ok:
        with Image.open(out_path("t_pic.webp")) as im:
            s.check("png -> webp params", im.format == "WEBP" and im.size == (640, 480), f"{im.format} {im.size}")

    # 15a) mux enhanced audio options, trim pages core, image transforms, gif params
    print("-- mux options / trim / image transform tests --")
    mux_opts = ConvertOptions(volume_db=-6.0, fade_in_s=0.2, fade_out_s=0.2, sample_rate="44100", channels="mono", loudnorm=False)
    plan = plan_mux(
        samples["mkv"], samples["wav"], out_path("t_mux_opts.mp4"), "mp4", "aac", 128,
        tools, info_mkv, info_wav, str(TMP_DIR / "work"),
        audio_options=mux_opts, offset_ms=200, trim_to_video=True, keep_extra=False,
    )
    rc, tail, _ = run_plan(tools, plan)
    if rc == 0 and os.path.isfile(out_path("t_mux_opts.mp4")):
        info_mo = tools.probe(out_path("t_mux_opts.mp4"))
        s.check(
            "mux audio options (mono/44100/offset/volume/fades)",
            info_mo.audio_codec == "aac" and info_mo.sample_rate == 44100 and info_mo.channels == 1
            and abs((info_mo.duration or 0) - 3.0) < 0.5,
            f"{info_mo.audio_codec}/{info_mo.sample_rate}/{info_mo.channels}/dur={info_mo.duration}",
        )
    else:
        s.check("mux audio options (mono/44100/offset/volume/fades)", False, tail[-200:])

    # split video source into separate video-only / audio-only files
    split_video_out = out_path("t_split_video.mp4")
    plan = plan_split_video_only(samples["mkv"], split_video_out, "mp4", tools, info_mkv)
    rc, tail, _ = run_plan(tools, plan)
    if rc == 0 and os.path.isfile(split_video_out):
        info_sv = tools.probe(split_video_out)
        s.check(
            "split video only (no audio track)",
            info_sv.has_video and not info_sv.has_audio and info_sv.video_codec == "h264"
            and abs((info_sv.duration or 0) - 3.0) < 0.5,
            f"v={info_sv.has_video} a={info_sv.has_audio} {info_sv.video_codec}/{info_sv.duration}",
        )
    else:
        s.check("split video only (no audio track)", False, tail[-200:])

    split_audio_out = out_path("t_split_audio.mp3")
    plan = plan_split_audio_only(
        samples["mkv"], split_audio_out, "mp3",
        ConvertOptions(audio_bitrate_kbps=128, sample_rate="44100", channels="stereo"),
        tools, info_mkv,
    )
    rc, tail, _ = run_plan(tools, plan)
    if rc == 0 and os.path.isfile(split_audio_out):
        info_sa = tools.probe(split_audio_out)
        s.check(
            "split audio only (mp3 / 44100 / stereo, no video)",
            info_sa.has_audio and not info_sa.has_video and info_sa.audio_codec == "mp3"
            and info_sa.sample_rate == 44100 and info_sa.channels == 2
            and abs((info_sa.duration or 0) - 3.0) < 0.5,
            f"a={info_sa.has_audio} v={info_sa.has_video} {info_sa.audio_codec}/{info_sa.sample_rate}/{info_sa.channels}/{info_sa.duration}",
        )
    else:
        s.check("split audio only (mp3 / 44100 / stereo, no video)", False, tail[-200:])

    tv_out = out_path("t_trim_video.mp4")
    plan = plan_trim_video(samples["mkv"], tv_out, 0.5, 1.5, "mp4", "balanced", tools, info_mkv, str(TMP_DIR / "work"))
    rc, tail, _ = run_plan(tools, plan)
    if rc == 0 and os.path.isfile(tv_out):
        info_tv = tools.probe(tv_out)
        s.check(
            "video trim plan (0.5s-1.5s -> ~1s)",
            abs((info_tv.duration or 0) - 1.0) < 0.35 and info_tv.video_codec == "h264" and info_tv.audio_codec == "aac",
            f"{info_tv.duration}/{info_tv.video_codec}/{info_tv.audio_codec}",
        )
    else:
        s.check("video trim plan (0.5s-1.5s -> ~1s)", False, tail[-200:])

    raw_frame = extract_frame_png(tools, samples["mkv"], 1.0, width=320)
    frame_ok = False
    if raw_frame:
        with Image.open(io.BytesIO(raw_frame)) as png:
            frame_ok = png.format == "PNG" and png.width <= 320
    s.check("video trim frame extraction preview", frame_ok)

    env, wave_dur = compute_waveform(tools, samples["hot"], buckets=200)
    s.check(
        "audio waveform envelope",
        len(env) == 200 and abs(wave_dur - 3.0) < 0.5 and bool(env) and max(env) > 0.95,
        f"len={len(env)} dur={wave_dur} max={max(env) if env else 0}",
    )

    trim_audio_out = out_path("t_trim_audio.wav")
    mute_regions = [(1.4, 1.8)]
    plan = plan_trim_audio(
        samples["hot"], trim_audio_out, 1.0, 2.0, mute_regions,
        AudioTrimOptions(target_format="wav"), tools, info_hot, str(TMP_DIR / "work"),
    )
    rc, tail, _ = run_plan(tools, plan)
    ok = rc == 0 and os.path.isfile(trim_audio_out)
    s.check("audio trim + mute region plan (1.0-2.0s, mute 1.4-1.8s)", ok, tail[-200:])
    if ok:
        info_ta = tools.probe(trim_audio_out)
        s.check(
            "audio trim output ~1s wav",
            abs((info_ta.duration or 0) - 1.0) < 0.35 and info_ta.audio_codec == "pcm_s16le",
            f"{info_ta.duration}/{info_ta.audio_codec}",
        )
        _rc_d, raw_d, _err_d = audio_run_capture(
            tools,
            [tools.ffmpeg_path, "-v", "error", "-i", trim_audio_out, "-ac", "1", "-ar", "8000", "-f", "f32le", "pipe:1"],
            binary=True,
        )
        arr = array.array("f")
        arr.frombytes(raw_d[: (len(raw_d) // 4) * 4])
        loud_seg = arr[400:2400]
        muted_seg = arr[3600:6000]
        loud_rms = math.sqrt(sum(v * v for v in loud_seg) / max(1, len(loud_seg)))
        muted_rms = math.sqrt(sum(v * v for v in muted_seg) / max(1, len(muted_seg)))
        s.check("muted region is silent", loud_rms > 0.05 and muted_rms < 0.002, f"loud={loud_rms:.4f} muted={muted_rms:.4f}")

    preview_wav = out_path("t_audition_preview.wav")
    make_audio_preview_wav(tools, samples["hot"], 1.0, 2.0, mute_regions, preview_wav)
    s.check("audio audition preview wav", os.path.isfile(preview_wav) and os.path.getsize(preview_wav) > 1000)

    s.check(
        "filename sanitize",
        sanitize_filename('a<b>:c?.mp4', 'x') == 'a_b__c_.mp4' and sanitize_filename('   ', 'x') == 'x',
        sanitize_filename('a<b>:c?.mp4', 'x'),
    )

    img_ops_opts = make_opts(
        target_format="jpg", image_quality=45, image_resize_mode="custom",
        image_width=320, image_height=240, image_keep_aspect=True, rotate=90, flip_h=True,
    )
    io_dest = out_path("t_img_ops.jpg")
    info_png_for_ops = tools.probe(samples["png"])
    plan = plan_convert(samples["png"], img_ops_opts, info_png_for_ops, tools, str(TMP_DIR / "work"), output_path=io_dest)
    rc, tail, _ = run_plan(tools, plan)
    if rc == 0 and os.path.isfile(io_dest):
        with Image.open(io_dest) as im:
            s.check("image options (resize 320x240 + rotate 90 + flip -> 240x320)", im.size == (240, 320), str(im.size))
    else:
        s.check("image options (resize/rotate/flip)", False, tail[-200:])

    crop_dest = out_path("t_img_crop.png")
    crop_opts = make_opts(target_format="png", crop_w=200, crop_h=100, crop_x=10, crop_y=20)
    plan = plan_convert(samples["png"], crop_opts, info_png_for_ops, tools, str(TMP_DIR / "work"), output_path=crop_dest)
    rc, tail, _ = run_plan(tools, plan)
    if rc == 0 and os.path.isfile(crop_dest):
        with Image.open(crop_dest) as im:
            s.check("image crop option (200x100)", im.size == (200, 100), str(im.size))
    else:
        s.check("image crop option (200x100)", False, tail[-200:])

    gif_params_out = out_path("t_gif_params.gif")
    plan = plan_gif(samples["mkv"], gif_params_out, 0.0, 1.0, 10, 320, True, tools, info_mkv, colors=64, dither="bayer")
    rc, tail, _ = run_plan(tools, plan)
    cmd_ok = any("max_colors=64" in a for a in plan.args) and any("dither=bayer" in a for a in plan.args)
    if rc == 0 and os.path.isfile(gif_params_out):
        with Image.open(gif_params_out) as gif_chk:
            s.check("gif palette colors + dither options", cmd_ok and gif_chk.is_animated, f"cmd={cmd_ok}")
    else:
        s.check("gif palette colors + dither options", False, tail[-200:])

    # 15b) extended formats (search/dropdown extras)
    print("-- extended format tests --")
    extra_video = {
        "m2ts": ("h264", "aac"),
        "mts": ("h264", "aac"),
        "vob": ("mpeg2video", "mp2"),
        "ogv": ("theora", "vorbis"),
        "asf": ("wmv2", "wmav2"),
        "mpeg": ("mpeg2video", "mp2"),
    }
    for key, (want_v, want_a) in extra_video.items():
        opts = make_opts(target_format=key)
        dest = out_path(f"t_extra_{key}.{key}")
        plan = plan_convert(samples["mkv"], opts, info_mkv, tools, str(TMP_DIR / "work"), output_path=dest)
        rc, tail, _ = run_plan(tools, plan)
        ok = rc == 0 and os.path.isfile(dest)
        if ok:
            info_ex = tools.probe(dest)
            s.check(
                f"extra video format {key}",
                info_ex.video_codec == want_v and (info_ex.audio_codec == want_a or not want_a)
                and abs(info_ex.duration - 3.0) < 0.6,
                f"{info_ex.video_codec}/{info_ex.audio_codec}/{info_ex.duration}",
            )
        else:
            s.check(f"extra video format {key}", False, tail[-200:])

    extra_audio = {
        "aac": ("aac", "aac"),
        "ac3": ("ac3", "ac3"),
        "eac3": ("eac3", "eac3"),
        "mp2": ("mp2", "mp2"),
        "mka": ("mka", "flac"),
        "alac": ("m4a", "alac"),
        "wv": ("wv", "wavpack"),
        "caf": ("caf", "pcm_s16le"),
    }
    info_wav_local = tools.probe(samples["wav"])
    for key, (ext, want_codec) in extra_audio.items():
        opts = make_opts(target_format=key)
        dest = out_path(f"t_extra_{key}.{ext}")
        plan = plan_convert(samples["wav"], opts, info_wav_local, tools, str(TMP_DIR / "work"), output_path=dest)
        rc, tail, _ = run_plan(tools, plan)
        ok = rc == 0 and os.path.isfile(dest)
        if ok:
            info_ex = tools.probe(dest)
            s.check(
                f"extra audio format {key}",
                info_ex.audio_codec == want_codec and abs(info_ex.duration - 3.0) < 0.5,
                f"{info_ex.audio_codec}/{info_ex.duration}",
            )
        else:
            s.check(f"extra audio format {key}", False, tail[-200:])

    # HQ lossless audio options (bit depth + advanced resampling) through convert plan
    hq_flac_opts = make_opts(
        target_format="flac", sample_rate="96000", audio_bit_depth=24,
        resample_filter_size=64, resample_phase_shift=10, resample_cutoff=0.95, resample_dither="triangular_hp",
    )
    hq_flac_out = out_path("t_hq_96kHz_24bit.flac")
    plan = plan_convert(samples["wav"], hq_flac_opts, info_wav_local, tools, str(TMP_DIR / "work"), output_path=hq_flac_out)
    rc, tail, _ = run_plan(tools, plan)
    if rc == 0 and os.path.isfile(hq_flac_out):
        hq_info = tools.probe(hq_flac_out)
        hq_stream = find_audio_stream(hq_info) or {}
        s.check(
            "HQ lossless audio options: FLAC 96k/24bit",
            hq_info.audio_codec == "flac" and int(hq_stream.get("sample_rate") or 0) == 96000
            and stream_bit_depth(hq_stream) == 24 and abs((hq_info.duration or 0) - 3.0) < 0.5,
            f"{hq_info.audio_codec}/{hq_stream.get('sample_rate')}/bits={stream_bit_depth(hq_stream)}",
        )
        s.check(
            "HQ resample filter present in command",
            any("aresample=96000:filter_size=64:phase_shift=10:cutoff=0.95" in a for a in plan.args),
            str([a for a in plan.args if "aresample" in a]),
        )
    else:
        s.check("HQ lossless audio options: FLAC 96k/24bit", False, tail[-200:])

    hq_wav_opts = make_opts(target_format="wav", sample_rate="44100", audio_bit_depth=24, resample_dither="none")
    hq_wav_out = out_path("t_hq_24bit.wav")
    plan = plan_convert(samples["wav"], hq_wav_opts, info_wav_local, tools, str(TMP_DIR / "work"), output_path=hq_wav_out)
    rc, tail, _ = run_plan(tools, plan)
    if rc == 0 and os.path.isfile(hq_wav_out):
        hq_info = tools.probe(hq_wav_out)
        hq_stream = find_audio_stream(hq_info) or {}
        s.check(
            "HQ lossless audio options: WAV 44.1k/24bit (pcm_s24le)",
            hq_info.audio_codec == "pcm_s24le" and int(hq_stream.get("sample_rate") or 0) == 44100
            and stream_bit_depth(hq_stream) == 24,
            f"{hq_info.audio_codec}/{hq_stream.get('sample_rate')}/bits={stream_bit_depth(hq_stream)}",
        )
    else:
        s.check("HQ lossless audio options: WAV 44.1k/24bit (pcm_s24le)", False, tail[-200:])

    hq_mkv_opts = make_opts(target_format="mkv", a_codec="flac", sample_rate="48000", audio_bit_depth=24)
    hq_mkv_out = out_path("t_hq_video_flac24.mkv")
    plan = plan_convert(samples["mkv"], hq_mkv_opts, info_mkv, tools, str(TMP_DIR / "work"), output_path=hq_mkv_out)
    rc, tail, _ = run_plan(tools, plan)
    if rc == 0 and os.path.isfile(hq_mkv_out):
        hq_info = tools.probe(hq_mkv_out)
        hq_stream = find_audio_stream(hq_info) or {}
        s.check(
            "HQ lossless audio in video container: MKV + FLAC 48k/24bit",
            hq_info.video_codec == "h264" and hq_info.audio_codec == "flac"
            and int(hq_stream.get("sample_rate") or 0) == 48000 and stream_bit_depth(hq_stream) == 24,
            f"{hq_info.video_codec}/{hq_info.audio_codec}/{hq_stream.get('sample_rate')}/bits={stream_bit_depth(hq_stream)}",
        )
    else:
        s.check("HQ lossless audio in video container: MKV + FLAC 48k/24bit", False, tail[-200:])

    info_png_local = tools.probe(samples["png"])
    for key, ext in (
        ("img_gif", "gif"), ("tga", "tga"), ("ppm", "ppm"), ("pgm", "pgm"), ("pbm", "pbm"),
        ("pcx", "pcx"), ("icns", "icns"), ("dds", "dds"),
    ):
        opts = make_opts(target_format=key)
        dest = out_path(f"t_extra_img_{key}.{ext}")
        plan = plan_convert(samples["png"], opts, info_png_local, tools, str(TMP_DIR / "work"), output_path=dest)
        rc, tail, _ = run_plan(tools, plan)
        ok = rc == 0 and os.path.isfile(dest)
        detail = tail[-200:]
        if ok and key != "icns":
            try:
                with Image.open(dest) as im:
                    ok = im.size == (640, 480)
                    detail = f"size={im.size} fmt={im.format}"
            except Exception as exc:  # noqa: BLE001
                ok = False
                detail = str(exc)
        elif ok:
            detail = f"size={os.path.getsize(dest)}"
        s.check(f"extra image format {key}", ok, detail)
    pdf_dest = out_path("t_extra_img_pdf.pdf")
    plan = plan_convert(samples["png"], make_opts(target_format="pdf"), info_png_local, tools, str(TMP_DIR / "work"), output_path=pdf_dest)
    rc, tail, _ = run_plan(tools, plan)
    s.check("extra image format pdf", rc == 0 and os.path.isfile(pdf_dest) and os.path.getsize(pdf_dest) > 500, tail[-200:])

    # 15c) mux duration follows the picture length
    info_mkv_short = tools.probe(samples["mkv2"])  # 2 s video with audio
    plan = plan_mux(samples["mkv2"], samples["wav"], out_path("t_mux_long_audio.mp4"), "mp4", "aac", 192, tools, info_mkv_short, info_wav_local, str(TMP_DIR / "work"))
    rc, tail, _ = run_plan(tools, plan)
    ok = rc == 0 and os.path.isfile(out_path("t_mux_long_audio.mp4"))
    if ok:
        info_long = tools.probe(out_path("t_mux_long_audio.mp4"))
        audio_streams = [st for st in (info_long.raw.get("streams") or []) if st.get("codec_type") == "audio"]
        audio_dur = float(audio_streams[0].get("duration") or 0) if audio_streams else 0.0
        s.check("mux: 4s audio + 2s video -> 2s output (trimmed, no black tail)",
                abs((info_long.duration or 0) - 2.0) < 0.4 and audio_dur <= 2.35,
                f"container={info_long.duration} audio={audio_dur}")
    else:
        s.check("mux: audio longer than video is trimmed", False, tail[-200:])

    info_wav_short = tools.probe(samples["wav2"])  # 2 s audio
    plan = plan_mux(samples["mkv"], samples["wav2"], out_path("t_mux_short_audio.mp4"), "mp4", "aac", 192, tools, info_mkv, info_wav_short, str(TMP_DIR / "work"))
    rc, tail, _ = run_plan(tools, plan)
    ok = rc == 0 and os.path.isfile(out_path("t_mux_short_audio.mp4"))
    if ok:
        info_short = tools.probe(out_path("t_mux_short_audio.mp4"))
        audio_streams = [st for st in (info_short.raw.get("streams") or []) if st.get("codec_type") == "audio"]
        audio_dur = float(audio_streams[0].get("duration") or 0) if audio_streams else 0.0
        s.check("mux: 2s audio + 3s video -> 3s output (picture kept full)",
                abs((info_short.duration or 0) - 3.0) < 0.4 and abs(audio_dur - 2.0) < 0.4,
                f"container={info_short.duration} audio={audio_dur}")
    else:
        s.check("mux: audio shorter than video keeps picture length", False, tail[-200:])

    # 15d) merge/mux support expanded formats (auto copy or re-encode with target defaults)
    info_mkv2_local = tools.probe(samples["mkv2"])
    info_wav_short_local = tools.probe(samples["wav2"])
    plan = plan_mux(
        samples["mkv2"], samples["wav2"], out_path("t_mux_ext.ts"), "ts", "aac", 192,
        tools, info_mkv2_local, info_wav_short_local, str(TMP_DIR / "work"),
    )
    rc, tail, _ = run_plan(tools, plan)
    if rc == 0 and os.path.isfile(out_path("t_mux_ext.ts")):
        info_ext = tools.probe(out_path("t_mux_ext.ts"))
        s.check(
            "mux to TS keeps h264/aac copy",
            info_ext.video_codec == "h264" and info_ext.audio_codec == "aac" and abs((info_ext.duration or 0) - 2.0) < 0.5,
            f"{info_ext.video_codec}/{info_ext.audio_codec}/{info_ext.duration}",
        )
    else:
        s.check("mux to TS keeps h264/aac copy", False, tail[-200:])

    plan = plan_mux(
        samples["mkv2"], samples["wav2"], out_path("t_mux_ext.webm"), "webm", "auto", 192,
        tools, info_mkv2_local, info_wav_short_local, str(TMP_DIR / "work"),
    )
    rc, tail, _ = run_plan(tools, plan)
    if rc == 0 and os.path.isfile(out_path("t_mux_ext.webm")):
        info_ext = tools.probe(out_path("t_mux_ext.webm"))
        s.check(
            "mux to WEBM auto re-encodes picture (VP9) + Opus audio",
            info_ext.video_codec == "vp9" and info_ext.audio_codec == "opus" and abs((info_ext.duration or 0) - 2.0) < 0.5,
            f"{info_ext.video_codec}/{info_ext.audio_codec}/{info_ext.duration}",
        )
    else:
        s.check("mux to WEBM auto re-encodes picture (VP9) + Opus audio", False, tail[-200:])

    plan = plan_merge_video(
        [samples["mkv2"], samples["mkv2"]], out_path("t_merge_ext.ogv"), True, tools,
        [info_mkv2_local, info_mkv2_local], str(TMP_DIR / "work"), target_format="ogv",
    )
    rc, tail, _ = run_plan(tools, plan)
    if rc == 0 and os.path.isfile(out_path("t_merge_ext.ogv")):
        info_ext = tools.probe(out_path("t_merge_ext.ogv"))
        s.check(
            "video merge re-encode to OGV uses Theora/Vorbis defaults",
            info_ext.video_codec == "theora" and info_ext.audio_codec == "vorbis" and abs((info_ext.duration or 0) - 4.0) < 0.8,
            f"{info_ext.video_codec}/{info_ext.audio_codec}/{info_ext.duration}",
        )
    else:
        s.check("video merge re-encode to OGV uses Theora/Vorbis defaults", False, tail[-200:])

    rejected = False
    try:
        plan_merge_video(
            [samples["mkv2"], samples["mkv2"]], out_path("t_merge_bad.webm"), False, tools,
            [info_mkv2_local, info_mkv2_local], str(TMP_DIR / "work"), target_format="webm",
        )
    except ValueError:
        rejected = True
    s.check("video merge copy rejects incompatible target container (WEBM)", rejected)

    plan = plan_merge_audio(
        [samples["wav"], samples["wav2"]], out_path("t_merge_audio_ext.flac"), "flac",
        ConvertOptions(), tools, [info_wav_local, info_wav_short_local],
    )
    rc, tail, _ = run_plan(tools, plan)
    if rc == 0 and os.path.isfile(out_path("t_merge_audio_ext.flac")):
        info_ext = tools.probe(out_path("t_merge_audio_ext.flac"))
        s.check(
            "audio merge to FLAC",
            info_ext.audio_codec == "flac" and abs((info_ext.duration or 0) - 5.0) < 0.6,
            f"{info_ext.audio_codec}/{info_ext.duration}",
        )
    else:
        s.check("audio merge to FLAC", False, tail[-200:])

    # 16) validation errors
    def expect_value_error(fn) -> bool:
        try:
            fn()
            return False
        except ValueError:
            return True

    opts_bad = make_opts(target_format="mp4")
    s.check("reject image -> video", expect_value_error(
        lambda: plan_convert(samples["png"], opts_bad, info_png, tools, str(TMP_DIR / "work"))))
    opts_bad = make_opts(target_format="png")
    s.check("reject video -> image", expect_value_error(
        lambda: plan_convert(samples["mkv"], opts_bad, info_mkv, tools, str(TMP_DIR / "work"))))
    info_mp3_local = tools.probe(samples["mp3"])
    opts_bad = make_opts(target_format="mp4")
    s.check("reject audio -> video", expect_value_error(
        lambda: plan_convert(samples["mp3"], opts_bad, info_mp3_local, tools, str(TMP_DIR / "work"))))

    # 17) collision policies
    existing_dir = OUT_DIR / "collision"
    existing_dir.mkdir(exist_ok=True)
    (existing_dir / "x.mp4").write_bytes(b"old")
    src = str(existing_dir / "x.mkv")
    opt_rename = ConvertOptions(custom_output_dir=str(existing_dir), output_dir_mode="custom", collision_policy="rename")
    final, actual, skip_flag = resolve_output_path(src, opt_rename, "mp4")
    s.check("collision rename", final.endswith("x (1).mp4") and not skip_flag, final)
    opt_skip = opt_rename.merged_with({"collision_policy": "skip"})
    final, actual, skip_flag = resolve_output_path(src, opt_skip, "mp4")
    s.check("collision skip", skip_flag, str(skip_flag))
    opt_over = opt_rename.merged_with({"collision_policy": "overwrite"})
    final, actual, skip_flag = resolve_output_path(src, opt_over, "mp4")
    s.check("collision overwrite uses temp name", final.endswith("x.mp4") and "__tmp__" in actual and not skip_flag, actual)

    # 18) presets & settings
    preset = preset_options(find_built_in("视频 · 通用 MP4"))
    s.check("built-in preset values", preset.target_format == "mp4" and preset.resolution_mode == "1080p" and preset.crf == 23)
    store_dir = str(TMP_DIR / "store")
    pstore = PresetStore(store_dir)
    pstore.save_user_preset("我的预设", make_opts(target_format="mkv", crf=20))
    pstore2 = PresetStore(store_dir)
    loaded = pstore2.get("我的预设")
    s.check("user preset persisted", loaded is not None and loaded.get("target_format") == "mkv" and loaded.get("crf") == 20)
    s.check("user preset delete", pstore2.delete_user_preset("我的预设") and PresetStore(store_dir).get("我的预设") is None)
    pstore.save_user_preset("导出测试", make_opts(target_format="ogg"))
    export_path = str(TMP_DIR / "presets_export.json")
    exported = pstore.export_to_file(export_path)
    pstore_import = PresetStore(str(TMP_DIR / "store_import"))
    imported = pstore_import.import_from_file(export_path)
    imported_opts = pstore_import.get("导出测试")
    s.check(
        "preset export/import JSON",
        exported >= 1 and imported >= 1 and imported_opts is not None and imported_opts.get("target_format") == "ogg",
        f"exported={exported} imported={imported}",
    )
    sstore = SettingsStore(store_dir)
    sstore.set("theme", "light")
    sstore.set("concurrency", 2)
    sstore2 = SettingsStore(store_dir)
    s.check("settings persisted", sstore2.get("theme") == "light" and sstore2.get("concurrency") == 2)

    # 19) cancel mid-run
    info_slow = tools.probe(samples["slow"])
    opts = make_opts(target_format="mp4", resolution_mode="1080p", quality_mode="crf", crf=14, encoder_speed="veryslow")
    cancel_event = threading.Event()
    plan = plan_convert(samples["slow"], opts, info_slow, tools, str(TMP_DIR / "work_cancel"), output_path=out_path("t_cancel.mp4"))
    result: dict[str, object] = {}

    def runner() -> None:
        t0 = time.time()
        rc, tail, canceled = tools.run_with_progress(plan.args, plan.duration, lambda *a: None, cancel_event)
        result.update(rc=rc, tail=tail, canceled=canceled, elapsed=time.time() - t0)

    th = threading.Thread(target=runner)
    th.start()
    time.sleep(1.0)
    cancel_event.set()
    th.join(timeout=15)
    if th.is_alive():
        s.check("cancel mid-run", False, "worker did not stop within 15s")
    else:
        canceled = bool(result.get("canceled"))
        if canceled and os.path.isfile(plan.actual_output_path):
            os.remove(plan.actual_output_path)
        s.check("cancel mid-run stops quickly", canceled and float(result.get("elapsed", 99)) < 12.0,
                f"canceled={result.get('canceled')} elapsed={result.get('elapsed')}")

    print(f"\nResult: {s.passed} passed, {len(s.failed)} failed")
    if s.failed:
        print("Failed:", ", ".join(s.failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
