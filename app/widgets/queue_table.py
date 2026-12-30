"""Queue table widget showing conversion jobs with progress."""

from __future__ import annotations

import os
from typing import Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QMenu,
    QProgressBar,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from icons import apply_icon, make_icon
from models import Job, JobStatus, STATUS_TEXT, format_duration, format_size
from theme import color as theme_color
from theme import palette


def _kind_of(job: Job) -> str:
    if job.info is not None and job.info.kind:
        return job.info.kind
    ext = os.path.splitext(job.input_path)[1].lower()
    if ext in (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".ico"):
        return "image"
    if ext in (".mp3", ".wav", ".ogg", ".opus", ".flac", ".m4a", ".aac", ".wma", ".aiff", ".aif"):
        return "audio"
    return "video"


def _detail_text(job: Job) -> str:
    info = job.info
    if info is None:
        return "等待解析"
    if info.kind == "image":
        parts = [info.resolution_text]
        if info.size:
            parts.append(format_size(info.size))
        return " · ".join(parts)
    parts = []
    if info.duration > 0:
        parts.append(format_duration(info.duration))
    if info.width and info.height:
        parts.append(f"{info.width}×{info.height}")
    elif info.sample_rate:
        parts.append(f"{info.sample_rate} Hz")
    if info.size:
        parts.append(format_size(info.size))
    return " · ".join(parts) or "—"


