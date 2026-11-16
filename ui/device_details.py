"""Device details dialog: live latency chart, editable metadata and tools."""

from __future__ import annotations

import time
from dataclasses import replace
from datetime import datetime

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.branches import member_matches
from core.controller import Controller
from database.repositories import Device, UNKNOWN
from network.tools import check_ports, traceroute
from services.tasks import FunctionWorker
from ui import theme
from ui.models import humanize_age
from ui.widgets import Badge, Card, LatencyChart, StatusPill, glyph_label, label

RANGES = (("Last 15 minutes", 900), ("Last hour", 3600), ("Last 24 hours", 86400))


def _format_time(timestamp: float | None) -> str:
    if not timestamp:
        return "—"
    return datetime.fromtimestamp(timestamp).strftime("%d %b %Y, %H:%M:%S")


def _downsample(points: list[tuple[float, float]], target: int = 180) -> list[tuple[float, float]]:
    if len(points) <= target:
        return points
    bucket = len(points) / target
    reduced: list[tuple[float, float]] = []
    for index in range(target):
        chunk = points[int(index * bucket) : int((index + 1) * bucket)] or [
            points[min(len(points) - 1, int(index * bucket))]
        ]
        total = sum(p[1] for p in chunk)
        reduced.append((chunk[-1][0], total / len(chunk)))
    return reduced


