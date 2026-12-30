"""Background workers and queue controllers built on QThread."""

from __future__ import annotations

import os
import shutil
import tempfile
import threading
import time
from typing import Callable, Optional

from PySide6.QtCore import QObject, QThread, Signal

from audio_tools import (
    AudioExportRequest,
    AudioToolCancelled,
    AudioToolError,
    audio_duration,
    build_audio_export_args,
    build_replace_video_args,
    verify_audio_decodes,
    verify_audio_output,
    verify_replaced_video,
    video_duration,
)
from command_builder import CommandPlan, plan_convert
from ffmpeg_tools import FFmpegTools
from image_convert import convert_image
from models import ConvertOptions, Job, JobStatus
from paths import ensure_temp_dir


def _format_error(tail: str) -> str:
    lines = [line.strip() for line in (tail or "").splitlines() if line.strip()]
    if not lines:
        return "转换失败（未知错误）"
    return "\n".join(lines[-6:])[:1200]


def execute_plan(
    plan: CommandPlan,
    tools: FFmpegTools,
    cancel_event: threading.Event,
    on_progress: Callable[[float, str, str], None],
    on_log: Optional[Callable[[str], None]] = None,
) -> tuple[int, str, bool]:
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
    return tools.run_with_progress(plan.args, plan.duration, on_progress, cancel_event, on_log)


def _cleanup_temp_files(plan: CommandPlan) -> None:
    for path in plan.temp_files:
        try:
            if os.path.isfile(path):
                os.remove(path)
        except OSError:
            pass


def _cleanup_plan(plan: CommandPlan, success: bool) -> None:
    _cleanup_temp_files(plan)
    try:
        if success:
            if plan.actual_output_path != plan.output_path and os.path.isfile(plan.actual_output_path):
                os.replace(plan.actual_output_path, plan.output_path)
        else:
            actual = plan.actual_output_path
            if os.path.isfile(actual) and os.path.abspath(actual) != os.path.abspath(plan.input_path):
                os.remove(actual)
    except OSError:
        pass


