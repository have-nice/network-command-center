"""Visual language for the command center: palette, fonts and stylesheet."""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PySide6.QtCore import QRectF, Qt

# --------------------------------------------------------------------- palette
BG = "#070B11"
SIDEBAR = "#0A0F16"
CARD = "#0E1620"
CARD_HOVER = "#121C28"
CARD_ALT = "#0B131C"
BORDER = "#1B2735"
BORDER_SOFT = "#152030"
TEXT = "#E7EEF6"
TEXT_SOFT = "#B7C4D4"
MUTED = "#8595AA"
DIM = "#5D6E82"
ACCENT = "#38BDF8"
ACCENT_DARK = "#0284C7"
ACCENT_SOFT = "rgba(56, 189, 248, 0.14)"
ONLINE = "#34D399"
ONLINE_SOFT = "rgba(52, 211, 153, 0.14)"
OFFLINE = "#F87171"
OFFLINE_SOFT = "rgba(248, 113, 113, 0.14)"
WARN = "#FBBF24"
WARN_SOFT = "rgba(251, 191, 36, 0.14)"
CRITICAL = "#FB7185"
INFO = "#60A5FA"
VIOLET = "#A78BFA"
PC = "#22D3EE"
PC_SOFT = "rgba(34, 211, 238, 0.16)"
RANDOM_MAC = "#C084FC"
RANDOM_MAC_SOFT = "rgba(192, 132, 252, 0.16)"
UNKNOWN_COLOR = "#64748B"

STATUS_COLORS = {
    "online": ONLINE,
    "offline": OFFLINE,
    "unknown": UNKNOWN_COLOR,
}

SEVERITY_COLORS = {
    "critical": CRITICAL,
    "warning": WARN,
    "info": INFO,
}

# Segoe MDL2 Assets glyphs used across the UI.
ICON = {
    "dashboard": "\uE80F",
    "devices": "\uE71D",
    "topology": "\uE774",
    "alerts": "\uE7BA",
    "scanner": "\uE721",
    "settings": "\uE713",
    "refresh": "\uE72C",
    "play": "\uE768",
    "stop": "\uE71A",
    "ping": "\uE7C1",
    "power": "\uE7E8",
    "route": "\uE81C",
    "lock": "\uE72E",
    "search": "\uE721",
    "chevron": "\uE76C",
    "add": "\uE710",
    "delete": "\uE74D",
    "save": "\uE74E",
    "star": "\uE734",
    "star_filled": "\uE735",
    "info": "\uE946",
    "warning": "\uE7BA",
    "check": "\uE73E",
    "close": "\uE711",
    "export": "\uE896",
    "import": "\uE895",
    "wifi": "\uE701",
    "history": "\uE81C",
    "activity": "\uE9D9",
    "globe": "\uE774",
}

FONT_UI = "Segoe UI"
FONT_ICON = "Segoe MDL2 Assets"
FONT_MONO = "Cascadia Mono"


