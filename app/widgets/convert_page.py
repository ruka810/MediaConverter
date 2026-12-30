"""Main conversion page: queue, parameter panel, progress and controls."""

from __future__ import annotations

import os
from typing import Optional

from PySide6.QtCore import QUrl, Qt, QTimer
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from formats import ALL_FORMATS, ALL_MEDIA_EXTENSIONS, KIND_LABELS
from icons import apply_icon
from models import Job, JobStatus, MediaInfo, STATUS_TEXT
from presets import PresetStore
from tasks import ProbeWorker, QueueController
from widgets.common import ComboBox, Divider
from widgets.drop_area import DropArea
from widgets.info_dialog import InfoDialog
from widgets.param_panel import ParamPanel
from widgets.queue_table import QueueTable

MEDIA_FILTER = (
    "媒体文件 (" + " ".join("*" + ext for ext in sorted(ALL_MEDIA_EXTENSIONS)) + ");;所有文件 (*.*)"
)


class ConvertPage(QWidget):
    def __init__(
        self,
        tools,
        settings,
        preset_store: PresetStore,
        theme: str = "dark",
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.tools = tools
        self.settings = settings
        self.preset_store = preset_store
        self.theme = theme
        self._last_output_dir = ""
        self._probe_worker: Optional[ProbeWorker] = None
        self._queue_sig = None
        self._layout_timer = QTimer(self)
        self._layout_timer.setSingleShot(True)
        self._layout_timer.setInterval(400)
        self._layout_timer.timeout.connect(self._save_layout)

        self.controller = QueueController(tools, settings, self)
        self.controller.jobs_changed.connect(self._on_jobs_changed)
        self.controller.job_updated.connect(self._on_job_updated)
        self.controller.overall_changed.connect(self._update_overall)
        self.controller.all_finished.connect(self._on_all_finished)

        self._build_ui()
        self._install_shortcuts()
        self._refresh_queue_combo()
        self._update_overall()

    # ================================================================== UI
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        header = QVBoxLayout()
        header.setSpacing(2)
        title = QLabel("格式转换")
        title.setProperty("role", "pageTitle")
        subtitle = QLabel("拖入视频 / 音频 / 图片文件，在左右可拖动分区中设置格式与参数，批量转换")
        subtitle.setProperty("role", "pageSub")
        header.addWidget(title)
        header.addWidget(subtitle)
        root.addLayout(header)

        self.panel = ParamPanel(self.tools, self.settings, self.preset_store, theme=self.theme)
        self.panel.optionsChanged.connect(self._on_options_changed)

        # ---------------- Photoshop-style resizable panes (drag the borders)
        self.body_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.body_splitter.setChildrenCollapsible(False)
        self.body_splitter.setHandleWidth(8)

        self.left_splitter = QSplitter(Qt.Orientation.Vertical)
        self.left_splitter.setChildrenCollapsible(False)
        self.left_splitter.setHandleWidth(8)

        file_dock = QWidget()
        file_layout = QVBoxLayout(file_dock)
        file_layout.setContentsMargins(0, 0, 0, 0)
        file_layout.setSpacing(8)

        self.drop_area = DropArea(
            title="拖拽文件或文件夹到此处，或点击选择文件",
            subtitle="支持 MP4 / MKV / MP3 / WAV / FLAC / JPG / PNG 等 40+ 种音视频与图片格式，可一次添加多个文件",
            compact=True,
            theme=self.theme,
        )
        self.drop_area.setMaximumHeight(84)
        self.drop_area.filesDropped.connect(self.add_paths)
        self.drop_area.clicked.connect(self._choose_files)
        file_layout.addWidget(self.drop_area)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)
        self.add_files_btn = self._make_tool_btn("添加文件", "plus", self._choose_files)
        self.add_folder_btn = self._make_tool_btn("添加文件夹", "folder", self._choose_folder)
        self.remove_btn = self._make_tool_btn("移除选中", "trash", self._remove_selected)
        self.clear_btn = self._make_tool_btn("清空队列", "close", self._clear_queue)
        self.info_btn = self._make_tool_btn("文件信息", "info", self._show_selected_info)
        for btn in (self.add_files_btn, self.add_folder_btn, self.remove_btn, self.clear_btn, self.info_btn):
            toolbar.addWidget(btn)
        toolbar.addStretch(1)
        file_layout.addLayout(toolbar)

        queue_row = QHBoxLayout()
        queue_row.setSpacing(8)
        self.queue_combo = ComboBox()
        self.queue_combo.setMinimumWidth(160)
        self.queue_combo.setToolTip("文件队列快速跳转：文件较多时可从此下拉列表选择并定位")
        self.queue_combo.activated.connect(self._on_queue_combo_activated)
        queue_row.addWidget(self.queue_combo, 1)
        self.hint_label = QLabel("")
        self.hint_label.setProperty("role", "muted")
        queue_row.addWidget(self.hint_label)
        self.clear_done_btn = QPushButton("清空已完成")
        self.clear_done_btn.setProperty("role", "ghost")
        self.clear_done_btn.setToolTip("移除已完成 / 已跳过 / 失败 / 已取消的任务")
        self.clear_done_btn.clicked.connect(self._clear_finished)
        queue_row.addWidget(self.clear_done_btn)
        file_layout.addLayout(queue_row)

        self.table = QueueTable(theme=self.theme)
        self.table.setMinimumHeight(96)
        self.table.removeRequested.connect(self._remove_job)
        self.table.infoRequested.connect(self._show_info)
        self.table.openOutputRequested.connect(self._open_output_for)
        self.table.openFileRequested.connect(self._open_output_file)
        self.table.retryRequested.connect(self._retry_job)
        self.table.overrideFormatRequested.connect(self._override_format)
        self.table.logRequested.connect(self._show_log)
        self.table.itemSelectionChanged.connect(self._update_toolbar_state)
        file_layout.addWidget(self.table, 1)

        format_scroll = QScrollArea()
        format_scroll.setWidgetResizable(True)
        format_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        format_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        format_scroll.setWidget(self.panel.left_dock)

        self.left_splitter.addWidget(file_dock)
        self.left_splitter.addWidget(format_scroll)
        self.left_splitter.setStretchFactor(0, 1)
        self.left_splitter.setStretchFactor(1, 1)
        self.left_splitter.setSizes([260, 430])

        self.body_splitter.addWidget(self.left_splitter)
        self.body_splitter.addWidget(self.panel.right_scroll)
        self.body_splitter.setStretchFactor(0, 1)
        self.body_splitter.setStretchFactor(1, 1)
        self.body_splitter.setSizes([650, 600])
        self._restore_layout()
        self.body_splitter.splitterMoved.connect(lambda *_: self._layout_timer.start())
        self.left_splitter.splitterMoved.connect(lambda *_: self._layout_timer.start())
        root.addWidget(self.body_splitter, 1)

        # ---------------- bottom action bar
        bottom = QHBoxLayout()
        bottom.setSpacing(10)
        self.overall_bar = QProgressBar()
        self.overall_bar.setTextVisible(False)
        self.overall_bar.setFixedHeight(10)
        self.overall_bar.setRange(0, 100)
        self.overall_bar.setValue(0)
        self.overall_bar.setMinimumWidth(140)
        bottom.addWidget(self.overall_bar, 1)
        self.overall_label = QLabel("0 / 0")
        self.overall_label.setProperty("role", "muted")
        self.overall_label.setMinimumWidth(120)
        bottom.addWidget(self.overall_label)
        self.open_output_btn = QPushButton("打开输出目录")
        apply_icon(self.open_output_btn, "folder", 16, self.theme)
        self.open_output_btn.clicked.connect(self._open_output_dir)
        bottom.addWidget(self.open_output_btn)
        self.cancel_btn = QPushButton("取消全部")
        self.cancel_btn.setProperty("role", "danger")
        apply_icon(self.cancel_btn, "stop", 15, self.theme, "danger")
        self.cancel_btn.clicked.connect(self._cancel_all)
        self.cancel_btn.setEnabled(False)
        bottom.addWidget(self.cancel_btn)
        self.start_btn = QPushButton("开始转换")
        self.start_btn.setProperty("role", "primary")
        apply_icon(self.start_btn, "play", 16, self.theme, "on_accent")
        self.start_btn.clicked.connect(self._start_all)
        self.start_btn.setMinimumWidth(120)
        bottom.addWidget(self.start_btn)
        root.addLayout(bottom)

    def _make_tool_btn(self, text: str, icon_name: str, handler) -> QPushButton:
        btn = QPushButton(text)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        apply_icon(btn, icon_name, 15, self.theme, "muted")
        btn.clicked.connect(handler)
        return btn

    def _install_shortcuts(self) -> None:
        context = Qt.ShortcutContext.WidgetWithChildrenShortcut
        QShortcut(QKeySequence("Ctrl+O"), self, activated=self._choose_files).setContext(context)
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self._start_all).setContext(context)
        QShortcut(QKeySequence("Ctrl+Enter"), self, activated=self._start_all).setContext(context)
        QShortcut(QKeySequence("Delete"), self, activated=self._remove_selected).setContext(context)

    # ================================================================== file adding
    def _choose_files(self) -> None:
        start_dir = os.path.dirname(self.controller.jobs[-1].input_path) if self.controller.jobs else ""
        paths, _ = QFileDialog.getOpenFileNames(self, "选择媒体文件", start_dir, MEDIA_FILTER)
        if paths:
            self.add_paths(paths)

    def _choose_folder(self) -> None:
        start_dir = os.path.dirname(self.controller.jobs[-1].input_path) if self.controller.jobs else ""
        folder = QFileDialog.getExistingDirectory(self, "选择文件夹", start_dir)
        if folder:
            self.add_paths([folder])

    def add_paths(self, paths: list[str]) -> None:
        files: list[str] = []
        for path in paths:
            if os.path.isdir(path):
                for root, dirs, names in os.walk(path):
                    dirs[:] = sorted(d for d in dirs if not d.startswith("."))
                    for name in sorted(names):
                        if os.path.splitext(name)[1].lower() in ALL_MEDIA_EXTENSIONS:
                            files.append(os.path.join(root, name))
            elif os.path.isfile(path):
                files.append(path)

        existing = {
            os.path.normcase(os.path.abspath(job.input_path))
            for job in self.controller.jobs
            if job.status in (JobStatus.WAITING, JobStatus.RUNNING)
        }
        options_snapshot = self.panel.options()
        added = 0
        ignored = 0
        duplicates = 0
        new_jobs: list[Job] = []
        for path in files:
            ext = os.path.splitext(path)[1].lower()
            if ext not in ALL_MEDIA_EXTENSIONS:
                ignored += 1
                continue
            key = os.path.normcase(os.path.abspath(path))
            if key in existing:
                duplicates += 1
                continue
            existing.add(key)
            job = Job(input_path=path, info=None, options=options_snapshot.copy())
            self.controller.add_job(job)
            new_jobs.append(job)
            added += 1

        if added == 0 and files:
            QMessageBox.information(self, "添加文件", "未找到支持的音视频或图片文件。")
        bits = []
        if added:
            bits.append(f"已添加 {added} 个文件，后台解析中")
        if duplicates:
            bits.append(f"跳过重复 {duplicates} 个")
        if ignored:
            bits.append(f"忽略不支持的文件 {ignored} 个")
        if bits:
            self.hint_label.setText(" · ".join(bits))
        if new_jobs:
            self._start_probe(new_jobs)

    def _start_probe(self, jobs: list[Job]) -> None:
        if not jobs:
            return
        if self._probe_worker is not None:
            self._probe_worker.cancel()
            self._probe_worker.wait(800)
            try:
                self._probe_worker.deleteLater()
            except Exception:
                pass
            self._probe_worker = None
        worker = ProbeWorker(self.tools, jobs, self)
        worker.probed.connect(self._on_job_probed)
        worker.finished_all.connect(lambda w=worker: self._on_probe_done(w))
        self._probe_worker = worker
        worker.start()

    def _on_job_probed(self, job_id: str, info) -> None:
        job = self.controller.find_job(job_id)
        if job is None or info is None or job.info is not None:
            return
        job.info = info
        self.controller.job_updated.emit(job_id)

    def _on_probe_done(self, worker: ProbeWorker) -> None:
        if self._probe_worker is worker:
            self._probe_worker = None
        try:
            worker.wait(300)
            worker.deleteLater()
        except Exception:
            pass
        self.hint_label.setText("")

    # ================================================================== layout memory
    def _restore_layout(self) -> None:
        defaults = {"convert_body_split": [650, 600], "convert_left_split": [260, 430]}
        splitters = {"convert_body_split": self.body_splitter, "convert_left_split": self.left_splitter}
        for key, splitter in splitters.items():
            sizes = self.settings.get(key, None)
            applied = False
            if isinstance(sizes, list) and len(sizes) == 2:
                try:
                    w, h = int(sizes[0]), int(sizes[1])
                    if w > 50 and h > 50:
                        splitter.setSizes([w, h])
                        applied = True
                except (TypeError, ValueError):
                    applied = False
            if not applied:
                splitter.setSizes(defaults[key])

    def _save_layout(self) -> None:
        try:
            self.settings.update({
                "convert_body_split": [int(v) for v in self.body_splitter.sizes()],
                "convert_left_split": [int(v) for v in self.left_splitter.sizes()],
            })
        except Exception:
            pass

    def reset_layout(self) -> None:
        self.body_splitter.setSizes([650, 600])
        self.left_splitter.setSizes([260, 430])
        self.panel.reset_layout()
        self._save_layout()
        self._layout_timer.stop()

    # ================================================================== job actions
    def _remove_selected(self) -> None:
        for job_id in self.table.selected_ids():
            self.controller.remove_job(job_id)
        self.hint_label.setText("")

    def _clear_finished(self) -> None:
        finished_statuses = {JobStatus.DONE, JobStatus.SKIPPED, JobStatus.FAILED, JobStatus.CANCELED}
        removed = 0
        for job in list(self.controller.jobs):
            if job.status in finished_statuses and self.controller.remove_job(job.id):
                removed += 1
        if removed:
            self.hint_label.setText(f"已清理 {removed} 个已完成/失败任务")

    def _retry_job(self, job_id: str) -> None:
        job = self.controller.find_job(job_id)
        if job is None or job.status == JobStatus.RUNNING:
            return
        job.status = JobStatus.WAITING
        job.progress = 0.0
        job.speed = ""
        job.eta = ""
        job.error = ""
        job.output_path = ""
        try:
            setattr(job, "_log_tail", "")
        except Exception:
            pass
        self.controller.job_updated.emit(job.id)
        self.hint_label.setText(f"已重新加入等待：{job.name}")
        self.controller.start()

    def _open_output_file(self, job_id: str) -> None:
        job = self.controller.find_job(job_id)
        if job is None or not job.output_path or not os.path.isfile(job.output_path):
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(job.output_path))

    def _override_format(self, job_id: str) -> None:
        job = self.controller.find_job(job_id)
        if job is None or job.status == JobStatus.RUNNING:
            return
        displays: list[str] = []
        mapping: dict[str, str] = {}
        for key, spec in ALL_FORMATS.items():
            text = f"{spec.label}（{KIND_LABELS.get(spec.kind, spec.kind)}）— {spec.desc}"
            displays.append(text)
            mapping[text] = key
        current = next((t for t, k in mapping.items() if k == job.options.target_format), displays[0])
        chosen, ok = QInputDialog.getItem(self, "单独设置输出格式", f"为「{job.name}」单独选择输出格式：", displays, displays.index(current) if current in displays else 0, False)
        if not ok or chosen not in mapping:
            return
        key = mapping[chosen]
        spec = ALL_FORMATS[key]
        info = job.info
        if info is not None:
            in_kind = info.kind or "video"
            if (in_kind == "image" and spec.kind != "image") or (in_kind != "image" and spec.kind == "image") or (in_kind == "audio" and spec.kind == "video"):
                QMessageBox.warning(self, "单独设置输出格式", "该输出格式与这个文件的类型不兼容。")
                return
        job.options.target_format = key
        self.controller.job_updated.emit(job.id)
        self.hint_label.setText(f"已将「{job.name}」单独设置为 {spec.label}")

    def _show_log(self, job_id: str) -> None:
        job = self.controller.find_job(job_id)
        if job is None:
            return
        parts = []
        if job.error:
            parts.append(job.error)
        tail = str(getattr(job, "_log_tail", "") or "").strip()
        if tail and tail not in (job.error or ""):
            parts.append(tail)
        text = "\n".join(parts) or "暂无日志。"
        dialog = QDialog(self)
        dialog.setWindowTitle(f"任务日志 - {job.name}")
        dialog.resize(640, 400)
        layout = QVBoxLayout(dialog)
        text_edit = QPlainTextEdit()
        text_edit.setReadOnly(True)
        text_edit.setPlainText(text)
        layout.addWidget(text_edit, 1)
        close_btn = QPushButton("关闭")
        close_btn.setProperty("role", "primary")
        close_btn.clicked.connect(dialog.accept)
        layout.addWidget(close_btn, 0, Qt.AlignmentFlag.AlignRight)
        dialog.exec()

    def _remove_job(self, job_id: str) -> None:
        if not self.controller.remove_job(job_id):
            job = self.controller.find_job(job_id)
            if job is not None and job.status == JobStatus.RUNNING:
                QMessageBox.information(self, "移除任务", "正在转换的任务无法移除，请先取消转换。")

    def _clear_queue(self) -> None:
        if not self.controller.jobs:
            return
        if self.controller.is_running():
            reply = QMessageBox.question(
                self,
                "清空队列",
                "当前有任务正在转换，清空队列将取消所有任务，是否继续？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
        self.controller.clear()
        self.hint_label.setText("")

    def _show_selected_info(self) -> None:
        ids = self.table.selected_ids()
        if not ids:
            QMessageBox.information(self, "文件信息", "请先在队列中选中一个文件。")
            return
        self._show_info(ids[0])

    def _show_info(self, job_id: str) -> None:
        job = self.controller.find_job(job_id)
        if job is None:
            return
        info = job.info
        if info is None:
            try:
                info = self.tools.probe(job.input_path)
                job.info = info
                self.table.update_row(job)
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "文件信息", f"无法读取文件信息：\n{exc}")
                return
        dialog = InfoDialog(info, theme=self.theme, parent=self)
        dialog.exec()

    # ================================================================== convert control
    def _start_all(self) -> None:
        if self.controller.is_active() or self.controller.is_running():
            return
        waiting = [job for job in self.controller.jobs if job.status == JobStatus.WAITING]
        if not waiting:
            if self.controller.jobs:
                QMessageBox.information(self, "开始转换", "没有等待转换的任务。\n如需重新转换，请先移除已完成的文件再重新添加。")
            else:
                QMessageBox.information(self, "开始转换", "请先添加需要转换的文件。")
            return
        opts = self.panel.options()
        if opts.output_dir_mode == "custom":
            if not opts.custom_output_dir:
                QMessageBox.warning(self, "输出目录", "已选择「自定义目录」但未填写目录路径，请先选择输出文件夹。")
                return
            try:
                os.makedirs(opts.custom_output_dir, exist_ok=True)
            except OSError as exc:
                QMessageBox.warning(self, "输出目录", f"无法创建输出目录：\n{exc}")
                return
        for job in waiting:
            job.options = opts.copy()
        self.hint_label.setText("")
        self.controller.start()
        self._update_overall()

    def _cancel_all(self) -> None:
        self.controller.cancel_all()

    def _on_options_changed(self) -> None:
        opts = self.panel.options()
        changed = False
        for job in self.controller.jobs:
            if job.status == JobStatus.WAITING:
                job.options = opts.copy()
                changed = True
                self.table.update_row(job)
        if changed:
            self._update_overall()

    # ================================================================== queue dropdown
    def _refresh_queue_combo(self, force: bool = False) -> None:
        jobs = self.controller.jobs
        sig = tuple((job.id, job.status.value, int(max(0.0, job.progress) // 10)) for job in jobs)
        if not force and sig == self._queue_sig and self.queue_combo.count() == len(jobs) + 1:
            return
        self._queue_sig = sig
        self.queue_combo.blockSignals(True)
        self.queue_combo.clear()
        self.queue_combo.addItem(f"文件队列（{len(jobs)}）", "")
        for idx, job in enumerate(jobs, start=1):
            status_text = STATUS_TEXT.get(job.status, str(job.status))
            progress_text = f" {int(max(0.0, job.progress))}%" if job.status == JobStatus.RUNNING else ""
            self.queue_combo.addItem(f"{idx}. {job.name} · {status_text}{progress_text}", job.id)
            item = self.queue_combo.model().item(self.queue_combo.count() - 1)
            if item is not None:
                item.setToolTip(job.input_path)
        self.queue_combo.setCurrentIndex(0)
        self.queue_combo.setEnabled(bool(jobs))
        self.queue_combo.blockSignals(False)

    def _on_queue_combo_activated(self, _index: int) -> None:
        job_id = str(self.queue_combo.currentData() or "")
        if not job_id:
            return
        row = self.table._row_by_id.get(job_id)
        if row is not None:
            self.table.selectRow(row)
            self.table.scrollTo(self.table.model().index(row, 0))
        self.queue_combo.blockSignals(True)
        self.queue_combo.setCurrentIndex(0)
        self.queue_combo.blockSignals(False)

    # ================================================================== state refresh
    def _on_jobs_changed(self) -> None:
        self.table.sync_jobs(self.controller.jobs)
        self._refresh_queue_combo(force=True)
        self._update_overall()
        self._update_toolbar_state()

    def _on_job_updated(self, job_id: str) -> None:
        job = self.controller.find_job(job_id)
        if job is not None:
            self.table.update_row(job)
        self._refresh_queue_combo()
        self._update_overall()
        self._update_toolbar_state()

    def _update_toolbar_state(self) -> None:
        selected = bool(self.table.selected_ids())
        self.remove_btn.setEnabled(selected)
        self.info_btn.setEnabled(selected)

    def _update_overall(self) -> None:
        finished, total, percent = self.controller.overall()
        self.overall_bar.setRange(0, 100)
        self.overall_bar.setValue(int(max(0.0, min(100.0, percent))))
        self.overall_label.setText(f"已完成 {finished} / {total}")
        running = self.controller.is_running()
        has_waiting = self.controller.has_waiting()
        self.start_btn.setEnabled((not running) and has_waiting and not self.controller.is_active())
        self.cancel_btn.setEnabled(running)
        has_jobs = bool(self.controller.jobs)
        self.clear_btn.setEnabled(has_jobs)
        self._update_toolbar_state()

    def _on_all_finished(self) -> None:
        self._update_overall()
        done = [j for j in self.controller.jobs if j.status == JobStatus.DONE]
        skipped = [j for j in self.controller.jobs if j.status == JobStatus.SKIPPED]
        failed = [j for j in self.controller.jobs if j.status == JobStatus.FAILED]
        canceled = [j for j in self.controller.jobs if j.status == JobStatus.CANCELED]
        if done:
            self._last_output_dir = os.path.dirname(done[-1].output_path)
        action = str(self.settings.get("after_action", "none"))
        if action == "open_dir" and done:
            self._open_output_dir()
        elif action == "notify" and (done or skipped or failed):
            QMessageBox.information(
                self,
                "转换完成",
                f"任务已处理完成：\n完成 {len(done)} 个，跳过 {len(skipped)} 个，失败 {len(failed)} 个，取消 {len(canceled)} 个。",
            )

    # ================================================================== files
    def _open_output_for(self, job_id: str) -> None:
        job = self.controller.find_job(job_id)
        if job is None or not job.output_path:
            return
        folder = os.path.dirname(job.output_path)
        if os.path.isdir(folder):
            QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def _open_output_dir(self) -> None:
        folder = ""
        for job in reversed(self.controller.jobs):
            if job.status == JobStatus.DONE and job.output_path and os.path.isfile(job.output_path):
                folder = os.path.dirname(job.output_path)
                break
        if not folder:
            folder = self._last_output_dir
        if not folder:
            opts = self.panel.options()
            if opts.output_dir_mode == "custom" and opts.custom_output_dir:
                folder = opts.custom_output_dir
        if not folder and self.controller.jobs:
            folder = os.path.dirname(self.controller.jobs[-1].input_path)
        if folder and os.path.isdir(folder):
            QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
            return
        QMessageBox.information(self, "打开目录", "没有可打开的输出目录。")

    def apply_theme(self, theme: str) -> None:
        self.theme = theme
        self.table.theme = theme
        self.panel.theme = theme
        for job in self.controller.jobs:
            self.table.update_row(job)

    def shutdown(self) -> None:
        self._save_layout()
        self._layout_timer.stop()
        if self._probe_worker is not None:
            self._probe_worker.cancel()
            self._probe_worker.wait(1500)
            self._probe_worker = None
        self.controller.shutdown()
