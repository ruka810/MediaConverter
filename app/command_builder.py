"""Pure functions that turn conversion parameters into FFmpeg commands / plans."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from audio_tools import ResampleSettings, find_video_stream, subtitle_streams
from formats import (
    ALL_FORMATS,
    AUDIO_CODECS,
    HQ_LOSSLESS_AUDIO_CODECS,
    VIDEO_CODECS,
    FormatSpec,
    detect_kind_by_ext,
    video_copy_allowed,
)
from ffmpeg_tools import FFmpegTools, HW_ENCODERS
from image_convert import render_text_watermark
from models import ConvertOptions, MediaInfo

RESOLUTION_PRESETS: dict[str, tuple[int, int]] = {
    "2160p": (3840, 2160),
    "1440p": (2560, 1440),
    "1080p": (1920, 1080),
    "720p": (1280, 720),
    "480p": (854, 480),
}

CHANNEL_COUNTS: dict[str, int] = {"mono": 1, "stereo": 2, "5.1": 6}


@dataclass
class CommandPlan:
    kind: str  # "ffmpeg" | "image"
    input_path: str
    output_path: str
    actual_output_path: str = ""
    args: list[str] = field(default_factory=list)
    duration: float = 0.0
    temp_files: list[str] = field(default_factory=list)
    options: Optional[ConvertOptions] = None
    image_format: str = ""
    image_quality: int = 85
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.actual_output_path:
            self.actual_output_path = self.output_path


def _speed_factor(options: ConvertOptions) -> float:
    speed = float(options.speed or 1.0)
    if speed <= 0:
        speed = 1.0
    return max(0.1, min(10.0, speed))


def clip_duration(info: MediaInfo, options: ConvertOptions) -> float:
    base = info.duration or 0.0
    start = max(0.0, float(options.trim_start_s or 0.0))
    end = float(options.trim_end_s or 0.0)
    if end > 0 and end > start:
        dur = end - start
    elif start > 0 and base > 0:
        dur = max(0.0, base - start)
    else:
        dur = base
    return dur


def effective_duration(info: MediaInfo, options: ConvertOptions) -> float:
    return clip_duration(info, options) / _speed_factor(options)


def _timed_prefix(tools: FFmpegTools, options: ConvertOptions) -> list[str]:
    args = [
        tools.ffmpeg_path, "-y", "-hide_banner", "-nostdin",
        "-progress", "pipe:1", "-nostats", "-loglevel", "warning",
    ]
    start = max(0.0, float(options.trim_start_s or 0.0))
    end = float(options.trim_end_s or 0.0)
    if start > 0:
        args += ["-ss", f"{start:.3f}"]
    if end > 0 and end > start:
        args += ["-t", f"{end - start:.3f}"]
    return args


def prune_args(tools: FFmpegTools, output_path: str) -> list[str]:
    return [
        tools.ffmpeg_path, "-y", "-hide_banner", "-nostdin",
        "-progress", "pipe:1", "-nostats", "-loglevel", "warning",
    ]


def _default_video_encode_args(fmt_key: str) -> list[str]:
    """Re-encode video using the target format's default codec and sensible quality."""
    fmt = ALL_FORMATS.get(fmt_key)
    if fmt is None or not fmt.default_vcodec:
        return []
    spec = VIDEO_CODECS.get(fmt.default_vcodec)
    if spec is None:
        return []
    args = ["-c:v", spec.ffmpeg, "-pix_fmt", "yuv420p"]
    if spec.preset_kind == "x264":
        args += ["-preset", "medium"]
    elif spec.preset_kind == "vp9":
        args += ["-deadline", "good", "-cpu-used", "4", "-row-mt", "1"]
    elif spec.preset_kind == "svtav1":
        args += ["-preset", "8"]
    if spec.crf_kind == "crf":
        args += ["-crf", "23"]
    elif spec.crf_kind in ("vp9", "svtav1"):
        args += ["-crf", "32", "-b:v", "0"]
    elif spec.crf_kind == "qscale":
        args += ["-q:v", "5"]
    return args


def _default_audio_encode_args(fmt_key: str, akey: str, bitrate_kbps: int) -> list[str]:
    """Encode audio for the target format, falling back to its default audio codec."""
    fmt = ALL_FORMATS.get(fmt_key)
    if fmt is None:
        return []
    key = akey or "auto"
    if key == "auto" or (key not in fmt.acodecs and key != "copy"):
        key = fmt.default_acodec or ""
    if key == "copy":
        return ["-c:a", "copy"]
    spec = AUDIO_CODECS.get(key)
    if spec is None:
        return []
    args = ["-c:a", spec.ffmpeg]
    if not spec.lossless:
        args += ["-b:a", f"{max(8, int(bitrate_kbps or 192))}k"]
    return args


def resolve_output_path(
    input_path: str,
    options: ConvertOptions,
    ext: str,
) -> tuple[str, str, bool]:
    """Return (final_path, actual_path, skip_existing)."""
    custom = (options.custom_output_dir or "").strip()
    if options.output_dir_mode == "custom" and custom:
        out_dir = Path(custom)
    else:
        out_dir = Path(input_path).parent
    stem = Path(input_path).stem
    final = out_dir / f"{stem}.{ext}"

    if final.exists():
        if options.collision_policy == "skip":
            return str(final), str(final), True
        if options.collision_policy == "overwrite":
            actual = out_dir / f"{stem}.__tmp__.{ext}"
            return str(final), str(actual), False
        idx = 1
        while True:
            cand = out_dir / f"{stem} ({idx}).{ext}"
            if not cand.exists():
                final = cand
                break
            idx += 1
    return str(final), str(final), False


def _resolution_of(options: ConvertOptions, info: MediaInfo) -> Optional[tuple[int, int]]:
    mode = options.resolution_mode
    if not mode or mode == "original":
        return None
    if mode == "custom":
        w = int(options.width or 0)
        h = int(options.height or 0)
        if w <= 0 or h <= 0:
            raise ValueError("请填写有效的自定义分辨率（宽×高）")
        return w, h
    preset = RESOLUTION_PRESETS.get(mode)
    if preset:
        return preset
    return None