def ui_font(size: float = 9.5, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    font = QFont(FONT_UI, int(size))
    font.setPointSizeF(size)
    font.setWeight(weight)
    font.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
    return font


def icon_font(size: float = 10.0) -> QFont:
    font = QFont(FONT_ICON, int(size))
    font.setPointSizeF(size)
    return font


def mono_font(size: float = 9.0) -> QFont:
    font = QFont(FONT_MONO, int(size))
    font.setPointSizeF(size)
    font.setStyleHint(QFont.StyleHint.Monospace)
    return font


def status_color(status: str) -> str:
    return STATUS_COLORS.get(status or "unknown", UNKNOWN_COLOR)


def severity_color(severity: str) -> str:
    return SEVERITY_COLORS.get(severity or "info", INFO)


def qcolor(value: str, alpha: int | None = None) -> QColor:
    color = QColor(value)
    if alpha is not None:
        color.setAlpha(alpha)
    return color


def make_app_icon(size: int = 256) -> QIcon:
    """Paint the application icon so no asset file is required."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    rect = QRectF(size * 0.04, size * 0.04, size * 0.92, size * 0.92)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(qcolor("#0E1620"))
    painter.drawRoundedRect(rect, size * 0.22, size * 0.22)

    painter.setBrush(Qt.BrushStyle.NoBrush)
    pen = QPen(qcolor(ACCENT, 90))
    pen.setWidthF(size * 0.012)
    painter.setPen(pen)
    painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), size * 0.22, size * 0.22)

    # Three concentric "radar" arcs with a node at the center.
    center = rect.center()
    for index, radius in enumerate((size * 0.30, size * 0.22, size * 0.14)):
        arc_pen = QPen(qcolor(ACCENT, 220 - index * 55))
        arc_pen.setWidthF(size * 0.035)
        arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(arc_pen)
        arc_rect = QRectF(center.x() - radius, center.y() - radius, radius * 2, radius * 2)
        painter.drawArc(arc_rect, 200 * 16, 140 * 16)

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(qcolor(ONLINE))
    dot = size * 0.075
    painter.drawEllipse(center, dot, dot)
    painter.end()
    return QIcon(pixmap)


def QPenFactory(width: float):  # legacy helper kept for compatibility
    pen = QPen(qcolor(ACCENT))
    pen.setWidthF(width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    return pen


STYLESHEET = f"""
* {{
    outline: none;
}}
QWidget {{
    background-color: transparent;
    color: {TEXT};
    font-family: "{FONT_UI}";
    font-size: 9.5pt;
}}
QMainWindow, QDialog {{
    background-color: {BG};
}}
QToolTip {{
    background-color: {CARD_HOVER};
    color: {TEXT};
    border: 1px solid {BORDER};
    padding: 6px 9px;
    border-radius: 6px;
}}
#Sidebar {{
    background-color: {SIDEBAR};
    border-right: 1px solid {BORDER_SOFT};
}}
#SidebarFooter {{
    background-color: transparent;
    border-top: 1px solid {BORDER_SOFT};
}}
#BrandName {{
    color: {TEXT};
    font-size: 10.5pt;
    font-weight: 700;
}}
#BrandTag {{
    color: {DIM};
    font-size: 8pt;
    letter-spacing: 1px;
}}
#NavSection {{
    color: {DIM};
    font-size: 7.8pt;
    font-weight: 600;
    letter-spacing: 1.4px;
    padding-left: 12px;
}}
QPushButton#NavButton {{
    background-color: transparent;
    border: none;
    border-radius: 8px;
    color: {MUTED};
    text-align: left;
    padding: 9px 12px;
    font-size: 9.5pt;
}}
QPushButton#NavButton:hover {{
    background-color: {CARD};
    color: {TEXT};
}}
QPushButton#NavButton:checked {{
    background-color: {ACCENT_SOFT};
    color: {ACCENT};
    font-weight: 600;
}}
QFrame#Header {{
    background-color: {SIDEBAR};
    border-bottom: 1px solid {BORDER_SOFT};
}}
#PageTitle {{
    font-size: 15pt;
    font-weight: 700;
    color: {TEXT};
}}
#PageSubtitle {{
    font-size: 9pt;
    color: {MUTED};
}}
#SectionTitle {{
    font-size: 10.5pt;
    font-weight: 600;
    color: {TEXT};
}}
#SectionHint {{
    font-size: 8.6pt;
    color: {DIM};
}}
#Card {{
    background-color: {CARD};
    border: 1px solid {BORDER};
    border-radius: 12px;
}}
#CardTight {{
    background-color: {CARD};
    border: 1px solid {BORDER};
    border-radius: 10px;
}}
#InnerPanel {{
    background-color: {CARD_ALT};
    border: 1px solid {BORDER_SOFT};
    border-radius: 10px;
}}
#StatValue {{
    font-size: 22pt;
    font-weight: 700;
    color: {TEXT};
}}
#StatLabel {{
    font-size: 8.4pt;
    font-weight: 600;
    color: {MUTED};
    letter-spacing: 1px;
}}
#StatHint {{
    font-size: 8.4pt;
    color: {DIM};
}}
#Muted {{
    color: {MUTED};
}}
#Dim {{
    color: {DIM};
}}
#Mono {{
    font-family: "{FONT_MONO}";
    font-size: 9pt;
    color: {TEXT_SOFT};
}}
#IconLabel {{
    font-family: "{FONT_ICON}";
    color: {ACCENT};
}}
QPushButton {{
    background-color: {CARD_HOVER};
    border: 1px solid {BORDER};
    border-radius: 8px;
    color: {TEXT};
    padding: 7px 14px;
}}
QPushButton:hover {{
    background-color: #17222F;
    border-color: #263447;
}}
QPushButton:pressed {{
    background-color: #0F1822;
}}
QPushButton:disabled {{
    color: {DIM};
    background-color: {CARD_ALT};
    border-color: {BORDER_SOFT};
}}
QPushButton#Primary {{
    background-color: {ACCENT_DARK};
    border: 1px solid {ACCENT};
    color: #041018;
    font-weight: 600;
}}
QPushButton#Primary:hover {{
    background-color: {ACCENT};
}}
QPushButton#Primary:disabled {{
    background-color: #123243;
    border-color: #1B4557;
    color: {DIM};
}}
QPushButton#Danger {{
    background-color: transparent;
    border: 1px solid #4A2230;
    color: {OFFLINE};
}}
QPushButton#Danger:hover {{
    background-color: {OFFLINE_SOFT};
}}
QPushButton#Ghost {{
    background-color: transparent;
    border: 1px solid {BORDER};
    color: {TEXT_SOFT};
    padding: 6px 11px;
}}
QPushButton#Ghost:hover {{
    border-color: #2B3C51;
    color: {TEXT};
}}
QPushButton#LinkButton {{
    background: transparent;
    border: none;
    color: {ACCENT};
    padding: 2px 4px;
    text-align: left;
}}
QPushButton#LinkButton:hover {{
    color: #7DD3FC;
    text-decoration: underline;
}}
QLineEdit, QSpinBox, QComboBox, QDateTimeEdit, QTimeEdit {{
    background-color: {CARD_ALT};
    border: 1px solid {BORDER};
    border-radius: 7px;
    padding: 6px 9px;
    color: {TEXT};
    selection-background-color: {ACCENT_DARK};
}}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QTimeEdit:focus {{
    border-color: {ACCENT};
}}
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled {{
    color: {DIM};
}}
QComboBox::drop-down {{
    border: none;
    width: 22px;
}}
QComboBox QAbstractItemView {{
    background-color: {CARD_HOVER};
    border: 1px solid {BORDER};
    border-radius: 8px;
    selection-background-color: {ACCENT_SOFT};
    selection-color: {TEXT};
    padding: 4px;
    outline: none;
}}
QSpinBox::up-button, QSpinBox::down-button {{
    background-color: transparent;
    border: none;
    width: 16px;
}}
QCheckBox {{
    spacing: 8px;
    color: {TEXT_SOFT};
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 5px;
    border: 1px solid #2A3A4D;
    background-color: {CARD_ALT};
}}
QCheckBox::indicator:hover {{
    border-color: {ACCENT};
}}
QCheckBox::indicator:checked {{
    background-color: {ACCENT};
    border-color: {ACCENT};
}}
QCheckBox::indicator:disabled {{
    background-color: {CARD_ALT};
    border-color: {BORDER_SOFT};
}}QTableView, QTableWidget {{
    background-color: {CARD};
    alternate-background-color: {CARD_ALT};
    border: 1px solid {BORDER};
    border-radius: 12px;
    gridline-color: transparent;
    selection-background-color: rgba(56, 189, 248, 0.16);
    selection-color: {TEXT};
}}
QTableView::item, QTableWidget::item {{
    padding: 4px 8px;
    border: none;
}}
QHeaderView::section {{
    background-color: {SIDEBAR};
    color: {MUTED};
    padding: 7px 8px;
    border: none;
    border-bottom: 1px solid {BORDER};
    font-size: 8.4pt;
    font-weight: 600;
    letter-spacing: 0.6px;
}}
QHeaderView::section:hover {{
    color: {TEXT};
}}
QTableCornerButton::section {{
    background-color: {SIDEBAR};
    border: none;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: #223041;
    border-radius: 5px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{
    background: #2E4054;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: #223041;
    border-radius: 5px;
    min-width: 28px;
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    width: 0px;
    height: 0px;
}}
QScrollBar::add-page, QScrollBar::sub-page {{
    background: transparent;
}}
QProgressBar {{
    background-color: {CARD_ALT};
    border: 1px solid {BORDER};
    border-radius: 5px;
    height: 6px;
    text-align: center;
    color: transparent;
}}
QProgressBar::chunk {{
    background-color: {ACCENT};
    border-radius: 4px;
}}
QTabWidget::pane {{
    border: 1px solid {BORDER};
    border-radius: 10px;
    background-color: {CARD};
    top: -1px;
}}
QTabBar::tab {{
    background: transparent;
    color: {MUTED};
    padding: 6px 11px;
    margin-right: 3px;
    border-radius: 7px;
    font-size: 9pt;
}}
QTabBar::tab:selected {{
    background-color: {ACCENT_SOFT};
    color: {ACCENT};
    font-weight: 600;
}}
QTabBar::tab:hover {{
    color: {TEXT};
}}
QSplitter::handle {{
    background-color: transparent;
    width: 10px;
    height: 10px;
}}
QMenu {{
    background-color: {CARD_HOVER};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 6px;
}}
QMenu::item {{
    padding: 7px 22px 7px 12px;
    border-radius: 6px;
    color: {TEXT_SOFT};
}}
QMenu::item:selected {{
    background-color: {ACCENT_SOFT};
    color: {TEXT};
}}
QMenu::separator {{
    height: 1px;
    background-color: {BORDER};
    margin: 5px 8px;
}}
QStatusBar {{
    background-color: {SIDEBAR};
    border-top: 1px solid {BORDER_SOFT};
    color: {MUTED};
}}
QStatusBar::item {{
    border: none;
}}
QDialog {{
    background-color: {BG};
}}
QGroupBox {{
    border: 1px solid {BORDER};
    border-radius: 10px;
    margin-top: 14px;
    padding-top: 6px;
    color: {MUTED};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    font-weight: 600;
}}
QLabel#Badge {{
    background-color: {ACCENT_SOFT};
    color: {ACCENT};
    border-radius: 8px;
    padding: 3px 9px;
    font-size: 8.4pt;
    font-weight: 600;
}}
QLabel#BadgeWarn {{
    background-color: {WARN_SOFT};
    color: {WARN};
    border-radius: 8px;
    padding: 3px 9px;
    font-size: 8.4pt;
    font-weight: 600;
}}
QLabel#BadgeDanger {{
    background-color: {OFFLINE_SOFT};
    color: {OFFLINE};
    border-radius: 8px;
    padding: 3px 9px;
    font-size: 8.4pt;
    font-weight: 600;
}}
QLabel#BadgeOk {{
    background-color: {ONLINE_SOFT};
    color: {ONLINE};
    border-radius: 8px;
    padding: 3px 9px;
    font-size: 8.4pt;
    font-weight: 600;
}}
QLabel#BadgeMuted {{
    background-color: rgba(148, 163, 184, 0.12);
    color: {MUTED};
    border-radius: 8px;
    padding: 3px 9px;
    font-size: 8.4pt;
}}
QScrollArea {{
    background-color: transparent;
    border: none;
}}
QScrollArea > QWidget > QWidget {{
    background-color: transparent;
}}
"""


def _asset_dir():
    import tempfile
    from pathlib import Path

    folder = Path(tempfile.gettempdir()) / "network-command-center"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _check_asset() -> str:
    """Paint a check mark once and return a stylesheet-friendly path."""
    path = _asset_dir() / "check.png"
    if not path.exists():
        pixmap = QPixmap(32, 32)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(qcolor("#041018"))
        pen.setWidthF(4.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawLine(8, 17, 14, 23)
        painter.drawLine(14, 23, 24, 9)
        painter.end()
        pixmap.save(str(path), "PNG")
    return path.as_posix()


def stylesheet() -> str:
    """Full application stylesheet; requires a QApplication instance."""
    return STYLESHEET + f"""
QCheckBox::indicator:checked {{
    image: url("{_check_asset()}");
}}
"""
