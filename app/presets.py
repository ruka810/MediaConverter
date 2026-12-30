"""Built-in and user conversion presets."""

from __future__ import annotations

import json
import os
from typing import Any, Optional

from models import ConvertOptions
from paths import ensure_data_dir

BUILT_IN_PRESETS: list[tuple[str, dict[str, Any]]] = [
    (
        "视频 · 通用 MP4",
        {
            "target_format": "mp4", "v_codec": "libx264", "resolution_mode": "1080p",
            "keep_aspect": True, "quality_mode": "crf", "crf": 23, "encoder_speed": "medium",
            "a_codec": "aac", "audio_bitrate_kbps": 192, "sample_rate": "48000", "channels": "stereo",
        },
    ),
    (
        "视频 · 高质量 MP4",
        {
            "target_format": "mp4", "v_codec": "libx264", "resolution_mode": "original",
            "quality_mode": "crf", "crf": 18, "encoder_speed": "slow",
            "a_codec": "aac", "audio_bitrate_kbps": 256,
        },
    ),
    (
        "视频 · 小体积 MP4",
        {
            "target_format": "mp4", "v_codec": "libx264", "resolution_mode": "720p",
            "quality_mode": "crf", "crf": 28, "encoder_speed": "medium",
            "a_codec": "aac", "audio_bitrate_kbps": 128,
        },
    ),
    (
        "视频 · 兼容性最佳",
        {
            "target_format": "mp4", "v_codec": "libx264", "fps_mode": "30",
            "quality_mode": "crf", "crf": 23, "encoder_speed": "medium",
            "a_codec": "aac", "audio_bitrate_kbps": 192, "sample_rate": "44100", "channels": "stereo",
        },
    ),
    (
        "视频 · 无损封装 MKV",
        {
            "target_format": "mkv", "v_codec": "copy", "a_codec": "copy",
        },
    ),
    (
        "视频 · 手机 720p",
        {
            "target_format": "mp4", "v_codec": "libx264", "resolution_mode": "720p",
            "fps_mode": "30", "quality_mode": "crf", "crf": 24,
            "a_codec": "aac", "audio_bitrate_kbps": 128,
        },
    ),
    (
        "音频 · MP3 192k",
        {
            "target_format": "mp3", "audio_bitrate_kbps": 192, "sample_rate": "44100", "channels": "stereo",
        },
    ),
    (
        "音频 · 播客 MP3 128k",
        {
            "target_format": "mp3", "audio_bitrate_kbps": 128, "sample_rate": "44100", "channels": "mono",
        },
    ),
    (
        "音频 · 无损 FLAC",
        {
            "target_format": "flac", "sample_rate": "original", "channels": "original",
        },
    ),
    (
        "音频 · OGG 160k",
        {
            "target_format": "ogg", "audio_bitrate_kbps": 160, "sample_rate": "44100", "channels": "stereo",
        },
    ),
    (
        "音频 · OPUS 128k",
        {
            "target_format": "opus", "audio_bitrate_kbps": 128, "sample_rate": "48000", "channels": "stereo",
        },
    ),
    (
        "图片 · JPG 85",
        {
            "target_format": "jpg",
        },
    ),
    (
        "图片 · WEBP 80",
        {
            "target_format": "webp",
        },
    ),
    (
        "图片 · PNG",
        {
            "target_format": "png",
        },
    ),
    (
        "视频 · WEBM（VP9+Opus）",
        {
            "target_format": "webm", "quality_mode": "crf", "crf": 32, "encoder_speed": "fast",
        },
    ),
    (
        "音频 · AAC 256k",
        {
            "target_format": "m4a", "audio_bitrate_kbps": 256, "sample_rate": "48000", "channels": "stereo",
        },
    ),
    (
        "音频 · ALAC 无损",
        {
            "target_format": "alac", "audio_bit_depth": 24, "sample_rate": "original", "channels": "original",
        },
    ),
    (
        "图片 · GIF 单帧",
        {
            "target_format": "img_gif",
        },
    ),
]


def preset_options(patch: dict[str, Any]) -> ConvertOptions:
    """Build a full ConvertOptions from a preset patch (defaults + patch)."""
    return ConvertOptions.from_dict(patch)


def find_built_in(name: str) -> Optional[dict[str, Any]]:
    for preset_name, patch in BUILT_IN_PRESETS:
        if preset_name == name:
            return patch
    return None


class PresetStore:
    """User presets persisted in data/presets.json."""

    def __init__(self, data_dir: str | None = None):
        self.data_dir = data_dir or str(ensure_data_dir())
        self.path = os.path.join(self.data_dir, "presets.json")
        self.user_presets: list[tuple[str, dict[str, Any]]] = []
        self.load()

    def load(self) -> None:
        presets: list[tuple[str, dict[str, Any]]] = []
        if os.path.isfile(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as fh:
                    loaded = json.load(fh)
                if isinstance(loaded, list):
                    for item in loaded:
                        if isinstance(item, dict) and item.get("name") and isinstance(item.get("options"), dict):
                            presets.append((str(item["name"]), dict(item["options"])))
            except (OSError, json.JSONDecodeError):
                pass
        self.user_presets = presets

    def save(self) -> None:
        try:
            os.makedirs(self.data_dir, exist_ok=True)
            payload = [{"name": name, "options": opts} for name, opts in self.user_presets]
            with open(self.path, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False, indent=2)
        except OSError:
            pass

    def all_names(self) -> list[str]:
        return [name for name, _ in BUILT_IN_PRESETS] + [name for name, _ in self.user_presets]

    def get(self, name: str) -> Optional[dict[str, Any]]:
        patch = find_built_in(name)
        if patch is not None:
            return patch
        for preset_name, options in self.user_presets:
            if preset_name == name:
                return options
        return None

    def is_built_in(self, name: str) -> bool:
        return find_built_in(name) is not None

    def save_user_preset(self, name: str, options: ConvertOptions) -> None:
        name = name.strip()
        if not name:
            raise ValueError("预设名称不能为空")
        data = options.to_dict()
        for idx, (existing, _) in enumerate(self.user_presets):
            if existing == name:
                self.user_presets[idx] = (name, data)
                self.save()
                return
        self.user_presets.append((name, data))
        self.save()

    def delete_user_preset(self, name: str) -> bool:
        for idx, (existing, _) in enumerate(self.user_presets):
            if existing == name:
                del self.user_presets[idx]
                self.save()
                return True
        return False

    def export_to_file(self, path: str) -> int:
        payload = [{"name": name, "options": opts} for name, opts in self.user_presets]
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        return len(payload)

    def import_from_file(self, path: str) -> int:
        with open(path, "r", encoding="utf-8") as fh:
            loaded = json.load(fh)
        if not isinstance(loaded, list):
            raise ValueError("预设文件格式无效（应为 JSON 列表）。")
        added = 0
        for item in loaded:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            options = item.get("options")
            if not name or not isinstance(options, dict) or self.is_built_in(name):
                continue
            replaced = False
            for idx, (existing, _) in enumerate(self.user_presets):
                if existing == name:
                    self.user_presets[idx] = (name, dict(options))
                    replaced = True
                    break
            if not replaced:
                self.user_presets.append((name, dict(options)))
            added += 1
        if added:
            self.save()
        return added
