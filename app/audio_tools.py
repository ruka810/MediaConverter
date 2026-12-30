"""High-precision audio export, peak analysis, waveform sync and video soundtrack replacement.

Pure logic (no Qt) so it can be exercised by the headless smoke tests.
"""

from __future__ import annotations

import array
import math
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from models import MediaInfo

_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


class AudioToolError(Exception):
    pass


class AudioToolCancelled(Exception):
    pass


AUDIO_PRESETS: list[tuple[str, Optional[int], Optional[int], str]] = [
    ("CD", 44100, 16, "标准 CD 音频规格，适合导出 16 位音频。"),
    ("CD+", 44100, 24, "沿用 CD 的采样率，位深设为 24 bit。"),
    ("视频无损", 48000, 24, "常见视频音频规格，也符合 B 站公布的 Hi-Res 音轨门槛。"),
    ("Hi-Res 96", 96000, 24, "推荐用于 B 站 Hi-Res 投稿。"),
    ("Hi-Res 192", 192000, 24, "适合确实需要 192 kHz 文件的用途，文件通常更大。"),
    ("自定义", None, None, "选择目标采样率和位深，建议按播放或投稿平台的要求设置。"),
]
AUDIO_PRESET_NAMES: list[str] = [p[0] for p in AUDIO_PRESETS]

DITHERS: dict[str, str] = {
    "三角抖动（推荐）": "triangular",
    "高通三角抖动": "triangular_hp",
    "关闭抖动": "none",
}
DITHER_KEYS: list[str] = list(DITHERS.keys())
DITHER_DEFAULT: str = DITHER_KEYS[0]
RESAMPLE_DEFAULTS: tuple[int, int, float, str] = (128, 12, 0.97, DITHER_DEFAULT)

EXPORT_MODES = (("直接导出音频", "audio"), ("替换视频音轨", "replace"))
GAIN_MODES = (("保持音量", "keep"), ("应用建议增益", "recommended"), ("手动输入增益", "manual"))
TAIL_MODES = (("保留完整音轨", "keep"), ("裁到画面结束", "trim"))
AUDIO_CODECS = ("FLAC", "WAV")


@dataclass(frozen=True)
class ResampleSettings:
    rate: int
    bits: int
    filter_size: int = 128
    phase_shift: int = 12
    cutoff: float = 0.97
    dither: str = "triangular"

    @property
    def sample_format(self) -> str:
        return "s16" if self.bits == 16 else "s32"

    def filter(self, *, analysis: bool = False) -> str:
        base = (
            f"aresample={self.rate}:filter_size={self.filter_size}:"
            f"phase_shift={self.phase_shift}:cutoff={self.cutoff:g}"
        )
        if analysis:
            return base + ":osf=dbl"
        return (
            base
            + f":osf={self.sample_format}:output_sample_bits={self.bits}:"
            + f"dither_method={self.dither}"
        )

    def encoder_args(self, codec: str) -> list[str]:
        if codec == "wav":
            return ["-c:a", f"pcm_s{self.bits}le", "-sample_fmt", self.sample_format]
        if codec == "alac":
            return ["-c:a", "alac", "-sample_fmt", "s32p", "-bits_per_raw_sample", str(self.bits)]
        if codec == "wavpack":
            return [
                "-c:a", "wavpack", "-sample_fmt", "s16p" if self.bits == 16 else "s32p",
                "-bits_per_raw_sample", str(self.bits),
            ]
        return [
            "-c:a", "flac",
            "-sample_fmt", self.sample_format,
            "-bits_per_raw_sample", str(self.bits),
            "-compression_level", "8",
        ]

    @property
    def label(self) -> str:
        return f"{self.rate / 1000:g}kHz_{self.bits}bit"


def validate_settings(
    rate: int,
    bits: int,
    filter_size: int,
    phase_shift: int,
    cutoff: float,
    dither_label: str,
) -> ResampleSettings:
    if not 8000 <= int(rate) <= 192000:
        raise AudioToolError("采样率请输入 8,000–192,000 之间的整数。")
    if int(bits) not in (16, 24):
        raise AudioToolError("位深选择 16 或 24 bit。")
    if not 4 <= int(filter_size) <= 512:
        raise AudioToolError("filter_size 范围 4–512。")
    if not 0 <= int(phase_shift) <= 16:
        raise AudioToolError("phase_shift 范围 0–16。")
    if not (0 < float(cutoff) <= 1):
        raise AudioToolError("cutoff 大于 0 且不超过 1。")
    if dither_label not in DITHERS:
        raise AudioToolError("请选择有效的抖动方式。")
    return ResampleSettings(int(rate), int(bits), int(filter_size), int(phase_shift), float(cutoff), DITHERS[dither_label])


