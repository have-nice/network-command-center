"""Alerts and events history."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from config import EVENT_LABELS
from core.controller import Controller
from ui import theme
from ui.widgets import Badge

SEVERITY_ORDER = {"critical": 0, "warning": 1, "info": 2}


class AlertsPage(QWidget):
    deviceSelected = Signal(int)

    def __init__(self, controller: Controller, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self._build()
        self._connect()
        self.refresh()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 16, 22, 18)
        layout.setSpacing(12)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.unread_only = QCheckBox("Unread only")
        toolbar.addWidget(self.unread_only)

        self.severity_filter = QComboBox()
        self.severity_filter.addItem("All severities", "all")
        self.severity_filter.addItem("Critical", "critical")
        self.severity_filter.addItem("Warning", "warning")
        self.severity_filter.addItem("Info", "info")
        toolbar.addWidget(self.severity_filter)

        self.kind_filter = QComboBox()
        self.kind_filter.addItem("All events", "all")
        for key, text in EVENT_LABELS.items():
            self.kind_filter.addItem(text, key)
        toolbar.addWidget(self.kind_filter)
        toolbar.addStretch(1)

        self.count_badge = Badge("0 events", "muted")
        toolbar.addWidget(self.count_badge)

        ack = QPushButton("Acknowledge")
        ack.setObjectName("Ghost")
        ack.setCursor(Qt.CursorShape.PointingHandCursor)
        ack.clicked.connect(self._acknowledge_selected)
        toolbar.addWidget(ack)

        ack_all = QPushButton("Acknowledge all")
        ack_all.setObjectName("Ghost")
        ack_all.setCursor(Qt.CursorShape.PointingHandCursor)
        ack_all.clicked.connect(self.controller.acknowledge_all_alerts)
        toolbar.addWidget(ack_all)

        clear = QPushButton("Clear history")
        clear.setObjectName("Danger")
        clear.setCursor(Qt.CursorShape.PointingHandCursor)
        clear.clicked.connect(self._clear)
        toolbar.addWidget(clear)
        layout.addLayout(toolbar)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["TIME", "SEVERITY", "DEVICE", "EVENT", "MESSAGE"])
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 130)
        self.table.setColumnWidth(1, 92)
        self.table.setColumnWidth(2, 170)
        self.table.setColumnWidth(3, 120)
        self.table.doubleClicked.connect(self._open_row)
        layout.addWidget(self.table, 1)

        self.empty = QLabel("No events recorded yet.")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setStyleSheet(f"color: {theme.DIM}; padding: 20px;")
        layout.addWidget(self.empty)

    def _connect(self) -> None:
        self.controller.alerts_changed.connect(self.refresh)
        self.unread_only.toggled.connect(lambda _: self.refresh())
        self.severity_filter.currentIndexChanged.connect(lambda _: self.refresh())
        self.kind_filter.currentIndexChanged.connect(lambda _: self.refresh())

    # ----------------------------------------------------------------- data
    def refresh(self) -> None:
        severity = self.severity_filter.currentData()
        kind = self.kind_filter.currentData()
        unread = self.unread_only.isChecked()
        alerts = [
            alert
            for alert in self.controller.alerts
            if (not unread or not alert.acknowledged)
            and (severity == "all" or alert.severity == severity)
            and (kind == "all" or alert.event_type == kind)
        ]
        alerts.sort(key=lambda a: a.timestamp, reverse=True)

        self.table.setRowCount(len(alerts))
        for row, alert in enumerate(alerts):
            time_item = QTableWidgetItem(
                datetime.fromtimestamp(alert.timestamp).strftime("%d %b %H:%M:%S")
            )
            time_item.setForeground(theme.qcolor(theme.MUTED))
            time_item.setData(Qt.ItemDataRole.UserRole, alert.id)

            dot = QTableWidgetItem(f"● {alert.severity.title()}")
            dot.setForeground(theme.qcolor(theme.severity_color(alert.severity)))

            device_item = QTableWidgetItem(alert.device_name or "Network")
            device_item.setForeground(theme.qcolor(theme.TEXT_SOFT))

            event_item = QTableWidgetItem(EVENT_LABELS.get(alert.event_type, alert.event_type))
            event_item.setForeground(theme.qcolor(theme.MUTED))

            message_item = QTableWidgetItem(alert.message)
            message_item.setForeground(
                theme.qcolor(theme.TEXT_SOFT if alert.acknowledged else theme.TEXT)
            )
            if not alert.acknowledged:
                message_item.setFont(theme.ui_font(9.0, theme.QFont.Weight.DemiBold))

            for column, item in enumerate(
                (time_item, dot, device_item, event_item, message_item)
            ):
                if alert.acknowledged:
                    item.setForeground(theme.qcolor(theme.DIM) if column != 1 else item.foreground())
                self.table.setItem(row, column, item)
            self.table.setRowHeight(row, 34)

        unread_count = self.controller.unacknowledged()
        self.count_badge.setText(
            f"{len(alerts)} events · {unread_count} unread"
            if unread_count
            else f"{len(alerts)} events"
        )
        self.count_badge.set_tone("warn" if unread_count else "muted")
        self.empty.setVisible(len(alerts) == 0)
        self.table.setVisible(len(alerts) > 0)

    # -------------------------------------------------------------- actions
    def _selected_alert_id(self) -> int | None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return None
        item = self.table.item(rows[0].row(), 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _acknowledge_selected(self) -> None:
        alert_id = self._selected_alert_id()
        if alert_id is not None:
            self.controller.acknowledge_alert(alert_id)

    def _clear(self) -> None:
        from PySide6.QtWidgets import QMessageBox

        answer = QMessageBox.question(
            self,
            "Clear alert history",
            "Delete every recorded event? Device history is not affected.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.controller.clear_alerts()

    def _open_row(self, index) -> None:
        row = index.row()
        alert = None
        for candidate in self.controller.alerts:
            item = self.table.item(row, 0)
            if item and candidate.id == item.data(Qt.ItemDataRole.UserRole):
                alert = candidate
                break
        if alert and alert.device_id:
            self.deviceSelected.emit(alert.device_id)
