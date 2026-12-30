"""FFmpeg / FFprobe discovery, probing, capability detection and execution."""

from __future__ import annotations

import collections
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from formats import detect_kind_by_ext
from models import MediaInfo, format_eta

_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

KNOWN_FFMPEG_DIRS = (
    Path(r"C:\Program Files\ffmpeg\bin"),
    Path(r"C:\Program Files (x86)\ffmpeg\bin"),
    Path(r"C:\ffmpeg\bin"),
)

HW_ENCODERS: dict[str, dict[str, str]] = {
    "libx264": {"nvenc": "h264_nvenc", "amf": "h264_amf", "qsv": "h264_qsv"},
    "libx265": {"nvenc": "hevc_nvenc", "amf": "hevc_amf", "qsv": "hevc_qsv"},
}
HW_FAMILY_ORDER = ("nvenc", "amf", "qsv")


def _parse_fraction(value: str) -> float:
    if not value or value in ("0/0", "N/A"):
        return 0.0
    if "/" in value:
        num, den = value.split("/", 1)
        try:
            num_f = float(num)
            den_f = float(den)
            if den_f == 0:
                return 0.0
            return num_f / den_f
        except ValueError:
            return 0.0
    try:
        return float(value)
    except ValueError:
        return 0.0


def _safe_float(value, default: float = 0.0) -> float:
    try:
        f = float(value)
        if f != f:  # NaN
            return default
        return f
    except (TypeError, ValueError):
        return default