@dataclass(frozen=True)
class Peak:
    sample: float
    true: float
    loudness: Optional[float] = None

    @property
    def recommended_gain(self) -> float:
        return -math.ceil(max(0.0, self.sample + 1, self.true + 1) * 2 - 1e-9) / 2.0


@dataclass(frozen=True)
class SyncResult:
    offset_ms: Optional[int]
    note: str


@dataclass
class AudioExportRequest:
    source_info: MediaInfo
    settings: ResampleSettings
    gain_db: float
    audio_codec: str = "flac"          # standalone audio codec: "flac" / "wav"
    audio_output_path: Optional[str] = None
    video_info: Optional[MediaInfo] = None
    video_output_path: Optional[str] = None
    offset_ms: int = 0
    trim: bool = False
    replace_audio_codec: str = "flac"  # "flac" for MKV container, "alac" for MP4 container


# ---------------------------------------------------------------------- probe helpers


def _safe_float(value: Any) -> Optional[float]:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    if result != result:  # NaN
        return None
    return result


def stream_duration(stream: Optional[dict], container: Optional[dict]) -> Optional[float]:
    if stream:
        value = _safe_float(stream.get("duration"))
        if value is not None:
            return value
        tag = (stream.get("tags") or {}).get("DURATION")
        if tag:
            try:
                hours, minutes, seconds = (float(part) for part in str(tag).split(":"))
                return hours * 3600 + minutes * 60 + seconds
            except (ValueError, TypeError):
                pass
    if container:
        value = _safe_float(container.get("duration"))
        if value is not None:
            return value
    return None


def find_audio_stream(info: Optional[MediaInfo]) -> Optional[dict]:
    if info is None:
        return None
    streams = (info.raw or {}).get("streams") or []
    for stream in streams:
        if isinstance(stream, dict) and stream.get("codec_type") == "audio":
            return stream
    return None


def find_video_stream(info: Optional[MediaInfo]) -> Optional[dict]:
    if info is None:
        return None
    streams = (info.raw or {}).get("streams") or []
    skip_flags = ("attached_pic", "timed_thumbnails", "still_image")
    for stream in streams:
        if not isinstance(stream, dict) or stream.get("codec_type") != "video":
            continue
        disposition = stream.get("disposition") or {}
        if any(disposition.get(flag) for flag in skip_flags):
            continue
        return stream
    return None


def subtitle_streams(info: Optional[MediaInfo]) -> list[dict]:
    if info is None:
        return []
    streams = (info.raw or {}).get("streams") or []
    return [
        s for s in streams
        if isinstance(s, dict) and s.get("codec_type") == "subtitle"
    ]


def stream_bit_depth(stream: Optional[dict]) -> int:
    if not stream:
        return 0
    for key in ("bits_per_raw_sample", "bits_per_sample"):
        value = stream.get(key)
        if str(value).isdigit() and int(value):
            return int(value)
    return 0


def stream_channels(stream: Optional[dict]) -> int:
    if not stream:
        return 0
    try:
        return int(stream.get("channels") or 0)
    except (TypeError, ValueError):
        return 0


def stream_start_time(stream: Optional[dict]) -> float:
    value = _safe_float((stream or {}).get("start_time"))
    return value if value is not None else 0.0


def audio_duration(info: MediaInfo) -> Optional[float]:
    stream = find_audio_stream(info)
    if stream is None:
        return None
    return stream_duration(stream, (info.raw or {}).get("format") or {})


def video_duration(info: MediaInfo) -> Optional[float]:
    stream = find_video_stream(info)
    if stream is None:
        return None
    return stream_duration(stream, (info.raw or {}).get("format") or {})


def rate_label(rate: int) -> str:
    return f"{rate / 1000:g} kHz"


def clock(seconds: Optional[float]) -> str:
    if seconds is None:
        return "时长未知"
    minutes, remainder = divmod(max(0.0, seconds), 60.0)
    return f"{int(minutes):02d}:{remainder:06.3f}"


def audio_stream_description(info: MediaInfo) -> str:
    stream = find_audio_stream(info) or {}
    try:
        rate = int(stream.get("sample_rate") or 0)
    except (TypeError, ValueError):
        rate = 0
    depth = stream_bit_depth(stream)
    bits = f"{depth} bit" if depth else "位深未标注"
    if str(stream.get("codec_name", "")).startswith("pcm_f"):
        bits += " 浮点"
    channels = stream_channels(stream)
    return f"{rate_label(rate) if rate else '采样率未知'}  /  {bits}  /  {channels} 声道  /  {clock(audio_duration(info))}"


