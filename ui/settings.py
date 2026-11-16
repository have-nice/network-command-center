"""Settings and data management page."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QTime, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

import config
from core.branches import parse_branch_routers, serialize_branch_routers
from core.controller import Controller
from network.vendor import table_size
from ui import theme
from ui.widgets import Badge, Card, label


class SettingsPage(QWidget):
    dataChanged = Signal()

    def __init__(self, controller: Controller, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self._loading = False
        self._build()
        self._connect()
        self.load()

    # ------------------------------------------------------------------- ui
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
        layout.setContentsMargins(22, 16, 22, 18)
        layout.setSpacing(14)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        # --- scanning -----------------------------------------------------
        scan_card = Card("Discovery", "how the LAN is scanned")
        scan_grid = QVBoxLayout()
        scan_grid.setSpacing(10)

        iface_row = QHBoxLayout()
        iface_row.setSpacing(8)
        iface_row.addWidget(self._field_label("Network interface", 170))
        self.interface_combo = QComboBox()
        self.interface_combo.setMinimumWidth(340)
        iface_row.addWidget(self.interface_combo, 1)
        refresh_ifaces = QPushButton("Refresh")
        refresh_ifaces.setObjectName("Ghost")
        refresh_ifaces.clicked.connect(self._reload_interfaces)
        iface_row.addWidget(refresh_ifaces)
        scan_grid.addLayout(iface_row)

        subnet_row = QHBoxLayout()
        subnet_row.addWidget(self._field_label("Extra subnets", 170))
        self.extra_subnets = QLineEdit()
        self.extra_subnets.setPlaceholderText("Optional, comma separated: 10.0.0.0/24, 192.168.50.1-254")
        subnet_row.addWidget(self.extra_subnets, 1)
        scan_grid.addLayout(subnet_row)

        interval_row = QHBoxLayout()
        interval_row.addWidget(self._field_label("Automatic scan every", 170))
        self.scan_interval = QSpinBox()
        self.scan_interval.setRange(10, 3600)
        self.scan_interval.setSuffix(" s")
        interval_row.addWidget(self.scan_interval)
        interval_row.addStretch(1)
        scan_grid.addLayout(interval_row)

        self.auto_scan = QCheckBox("Scan automatically while the app is running")
        scan_grid.addWidget(self.auto_scan)
        scan_card.body().addLayout(scan_grid)
        note = label(
            "ARP discovery works without administrator rights. Hosts behind a router "
            "on another subnet are only visible if you add that subnet here.",
            "SectionHint",
        )
        note.setWordWrap(True)
        scan_card.add(note)
        layout.addWidget(scan_card)

        # --- downstream routers -------------------------------------------
        guest_card = Card("Downstream routers", "guest Wi-Fi / second-hop networks")
        guest_grid = QVBoxLayout()
        guest_grid.setSpacing(8)

        self.branch_table = QTableWidget(0, 4)
        self.branch_table.setHorizontalHeaderLabels(
            ["ROUTER IP", "NAME / SSID", "DOWNSTREAM SUBNET", "ASSIGNED DEVICES (IP or MAC)"]
        )
        self.branch_table.verticalHeader().setVisible(False)
        self.branch_table.setShowGrid(False)
        self.branch_table.setAlternatingRowColors(True)
        self.branch_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.branch_table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        branch_header = self.branch_table.horizontalHeader()
        branch_header.setHighlightSections(False)
        branch_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        branch_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        branch_header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        branch_header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.branch_table.setColumnWidth(0, 118)
        self.branch_table.setColumnWidth(2, 142)
        self.branch_table.setMinimumHeight(86)
        guest_grid.addWidget(self.branch_table)

        branch_actions = QHBoxLayout()
        branch_actions.setSpacing(8)
        add_branch = QPushButton("Add router")
        add_branch.setObjectName("Ghost")
        add_branch.clicked.connect(lambda: self._add_branch_row())
        remove_branch = QPushButton("Remove selected")
        remove_branch.setObjectName("Ghost")
        remove_branch.clicked.connect(self._remove_branch_row)
        detect_branch = QPushButton("Detect from devices…")
        detect_branch.setObjectName("Ghost")
        detect_branch.clicked.connect(self._detect_branch)
        for button in (add_branch, remove_branch, detect_branch):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            branch_actions.addWidget(button)
        branch_actions.addStretch(1)
        guest_grid.addLayout(branch_actions)
        guest_card.body().addLayout(guest_grid)

        branch_note = label(
            "A downstream router sits behind the main gateway (for example a guest Wi-Fi "
            "router). Enter the router's address on this LAN and its own downstream subnet "
            "to discover and nest its clients on the topology map. In bridge/AP mode clients "
            "share the main subnet, so list them under assigned devices instead; if the "
            "router has no management address at all, use 0.0.0.0 as its IP. The subnet "
            "must be reachable from this PC; a NAT-ed guest network usually is not.",
            "SectionHint",
        )
        branch_note.setWordWrap(True)
        guest_card.add(branch_note)
        layout.addWidget(guest_card)

        # --- monitoring ---------------------------------------------------
        monitor_card = Card("Monitoring", "ping cadence and offline detection")
        monitor_grid = QVBoxLayout()
        monitor_grid.setSpacing(10)

        ping_row = QHBoxLayout()
        ping_row.addWidget(self._field_label("Ping each device every", 170))
        self.ping_interval = QSpinBox()
        self.ping_interval.setRange(1, 300)
        self.ping_interval.setSuffix(" s")
        ping_row.addWidget(self.ping_interval)
        ping_row.addStretch(1)
        monitor_grid.addLayout(ping_row)

        threshold_row = QHBoxLayout()
        threshold_row.addWidget(self._field_label("Mark offline after", 170))
        self.offline_threshold = QSpinBox()
        self.offline_threshold.setRange(config.MIN_OFFLINE_THRESHOLD, config.MAX_OFFLINE_THRESHOLD)
        self.offline_threshold.setSuffix(" failed probes")
        threshold_row.addWidget(self.offline_threshold)
        threshold_row.addStretch(1)
        monitor_grid.addLayout(threshold_row)

        latency_row = QHBoxLayout()
        latency_row.addWidget(self._field_label("High latency above", 170))
        self.high_latency = QSpinBox()
        self.high_latency.setRange(10, 5000)
        self.high_latency.setSuffix(" ms")
        latency_row.addWidget(self.high_latency)
        latency_row.addStretch(1)
        monitor_grid.addLayout(latency_row)

        loss_row = QHBoxLayout()
        loss_row.addWidget(self._field_label("Packet loss alert above", 170))
        self.loss_threshold = QSpinBox()
        self.loss_threshold.setRange(1, 100)
        self.loss_threshold.setSuffix(" %")
        loss_row.addWidget(self.loss_threshold)
        loss_row.addStretch(1)
        monitor_grid.addLayout(loss_row)

        self.auto_monitor = QCheckBox("Start monitoring automatically")
        self.verify_tcp = QCheckBox(
            "Confirm disconnects with a TCP probe (avoids false alarms for ICMP-blocking hosts)"
        )
        monitor_grid.addWidget(self.auto_monitor)
        monitor_grid.addWidget(self.verify_tcp)
        monitor_card.body().addLayout(monitor_grid)
        layout.addWidget(monitor_card)

        # --- notifications ------------------------------------------------
        notify_card = Card("Notifications", "desktop alerts and sound")
        notify_grid = QVBoxLayout()
        notify_grid.setSpacing(8)
        self.notifications = QCheckBox("Show desktop notifications")
        self.sound = QCheckBox("Play a sound with notifications")
        self.notify_new = QCheckBox("Notify when a new device appears")
        self.notify_latency = QCheckBox("Notify about high latency and packet loss")
        for box in (
            self.notifications,
            self.sound,
            self.notify_new,
            self.notify_latency,
        ):
            notify_grid.addWidget(box)

        notify_hint = label(
            "Disconnects and reconnects are still recorded in Alerts & events, but "
            "they no longer open a desktop popup.",
            "SectionHint",
        )
        notify_hint.setWordWrap(True)
        notify_grid.addWidget(notify_hint)

        quiet_row = QHBoxLayout()
        quiet_row.setSpacing(8)
        self.quiet_hours = QCheckBox("Quiet hours")
        quiet_row.addWidget(self.quiet_hours)
        self.quiet_start = QTimeEdit()
        self.quiet_start.setDisplayFormat("HH:mm")
        self.quiet_end = QTimeEdit()
        self.quiet_end.setDisplayFormat("HH:mm")
        quiet_row.addWidget(self.quiet_start)
        quiet_row.addWidget(QLabel("to"))
        quiet_row.addWidget(self.quiet_end)
        quiet_row.addStretch(1)
        notify_grid.addLayout(quiet_row)
        notify_card.body().addLayout(notify_grid)
        layout.addWidget(notify_card)

        # --- data ---------------------------------------------------------
        data_card = Card("Data", "history, import and export")
        data_grid = QVBoxLayout()
        data_grid.setSpacing(10)

        retention_row = QHBoxLayout()
        retention_row.addWidget(self._field_label("Keep monitoring history", 170))
        self.retention = QSpinBox()
        self.retention.setRange(1, 3650)
        self.retention.setSuffix(" days")
        retention_row.addWidget(self.retention)
        retention_row.addStretch(1)
        data_grid.addLayout(retention_row)

        export_row = QHBoxLayout()
        export_row.setSpacing(8)
        export_csv = QPushButton("Export CSV")
        export_csv.setObjectName("Ghost")
        export_csv.clicked.connect(self._export_csv)
        export_json = QPushButton("Export JSON")
        export_json.setObjectName("Ghost")
        export_json.clicked.connect(self._export_json)
        import_button = QPushButton("Import devices")
        import_button.setObjectName("Ghost")
        import_button.clicked.connect(self._import)
        for button in (export_csv, export_json, import_button):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            export_row.addWidget(button)
        export_row.addStretch(1)
        data_grid.addLayout(export_row)

        maintenance = QHBoxLayout()
        maintenance.setSpacing(8)
        prune = QPushButton("Prune old history")
        prune.setObjectName("Ghost")
        prune.clicked.connect(self._prune)
        clear_history = QPushButton("Clear monitoring history")
        clear_history.setObjectName("Danger")
        clear_history.clicked.connect(self._clear_history)
        for button in (prune, clear_history):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            maintenance.addWidget(button)
        maintenance.addStretch(1)
        data_grid.addLayout(maintenance)

        clear_row = QHBoxLayout()
        clear_row.setSpacing(8)
        clear_devices = QPushButton("Clear device list…")
        clear_devices.setObjectName("Danger")
        clear_devices.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_devices.clicked.connect(self._clear_devices)
        clear_row.addWidget(clear_devices)
        clear_row.addWidget(
            label("Remove every device and start over with a fresh scan.", "SectionHint")
        )
        clear_row.addStretch(1)
        data_grid.addLayout(clear_row)
        data_card.body().addLayout(data_grid)
        layout.addWidget(data_card)

        # --- about --------------------------------------------------------
        about_card = Card("About")
        about_grid = QVBoxLayout()
        about_grid.setSpacing(8)
        about_grid.addWidget(
            label(f"Network Command Center {config.APP_VERSION}", "SectionTitle")
        )
        about_grid.addWidget(label(config.APP_TAGLINE, "SectionHint"))
        self.about_stats = label("", "Muted")
        self.about_stats.setWordWrap(True)
        about_grid.addWidget(self.about_stats)
        about_row = QHBoxLayout()
        open_data = QPushButton("Open data folder")
        open_data.setObjectName("Ghost")
        open_data.clicked.connect(self._open_data_folder)
        about_row.addWidget(open_data)
        about_row.addStretch(1)
        about_grid.addLayout(about_row)
        about_card.body().addLayout(about_grid)
        layout.addWidget(about_card)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.save_button = QPushButton("Save settings")
        self.save_button.setObjectName("Primary")
        self.save_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_button.clicked.connect(self.save)
        reset = QPushButton("Restore defaults")
        reset.setObjectName("Ghost")
        reset.clicked.connect(self._restore_defaults)
        footer.addWidget(self.save_button)
        footer.addWidget(reset)
        footer.addStretch(1)
        self.saved_badge = Badge("", "muted")
        self.saved_badge.hide()
        footer.addWidget(self.saved_badge)
        layout.addLayout(footer)

        self._reload_interfaces()

    def _field_label(self, text: str, width: int = 150) -> QLabel:
        widget = QLabel(text)
        widget.setStyleSheet(f"color: {theme.TEXT_SOFT}; font-size: 9pt;")
        widget.setFixedWidth(width)
        return widget

    # --------------------------------------------------------------- wiring
    def _connect(self) -> None:
        self.controller.settings_changed.connect(lambda _: self.load())
        self.controller.interface_changed.connect(lambda _: self.load())
        self.controller.devices_changed.connect(self._refresh_about)
        self.interface_combo.currentIndexChanged.connect(self._interface_changed)

    def _reload_interfaces(self) -> None:
        interfaces = self.controller.available_interfaces()
        self.interface_combo.blockSignals(True)
        self.interface_combo.clear()
        for info in interfaces:
            self.interface_combo.addItem(f"{info.name} · {info.ip}/{info.prefix}", info.name)
        current = self.controller.interface
        if current:
            index = self.interface_combo.findData(current.name)
            if index >= 0:
                self.interface_combo.setCurrentIndex(index)
        self.interface_combo.blockSignals(False)

    def _interface_changed(self, index: int) -> None:
        if self._loading or index < 0:
            return
        name = self.interface_combo.itemData(index)
        if name:
            self.controller.set_interface(name)
            self.controller.emit_activity(f"Interface switched to {name}")

    # ------------------------------------------------------ branch routers
    def _branch_cell(self, row: int, column: int) -> str:
        item = self.branch_table.item(row, column)
        return item.text().strip() if item else ""

    def _add_branch_row(
        self, ip: str = "", name: str = "", subnet: str = "", members: str = ""
    ) -> None:
        row = self.branch_table.rowCount()
        self.branch_table.insertRow(row)
        for column, value in enumerate((ip, name, subnet, members)):
            item = QTableWidgetItem(value)
            if column == 0:
                item.setFont(theme.mono_font(9))
            elif column == 3:
                item.setForeground(theme.qcolor(theme.MUTED))
            self.branch_table.setItem(row, column, item)
        self.branch_table.setRowHeight(row, 30)

    def _remove_branch_row(self) -> None:
        rows = sorted(
            {index.row() for index in self.branch_table.selectedIndexes()}, reverse=True
        )
        if not rows and self.branch_table.rowCount():
            rows = [self.branch_table.rowCount() - 1]
        for row in rows:
            self.branch_table.removeRow(row)

    def _detect_branch(self) -> None:
        gateway = self.controller.gateway_ip
        devices = [
            device
            for device in self.controller.devices.values()
            if device.ip_address and device.ip_address != gateway
        ]
        if not devices:
            QMessageBox.information(
                self,
                "No devices yet",
                "Run a scan first, then pick the downstream router from the device list.",
            )
            return

        def sort_key(device) -> tuple:
            gear = (device.device_type or "") in ("Network gear", "Router", "Gateway")
            try:
                octets = tuple(int(part) for part in (device.ip_address or "").split("."))
            except ValueError:
                octets = (999, 999, 999, 999)
            return (0 if gear else 1, octets)

        devices.sort(key=sort_key)
        entries = []
        for device in devices:
            detail = " · ".join(
                part
                for part in (
                    device.ip_address,
                    device.manufacturer or "Unknown",
                    device.display_name,
                    device.device_type or "",
                )
                if part
            )
            entries.append(detail)
        choice, accepted = QInputDialog.getItem(
            self,
            "Detect downstream router",
            "Select the router's address on this LAN:",
            entries,
            0,
            False,
        )
        if not accepted or not choice:
            return
        ip = choice.split(" · ", 1)[0].strip()
        for row in range(self.branch_table.rowCount()):
            if self._branch_cell(row, 0) == ip:
                self.controller.emit_activity(f"{ip} is already a downstream router")
                return
        device = next((item for item in devices if item.ip_address == ip), None)
        name = ""
        if device is not None:
            name = device.label or device.hostname or device.manufacturer or ""
        self._add_branch_row(ip, name)
        self.branch_table.setCurrentCell(self.branch_table.rowCount() - 1, 2)

    def _load_branch_routers(self) -> None:
        self.branch_table.setRowCount(0)
        for router in self.controller.branch_routers():
            self._add_branch_row(
                router.ip,
                router.label,
                router.subnet,
                ", ".join(router.members),
            )

    # ----------------------------------------------------------------- data
    def load(self) -> None:
        self._loading = True
        settings = self.controller.settings
        self.scan_interval.setValue(int(settings.get("scan_interval", 60)))
        self.ping_interval.setValue(int(settings.get("ping_interval", 2)))
        self.offline_threshold.setValue(int(settings.get("offline_threshold", 3)))
        self.high_latency.setValue(int(settings.get("high_latency_ms", 120)))
        self.loss_threshold.setValue(int(settings.get("loss_threshold", 10)))
        self.retention.setValue(int(settings.get("retention_days", 30)))
        self.extra_subnets.setText(settings.get("extra_subnets", ""))
        self._load_branch_routers()
        self.auto_scan.setChecked(settings.get("auto_scan", "1") == "1")
        self.auto_monitor.setChecked(settings.get("auto_monitor", "1") == "1")
        self.verify_tcp.setChecked(settings.get("verify_offline_tcp", "1") == "1")
        self.notifications.setChecked(settings.get("notifications", "1") == "1")
        self.sound.setChecked(settings.get("sound", "1") == "1")
        self.notify_new.setChecked(settings.get("notify_new_device", "1") == "1")
        self.notify_latency.setChecked(settings.get("notify_latency", "0") == "1")
        self.quiet_hours.setChecked(settings.get("quiet_hours", "0") == "1")
        self.quiet_start.setTime(QTime.fromString(settings.get("quiet_start", "23:00"), "HH:mm"))
        self.quiet_end.setTime(QTime.fromString(settings.get("quiet_end", "07:00"), "HH:mm"))
        self._loading = False
        self._reload_interfaces()
        self._refresh_about()

    def _refresh_about(self) -> None:
        try:
            vendors = table_size()
        except Exception:
            vendors = 0
        total = len(self.controller.devices)
        unack = self.controller.unacknowledged()
        self.about_stats.setText(
            f"{total} known devices · {vendors:,} MAC prefixes loaded · "
            f"{unack} unread alerts\nData folder: {config.DATA_DIR}"
        )

    # ---------------------------------------------------------------- save
    def save(self) -> None:
        entries = []
        for row in range(self.branch_table.rowCount()):
            ip = self._branch_cell(row, 0)
            if not ip:
                continue
            entries.append(
                {
                    "ip": ip,
                    "label": self._branch_cell(row, 1),
                    "subnet": self._branch_cell(row, 2),
                    "members": self._branch_cell(row, 3),
                }
            )
        routers = parse_branch_routers(entries)
        values = {
            "scan_interval": self.scan_interval.value(),
            "ping_interval": self.ping_interval.value(),
            "offline_threshold": self.offline_threshold.value(),
            "high_latency_ms": self.high_latency.value(),
            "loss_threshold": self.loss_threshold.value(),
            "retention_days": self.retention.value(),
            "extra_subnets": self.extra_subnets.text().strip(),
            "branch_routers": serialize_branch_routers(routers),
            "auto_scan": 1 if self.auto_scan.isChecked() else 0,
            "auto_monitor": 1 if self.auto_monitor.isChecked() else 0,
            "verify_offline_tcp": 1 if self.verify_tcp.isChecked() else 0,
            "notifications": 1 if self.notifications.isChecked() else 0,
            "sound": 1 if self.sound.isChecked() else 0,
            "notify_new_device": 1 if self.notify_new.isChecked() else 0,
            "notify_latency": 1 if self.notify_latency.isChecked() else 0,
            "quiet_hours": 1 if self.quiet_hours.isChecked() else 0,
            "quiet_start": self.quiet_start.time().toString("HH:mm"),
            "quiet_end": self.quiet_end.time().toString("HH:mm"),
        }
        self.controller.update_settings(values)
        normalised = {router.ip: router for router in routers}
        invalid_subnet = any(
            entry["subnet"]
            and (entry["ip"] not in normalised or not normalised[entry["ip"]].subnet)
            for entry in entries
        )
        skipped_rows = any(
            not self._branch_cell(row, 0)
            and any(self._branch_cell(row, column) for column in (1, 2, 3))
            for row in range(self.branch_table.rowCount())
        )
        issues: list[str] = []
        if len(routers) < len(entries) or invalid_subnet or skipped_rows:
            issues.append(
                "Invalid rows were not saved. Check the router IP addresses and "
                "downstream subnets."
            )
        gateway_conflicts = sorted({
            router.ip
            for router in routers
            if self.controller.gateway_ip and router.ip == self.controller.gateway_ip
        })
        if gateway_conflicts:
            issues.append(
                f"{', '.join(gateway_conflicts)} is the main gateway. Enter the "
                "downstream router's own LAN address instead."
            )
        if issues:
            QMessageBox.warning(self, "Check downstream routers", "\n\n".join(issues))
        self.saved_badge.setText("Saved")
        self.saved_badge.set_tone("ok")
        self.saved_badge.show()
        self.controller.emit_activity("Settings saved")

    def _restore_defaults(self) -> None:
        answer = QMessageBox.question(
            self,
            "Restore defaults",
            "Reset every setting to its default value?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.controller.reset_settings()
            self.load()

    # ------------------------------------------------------------- data ops
    def _export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Export devices as CSV", "network-devices.csv", "CSV files (*.csv)"
        )
        if not path:
            return
        count = self.controller.export_csv(path)
        self.controller.emit_activity(f"Exported {count} devices to {Path(path).name}")

    def _export_json(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Export as JSON", "network-devices.json", "JSON files (*.json)"
        )
        if not path:
            return
        count = self.controller.export_json(path)
        self.controller.emit_activity(f"Exported {count} devices to {Path(path).name}")

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Import devices", "", "Device exports (*.csv *.json);;All files (*.*)"
        )
        if not path:
            return
        try:
            added, merged = self.controller.import_devices(path)
        except Exception as exc:
            QMessageBox.warning(self, "Import failed", str(exc))
            return
        self.controller.emit_activity(f"Imported {added} devices ({merged} merged)")

    def _prune(self) -> None:
        self.controller.prune_history(force=True)
        self.controller.emit_activity("Old measurements pruned")

    def _clear_history(self) -> None:
        answer = QMessageBox.question(
            self,
            "Clear history",
            "Delete all recorded latency measurements? Devices stay in the list.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.controller.clear_history()

    def _clear_devices(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("Clear device list")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText("Remove every discovered device?")
        box.setInformativeText(
            "Device details, ping history and alert history will be deleted. "
            "This cannot be undone."
        )
        clear_scan = box.addButton("Clear and rescan", QMessageBox.ButtonRole.AcceptRole)
        clear_only = box.addButton("Clear only", QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked not in (clear_scan, clear_only):
            return
        removed = self.controller.clear_devices()
        self._refresh_about()
        if clicked is clear_scan:
            self.controller.scan(manual=True)
        self.controller.emit_activity(
            f"Cleared {removed} devices" + (" — scanning now" if clicked is clear_scan else "")
        )

    def _open_data_folder(self) -> None:
        try:
            os.startfile(str(config.DATA_DIR))  # type: ignore[attr-defined]
        except Exception:
            self.controller.emit_activity(f"Data folder: {config.DATA_DIR}")
