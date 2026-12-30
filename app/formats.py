"""Format and codec registries."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class CodecSpec:
    key: str
    label: str
    ffmpeg: str
    lossless: bool = False
    preset_kind: str = "none"   # x264 / vp9 / svtav1 / none
    crf_kind: str = "none"      # crf / vp9 / svtav1 / qscale / none


VIDEO_CODECS: dict[str, CodecSpec] = {
    "copy": CodecSpec("copy", "不重新编码（仅封装）", "copy"),
    "libx264": CodecSpec("libx264", "H.264 / AVC", "libx264", preset_kind="x264", crf_kind="crf"),
    "libx265": CodecSpec("libx265", "H.265 / HEVC", "libx265", preset_kind="x264", crf_kind="crf"),
    "libvpx-vp9": CodecSpec("libvpx-vp9", "VP9", "libvpx-vp9", preset_kind="vp9", crf_kind="vp9"),
    "libsvtav1": CodecSpec("libsvtav1", "AV1 (SVT-AV1)", "libsvtav1", preset_kind="svtav1", crf_kind="svtav1"),
    "mpeg4": CodecSpec("mpeg4", "MPEG-4", "mpeg4", crf_kind="qscale"),
    "mpeg2video": CodecSpec("mpeg2video", "MPEG-2", "mpeg2video", crf_kind="qscale"),
    "wmv2": CodecSpec("wmv2", "WMV2", "wmv2", crf_kind="qscale"),
    "libtheora": CodecSpec("libtheora", "Theora", "libtheora", crf_kind="qscale"),
    "gif": CodecSpec("gif", "GIF", "gif"),
}

AUDIO_CODECS: dict[str, CodecSpec] = {
    "copy": CodecSpec("copy", "不重新编码", "copy"),
    "libmp3lame": CodecSpec("libmp3lame", "MP3", "libmp3lame"),
    "aac": CodecSpec("aac", "AAC", "aac"),
    "libvorbis": CodecSpec("libvorbis", "OGG Vorbis", "libvorbis"),
    "libopus": CodecSpec("libopus", "Opus", "libopus"),
    "flac": CodecSpec("flac", "FLAC（无损）", "flac", lossless=True),
    "pcm_s16le": CodecSpec("pcm_s16le", "PCM 16-bit（无损）", "pcm_s16le", lossless=True),
    "pcm_s16be": CodecSpec("pcm_s16be", "PCM 16-bit（无损）", "pcm_s16be", lossless=True),
    "alac": CodecSpec("alac", "ALAC（无损）", "alac", lossless=True),
    "wmav2": CodecSpec("wmav2", "WMA", "wmav2"),
    "mp2": CodecSpec("mp2", "MP2", "mp2"),
    "ac3": CodecSpec("ac3", "AC3", "ac3"),
    "eac3": CodecSpec("eac3", "E-AC-3", "eac3"),
    "wavpack": CodecSpec("wavpack", "WavPack（无损）", "wavpack", lossless=True),
}


@dataclass(frozen=True)
class FormatSpec:
    key: str
    label: str
    kind: str  # video / audio / image
    ext: str
    desc: str = ""
    default_vcodec: str = ""
    default_acodec: str = ""
    vcodecs: tuple[str, ...] = ()
    acodecs: tuple[str, ...] = ()
    soft_sub: str = ""
    lossless: bool = False


KIND_LABELS: dict[str, str] = {"video": "视频", "audio": "音频", "image": "图片"}

VIDEO_FORMATS: tuple[FormatSpec, ...] = (
    # ---- common chips
    FormatSpec("mp4", "MP4", "video", "mp4", "最通用的视频格式，兼容性最好",
               "libx264", "aac", ("libx264", "libx265", "libsvtav1", "mpeg4", "copy"), ("aac", "libmp3lame", "ac3", "copy"), "mov_text"),
    FormatSpec("mkv", "MKV", "video", "mkv", "开放容器，支持多音轨与字幕",
               "libx264", "aac", ("libx264", "libx265", "libvpx-vp9", "libsvtav1", "mpeg4", "copy"),
               ("aac", "libopus", "libvorbis", "libmp3lame", "flac", "ac3", "copy"), "copy"),
    FormatSpec("mov", "MOV", "video", "mov", "Apple QuickTime 格式",
               "libx264", "aac", ("libx264", "libx265", "mpeg4", "copy"), ("aac", "libmp3lame", "alac", "copy"), "mov_text"),
    FormatSpec("avi", "AVI", "video", "avi", "经典 AVI 格式",
               "mpeg4", "libmp3lame", ("mpeg4", "libx264"), ("libmp3lame", "pcm_s16le", "aac")),
    FormatSpec("webm", "WEBM", "video", "webm", "网页视频格式（VP9 + Opus）",
               "libvpx-vp9", "libopus", ("libvpx-vp9", "libsvtav1"), ("libopus", "libvorbis")),
    FormatSpec("flv", "FLV", "video", "flv", "直播常用 Flash 视频格式",
               "libx264", "aac", ("libx264", "copy"), ("aac", "libmp3lame")),
    FormatSpec("wmv", "WMV", "video", "wmv", "Windows Media 视频",
               "wmv2", "wmav2", ("wmv2",), ("wmav2",)),
    FormatSpec("ts", "TS", "video", "ts", "电视/蓝光传输流格式",
               "libx264", "aac", ("libx264", "libx265", "copy"), ("aac", "mp2", "ac3", "libmp3lame")),
    FormatSpec("m4v", "M4V", "video", "m4v", "Apple 视频格式",
               "libx264", "aac", ("libx264", "libx265", "copy"), ("aac", "copy")),
    FormatSpec("3gp", "3GP", "video", "3gp", "老式手机视频格式",
               "libx264", "aac", ("libx264", "mpeg4"), ("aac",)),
    FormatSpec("mpg", "MPG", "video", "mpg", "MPEG-2 视频格式",
               "mpeg2video", "mp2", ("mpeg2video",), ("mp2", "ac3")),
    FormatSpec("gif", "GIF", "video", "gif", "动图 GIF（使用「其他功能 → 视频转 GIF」可定制）",
               "gif", "", ("gif",), ()),
    # ---- more formats (search / dropdown)
    FormatSpec("m2ts", "M2TS", "video", "m2ts", "蓝光/高清摄像机传输流",
               "libx264", "aac", ("libx264", "libx265", "copy"), ("aac", "ac3", "mp2", "libmp3lame", "copy")),
    FormatSpec("mts", "MTS", "video", "mts", "AVCHD 摄像机视频",
               "libx264", "aac", ("libx264", "libx265", "copy"), ("aac", "ac3", "mp2", "copy")),
    FormatSpec("vob", "VOB", "video", "vob", "DVD 视频（MPEG-2 + MP2）",
               "mpeg2video", "mp2", ("mpeg2video",), ("mp2", "ac3")),
    FormatSpec("ogv", "OGV", "video", "ogv", "开源 Ogg 视频（Theora + Vorbis）",
               "libtheora", "libvorbis", ("libtheora",), ("libvorbis", "libopus")),
    FormatSpec("asf", "ASF", "video", "asf", "Windows Media 容器（WMV + WMA）",
               "wmv2", "wmav2", ("wmv2",), ("wmav2",)),
    FormatSpec("mpeg", "MPEG", "video", "mpeg", "MPEG-2 节目流",
               "mpeg2video", "mp2", ("mpeg2video",), ("mp2", "ac3")),
)

AUDIO_FORMATS: tuple[FormatSpec, ...] = (
    # ---- common chips
    FormatSpec("mp3", "MP3", "audio", "mp3", "最通用的有损音频格式", "", "libmp3lame"),
    FormatSpec("wav", "WAV", "audio", "wav", "无损 PCM 音频", "", "pcm_s16le", lossless=True),
    FormatSpec("ogg", "OGG", "audio", "ogg", "开源有损音频格式（Vorbis）", "", "libvorbis"),
    FormatSpec("opus", "OPUS", "audio", "opus", "高效压缩的现代音频格式", "", "libopus"),
    FormatSpec("flac", "FLAC", "audio", "flac", "无损压缩音频格式", "", "flac", lossless=True),
    FormatSpec("m4a", "M4A", "audio", "m4a", "AAC 音频（Apple 常用）", "", "aac"),
    FormatSpec("wma", "WMA", "audio", "wma", "Windows Media 音频", "", "wmav2"),
    FormatSpec("aiff", "AIFF", "audio", "aiff", "无损 PCM 音频（Apple）", "", "pcm_s16be", lossless=True),
    # ---- more formats (search / dropdown)
    FormatSpec("aac", "AAC", "audio", "aac", "AAC 原始音频流（ADTS）", "", "aac"),
    FormatSpec("ac3", "AC3", "audio", "ac3", "Dolby Digital（AC-3）", "", "ac3"),
    FormatSpec("eac3", "EAC3", "audio", "eac3", "Dolby Digital Plus（E-AC-3）", "", "eac3"),
    FormatSpec("mp2", "MP2", "audio", "mp2", "MPEG-1 Layer II 音频", "", "mp2"),
    FormatSpec("mka", "MKA", "audio", "mka", "Matroska 音频容器（默认 FLAC 无损）", "", "flac", lossless=True),
    FormatSpec("alac", "ALAC", "audio", "m4a", "Apple 无损音频（ALAC，封装为 M4A）", "", "alac", lossless=True),
    FormatSpec("wv", "WV", "audio", "wv", "WavPack 无损压缩音频", "", "wavpack", lossless=True),
    FormatSpec("caf", "CAF", "audio", "caf", "Apple Core Audio Format（PCM 无损）", "", "pcm_s16le", lossless=True),
)

IMAGE_FORMATS: tuple[FormatSpec, ...] = (
    # ---- common chips
    FormatSpec("jpg", "JPG", "image", "jpg", "照片常用格式，体积小"),
    FormatSpec("png", "PNG", "image", "png", "无损图片，支持透明"),
    FormatSpec("webp", "WEBP", "image", "webp", "现代网页图片格式"),
    FormatSpec("bmp", "BMP", "image", "bmp", "Windows 位图"),
    FormatSpec("tiff", "TIFF", "image", "tiff", "印刷/归档用无损格式"),
    FormatSpec("ico", "ICO", "image", "ico", "Windows 图标格式"),
    # ---- more formats (search / dropdown)
    FormatSpec("img_gif", "GIF 单帧", "image", "gif", "单帧 GIF 图片"),
    FormatSpec("tga", "TGA", "image", "tga", "Targa 图片（游戏/贴图常用）"),
    FormatSpec("ppm", "PPM", "image", "ppm", "便携式彩色像素图（无损）"),
    FormatSpec("pgm", "PGM", "image", "pgm", "便携式灰度图（无损）"),
    FormatSpec("pbm", "PBM", "image", "pbm", "便携式黑白位图"),
    FormatSpec("pcx", "PCX", "image", "pcx", "老式 PC 画笔图片"),
    FormatSpec("icns", "ICNS", "image", "icns", "macOS 图标格式"),
    FormatSpec("pdf", "PDF", "image", "pdf", "把图片封装为 PDF 文档"),
    FormatSpec("dds", "DDS", "image", "dds", "DirectDraw 纹理图片"),
)

# Lossless audio codecs that support the high-quality resampler + 16/24-bit bit depth options.
HQ_LOSSLESS_AUDIO_CODECS = {"flac", "pcm_s16le", "pcm_s16be", "alac", "wavpack"}

# Source video codecs that can be stream-copied into each target container (None = any codec).
COPY_VIDEO_CODECS: dict[str, "set[str] | None"] = {
    "mp4": {"h264", "hevc", "av1", "mpeg4", "vp9"},
    "mkv": None,
    "mov": {"h264", "hevc", "mpeg4", "prores", "mjpeg"},
    "avi": {"mpeg4", "h264", "mjpeg", "msmpeg4v3", "wmv2"},
    "webm": {"vp8", "vp9", "av1"},
    "flv": {"h264", "vp6f", "flv1"},
    "wmv": {"wmv2", "wmv1", "wmv3", "msmpeg4v3"},
    "ts": {"h264", "hevc", "mpeg2video", "mpeg1video"},
    "m4v": {"h264", "hevc"},
    "3gp": {"h264", "mpeg4", "h263"},
    "mpg": {"mpeg2video", "mpeg1video"},
    "m2ts": {"h264", "hevc", "mpeg2video"},
    "mts": {"h264", "hevc", "mpeg2video"},
    "vob": {"mpeg2video", "mpeg1video"},
    "ogv": {"theora"},
    "asf": {"wmv2", "wmv1", "wmv3", "msmpeg4v3"},
    "mpeg": {"mpeg2video", "mpeg1video"},
}


def video_copy_allowed(fmt_key: str, codec_name: str) -> bool:
    """Whether a source video codec can be stream-copied into the target container."""
    if fmt_key not in COPY_VIDEO_CODECS:
        return True
    allowed = COPY_VIDEO_CODECS[fmt_key]
    return allowed is None or (codec_name or "").lower() in allowed

ALL_FORMATS: dict[str, FormatSpec] = {
    spec.key: spec for spec in (*VIDEO_FORMATS, *AUDIO_FORMATS, *IMAGE_FORMATS)
}

COMMON_VIDEO_KEYS: tuple[str, ...] = (
    "mp4", "mkv", "mov", "avi", "webm", "flv", "wmv", "ts", "m4v", "3gp", "mpg", "gif",
)
COMMON_AUDIO_KEYS: tuple[str, ...] = ("mp3", "wav", "ogg", "opus", "flac", "m4a", "wma", "aiff")
COMMON_IMAGE_KEYS: tuple[str, ...] = ("jpg", "png", "webp", "bmp", "tiff", "ico")
COMMON_FORMAT_KEYS: tuple[str, ...] = COMMON_VIDEO_KEYS + COMMON_AUDIO_KEYS + COMMON_IMAGE_KEYS

# Everything that is not a common chip is offered via the search box + dropdown.
EXTRA_FORMATS: tuple[FormatSpec, ...] = tuple(
    spec for spec in (*VIDEO_FORMATS, *AUDIO_FORMATS, *IMAGE_FORMATS)
    if spec.key not in COMMON_FORMAT_KEYS
)
EXTRA_FORMAT_KEYS: tuple[str, ...] = tuple(spec.key for spec in EXTRA_FORMATS)

VIDEO_FORMAT_KEYS: tuple[str, ...] = tuple(s.key for s in VIDEO_FORMATS)
AUDIO_FORMAT_KEYS: tuple[str, ...] = tuple(s.key for s in AUDIO_FORMATS)
IMAGE_FORMAT_KEYS: tuple[str, ...] = tuple(s.key for s in IMAGE_FORMATS)

# Broad input extension lists (files can be added even if their container is not an output target)
VIDEO_EXTENSIONS = {
    ".mp4", ".mkv", ".mov", ".avi", ".webm", ".flv", ".wmv", ".ts", ".m4v",
    ".3gp", ".3g2", ".mpg", ".mpeg", ".mts", ".m2ts", ".vob", ".ogv", ".gif",
    ".asf", ".rmvb", ".rm", ".divx", ".f4v", ".mxf", ".dv",
}
AUDIO_EXTENSIONS = {
    ".mp3", ".wav", ".ogg", ".opus", ".flac", ".m4a", ".aac", ".wma",
    ".aiff", ".aif", ".mka", ".ape", ".wv", ".caf", ".ac3", ".eac3", ".mp2",
    ".amr", ".dsf", ".dff",
}
IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".ico",
    ".tga", ".ppm", ".pgm", ".pbm", ".pcx", ".icns", ".dds", ".psd",
}

ALL_MEDIA_EXTENSIONS = VIDEO_EXTENSIONS | AUDIO_EXTENSIONS | IMAGE_EXTENSIONS

PARAMETER_AUDIO_BITRATES = (64, 96, 128, 160, 192, 256, 320)
PARAMETER_SAMPLE_RATES = (8000, 11025, 16000, 22050, 24000, 32000, 44100, 48000, 96000, 192000)


def detect_kind_by_ext(path: str) -> str:
    """Return 'video' / 'audio' / 'image' by file extension, or '' if unknown."""
    ext = os.path.splitext(path)[1].lower()
    if ext in IMAGE_EXTENSIONS:
        return "image"
    if ext in VIDEO_EXTENSIONS:
        return "video"
    if ext in AUDIO_EXTENSIONS:
        return "audio"
    return ""


def get_format(key: str) -> FormatSpec:
    spec = ALL_FORMATS.get(key)
    if spec is None:
        raise KeyError(f"未知格式: {key}")
    return spec


def video_codec_label(key: str) -> str:
    spec = VIDEO_CODECS.get(key)
    return spec.label if spec else key


def audio_codec_label(key: str) -> str:
    spec = AUDIO_CODECS.get(key)
    return spec.label if spec else key