# ---------------------------------------------------------------------- subprocess helper


def _run_capture(
    tools,
    args: list[str],
    cancel_event: Optional[threading.Event] = None,
    *,
    timeout: float = 1800.0,
    binary: bool = False,
) -> tuple[int, Any, str]:
    """Run a command capturing stdout/stderr while honouring a cancel event."""
    if not tools or not getattr(tools, "is_ready", False):
        raise AudioToolError("未找到 FFmpeg，请先在「设置」页配置 ffmpeg.exe 路径。")
    try:
        proc = subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=_CREATE_NO_WINDOW,
        )
    except OSError as exc:
        raise AudioToolError(str(exc)) from exc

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
    err_text = raw_err.decode("utf-8", errors="replace")
    if binary:
        return proc.returncode, raw_out, err_text
    return proc.returncode, raw_out.decode("utf-8", errors="replace"), err_text


# ---------------------------------------------------------------------- peaks


def measure_peaks(tools, path: str, settings: ResampleSettings, cancel_event: Optional[threading.Event] = None) -> Peak:
    """Measure sample peak, true peak and integrated loudness at the target sample rate."""
    args = [
        tools.ffmpeg_path, "-hide_banner", "-nostats", "-nostdin",
        "-i", path,
        "-map", "0:a:0",
        "-af", settings.filter(analysis=True) + ",ebur128=peak=sample+true",
        "-f", "null", os.devnull,
    ]
    rc, _, log = _run_capture(tools, args, cancel_event, timeout=3600.0)
    match = re.search(r"Sample peak:\s*Peak:\s*(\S+) dBFS\s+True peak:\s*Peak:\s*(\S+) dBFS", log)
    if not match:
        if rc != 0:
            lines = [line.strip() for line in log.strip().splitlines() if line.strip()]
            raise AudioToolError("\n".join(lines[-4:]) or f"FFmpeg 退出代码 {rc}。")
        raise AudioToolError("无法读取峰值报告。请从源文件重新导出 WAV 或 FLAC 后重试。")
    loudness: Optional[float] = None
    loud_match = re.search(r"Integrated loudness:\s*\n\s*I:\s*(-?\d+(?:\.\d+)?)\s*LUFS", log)
    if loud_match:
        loudness = float(loud_match.group(1))
    return Peak(float(match.group(1)), float(match.group(2)), loudness)


# ---------------------------------------------------------------------- pure-python sync


SYNC_RATE = 1000
SYNC_WINDOW_SECONDS = 2.0
SYNC_SEARCH_SECONDS = 10.0


def _fft(values: list[complex], invert: bool = False) -> list[complex]:
    """In-place iterative radix-2 FFT (length must be a power of two)."""
    n = len(values)
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j ^= bit
        if i < j:
            values[i], values[j] = values[j], values[i]
    length = 2
    sign = 1.0 if invert else -1.0
    while length <= n:
        angle = sign * 2.0 * math.pi / length
        wlen = complex(math.cos(angle), math.sin(angle))
        half = length >> 1
        for start in range(0, n, length):
            w = 1.0 + 0.0j
            end = start + half
            for k in range(start, end):
                u = values[k]
                v = values[k + half] * w
                values[k] = u + v
                values[k + half] = u - v
                w *= wlen
        length <<= 1
    if invert:
        inv_n = 1.0 / n
        for i in range(n):
            values[i] *= inv_n
    return values


def _decode_mono(tools, info: MediaInfo, rate: int, cancel_event: Optional[threading.Event]) -> list[float]:
    args = [
        tools.ffmpeg_path, "-v", "error", "-nostdin",
        "-i", info.path, "-map", "0:a:0",
        "-ac", "1", "-ar", str(rate), "-c:a", "pcm_f32le", "-f", "f32le", "pipe:1",
    ]
    rc, raw, err = _run_capture(tools, args, cancel_event, timeout=300.0, binary=True)
    if rc != 0:
        lines = [line.strip() for line in err.strip().splitlines() if line.strip()]
        raise AudioToolError(lines[-1] if lines else "无法解码音频用于同步分析。")
    count = len(raw) // 4
    if count <= 0:
        return []
    data = array.array("f")
    data.frombytes(raw[: count * 4])
    return data.tolist()