def _fps_of(options: ConvertOptions) -> float:
    mode = options.fps_mode
    if not mode or mode == "original":
        return 0.0
    if mode == "custom":
        value = float(options.fps or 0)
        if value <= 0:
            raise ValueError("请填写有效的自定义帧率")
        return value
    try:
        return float(mode)
    except ValueError:
        return 0.0


def _gif_width(options: ConvertOptions) -> int:
    mode = options.resolution_mode
    if mode == "original" or not mode:
        return 480
    if mode == "custom":
        w = int(options.width or 0)
        return w if w > 0 else 480
    preset = RESOLUTION_PRESETS.get(mode)
    if preset:
        return preset[0]
    return 480


def _fps_filter_value(value: float) -> str:
    if abs(value - round(value)) < 1e-6:
        return str(int(round(value)))
    return f"{value:.3f}".rstrip("0").rstrip(".")


def _estimated_width(info: MediaInfo, options: ConvertOptions) -> int:
    try:
        res = _resolution_of(options, info)
    except ValueError:
        res = None
    if res:
        w, h = res
        src_w = info.width or w
        src_h = info.height or h
        if options.keep_aspect and src_w > 0 and src_h > 0:
            scale = min(w / src_w, h / src_h)
            return max(16, int(src_w * scale))
        return max(16, w)
    return max(16, info.width or 1280)


def _atempo_chain(speed: float) -> list[str]:
    parts: list[str] = []
    remaining = speed
    while remaining > 2.0:
        parts.append("atempo=2.0")
        remaining /= 2.0
    while remaining < 0.5:
        parts.append("atempo=0.5")
        remaining /= 0.5
    parts.append(f"atempo={remaining:.6g}")
    return parts


def _audio_filters(options: ConvertOptions, active: bool, speed: float, out_duration: float) -> list[str]:
    if not active:
        return []
    filters: list[str] = []
    volume = float(options.volume_db or 0.0)
    if abs(volume) > 1e-6:
        filters.append(f"volume={volume:g}dB")
    if options.loudnorm:
        filters.append("loudnorm=I=-16:TP=-1.5:LRA=11")
    fade_in = float(options.fade_in_s or 0.0)
    if fade_in > 0:
        filters.append(f"afade=t=in:st=0:d={fade_in:g}")
    fade_out = float(options.fade_out_s or 0.0)
    if fade_out > 0 and out_duration > 0:
        fade = min(fade_out, out_duration)
        start = max(0.0, out_duration - fade)
        filters.append(f"afade=t=out:st={start:.3f}:d={fade:.3f}")
    if abs(speed - 1.0) > 1e-6:
        filters.extend(_atempo_chain(speed))
    return filters


def _overlay_expr(position: str) -> str:
    if position == "top-left":
        return "10:10"
    if position == "top-right":
        return "W-w-10:10"
    if position == "bottom-left":
        return "10:H-h-10"
    if position == "center":
        return "(W-w)/2:(H-h)/2"
    return "W-w-10:H-h-10"


def _escape_filter_value(value: str) -> str:
    v = value.replace("\\", "/")
    v = v.replace(":", "\\:").replace("'", "\\'")
    return f"'{v}'"


def _subtitle_burn_filter(path: str) -> str:
    return f"subtitles={_escape_filter_value(path)}"


def _hq_lossless_audio(options: ConvertOptions, codec_key: str, info: MediaInfo) -> tuple[str, list[str]]:
    """Build the high-quality aresample filter + encoder args for lossless 16/24-bit output."""
    bits = 24 if int(options.audio_bit_depth or 16) == 24 else 16
    dither = str(options.resample_dither or "triangular")
    if dither not in ("triangular", "triangular_hp", "none"):
        dither = "triangular"
    rate = int(info.sample_rate or 0)
    if options.sample_rate and options.sample_rate != "original":
        try:
            rate = int(options.sample_rate)
        except (TypeError, ValueError):
            pass
    if rate <= 0:
        rate = 44100
    settings = ResampleSettings(
        rate=rate,
        bits=bits,
        filter_size=max(4, min(512, int(options.resample_filter_size or 128))),
        phase_shift=max(0, min(16, int(options.resample_phase_shift or 12))),
        cutoff=max(0.01, min(1.0, float(options.resample_cutoff or 0.97))),
        dither=dither,
    )
    sample_fmt = settings.sample_format
    if codec_key == "flac":
        encoder_args = [
            "-c:a", "flac", "-sample_fmt", sample_fmt,
            "-bits_per_raw_sample", str(bits), "-compression_level", "8",
        ]
    elif codec_key == "pcm_s16le":
        encoder_args = ["-c:a", f"pcm_s{bits}le", "-sample_fmt", sample_fmt]
    elif codec_key == "pcm_s16be":
        encoder_args = ["-c:a", f"pcm_s{bits}be", "-sample_fmt", sample_fmt]
    elif codec_key == "alac":
        encoder_args = ["-c:a", "alac", "-sample_fmt", "s32p", "-bits_per_raw_sample", str(bits)]
    elif codec_key == "wavpack":
        plan_fmt = "s16p" if bits == 16 else "s32p"
        encoder_args = ["-c:a", "wavpack", "-sample_fmt", plan_fmt, "-bits_per_raw_sample", str(bits)]
    else:
        encoder_args = ["-c:a", codec_key]
    return settings.filter(), encoder_args