class QueueTable(QTableWidget):
    removeRequested = Signal(str)
    infoRequested = Signal(str)
    openOutputRequested = Signal(str)
    openFileRequested = Signal(str)
    retryRequested = Signal(str)
    overrideFormatRequested = Signal(str)
    logRequested = Signal(str)

    def __init__(self, theme: str = "dark", parent: Optional[QWidget] = None):
        super().__init__(0, 6, parent)
        self.theme = theme
        self._jobs: dict[str, Job] = {}
        self._row_by_id: dict[str, int] = {}
        self._id_by_row: dict[int, str] = {}
        self._progress_bars: dict[str, QProgressBar] = {}
        self._remove_buttons: dict[str, QToolButton] = {}
        self._name_labels: dict[str, QLabel] = {}
        self._detail_labels: dict[str, QLabel] = {}
        self._icon_labels: dict[str, QLabel] = {}

        self.setHorizontalHeaderLabels(["文件", "目标格式", "状态", "进度", "速度 / 剩余", "操作"])
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(54)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setShowGrid(False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)
        self.cellDoubleClicked.connect(self._on_double_click)

        header = self.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.setColumnWidth(1, 74)
        self.setColumnWidth(2, 94)
        self.setColumnWidth(3, 120)
        self.setColumnWidth(4, 98)
        self.setColumnWidth(5, 46)

    # --------------------------------------------------------------- public
    def sync_jobs(self, jobs: list[Job]) -> None:
        wanted = [job.id for job in jobs]
        current = [self._id_by_row[r] for r in sorted(self._id_by_row)]
        if wanted != current:
            selected = set(self.selected_ids())
            self.setRowCount(0)
            self._jobs.clear()
            self._row_by_id.clear()
            self._id_by_row.clear()
            self._progress_bars.clear()
            self._remove_buttons.clear()
            self._name_labels.clear()
            self._detail_labels.clear()
            self._icon_labels.clear()
            for job in jobs:
                self._append_row(job)
            self._restore_selection(selected)
        else:
            for job in jobs:
                self.update_row(job)

    def update_row(self, job: Job) -> None:
        row = self._row_by_id.get(job.id)
        if row is None:
            return
        self._jobs[job.id] = job
        name_label = self._name_labels.get(job.id)
        if name_label is not None:
            name_label.setText(job.name)
            name_label.setToolTip(job.input_path)
        detail_label = self._detail_labels.get(job.id)
        if detail_label is not None:
            detail_label.setText(_detail_text(job))
        icon_label = self._icon_labels.get(job.id)
        if icon_label is not None:
            kind = _kind_of(job)
            icon_name = {"video": "video", "audio": "audio", "image": "image"}.get(kind, "film")
            muted = theme_color(self.theme, "muted")
            icon_label.setPixmap(make_icon(icon_name, muted, 18).pixmap(QSize(18, 18)))

        target_item = self.item(row, 1)
        if target_item is not None:
            fmt = job.options.target_format.upper()
            target_item.setText(fmt)
            target_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

        status_item = self.item(row, 2)
        if status_item is not None:
            text = STATUS_TEXT.get(job.status, str(job.status))
            if job.status == JobStatus.RUNNING and job.progress >= 0:
                text = f"{text} {job.progress:.0f}%"
            status_item.setText(text)
            status_item.setForeground(QColor(self._status_color(job.status)))
            if job.status == JobStatus.FAILED and job.error:
                status_item.setToolTip(job.error)
            elif job.status == JobStatus.SKIPPED:
                status_item.setToolTip(job.error or "输出文件已存在，已跳过")
            elif job.status == JobStatus.DONE:
                status_item.setToolTip(job.output_path)
            else:
                status_item.setToolTip("")
            status_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

        bar = self._progress_bars.get(job.id)
        if bar is not None:
            if job.status == JobStatus.RUNNING:
                if job.progress < 0:
                    bar.setRange(0, 0)
                else:
                    bar.setRange(0, 100)
                    bar.setValue(int(max(0.0, min(100.0, job.progress))))
            elif job.status in (JobStatus.DONE, JobStatus.SKIPPED):
                bar.setRange(0, 100)
                bar.setValue(100)
            else:
                bar.setRange(0, 100)
                bar.setValue(0 if job.status == JobStatus.WAITING else int(max(0.0, min(100.0, job.progress))))

        speed_item = self.item(row, 4)
        if speed_item is not None:
            if job.status == JobStatus.RUNNING:
                bits = []
                if job.speed:
                    bits.append(job.speed)
                if job.eta:
                    bits.append(f"剩 {job.eta}")
                speed_item.setText(" · ".join(bits))
            else:
                speed_item.setText("")
            speed_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

        remove_btn = self._remove_buttons.get(job.id)
        if remove_btn is not None:
            remove_btn.setEnabled(job.status != JobStatus.RUNNING)

    def selected_ids(self) -> list[str]:
        ids: list[str] = []
        for index in self.selectionModel().selectedRows():
            job_id = self._id_by_row.get(index.row())
            if job_id:
                ids.append(job_id)
        return ids

    # --------------------------------------------------------------- internal
    def _status_color(self, status: JobStatus) -> str:
        pal = palette(self.theme)
        if status == JobStatus.DONE:
            return pal["success"]
        if status == JobStatus.FAILED:
            return pal["danger"]
        if status == JobStatus.RUNNING:
            return pal["accent"]
        if status == JobStatus.SKIPPED:
            return pal["warning"]
        if status == JobStatus.CANCELED:
            return pal["text_muted"]
        return pal["text_muted"]

    def _append_row(self, job: Job) -> None:
        row = self.rowCount()
        self.insertRow(row)
        self._id_by_row[row] = job.id
        self._row_by_id[job.id] = row
        self._jobs[job.id] = job

        # col 0: icon + name + detail
        cell = QWidget()
        cell_layout = QHBoxLayout(cell)
        cell_layout.setContentsMargins(8, 4, 8, 4)
        cell_layout.setSpacing(10)
        icon_label = QLabel()
        icon_label.setFixedSize(24, 24)
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cell_layout.addWidget(icon_label, 0)
        text_layout = QVBoxLayout()
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(1)
        name_label = QLabel(job.name)
        name_label.setStyleSheet("font-weight: 500;")
        detail_label = QLabel(_detail_text(job))
        detail_label.setProperty("role", "muted")
        detail_label.setStyleSheet("font-size: 11px;")
        text_layout.addWidget(name_label)
        text_layout.addWidget(detail_label)
        cell_layout.addLayout(text_layout, 1)
        self.setCellWidget(row, 0, cell)
        self._icon_labels[job.id] = icon_label
        self._name_labels[job.id] = name_label
        self._detail_labels[job.id] = detail_label

        for col in (1, 2, 4):
            item = QTableWidgetItem()
            item.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
            self.setItem(row, col, item)

        # col 3: progress bar
        bar_cell = QWidget()
        bar_layout = QHBoxLayout(bar_cell)
        bar_layout.setContentsMargins(8, 0, 8, 0)
        bar = QProgressBar()
        bar.setTextVisible(False)
        bar.setFixedHeight(8)
        bar.setRange(0, 100)
        bar.setValue(0)
        bar_layout.addWidget(bar)
        self.setCellWidget(row, 3, bar_cell)
        self._progress_bars[job.id] = bar

        # col 5: remove button
        btn_cell = QWidget()
        btn_layout = QHBoxLayout(btn_cell)
        btn_layout.setContentsMargins(4, 0, 4, 0)
        btn_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        remove_btn = QToolButton()
        remove_btn.setToolTip("移除任务")
        apply_icon(remove_btn, "trash", 16, self.theme, "muted")
        remove_btn.clicked.connect(lambda _=False, jid=job.id: self.removeRequested.emit(jid))
        btn_layout.addWidget(remove_btn)
        self.setCellWidget(row, 5, btn_cell)
        self._remove_buttons[job.id] = remove_btn

        self.update_row(job)

    def _restore_selection(self, ids: set[str]) -> None:
        if not ids:
            return
        self.clearSelection()
        for job_id in ids:
            row = self._row_by_id.get(job_id)
            if row is not None:
                self.selectRow(row)

    def _on_double_click(self, row: int, _col: int) -> None:
        job_id = self._id_by_row.get(row)
        if job_id:
            self.infoRequested.emit(job_id)

    def _show_context_menu(self, pos) -> None:
        row = self.rowAt(pos.y())
        if row < 0:
            return
        job_id = self._id_by_row.get(row)
        job = self._jobs.get(job_id or "")
        if job is None:
            return
        menu = QMenu(self)
        act_info = menu.addAction("文件信息")
        act_open = menu.addAction("打开输出位置")
        act_open.setEnabled(bool(job.output_path and os.path.isfile(job.output_path)))
        act_open_file = menu.addAction("打开输出文件")
        act_open_file.setEnabled(bool(job.output_path and os.path.isfile(job.output_path)))
        act_override = menu.addAction("单独设置输出格式…")
        act_override.setEnabled(job.status != JobStatus.RUNNING)
        act_retry = menu.addAction("重试任务")
        act_retry.setEnabled(job.status in (JobStatus.FAILED, JobStatus.CANCELED, JobStatus.SKIPPED))
        act_log = menu.addAction("查看日志…")
        act_log.setEnabled(bool(job.error or getattr(job, "_log_tail", "")))
        menu.addSeparator()
        act_remove = menu.addAction("移除任务")
        act_remove.setEnabled(job.status != JobStatus.RUNNING)
        chosen = menu.exec(self.viewport().mapToGlobal(pos))
        if chosen == act_info:
            self.infoRequested.emit(job.id)
        elif chosen == act_open:
            self.openOutputRequested.emit(job.id)
        elif chosen == act_open_file:
            self.openFileRequested.emit(job.id)
        elif chosen == act_override:
            self.overrideFormatRequested.emit(job.id)
        elif chosen == act_retry:
            self.retryRequested.emit(job.id)
        elif chosen == act_log:
            self.logRequested.emit(job.id)
        elif chosen == act_remove:
            self.removeRequested.emit(job.id)