class PlanWorker(QThread):
    """Runs a single prebuilt CommandPlan (used by merge / gif / frame pages)."""

    progress = Signal(float, str, str)
    log = Signal(str)
    succeeded = Signal(str)
    failed = Signal(str)
    canceled = Signal()

    def __init__(self, plan: CommandPlan, tools: FFmpegTools, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.plan = plan
        self.tools = tools
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:  # noqa: D401
        plan = self.plan
        rc, tail, canceled = execute_plan(
            plan,
            self.tools,
            self._cancel_event,
            lambda pct, speed, eta: self.progress.emit(pct, speed, eta),
            lambda line: self.log.emit(line),
        )
        if canceled:
            _cleanup_plan(plan, False)
            self.canceled.emit()
            return
        if rc != 0:
            _cleanup_plan(plan, False)
            self.failed.emit(_format_error(tail))
            return
        _cleanup_plan(plan, True)
        self.succeeded.emit(plan.output_path)


class ConvertJobWorker(QThread):
    """Runs one conversion queue job with hardware-acceleration fallback."""

    progress = Signal(str, float, str, str)
    log = Signal(str, str)
    completed = Signal(str, str)
    skipped = Signal(str, str)
    failed = Signal(str, str)
    canceled = Signal(str)

    def __init__(self, job: Job, tools: FFmpegTools, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.job = job
        self.tools = tools
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def _emit_progress(self, job_id: str, pct: float, speed: str, eta: str) -> None:
        self.progress.emit(job_id, pct, speed, eta)

    def run(self) -> None:  # noqa: D401
        job = self.job
        job_id = job.id
        temp_dir = str(ensure_temp_dir() / f"job_{job_id}")

        try:
            if job.info is None:
                job.info = self.tools.probe(job.input_path)
            if not job.info.has_video and not job.info.has_audio and job.info.kind != "image":
                raise RuntimeError("文件中没有可转换的音视频或图片流")
            plan = plan_convert(job.input_path, job.options, job.info, self.tools, temp_dir)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(job_id, str(exc))
            return

        if plan.extra.get("skip"):
            _cleanup_temp_files(plan)
            self.skipped.emit(job_id, plan.output_path)
            return

        def progress_cb(pct: float, speed: str, eta: str) -> None:
            self._emit_progress(job_id, pct, speed, eta)

        def log_cb(line: str) -> None:
            self.log.emit(job_id, line)

        rc, tail, canceled = execute_plan(plan, self.tools, self._cancel_event, progress_cb, log_cb)
        note = str(plan.extra.get("note") or "")

        if canceled:
            _cleanup_plan(plan, False)
            self.canceled.emit(job_id)
            return

        if rc != 0 and plan.extra.get("hw_used") and not self._cancel_event.is_set():
            _cleanup_plan(plan, False)
            retry_options: ConvertOptions = job.options.copy()
            retry_options.hw_accel = False
            try:
                plan = plan_convert(job.input_path, retry_options, job.info, self.tools, temp_dir)
            except Exception as exc:  # noqa: BLE001
                self.failed.emit(job_id, str(exc))
                return
            if plan.extra.get("skip"):
                _cleanup_temp_files(plan)
                self.skipped.emit(job_id, plan.output_path)
                return
            self.log.emit(job_id, "硬件编码失败，已自动回退软件编码重试")
            rc, tail, canceled = execute_plan(plan, self.tools, self._cancel_event, progress_cb, log_cb)
            note = (str(plan.extra.get("note") or "") + "（硬件编码失败，已回退软件编码）").strip()
            if canceled:
                _cleanup_plan(plan, False)
                self.canceled.emit(job_id)
                return

        if rc != 0:
            _cleanup_plan(plan, False)
            message = _format_error(tail)
            if note:
                message = f"{message}\n{note}"
            self.failed.emit(job_id, message)
            return

        _cleanup_plan(plan, True)
        self.completed.emit(job_id, plan.output_path)


class QueueController(QObject):
    """Owns the conversion job list and schedules workers with a concurrency limit."""

    jobs_changed = Signal()
    job_updated = Signal(str)
    overall_changed = Signal()
    all_finished = Signal()

    def __init__(self, tools: FFmpegTools, settings, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.tools = tools
        self.settings = settings
        self.jobs: list[Job] = []
        self._running: dict[str, ConvertJobWorker] = {}
        self._active = False

    # ----------------------------------------------------------- queries
    def find_job(self, job_id: str) -> Optional[Job]:
        for job in self.jobs:
            if job.id == job_id:
                return job
        return None

    def is_running(self) -> bool:
        return bool(self._running)

    def is_active(self) -> bool:
        return self._active

    def has_waiting(self) -> bool:
        return any(job.status == JobStatus.WAITING for job in self.jobs)

    def overall(self) -> tuple[int, int, float]:
        total = len(self.jobs)
        finished = 0
        progress_sum = 0.0
        for job in self.jobs:
            if job.status in (JobStatus.DONE, JobStatus.SKIPPED, JobStatus.FAILED, JobStatus.CANCELED):
                finished += 1
                progress_sum += 100.0
            elif job.status == JobStatus.RUNNING:
                progress_sum += max(0.0, min(100.0, job.progress))
        percent = progress_sum / total if total else 0.0
        return finished, total, percent

    def _concurrency(self) -> int:
        try:
            value = int(self.settings.get("concurrency", 1))
        except (TypeError, ValueError):
            value = 1
        return max(1, min(3, value))

    # ----------------------------------------------------------- mutations
    def add_job(self, job: Job) -> None:
        self.jobs.append(job)
        self.jobs_changed.emit()
        self.overall_changed.emit()

    def remove_job(self, job_id: str) -> bool:
        if job_id in self._running:
            return False
        for idx, job in enumerate(self.jobs):
            if job.id == job_id:
                del self.jobs[idx]
                self.jobs_changed.emit()
                self.overall_changed.emit()
                return True
        return False

    def clear(self) -> None:
        for worker in list(self._running.values()):
            worker.cancel()
        self.jobs = []
        self.jobs_changed.emit()
        self.overall_changed.emit()

    def cancel_job(self, job_id: str) -> None:
        worker = self._running.get(job_id)
        if worker is not None:
            worker.cancel()

    def cancel_all(self) -> None:
        for worker in list(self._running.values()):
            worker.cancel()

    # ----------------------------------------------------------- scheduling
    def start(self) -> bool:
        if self._active:
            return False
        if not self.has_waiting():
            return False
        self._active = True
        self._pump()
        return True

    def shutdown(self) -> None:
        self.cancel_all()
        for worker in list(self._running.values()):
            worker.wait(4000)
        self._running.clear()

    def _pump(self) -> None:
        if not self._active:
            return
        concurrency = self._concurrency()
        while len(self._running) < concurrency:
            next_job = None
            for job in self.jobs:
                if job.status == JobStatus.WAITING:
                    next_job = job
                    break
            if next_job is None:
                break
            self._start_job(next_job)

        if not self._running:
            waiting = any(job.status == JobStatus.WAITING for job in self.jobs)
            if not waiting:
                self._active = False
                self.all_finished.emit()

    def _start_job(self, job: Job) -> None:
        job.status = JobStatus.RUNNING
        job.progress = 0.0
        job.speed = ""
        job.eta = ""
        job.error = ""
        job.output_path = ""
        worker = ConvertJobWorker(job, self.tools)
        worker.progress.connect(self._on_progress)
        worker.log.connect(self._on_log)
        worker.completed.connect(self._on_completed)
        worker.skipped.connect(self._on_skipped)
        worker.failed.connect(self._on_failed)
        worker.canceled.connect(self._on_canceled)
        self._running[job.id] = worker
        self.job_updated.emit(job.id)
        self.overall_changed.emit()
        worker.start()

    def _detach_worker(self, job_id: str) -> None:
        worker = self._running.pop(job_id, None)
        if worker is not None:
            worker.wait(600)

    def _on_progress(self, job_id: str, pct: float, speed: str, eta: str) -> None:
        job = self.find_job(job_id)
        if job is None:
            return
        job.progress = max(-1.0, min(100.0, float(pct)))
        job.speed = speed or ""
        job.eta = eta or ""
        self.job_updated.emit(job_id)
        self.overall_changed.emit()

    def _on_log(self, job_id: str, line: str) -> None:
        job = self.find_job(job_id)
        if job is None:
            return
        # keep only the tail of stderr in job.error temporarily? Use a dedicated attribute if present.
        existing = getattr(job, "_log_tail", "")
        lines = (existing + "\n" + line).strip().splitlines()
        setattr(job, "_log_tail", "\n".join(lines[-20:]))

    def _on_completed(self, job_id: str, output_path: str) -> None:
        job = self.find_job(job_id)
        if job is not None:
            job.status = JobStatus.DONE
            job.progress = 100.0
            job.output_path = output_path
            job.speed = ""
            job.eta = ""
            self.job_updated.emit(job_id)
        self._detach_worker(job_id)
        self.overall_changed.emit()
        self._pump()

    def _on_skipped(self, job_id: str, output_path: str) -> None:
        job = self.find_job(job_id)
        if job is not None:
            job.status = JobStatus.SKIPPED
            job.progress = 100.0
            job.output_path = output_path
            job.error = "输出文件已存在，已跳过"
            self.job_updated.emit(job_id)
        self._detach_worker(job_id)
        self.overall_changed.emit()
        self._pump()

    def _on_failed(self, job_id: str, message: str) -> None:
        job = self.find_job(job_id)
        if job is not None:
            job.status = JobStatus.FAILED
            job.error = message
            job.speed = ""
            job.eta = ""
            self.job_updated.emit(job_id)
        self._detach_worker(job_id)
        self.overall_changed.emit()
        self._pump()

    def _on_canceled(self, job_id: str) -> None:
        job = self.find_job(job_id)
        if job is not None:
            job.status = JobStatus.CANCELED
            job.speed = ""
            job.eta = ""
            job.error = "已取消"
            self.job_updated.emit(job_id)
        self._detach_worker(job_id)
        self.overall_changed.emit()
        self._pump()


class ProbeWorker(QThread):
    """Probe media info in the background so adding many files never freezes the UI."""

    probed = Signal(str, object)
    finished_all = Signal()

    def __init__(self, tools: FFmpegTools, jobs: list[Job], parent: Optional[QObject] = None):
        super().__init__(parent)
        self.tools = tools
        self.jobs = list(jobs)
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:  # noqa: D401
        for job in self.jobs:
            if self._cancel:
                break
            try:
                info = self.tools.probe(job.input_path)
            except Exception:
                info = None
            if self._cancel:
                break
            self.probed.emit(job.id, info)
        self.finished_all.emit()


class CallableWorker(QThread):
    """Runs an arbitrary callable(cancel_event) in a background thread."""

    succeeded = Signal(object)
    failed = Signal(str)
    canceled = Signal()

    def __init__(self, fn: Callable[[threading.Event], object], parent: Optional[QObject] = None):
        super().__init__(parent)
        self._fn = fn
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:  # noqa: D401
        try:
            result = self._fn(self._cancel_event)
        except AudioToolCancelled:
            self.canceled.emit()
            return
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))
            return
        self.succeeded.emit(result)


class AudioExportWorker(QThread):
    """Two-stage lossless audio export / video soundtrack replacement with verification."""

    progress = Signal(float)
    status = Signal(str)
    succeeded = Signal(list)
    failed = Signal(str)
    canceled = Signal()

    def __init__(self, tools: FFmpegTools, request: AudioExportRequest, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.tools = tools
        self.request = request
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def _emit_progress(self, span: tuple[float, float], pct: float) -> None:
        value = 0.0 if pct is None or pct < 0 else max(0.0, min(100.0, float(pct)))
        lo, hi = span
        self.progress.emit(lo + (hi - lo) * value / 100.0)

    def run(self) -> None:  # noqa: D401
        req = self.request
        tools = self.tools
        has_video = bool(req.video_output_path and req.video_info)
        audio_final = req.audio_output_path
        stage_codec = (req.replace_audio_codec or "flac") if has_video else req.audio_codec
        stage_ext = "m4a" if stage_codec == "alac" else stage_codec
        anchor = req.video_output_path if has_video else (audio_final or req.source_info.path)
        staging_parent = os.path.dirname(anchor) or "."
        staging = ""
        moved: list[tuple[str, str, bool]] = []
        try:
            os.makedirs(staging_parent, exist_ok=True)
            staging = tempfile.mkdtemp(prefix=".audio-export-", dir=staging_parent)
            staged_audio = os.path.join(staging, f"audio.{stage_ext}")
            staged_video = os.path.join(
                staging, "video." + os.path.splitext(req.video_output_path)[1].lstrip(".") if has_video else "video.mkv"
            )

            self.status.emit("正在转换音频…")
            source_duration = audio_duration(req.source_info) or 0.0
            args = build_audio_export_args(
                tools, req.source_info.path, req.settings, req.gain_db, stage_codec, staged_audio,
            )
            span = (0.0, 58.0) if has_video else (0.0, 90.0)
            rc, tail, canceled = tools.run_with_progress(
                args, source_duration,
                lambda pct, speed, eta: self._emit_progress(span, pct),
                self._cancel_event,
            )
            if canceled:
                raise AudioToolCancelled()
            if rc != 0:
                raise AudioToolError(tail.strip()[-1800:] or f"FFmpeg 退出代码 {rc}。")

            self.status.emit("正在核对成品音轨规格…")
            verify_audio_output(tools, staged_audio, req.settings, req.source_info, stage_codec)
            files: list[tuple[str, str]] = []
            if audio_final:
                files.append((staged_audio, audio_final))

            if has_video:
                self.status.emit("正在封装视频与新音轨…")
                vid_duration = video_duration(req.video_info) or 0.0
                args = build_replace_video_args(
                    tools, req.video_info.path, staged_audio, req.settings, req.video_info,
                    staged_video, req.offset_ms, req.trim, audio_codec=stage_codec,
                )
                rc, tail, canceled = tools.run_with_progress(
                    args, vid_duration,
                    lambda pct, speed, eta: self._emit_progress((60.0, 95.0), pct),
                    self._cancel_event,
                )
                if canceled:
                    raise AudioToolCancelled()
                if rc != 0:
                    raise AudioToolError(tail.strip()[-1800:] or f"FFmpeg 退出代码 {rc}。")
                self.status.emit("正在核对成品视频与音轨…")
                verify_replaced_video(
                    tools, staged_video, req.settings, req.source_info, req.video_info, audio_codec=stage_codec
                )
                verify_audio_decodes(tools, staged_video, self._cancel_event)
                files.append((staged_video, req.video_output_path))
            else:
                verify_audio_decodes(tools, staged_audio, self._cancel_event)

            if self._cancel_event.is_set():
                raise AudioToolCancelled()
            for temp_path, destination in files:
                existed = os.path.exists(destination)
                os.replace(temp_path, destination)
                moved.append((temp_path, destination, existed))
            self.progress.emit(100.0)
            self.succeeded.emit([destination for _, destination, _ in moved])
        except AudioToolCancelled:
            self._rollback(moved)
            self.canceled.emit()
        except Exception as exc:  # noqa: BLE001
            self._rollback(moved)
            self.failed.emit(str(exc))
        finally:
            if staging and os.path.isdir(staging):
                shutil.rmtree(staging, ignore_errors=True)

    @staticmethod
    def _rollback(moved: list[tuple[str, str, bool]]) -> None:
        for _temp, destination, existed in reversed(moved):
            if not existed and os.path.exists(destination):
                try:
                    os.remove(destination)
                except OSError:
                    pass


class PlanRunController(QObject):
    """UI-friendly wrapper around SequentialPlansRunner used by tool pages."""

    busyChanged = Signal(bool)
    progressChanged = Signal(float)
    statusChanged = Signal(str, bool)
    outputAvailable = Signal(str)
    finished = Signal(int, int, bool)

    def __init__(self, tools: FFmpegTools, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.tools = tools
        self._runner: Optional[SequentialPlansRunner] = None
        self._prefix = ""
        self._ok = 0
        self._fail = 0
        self._fail_msgs: list[str] = []
        self._canceled = False

    def is_busy(self) -> bool:
        return self._runner is not None and self._runner.is_running

    def start(self, plans: list[CommandPlan], prefix: str = "处理中") -> bool:
        if self.is_busy():
            return False
        self._prefix = prefix
        self._ok = 0
        self._fail = 0
        self._fail_msgs = []
        self._canceled = False
        runner = SequentialPlansRunner(self.tools, plans, self)
        self._runner = runner
        runner.progress.connect(self._on_progress)
        runner.itemStarted.connect(self._on_item_started)
        runner.itemFinished.connect(self._on_item_finished)
        runner.allFinished.connect(self._on_all_finished)
        self.busyChanged.emit(True)
        self.progressChanged.emit(0.0)
        self.statusChanged.emit(f"{prefix}…", False)
        runner.start()
        return True

    def cancel(self) -> None:
        if self._runner is not None and self._runner.is_running:
            self._runner.cancel()
            self.statusChanged.emit("正在取消…", False)

    def shutdown(self) -> None:
        if self._runner is not None:
            self._runner.shutdown()

    def _on_progress(self, pct: float, speed: str, eta: str) -> None:
        self.progressChanged.emit(pct)
        if pct >= 0:
            text = f"{self._prefix}  {pct:.0f}%"
            if speed:
                text += f" · {speed}"
            if eta and eta not in ("00:00", "--:--"):
                text += f" · 剩余 {eta}"
            self.statusChanged.emit(text, False)

    def _on_item_started(self, idx: int, total: int, name: str) -> None:
        self._prefix = f"({idx + 1}/{total}) {name}"
        self.statusChanged.emit(f"{self._prefix}  处理中…", False)
        self.progressChanged.emit(0.0)

    def _on_item_finished(self, idx: int, total: int, ok: bool, output: str, message: str) -> None:
        if ok:
            self._ok += 1
            if output:
                self.outputAvailable.emit(os.path.dirname(output))
        else:
            if message == "已取消":
                self._canceled = True
            else:
                self._fail_msgs.append(message)

    def _on_all_finished(self, ok: int, fail: int) -> None:
        runner = self._runner
        self._runner = None
        if runner is not None:
            runner.deleteLater()
        self.busyChanged.emit(False)
        if fail == 0 and ok > 0:
            self.progressChanged.emit(100.0)
            self.statusChanged.emit(f"全部完成：成功处理 {ok} 个", False)
        elif ok == 0 and self._canceled:
            self.statusChanged.emit("已取消", False)
        elif ok == 0:
            last = self._fail_msgs[-1].strip() if self._fail_msgs else ""
            first_line = last.splitlines()[0] if last else "未知错误"
            self.statusChanged.emit(f"失败：{first_line}", True)
        elif self._canceled:
            self.statusChanged.emit(f"已取消（已完成 {ok} 个）", False)
        else:
            self.statusChanged.emit(f"部分完成：成功 {ok} 个，失败 {fail} 个", True)
        self.finished.emit(ok, fail, self._canceled)


class SequentialPlansRunner(QObject):
    """Runs a list of CommandPlans one after another (GIF / frame / merge pages)."""

    progress = Signal(float, str, str)
    log = Signal(str)
    itemStarted = Signal(int, int, str)
    itemFinished = Signal(int, int, bool, str, str)
    allFinished = Signal(int, int)

    def __init__(self, tools: FFmpegTools, plans: list[CommandPlan], parent: Optional[QObject] = None):
        super().__init__(parent)
        self.tools = tools
        self.plans = list(plans)
        self._index = -1
        self._worker: Optional[PlanWorker] = None
        self._ok = 0
        self._fail = 0
        self._cancelled = False
        self._running = False

    @property
    def is_running(self) -> bool:
        return self._running

    def start(self) -> None:
        if self._running:
            return
        if not self.plans:
            self.allFinished.emit(0, 0)
            return
        self._running = True
        self._ok = 0
        self._fail = 0
        self._index = -1
        self._cancelled = False
        self._run_next()

    def cancel(self) -> None:
        self._cancelled = True
        if self._worker is not None:
            self._worker.cancel()

    def shutdown(self) -> None:
        self.cancel()
        if self._worker is not None:
            self._worker.wait(4000)

    def _run_next(self) -> None:
        self._index += 1
        if self._cancelled or self._index >= len(self.plans):
            self._running = False
            self.allFinished.emit(self._ok, self._fail)
            return
        plan = self.plans[self._index]
        total = len(self.plans)
        worker = PlanWorker(plan, self.tools)
        worker.progress.connect(self.progress.emit)
        worker.log.connect(self.log.emit)
        worker.succeeded.connect(self._on_success)
        worker.failed.connect(self._on_failed)
        worker.canceled.connect(self._on_canceled)
        self._worker = worker
        self.itemStarted.emit(self._index, total, os.path.basename(plan.input_path))
        worker.start()

    def _after_worker(self) -> None:
        worker = self._worker
        self._worker = None
        if worker is not None:
            worker.wait(600)
        self._run_next()

    def _on_success(self, output_path: str) -> None:
        idx = self._index
        total = len(self.plans)
        self._ok += 1
        self.itemFinished.emit(idx, total, True, output_path, "")
        self._after_worker()

    def _on_failed(self, message: str) -> None:
        idx = self._index
        total = len(self.plans)
        self._fail += 1
        output = self.plans[idx].output_path if 0 <= idx < len(self.plans) else ""
        self.itemFinished.emit(idx, total, False, output, message)
        self._after_worker()

    def _on_canceled(self) -> None:
        idx = self._index
        total = len(self.plans)
        self.itemFinished.emit(idx, total, False, "", "已取消")
        self._after_worker()
