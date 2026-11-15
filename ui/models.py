"""Table models and delegates for the device list."""

from __future__ import annotations

import time
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPointF, QRectF, QSortFilterProxyModel, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from core.controller import Controller
from database.repositories import UNKNOWN, Device
from ui import theme

SORT_ROLE = Qt.ItemDataRole.UserRole + 2
DEVICE_ID_ROLE = Qt.ItemDataRole.UserRole + 1

COLUMNS = [
    ("status", "STATUS", 96),
    ("name", "DEVICE", 210),
    ("ip", "IP ADDRESS", 128),
    ("mac", "MAC ADDRESS", 148),
    ("vendor", "MANUFACTURER", 176),
    ("type", "TYPE", 108),
    ("trend", "TREND", 104),
    ("latency", "LATENCY", 84),
    ("loss", "LOSS", 66),
    ("seen", "LAST SEEN", 96),
]


def humanize_age(timestamp: float | None) -> str:
    if not timestamp:
        return "—"
    delta = max(0.0, time.time() - timestamp)
    if delta < 5:
        return "just now"
    if delta < 60:
        return f"{int(delta)}s ago"
    if delta < 3600:
        return f"{int(delta // 60)}m ago"
    if delta < 86400:
        return f"{int(delta // 3600)}h ago"
    return f"{int(delta // 86400)}d ago"


