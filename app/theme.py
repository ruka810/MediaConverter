"""Color palettes and Qt stylesheet generation."""

from __future__ import annotations

from string import Template

from paths import ICONS_DIR

DARK: dict[str, str] = {
    "bg": "#12151C",
    "bg_alt": "#0E1117",
    "surface": "#1A1F29",
    "surface2": "#222836",
    "surface_hover": "#2A3142",
    "border": "#2C3444",
    "border_soft": "#232A38",
    "text": "#E6ECF5",
    "text_muted": "#8A96A8",
    "accent": "#4C8DFF",
    "accent_hover": "#6BA1FF",
    "accent_pressed": "#3A78E6",
    "accent_soft": "#203252",
    "on_accent": "#FFFFFF",
    "success": "#3CCB7F",
    "danger": "#FF5C5C",
    "warning": "#FFB020",
    "input_bg": "#151A23",
    "selection": "#263650",
    "scrollbar": "#333C4E",
    "scrollbar_hover": "#47536A",
    "chip_bg": "#202634",
    "chip_checked_bg": "#243B63",
}

LIGHT: dict[str, str] = {
    "bg": "#F3F5F9",
    "bg_alt": "#E9EDF4",
    "surface": "#FFFFFF",
    "surface2": "#F7F9FC",
    "surface_hover": "#EEF2F8",
    "border": "#DCE2EC",
    "border_soft": "#E9EDF4",
    "text": "#1B2230",
    "text_muted": "#6B7688",
    "accent": "#2F6FED",
    "accent_hover": "#4B84F2",
    "accent_pressed": "#245CCC",
    "accent_soft": "#E3ECFD",
    "on_accent": "#FFFFFF",
    "success": "#16A45E",
    "danger": "#E5484D",
    "warning": "#C98A12",
    "input_bg": "#FFFFFF",
    "selection": "#DCE8FD",
    "scrollbar": "#C6CEDA",
    "scrollbar_hover": "#A9B4C5",
    "chip_bg": "#F1F4F9",
    "chip_checked_bg": "#DCE8FD",
}

PALETTES = {"dark": DARK, "light": LIGHT}


def palette(theme: str) -> dict[str, str]:
    return PALETTES.get(theme, DARK)


def color(theme: str, role: str) -> str:
    pal = palette(theme)
    if role == "muted":
        return pal["text_muted"]
    if role == "accent":
        return pal["accent"]
    if role == "on_accent":
        return pal["on_accent"]
    if role == "danger":
        return pal["danger"]
    if role == "success":
        return pal["success"]
    return pal["text"]


