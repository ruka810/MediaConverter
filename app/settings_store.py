"""Persistent application settings stored in data/settings.json."""

from __future__ import annotations

import json
import os
from typing import Any

from paths import DATA_DIR, ensure_data_dir

DEFAULT_SETTINGS: dict[str, Any] = {
    "theme": "dark",
    "concurrency": 1,
    "after_action": "none",
    "ffmpeg_path": "",
    "ffprobe_path": "",
    "hw_available": [],
    "hw_detected": False,
    "last_output_dir": "",
    "window_geometry": "",
    "window_size": "",
}


class SettingsStore:
    def __init__(self, data_dir: str | None = None):
        self.data_dir = data_dir or str(ensure_data_dir())
        self.path = os.path.join(self.data_dir, "settings.json")
        self._data: dict[str, Any] = dict(DEFAULT_SETTINGS)
        self.load()

    def load(self) -> None:
        data = dict(DEFAULT_SETTINGS)
        if os.path.isfile(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as fh:
                    loaded = json.load(fh)
                if isinstance(loaded, dict):
                    for key in DEFAULT_SETTINGS:
                        if key in loaded:
                            data[key] = loaded[key]
            except (OSError, json.JSONDecodeError):
                pass
        self._data = data

    def save(self) -> None:
        try:
            os.makedirs(self.data_dir, exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as fh:
                json.dump(self._data, fh, ensure_ascii=False, indent=2)
        except OSError:
            pass

    def get(self, key: str, default: Any = None) -> Any:
        if key in self._data:
            return self._data[key]
        return DEFAULT_SETTINGS.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._data[key] = value
        self.save()

    def update(self, values: dict[str, Any]) -> None:
        self._data.update(values)
        self.save()

    def as_dict(self) -> dict[str, Any]:
        return dict(self._data)