def compute_sync(
    tools,
    audio_info: MediaInfo,
    video_info: MediaInfo,
    cancel_event: Optional[threading.Event] = None,
) -> SyncResult:
    """Compare the new audio against the video's original soundtrack to suggest an offset (ms)."""
    video_audio = find_audio_stream(video_info)
    if video_audio is None:
        return SyncResult(None, "视频没有原音轨。可先用 0 毫秒，再根据预览手动调整。")

    rate = SYNC_RATE
    window = round(SYNC_WINDOW_SECONDS * rate)
    search = round(SYNC_SEARCH_SECONDS * rate)

    if cancel_event is not None and cancel_event.is_set():
        raise AudioToolCancelled()

    wav = _decode_mono(tools, audio_info, rate, cancel_event)
    reference = _decode_mono(tools, video_info, rate, cancel_event)

    usable = min(len(wav), len(reference)) - window
    if usable < 3 * rate:
        return SyncResult(None, "可比较的录音太短，建议手动对齐。")

    offsets: list[float] = []
    for fraction in (0.10, 0.50, 0.90):
        if cancel_event is not None and cancel_event.is_set():
            raise AudioToolCancelled()
        start = round(usable * fraction)
        clip = reference[start:start + window]
        mean = sum(clip) / window
        clip = [x - mean for x in clip]
        energy = sum(x * x for x in clip)
        if energy < window * 1e-8:
            continue

        left = max(0, start - search)
        right = min(len(wav), start + window + search)
        region = wav[left:right]
        n = len(region)
        if n < window:
            continue
        size = 1 << (n + window - 2).bit_length()
        fa = [complex(x) for x in region] + [0j] * (size - n)
        fb = [complex(x) for x in reversed(clip)] + [0j] * (size - window)
        _fft(fa)
        _fft(fb)
        for i in range(size):
            fa[i] *= fb[i]
        _fft(fa, invert=True)
        cross = fa

        sums = [0.0] * (n + 1)
        squares = [0.0] * (n + 1)
        total = 0.0
        total_sq = 0.0
        for i, value in enumerate(region):
            total += value
            total_sq += value * value
            sums[i + 1] = total
            squares[i + 1] = total_sq

        count = n - window + 1
        sqrt_energy = math.sqrt(energy)
        scores = [-1.0] * count
        inv_window = 1.0 / window
        for k in range(count):
            local_energy = (
                squares[k + window] - squares[k]
                - (sums[k + window] - sums[k]) ** 2 * inv_window
            )
            if local_energy >= window * 1e-10:
                scores[k] = cross[k + window - 1].real / (sqrt_energy * math.sqrt(local_energy))

        best = max(range(count), key=scores.__getitem__)
        score = scores[best]
        nearby = max(1, round(0.12 * rate))
        lo = max(0, best - nearby)
        hi = min(count, best + nearby + 1)
        for k in range(lo, hi):
            scores[k] = -1.0
        second = max(scores) if scores else -1.0
        if score >= 0.85 and score - second >= 0.025:
            offsets.append((start - left - best) / rate)

    if len(offsets) < 2:
        return SyncResult(None, "相似片段不足。建议确认是同一首混音，或手动填写偏移。")
    if max(offsets) - min(offsets) > 0.015:
        return SyncResult(None, "各段偏移不一致，视频可能剪过歌曲或变过速。建议先按画面时间线处理音频。")

    bias = stream_start_time(video_audio) - stream_start_time(find_video_stream(video_info))
    offset_ms = round((sum(offsets) / len(offsets) + bias) * 1000)
    label = "已对齐" if offset_ms == 0 else f"建议{'延迟' if offset_ms > 0 else '提前'} {abs(offset_ms)} 毫秒"
    return SyncResult(offset_ms, f"{len(offsets)} 处波形匹配。{label}，可应用或手动调整。")


# ---------------------------------------------------------------------- command builders


def _progress_prefix(tools) -> list[str]:
    return [
        tools.ffmpeg_path, "-v", "error", "-nostdin", "-y",
        "-progress", "pipe:1", "-nostats",
    ]


def build_audio_export_args(
    tools,
    source_path: str,
    settings: ResampleSettings,
    gain_db: float,
    codec: str,
    output_path: str,
) -> list[str]:
    filter_spec = settings.filter()
    if abs(float(gain_db)) > 1e-9:
        filter_spec = f"volume={gain_db:g}dB:precision=double," + filter_spec
    return [
        *_progress_prefix(tools),
        "-i", source_path,
        "-map", "0:a:0",
        "-af", filter_spec,
        *settings.encoder_args(codec),
        output_path,
    ]


