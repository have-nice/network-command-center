"""Reusable, hand painted widgets (no external charting dependency)."""

from __future__ import annotations

import math
import time
from typing import Iterable, Sequence

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from core.health import HealthSnapshot
from ui import theme


# ---------------------------------------------------------------- primitives
def clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


def glyph_label(glyph: str, size: float = 11, color: str = theme.ACCENT) -> QLabel:
    label = QLabel(glyph)
    label.setFont(theme.icon_font(size))
    label.setStyleSheet(f"color: {color}; background: transparent;")
    return label


def label(text: str, object_name: str = "", font: object = None) -> QLabel:
    widget = QLabel(text)
    if object_name:
        widget.setObjectName(object_name)
    if font:
        widget.setFont(font)
    return widget


def divider() -> QFrame:
    line = QFrame()
    line.setFixedHeight(1)
    line.setStyleSheet(f"background-color: {theme.BORDER_SOFT}; border: none;")
    return line


class Card(QFrame):
    """Rounded panel with an optional title row."""

    def __init__(self, title: str = "", hint: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(16, 14, 16, 14)
        self._layout.setSpacing(12)
        self.header: QHBoxLayout | None = None
        if title:
            self.header = QHBoxLayout()
            self.header.setSpacing(8)
            title_label = label(title, "SectionTitle")
            title_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
            self.header.addWidget(title_label)
            if hint:
                hint_label = label(hint, "SectionHint")
                hint_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
                self.header.addWidget(hint_label)
            self.header.addStretch(1)
            self._layout.addLayout(self.header)

    def body(self) -> QVBoxLayout:
        return self._layout

    def add(self, widget: QWidget, stretch: int = 0) -> QWidget:
        self._layout.addWidget(widget, stretch)
        return widget

    def add_header_widget(self, widget: QWidget) -> QWidget:
        if self.header is not None:
            self.header.addWidget(widget)
        return widget


class StatCard(QFrame):
    def __init__(
        self,
        title: str,
        value: str = "—",
        hint: str = "",
        accent: str = theme.ACCENT,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self._accent = accent
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(2)

        top = QHBoxLayout()
        top.setSpacing(8)
        self._label = label(title.upper(), "StatLabel")
        top.addWidget(self._label)
        top.addStretch(1)
        self._icon = glyph_label("", 11, accent)
        top.addWidget(self._icon)
        layout.addLayout(top)

        self._value = label(value, "StatValue")
        layout.addWidget(self._value)
        self._hint = label(hint, "StatHint")
        layout.addWidget(self._hint)
        self.setMinimumHeight(94)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_icon(self, glyph: str) -> None:
        self._icon.setText(glyph)

    def set_value(self, value: str, hint: str | None = None, color: str | None = None) -> None:
        self._value.setText(value)
        self._value.setStyleSheet(f"color: {color or theme.TEXT};")
        if hint is not None:
            self._hint.setText(hint)


class StatusPill(QLabel):
    def __init__(self, status: str = "unknown", parent=None) -> None:
        super().__init__(parent)
        self.set_status(status)

    def set_status(self, status: str) -> None:
        color = theme.status_color(status)
        text = {"online": "Online", "offline": "Offline", "unknown": "Unknown"}.get(
            status, status.title()
        )
        self.setText(f"  {text}  ")
        self.setStyleSheet(
            f"background-color: {QColor(color).name()}22; color: {color};"
            "border-radius: 8px; padding: 3px 8px; font-size: 8.6pt; font-weight: 600;"
        )


class Badge(QLabel):
    def __init__(self, text: str = "", tone: str = "info", parent=None) -> None:
        super().__init__(text, parent)
        self.set_tone(tone)

    def set_tone(self, tone: str) -> None:
        names = {
            "info": "Badge",
            "ok": "BadgeOk",
            "warn": "BadgeWarn",
            "danger": "BadgeDanger",
            "muted": "BadgeMuted",
        }
        self.setObjectName(names.get(tone, "Badge"))
        self.style().unpolish(self)
        self.style().polish(self)


# ------------------------------------------------------------------ charts
class Sparkline(QWidget):
    """Compact latency trend used inside the device table."""

    def __init__(self, parent=None, color: str = theme.ACCENT, max_points: int = 45) -> None:
        super().__init__(parent)
        self._points: list[float | None] = []
        self._color = color
        self._max_points = max_points
        self.setMinimumHeight(22)
        self.setMinimumWidth(70)

    def set_color(self, color: str) -> None:
        self._color = color
        self.update()

    def set_points(self, points: Iterable[float | None]) -> None:
        self._points = list(points)[-self._max_points :]
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        if not self._points:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(2, 4, -2, -4)
        values = [p for p in self._points if p is not None]
        if not values:
            painter.setPen(QPen(theme.qcolor(theme.OFFLINE, 120), 1, Qt.PenStyle.DashLine))
            painter.drawLine(rect.left(), rect.center().y(), rect.right(), rect.center().y())
            return
        low = min(values)
        high = max(values)
        span = max(high - low, 4.0)
        step = rect.width() / max(len(self._points) - 1, 1)

        def y_of(value: float) -> float:
            return rect.bottom() - (value - low) / span * rect.height()

        path = QPainterPath()
        pen_down = False
        for index, value in enumerate(self._points):
            x = rect.left() + index * step
            if value is None:
                pen_down = False
                continue
            point = QPointF(x, y_of(value))
            if pen_down:
                path.lineTo(point)
            else:
                path.moveTo(point)
                pen_down = True

        painter.setPen(QPen(theme.qcolor(self._color, 200), 1.4))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

        if self._points and self._points[-1] is not None:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.qcolor(self._color))
            painter.drawEllipse(QPointF(rect.right(), y_of(self._points[-1])), 2.2, 2.2)


def _nice_step(value: float) -> float:
    """Round a tick step up to 1/2/2.5/5 x a power of ten."""
    if value <= 0:
        return 1.0
    exponent = math.floor(math.log10(value))
    base = 10.0**exponent
    for multiple in (1.0, 2.0, 2.5, 5.0, 10.0):
        if value <= multiple * base:
            return multiple * base
    return 10.0 * base


class LatencyChart(QWidget):
    """Larger time series with grid, labels and an optional threshold line."""

    def __init__(self, parent=None, color: str = theme.ACCENT) -> None:
        super().__init__(parent)
        self._series: list[tuple[float, float]] = []
        self._color = color
        self._threshold: float | None = None
        self._window: float | None = None
        self._empty_text = "No measurements yet"
        self.setMinimumHeight(160)

    def set_color(self, color: str) -> None:
        self._color = color
        self.update()

    def set_threshold(self, value: float | None) -> None:
        self._threshold = value
        self.update()

    def set_empty_text(self, text: str) -> None:
        self._empty_text = text
        self.update()

    def set_window(self, seconds: float | None) -> None:
        """Fix the x-axis to the last ``seconds`` instead of the data extent."""
        self._window = seconds
        self.update()

    def set_series(self, series: Sequence[tuple[float, float]]) -> None:
        self._series = list(series)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        outer = QRectF(self.rect()).adjusted(2, 6, -2, -2)
        left_gutter = 36.0
        bottom_gutter = 18.0
        plot = QRectF(
            outer.left() + left_gutter,
            outer.top() + 4,
            outer.width() - left_gutter - 6,
            outer.height() - bottom_gutter - 4,
        )

        painter.setFont(theme.ui_font(7.6))
        metrics = QFontMetrics(painter.font())

        if not self._series:
            painter.setPen(theme.qcolor(theme.DIM))
            painter.drawText(outer, Qt.AlignmentFlag.AlignCenter, self._empty_text)
            return

        values = [v for _, v in self._series]
        peak = max(max(values), self._threshold or 0)
        step = _nice_step(max(peak, 10.0) / 4)
        high = step * 4
        low = 0.0
        # horizontal grid + y labels
        for index in range(5):
            fraction = index / 4
            y = plot.bottom() - plot.height() * fraction
            painter.setPen(QPen(theme.qcolor(theme.BORDER_SOFT), 1))
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            painter.setPen(theme.qcolor(theme.DIM))
            text = f"{low + (high - low) * fraction:.0f}"
            painter.drawText(
                QRectF(plot.left() - left_gutter, y - 8, left_gutter - 6, 16),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                text,
            )

        start_t = self._series[0][0]
        end_t = self._series[-1][0]
        if self._window:
            end_t = time.time()
            start_t = end_t - self._window
        span = max(end_t - start_t, 1.0)

        def x_of(t: float) -> float:
            return plot.left() + (t - start_t) / span * plot.width()

        def y_of(v: float) -> float:
            return plot.bottom() - (v - low) / (high - low) * plot.height()

        # threshold
        if self._threshold:
            pen = QPen(theme.qcolor(theme.WARN, 110), 1, Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.drawLine(
                QPointF(plot.left(), y_of(self._threshold)),
                QPointF(plot.right(), y_of(self._threshold)),
            )

        line = QPainterPath()
        area = QPainterPath()
        for index, (t, value) in enumerate(self._series):
            point = QPointF(x_of(t), y_of(value))
            if index == 0:
                line.moveTo(point)
                area.moveTo(QPointF(point.x(), plot.bottom()))
                area.lineTo(point)
            else:
                line.lineTo(point)
                area.lineTo(point)
        area.lineTo(QPointF(x_of(end_t), plot.bottom()))
        area.closeSubpath()

        if len(self._series) > 1:
            gradient = QLinearGradient(QPointF(0, plot.top()), QPointF(0, plot.bottom()))
            gradient.setColorAt(0.0, theme.qcolor(self._color, 70))
            gradient.setColorAt(1.0, theme.qcolor(self._color, 0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(gradient))
            painter.drawPath(area)

            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(theme.qcolor(self._color, 235), 1.8))
            painter.drawPath(line)
        else:
            # A single sample has no line: draw it as a dot so it stays visible.
            point = QPointF(x_of(self._series[0][0]), y_of(self._series[0][1]))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.qcolor(self._color, 235))
            painter.drawEllipse(point, 3.2, 3.2)

        # x labels: elapsed minutes
        painter.setPen(theme.qcolor(theme.DIM))
        for index in range(4):
            t = start_t + span * index / 3
            seconds = (end_t - t) / 1.0
            if index == 3:
                text = "now"
            elif span >= 7200:
                text = f"-{seconds / 3600:.0f}h"
            else:
                text = f"-{seconds / 60:.0f}m"
            x = x_of(t)
            painter.drawText(
                QRectF(x - 26, plot.bottom() + 3, 52, 14),
                Qt.AlignmentFlag.AlignCenter,
                text,
            )
        del metrics


class ScoreRing(QWidget):
    def __init__(self, parent=None, size: int = 92) -> None:
        super().__init__(parent)
        self._score = 0
        self._color = theme.ONLINE
        self.setFixedSize(size, size)

    def set_score(self, score: int, color: str) -> None:
        self._score = max(0, min(100, int(score)))
        self._color = color
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(7, 7, -7, -7)
        pen = QPen(theme.qcolor(theme.BORDER), 7)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawArc(rect, 0, 360 * 16)

        arc = QPen(theme.qcolor(self._color), 7)
        arc.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(arc)
        painter.drawArc(rect, 90 * 16, -int(360 * 16 * self._score / 100))

        painter.setPen(theme.qcolor(theme.TEXT))
        font = theme.ui_font(17, theme.QFont.Weight.Bold)
        painter.setFont(font)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, str(self._score))