class DeviceTableModel(QAbstractTableModel):
    def __init__(self, controller: Controller, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self._rows: list[Device] = []
        self._row_of: dict[int, int] = {}

    # ------------------------------------------------------------ structure
    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLUMNS[section][1]
        return None

    def refresh(self) -> None:
        self.beginResetModel()
        self._rows = sorted(
            self.controller.devices.values(),
            key=lambda d: tuple(int(p) for p in (d.ip_address or "999.999.999.999").split("."))
            if d.ip_address and all(p.isdigit() for p in d.ip_address.split("."))
            else (999, 999, 999, 999),
        )
        self._row_of = {device.id: index for index, device in enumerate(self._rows)}
        self.endResetModel()

    def device_at(self, row: int) -> Device | None:
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    def row_for(self, device_id: int) -> int:
        return self._row_of.get(device_id, -1)

    def touch(self, device_ids: list[int]) -> None:
        rows = [self._row_of[i] for i in device_ids if i in self._row_of]
        if not rows:
            return
        top, bottom = min(rows), max(rows)
        self.dataChanged.emit(
            self.index(top, 0),
            self.index(bottom, len(COLUMNS) - 1),
            [
                Qt.ItemDataRole.DisplayRole,
                Qt.ItemDataRole.ForegroundRole,
                Qt.ItemDataRole.ToolTipRole,
                SORT_ROLE,
            ],
        )

    # ----------------------------------------------------------------- data
    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        device = self._rows[index.row()]
        state = self.controller.runtime.get(device.id)
        status = state.status if state and state.status else device.status
        column = COLUMNS[index.column()][0]

        if role == DEVICE_ID_ROLE:
            return device.id

        if column == "trend":
            if role == Qt.ItemDataRole.DisplayRole:
                return ""
            return None

        if role == Qt.ItemDataRole.DisplayRole:
            if column == "status":
                return {"online": "Online", "offline": "Offline"}.get(status, "Unknown")
            if column == "name":
                return device.display_name
            if column == "ip":
                return device.ip_address or "—"
            if column == "mac":
                return device.mac_address or "—"
            if column == "vendor":
                return device.manufacturer or "—"
            if column == "type":
                return device.device_type or "—"
            if column == "latency":
                if state and state.latency is not None and status != "offline":
                    return f"{state.latency:.0f} ms"
                return "—"
            if column == "loss":
                if state and state.loss:
                    return f"{state.loss:.0f}%"
                return "0%"
            if column == "seen":
                return humanize_age((state.last_seen if state else None) or device.last_seen)
            return ""

        if role == Qt.ItemDataRole.ForegroundRole:
            if column == "status":
                return theme.qcolor(theme.status_color(status if status != UNKNOWN else "unknown"))
            if column == "latency" and state and state.latency is not None:
                threshold = int(self.controller.settings.get("high_latency_ms", 120))
                if state.latency > threshold * 1.6:
                    return theme.qcolor(theme.OFFLINE)
                if state.latency > threshold:
                    return theme.qcolor(theme.WARN)
                return theme.qcolor(theme.TEXT_SOFT)
            if column == "loss" and state and state.loss:
                threshold = float(self.controller.settings.get("loss_threshold", 10))
                if state.loss > threshold:
                    return theme.qcolor(theme.WARN)
            if column == "name":
                if device.is_pc:
                    return theme.qcolor(theme.PC)
                return theme.qcolor(theme.TEXT)
            if column == "mac":
                if device.is_random_mac:
                    return theme.qcolor(theme.RANDOM_MAC)
                return theme.qcolor(theme.TEXT_SOFT)
            if column == "seen":
                return theme.qcolor(theme.DIM)
            return theme.qcolor(theme.TEXT_SOFT)

        if role == Qt.ItemDataRole.FontRole and column == "name":
            font = theme.ui_font(9.5, QFont.Weight.DemiBold)
            return font

        if role == Qt.ItemDataRole.TextAlignmentRole:
            if column in ("latency", "loss", "seen"):
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        if role == Qt.ItemDataRole.ToolTipRole:
            lines = [
                device.display_name,
                f"IP: {device.ip_address or '—'}",
                f"MAC: {device.mac_address or '—'}",
                f"Vendor: {device.manufacturer or '—'}",
                f"Status: {status}",
            ]
            if device.hostname:
                lines.insert(1, f"Hostname: {device.hostname}")
            if device.is_random_mac:
                lines.append("MAC type: randomised / private")
            if device.is_pc:
                lines.append("Class: PC")
            if device.group_name:
                lines.append(f"Group: {device.group_name}")
            if device.tags:
                lines.append(f"Tags: {device.tags}")
            if device.description:
                lines.append(device.description)
            return "\n".join(lines)

        if role == SORT_ROLE:
            if column == "status":
                return {"online": 0, "unknown": 1, "offline": 2}.get(status, 3)
            if column == "latency":
                return state.latency if state and state.latency is not None else 1e9
            if column == "loss":
                return state.loss if state else 0.0
            if column == "seen":
                return (state.last_seen if state else None) or device.last_seen or 0
            if column == "ip":
                parts = (device.ip_address or "").split(".")
                if len(parts) == 4 and all(p.isdigit() for p in parts):
                    a, b, c, d = (int(p) for p in parts)
                    return (a << 24) | (b << 16) | (c << 8) | d
                return 0xFFFFFFFF
            if column == "name":
                return device.display_name.lower()
            if column == "vendor":
                return (device.manufacturer or "").lower()
            if column == "type":
                return (device.device_type or "").lower()
            if column == "mac":
                return (device.mac_address or "").lower()
            return ""

        return None


class DeviceFilterProxy(QSortFilterProxyModel):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setDynamicSortFilter(True)
        self._search = ""
        self._status = "all"
        self._group = "all"
        self._favorites = False
        self.setSortRole(SORT_ROLE)

    def set_search(self, text: str) -> None:
        self._search = (text or "").strip().lower()
        self.invalidateFilter()

    def set_status(self, status: str) -> None:
        self._status = status
        self.invalidateFilter()

    def set_group(self, group: str) -> None:
        self._group = group
        self.invalidateFilter()

    def set_favorites(self, enabled: bool) -> None:
        self._favorites = enabled
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:  # noqa: N802
        model: DeviceTableModel = self.sourceModel()  # type: ignore[assignment]
        device = model.device_at(source_row)
        if device is None:
            return False
        if self._search:
            haystack = " ".join(
                filter(
                    None,
                    [
                        device.display_name,
                        device.ip_address,
                        device.mac_address,
                        device.manufacturer,
                        device.hostname,
                        device.group_name,
                        device.tags,
                        device.device_type,
                    ],
                )
            ).lower()
            if self._search not in haystack:
                return False
        if self._status != "all":
            status = model.controller.visible_status(device.id)
            if status != self._status:
                return False
        if self._group != "all":
            if (device.group_name or "") != self._group:
                return False
        if self._favorites and not device.favorite:
            return False
        return True


class StatusDelegate(QStyledItemDelegate):
    def __init__(self, controller: Controller, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        painter.save()
        self.initStyleOption(option, index)
        option.text = ""
        style = option.widget.style() if option.widget else None
        if style:
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, option, painter, option.widget)
        device_id = index.data(DEVICE_ID_ROLE)
        status = self.controller.visible_status(device_id) if device_id else "unknown"
        color = theme.qcolor(theme.status_color(status))
        rect = option.rect
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        center = QPointF(rect.left() + 16, rect.center().y())
        if status == "online":
            painter.setBrush(theme.qcolor(theme.status_color(status), 60))
            painter.drawEllipse(center, 6.5, 6.5)
            painter.setBrush(color)
        painter.drawEllipse(center, 3.4, 3.4)

        painter.setPen(theme.qcolor(theme.status_color(status)))
        font = theme.ui_font(9.0, QFont.Weight.DemiBold)
        painter.setFont(font)
        text_rect = rect.adjusted(30, 0, -6, 0)
        text = {"online": "Online", "offline": "Offline"}.get(status, "Unknown")
        painter.drawText(
            text_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            text,
        )
        painter.restore()


class SparkDelegate(QStyledItemDelegate):
    def __init__(self, controller: Controller, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        painter.save()
        self.initStyleOption(option, index)
        option.text = ""
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, theme.qcolor("#132132"))
        device_id = index.data(DEVICE_ID_ROLE)
        state = self.controller.runtime.get(device_id) if device_id else None
        rect = QRectF(option.rect).adjusted(10, 8, -10, -8)
        if not state or not state.spark:
            painter.restore()
            return
        points = list(state.spark)
        values = [p for p in points if p is not None]
        if not values:
            painter.restore()
            return
        low, high = min(values), max(values)
        span = max(high - low, 4.0)
        step = rect.width() / max(len(points) - 1, 1)
        threshold = int(self.controller.settings.get("high_latency_ms", 120))
        latest = values[-1]
        if state.status != "online":
            color = theme.qcolor(theme.MUTED, 190)
        elif latest > threshold * 1.6:
            color = theme.qcolor(theme.OFFLINE, 210)
        elif latest > threshold:
            color = theme.qcolor(theme.WARN, 210)
        else:
            color = theme.qcolor(theme.ONLINE, 190)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(color, 1.3)
        painter.setPen(pen)
        last: QPointF | None = None
        drawing = False
        for index_, value in enumerate(points):
            x = rect.left() + index_ * step
            if value is None:
                drawing = False
                continue
            y = rect.bottom() - (value - low) / span * rect.height()
            point = QPointF(x, y)
            if drawing and last is not None:
                painter.drawLine(last, point)
            last = point
            drawing = True
        painter.restore()


class LatencyDelegate(QStyledItemDelegate):
    """Right aligned latency with a subtle warning tint."""

    def __init__(self, controller: Controller, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        painter.save()
        self.initStyleOption(option, index)
        option.text = ""
        style = option.widget.style() if option.widget else None
        if style:
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, option, painter, option.widget)
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "—")
        device_id = index.data(DEVICE_ID_ROLE)
        state = self.controller.runtime.get(device_id) if device_id else None
        color = theme.qcolor(theme.TEXT_SOFT)
        if state and state.latency is not None:
            threshold = int(self.controller.settings.get("high_latency_ms", 120))
            if state.latency > threshold * 1.6:
                color = theme.qcolor(theme.OFFLINE)
            elif state.latency > threshold:
                color = theme.qcolor(theme.WARN)
        painter.setPen(color)
        painter.setFont(theme.mono_font(9.0))
        painter.drawText(
            option.rect.adjusted(6, 0, -14, 0),
            int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            text,
        )
        painter.restore()


class MutedDelegate(QStyledItemDelegate):
    """Draws text in the muted colour (used for the loss column)."""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        painter.save()
        self.initStyleOption(option, index)
        text = index.data(Qt.ItemDataRole.DisplayRole) or ""
        foreground = index.data(Qt.ItemDataRole.ForegroundRole)
        option.text = ""
        style = option.widget.style() if option.widget else None
        if style:
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, option, painter, option.widget)
        painter.setPen(foreground if isinstance(foreground, QColor) else theme.qcolor(theme.MUTED))
        painter.setFont(theme.mono_font(9.0))
        painter.drawText(
            option.rect.adjusted(6, 0, -14, 0),
            int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            str(text),
        )
        painter.restore()


def elide(painter: QPainter, text: str, width: float) -> str:
    metrics = QFontMetrics(painter.font())
    return metrics.elidedText(text, Qt.TextElideMode.ElideRight, int(width))
