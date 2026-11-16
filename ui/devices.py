"""All devices: search, filter, live table and row actions."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from core.branches import member_matches
from core.controller import Controller
from database.repositories import OFFLINE, ONLINE, UNKNOWN
from ui import theme
from ui.device_details import DeviceDetailsDialog
from ui.models import (
    COLUMNS,
    LatencyDelegate,
    MutedDelegate,
    SparkDelegate,
    StatusDelegate,
    DeviceFilterProxy,
    DeviceTableModel,
)
from ui.widgets import Card


class DevicesPage(QWidget):
    toolRequested = Signal(str, str)  # tool key, target ip

    def __init__(self, controller: Controller, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self._dialogs: dict[int, DeviceDetailsDialog] = {}
        self._build()
        self._connect()
        self.refresh()

    # ------------------------------------------------------------------- ui
    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 16, 22, 18)
        layout.setSpacing(12)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search name, IP, MAC, vendor, tag…")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(260)
        self.search.setMaximumWidth(340)
        toolbar.addWidget(self.search)

        self.status_filter = QComboBox()
        for label_text, value in (
            ("All statuses", "all"),
            ("Online", ONLINE),
            ("Offline", OFFLINE),
            ("Unknown", UNKNOWN),
        ):
            self.status_filter.addItem(label_text, value)
        toolbar.addWidget(self.status_filter)

        self.group_filter = QComboBox()
        self.group_filter.addItem("All groups", "all")
        toolbar.addWidget(self.group_filter)

        self.favorites_only = QCheckBox("Favorites")
        toolbar.addWidget(self.favorites_only)

        self.class_legend = QLabel(
            f'<span style="color:{theme.PC}">●</span> PC&nbsp;&nbsp;'
            f'<span style="color:{theme.RANDOM_MAC}">●</span> Randomised MAC'
        )
        self.class_legend.setTextFormat(Qt.TextFormat.RichText)
        self.class_legend.setStyleSheet(f"color: {theme.MUTED}; font-size: 8.6pt; padding-left: 6px;")
        self.class_legend.setToolTip(
            "Cyan device names are computers. Violet MAC addresses are locally "
            "administered (random/private) addresses."
        )
        toolbar.addStretch(1)

        self.count_label = QLabel("0 devices")
        self.count_label.setStyleSheet(f"color: {theme.MUTED}; font-size: 9pt;")
        toolbar.addWidget(self.count_label)

        ping_button = QPushButton("Ping now")
        ping_button.setObjectName("Ghost")
        ping_button.setCursor(Qt.CursorShape.PointingHandCursor)
        ping_button.clicked.connect(self._ping_selected)
        toolbar.addWidget(ping_button)

        layout.addLayout(toolbar)

        legend_row = QHBoxLayout()
        legend_row.setContentsMargins(0, 0, 0, 0)
        legend_row.addStretch(1)
        legend_row.addWidget(self.class_legend)
        layout.addLayout(legend_row)

        self.table = QTableView()
        self.model = DeviceTableModel(self.controller, self)
        self.proxy = DeviceFilterProxy(self)
        self.proxy.setSourceModel(self.model)
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(2, Qt.SortOrder.AscendingOrder)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        self.table.doubleClicked.connect(lambda _: self._open_selected())

        status_delegate = StatusDelegate(self.controller, self.table)
        spark_delegate = SparkDelegate(self.controller, self.table)
        latency_delegate = LatencyDelegate(self.controller, self.table)
        loss_delegate = MutedDelegate(self.table)
        self.table.setItemDelegateForColumn(0, status_delegate)
        self.table.setItemDelegateForColumn(6, spark_delegate)
        self.table.setItemDelegateForColumn(7, latency_delegate)
        self.table.setItemDelegateForColumn(8, loss_delegate)

        header = self.table.horizontalHeader()
        header.setHighlightSections(False)
        header.setMinimumSectionSize(56)
        for index, (_, _, width) in enumerate(COLUMNS):
            self.table.setColumnWidth(index, width)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)

        layout.addWidget(self.table, 1)

        self.empty_hint = QLabel(
            "No devices yet · run a scan from the toolbar to discover the LAN"
        )
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_hint.setStyleSheet(f"color: {theme.DIM}; padding: 10px;")
        self.empty_hint.hide()
        layout.addWidget(self.empty_hint)

    def _connect(self) -> None:
        self.search.textChanged.connect(self.proxy.set_search)
        self.status_filter.currentIndexChanged.connect(
            lambda _: self.proxy.set_status(self.status_filter.currentData())
        )
        self.group_filter.currentIndexChanged.connect(
            lambda _: self.proxy.set_group(self.group_filter.currentData())
        )
        self.favorites_only.toggled.connect(self.proxy.set_favorites)
        self.proxy.rowsInserted.connect(lambda *_: self._update_count())
        self.proxy.rowsRemoved.connect(lambda *_: self._update_count())

        self.controller.devices_changed.connect(self.refresh)
        self.controller.probe_batch.connect(self._on_probes)
        self.controller.scan_finished.connect(lambda _: self.refresh())

        self._tick = QTimer(self)
        self._tick.setInterval(3000)
        self._tick.timeout.connect(self._refresh_ages)
        self._tick.start()

    # --------------------------------------------------------------- updates
    def refresh(self) -> None:
        selected = self._selected_device_id()
        self.model.refresh()
        self._sync_groups()
        self.proxy.invalidate()
        if selected is not None:
            self._select_device(selected)
        self._update_count()

    def _sync_groups(self) -> None:
        groups = ["all"] + self.controller.groups()
        current = self.group_filter.currentData()
        if [self.group_filter.itemData(i) for i in range(self.group_filter.count())] == groups:
            return
        self.group_filter.blockSignals(True)
        self.group_filter.clear()
        self.group_filter.addItem("All groups", "all")
        for group in groups[1:]:
            self.group_filter.addItem(group, group)
        index = self.group_filter.findData(current)
        self.group_filter.setCurrentIndex(max(0, index))
        self.group_filter.blockSignals(False)

    def _on_probes(self, results) -> None:
        ids = [r.device_id for r in results]
        self.model.touch(ids)
        self._update_count()

    def _refresh_ages(self) -> None:
        self.model.touch(list(self.controller.devices.keys()))
        self._update_count()

    def _update_count(self) -> None:
        visible = self.proxy.rowCount()
        total = len(self.controller.devices)
        summary = self.controller.summary()
        text = f"{visible} of {total} devices"
        if total:
            text += f"  ·  {summary['online']} online  ·  {summary['offline']} offline"
        self.count_label.setText(text)
        self.empty_hint.setVisible(visible == 0)
        self.empty_hint.setText(
            "No devices match the current filters"
            if total
            else "No devices yet · run a scan to discover the LAN"
        )
        self.table.setVisible(visible > 0)

    # ------------------------------------------------------------- selection
    def _selected_device_id(self) -> int | None:
        indexes = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not indexes:
            return None
        return indexes[0].data(Qt.ItemDataRole.UserRole + 1)

    def _select_device(self, device_id: int) -> None:
        row = self.model.row_for(device_id)
        if row < 0:
            return
        proxy_index = self.proxy.mapFromSource(self.model.index(row, 0))
        if proxy_index.isValid():
            self.table.selectRow(proxy_index.row())

    def _device_at_proxy_row(self, row: int):
        source = self.proxy.mapToSource(self.proxy.index(row, 0))
        return self.model.device_at(source.row())

    # ------------------------------------------------------------------ menu
    def _context_menu(self, point: QPoint) -> None:
        index = self.table.indexAt(point)
        if not index.isValid():
            return
        device = self._device_at_proxy_row(index.row())
        if device is None:
            return
        self.table.selectRow(index.row())

        menu = QMenu(self)
        menu.addAction("Open details", self._open_selected)
        menu.addSeparator()
        ping = QAction("Ping now", menu)
        ping.triggered.connect(lambda: self.controller.ping_once(device.id))
        menu.addAction(ping)
        traceroute = QAction("Traceroute", menu)
        traceroute.triggered.connect(
            lambda: self.toolRequested.emit("traceroute", device.ip_address or "")
        )
        traceroute.setEnabled(bool(device.ip_address))
        menu.addAction(traceroute)
        ports = QAction("Check open ports", menu)
        ports.triggered.connect(lambda: self.toolRequested.emit("ports", device.ip_address or ""))
        ports.setEnabled(bool(device.ip_address))
        menu.addAction(ports)
        wake = QAction("Wake on LAN", menu)
        wake.triggered.connect(lambda: self.controller.wake_device(device.id))
        wake.setEnabled(bool(device.mac_address))
        menu.addAction(wake)
        menu.addSeparator()

        favorite = QAction(
            ("Remove from favorites" if device.favorite else "Add to favorites"), menu
        )
        favorite.triggered.connect(
            lambda: self.controller.update_device(device.id, favorite=0 if device.favorite else 1)
        )
        menu.addAction(favorite)

        monitor = QAction(("Stop monitoring" if device.monitored else "Start monitoring"), menu)
        monitor.triggered.connect(
            lambda: self.controller.update_device(
                device.id, monitored=0 if device.monitored else 1
            )
        )
        menu.addAction(monitor)

        branches = [
            router
            for router in self.controller.branch_routers()
            if router.ip != device.ip_address
        ]
        if branches:
            assign_menu = menu.addMenu("Downstream router")
            current = next(
                (
                    router.ip
                    for router in branches
                    if router.matches_member(device.ip_address, device.mac_address)
                ),
                "",
            )
            for router in branches:
                action = QAction(router.title, assign_menu)
                action.setCheckable(True)
                action.setChecked(router.ip == current)
                action.triggered.connect(
                    lambda _checked=False, ip=router.ip: self._assign_branch(device, ip)
                )
                assign_menu.addAction(action)
            if current:
                assign_menu.addSeparator()
                clear = QAction("Not assigned", assign_menu)
                clear.triggered.connect(lambda: self._assign_branch(device, ""))
                assign_menu.addAction(clear)

        refresh_meta = menu.addMenu("Refresh information")
        hostname = QAction("Resolve hostname", refresh_meta)
        hostname.triggered.connect(lambda: self.controller.refresh_hostname(device.id))
        refresh_meta.addAction(hostname)
        vendor = QAction("Look up manufacturer", refresh_meta)
        vendor.triggered.connect(lambda: self.controller.refresh_vendor(device.id))
        refresh_meta.addAction(vendor)

        menu.addSeparator()
        delete = QAction("Remove device", menu)
        delete.triggered.connect(lambda: self._delete(device))
        menu.addAction(delete)

        menu.exec(self.table.viewport().mapToGlobal(point))

    def _assign_branch(self, device, router_ip: str) -> None:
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
            if router.ip == router_ip:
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

    def _delete(self, device) -> None:
        from PySide6.QtWidgets import QMessageBox

        answer = QMessageBox.question(
            self,
            "Remove device",
            f"Remove {device.display_name} from the list? Its history will be deleted too.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.controller.delete_device(device.id)
            dialog = self._dialogs.pop(device.id, None)
            if dialog:
                dialog.close()

    def _ping_selected(self) -> None:
        device_id = self._selected_device_id()
        if device_id:
            self.controller.ping_once(device_id)

    def _open_selected(self) -> None:
        device_id = self._selected_device_id()
        if not device_id:
            return
        self.open_device(device_id)

    def open_device(self, device_id: int) -> None:
        dialog = self._dialogs.get(device_id)
        if dialog and dialog.isVisible():
            dialog.raise_()
            dialog.activateWindow()
            return
        device = self.controller.device(device_id)
        if not device:
            return
        dialog = DeviceDetailsDialog(self.controller, device_id, self)
        dialog.toolRequested.connect(self.toolRequested)
        dialog.finished.connect(lambda _: self._dialogs.pop(device_id, None))
        self._dialogs[device_id] = dialog
        dialog.show()
