"""Application entry point and main window."""

from __future__ import annotations

import base64
import sys

from PySide6.QtCore import QByteArray, QSize, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ffmpeg_tools import FFmpegTools
from icons import apply_icon, make_icon, refresh_icons
from presets import PresetStore
from settings_store import SettingsStore
from theme import build_qss, color as theme_color
from widgets.audio_export_page import AudioExportPage
from widgets.convert_page import ConvertPage
from widgets.merge_page import MergePage
from widgets.other_page import OtherPage
from widgets.settings_page import SettingsPage

APP_VERSION = "0.2.0"


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("MediaConverter · 音视频格式转换器")
        self.setMinimumSize(1240, 720)

        self.settings_store = SettingsStore()
        self.theme = str(self.settings_store.get("theme", "dark"))
        if self.theme not in ("dark", "light"):
            self.theme = "dark"
        self.preset_store = PresetStore()
        self.tools = FFmpegTools(
            str(self.settings_store.get("ffmpeg_path", "") or ""),
            str(self.settings_store.get("ffprobe_path", "") or ""),
        )
        self._prepare_hardware()

        self._build_ui()
        self._apply_theme(self.theme)
        self._restore_window_geometry()

        if not self.tools.is_ready:
            QTimer.singleShot(250, self._warn_missing_ffmpeg)

    # ================================================================== window geometry memory
    def _restore_window_geometry(self) -> None:
        """Restore the window size/position from the last close; fall back to 1480x880 on first run."""
        saved = str(self.settings_store.get("window_geometry", "") or "").strip()
        restored = False
        if saved:
            try:
                restored = self.restoreGeometry(QByteArray(base64.b64decode(saved.encode("ascii"))))
            except Exception:
                restored = False
        if restored:
            maximized = bool(self.windowState() & Qt.WindowState.WindowMaximized)
            full_screen = bool(self.windowState() & Qt.WindowState.WindowFullScreen)
            if not maximized and not full_screen:
                size_text = str(self.settings_store.get("window_size", "") or "").strip().lower()
                if "x" in size_text:
                    try:
                        width_text, height_text = size_text.split("x", 1)
                        width, height = int(float(width_text)), int(float(height_text))
                        if width >= 200 and height >= 200:
                            self.resize(width, height)
                    except (TypeError, ValueError):
                        pass
            return
        self.resize(1480, 880)

    def _save_window_geometry(self) -> None:
        try:
            raw = bytes(self.saveGeometry().data())
            self.settings_store.update({
                "window_geometry": base64.b64encode(raw).decode("ascii"),
                "window_size": f"{self.width()}x{self.height()}",
            })
        except Exception:
            pass

    def _prepare_hardware(self) -> None:
        if not self.tools.is_ready:
            self.tools.hw_available = []
            return
        saved = self.settings_store.get("hw_available", [])
        detected = bool(self.settings_store.get("hw_detected", False))
        if detected and isinstance(saved, list):
            self.tools.hw_available = [str(x) for x in saved]
            return
        hw = self.tools.detect_hw()
        self.settings_store.update({"hw_available": hw, "hw_detected": True})

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---------------- sidebar
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(188)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(12, 18, 12, 14)
        side_layout.setSpacing(6)

        logo_row = QHBoxLayout()
        logo_row.setSpacing(8)
        logo = QLabel()
        logo.setFixedSize(34, 34)
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo.setPixmap(make_icon("convert", theme_color(self.theme, "accent"), 28).pixmap(QSize(28, 28)))
        logo_row.addWidget(logo, 0)
        logo_text = QVBoxLayout()
        logo_text.setSpacing(0)
        app_title = QLabel("MediaConverter")
        app_title.setObjectName("appLogoTitle")
        app_sub = QLabel("音视频格式转换")
        app_sub.setObjectName("appLogoSub")
        logo_text.addWidget(app_title)
        logo_text.addWidget(app_sub)
        logo_row.addLayout(logo_text, 1)
        side_layout.addLayout(logo_row)
        side_layout.addSpacing(14)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        nav_items = (
            ("格式转换", "convert"),
            ("音频导出与换轨", "audio"),
            ("混流与裁剪", "merge"),
            ("其他功能", "film"),
            ("设置", "settings"),
        )
        self.stack = QStackedWidget()
        self.nav_buttons: list[QPushButton] = []
        for idx, (text, icon_name) in enumerate(nav_items):
            btn = QPushButton(" " + text)
            btn.setCheckable(True)
            btn.setProperty("nav", True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(42)
            apply_icon(btn, icon_name, 18, self.theme, "muted")
            btn.clicked.connect(lambda _=False, i=idx: self.stack.setCurrentIndex(i))
            self.nav_group.addButton(btn)
            self.nav_buttons.append(btn)
            side_layout.addWidget(btn)

        side_layout.addStretch(1)
        version_label = QLabel(f"v{APP_VERSION}")
        version_label.setObjectName("sidebarVersion")
        version_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        side_layout.addWidget(version_label)
        root.addWidget(sidebar)

        # ---------------- content
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(20, 16, 20, 16)
        content_layout.setSpacing(0)

        self.convert_page = ConvertPage(self.tools, self.settings_store, self.preset_store, theme=self.theme)
        self.audio_page = AudioExportPage(self.tools, self.settings_store, theme=self.theme)
        self.merge_page = MergePage(self.tools, self.settings_store, theme=self.theme)
        self.other_page = OtherPage(self.tools, self.settings_store, theme=self.theme)
        self.gif_page = self.other_page.gif_page
        self.frame_page = self.other_page.frame_page
        self.settings_page = SettingsPage(self.tools, self.settings_store, self.preset_store, theme=self.theme)
        self.settings_page.themeChanged.connect(self._apply_theme)
        self.settings_page.toolsChanged.connect(self._on_tools_changed)
        self.settings_page.presetsChanged.connect(self.convert_page.panel.refresh_presets)
        self.settings_page.layoutReset.connect(self._reset_layout)

        for page in (
            self.convert_page,
            self.audio_page,
            self.merge_page,
            self.other_page,
            self.settings_page,
        ):
            self.stack.addWidget(page)

        content_layout.addWidget(self.stack, 1)
        root.addWidget(content, 1)

        self.nav_buttons[0].setChecked(True)
        self.stack.setCurrentIndex(0)

    # ================================================================== theme / tools
    def _apply_theme(self, theme: str) -> None:
        if theme not in ("dark", "light"):
            theme = "dark"
        self.theme = theme
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_qss(theme))
        refresh_icons(theme)
        self.convert_page.apply_theme(theme)
        accent = theme_color(theme, "accent")
        self.setWindowIcon(make_icon("convert", accent, 64))
        for btn in self.nav_buttons:
            apply_icon(btn, str(btn.property("iconName") or "convert"), 18, theme, "muted")

    def _on_tools_changed(self) -> None:
        self.convert_page.panel.refresh_capabilities()

    def _reset_layout(self) -> None:
        self.convert_page.reset_layout()
        if not self.isMaximized():
            self.resize(1480, 880)

    def _warn_missing_ffmpeg(self) -> None:
        if not self.tools.is_ready:
            QMessageBox.warning(
                self,
                "未找到 FFmpeg",
                "未检测到 FFmpeg / FFprobe。\n\n请点击左侧「设置」，手动选择 ffmpeg.exe 路径后再进行转换。",
            )

    # ================================================================== lifecycle
    def closeEvent(self, event) -> None:  # noqa: N802
        pages = (self.merge_page, self.other_page)
        busy = (
            self.convert_page.controller.is_running()
            or self.audio_page.is_busy()
            or any(page.is_busy() for page in pages)
        )
        if busy:
            reply = QMessageBox.question(
                self,
                "退出确认",
                "当前有任务正在处理，退出将取消这些任务，确定退出吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self.convert_page.shutdown()
        self.audio_page.shutdown()
        for page in pages:
            page.shutdown()
        self._save_window_geometry()
        event.accept()


def main() -> None:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName("MediaConverter")
    app.setOrganizationName("MediaConverter")
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
