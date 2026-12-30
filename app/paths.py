"""Project path helpers (source run & PyInstaller frozen exe aware)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))


def _frozen_writable_dir(name: str) -> Path:
    exe_dir = Path(sys.executable).resolve().parent
    candidate = exe_dir / name
    try:
        candidate.mkdir(parents=True, exist_ok=True)
        probe = candidate / ".write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return candidate
    except OSError:
        fallback = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MediaConverter" / name
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


if FROZEN:
    _MEIPASS = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    APP_DIR = _MEIPASS / "app"
    ASSETS_DIR = APP_DIR / "assets"
    PROJECT_ROOT = Path(sys.executable).resolve().parent
    DATA_DIR = _frozen_writable_dir("data")
    TEMP_DIR = _frozen_writable_dir("temp")
else:
    APP_DIR = Path(__file__).resolve().parent
    PROJECT_ROOT = APP_DIR.parent
    DATA_DIR = PROJECT_ROOT / "data"
    ASSETS_DIR = APP_DIR / "assets"
    TEMP_DIR = PROJECT_ROOT / "temp"

ICONS_DIR = ASSETS_DIR / "icons"


def ensure_data_dir() -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR


def ensure_temp_dir() -> Path:
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    return TEMP_DIR
