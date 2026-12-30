"""Core data models shared by core logic and UI."""

from __future__ import annotations

import copy
import os
import uuid
from dataclasses import dataclass, field, fields
from enum import Enum
from typing import Any, Optional


class JobStatus(str, Enum):
    WAITING = "waiting"
    RUNNING = "running"
    DONE = "done"
    SKIPPED = "skipped"
    FAILED = "failed"
    CANCELED = "canceled"


STATUS_TEXT: dict[JobStatus, str] = {
    JobStatus.WAITING: "等待中",
    JobStatus.RUNNING: "转换中",
    JobStatus.DONE: "已完成",
    JobStatus.SKIPPED: "已跳过",
    JobStatus.FAILED: "失败",
    JobStatus.CANCELED: "已取消",
}


def _coerce(value: Any, default: Any) -> Any:
    if isinstance(default, bool):
        return bool(value)
    if isinstance(default, int):
        try:
            return int(value)
        except (TypeError, ValueError):
            return default
    if isinstance(default, float):
        try:
            return float(value)
        except (TypeError, ValueError):
            return default
    if isinstance(default, str):
        return "" if value is None else str(value)
    return value


@dataclass
class ConvertOptions:
    """All user-configurable conversion parameters."""

    target_format: str = "mp4"

    # Video
    v_codec: str = "auto"
    resolution_mode: str = "original"
    width: int = 1920
    height: int = 1080
    keep_aspect: bool = True
    fps_mode: str = "original"
    fps: int = 30
    quality_mode: str = "crf"
    crf: int = 23
    video_bitrate_kbps: int = 2000
    target_size_mb: int = 50
    encoder_speed: str = "medium"
    hw_accel: bool = False

    # Audio
    a_codec: str = "auto"
    audio_bitrate_kbps: int = 192
    sample_rate: str = "original"
    channels: str = "original"
    volume_db: float = 0.0
    loudnorm: bool = False
    fade_in_s: float = 0.0
    fade_out_s: float = 0.0
    audio_bit_depth: int = 16
    resample_filter_size: int = 128
    resample_phase_shift: int = 12
    resample_cutoff: float = 0.97
    resample_dither: str = "triangular"

    # Processing
    trim_start_s: float = 0.0
    trim_end_s: float = 0.0
    speed: float = 1.0
    rotate: int = 0
    flip_h: bool = False
    flip_v: bool = False
    crop_w: int = 0
    crop_h: int = 0
    crop_x: int = 0
    crop_y: int = 0
    remove_audio: bool = False

    # Watermark
    watermark_type: str = "none"
    watermark_text: str = ""
    watermark_font_size: int = 28
    watermark_color: str = "#FFFFFF"
    watermark_opacity: float = 0.7
    watermark_position: str = "bottom-right"
    watermark_image: str = ""
    watermark_width_ratio: float = 0.15

    # Subtitle
    subtitle_path: str = ""
    subtitle_mode: str = "off"

    # Image
    image_quality: int = 85
    image_resize_mode: str = "original"
    image_width: int = 1280
    image_height: int = 720
    image_keep_aspect: bool = True

    # Output
    output_dir_mode: str = "source"
    custom_output_dir: str = ""
    collision_policy: str = "rename"

    def copy(self) -> "ConvertOptions":
        return copy.deepcopy(self)

    def to_dict(self) -> dict[str, Any]:
        return {f.name: getattr(self, f.name) for f in fields(self)}

    @classmethod
    def from_dict(cls, data: Optional[dict[str, Any]]) -> "ConvertOptions":
        opts = cls()
        if not data:
            return opts
        defaults = {f.name: f.default for f in fields(cls)}
        for f in fields(cls):
            if f.name in data:
                setattr(opts, f.name, _coerce(data[f.name], defaults[f.name]))
        return opts

    def merged_with(self, patch: dict[str, Any]) -> "ConvertOptions":
        data = self.to_dict()
        data.update(patch)
        return ConvertOptions.from_dict(data)


@dataclass
class MediaInfo:
    path: str = ""
    kind: str = ""  # video / audio / image
    duration: float = 0.0
    size: int = 0
    bitrate: int = 0
    width: int = 0
    height: int = 0
    fps: float = 0.0
    video_codec: str = ""
    audio_codec: str = ""
    sample_rate: int = 0
    channels: int = 0
    has_video: bool = False
    has_audio: bool = False
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def resolution_text(self) -> str:
        if self.width and self.height:
            return f"{self.width}×{self.height}"
        return "-"

    @property
    def duration_text(self) -> str:
        return format_duration(self.duration)

    @property
    def size_text(self) -> str:
        return format_size(self.size)

    @property
    def fps_text(self) -> str:
        if self.fps and self.fps > 0:
            return f"{self.fps:.2f}".rstrip("0").rstrip(".")
        return "-"

    @property
    def bitrate_text(self) -> str:
        if self.bitrate and self.bitrate > 0:
            return f"{self.bitrate // 1000} kbps"
        return "-"


@dataclass
class Job:
    input_path: str
    info: Optional[MediaInfo] = None
    options: ConvertOptions = field(default_factory=ConvertOptions)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    status: JobStatus = JobStatus.WAITING
    progress: float = 0.0
    speed: str = ""
    eta: str = ""
    error: str = ""
    output_path: str = ""

    @property
    def name(self) -> str:
        return os.path.basename(self.input_path)

    @property
    def target_ext(self) -> str:
        return self.options.target_format


def parse_time_to_seconds(text: str) -> float:
    """Parse 'HH:MM:SS(.ms)', 'MM:SS' or plain seconds into seconds."""
    s = (text or "").strip()
    if not s:
        return 0.0
    if ":" in s:
        parts = s.split(":")
        if len(parts) > 3:
            raise ValueError("时间格式应为 HH:MM:SS 或秒数")
        total = 0.0
        for part in parts:
            total = total * 60.0 + float(part or "0")
        if total < 0:
            raise ValueError("时间不能为负数")
        return total
    value = float(s)
    if value < 0:
        raise ValueError("时间不能为负数")
    return value


def format_duration(seconds: float) -> str:
    if seconds is None or seconds <= 0:
        return "00:00"
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def format_size(num_bytes: int) -> str:
    if not num_bytes or num_bytes <= 0:
        return "-"
    units = ["B", "KB", "MB", "GB", "TB"]
    value = float(num_bytes)
    idx = 0
    while value >= 1024 and idx < len(units) - 1:
        value /= 1024.0
        idx += 1
    if idx == 0:
        return f"{int(value)} B"
    return f"{value:.1f} {units[idx]}"


def format_eta(seconds: float) -> str:
    if seconds is None or seconds < 0:
        return "--:--"
    if seconds < 1:
        return "00:00"
    return format_duration(seconds)
