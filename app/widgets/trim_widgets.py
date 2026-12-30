"""Zoomable trim timeline and audio waveform widgets (shared by video/audio trim pages)."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from audio_tools import clock
from theme import palette as theme_palette


class _ZoomTrackMixin:
    """Shared time<->x mapping and Ctrl+wheel zoom / wheel pan / double-click reset."""

    duration: float
    view_start: float
    view_end: float
    _margin: int

    def _init_zoom(self) -> None:
        self.duration = 0.0
        self.view_start = 0.0
        self.view_end = 0.0
        self._margin = 14

    def _span(self) -> float:
        return max(0.0, self.view_end - self.view_start)

    def _min_span(self) -> float:
        return max(0.15, min(self.duration, max(0.1, self.duration * 0.002)))

    def reset_view(self) -> None:
        self.view_start = 0.0
        self.view_end = self.duration
        self.update()

    def _ensure_view(self) -> None:
        if self.duration <= 0:
            self.view_start = 0.0
            self.view_end = 0.0
        elif self.view_end <= self.view_start or self.view_end > self.duration + 1e-6:
            self.reset_view()

    def _plot_left(self) -> float:
        return float(self._margin)

    def _plot_width(self) -> float:
        return max(1.0, float(self.width() - 2 * self._margin))

    def _time_to_x(self, value: float) -> float:
        span = self.view_end - self.view_start
        if span <= 0:
            return self._plot_left()
        frac = max(0.0, min(1.0, (value - self.view_start) / span))
        return self._plot_left() + frac * self._plot_width()

    def _x_to_time(self, x: float) -> float:
        span = self.view_end - self.view_start
        if span <= 0:
            return self.view_start
        frac = max(0.0, min(1.0, (x - self._plot_left()) / self._plot_width()))
        return self.view_start + frac * span

    def _zoom(self, factor: float, anchor_x: float) -> None:
        span = self._span()
        if span <= 0 or self.duration <= 0:
            return
        anchor_t = self._x_to_time(anchor_x)
        new_span = max(self._min_span(), min(self.duration, span * factor))
        frac = max(0.0, min(1.0, (anchor_x - self._plot_left()) / self._plot_width()))
        new_start = anchor_t - frac * new_span
        new_start = max(0.0, min(self.duration - new_span, new_start))
        self.view_start = new_start
        self.view_end = new_start + new_span
        self.update()

    def ensure_time_visible(self, value: float) -> None:
        if self.duration <= 0:
            return
        span = self._span()
        if span <= 0 or span >= self.duration - 1e-6:
            return
        if value < self.view_start or value > self.view_end:
            new_start = max(0.0, min(self.duration - span, value - span * 0.3))
            self.view_start = new_start
            self.view_end = new_start + span
            self.update()

    def wheelEvent(self, event) -> None:  # noqa: N802
        if self.duration <= 0:
            return
        delta = event.angleDelta().y()
        if delta == 0:
            return
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._zoom(0.8 if delta > 0 else 1.25, event.position().x())
            event.accept()
        elif self._span() < self.duration - 1e-6:
            step = self._span() * 0.1 * (1 if delta > 0 else -1)
            new_start = max(0.0, min(self.duration - self._span(), self.view_start - step))
            self.view_start = new_start
            self.view_end = new_start + self._span()
            self.update()
            event.accept()
        else:
            event.ignore()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if self.duration > 0:
            self.reset_view()
            event.accept()


class RangeTimeline(_ZoomTrackMixin, QWidget):
    """Trim timeline with draggable start/end handles, playhead, Ctrl+wheel zoom."""

    rangeChanged = Signal(float, float)
    seeked = Signal(float)

    def __init__(self, theme: str = "dark", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._pal = theme_palette(theme)
        self._init_zoom()
        self.start = 0.0
        self.end = 0.0
        self.playhead = 0.0
        self._drag: Optional[str] = None
        self.setMinimumHeight(64)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_duration(self, duration: float) -> None:
        self.duration = max(0.0, float(duration or 0.0))
        self.start = 0.0
        self.end = self.duration
        self.playhead = 0.0
        self.reset_view()

    def set_range(self, start: float, end: float) -> None:
        if self.duration <= 0:
            self.start = max(0.0, start)
            self.end = max(self.start, end)
        else:
            self.start = max(0.0, min(start, self.duration))
            self.end = max(self.start, min(end, self.duration))
        self.update()

    def set_playhead(self, value: float, ensure_visible: bool = False) -> None:
        value = max(0.0, min(self.duration, value)) if self.duration > 0 else max(0.0, value)
        self.playhead = value
        if ensure_visible:
            self.ensure_time_visible(value)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        self._ensure_view()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0, 2, self.width(), self.height() - 4)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self._pal["surface2"]))
        painter.drawRoundedRect(rect, 8, 8)

        track_y = 22.0
        track_h = 8.0
        left = self._plot_left()
        right = left + self._plot_width()
        painter.setBrush(QColor(self._pal["border"]))
        painter.drawRoundedRect(QRectF(left, track_y, self._plot_width(), track_h), 4, 4)

        if self.duration > 0:
            accent = QColor(self._pal["accent"])
            if self.end > self.view_start and self.start < self.view_end:
                sx = self._time_to_x(max(self.start, self.view_start))
                ex = self._time_to_x(min(self.end, self.view_end))
                sel = QColor(accent)
                sel.setAlpha(170)
                painter.setBrush(sel)
                painter.drawRoundedRect(QRectF(sx, track_y, max(2.0, ex - sx), track_h), 4, 4)
            # handles (only draw when in visible view)
            painter.setBrush(QColor(self._pal["accent"]))
            for ht in (self.start, self.end):
                if self.view_start - 1e-6 <= ht <= self.view_end + 1e-6:
                    hx = self._time_to_x(ht)
                    painter.setBrush(accent)
                    painter.drawEllipse(QPointF(hx, track_y + track_h / 2), 7, 7)
                    painter.setBrush(QColor(self._pal["surface"]))
                    painter.drawEllipse(QPointF(hx, track_y + track_h / 2), 2.5, 2.5)
            # playhead
            if self.view_start <= self.playhead <= self.view_end:
                px = self._time_to_x(self.playhead)
                pen = QPen(QColor(self._pal["text"]))
                pen.setWidth(2)
                painter.setPen(pen)
                painter.drawLine(QPointF(px, track_y - 6), QPointF(px, self.height() - 8))
            # labels = visible range
            painter.setPen(QColor(self._pal["text_muted"]))
            font = painter.font()
            font.setPointSize(8)
            painter.setFont(font)
            fm = painter.fontMetrics()
            for text, lx in ((clock(self.view_start), left), (clock(self.view_end), right)):
                tw = fm.horizontalAdvance(text)
                tx = lx - tw / 2 if lx > self.width() / 2 else lx
                tx = max(2.0, min(self.width() - tw - 2, tx))
                painter.drawText(QPointF(tx, self.height() - 8), text)
        painter.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self.duration <= 0 or event.button() != Qt.MouseButton.LeftButton:
            return
        self.setFocus()
        x = event.position().x()
        sx = self._time_to_x(self.start) if self.view_start - 1e-6 <= self.start <= self.view_end + 1e-6 else -99
        ex = self._time_to_x(self.end) if self.view_start - 1e-6 <= self.end <= self.view_end + 1e-6 else -99
        if abs(x - sx) <= 9:
            self._drag = "start"
        elif abs(x - ex) <= 9:
            self._drag = "end"
        else:
            self._drag = "seek"
            value = self._x_to_time(x)
            self.playhead = value
            self.update()
            self.seeked.emit(value)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self.duration <= 0 or self._drag is None:
            return
        t = self._x_to_time(event.position().x())
        if self._drag == "start":
            new_start = max(0.0, min(t, max(0.0, self.end - 0.05)))
            if new_start != self.start:
                self.start = new_start
                self.update()
                self.rangeChanged.emit(self.start, self.end)
        elif self._drag == "end":
            new_end = min(self.duration, max(t, min(self.duration, self.start + 0.05)))
            if new_end != self.end:
                self.end = new_end
                self.update()
                self.rangeChanged.emit(self.start, self.end)
        else:
            value = self._x_to_time(event.position().x())
            if value != self.playhead:
                self.playhead = value
                self.update()
                self.seeked.emit(value)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag = None


class WaveformWidget(_ZoomTrackMixin, QWidget):
    """Audio waveform with trim handles, drag selection, click seek, playhead and Ctrl+wheel zoom."""

    selectionChanged = Signal(float, float)
    trimRangeChanged = Signal(float, float)
    seeked = Signal(float)

    def __init__(self, theme: str = "dark", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._pal = theme_palette(theme)
        self._init_zoom()
        self.envelope: list[float] = []
        self.trim_start = 0.0
        self.trim_end = 0.0
        self.mute_regions: list[tuple[float, float]] = []
        self.selection: Optional[tuple[float, float]] = None
        self.playhead = 0.0
        self._drag: Optional[str] = None
        self._press_x = 0.0
        self._anchor_t = 0.0
        self._selecting = False
        self.setMinimumHeight(210)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_data(self, duration: float, envelope: list[float]) -> None:
        self.duration = max(0.0, float(duration or 0.0))
        self.envelope = list(envelope)
        self.reset_view()

    def set_trim(self, start: float, end: float) -> None:
        self.trim_start = max(0.0, start)
        self.trim_end = max(self.trim_start, end)
        self.update()

    def set_mute_regions(self, regions: list[tuple[float, float]]) -> None:
        self.mute_regions = list(regions)
        self.update()

    def set_selection(self, selection: Optional[tuple[float, float]]) -> None:
        self.selection = selection
        self.update()

    def set_playhead(self, value: float, ensure_visible: bool = False) -> None:
        value = max(0.0, min(self.duration, value)) if self.duration > 0 else max(0.0, value)
        self.playhead = value
        if ensure_visible:
            self.ensure_time_visible(value)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        self._ensure_view()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0, 0, self.width(), self.height())
        painter.setPen(QPen(QColor(self._pal["border_soft"])))
        painter.setBrush(QColor(self._pal["input_bg"]))
        painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)

        draw_rect = QRectF(self._plot_left(), 10, self._plot_width(), self.height() - 28)
        mid_y = draw_rect.center().y()
        max_half = max(1.0, draw_rect.height() / 2 - 2)

        if self.envelope and self.duration > 0:
            wave_color = QColor(self._pal["text_muted"])
            wave_color.setAlpha(200)
            painter.setPen(QPen(wave_color, 1.1))
            n = len(self.envelope)
            span = max(1e-9, self.view_end - self.view_start)
            width = max(1, int(draw_rect.width()))
            for px in range(width):
                t0 = self.view_start + px / width * span
                t1 = self.view_start + (px + 1) / width * span
                i0 = max(0, min(n - 1, int(t0 / self.duration * n)))
                i1 = max(i0 + 1, min(n, int(t1 / self.duration * n) + 1))
                value = max(self.envelope[i0:i1]) if i1 > i0 else self.envelope[i0]
                half = max(1.0, value * max_half)
                x = draw_rect.left() + px + 0.5
                painter.drawLine(QPointF(x, mid_y - half), QPointF(x, mid_y + half))
        else:
            painter.setPen(QColor(self._pal["text_muted"]))
            painter.drawText(draw_rect, Qt.AlignmentFlag.AlignCenter, "选择音频文件后显示波形")

        if self.duration > 0:
            # dim outside trim range
            shade = QColor(self._pal["bg"])
            shade.setAlpha(150)
            painter.setPen(Qt.PenStyle.NoPen)
            if self.trim_start > self.view_start:
                sx = self._time_to_x(max(self.trim_start, self.view_start))
                if sx > draw_rect.left():
                    painter.setBrush(shade)
                    painter.drawRect(QRectF(draw_rect.left(), draw_rect.top(), sx - draw_rect.left(), draw_rect.height()))
            if self.trim_end < self.view_end:
                ex = self._time_to_x(min(self.trim_end, self.view_end))
                if ex < draw_rect.right():
                    painter.setBrush(shade)
                    painter.drawRect(QRectF(ex, draw_rect.top(), draw_rect.right() - ex, draw_rect.height()))

            # mute regions
            red = QColor("#FF5C5C")
            red_fill = QColor(red)
            red_fill.setAlpha(90)
            for m_start, m_end in self.mute_regions:
                if m_end < self.view_start or m_start > self.view_end:
                    continue
                mx1 = self._time_to_x(max(m_start, self.view_start))
                mx2 = self._time_to_x(min(m_end, self.view_end))
                if mx2 > mx1:
                    painter.setBrush(red_fill)
                    painter.setPen(QPen(red, 1.2))
                    painter.drawRect(QRectF(mx1, draw_rect.top(), mx2 - mx1, draw_rect.height()))
                    painter.setPen(QColor("#FFB0B0"))
                    painter.drawText(QPointF(mx1 + 4, draw_rect.bottom() - 4), "静音")

            # selection
            if self.selection is not None:
                a, b = self.selection
                if max(a, b) >= self.view_start and min(a, b) <= self.view_end:
                    sel1 = self._time_to_x(max(min(a, b), self.view_start))
                    sel2 = self._time_to_x(min(max(a, b), self.view_end))
                    accent = QColor(self._pal["accent"])
                    fill = QColor(accent)
                    fill.setAlpha(55)
                    painter.setBrush(fill)
                    painter.setPen(QPen(accent, 1.5))
                    painter.drawRect(QRectF(sel1, draw_rect.top(), max(1.0, sel2 - sel1), draw_rect.height()))

            # trim handles
            accent = QColor(self._pal["accent"])
            for ht in (self.trim_start, self.trim_end):
                if self.view_start - 1e-6 <= ht <= self.view_end + 1e-6:
                    hx = self._time_to_x(ht)
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(accent)
                    painter.drawEllipse(QPointF(hx, draw_rect.center().y()), 8, 8)
                    painter.setBrush(QColor(self._pal["surface"]))
                    painter.drawEllipse(QPointF(hx, draw_rect.center().y()), 3, 3)

            # playhead
            if self.view_start <= self.playhead <= self.view_end:
                px = self._time_to_x(self.playhead)
                pen = QPen(QColor(self._pal["text"]))
                pen.setWidth(2)
                painter.setPen(pen)
                painter.drawLine(QPointF(px, draw_rect.top()), QPointF(px, draw_rect.bottom()))

            painter.setPen(QColor(self._pal["text_muted"]))
            font = painter.font()
            font.setPointSize(8)
            painter.setFont(font)
            painter.drawText(QPointF(self._plot_left(), self.height() - 8), clock(self.view_start))
            end_text = clock(self.view_end)
            tw = painter.fontMetrics().horizontalAdvance(end_text)
            painter.drawText(QPointF(self._plot_left() + self._plot_width() - tw, self.height() - 8), end_text)
        painter.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self.duration <= 0 or event.button() != Qt.MouseButton.LeftButton:
            return
        self.setFocus()
        x = event.position().x()
        sx = self._time_to_x(self.trim_start) if self.view_start - 1e-6 <= self.trim_start <= self.view_end + 1e-6 else -99
        ex = self._time_to_x(self.trim_end) if self.view_start - 1e-6 <= self.trim_end <= self.view_end + 1e-6 else -99
        if abs(x - sx) <= 9:
            self._drag = "trim_start"
            return
        if abs(x - ex) <= 9:
            self._drag = "trim_end"
            return
        self._drag = "select_or_seek"
        self._press_x = x
        self._anchor_t = self._x_to_time(x)
        self._selecting = False

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self.duration <= 0 or self._drag is None:
            return
        x = event.position().x()
        t = self._x_to_time(x)
        if self._drag == "trim_start":
            new_start = max(0.0, min(t, max(0.0, self.trim_end - 0.05)))
            if new_start != self.trim_start:
                self.trim_start = new_start
                self.update()
                self.trimRangeChanged.emit(self.trim_start, self.trim_end)
        elif self._drag == "trim_end":
            new_end = min(self.duration, max(t, min(self.duration, self.trim_start + 0.05)))
            if new_end != self.trim_end:
                self.trim_end = new_end
                self.update()
                self.trimRangeChanged.emit(self.trim_start, self.trim_end)
        else:
            if not self._selecting and abs(x - self._press_x) > 4:
                self._selecting = True
            if self._selecting:
                self.selection = (self._anchor_t, t)
                self.update()
                self.selectionChanged.emit(min(self._anchor_t, t), max(self._anchor_t, t))

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self.duration <= 0 or self._drag is None:
            return
        drag = self._drag
        selecting = self._selecting
        self._drag = None
        self._selecting = False
        if drag == "select_or_seek" and not selecting:
            self.playhead = self._anchor_t
            self.update()
            self.seeked.emit(self._anchor_t)