class DeviceDetailsDialog(QDialog):
    toolRequested = Signal(str, str)

    def __init__(self, controller: Controller, device_id: int, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.device_id = device_id
        self._workers: list[FunctionWorker] = []
        self.setWindowTitle("Device details")
        self.setMinimumSize(900, 660)
        self.resize(960, 700)
        self._build()
        self._connect()
        self.load()

        self._timer = QTimer(self)
        self._timer.setInterval(2500)
        self._timer.timeout.connect(self._refresh_live)
        self._timer.start()

    # ------------------------------------------------------------------- ui
    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(14)

        header = QHBoxLayout()
        header.setSpacing(12)
        text_column = QVBoxLayout()
        text_column.setSpacing(2)
        self.name_label = label("Device", "PageTitle")
        self.name_label.setFont(theme.ui_font(15, theme.QFont.Weight.Bold))
        self.subtitle = label("—", "Mono")
        text_column.addWidget(self.name_label)
        text_column.addWidget(self.subtitle)
        header.addLayout(text_column, 1)

        self.pill = StatusPill(UNKNOWN)
        header.addWidget(self.pill, 0, Qt.AlignmentFlag.AlignVCenter)

        self.favorite_button = QPushButton(theme.ICON["star"])
        self.favorite_button.setFont(theme.icon_font(13))
        self.favorite_button.setFixedSize(36, 32)
        self.favorite_button.setToolTip("Toggle favorite")
        self.favorite_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.favorite_button.clicked.connect(self._toggle_favorite)
        header.addWidget(self.favorite_button)
        layout.addLayout(header)

        body = QHBoxLayout()
        body.setSpacing(14)
        layout.addLayout(body, 1)

        left = QVBoxLayout()
        left.setSpacing(12)
        chart_card = Card("Latency history")
        self.range_combo = QComboBox()
        for name, seconds in RANGES:
            self.range_combo.addItem(name, seconds)
        self.range_combo.setCurrentIndex(1)
        self.range_combo.currentIndexChanged.connect(lambda _: self._refresh_chart())
        chart_card.add_header_widget(self.range_combo)
        self.chart = LatencyChart()
        self.chart.setMinimumHeight(190)
        chart_card.add(self.chart, 1)
        left.addWidget(chart_card)

        stats_row = QHBoxLayout()
        stats_row.setSpacing(10)
        self.stat_avg = self._stat("Average", "—")
        self.stat_loss = self._stat("Packet loss", "—")
        self.stat_uptime = self._stat("Uptime (24h)", "—")
        self.stat_uptime.setToolTip(
            "Online time estimated from successful probes over the last 24 hours."
        )
        for widget in (self.stat_avg, self.stat_loss, self.stat_uptime):
            stats_row.addWidget(widget)
        left.addLayout(stats_row)

        self.log_card = Card("Tool output", "traceroute and port checks")
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(110)
        self.log.setStyleSheet(
            f"background-color: {theme.CARD_ALT}; border: 1px solid {theme.BORDER_SOFT};"
            f"border-radius: 8px; color: {theme.TEXT_SOFT}; font-family: '{theme.FONT_MONO}';"
            "font-size: 8.6pt; padding: 6px;"
        )
        self.log.setPlainText("Run traceroute or a port check to see output here.")
        self.log_card.add(self.log, 1)
        left.addWidget(self.log_card, 1)
        body.addLayout(left, 3)

        right = QVBoxLayout()
        right.setSpacing(12)
        identity = Card("Identity")
        info = QFormLayout()
        info.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        info.setFormAlignment(Qt.AlignmentFlag.AlignTop)
        info.setHorizontalSpacing(14)
        info.setVerticalSpacing(8)
        self.info_ip = self._info_row(info, "IP address")
        self.info_mac = self._info_row(info, "MAC address")
        self.info_mac_type = self._info_row(info, "MAC type")
        self.info_vendor = self._info_row(info, "Manufacturer")
        self.info_hostname = self._info_row(info, "Device name")
        self.info_first = self._info_row(info, "First seen")
        self.info_last = self._info_row(info, "Last seen")
        self.info_seen_note = self._info_row(info, "Status")
        identity.body().addLayout(info)
        body.addWidget(identity, 2)

        editor = Card("Organise")
        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(9)

        self.edit_label = QLineEdit()
        self.edit_label.setPlaceholderText("Friendly name")
        form.addRow("Name", self.edit_label)

        self.edit_type = QComboBox()
        self.edit_type.setEditable(True)
        for value in (
            "Computer", "Phone", "Network gear", "Printer", "Smart device", "NAS",
            "Server", "Camera", "Unknown",
        ):
            self.edit_type.addItem(value)
        form.addRow("Type", self.edit_type)

        self.edit_group = QLineEdit()
        self.edit_group.setPlaceholderText("e.g. Office, Lab, IoT")
        form.addRow("Group", self.edit_group)

        self.edit_branch = QComboBox()
        self.edit_branch.setToolTip(
            "Place this device under a configured downstream / guest router on the "
            "topology map. Useful when the router runs in bridge/AP mode and its "
            "clients share the main subnet."
        )
        form.addRow("Downstream router", self.edit_branch)

        self.edit_tags = QLineEdit()
        self.edit_tags.setPlaceholderText("comma separated")
        form.addRow("Tags", self.edit_tags)

        self.edit_interval = QSpinBox()
        self.edit_interval.setRange(0, 300)
        self.edit_interval.setSuffix(" s")
        self.edit_interval.setSpecialValueText("Use global setting")
        form.addRow("Ping every", self.edit_interval)

        self.edit_monitored = QComboBox()
        self.edit_monitored.addItem("Monitor this device", 1)
        self.edit_monitored.addItem("Exclude from monitoring", 0)
        form.addRow("Monitoring", self.edit_monitored)

        self.edit_description = QTextEdit()
        self.edit_description.setFixedHeight(66)
        self.edit_description.setPlaceholderText("Notes about this device")
        form.addRow("Notes", self.edit_description)
        editor.body().addLayout(form)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        save = QPushButton("Save")
        save.setObjectName("Primary")
        save.setCursor(Qt.CursorShape.PointingHandCursor)
        save.clicked.connect(self._save)
        revert = QPushButton("Revert")
        revert.setObjectName("Ghost")
        revert.clicked.connect(self.load)
        actions.addWidget(save)
        actions.addWidget(revert)
        actions.addStretch(1)
        editor.body().addLayout(actions)
        right.addWidget(editor, 1)

        tools = Card("Actions")
        tool_row = QHBoxLayout()
        tool_row.setSpacing(6)
        ping_button = QPushButton("Ping")
        ping_button.clicked.connect(self._ping)
        name_button = QPushButton("Resolve name")
        name_button.clicked.connect(self._resolve_name)
        wake_button = QPushButton("Wake")
        wake_button.clicked.connect(self._wake)
        route_button = QPushButton("Traceroute")
        route_button.clicked.connect(self._traceroute)
        ports_button = QPushButton("Ports")
        ports_button.clicked.connect(self._ports)
        for button in (ping_button, name_button, wake_button, route_button, ports_button):
            button.setObjectName("Ghost")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            tool_row.addWidget(button)
        tools.body().addLayout(tool_row)
        right.addWidget(tools)
        body.addLayout(right, 2)

    def _stat(self, title: str, value: str) -> QWidget:
        frame = QFrame()
        frame.setObjectName("InnerPanel")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(12, 9, 12, 9)
        layout.setSpacing(1)
        layout.addWidget(label(title.upper(), "StatLabel"))
        value_label = QLabel(value)
        value_label.setStyleSheet(f"color: {theme.TEXT}; font-size: 13pt; font-weight: 600;")
        layout.addWidget(value_label)
        frame._value = value_label  # type: ignore[attr-defined]
        return frame

    def _info_row(self, form: QFormLayout, key: str) -> QLabel:
        name = QLabel(key)
        name.setStyleSheet(f"color: {theme.DIM}; font-size: 8.6pt;")
        value = QLabel("—")
        value.setStyleSheet(f"color: {theme.TEXT_SOFT}; font-size: 8.9pt;")
        value.setWordWrap(True)
        value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addRow(name, value)
        return value

    # --------------------------------------------------------------- wiring
    def _connect(self) -> None:
        self.controller.device_status.connect(lambda _: self._refresh_live())
        self.controller.devices_meta_changed.connect(self._on_meta)
        self.controller.devices_changed.connect(self._on_devices_changed)

    def _on_meta(self, device_id: int) -> None:
        if device_id == self.device_id:
            self.load()

    def _on_devices_changed(self) -> None:
        if self.device_id not in self.controller.devices:
            self.close()
            return
        self._refresh_live()

    # ----------------------------------------------------------------- data
    def load(self) -> None:
        device = self.controller.device(self.device_id)
        if not device:
            self.close()
            return
        self.name_label.setText(device.display_name)
        self.subtitle.setText(device.ip_address or "no address")
        self.setWindowTitle(f"{device.display_name} · Device details")

        self.info_ip.setText(device.ip_address or "—")
        self.info_mac.setText(device.mac_address or "—")
        self.info_mac_type.setText(
            "Randomised / private" if device.is_random_mac else (
                "Hardware address" if device.mac_address else "—"
            )
        )
        self.info_vendor.setText(device.manufacturer or "—")
        self.info_hostname.setText(device.hostname or "—")
        self.info_first.setText(_format_time(device.first_seen))
        self.info_last.setText(humanize_age(device.last_seen))

        self.edit_label.setText(device.label or "")
        self.edit_type.setCurrentText(device.device_type or "Unknown")
        self.edit_group.setText(device.group_name or "")
        self.edit_tags.setText(device.tags or "")
        self._load_branch_options(device)
        self.edit_interval.setValue(int(device.ping_interval or 0))
        self.edit_monitored.setCurrentIndex(0 if device.monitored else 1)
        self.edit_description.setPlainText(device.description or "")
        self._refresh_live()
        self._refresh_chart()

    def _load_branch_options(self, device: Device) -> None:
        routers = self.controller.branch_routers()
        selected = ""
        self.edit_branch.blockSignals(True)
        self.edit_branch.clear()
        self.edit_branch.addItem("Not assigned", "")
        for router in routers:
            if router.ip == device.ip_address:
                continue  # the router itself is not one of its own clients
            self.edit_branch.addItem(router.title, router.ip)
            if router.matches_member(device.ip_address, device.mac_address):
                selected = router.ip
        index = self.edit_branch.findData(selected)
        self.edit_branch.setCurrentIndex(index if index >= 0 else 0)
        self.edit_branch.setEnabled(self.edit_branch.count() > 1)
        self.edit_branch.blockSignals(False)

    def _assign_branch(self) -> None:
        device = self.controller.device(self.device_id)
        if not device:
            return
        chosen = self.edit_branch.currentData() or ""
        routers = self.controller.branch_routers()
        if not routers:
            return
        updated = []
        changed = False
        for router in routers:
            members = [
                member
                for member in router.members
                if not member_matches(member, device.ip_address, device.mac_address)
            ]
            if router.ip == chosen:
                identity = (
                    device.ip_address
                    if device.is_random_mac
                    else device.mac_address or device.ip_address or ""
                )
                if identity:
                    members.append(identity)
            if tuple(members) != router.members:
                changed = True
            updated.append(replace(router, members=tuple(members)))
        if changed:
            self.controller.set_branch_routers(updated)

    def _refresh_live(self) -> None:
        device = self.controller.device(self.device_id)
        if not device:
            self.close()
            return
        state = self.controller.runtime.get(self.device_id)
        status = self.controller.visible_status(self.device_id)
        self.pill.set_status(status)
        self.info_seen_note.setText(
            "Online now" if status == "online" else (
                "Not responding" if status == "offline" else "Waiting for first probe"
            )
        )
        self.info_last.setText(humanize_age((state.last_seen if state else None) or device.last_seen))
        self.name_label.setStyleSheet(f"color: {theme.PC};" if device.is_pc else "")
        self.info_hostname.setStyleSheet(
            f"color: {theme.PC}; font-size: 8.9pt;"
            if device.is_pc
            else f"color: {theme.TEXT_SOFT}; font-size: 8.9pt;"
        )
        self.info_mac.setStyleSheet(
            f"color: {theme.RANDOM_MAC}; font-size: 8.9pt;"
            if device.is_random_mac
            else f"color: {theme.TEXT_SOFT}; font-size: 8.9pt;"
        )
        self.info_mac_type.setStyleSheet(
            f"color: {theme.RANDOM_MAC}; font-size: 8.9pt;"
            if device.is_random_mac
            else f"color: {theme.TEXT_SOFT}; font-size: 8.9pt;"
        )
        self.favorite_button.setText(
            theme.ICON["star_filled"] if device.favorite else theme.ICON["star"]
        )
        self.favorite_button.setStyleSheet(
            f"color: {theme.WARN if device.favorite else theme.MUTED};"
            f"background: {theme.CARD_ALT}; border: 1px solid {theme.BORDER};"
            "border-radius: 8px;"
        )

        avg, loss, sent, ok = self.controller.ping_repo.stats(
            self.device_id, time.time() - 86400
        )
        if sent:
            interval = max(
                1,
                int(device.ping_interval or self.controller.settings.get("ping_interval", 2) or 2),
            )
            hours = min(24.0, ok * interval / 3600.0)
            uptime = "<0.1 h" if ok and hours < 0.05 else f"{hours:.1f} h"
            self.stat_avg._value.setText(f"{avg:.0f} ms" if avg else "—")  # type: ignore[attr-defined]
            self.stat_loss._value.setText(f"{loss:.1f}%")  # type: ignore[attr-defined]
            self.stat_uptime._value.setText(uptime)  # type: ignore[attr-defined]
        else:
            self.stat_avg._value.setText("—")  # type: ignore[attr-defined]
            self.stat_loss._value.setText("—")  # type: ignore[attr-defined]
            self.stat_uptime._value.setText("—")  # type: ignore[attr-defined]

    def _refresh_chart(self) -> None:
        seconds = self.range_combo.currentData() or 3600
        points = self.controller.ping_repo.history(self.device_id, time.time() - seconds, 4000)
        self.chart.set_window(seconds)
        self.chart.set_series(_downsample(points))
        self.chart.set_threshold(float(self.controller.settings.get("high_latency_ms", 120)))

    # -------------------------------------------------------------- actions
    def _save(self) -> None:
        interval = self.edit_interval.value()
        self.controller.update_device(
            self.device_id,
            label=self.edit_label.text().strip() or None,
            device_type=self.edit_type.currentText().strip() or None,
            group_name=self.edit_group.text().strip() or None,
            tags=self.edit_tags.text().strip() or None,
            ping_interval=interval or None,
            monitored=self.edit_monitored.currentData(),
            description=self.edit_description.toPlainText().strip() or None,
        )
        self._assign_branch()
        self.controller.emit_activity("Device details saved")
        self.load()

    def _toggle_favorite(self) -> None:
        device = self.controller.device(self.device_id)
        if not device:
            return
        self.controller.update_device(self.device_id, favorite=0 if device.favorite else 1)

    def _ping(self) -> None:
        self.controller.ping_once(self.device_id)

    def _resolve_name(self) -> None:
        self.controller.refresh_hostname(self.device_id)

    def _wake(self) -> None:
        self.controller.wake_device(self.device_id)

    def _run(self, title: str, fn, *args) -> None:
        self._log(f"{title}…")
        worker = FunctionWorker(fn, *args)
        worker.done.connect(lambda result: self._log_result(title, result))
        worker.failed.connect(lambda message: self._log(f"{title} failed: {message}"))
        worker.finished.connect(lambda: self._workers.remove(worker) if worker in self._workers else None)
        self._workers.append(worker)
        worker.start()

    def _log(self, text: str) -> None:
        self.log.appendPlainText(text)

    def _log_result(self, title: str, result) -> None:
        if title == "Traceroute":
            if not result:
                self._log("No hops returned.")
                return
            for hop in result:
                rtt = f"{hop.rtt:.0f} ms" if hop.rtt is not None else "*"
                self._log(f"{hop.ttl:>2}  {hop.ip:<16} {rtt}")
        else:
            open_ports = [p for p in result if p.open]
            if not open_ports:
                self._log("No common ports open (host may be firewalled).")
            for port in open_ports:
                self._log(f"  open   {port.port:<6} {port.service}")

    def _traceroute(self) -> None:
        device = self.controller.device(self.device_id)
        if not device or not device.ip_address:
            return
        self._run("Traceroute", traceroute, device.ip_address)

    def _ports(self) -> None:
        device = self.controller.device(self.device_id)
        if not device or not device.ip_address:
            return
        self._run("Port check", check_ports, device.ip_address, [22, 80, 135, 139, 443, 445, 3389, 8080, 9100])
