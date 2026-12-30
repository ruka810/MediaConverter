"""Main conversion page: queue, parameter panel, progress and controls."""

from __future__ import annotations

import os
from typing import Optional

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from formats import ALL_MEDIA_EXTENSIONS
from icons import apply_icon
from models import Job, JobStatus, MediaInfo
from presets import PresetStore
from tasks import QueueController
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
        file_layout.addLayout(queue_row)

        self.table = QueueTable(theme=self.theme)
        self.table.setMinimumHeight(96)
        self.table.removeRequested.connect(self._remove_job)
        self.table.infoRequested.connect(self._show_info)
        self.table.openOutputRequested.connect(self._open_output_for)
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
            info: Optional[MediaInfo] = None
            try:
                info = self.tools.probe(path)
            except Exception:  # noqa: BLE001
                info = None
            job = Job(input_path=path, info=info, options=options_snapshot.copy())
            self.controller.add_job(job)
            added += 1

        if added == 0 and files:
            QMessageBox.information(self, "添加文件", "未找到支持的音视频或图片文件。")
        bits = []
        if added:
            bits.append(f"已添加 {added} 个文件")
        if duplicates:
            bits.append(f"跳过重复 {duplicates} 个")
        if ignored:
            bits.append(f"忽略不支持的文件 {ignored} 个")
        if bits:
            self.hint_label.setText(" · ".join(bits))

    # ================================================================== job actions
    def _remove_selected(self) -> None:
        for job_id in self.table.selected_ids():
            self.controller.remove_job(job_id)
        self.hint_label.setText("")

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
    def _refresh_queue_combo(self) -> None:
        jobs = self.controller.jobs
        self.queue_combo.blockSignals(True)
        self.queue_combo.clear()
        self.queue_combo.addItem(f"文件队列（{len(jobs)}）", "")
        for idx, job in enumerate(jobs, start=1):
            self.queue_combo.addItem(f"{idx}. {job.name}", job.id)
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
        self._refresh_queue_combo()
        self._update_overall()
        self._update_toolbar_state()

    def _on_job_updated(self, job_id: str) -> None:
        job = self.controller.find_job(job_id)
        if job is not None:
            self.table.update_row(job)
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
        self.controller.shutdown()