def build_replace_video_args(
    tools,
    video_path: str,
    encoded_audio_path: str,
    settings: ResampleSettings,
    video_info: MediaInfo,
    output_path: str,
    offset_ms: int,
    trim: bool,
    audio_codec: str = "flac",
) -> list[str]:
    rate = settings.rate
    offset_frames = round(offset_ms * rate / 1000.0)
    adjust: list[str] = []
    if offset_frames > 0:
        adjust.append(f"adelay={offset_frames}S:all=1")
    elif offset_frames < 0:
        adjust.append(f"atrim=start_sample={-offset_frames}")
        adjust.append("asetpts=PTS-STARTPTS")
    if trim:
        duration = video_duration(video_info)
        if duration is not None:
            adjust.append(f"atrim=end_sample={round(duration * rate)}")

    if adjust:
        encode_audio = ["-af", ",".join(adjust), *settings.encoder_args(audio_codec)]
    else:
        encode_audio = ["-c:a", "copy"]

    video_stream = find_video_stream(video_info) or {}
    video_index = video_stream.get("index", 0)

    args = [
        *_progress_prefix(tools),
        "-i", video_path,
        "-i", encoded_audio_path,
        "-map", f"0:{video_index}",
        "-map", "1:a:0",
        "-map", "0:s?",
        "-map", "0:t?",
        "-map_metadata", "0",
        "-map_chapters", "0",
        "-c:v", "copy",
        "-c:t", "copy",
    ]
    target_ext = os.path.splitext(output_path)[1].lower()
    mp4_like = target_ext in (".mp4", ".m4v", ".mov", ".3gp")
    for index, subtitle in enumerate(subtitle_streams(video_info)):
        codec_name = subtitle.get("codec_name")
        if mp4_like:
            if codec_name in ("mov_text", "subrip", "ass", "ssa", "text"):
                args.extend([f"-c:s:{index}", "mov_text"])
        elif codec_name == "mov_text":
            args.extend([f"-c:s:{index}", "srt"])
    args.extend(encode_audio)
    args.extend(["-disposition:a:0", "default", output_path])
    return args


# ---------------------------------------------------------------------- verification


def expected_audio_codec(settings: ResampleSettings, codec: str) -> str:
    if codec in ("flac", "alac", "wavpack"):
        return codec
    return f"pcm_s{settings.bits}le"


def _check_audio_stream(stream: Optional[dict], settings: ResampleSettings, source_info: MediaInfo, codec: str) -> None:
    source_audio = find_audio_stream(source_info) or {}
    expected = expected_audio_codec(settings, codec)
    if (
        not stream
        or stream.get("codec_name") != expected
        or int(stream.get("sample_rate") or 0) != settings.rate
        or stream_bit_depth(stream) != settings.bits
        or stream.get("channels") != source_audio.get("channels")
    ):
        raise AudioToolError("成品音轨的编码、采样率、位深或声道与选项不符。")


def verify_audio_output(tools, path: str, settings: ResampleSettings, source_info: MediaInfo, codec: str) -> MediaInfo:
    info = tools.probe(path)
    _check_audio_stream(find_audio_stream(info), settings, source_info, codec)
    return info


def verify_replaced_video(
    tools,
    path: str,
    settings: ResampleSettings,
    source_info: MediaInfo,
    video_info: MediaInfo,
    audio_codec: str = "flac",
) -> MediaInfo:
    info = tools.probe(path)
    produced = find_video_stream(info)
    original = find_video_stream(video_info) or {}
    if not produced or any(produced.get(f) != original.get(f) for f in ("codec_name", "width", "height")):
        raise AudioToolError("成品画面流缺失或规格发生变化。")
    _check_audio_stream(find_audio_stream(info), settings, source_info, audio_codec)
    return info


def verify_audio_decodes(tools, path: str, cancel_event: Optional[threading.Event] = None) -> None:
    args = [
        tools.ffmpeg_path, "-v", "error", "-xerror", "-nostdin",
        "-i", path, "-map", "0:a:0", "-f", "null", os.devnull,
    ]
    rc, _, err = _run_capture(tools, args, cancel_event, timeout=1800.0)
    if rc != 0:
        lines = [line.strip() for line in err.strip().splitlines() if line.strip()]
        raise AudioToolError("成品音轨无法完整解码。" + ("\n" + lines[-1] if lines else ""))
