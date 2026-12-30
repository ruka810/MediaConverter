"""Reusable file queue list with drop area and compact side buttons."""

from __future__ import annotations

import os
from typing import Iterable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from widgets.common import Divider  # noqa: F401
from widgets.drop_area import DropArea
from icons import apply_icon


class FileQueueList(QWidget):
    filesChanged = Signal()

    def __init__(
        self,
        extensions: Iterable[str],
        theme: str = "dark",
        drop_title: str = "拖拽文件到此处，或点击添加",
        drop_subtitle: str = "",
        allow_reorder: bool = False,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.theme = theme
        self.extensions = {ext.lower() for ext in extensions}
        self.allow_reorder = allow_reorder

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.drop_area = DropArea(
            title=drop_title,
            subtitle=drop_subtitle,
            compact=True,
            theme=theme,
        )
        self.drop_area.filesDropped.connect(self.add_paths)
        self.drop_area.clicked.connect(self._browse)
        layout.addWidget(self.drop_area)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        if allow_reorder:
            self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
            self.list.setDefaultDropAction(Qt.DropAction.MoveAction)
            self.list.setDragEnabled(True)
            self.list.model().rowsMoved.connect(lambda *_: self.filesChanged.emit())
        else:
            self.list.setDragDropMode(QAbstractItemView.DragDropMode.NoDragDrop)
        row.addWidget(self.list, 1)

        side = QVBoxLayout()
        side.setSpacing(6)
        add_btn = QPushButton("添加")
        apply_icon(add_btn, "plus", 14, theme, "muted")
        add_btn.clicked.connect(self._browse)
        side.addWidget(add_btn)
        if allow_reorder:
            up_btn = QPushButton("上移")
            apply_icon(up_btn, "arrow-up", 14, theme, "muted")
            up_btn.clicked.connect(lambda: self._move_selected(-1))
            side.addWidget(up_btn)
            down_btn = QPushButton("下移")
            apply_icon(down_btn, "arrow-down", 14, theme, "muted")
            down_btn.clicked.connect(lambda: self._move_selected(1))
            side.addWidget(down_btn)
        remove_btn = QPushButton("移除")
        apply_icon(remove_btn, "trash", 14, theme, "muted")
        remove_btn.clicked.connect(self.remove_selected)
        side.addWidget(remove_btn)
        clear_btn = QPushButton("清空")
        apply_icon(clear_btn, "close", 14, theme, "muted")
        clear_btn.clicked.connect(self.clear)
        side.addWidget(clear_btn)
        side.addStretch(1)
        row.addLayout(side)

        layout.addLayout(row, 1)

    def _browse(self) -> None:
        patterns = " ".join("*" + ext for ext in sorted(self.extensions))
        start_dir = os.path.dirname(self.paths()[-1]) if self.paths() else ""
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选择文件", start_dir, f"支持的文件 ({patterns});;所有文件 (*.*)"
        )
        if paths:
            self.add_paths(paths)

    def add_paths(self, paths: list[str]) -> None:
        files: list[str] = []
        for path in paths:
            if os.path.isdir(path):
                for root, dirs, names in os.walk(path):
                    dirs[:] = sorted(d for d in dirs if not d.startswith("."))
                    for name in sorted(names):
                        if os.path.splitext(name)[1].lower() in self.extensions:
                            files.append(os.path.join(root, name))
            elif os.path.isfile(path):
                files.append(path)

        existing = {os.path.normcase(os.path.abspath(p)) for p in self.paths()}
        added = False
        for path in files:
            ext = os.path.splitext(path)[1].lower()
            if ext not in self.extensions:
                continue
            key = os.path.normcase(os.path.abspath(path))
            if key in existing:
                continue
            existing.add(key)
            item = QListWidgetItem(os.path.basename(path))
            item.setData(Qt.ItemDataRole.UserRole, path)
            item.setToolTip(path)
            self.list.addItem(item)
            added = True
        if added:
            self.filesChanged.emit()

    def paths(self) -> list[str]:
        return [str(self.list.item(i).data(Qt.ItemDataRole.UserRole)) for i in range(self.list.count())]

    def remove_selected(self) -> None:
        rows = sorted({index.row() for index in self.list.selectedIndexes()}, reverse=True)
        if not rows:
            return
        for row in rows:
            self.list.takeItem(row)
        self.filesChanged.emit()

    def clear(self) -> None:
        if self.list.count() == 0:
            return
        self.list.clear()
        self.filesChanged.emit()

    def _move_selected(self, delta: int) -> None:
        row = self.list.currentRow()
        if row < 0:
            return
        target = row + delta
        if target < 0 or target >= self.list.count():
            return
        item = self.list.takeItem(row)
        self.list.insertItem(target, item)
        self.list.setCurrentRow(target)
        self.filesChanged.emit()
