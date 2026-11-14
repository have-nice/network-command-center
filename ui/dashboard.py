"""Overview page: health verdict, live counters, latency trend and recent alerts."""

from __future__ import annotations

import time

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from core.controller import Controller
from core.health import HealthSnapshot
from ui import theme
from ui.models import humanize_age
from ui.widgets import (
    Badge,
    Card,
    HealthBanner,
    LatencyChart,
    MiniBar,
    StatCard,
    clear_layout,
    glyph_label,
    label,
)


class DashboardPage(QWidget):
    scanRequested = Signal()
    navigate = Signal(str)
    deviceSelected = Signal(int)

    def __init__(self, controller: Controller, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self._build()
        self._connect()
        self._chart_timer = QTimer(self)
        self._chart_timer.setInterval(5000)
        self._chart_timer.timeout.connect(self._refresh_chart)
        self._chart_timer.start()

    # ------------------------------------------------------------------ ui
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)

        content = QWidget()
        scroll.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(22, 18, 22, 22)
        layout.setSpacing(16)

        self.banner = HealthBanner()
        layout.addWidget(self.banner)

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.card_total = StatCard("Devices", "0", "discovered on this LAN", theme.ACCENT)
        self.card_total.set_icon(theme.ICON["devices"])
        self.card_online = StatCard("Online", "0", "responding now", theme.ONLINE)
        self.card_online.set_icon(theme.ICON["check"])
        self.card_offline = StatCard("Offline", "0", "not responding", theme.OFFLINE)
        self.card_offline.set_icon(theme.ICON["warning"])
        self.card_latency = StatCard("Avg latency", "—", "across online devices", theme.VIOLET)
        self.card_latency.set_icon(theme.ICON["activity"])
        for card in (
            self.card_total,
            self.card_online,
            self.card_offline,
            self.card_latency,
        ):
            stats.addWidget(card)
        layout.addLayout(stats)

        middle = QHBoxLayout()
        middle.setSpacing(14)
        self.chart_card = Card("Network latency", "average response time")
        self.chart = LatencyChart()
        self.chart.setMinimumHeight(190)
        self.chart_card.add(self.chart, 1)
        self.chart_badge = Badge("last 60 min", "muted")
        self.chart_card.add_header_widget(self.chart_badge)
        middle.addWidget(self.chart_card, 2)

        self.network_card = Card("This computer", "network adapter")
        self.network_card.setMinimumWidth(300)
        middle.addWidget(self.network_card, 1)
        layout.addLayout(middle, 1)

        lower = QHBoxLayout()
        lower.setSpacing(14)
        self.alerts_card = Card("Recent activity", "latest events")
        self.alerts_card.body().setSpacing(2)
        self.alerts_badge = Badge("0 unread", "muted")
        self.alerts_card.add_header_widget(self.alerts_badge)
        self.alerts_host = QWidget()
        self.alerts_layout = QVBoxLayout(self.alerts_host)
        self.alerts_layout.setContentsMargins(0, 0, 0, 0)
        self.alerts_layout.setSpacing(0)
        self.alerts_card.add(self.alerts_host, 1)
        open_alerts = QPushButton("View all")
        open_alerts.setObjectName("Ghost")
        open_alerts.setCursor(Qt.CursorShape.PointingHandCursor)
        open_alerts.clicked.connect(lambda: self.navigate.emit("alerts"))
        self.alerts_card.add_header_widget(open_alerts)
        lower.addWidget(self.alerts_card, 1)

        self.latency_card = Card("Slowest devices", "highest current latency")
        self.latency_host = QWidget()
        self.latency_layout = QVBoxLayout(self.latency_host)
        self.latency_layout.setContentsMargins(0, 0, 0, 0)
        self.latency_layout.setSpacing(0)
        self.latency_card.add(self.latency_host, 1)
        lower.addWidget(self.latency_card, 1)
        layout.addLayout(lower, 1)
        layout.addStretch(0)

        self._build_network_card()

    def _build_network_card(self) -> None:
        body = self.network_card.body()
        body.setSpacing(10)
        rows = QVBoxLayout()
        rows.setSpacing(8)
        self.iface_name = self._detail_row(rows, theme.ICON["wifi"], "Adapter", "—")
        self.iface_ip = self._detail_row(rows, theme.ICON["globe"], "Address", "—")
        self.iface_gateway = self._detail_row(rows, theme.ICON["route"], "Gateway", "—")
        self.iface_mac = self._detail_row(rows, theme.ICON["devices"], "MAC", "—")
        body.addLayout(rows)
        body.addStretch(1)

        self.monitor_pill = Badge("Monitoring off", "muted")
        body.addWidget(self.monitor_pill, 0, Qt.AlignmentFlag.AlignLeft)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        scan = QPushButton("Scan now")
        scan.setObjectName("Primary")
        scan.setCursor(Qt.CursorShape.PointingHandCursor)
        scan.clicked.connect(self.scanRequested.emit)
        settings_button = QPushButton("Settings")
        settings_button.setObjectName("Ghost")
        settings_button.setCursor(Qt.CursorShape.PointingHandCursor)
        settings_button.clicked.connect(lambda: self.navigate.emit("settings"))
        buttons.addWidget(scan)
        buttons.addWidget(settings_button)
        buttons.addStretch(1)
        body.addLayout(buttons)

    def _detail_row(self, layout: QVBoxLayout, glyph: str, key: str, value: str) -> QLabel:
        row = QHBoxLayout()
        row.setSpacing(9)
        icon = glyph_label(glyph, 10, theme.MUTED)
        icon.setFixedWidth(16)
        row.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        text_column = QVBoxLayout()
        text_column.setSpacing(0)
        text_column.addWidget(label(key, "SectionHint"))
        value_label = QLabel(value)
        value_label.setStyleSheet(f"color: {theme.TEXT_SOFT}; font-size: 9.2pt;")
        value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        value_label.setWordWrap(True)
        text_column.addWidget(value_label)
        row.addLayout(text_column, 1)
        layout.addLayout(row)
        return value_label

    # -------------------------------------------------------------- signals
    def _connect(self) -> None:
        self.controller.health_changed.connect(self._on_health)
        self.controller.devices_changed.connect(self._on_devices)
        self.controller.alerts_changed.connect(self._refresh_alerts)
        self.controller.probe_batch.connect(lambda _: self._update_counters())
        self.controller.interface_changed.connect(lambda _: self._refresh_interface())
        self.controller.monitoring_changed.connect(self._refresh_monitor_badge)
        self.controller.scan_finished.connect(lambda _: self._refresh_chart())

        self._counter_timer = QTimer(self)
        self._counter_timer.setInterval(1000)
        self._counter_timer.timeout.connect(self._update_counters)
        self._counter_timer.start()
        self._scan_timer = QTimer(self)
        self._scan_timer.setInterval(8000)
        self._scan_timer.timeout.connect(self._refresh_slowest)
        self._scan_timer.start()

        self._refresh_interface()
        self._refresh_monitor_badge(self.controller.monitoring)
        self._refresh_alerts()
        self._update_counters()

    def _on_health(self, snapshot: HealthSnapshot) -> None:
        self.banner.set_snapshot(snapshot)
        self._update_counters(snapshot)

    def _on_devices(self) -> None:
        self._update_counters()
        self._refresh_slowest()
        self._refresh_alerts()

    def _update_counters(self, snapshot: HealthSnapshot | None = None) -> None:
        snapshot = snapshot or self.controller.health
        summary = self.controller.summary()
        self.card_total.set_value(
            str(summary["total"]),
            f"{summary['unknown']} not yet probed" if summary["unknown"] else "all devices probed",
        )
        online_pct = (100.0 * summary["online"] / summary["total"]) if summary["total"] else 0.0
        self.card_online.set_value(
            str(summary["online"]),
            f"{online_pct:.0f}% of known devices",
            theme.ONLINE if summary["online"] else theme.TEXT,
        )
        self.card_offline.set_value(
            str(summary["offline"]),
            "all reachable" if summary["offline"] == 0 else "needs attention",
            theme.OFFLINE if summary["offline"] else theme.TEXT,
        )
        if snapshot.avg_latency:
            self.card_latency.set_value(f"{snapshot.avg_latency:.0f} ms", "average response time")
        elif self.controller.monitoring:
            self.card_latency.set_value("—", "gathering samples")
        else:
            self.card_latency.set_value("—", "monitoring is off")

        unack = summary["unack"]
        self.alerts_badge.setText(f"{unack} unread" if unack else "all clear")
        self.alerts_badge.set_tone("warn" if unack else "muted")
        self._refresh_monitor_badge(self.controller.monitoring)

    def _refresh_monitor_badge(self, monitoring: bool) -> None:
        if monitoring:
            self.monitor_pill.setObjectName("BadgeOk")
            self.monitor_pill.setText("● Monitoring live")
        else:
            self.monitor_pill.setObjectName("BadgeMuted")
            self.monitor_pill.setText("Monitoring paused")
        self.monitor_pill.style().unpolish(self.monitor_pill)
        self.monitor_pill.style().polish(self.monitor_pill)

    def _refresh_interface(self) -> None:
        interface = self.controller.interface
        if not interface:
            self.iface_name.setText("No adapter detected")
            self.iface_ip.setText("—")
            self.iface_gateway.setText("—")
            self.iface_mac.setText("—")
            return
        self.iface_name.setText(interface.name)
        self.iface_ip.setText(f"{interface.ip} / {interface.prefix}  ·  {interface.cidr}")
        self.iface_gateway.setText(interface.gateway or "not detected")
        self.iface_mac.setText(interface.mac or "—")

    def _refresh_chart(self) -> None:
        series = self.controller.ping_repo.network_average_series(time.time() - 3600, 90)
        self.chart.set_threshold(float(self.controller.settings.get("high_latency_ms", 120)))
        self.chart.set_window(3600)
        self.chart.set_series(series)
        self._refresh_slowest()

    def _refresh_alerts(self) -> None:
        clear_layout(self.alerts_layout)
        alerts = self.controller.alerts[:6]
        if not alerts:
            empty = QLabel("No events yet. Alerts appear when devices drop or new ones appear.")
            empty.setWordWrap(True)
            empty.setStyleSheet(f"color: {theme.DIM}; padding: 12px 2px;")
            self.alerts_layout.addWidget(empty)
            return
        for alert in alerts:
            row = QHBoxLayout()
            row.setContentsMargins(0, 7, 0, 7)
            row.setSpacing(10)
            dot = QLabel("●")
            dot.setStyleSheet(f"color: {theme.severity_color(alert.severity)}; font-size: 8pt;")
            dot.setFixedWidth(10)
            row.addWidget(dot, 0, Qt.AlignmentFlag.AlignTop)
            text = QVBoxLayout()
            text.setSpacing(0)
            message = QLabel(alert.message)
            message.setWordWrap(True)
            message.setStyleSheet(f"color: {theme.TEXT_SOFT}; font-size: 9pt;")
            text.addWidget(message)
            meta = QLabel(humanize_age(alert.timestamp))
            meta.setStyleSheet(f"color: {theme.DIM}; font-size: 8pt;")
            text.addWidget(meta)
            row.addLayout(text, 1)
            host = QWidget()
            host.setLayout(row)
            self.alerts_layout.addWidget(host)
            line = QFrame()
            line.setFixedHeight(1)
            line.setStyleSheet(f"background-color: {theme.BORDER_SOFT};")
            self.alerts_layout.addWidget(line)

    def _refresh_slowest(self) -> None:
        clear_layout(self.latency_layout)
        entries = []
        for device_id, state in self.controller.runtime.items():
            if state.latency is not None and state.status == "online":
                device = self.controller.devices.get(device_id)
                if device:
                    entries.append((state.latency, device))
        entries.sort(key=lambda item: item[0], reverse=True)
        if not entries:
            hint = QLabel("Latency data appears once monitoring is running.")
            hint.setWordWrap(True)
            hint.setStyleSheet(f"color: {theme.DIM}; padding: 12px 2px;")
            self.latency_layout.addWidget(hint)
            return
        top = entries[:5]
        threshold = max(int(self.controller.settings.get("high_latency_ms", 120)), 20)
        for latency, device in top:
            row = QWidget()
            layout = QVBoxLayout(row)
            layout.setContentsMargins(0, 6, 0, 6)
            layout.setSpacing(5)
            head = QHBoxLayout()
            name = QLabel(device.display_name)
            name.setStyleSheet(f"color: {theme.TEXT_SOFT}; font-size: 9pt;")
            value = QLabel(f"{latency:.0f} ms")
            color = theme.ONLINE
            if latency > threshold * 1.6:
                color = theme.OFFLINE
            elif latency > threshold:
                color = theme.WARN
            value.setStyleSheet(f"color: {color}; font-size: 9pt; font-weight: 600;")
            head.addWidget(name, 1)
            head.addWidget(value)
            layout.addLayout(head)
            bar = MiniBar(color)
            bar.set_fraction(latency / (threshold * 2.2), color)
            layout.addWidget(bar)
            self.latency_layout.addWidget(row)
