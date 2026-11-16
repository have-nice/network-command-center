"""Network scanner page: targeted sweeps plus traceroute, port checks and WoL."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.controller import Controller
from network.interfaces import parse_targets
from network.tools import check_ports, traceroute, wake_on_lan
from services.tasks import FunctionWorker
from ui import theme
from ui.widgets import Badge, Card, label


class ScannerPage(QWidget):
    deviceSelected = Signal(int)

    def __init__(self, controller: Controller, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self._workers: list[FunctionWorker] = []
        self._build()
        self._connect()
        self._prefill_target()

    # ------------------------------------------------------------------- ui
    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 16, 22, 18)
        layout.setSpacing(12)

        scan_card = Card("Scan targets", "CIDR, range or single address")
        row = QHBoxLayout()
        row.setSpacing(8)
        self.target_input = QLineEdit()
        self.target_input.setPlaceholderText("e.g. 192.168.1.0/24, 192.168.1.10-60, 10.0.0.5")
        row.addWidget(self.target_input, 1)

        self.scan_button = QPushButton("Scan")
        self.scan_button.setObjectName("Primary")
        self.scan_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.scan_button.clicked.connect(self._start_scan)
        row.addWidget(self.scan_button)

        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setObjectName("Ghost")
        self.cancel_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self.controller.cancel_scan)
        row.addWidget(self.cancel_button)

        local_button = QPushButton("Local subnet")
        local_button.setObjectName("Ghost")
        local_button.setCursor(Qt.CursorShape.PointingHandCursor)
        local_button.clicked.connect(self._prefill_target)
        row.addWidget(local_button)
        scan_card.body().addLayout(row)

        progress_row = QHBoxLayout()
        progress_row.setSpacing(10)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFixedHeight(8)
        progress_row.addWidget(self.progress, 1)
        self.progress_label = label("Idle", "SectionHint")
        progress_row.addWidget(self.progress_label)
        scan_card.body().addLayout(progress_row)
        layout.addWidget(scan_card)

        columns = QHBoxLayout()
        columns.setSpacing(14)
        layout.addLayout(columns, 1)

        results_card = Card("Results", "hosts that answered this sweep")
        self.results_badge = Badge("0 hosts", "muted")
        results_card.add_header_widget(self.results_badge)
        self.results = QTableWidget(0, 5)
        self.results.setHorizontalHeaderLabels(["IP ADDRESS", "MAC ADDRESS", "MANUFACTURER", "HOSTNAME", "RTT"])
        self.results.verticalHeader().setVisible(False)
        self.results.setShowGrid(False)
        self.results.setAlternatingRowColors(True)
        self.results.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.results.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.results.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.results.setColumnWidth(0, 120)
        self.results.setColumnWidth(1, 140)
        self.results.setColumnWidth(4, 70)
        self.results.doubleClicked.connect(self._open_result)
        results_card.add(self.results, 1)

        actions = QHBoxLayout()
        open_button = QPushButton("Open device")
        open_button.setObjectName("Ghost")
        open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        open_button.clicked.connect(self._open_result)
        actions.addWidget(open_button)
        actions.addStretch(1)
        results_card.body().addLayout(actions)
        columns.addWidget(results_card, 3)

        tools_card = Card("Network tools", "")
        tools_card.setMinimumWidth(340)
        self.tabs = QTabWidget()
        self.tabs.tabBar().setElideMode(Qt.TextElideMode.ElideNone)
        self.tabs.addTab(self._build_traceroute_tab(), "Traceroute")
        self.tabs.addTab(self._build_ports_tab(), "Port check")
        self.tabs.addTab(self._build_wake_tab(), "Wake-on-LAN")
        tools_card.add(self.tabs, 1)
        columns.addWidget(tools_card, 2)

    def _build_traceroute_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 12, 10, 10)
        layout.setSpacing(8)
        row = QHBoxLayout()
        self.route_input = QLineEdit()
        self.route_input.setPlaceholderText("Host or IP")
        row.addWidget(self.route_input, 1)
        route_button = QPushButton("Trace")
        route_button.setCursor(Qt.CursorShape.PointingHandCursor)
        route_button.clicked.connect(self._start_traceroute)
        row.addWidget(route_button)
        layout.addLayout(row)
        self.route_output = QPlainTextEdit()
        self.route_output.setReadOnly(True)
        self.route_output.setPlaceholderText("Hops will appear here…")
        self.route_output.setStyleSheet(
            f"background-color: {theme.CARD_ALT}; border: 1px solid {theme.BORDER_SOFT};"
            f"border-radius: 8px; color: {theme.TEXT_SOFT}; font-family: '{theme.FONT_MONO}';"
            "font-size: 8.6pt; padding: 6px;"
        )
        layout.addWidget(self.route_output, 1)
        return tab

    def _build_ports_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 12, 10, 10)
        layout.setSpacing(8)
        row = QHBoxLayout()
        self.port_input = QLineEdit()
        self.port_input.setPlaceholderText("Host or IP")
        row.addWidget(self.port_input, 1)
        check_button = QPushButton("Check")
        check_button.setCursor(Qt.CursorShape.PointingHandCursor)
        check_button.clicked.connect(self._start_port_check)
        row.addWidget(check_button)
        layout.addLayout(row)
        self.port_list = QLineEdit("22, 80, 135, 139, 443, 445, 3389, 8080, 9100")
        self.port_list.setPlaceholderText("Ports, comma separated")
        layout.addWidget(self.port_list)
        self.port_table = QTableWidget(0, 3)
        self.port_table.setHorizontalHeaderLabels(["PORT", "SERVICE", "STATE"])
        self.port_table.verticalHeader().setVisible(False)
        self.port_table.setShowGrid(False)
        self.port_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.port_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.port_table.setColumnWidth(0, 70)
        self.port_table.setColumnWidth(2, 80)
        layout.addWidget(self.port_table, 1)
        return tab

    def _build_wake_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 12, 10, 10)
        layout.setSpacing(8)
        self.wake_input = QLineEdit()
        self.wake_input.setPlaceholderText("MAC address, e.g. A4:5E:60:11:22:33")
        layout.addWidget(self.wake_input)
        wake_button = QPushButton("Send magic packet")
        wake_button.setObjectName("Primary")
        wake_button.setCursor(Qt.CursorShape.PointingHandCursor)
        wake_button.clicked.connect(self._send_wake)
        layout.addWidget(wake_button)
        self.wake_status = QLabel(
            "Wake-on-LAN must be enabled in the target's BIOS and network adapter settings."
        )
        self.wake_status.setWordWrap(True)
        self.wake_status.setStyleSheet(f"color: {theme.DIM}; font-size: 8.6pt;")
        layout.addWidget(self.wake_status)
        layout.addStretch(1)
        return tab

    # --------------------------------------------------------------- wiring
    def _connect(self) -> None:
        self.controller.scan_started.connect(self._on_scan_started)
        self.controller.scan_progress.connect(self._on_scan_progress)
        self.controller.scan_finished.connect(self._on_scan_finished)
        self.controller.interface_changed.connect(self._on_interface)
        self.controller.alerts_changed.connect(lambda: None)

    def _on_interface(self, interface) -> None:
        if interface and not self.target_input.text().strip():
            self._prefill_target()

    def _prefill_target(self) -> None:
        interface = self.controller.interface
        if interface:
            extras = (self.controller.settings.get("extra_subnets") or "").strip()
            subnets: list[str] = []
            for router in self.controller.branch_routers():
                network = router.network
                if network is None:
                    continue
                try:
                    if network.subnet_of(interface.network):
                        continue  # bridged/AP or misconfigured: main sweep covers it
                except TypeError:
                    pass
                subnets.append(network.with_prefixlen)
            self.target_input.setText(
                " ".join(
                    part
                    for part in (interface.cidr, extras, " ".join(dict.fromkeys(subnets)))
                    if part
                )
            )

    # ----------------------------------------------------------------- scan
    def _start_scan(self) -> None:
        targets = parse_targets(self.target_input.text())
        if not targets:
            self.progress_label.setText("Enter a valid target range")
            return
        self.controller.scan(targets, manual=True)
        if not self.controller.scanning:
            self.progress_label.setText("A scan is already running")

    def _on_scan_started(self, scope: str) -> None:
        self.scan_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.progress.setRange(0, 0)
        self.progress_label.setText(f"Scanning {scope}…")
        self.results.setRowCount(0)
        self.results_badge.setText("scanning…")

    def _on_scan_progress(self, done: int, total: int, phase: str) -> None:
        self.progress.setRange(0, max(total, 1))
        self.progress.setValue(min(done, total))
        self.progress_label.setText(f"{phase} · {done}/{total}")

    def _on_scan_finished(self, report) -> None:
        self.scan_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        self.progress.setRange(0, 100)
        self.progress.setValue(100)
        if report.error:
            self.progress_label.setText(f"Scan failed: {report.error}")
            return
        self.progress_label.setText(
            f"{report.found} hosts in {report.duration:.1f}s · {report.method}"
        )
        self.results_badge.setText(f"{report.found} hosts")
        self._fill_results(report.devices)

    def _fill_results(self, devices) -> None:
        self.results.setRowCount(len(devices))
        for row, device in enumerate(devices):
            ip_item = QTableWidgetItem(device.ip)
            ip_item.setFont(theme.mono_font(9))
            ip_item.setData(Qt.ItemDataRole.UserRole, device.ip)
            mac_item = QTableWidgetItem(device.mac or "—")
            mac_item.setFont(theme.mono_font(8.6))
            mac_item.setForeground(theme.qcolor(theme.MUTED))
            vendor_item = QTableWidgetItem(device.vendor or "Unknown")
            vendor_item.setForeground(theme.qcolor(theme.TEXT_SOFT))
            host_item = QTableWidgetItem(device.hostname or "—")
            host_item.setForeground(theme.qcolor(theme.MUTED))
            rtt_item = QTableWidgetItem(
                f"{device.latency:.0f} ms" if device.latency is not None else "—"
            )
            rtt_item.setFont(theme.mono_font(9))
            rtt_item.setTextAlignment(
                int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            )
            for column, item in enumerate(
                (ip_item, mac_item, vendor_item, host_item, rtt_item)
            ):
                self.results.setItem(row, column, item)
            self.results.setRowHeight(row, 32)

    def _open_result(self) -> None:
        rows = self.results.selectionModel().selectedRows() if self.results.selectionModel() else []
        if not rows:
            return
        item = self.results.item(rows[0].row(), 0)
        if not item:
            return
        ip = item.data(Qt.ItemDataRole.UserRole)
        for device in self.controller.devices.values():
            if device.ip_address == ip:
                self.deviceSelected.emit(device.id)
                return

    # ---------------------------------------------------------------- tools
    def focus_tool(self, tool: str, target: str) -> None:
        if tool == "traceroute":
            self.tabs.setCurrentIndex(0)
            self.route_input.setText(target)
            if target:
                self._start_traceroute()
        elif tool == "ports":
            self.tabs.setCurrentIndex(1)
            self.port_input.setText(target)
            if target:
                self._start_port_check()

    def _run(self, label_text: str, fn, *args, on_done) -> None:
        worker = FunctionWorker(fn, *args)
        worker.done.connect(on_done)
        worker.failed.connect(lambda message: self.route_output.appendPlainText(f"{label_text} failed: {message}"))
        worker.finished.connect(lambda: self._workers.remove(worker) if worker in self._workers else None)
        self._workers.append(worker)
        worker.start()

    def _start_traceroute(self) -> None:
        target = self.route_input.text().strip()
        if not target:
            return
        self.route_output.setPlainText(f"Tracing route to {target}…")
        self._run("Traceroute", traceroute, target, on_done=self._show_hops)

    def _show_hops(self, hops) -> None:
        self.route_output.clear()
        if not hops:
            self.route_output.setPlainText("No hops returned.")
            return
        for hop in hops:
            rtt = f"{hop.rtt:>5.0f} ms" if hop.rtt is not None else "    *  "
            self.route_output.appendPlainText(f"{hop.ttl:>2}   {hop.ip:<16} {rtt}  {hop.hostname}")

    def _start_port_check(self) -> None:
        target = self.port_input.text().strip()
        if not target:
            return
        ports = []
        for chunk in self.port_list.text().split(","):
            chunk = chunk.strip()
            if chunk.isdigit() and 0 < int(chunk) < 65536:
                ports.append(int(chunk))
        if not ports:
            return
        self.port_table.setRowCount(0)
        self._run("Port check", check_ports, target, ports, on_done=self._show_ports)

    def _show_ports(self, results) -> None:
        open_results = [r for r in results if r.open]
        shown = open_results or results
        self.port_table.setRowCount(len(shown))
        for row, result in enumerate(shown):
            port_item = QTableWidgetItem(str(result.port))
            port_item.setFont(theme.mono_font(9))
            service_item = QTableWidgetItem(result.service or "—")
            state_item = QTableWidgetItem("open" if result.open else "closed")
            state_item.setForeground(
                theme.qcolor(theme.ONLINE if result.open else theme.DIM)
            )
            for column, item in enumerate((port_item, service_item, state_item)):
                self.port_table.setItem(row, column, item)
            self.port_table.setRowHeight(row, 30)
        if not open_results:
            self.port_table.setRowCount(1)
            self.port_table.setItem(0, 0, QTableWidgetItem("—"))
            self.port_table.setItem(0, 1, QTableWidgetItem("No common ports open"))
            self.port_table.setItem(0, 2, QTableWidgetItem("closed"))

    def _send_wake(self) -> None:
        mac = self.wake_input.text().strip()
        broadcast = self.controller.interface.broadcast if self.controller.interface else "255.255.255.255"
        if wake_on_lan(mac, broadcast):
            self.wake_status.setText(f"Magic packet sent for {mac} via {broadcast}.")
            self.wake_status.setStyleSheet(f"color: {theme.ONLINE}; font-size: 8.6pt;")
        else:
            self.wake_status.setText("That MAC address is not valid.")
            self.wake_status.setStyleSheet(f"color: {theme.OFFLINE}; font-size: 8.6pt;")