def _safe_int(value, default: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _calc_percent(out_time_us: int, duration: float) -> float:
    if duration <= 0:
        return -1.0
    pct = out_time_us / (duration * 1_000_000.0) * 100.0
    if pct < 0:
        return 0.0
    return min(99.9, pct)


def _calc_eta(percent: float, duration: float, speed_text: str) -> str:
    if duration <= 0 or percent < 0:
        return "--:--"
    factor = 1.0
    if speed_text:
        s = speed_text.strip()
        if s.endswith("x"):
            s = s[:-1]
        try:
            factor = float(s)
        except ValueError:
            factor = 1.0
    if factor <= 0.01:
        return "--:--"
    remaining = duration * (1.0 - percent / 100.0) / factor
    return format_eta(remaining)


class FFmpegTools:
    """Wraps system ffmpeg/ffprobe binaries."""

    def __init__(self, ffmpeg_path: str = "", ffprobe_path: str = ""):
        self.ffmpeg_path = ""
        self.ffprobe_path = ""
        self.hw_available: list[str] = []
        self._encoders: Optional[set[str]] = None
        self._filters: Optional[set[str]] = None
        self._version: Optional[str] = None
        self.locate(ffmpeg_path, ffprobe_path)

    # ------------------------------------------------------------------ locate
    @staticmethod
    def _first_existing(candidates: list[Path]) -> str:
        for cand in candidates:
            try:
                if cand.is_file():
                    return str(cand)
            except OSError:
                continue
        return ""

    def locate(self, ffmpeg_path: str = "", ffprobe_path: str = "") -> None:
        candidates: list[Path] = []
        if ffmpeg_path:
            p = Path(ffmpeg_path)
            candidates.append(p)
            candidates.append(p / "ffmpeg.exe" if p.is_dir() else p.with_name("ffmpeg.exe"))
        for d in KNOWN_FFMPEG_DIRS:
            candidates.append(d / "ffmpeg.exe")
        if getattr(sys, "frozen", False):
            base_dir = Path(sys.executable).resolve().parent
        else:
            base_dir = Path(__file__).resolve().parent.parent
        project_bin = base_dir / "tools" / "ffmpeg" / "bin"
        candidates.append(project_bin / "ffmpeg.exe")
        which = shutil.which("ffmpeg")
        if which:
            candidates.append(Path(which))
        self.ffmpeg_path = self._first_existing(candidates)

        probe_candidates: list[Path] = []
        if ffprobe_path:
            probe_candidates.append(Path(ffprobe_path))
        if self.ffmpeg_path:
            probe_candidates.append(Path(self.ffmpeg_path).with_name("ffprobe.exe"))
        for d in KNOWN_FFMPEG_DIRS:
            probe_candidates.append(d / "ffprobe.exe")
        probe_candidates.append(project_bin / "ffprobe.exe")
        which_probe = shutil.which("ffprobe")
        if which_probe:
            probe_candidates.append(Path(which_probe))
        self.ffprobe_path = self._first_existing(probe_candidates)

    @property
    def is_ready(self) -> bool:
        return bool(self.ffmpeg_path and os.path.isfile(self.ffmpeg_path))

    @property
    def probe_ready(self) -> bool:
        return bool(self.ffprobe_path and os.path.isfile(self.ffprobe_path))

    def reset_cache(self) -> None:
        self._encoders = None
        self._filters = None
        self._version = None

    # ------------------------------------------------------------------ basics
    def run_capture(self, args: list[str], timeout: float = 30.0) -> tuple[int, str, str]:
        try:
            proc = subprocess.run(
                args,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=_CREATE_NO_WINDOW,
            )
            return proc.returncode, proc.stdout or "", proc.stderr or ""
        except subprocess.TimeoutExpired as exc:
            out = exc.stdout if isinstance(exc.stdout, str) else ""
            err = exc.stderr if isinstance(exc.stderr, str) else ""
            return 124, out, err or "执行超时"
        except OSError as exc:
            return 127, "", str(exc)

    def version(self) -> str:
        if self._version is not None:
            return self._version
        if not self.is_ready:
            self._version = ""
            return ""
        rc, out, _ = self.run_capture([self.ffmpeg_path, "-version"], timeout=15)
        if rc == 0 and out:
            self._version = out.strip().splitlines()[0]
        else:
            self._version = ""
        return self._version

    def encoders(self) -> set[str]:
        if self._encoders is not None:
            return self._encoders
        encs: set[str] = set()
        if self.is_ready:
            rc, out, _ = self.run_capture([self.ffmpeg_path, "-hide_banner", "-encoders"], timeout=20)
            if rc == 0:
                for line in out.splitlines():
                    stripped = line.strip()
                    if not stripped or stripped.startswith("-") or stripped.startswith("Encoders"):
                        continue
                    tokens = stripped.split()
                    if len(tokens) >= 2 and len(tokens[0]) >= 2:
                        encs.add(tokens[1])
        self._encoders = encs
        return encs

    def has_encoder(self, name: str) -> bool:
        return name in self.encoders()

    def filters(self) -> set[str]:
        if self._filters is not None:
            return self._filters
        found: set[str] = set()
        if self.is_ready:
            rc, out, _ = self.run_capture([self.ffmpeg_path, "-hide_banner", "-filters"], timeout=20)
            if rc == 0:
                for line in out.splitlines():
                    stripped = line.strip()
                    if not stripped or stripped.startswith("-") or stripped.startswith("Filters"):
                        continue
                    tokens = stripped.split()
                    if len(tokens) >= 2 and len(tokens[0]) >= 2:
                        found.add(tokens[1])
        self._filters = found
        return found

    def has_filter(self, name: str) -> bool:
        return name in self.filters()

    # ------------------------------------------------------------------ hardware
    def _test_encoder(self, encoder_name: str) -> bool:
        args = [
            self.ffmpeg_path, "-hide_banner", "-v", "error",
            "-f", "lavfi", "-i", "color=c=black:s=256x144:r=25:d=0.2",
            "-an", "-c:v", encoder_name, "-f", "null", "-",
        ]
        rc, _, err = self.run_capture(args, timeout=15)
        return rc == 0 and "error" not in err.lower()

    def detect_hw(self) -> list[str]:
        """Probe which hardware encoders actually work on this machine."""
        if not self.is_ready:
            self.hw_available = []
            return []
        encs = self.encoders()
        available: list[str] = []
        for mapping in HW_ENCODERS.values():
            for family in HW_FAMILY_ORDER:
                name = mapping.get(family)
                if not name or name in available:
                    continue
                if name not in encs:
                    continue
                if self._test_encoder(name):
                    available.append(name)
        self.hw_available = available
        return available

    def hw_desc(self) -> str:
        if not self.hw_available:
            return "未检测到可用硬件编码器，将使用软件编码"
        families = []
        if any(n.endswith("_nvenc") for n in self.hw_available):
            families.append("NVIDIA NVENC")
        if any(n.endswith("_amf") for n in self.hw_available):
            families.append("AMD AMF")
        if any(n.endswith("_qsv") for n in self.hw_available):
            families.append("Intel Quick Sync")
        return "、".join(families) + "（" + "、".join(self.hw_available) + "）"

    def pick_hw_encoder(self, codec_key: str) -> str:
        mapping = HW_ENCODERS.get(codec_key)
        if not mapping:
            return ""
        for family in HW_FAMILY_ORDER:
            name = mapping.get(family)
            if name and name in self.hw_available:
                return name
        return ""

    # ------------------------------------------------------------------ probe
    def probe(self, path: str) -> MediaInfo:
        if not path or not os.path.isfile(path):
            raise RuntimeError("文件不存在")
        if not self.probe_ready:
            raise RuntimeError("未找到 ffprobe，无法解析媒体文件")
        args = [
            self.ffprobe_path, "-v", "error", "-print_format", "json",
            "-show_format", "-show_streams", path,
        ]
        rc, out, err = self.run_capture(args, timeout=30)
        if rc != 0:
            message = (err or "").strip().splitlines()
            raise RuntimeError(message[-1] if message else "无法解析媒体文件")
        try:
            data = json.loads(out or "{}")
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"解析媒体信息失败: {exc}") from exc

        streams = data.get("streams") or []
        fmt = data.get("format") or {}

        video_streams = [
            s for s in streams
            if s.get("codec_type") == "video"
            and not ((s.get("disposition") or {}).get("attached_pic"))
        ]
        audio_streams = [s for s in streams if s.get("codec_type") == "audio"]

        kind = detect_kind_by_ext(path)
        if not kind:
            if video_streams:
                kind = "video"
            elif audio_streams:
                kind = "audio"

        v_stream = video_streams[0] if video_streams else None
        a_stream = audio_streams[0] if audio_streams else None

        duration = _safe_float(fmt.get("duration"))
        if duration <= 0 and v_stream:
            duration = _safe_float(v_stream.get("duration"))
        if duration <= 0 and a_stream:
            duration = _safe_float(a_stream.get("duration"))

        size = _safe_int(fmt.get("size"))
        if size <= 0:
            try:
                size = os.path.getsize(path)
            except OSError:
                size = 0

        fps = 0.0
        if v_stream:
            fps = _parse_fraction(v_stream.get("avg_frame_rate", "")) or _parse_fraction(v_stream.get("r_frame_rate", ""))

        info = MediaInfo(
            path=path,
            kind=kind,
            duration=duration,
            size=size,
            bitrate=_safe_int(fmt.get("bit_rate")),
            width=_safe_int(v_stream.get("width")) if v_stream else 0,
            height=_safe_int(v_stream.get("height")) if v_stream else 0,
            fps=fps,
            video_codec=(v_stream.get("codec_name") or "") if v_stream else "",
            audio_codec=(a_stream.get("codec_name") or "") if a_stream else "",
            sample_rate=_safe_int(a_stream.get("sample_rate")) if a_stream else 0,
            channels=_safe_int(a_stream.get("channels")) if a_stream else 0,
            has_video=bool(v_stream),
            has_audio=bool(a_stream),
            raw=data,
        )
        return info

    # ------------------------------------------------------------------ run
    def run_with_progress(
        self,
        args: list[str],
        duration: float,
        on_progress: Callable[[float, str, str], None],
        cancel_event: Optional[threading.Event] = None,
        on_log: Optional[Callable[[str], None]] = None,
    ) -> tuple[int, str, bool]:
        """Run ffmpeg, parsing '-progress pipe:1' output.

        Returns (returncode, stderr_tail, canceled).
        on_progress(percent, speed_text, eta_text); percent is -1 when unknown.
        """
        try:
            proc = subprocess.Popen(
                args,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=_CREATE_NO_WINDOW,
            )
        except OSError as exc:
            return 127, str(exc), False

        tail: collections.deque[str] = collections.deque(maxlen=40)

        def read_stderr() -> None:
            try:
                if proc.stderr is None:
                    return
                for line in proc.stderr:
                    line = line.rstrip()
                    if line:
                        tail.append(line)
                        if on_log is not None:
                            try:
                                on_log(line)
                            except Exception:
                                pass
            except Exception:
                pass

        def watch_cancel() -> None:
            if cancel_event is None:
                return
            cancel_event.wait()
            if proc.poll() is not None:
                return
            try:
                proc.terminate()
            except Exception:
                pass
            for _ in range(20):
                if proc.poll() is not None:
                    return
                time.sleep(0.1)
            try:
                proc.kill()
            except Exception:
                pass

        err_thread = threading.Thread(target=read_stderr, daemon=True)
        err_thread.start()
        cancel_thread = threading.Thread(target=watch_cancel, daemon=True)
        cancel_thread.start()

        out_time_us = 0
        speed_text = ""
        try:
            if proc.stdout is not None:
                for raw in proc.stdout:
                    line = raw.strip()
                    if "=" not in line:
                        continue
                    key, value = line.split("=", 1)
                    if key in ("out_time_us", "out_time_ms"):
                        try:
                            out_time_us = int(value)
                        except ValueError:
                            pass
                    elif key == "speed":
                        speed_text = value.strip()
                    elif key == "progress":
                        pct = _calc_percent(out_time_us, duration)
                        eta = _calc_eta(pct, duration, speed_text)
                        shown_speed = "" if speed_text in ("", "N/A") else speed_text
                        try:
                            on_progress(pct, shown_speed, eta)
                        except Exception:
                            pass
        except Exception:
            pass

        returncode = proc.wait()
        err_thread.join(timeout=2.0)
        canceled = cancel_event is not None and cancel_event.is_set()
        tail_text = "\n".join(tail)
        if returncode == 0 and not canceled:
            try:
                on_progress(100.0, "", "00:00")
            except Exception:
                pass
        return returncode, tail_text, canceled