def _source_audio_bitrate_kbps(info: MediaInfo) -> int:
    streams = (info.raw or {}).get("streams") or []
    for stream in streams:
        if isinstance(stream, dict) and stream.get("codec_type") == "audio":
            try:
                br = int(stream.get("bit_rate") or 0)
                if br > 0:
                    return max(32, br // 1000)
            except (TypeError, ValueError):
                pass
    return 192


def _target_video_kbps(
    options: ConvertOptions,
    out_duration: float,
    has_audio: bool,
    audio_kbps: int,
) -> int:
    if out_duration <= 0:
        raise ValueError("无法获取媒体时长，不能按目标体积压缩")
    target_bytes = max(0.1, float(options.target_size_mb or 10)) * 1024 * 1024
    total_kbps = target_bytes * 8.0 / 1000.0 / out_duration
    a_kbps = audio_kbps if has_audio else 0
    vk = int((total_kbps - a_kbps) * 0.97)
    if vk < 100:
        raise ValueError("目标体积过小，无法容纳音频与视频，请增大目标体积或降低音频码率")
    return vk


def _crf_args(v_encoder: str, vkey: str, crf: int, hw_used: bool) -> list[str]:
    if hw_used:
        if v_encoder.endswith("_nvenc"):
            return ["-rc", "vbr", "-cq", str(crf), "-b:v", "0"]
        if v_encoder.endswith("_amf"):
            return ["-rc", "cqp", "-qp_i", str(crf), "-qp_p", str(crf)]
        if v_encoder.endswith("_qsv"):
            return ["-global_quality", str(crf)]
    spec = VIDEO_CODECS.get(vkey)
    if spec is None:
        return []
    if spec.crf_kind == "crf":
        return ["-crf", str(crf)]
    if spec.crf_kind in ("vp9", "svtav1"):
        return ["-crf", str(crf), "-b:v", "0"]
    if spec.crf_kind == "qscale":
        q = max(2, min(31, int(round(2 + (crf - 18) * 0.6))))
        return ["-q:v", str(q)]
    return []


def _video_encode_args(
    v_encoder: str,
    vkey: str,
    options: ConvertOptions,
    out_duration: float,
    has_audio: bool,
    audio_kbps: int,
    hw_used: bool,
) -> list[str]:
    extra: list[str] = ["-c:v", v_encoder]
    extra += ["-pix_fmt", "yuv420p"]

    if not hw_used:
        spec = VIDEO_CODECS.get(vkey)
        preset_kind = spec.preset_kind if spec else "none"
        speed = options.encoder_speed or "medium"
        if preset_kind == "x264":
            extra += ["-preset", speed]
        elif preset_kind == "vp9":
            deadline = "realtime" if speed in ("ultrafast", "superfast", "veryfast") else "good"
            cpu_used = {
                "ultrafast": 6, "superfast": 5, "veryfast": 4, "faster": 3, "fast": 2,
                "medium": 1, "slow": 0, "slower": 0, "veryslow": 0,
            }.get(speed, 1)
            extra += ["-deadline", deadline, "-cpu-used", str(cpu_used), "-row-mt", "1"]
        elif preset_kind == "svtav1":
            svt_preset = {
                "ultrafast": 12, "superfast": 10, "veryfast": 8, "faster": 7, "fast": 6,
                "medium": 6, "slow": 4, "slower": 2, "veryslow": 0,
            }.get(speed, 6)
            extra += ["-preset", str(svt_preset)]

    mode = options.quality_mode
    if mode == "target_size":
        vk = _target_video_kbps(options, out_duration, has_audio, audio_kbps)
        extra += ["-b:v", f"{vk}k", "-maxrate", f"{vk * 2}k", "-bufsize", f"{vk * 4}k"]
    elif mode == "bitrate":
        vb = max(50, int(options.video_bitrate_kbps or 2000))
        extra += ["-b:v", f"{vb}k", "-maxrate", f"{vb * 2}k", "-bufsize", f"{vb * 4}k"]
    else:
        crf = max(0, min(51, int(options.crf if options.crf is not None else 23)))
        extra += _crf_args(v_encoder, vkey, crf, hw_used)
    return extra


def _plan_video_convert(
    input_path: str,
    options: ConvertOptions,
    info: MediaInfo,
    tools: FFmpegTools,
    fmt: FormatSpec,
    final_path: str,
    actual_path: str,
    temp_dir: str,
    skip: bool,
) -> CommandPlan:
    args = _timed_prefix(tools, options)

    # Resolve codecs
    vkey = options.v_codec or "auto"
    if vkey == "auto":
        vkey = fmt.default_vcodec or "libx264"
    if vkey not in fmt.vcodecs:
        if vkey == "copy" or vkey not in VIDEO_CODECS:
            vkey = fmt.default_vcodec or "libx264"

    akey = options.a_codec or "auto"
    if akey == "auto":
        akey = fmt.default_acodec or "aac"
    if akey not in fmt.acodecs and akey != "copy":
        akey = fmt.default_acodec or "aac"

    effective_audio = bool(info.has_audio) and not options.remove_audio
    speed = _speed_factor(options)
    out_duration = clip_duration(info, options) / speed

    # ---------------- video filters
    vf: list[str] = []
    if options.crop_w > 0 and options.crop_h > 0:
        crop_x = max(0, int(options.crop_x or 0))
        crop_y = max(0, int(options.crop_y or 0))
        vf.append(f"crop={int(options.crop_w)}:{int(options.crop_h)}:{crop_x}:{crop_y}")
    res = _resolution_of(options, info)
    if res:
        w, h = res
        if options.keep_aspect:
            vf.append(f"scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2")
        else:
            vf.append(f"scale={w}:{h}")
    rotate = int(options.rotate or 0) % 360
    if rotate == 90:
        vf.append("transpose=1")
    elif rotate == 180:
        vf.extend(["transpose=1", "transpose=1"])
    elif rotate == 270:
        vf.append("transpose=2")
    if options.flip_h:
        vf.append("hflip")
    if options.flip_v:
        vf.append("vflip")
    fps_value = _fps_of(options)
    if fps_value > 0:
        vf.append(f"fps={_fps_filter_value(fps_value)}")
    if abs(speed - 1.0) > 1e-6:
        vf.append(f"setpts=PTS/{speed:.6g}")

    # ---------------- audio filters
    af = _audio_filters(options, effective_audio, speed, out_duration)

    # ---------------- watermark
    wm_enabled = options.watermark_type in ("text", "image")
    wm_path = ""
    temp_files: list[str] = []
    if wm_enabled:
        if options.watermark_type == "image":
            if not options.watermark_image or not os.path.isfile(options.watermark_image):
                raise ValueError("请选择有效的水印图片文件")
            wm_path = options.watermark_image
        else:
            text = (options.watermark_text or "").strip()
            if not text:
                raise ValueError("请输入水印文字内容")
            os.makedirs(temp_dir, exist_ok=True)
            wm_path = os.path.join(temp_dir, "watermark_text.png")
            render_text_watermark(
                text,
                int(options.watermark_font_size or 28),
                options.watermark_color or "#FFFFFF",
                float(options.watermark_opacity or 0.7),
                wm_path,
            )
            temp_files.append(wm_path)

    # ---------------- subtitle
    sub_mode = options.subtitle_mode if (options.subtitle_path and options.subtitle_mode != "off") else "off"
    burn_sub_filter = ""
    if sub_mode != "off":
        if not os.path.isfile(options.subtitle_path):
            raise ValueError("请选择有效的字幕文件（.srt / .ass）")
        if sub_mode == "soft":
            if not fmt.soft_sub:
                raise ValueError(f"{fmt.label} 不支持软字幕嵌入，请改用「烧录到画面」或选择 MP4/MKV 输出")
        elif sub_mode == "burn":
            if not tools.has_filter("subtitles"):
                raise ValueError("当前 FFmpeg 不支持字幕烧录（缺少 libass），请改用「嵌入为软字幕」")
            burn_sub_filter = _subtitle_burn_filter(options.subtitle_path)
        else:
            sub_mode = "off"

    # ---------------- copy mode conflict checks
    if vkey == "copy":
        if vf or wm_enabled or burn_sub_filter:
            raise ValueError("选择「不重新编码（仅封装）」时不能同时使用分辨率/帧率/裁剪/旋转/翻转/变速/水印/字幕烧录等需要重编码的功能")
        if options.quality_mode == "target_size":
            raise ValueError("选择「不重新编码（仅封装）」时不支持按目标体积压缩")

    # ---------------- resolve audio codec / bitrate (before target size math)
    eff_a_key = akey
    a_lossless = False
    eff_a_bitrate = max(8, int(options.audio_bitrate_kbps or 192))
    note = ""
    if effective_audio:
        if eff_a_key == "copy":
            eff_a_bitrate = _source_audio_bitrate_kbps(info)
        else:
            if eff_a_key not in AUDIO_CODECS:
                eff_a_key = "aac"
            a_lossless = bool(AUDIO_CODECS[eff_a_key].lossless)
    if options.quality_mode == "target_size" and vkey != "copy" and effective_audio:
        if eff_a_key != "copy" and a_lossless:
            eff_a_key = "aac"
            a_lossless = False
            eff_a_bitrate = 128
            note = "目标体积模式下，无损音频已自动改为 AAC 128k"
    if eff_a_key == "copy" and af and effective_audio:
        raise ValueError("音频选择「不重新编码」时不能使用音量/响度/淡入淡出/变速等音频处理")

    hq_filter = ""
    hq_encoder_args: list[str] = []
    if effective_audio and eff_a_key != "copy" and eff_a_key in HQ_LOSSLESS_AUDIO_CODECS:
        hq_filter, hq_encoder_args = _hq_lossless_audio(options, eff_a_key, info)

    # ---------------- inputs
    args += ["-i", input_path]
    wm_idx = -1
    if wm_enabled:
        wm_idx = 1
        args += ["-i", wm_path]
    sub_idx = -1
    if sub_mode == "soft":
        sub_idx = 1 + (1 if wm_enabled else 0)
        args += ["-i", options.subtitle_path]

    # ---------------- filter graph & mapping
    complex_parts: list[str] = []
    if wm_enabled:
        base_chain = ",".join(vf) if vf else "null"
        complex_parts.append(f"[0:v]{base_chain}[vbase]")
        out_w = _estimated_width(info, options)
        if options.watermark_type == "image":
            ratio = float(options.watermark_width_ratio or 0.15)
            ratio = max(0.02, min(0.8, ratio))
            wm_width = max(16, int(out_w * ratio))
            complex_parts.append(f"[{wm_idx}:v]scale={wm_width}:-2[wm]")
            wm_label = "[wm]"
        else:
            wm_label = f"[{wm_idx}:v]"
        overlay = _overlay_expr(options.watermark_position)
        complex_parts.append(f"[vbase]{wm_label}overlay={overlay}[vout]")
        args += ["-filter_complex", ";".join(complex_parts), "-map", "[vout]"]
    else:
        if burn_sub_filter:
            vf.append(burn_sub_filter)
        if vf:
            args += ["-vf", ",".join(vf)]
        args += ["-map", "0:v:0"]

    if effective_audio:
        audio_filters = list(af)
        if hq_filter:
            audio_filters.append(hq_filter)
        if audio_filters:
            args += ["-af", ",".join(audio_filters)]
        args += ["-map", "0:a:0"]
    else:
        args += ["-an"]

    if sub_mode == "soft" and sub_idx >= 0 and fmt.soft_sub:
        args += ["-map", f"{sub_idx}:0", "-c:s", fmt.soft_sub]

    # ---------------- video encode
    hw_used = False
    v_encoder = VIDEO_CODECS[vkey].ffmpeg if vkey in VIDEO_CODECS else "libx264"
    if vkey != "copy" and options.hw_accel and vkey in HW_ENCODERS:
        hw_name = tools.pick_hw_encoder(vkey)
        if hw_name:
            v_encoder = hw_name
            hw_used = True

    if vkey == "copy":
        args += ["-c:v", "copy"]
    else:
        args += _video_encode_args(
            v_encoder, vkey, options, out_duration,
            effective_audio, eff_a_bitrate, hw_used,
        )

    # ---------------- audio encode
    if effective_audio:
        if eff_a_key == "copy":
            args += ["-c:a", "copy"]
        elif hq_encoder_args:
            args += hq_encoder_args
            ch_count = CHANNEL_COUNTS.get(options.channels or "")
            if ch_count:
                args += ["-ac", str(ch_count)]
        else:
            args += ["-c:a", AUDIO_CODECS[eff_a_key].ffmpeg]
            if not a_lossless:
                args += ["-b:a", f"{eff_a_bitrate}k"]
            if options.sample_rate and options.sample_rate != "original":
                try:
                    args += ["-ar", str(int(options.sample_rate))]
                except (TypeError, ValueError):
                    pass
            ch_count = CHANNEL_COUNTS.get(options.channels or "")
            if ch_count:
                args += ["-ac", str(ch_count)]

    args += [actual_path]

    extra: dict[str, Any] = {"skip": skip, "hw_used": hw_used}
    if note:
        extra["note"] = note
    return CommandPlan(
        kind="ffmpeg",
        input_path=input_path,
        output_path=final_path,
        actual_output_path=actual_path,
        args=args,
        duration=out_duration,
        temp_files=temp_files,
        options=options,
        extra=extra,
    )


def _plan_audio_convert(
    input_path: str,
    options: ConvertOptions,
    info: MediaInfo,
    tools: FFmpegTools,
    fmt: FormatSpec,
    final_path: str,
    actual_path: str,
    skip: bool,
) -> CommandPlan:
    args = _timed_prefix(tools, options)
    args += ["-i", input_path, "-vn"]

    acodec_key = fmt.default_acodec or "libmp3lame"
    spec = AUDIO_CODECS.get(acodec_key)
    ffmpeg_name = spec.ffmpeg if spec else "libmp3lame"
    lossless = bool(spec.lossless) if spec else False

    speed = _speed_factor(options)
    out_duration = clip_duration(info, options) / speed
    af = _audio_filters(options, True, speed, out_duration)

    hq_filter = ""
    hq_encoder_args: list[str] = []
    if acodec_key in HQ_LOSSLESS_AUDIO_CODECS:
        hq_filter, hq_encoder_args = _hq_lossless_audio(options, acodec_key, info)

    if hq_encoder_args:
        args += hq_encoder_args
    else:
        args += ["-c:a", ffmpeg_name]
        if not lossless:
            bitrate = max(8, int(options.audio_bitrate_kbps or 192))
            args += ["-b:a", f"{bitrate}k"]
        if options.sample_rate and options.sample_rate != "original":
            try:
                args += ["-ar", str(int(options.sample_rate))]
            except (TypeError, ValueError):
                pass
    ch_count = CHANNEL_COUNTS.get(options.channels or "")
    if ch_count:
        args += ["-ac", str(ch_count)]

    if hq_filter:
        af.append(hq_filter)
    if af:
        args += ["-af", ",".join(af)]
    args += [actual_path]

    return CommandPlan(
        kind="ffmpeg",
        input_path=input_path,
        output_path=final_path,
        actual_output_path=actual_path,
        args=args,
        duration=out_duration,
        options=options,
        extra={"skip": skip, "hw_used": False},
    )


def _plan_gif_convert(
    input_path: str,
    options: ConvertOptions,
    info: MediaInfo,
    tools: FFmpegTools,
    final_path: str,
    actual_path: str,
    skip: bool,
) -> CommandPlan:
    args = _timed_prefix(tools, options)
    args += ["-i", input_path]
    fps = _fps_of(options) if options.fps_mode != "original" else 12.0
    if fps <= 0:
        fps = 12.0
    fps = max(1.0, min(60.0, fps))
    width = _gif_width(options)
    vf = (
        f"fps={_fps_filter_value(fps)},scale={width}:-2:flags=lanczos,"
        "split[s0][s1];[s0]palettegen=stats_mode=diff[p];[s1][p]paletteuse=dither=sierra2_4a"
    )
    args += ["-vf", vf, "-loop", "0", "-an", actual_path]
    out_duration = clip_duration(info, options)
    return CommandPlan(
        kind="ffmpeg",
        input_path=input_path,
        output_path=final_path,
        actual_output_path=actual_path,
        args=args,
        duration=out_duration,
        options=options,
        extra={"skip": skip, "hw_used": False},
    )


def plan_convert(
    input_path: str,
    options: ConvertOptions,
    info: MediaInfo,
    tools: FFmpegTools,
    temp_dir: str,
    output_path: Optional[str] = None,
) -> CommandPlan:
    """Build a CommandPlan for converting one file according to options."""
    fmt = ALL_FORMATS.get(options.target_format)
    if fmt is None:
        raise ValueError(f"不支持的输出格式：{options.target_format}")

    in_kind = info.kind or detect_kind_by_ext(input_path) or "video"
    if in_kind == "image" and fmt.kind != "image":
        raise ValueError("图片文件只能转换为图片格式")
    if in_kind != "image" and fmt.kind == "image":
        raise ValueError("视频/音频不能直接转换为图片格式，请使用「视频截帧」")
    if in_kind == "audio" and fmt.kind == "video":
        raise ValueError("音频文件只能转换为音频格式")
    if fmt.kind == "audio" and in_kind == "video" and not info.has_audio:
        raise ValueError("该视频没有音轨，无法提取音频")

    def _paths() -> tuple[str, str, bool]:
        if output_path:
            return output_path, output_path, False
        return resolve_output_path(input_path, options, fmt.ext)

    final_path, actual_path, skip = _paths()
    out_dir = os.path.dirname(actual_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    if fmt.kind == "image":
        resize = None
        if options.image_resize_mode == "custom" and int(options.image_width or 0) > 0 and int(options.image_height or 0) > 0:
            resize = (int(options.image_width), int(options.image_height))
        crop = None
        if int(options.crop_w or 0) > 0 and int(options.crop_h or 0) > 0:
            crop = (int(options.crop_w), int(options.crop_h), max(0, int(options.crop_x or 0)), max(0, int(options.crop_y or 0)))
        return CommandPlan(
            kind="image",
            input_path=input_path,
            output_path=final_path,
            actual_output_path=actual_path,
            options=options,
            image_format=fmt.key,
            image_quality=max(1, min(100, int(options.image_quality or 85))),
            extra={
                "skip": skip,
                "image_transform": {
                    "resize": resize,
                    "keep_aspect": bool(options.image_keep_aspect),
                    "rotate": int(options.rotate or 0),
                    "flip_h": bool(options.flip_h),
                    "flip_v": bool(options.flip_v),
                    "crop": crop,
                },
            },
        )
    if fmt.kind == "audio":
        return _plan_audio_convert(input_path, options, info, tools, fmt, final_path, actual_path, skip)
    if fmt.key == "gif":
        return _plan_gif_convert(input_path, options, info, tools, final_path, actual_path, skip)
    return _plan_video_convert(input_path, options, info, tools, fmt, final_path, actual_path, temp_dir, skip)


# ---------------------------------------------------------------------- merge / mux


def _even(value: int) -> int:
    v = max(2, int(value or 0))
    return v if v % 2 == 0 else v - 1


def plan_merge_video(
    input_paths: list[str],
    output_path: str,
    reencode: bool,
    tools: FFmpegTools,
    infos: list[MediaInfo],
    temp_dir: str,
    target_format: str = "mp4",
) -> CommandPlan:
    if len(input_paths) < 2:
        raise ValueError("至少需要选择 2 个视频文件")
    fmt = ALL_FORMATS.get(target_format)
    if fmt is None or fmt.kind != "video" or fmt.key == "gif":
        raise ValueError("请选择有效的视频输出格式")
    temp_files: list[str] = []
    duration = sum((i.duration or 0.0) for i in infos)

    if not reencode:
        for path, inf in zip(input_paths, infos):
            codec_name = str((find_video_stream(inf) or {}).get("codec_name") or "")
            if codec_name and not video_copy_allowed(fmt.key, codec_name):
                raise ValueError(
                    f"目标格式 {fmt.label} 与源画面编码（{codec_name}）不兼容，"
                    "请勾选「统一重新编码」或改用 MP4 / MKV 等通用格式。"
                )
        os.makedirs(temp_dir, exist_ok=True)
        list_path = os.path.join(temp_dir, "concat_list.txt")
        lines = []
        for path in input_paths:
            abs_path = os.path.abspath(path).replace("\\", "/").replace("'", "'\\''")
            lines.append(f"file '{abs_path}'")
        with open(list_path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        temp_files.append(list_path)
        args = prune_args(tools, output_path)
        args += ["-f", "concat", "-safe", "0", "-i", list_path, "-c", "copy", output_path]
        return CommandPlan(
            kind="ffmpeg",
            input_path=input_paths[0],
            output_path=output_path,
            args=args,
            duration=duration,
            temp_files=temp_files,
            extra={"hw_used": False},
        )

    for path, inf in zip(input_paths, infos):
        if not inf.has_video:
            raise ValueError(f"{os.path.basename(path)} 不包含视频流")
        if not inf.has_audio:
            raise ValueError("统一重新编码合并要求所有视频都包含音轨，请去掉无音轨的文件或改用不重新编码模式")

    first = infos[0]
    width = _even(first.width or 1280)
    height = _even(first.height or 720)
    fps = first.fps if first.fps and first.fps > 0 else 30.0

    args = prune_args(tools, output_path)
    for path in input_paths:
        args += ["-i", path]
    parts: list[str] = []
    for idx in range(len(input_paths)):
        parts.append(
            f"[{idx}:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={_fps_filter_value(fps)}[v{idx}]"
        )
        parts.append(
            f"[{idx}:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[a{idx}]"
        )
    concat_inputs = "".join(f"[v{i}][a{i}]" for i in range(len(input_paths)))
    parts.append(f"{concat_inputs}concat=n={len(input_paths)}:v=1:a=1[vout][aout]")
    video_encode = _default_video_encode_args(fmt.key)
    audio_encode = _default_audio_encode_args(fmt.key, "auto", 192)
    args += [
        "-filter_complex", ";".join(parts),
        "-map", "[vout]", "-map", "[aout]",
        *video_encode, *audio_encode,
        output_path,
    ]
    return CommandPlan(
        kind="ffmpeg",
        input_path=input_paths[0],
        output_path=output_path,
        args=args,
        duration=duration,
        temp_files=temp_files,
        extra={"hw_used": False},
    )


def plan_merge_audio(
    input_paths: list[str],
    output_path: str,
    target_format: str,
    options: ConvertOptions,
    tools: FFmpegTools,
    infos: list[MediaInfo],
) -> CommandPlan:
    if len(input_paths) < 2:
        raise ValueError("至少需要选择 2 个音频文件")
    fmt = ALL_FORMATS.get(target_format)
    if fmt is None or fmt.kind != "audio":
        raise ValueError("请选择有效的音频输出格式")
    for path, inf in zip(input_paths, infos):
        if not inf.has_audio:
            raise ValueError(f"{os.path.basename(path)} 不包含音轨")

    acodec = AUDIO_CODECS.get(fmt.default_acodec) or AUDIO_CODECS["libmp3lame"]
    args = prune_args(tools, output_path)
    for path in input_paths:
        args += ["-i", path]
    parts: list[str] = []
    for idx in range(len(input_paths)):
        parts.append(
            f"[{idx}:a:0]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[a{idx}]"
        )
    concat_inputs = "".join(f"[a{i}]" for i in range(len(input_paths)))
    parts.append(f"{concat_inputs}concat=n={len(input_paths)}:v=0:a=1[aout]")
    args += ["-filter_complex", ";".join(parts), "-map", "[aout]", "-vn", "-c:a", acodec.ffmpeg]
    if not acodec.lossless:
        bitrate = max(8, int(options.audio_bitrate_kbps or 192))
        args += ["-b:a", f"{bitrate}k"]
    if options.sample_rate and options.sample_rate != "original":
        try:
            args += ["-ar", str(int(options.sample_rate))]
        except (TypeError, ValueError):
            pass
    ch_count = CHANNEL_COUNTS.get(options.channels or "")
    if ch_count:
        args += ["-ac", str(ch_count)]
    args += [output_path]
    duration = sum((i.duration or 0.0) for i in infos)
    return CommandPlan(
        kind="ffmpeg",
        input_path=input_paths[0],
        output_path=output_path,
        args=args,
        duration=duration,
        extra={"hw_used": False},
    )


def _video_track_duration(info: MediaInfo) -> float:
    """Duration of the actual video stream (not the container, which may be longer due to audio)."""
    raw = info.raw or {}
    streams = raw.get("streams") or []
    for stream in streams:
        if not isinstance(stream, dict) or stream.get("codec_type") != "video":
            continue
        disposition = stream.get("disposition") or {}
        if disposition.get("attached_pic"):
            continue
        try:
            value = float(stream.get("duration"))
            if value > 0:
                return value
        except (TypeError, ValueError):
            pass
        break
    try:
        value = float((raw.get("format") or {}).get("duration") or 0)
        if value > 0:
            return value
    except (TypeError, ValueError):
        pass
    return float(info.duration or 0.0)


def plan_mux(
    video_path: str,
    audio_path: str,
    output_path: str,
    target_format: str,
    audio_codec_key: str,
    audio_bitrate_kbps: int,
    tools: FFmpegTools,
    video_info: MediaInfo,
    audio_info: MediaInfo,
    temp_dir: str,
    audio_options: Optional[ConvertOptions] = None,
    offset_ms: int = 0,
    trim_to_video: bool = True,
    keep_extra: bool = True,
) -> CommandPlan:
    fmt = ALL_FORMATS.get(target_format)
    if fmt is None or fmt.kind != "video" or fmt.key == "gif":
        raise ValueError("请选择有效的视频输出格式")
    if not video_info.has_video:
        raise ValueError("视频源不包含视频流")
    if not audio_info.has_audio:
        raise ValueError("音频源不包含音轨")
    opts = audio_options or ConvertOptions()
    akey = str(audio_codec_key or "auto")
    if akey == "auto" or (akey not in fmt.acodecs and akey != "copy"):
        akey = fmt.default_acodec or "aac"
    if akey == "copy" and "copy" not in fmt.acodecs:
        akey = fmt.default_acodec or "aac"
    source_video_codec = str((find_video_stream(video_info) or {}).get("codec_name") or "")
    copy_video = video_copy_allowed(fmt.key, source_video_codec)
    video_track_duration = _video_track_duration(video_info)
    effective_duration = video_track_duration if (trim_to_video and video_track_duration > 0) else (audio_info.duration or video_track_duration or 0.0)

    rate = int(audio_info.sample_rate or 44100)
    if opts.sample_rate and opts.sample_rate != "original":
        try:
            rate = int(opts.sample_rate)
        except (TypeError, ValueError):
            pass
    af: list[str] = []
    offset_frames = round(int(offset_ms or 0) * rate / 1000.0)
    if offset_frames > 0:
        af.append(f"adelay={offset_frames}S:all=1")
    elif offset_frames < 0:
        af.append(f"atrim=start_sample={-offset_frames}")
        af.append("asetpts=PTS-STARTPTS")
    af.extend(_audio_filters(opts, True, 1.0, effective_duration))

    if akey == "copy":
        if af:
            raise ValueError("音频选择「不重新编码」时不能设置音频偏移、音量、响度、淡入淡出等处理。")
        audio_args = ["-c:a", "copy"]
    elif akey in HQ_LOSSLESS_AUDIO_CODECS:
        hq_filter, hq_encoder_args = _hq_lossless_audio(opts, akey, audio_info)
        audio_args = list(hq_encoder_args)
        ch_count = CHANNEL_COUNTS.get(opts.channels or "")
        if ch_count:
            audio_args += ["-ac", str(ch_count)]
        af.append(hq_filter)
    else:
        spec = AUDIO_CODECS.get(akey) or AUDIO_CODECS.get("aac")
        audio_args = ["-c:a", spec.ffmpeg] if spec else ["-c:a", "aac"]
        if spec is not None and not spec.lossless:
            audio_args += ["-b:a", f"{max(8, int(audio_bitrate_kbps or 192))}k"]
        if opts.sample_rate and opts.sample_rate != "original":
            try:
                audio_args += ["-ar", str(int(opts.sample_rate))]
            except (TypeError, ValueError):
                pass
        ch_count = CHANNEL_COUNTS.get(opts.channels or "")
        if ch_count:
            audio_args += ["-ac", str(ch_count)]
    if af:
        audio_args = ["-af", ",".join(af)] + audio_args

    args = prune_args(tools, output_path)
    args += ["-i", video_path, "-i", audio_path, "-map", "0:v:0", "-map", "1:a:0"]
    if keep_extra:
        args += ["-map", "0:s?", "-map", "0:t?", "-map_metadata", "0", "-map_chapters", "0", "-c:t", "copy"]
        mp4_like = fmt.key in ("mp4", "mov", "m4v", "3gp")
        for idx, sub in enumerate(subtitle_streams(video_info)):
            codec_name = sub.get("codec_name")
            if mp4_like:
                if codec_name in ("mov_text", "subrip", "ass", "ssa", "text"):
                    args += [f"-c:s:{idx}", "mov_text"]
            elif codec_name == "mov_text":
                args += [f"-c:s:{idx}", "srt"]
    if copy_video:
        args += ["-c:v", "copy"]
    else:
        args += _default_video_encode_args(fmt.key)
    args += audio_args
    args += ["-disposition:a:0", "default"]
    if trim_to_video and video_track_duration > 0:
        args += ["-t", f"{video_track_duration:.3f}"]
    args += [output_path]
    return CommandPlan(
        kind="ffmpeg",
        input_path=video_path,
        output_path=output_path,
        args=args,
        duration=effective_duration,
        extra={"hw_used": False, "video_reencoded": not copy_video},
    )


def plan_split_video_only(
    video_path: str,
    output_path: str,
    target_format: str,
    tools: FFmpegTools,
    video_info: MediaInfo,
) -> CommandPlan:
    fmt = ALL_FORMATS.get(target_format)
    if fmt is None or fmt.kind != "video" or fmt.key == "gif":
        raise ValueError("请选择有效的视频输出格式")
    if not video_info.has_video:
        raise ValueError("视频源不包含视频流")
    source_video_codec = str((find_video_stream(video_info) or {}).get("codec_name") or "")
    copy_video = video_copy_allowed(fmt.key, source_video_codec)
    args = prune_args(tools, output_path)
    args += ["-i", video_path, "-map", "0:v:0", "-an", "-sn", "-dn"]
    if copy_video:
        args += ["-c:v", "copy"]
    else:
        args += _default_video_encode_args(fmt.key)
    args += [output_path]
    duration = _video_track_duration(video_info) or (video_info.duration or 0.0)
    return CommandPlan(
        kind="ffmpeg",
        input_path=video_path,
        output_path=output_path,
        args=args,
        duration=duration,
        extra={"hw_used": False, "video_reencoded": not copy_video},
    )


def plan_split_audio_only(
    video_path: str,
    output_path: str,
    target_format: str,
    options: Optional[ConvertOptions],
    tools: FFmpegTools,
    video_info: MediaInfo,
) -> CommandPlan:
    fmt = ALL_FORMATS.get(target_format)
    if fmt is None or fmt.kind != "audio":
        raise ValueError("请选择有效的音频输出格式")
    if not video_info.has_audio:
        raise ValueError("视频源不包含音轨，无法分离音频")
    opts = options or ConvertOptions()
    acodec_key = fmt.default_acodec or "libmp3lame"
    duration = float(video_info.duration or 0.0)
    af = _audio_filters(opts, True, 1.0, duration)
    if acodec_key in HQ_LOSSLESS_AUDIO_CODECS:
        hq_filter, hq_encoder_args = _hq_lossless_audio(opts, acodec_key, video_info)
        audio_args = list(hq_encoder_args)
        ch_count = CHANNEL_COUNTS.get(opts.channels or "")
        if ch_count:
            audio_args += ["-ac", str(ch_count)]
        af.append(hq_filter)
    else:
        spec = AUDIO_CODECS.get(acodec_key)
        audio_args = ["-c:a", spec.ffmpeg] if spec else ["-c:a", "libmp3lame"]
        if spec is not None and not spec.lossless:
            audio_args += ["-b:a", f"{max(8, int(opts.audio_bitrate_kbps or 192))}k"]
        if opts.sample_rate and opts.sample_rate != "original":
            try:
                audio_args += ["-ar", str(int(opts.sample_rate))]
            except (TypeError, ValueError):
                pass
        ch_count = CHANNEL_COUNTS.get(opts.channels or "")
        if ch_count:
            audio_args += ["-ac", str(ch_count)]
    args = prune_args(tools, output_path)
    args += ["-i", video_path, "-map", "0:a:0", "-vn", "-sn", "-dn"]
    if af:
        args += ["-af", ",".join(af)]
    args += audio_args + [output_path]
    return CommandPlan(
        kind="ffmpeg",
        input_path=video_path,
        output_path=output_path,
        args=args,
        duration=duration,
        extra={"hw_used": False},
    )


def plan_gif(
    input_path: str,
    output_path: str,
    start_s: float,
    duration_s: float,
    fps: int,
    width: int,
    loop_infinite: bool,
    tools: FFmpegTools,
    info: MediaInfo,
    colors: int = 256,
    dither: str = "sierra2_4a",
) -> CommandPlan:
    args = prune_args(tools, output_path)
    start = max(0.0, float(start_s or 0.0))
    if start > 0:
        args += ["-ss", f"{start:.3f}"]
    if duration_s and duration_s > 0:
        args += ["-t", f"{duration_s:.3f}"]
    args += ["-i", input_path]
    w = int(width) if width and int(width) > 0 else 480
    fps_i = max(1, min(60, int(fps or 12)))
    colors_i = max(8, min(256, int(colors or 256)))
    dither_method = dither if dither in ("sierra2_4a", "bayer", "none", "floyd_steinberg", "sierra2", "heckbert") else "sierra2_4a"
    vf = (
        f"fps={fps_i},scale={w}:-2:flags=lanczos,"
        f"split[s0][s1];[s0]palettegen=stats_mode=diff:max_colors={colors_i}[p];"
        f"[s1][p]paletteuse=dither={dither_method}"
    )
    args += ["-vf", vf, "-loop", "0" if loop_infinite else "-1", "-an", output_path]
    dur = float(duration_s) if duration_s and duration_s > 0 else max(0.0, (info.duration or 0.0) - start)
    return CommandPlan(
        kind="ffmpeg",
        input_path=input_path,
        output_path=output_path,
        args=args,
        duration=dur,
        extra={"hw_used": False},
    )


def plan_frame(
    input_path: str,
    timestamp_s: float,
    output_path: str,
    image_format: str,
    tools: FFmpegTools,
    jpg_quality: int = 90,
) -> CommandPlan:
    args = prune_args(tools, output_path)
    args += ["-ss", f"{max(0.0, float(timestamp_s or 0.0)):.3f}", "-i", input_path, "-frames:v", "1"]
    if image_format == "jpg":
        quality = max(1, min(100, int(jpg_quality or 90)))
        q = max(2, min(31, int(round(31 - (quality / 100.0) * 29))))
        args += ["-q:v", str(q)]
    elif image_format == "webp":
        args += ["-q:v", str(max(1, min(100, int(jpg_quality or 90))))]
    args += [output_path]
    return CommandPlan(
        kind="ffmpeg",
        input_path=input_path,
        output_path=output_path,
        args=args,
        duration=0.0,
        extra={"hw_used": False},
    )
