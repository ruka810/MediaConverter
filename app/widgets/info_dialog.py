"""File information dialog based on ffprobe output."""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from models import MediaInfo, format_duration, format_size
from widgets.common import Card, Divider, set_role


def _kv_grid(rows: list[tuple[str, str]]) -> QWidget:
    widget = QWidget()
    grid = QGridLayout(widget)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(12)
    grid.setVerticalSpacing(6)
    for r, (key, value) in enumerate(rows):
        k = QLabel(key)
        k.setProperty("role", "fieldLabel")
        k.setFixedWidth(84)
        v = QLabel(value or "-")
        v.setWordWrap(True)
        v.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        grid.addWidget(k, r, 0, Qt.AlignmentFlag.AlignTop)
        grid.addWidget(v, r, 1)
    grid.setColumnStretch(1, 1)
    return widget


def _stream_title(index: int, kind: str) -> str:
    labels = {"video": "视频流", "audio": "音频流", "subtitle": "字幕流", "attachment": "附件", "data": "数据流"}
    return f"{labels.get(kind, kind or '流')} #{index}"


class InfoDialog(QDialog):
    def __init__(self, info: MediaInfo, theme: str = "dark", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("文件信息")
        self.setMinimumSize(560, 480)
        self.resize(620, 620)
        self.setModal(True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 16)
        outer.setSpacing(12)

        title = QLabel("文件信息")
        title.setProperty("role", "pageTitle")
        outer.addWidget(title)

        path_label = QLabel(info.path)
        path_label.setProperty("role", "muted")
        path_label.setWordWrap(True)
        path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        outer.addWidget(path_label)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 6, 0)
        content_layout.setSpacing(12)

        summary = Card(padding=14, spacing=8)
        kind_text = {"video": "视频", "audio": "音频", "image": "图片"}.get(info.kind, info.kind or "-")
        summary_rows = [
            ("文件类型", kind_text),
            ("文件大小", format_size(info.size)),
            ("时长", format_duration(info.duration) if info.duration > 0 else "-"),
            ("总码率", f"{info.bitrate // 1000} kbps" if info.bitrate > 0 else "-"),
        ]
        if info.width and info.height:
            summary_rows.append(("分辨率", f"{info.width} × {info.height}"))
        if info.fps and info.fps > 0:
            summary_rows.append(("帧率", info.fps_text + " fps"))
        summary.body().addWidget(_kv_grid(summary_rows))
        content_layout.addWidget(summary)

        raw_streams = (info.raw or {}).get("streams") or []
        stream_index = 0
        for stream in raw_streams:
            if not isinstance(stream, dict):
                continue
            if (stream.get("disposition") or {}).get("attached_pic"):
                continue
            kind = str(stream.get("codec_type") or "")
            rows: list[tuple[str, str]] = []
            codec = str(stream.get("codec_name") or "-")
            profile = str(stream.get("profile") or "")
            rows.append(("编码", f"{codec} ({profile})" if profile else codec))
            if kind == "video":
                w = stream.get("width")
                h = stream.get("height")
                if w and h:
                    rows.append(("分辨率", f"{w} × {h}"))
                rate = str(stream.get("avg_frame_rate") or stream.get("r_frame_rate") or "")
                if rate and rate not in ("0/0", "N/A"):
                    try:
                        if "/" in rate:
                            a, b = rate.split("/", 1)
                            fps = float(a) / float(b) if float(b) else 0.0
                        else:
                            fps = float(rate)
                        if fps > 0:
                            rows.append(("帧率", f"{fps:.2f} fps"))
                    except (ValueError, ZeroDivisionError):
                        pass
                if stream.get("pix_fmt"):
                    rows.append(("像素格式", str(stream.get("pix_fmt"))))
                try:
                    br = int(stream.get("bit_rate") or 0)
                    if br > 0:
                        rows.append(("码率", f"{br // 1000} kbps"))
                except (TypeError, ValueError):
                    pass
            elif kind == "audio":
                if stream.get("sample_rate"):
                    rows.append(("采样率", f"{stream.get('sample_rate')} Hz"))
                channels = stream.get("channels")
                layout_name = str(stream.get("channel_layout") or "")
                if channels:
                    rows.append(("声道", f"{channels}{' (' + layout_name + ')' if layout_name else ''}"))
                if stream.get("sample_fmt"):
                    rows.append(("采样格式", str(stream.get("sample_fmt"))))
                try:
                    br = int(stream.get("bit_rate") or 0)
                    if br > 0:
                        rows.append(("码率", f"{br // 1000} kbps"))
                except (TypeError, ValueError):
                    pass
            elif kind == "subtitle":
                if stream.get("title"):
                    rows.append(("标题", str(stream.get("title"))))
            tags = stream.get("tags") or {}
            if isinstance(tags, dict):
                if tags.get("language"):
                    rows.append(("语言", str(tags.get("language"))))
                if tags.get("title") and kind != "subtitle":
                    rows.append(("标题", str(tags.get("title"))))

            stream_index += 1
            card = Card(padding=14, spacing=8)
            heading = QLabel(_stream_title(stream_index, kind))
            heading.setProperty("role", "sectionTitle")
            card.body().addWidget(heading)
            card.body().addWidget(Divider())
            card.body().addWidget(_kv_grid(rows))
            content_layout.addWidget(card)

        content_layout.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        close_btn = QPushButton("关闭")
        close_btn.setProperty("role", "primary")
        close_btn.clicked.connect(self.accept)
        buttons.addWidget(close_btn)
        outer.addLayout(buttons)
