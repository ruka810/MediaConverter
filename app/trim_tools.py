"""Helpers for video trimming preview and audio waveform trimming / muting."""

from __future__ import annotations

import array
import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Optional

from audio_tools import AudioToolCancelled, AudioToolError
from command_builder import CommandPlan, plan_convert
from formats import ALL_FORMATS
from models import ConvertOptions, MediaInfo

_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

_INVALID_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def sanitize_filename(name: str, default: str = "output") -> str:
    """Remove characters that are invalid in Windows file names."""
    cleaned = _INVALID_NAME_CHARS.sub("_", (name or "").strip()).strip(" .")
    if not cleaned:
        cleaned = default
    if cleaned.split(".")[0].upper() in _RESERVED_NAMES:
        cleaned = "_" + cleaned
    return cleaned[:150]


def _run_capture(
    tools,
    args: list[str],
    timeout: float = 120.0,
    cancel_event: Optional[threading.Event] = None,
) -> tuple[int, bytes, str]:
    if not tools or not getattr(tools, "is_ready", False):
        raise AudioToolError("未找到 FFmpeg，请先在「设置」页配置 ffmpeg.exe 路径。")
    proc = subprocess.Popen(
        args,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=_CREATE_NO_WINDOW,
    )
    out_chunks: list[bytes] = []
    err_chunks: list[bytes] = []

    def reader(stream, holder: list[bytes]) -> None:
        try:
            if stream is not None:
                holder.append(stream.read() or b"")
        except Exception:
            pass

    t_out = threading.Thread(target=reader, args=(proc.stdout, out_chunks), daemon=True)
    t_err = threading.Thread(target=reader, args=(proc.stderr, err_chunks), daemon=True)
    t_out.start()
    t_err.start()
    deadline = time.time() + timeout
    timed_out = False
    while proc.poll() is None:
        if cancel_event is not None and cancel_event.is_set():
            try:
                proc.kill()
            except OSError:
                pass
            break
        if time.time() > deadline:
            timed_out = True
            try:
                proc.kill()
            except OSError:
                pass
            break
        time.sleep(0.05)
    proc.wait()
    t_out.join(timeout=3.0)
    t_err.join(timeout=3.0)
    if cancel_event is not None and cancel_event.is_set():
        raise AudioToolCancelled()
    if timed_out:
        raise AudioToolError("FFmpeg 执行超时。")
    raw_out = out_chunks[0] if out_chunks else b""
    raw_err = err_chunks[0] if err_chunks else b""
    return proc.returncode, raw_out, raw_err.decode("utf-8", errors="replace")


def extract_frame_png(tools, path: str, time_s: float, width: int = 480) -> Optional[bytes]:
    """Extract a single frame at time_s as PNG bytes for preview."""
    if not tools or not getattr(tools, "is_ready", False):
        return None
    args = [
        tools.ffmpeg_path, "-v", "error", "-nostdin",
        "-ss", f"{max(0.0, float(time_s)):.3f}",
        "-i", path,
        "-frames:v", "1",
        "-vf", f"scale='min({int(width)},iw)':-2",
        "-f", "image2pipe", "-vcodec", "png", "-",
    ]
    try:
        rc, raw, _ = _run_capture(tools, args, timeout=20.0)
    except Exception:
        return None
    if rc == 0 and raw:
        return raw
    return None


def find_ffplay(tools) -> str:
    """Locate ffplay.exe next to ffmpeg or on PATH (used for video preview playback)."""
    if tools is None:
        return ""
    candidates: list[str] = []
    ffmpeg_path = getattr(tools, "ffmpeg_path", "")
    if ffmpeg_path:
        candidates.append(os.path.join(os.path.dirname(ffmpeg_path), "ffplay.exe"))
    candidates.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "ffmpeg", "bin", "ffplay.exe"))
    which = shutil.which("ffplay")
    if which:
        candidates.append(which)
    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            return os.path.abspath(candidate)
    return ""