_QSS = Template(
    """
* { outline: 0; }
QWidget {
    color: $text;
    font-family: "Microsoft YaHei UI", "Segoe UI", "PingFang SC", sans-serif;
    font-size: 13px;
}
QMainWindow, QDialog { background: $bg; }
QToolTip {
    background: $surface2; color: $text; border: 1px solid $border;
    padding: 6px 8px; border-radius: 6px; font-size: 12px;
}

/* ---------- sidebar ---------- */
#sidebar { background: $bg_alt; border-right: 1px solid $border_soft; }
#appLogoTitle { font-size: 15px; font-weight: 700; color: $text; }
#appLogoSub { font-size: 11px; color: $text_muted; }
#sidebarVersion { font-size: 11px; color: $text_muted; }
QPushButton[nav="true"] {
    background: transparent; border: none; border-radius: 10px;
    padding: 10px 12px; text-align: left; color: $text_muted; font-size: 13px;
}
QPushButton[nav="true"]:hover { background: $surface; color: $text; }
QPushButton[nav="true"]:checked { background: $accent_soft; color: $accent; font-weight: 600; }
QPushButton[nav="true"]:focus { border: none; }

/* ---------- typography ---------- */
QLabel[role="pageTitle"] { font-size: 20px; font-weight: 700; color: $text; }
QLabel[role="pageSub"] { font-size: 12px; color: $text_muted; }
QLabel[role="muted"] { color: $text_muted; font-size: 12px; }
QLabel[role="sectionTitle"] { font-size: 13px; font-weight: 600; color: $text; }
QLabel[role="badgeOk"] { color: $success; font-weight: 600; }
QLabel[role="badgeErr"] { color: $danger; font-weight: 600; }
QLabel[role="badgeWarn"] { color: $warning; font-weight: 600; }
QLabel[role="fieldLabel"] { color: $text_muted; font-size: 12px; }
QLabel[role="value"] { font-size: 12px; font-weight: 600; color: $text; }

QFrame[card="true"] { background: $surface; border: 1px solid $border_soft; border-radius: 12px; }
QFrame[divider="true"] { background: $border_soft; border: none; max-height: 1px; min-height: 1px; }

/* ---------- buttons ---------- */
QPushButton {
    background: $surface2; border: 1px solid $border; border-radius: 8px;
    padding: 7px 14px; color: $text;
}
QPushButton:hover { background: $surface_hover; }
QPushButton:focus { border: 1px solid $accent; }
QPushButton:pressed { background: $border; }
QPushButton:disabled { color: $text_muted; background: $surface2; border-color: $border_soft; }

QPushButton[role="primary"] {
    background: $accent; border: 1px solid $accent; color: $on_accent;
    font-weight: 600; padding: 9px 20px;
}
QPushButton[role="primary"]:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton[role="primary"]:pressed { background: $accent_pressed; border-color: $accent_pressed; }
QPushButton[role="primary"]:disabled { background: $surface2; border-color: $border_soft; color: $text_muted; }

QPushButton[role="danger"] { background: transparent; border: 1px solid $danger; color: $danger; }
QPushButton[role="danger"]:hover { background: $danger; color: #FFFFFF; }
QPushButton[role="danger"]:disabled { border-color: $border_soft; color: $text_muted; background: transparent; }

QPushButton[role="ghost"] { background: transparent; border: none; color: $text_muted; padding: 6px 8px; }
QPushButton[role="ghost"]:hover { background: $surface2; color: $text; }
QPushButton[role="ghost"]:disabled { color: $border; background: transparent; }

QPushButton[chip="true"] {
    background: $chip_bg; border: 1px solid $border_soft; border-radius: 8px;
    padding: 6px 6px; font-size: 12px; color: $text; min-height: 18px;
}
QPushButton[chip="true"]:hover { border-color: $accent; }
QPushButton[chip="true"]:checked {
    background: $chip_checked_bg; border: 1px solid $accent; color: $accent; font-weight: 600;
}
QPushButton[segment="true"] {
    background: transparent; border: none; border-radius: 8px; padding: 8px 18px;
    color: $text_muted; font-weight: 500;
}
QPushButton[segment="true"]:hover { color: $text; }
QPushButton[segment="true"]:checked { background: $accent_soft; color: $accent; font-weight: 600; }
QPushButton[segment="true"]:focus { border: none; }
QFrame[segmentBar="true"] { background: $surface2; border: 1px solid $border_soft; border-radius: 10px; }

QToolButton { background: transparent; border: none; border-radius: 6px; padding: 4px; }
QToolButton:hover { background: $surface_hover; }

/* ---------- inputs ---------- */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: $input_bg; border: 1px solid $border; border-radius: 8px;
    padding: 5px 9px; min-height: 20px; color: $text;
    selection-background-color: $selection; selection-color: $text;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus { border: 1px solid $accent; }
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {
    color: $text_muted; background: $surface2; border-color: $border_soft;
}
QLineEdit[invalid="true"] { border: 1px solid $danger; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox::down-arrow { image: url("$chevron_icon"); width: 12px; height: 12px; }
QComboBox QAbstractItemView {
    background: $surface2; border: 1px solid $border; padding: 4px;
    selection-background-color: $selection; selection-color: $text; outline: 0;
}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {
    width: 16px; border: none; background: transparent;
}

QCheckBox { spacing: 8px; color: $text; }
QCheckBox::indicator { width: 16px; height: 16px; border-radius: 4px; border: 1px solid $border; background: $input_bg; }
QCheckBox::indicator:hover { border-color: $accent; }
QCheckBox::indicator:checked { background: $accent; border-color: $accent; image: url("$check_icon"); }
QCheckBox:focus::indicator { border: 1px solid $accent; }
QCheckBox:disabled { color: $text_muted; }

QSlider::groove:horizontal { height: 4px; background: $surface2; border-radius: 2px; }
QSlider::sub-page:horizontal { background: $accent; border-radius: 2px; }
QSlider::handle:horizontal { width: 14px; height: 14px; margin: -6px 0; border-radius: 7px; background: $accent; }
QSlider::handle:horizontal:hover { background: $accent_hover; }
QSlider:disabled::handle:horizontal, QSlider:disabled::sub-page:horizontal { background: $border; }

/* ---------- drop area ---------- */
QFrame[drop="true"] { background: $surface; border: 1.5px dashed $border; border-radius: 12px; }
QFrame[drop="true"]:hover { border-color: $accent; }
QFrame[drop="true"][drag="true"] { border: 1.5px dashed $accent; background: $accent_soft; }

/* ---------- table ---------- */
QTableWidget {
    background: $surface; border: 1px solid $border_soft; border-radius: 12px;
    gridline-color: transparent; selection-background-color: $selection; selection-color: $text;
}
QTableWidget::item { padding: 4px 8px; border: none; border-bottom: 1px solid $border_soft; }
QTableWidget::item:selected { background: $selection; color: $text; }
QHeaderView::section {
    background: $surface; color: $text_muted; border: none;
    border-bottom: 1px solid $border_soft; padding: 8px 8px; font-size: 12px; font-weight: 600;
}
QTableCornerButton::section { background: $surface; border: none; }

/* ---------- progress ---------- */
QProgressBar { background: $surface2; border: none; border-radius: 4px; text-align: center; color: transparent; }
QProgressBar::chunk { background: $accent; border-radius: 4px; }

/* ---------- scroll ---------- */
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $scrollbar; border-radius: 4px; min-height: 24px; }
QScrollBar::handle:vertical:hover { background: $scrollbar_hover; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: $scrollbar; border-radius: 4px; min-width: 24px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }

/* ---------- splitters & editable combos ---------- */
QSplitter::handle { background: transparent; }
QSplitter::handle:horizontal { width: 8px; }
QSplitter::handle:vertical { height: 8px; }
QSplitter::handle:hover { background: $accent_soft; border-radius: 3px; }
QSplitter::handle:pressed { background: $accent; border-radius: 3px; }
QComboBox QLineEdit { border: none; background: transparent; padding: 0; min-height: 0; }
QComboBox QLineEdit:focus { border: none; }

/* ---------- menus & lists ---------- */
QMenu { background: $surface2; border: 1px solid $border; border-radius: 8px; padding: 6px; }
QMenu::item { padding: 6px 18px; border-radius: 6px; }
QMenu::item:selected { background: $selection; }
QMenu::separator { height: 1px; background: $border; margin: 4px 6px; }

QListWidget {
    background: $input_bg; border: 1px solid $border; border-radius: 10px;
    padding: 4px; outline: 0;
}
QListWidget::item { padding: 8px 10px; border-radius: 6px; margin: 2px 0; }
QListWidget::item:selected { background: $selection; color: $text; }
QListWidget::item:hover { background: $surface2; }

QMessageBox { background: $surface; }
"""
)


def build_qss(theme: str) -> str:
    pal = palette(theme)
    icons_dir = str(ICONS_DIR).replace("\\", "/")
    values = dict(pal)
    values["check_icon"] = f"{icons_dir}/check.svg"
    values["chevron_icon"] = f"{icons_dir}/chevron-down-{'dark' if theme == 'dark' else 'light'}.svg"
    return _QSS.substitute(values)