class HealthBanner(QFrame):
    """Top-of-dashboard verdict with the health engine findings."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        outer = QHBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 16)
        outer.setSpacing(18)

        self.ring = ScoreRing()
        outer.addWidget(self.ring, 0, Qt.AlignmentFlag.AlignTop)

        right = QVBoxLayout()
        right.setSpacing(6)
        self.headline = label("Network is healthy", "SectionTitle")
        self.headline.setFont(theme.ui_font(13, theme.QFont.Weight.DemiBold))
        self.sub = label("Waiting for the first scan", "Muted")
        right.addWidget(self.headline)
        right.addWidget(self.sub)

        self.findings_host = QWidget()
        self.findings_layout = QVBoxLayout(self.findings_host)
        self.findings_layout.setContentsMargins(0, 4, 0, 0)
        self.findings_layout.setSpacing(6)
        right.addWidget(self.findings_host)
        outer.addLayout(right, 1)

    def set_snapshot(self, snapshot: HealthSnapshot) -> None:
        color = {
            "healthy": theme.ONLINE,
            "degraded": theme.WARN,
            "critical": theme.CRITICAL,
        }.get(snapshot.level, theme.MUTED)
        self.ring.set_score(snapshot.score, color)
        self.headline.setText(snapshot.headline)
        self.headline.setStyleSheet(f"color: {color};")
        parts = [
            f"{snapshot.online} online",
            f"{snapshot.offline} offline",
        ]
        if snapshot.avg_latency:
            parts.append(f"{snapshot.avg_latency:.0f} ms average")
        if snapshot.gateway_ip:
            state = "reachable" if snapshot.gateway_online else (
                "no data" if snapshot.gateway_online is None else "unreachable"
            )
            parts.append(f"gateway {state}")
        self.sub.setText("  ·  ".join(parts))

        clear_layout(self.findings_layout)
        findings = snapshot.findings[:4] or []
        for finding in findings:
            row = QHBoxLayout()
            row.setSpacing(8)
            dot = QLabel("●")
            dot.setStyleSheet(f"color: {theme.severity_color(finding.severity)};")
            dot.setFixedWidth(12)
            row.addWidget(dot, 0, Qt.AlignmentFlag.AlignTop)
            text = QLabel(
                f"<b>{finding.title}</b> — <span style='color:{theme.MUTED}'>{finding.detail}</span>"
            )
            text.setWordWrap(True)
            text.setTextFormat(Qt.TextFormat.RichText)
            text.setStyleSheet("font-size: 8.8pt; color: #C7D3E1;")
            row.addWidget(text, 1)
            host = QWidget()
            host.setLayout(row)
            self.findings_layout.addWidget(host)


class EmptyState(QWidget):
    def __init__(
        self,
        glyph: str = "\uE721",
        title: str = "Nothing here yet",
        text: str = "",
        action_text: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(10)
        icon = QLabel(glyph)
        icon.setFont(theme.icon_font(30))
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setStyleSheet(f"color: {theme.qcolor(theme.ACCENT, 150).name(QColor.NameFormat.HexArgb)};")
        layout.addWidget(icon)
        heading = QLabel(title)
        heading.setFont(theme.ui_font(11, theme.QFont.Weight.DemiBold))
        heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(heading)
        if text:
            body = QLabel(text)
            body.setWordWrap(True)
            body.setAlignment(Qt.AlignmentFlag.AlignCenter)
            body.setStyleSheet(f"color: {theme.MUTED}; max-width: 420px;")
            layout.addWidget(body)
        self.button: QPushButton | None = None
        if action_text:
            self.button = QPushButton(action_text)
            self.button.setObjectName("Primary")
            self.button.setCursor(Qt.CursorShape.PointingHandCursor)
            layout.addWidget(self.button, 0, Qt.AlignmentFlag.AlignHCenter)


class KeyValueGrid(QWidget):
    """Simple two column detail list."""

    def __init__(self, parent=None, columns: int = 2) -> None:
        super().__init__(parent)
        self._grid = QHBoxLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(20)
        self._columns = columns
        self._values: dict[str, QLabel] = {}
        self._column_layouts = []
        for _ in range(columns):
            column = QVBoxLayout()
            column.setSpacing(8)
            self._column_layouts.append(column)
            self._grid.addLayout(column, 1)

    def add(self, key: str, value: str = "—") -> None:
        target = self._column_layouts[len(self._values) % self._columns]
        row = QHBoxLayout()
        row.setSpacing(8)
        name = QLabel(key)
        name.setStyleSheet(f"color: {theme.DIM}; font-size: 8.6pt;")
        name.setFixedWidth(96)
        val = QLabel(value)
        val.setStyleSheet(f"color: {theme.TEXT_SOFT}; font-size: 8.9pt;")
        val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(name)
        row.addWidget(val, 1)
        host = QWidget()
        host.setLayout(row)
        target.addWidget(host)
        self._values[key] = val

    def set(self, key: str, value: str) -> None:
        if key in self._values:
            self._values[key].setText(value or "—")


class ClickableRow(QFrame):
    clicked = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("InnerPanel")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class MiniBar(QWidget):
    """Thin proportional bar used in the 'slowest devices' list."""

    def __init__(self, color: str = theme.ONLINE, parent=None) -> None:
        super().__init__(parent)
        self._fraction = 0.0
        self._color = color
        self.setFixedHeight(4)
        self.setMinimumWidth(40)

    def set_fraction(self, fraction: float, color: str | None = None) -> None:
        self._fraction = max(0.0, min(1.0, fraction))
        if color:
            self._color = color
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = QRectF(self.rect())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.qcolor(theme.BORDER))
        painter.drawRoundedRect(track, 2, 2)
        if self._fraction > 0:
            filled = QRectF(track.left(), track.top(), track.width() * self._fraction, track.height())
            painter.setBrush(theme.qcolor(self._color))
            painter.drawRoundedRect(filled, 2, 2)
        painter.end()


class ToolbarButton(QPushButton):
    def __init__(self, text: str, glyph: str = "", parent=None) -> None:
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if glyph:
            self.setIcon(glyph_icon(glyph))


def glyph_icon(glyph: str, color: str = theme.TEXT_SOFT, size: int = 14):
    """Render a Segoe MDL2 glyph as a QIcon (text buttons cannot show glyphs)."""
    from PySide6.QtGui import QIcon, QPixmap

    pixmap = QPixmap(size * 2, size * 2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setFont(theme.icon_font(size))
    painter.setPen(theme.qcolor(color))
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, glyph)
    painter.end()
    return QIcon(pixmap)