def compute_waveform(
    tools,
    path: str,
    buckets: int = 800,
    cancel_event: Optional[threading.Event] = None,
    duration_hint: float = 0.0,
) -> tuple[list[float], float]:
    """Decode audio to low-rate mono PCM and build a normalized peak envelope."""
    args = [
        tools.ffmpeg_path, "-v", "error", "-nostdin",
        "-i", path, "-map", "0:a:0",
        "-ac", "1", "-ar", "2000", "-c:a", "pcm_f32le", "-f", "f32le", "pipe:1",
    ]
    rc, raw, err = _run_capture(tools, args, timeout=300.0, cancel_event=cancel_event)
    if rc != 0:
        lines = [line.strip() for line in err.strip().splitlines() if line.strip()]
        raise AudioToolError(lines[-1] if lines else "无法解码音频波形。")
    count = len(raw) // 4
    if count <= 0:
        return [], max(0.0, duration_hint)
    samples = array.array("f")
    samples.frombytes(raw[: count * 4])
    buckets = max(64, min(int(buckets), count))
    envelope: list[float] = []
    peak = 0.0
    chunk = count / buckets
    for i in range(buckets):
        start = int(i * chunk)
        end = max(start + 1, int((i + 1) * chunk))
        local = 0.0
        for value in samples[start:end]:
            av = abs(value)
            if av > local:
                local = av
        envelope.append(local)
        if local > peak:
            peak = local
    if peak > 1e-6:
        envelope = [min(1.0, v / peak) for v in envelope]
    else:
        envelope = [0.0 for _ in envelope]
    duration = duration_hint if duration_hint and duration_hint > 0 else count / 2000.0
    return envelope, duration


def mute_filter_expr(mute_regions: list[tuple[float, float]], keep_start: float, keep_end: float) -> str:
    """Build a volume=0 enable expression for regions muted relative to the kept start."""
    intervals: list[tuple[float, float]] = []
    for m_start, m_end in mute_regions or []:
        a = max(float(m_start), float(keep_start))
        b = min(float(m_end), float(keep_end))
        if b - a > 1e-3:
            intervals.append((a - keep_start, b - keep_start))
    if not intervals:
        return ""
    intervals.sort()
    merged: list[tuple[float, float]] = []
    for a, b in intervals:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    condition = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in merged)
    return f"volume=volume=0:enable='{condition}'"


@dataclass
class AudioTrimOptions:
    target_format: str = "mp3"
    audio_bitrate_kbps: int = 192
    sample_rate: str = "original"
    channels: str = "original"
    bit_depth: int = 16
    resample_filter_size: int = 128
    resample_phase_shift: int = 12
    resample_cutoff: float = 0.97
    resample_dither: str = "triangular"


def plan_trim_video(
    input_path: str,
    output_path: str,
    start_s: float,
    end_s: float,
    target_format: str,
    quality: str,
    tools,
    info: MediaInfo,
    temp_dir: str,
) -> CommandPlan:
    fmt = ALL_FORMATS.get(target_format)
    if fmt is None or fmt.kind != "video" or fmt.key == "gif":
        raise ValueError("请选择有效的视频输出格式")
    if end_s <= start_s:
        raise ValueError("结束时间必须大于起始时间。")
    duration = float(info.duration or 0.0)
    if duration > 0 and start_s >= duration:
        raise ValueError("起始时间超出视频时长。")
    eff_end = min(end_s, duration) if duration > 0 else end_s
    if eff_end - start_s < 0.05:
        raise ValueError("裁剪后的片段太短（至少约 0.05 秒）。")
    crf_map = {"high": 18, "balanced": 23, "small": 28}
    options = ConvertOptions(
        target_format=target_format,
        trim_start_s=max(0.0, start_s),
        trim_end_s=eff_end,
        quality_mode="crf",
        crf=crf_map.get(quality, 23),
        encoder_speed="medium",
    )
    return plan_convert(input_path, options, info, tools, temp_dir, output_path=output_path)


def plan_trim_audio(
    input_path: str,
    output_path: str,
    start_s: float,
    end_s: float,
    mute_regions: list[tuple[float, float]],
    opts: AudioTrimOptions,
    tools,
    info: MediaInfo,
    temp_dir: str,
) -> CommandPlan:
    fmt = ALL_FORMATS.get(opts.target_format)
    if fmt is None or fmt.kind != "audio":
        raise ValueError("请选择有效的音频输出格式")
    if end_s <= start_s:
        raise ValueError("结束时间必须大于起始时间。")
    duration = float(info.duration or 0.0)
    if duration > 0 and start_s >= duration:
        raise ValueError("起始时间超出音频时长。")
    eff_end = min(end_s, duration) if duration > 0 else end_s
    if eff_end - start_s < 0.05:
        raise ValueError("裁剪后的片段太短（至少约 0.05 秒）。")
    conv = ConvertOptions(
        target_format=opts.target_format,
        trim_start_s=max(0.0, start_s),
        trim_end_s=eff_end,
        audio_bitrate_kbps=int(opts.audio_bitrate_kbps or 192),
        sample_rate=str(opts.sample_rate or "original"),
        channels=str(opts.channels or "original"),
        audio_bit_depth=24 if int(opts.bit_depth or 16) == 24 else 16,
        resample_filter_size=int(opts.resample_filter_size or 128),
        resample_phase_shift=int(opts.resample_phase_shift or 12),
        resample_cutoff=float(opts.resample_cutoff or 0.97),
        resample_dither=str(opts.resample_dither or "triangular"),
    )
    plan = plan_convert(input_path, conv, info, tools, temp_dir, output_path=output_path)
    expr = mute_filter_expr(mute_regions, max(0.0, start_s), eff_end)
    if expr and plan.args:
        if "-af" in plan.args:
            idx = plan.args.index("-af")
            plan.args[idx + 1] = expr + "," + plan.args[idx + 1]
        else:
            plan.args[-1:-1] = ["-af", expr]
    return plan


def start_audio_playback(tools, ffplay_path: str, input_path: str, start_s: float, end_s: float, mute_regions):
    """Stream trimmed (+muted) audio live into ffplay -nodisp for immediate audition.

    Returns (ffmpeg_proc, ffplay_proc) or None when ffplay is unavailable / launch fails.
    """
    if not ffplay_path or not tools or not getattr(tools, "is_ready", False):
        return None
    duration = max(0.05, float(end_s) - float(start_s))
    ff_args = [
        tools.ffmpeg_path, "-v", "error", "-nostdin",
        "-ss", f"{max(0.0, float(start_s)):.3f}",
        "-t", f"{duration:.3f}",
        "-i", input_path, "-vn", "-map", "0:a:0",
    ]
    expr = mute_filter_expr(mute_regions or [], max(0.0, float(start_s)), float(end_s))
    if expr:
        ff_args += ["-af", expr]
    ff_args += ["-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", "-f", "wav", "pipe:1"]
    ff_proc = None
    try:
        ff_proc = subprocess.Popen(
            ff_args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=_CREATE_NO_WINDOW,
        )
        play_proc = subprocess.Popen(
            [ffplay_path, "-nodisp", "-autoexit", "-loglevel", "quiet", "-"],
            stdin=ff_proc.stdout, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=_CREATE_NO_WINDOW,
        )
        if ff_proc.stdout is not None:
            ff_proc.stdout.close()
        return ff_proc, play_proc
    except OSError:
        if ff_proc is not None:
            try:
                ff_proc.kill()
            except OSError:
                pass
        return None


def stop_audio_playback(procs) -> None:
    if not procs:
        return
    for proc in procs:
        try:
            if proc is not None and proc.poll() is None:
                proc.terminate()
        except OSError:
            pass


def make_audio_preview_wav(
    tools,
    input_path: str,
    start_s: float,
    end_s: float,
    mute_regions: list[tuple[float, float]],
    output_wav: str,
) -> None:
    """Render the trimmed + muted result to a small WAV file for audition."""
    if end_s <= start_s:
        raise AudioToolError("结束时间必须大于起始时间。")
    os.makedirs(os.path.dirname(output_wav) or ".", exist_ok=True)
    args = [
        tools.ffmpeg_path, "-y", "-hide_banner", "-nostdin", "-loglevel", "error",
        "-ss", f"{max(0.0, start_s):.3f}",
        "-t", f"{max(0.05, end_s - start_s):.3f}",
        "-i", input_path, "-vn",
    ]
    expr = mute_filter_expr(mute_regions, max(0.0, start_s), end_s)
    if expr:
        args += ["-af", expr]
    args += ["-c:a", "pcm_s16le", "-ar", "44100", "-ac", "2", output_wav]
    rc, out, err = tools.run_capture(args, timeout=120.0)
    if rc != 0:
        lines = [line.strip() for line in (err or "").splitlines() if line.strip()]
        raise AudioToolError(lines[-1] if lines else "生成试听音频失败。")
