"""Main window: navigation shell, header, tray integration and notifications."""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QStatusBar,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

import config
from core.controller import Controller
from ui import theme
from ui.alerts import AlertsPage
from ui.dashboard import DashboardPage
from ui.devices import DevicesPage
from ui.scanner import ScannerPage
from ui.settings import SettingsPage
from ui.topology import TopologyPage
from ui.widgets import Badge, glyph_icon, glyph_label

PAGES = {
    "dashboard": ("Overview", "Live state of your network, updated continuously"),
    "devices": ("Devices", "Every host discovered on the local network"),
    "topology": ("Topology", "Logical map of gateway and connected devices"),
    "alerts": ("Alerts & events", "Disconnects, reconnects and network incidents"),
    "scanner": ("Network scanner", "Targeted sweeps, traceroute, ports and Wake-on-LAN"),
    "settings": ("Settings", "Discovery, monitoring, notifications and data"),
}

NAV_ICONS = {
    "dashboard": theme.ICON["dashboard"],
    "devices": theme.ICON["devices"],
    "topology": theme.ICON["topology"],
    "alerts": theme.ICON["alerts"],
    "scanner": theme.ICON["scanner"],
    "settings": theme.ICON["settings"],
}


class NavButton(QPushButton):
    def __init__(self, key: str, text: str, parent=None) -> None:
        super().__init__(text, parent)
        self.key = key
        self.setObjectName("NavButton")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIconSize(QSize(16, 16))
        self.setMinimumHeight(38)

    def set_glyph_color(self, color: str) -> None:
        pixmap = QPixmap(32, 32)
        pixmap.fill(Qt.GlobalColor.transparent)
        from PySide6.QtGui import QPainter

        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(theme.icon_font(11))
        painter.setPen(theme.qcolor(color))
        painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, NAV_ICONS[self.key])
        painter.end()
        self.setIcon(QIcon(pixmap))


class MainWindow(QMainWindow):
    def __init__(self, controller: Controller) -> None:
        super().__init__()
        self.controller = controller
        self._tray_hint_shown = False
        self._scanning = False
        # Discovery/monitoring settle in the first seconds; suppress the burst
        # of tray balloons that would otherwise appear on every launch.
        self._notify_ready_at = time.monotonic() + 12.0
        self._settings = QSettings("NetworkCommandCenter", "NCC")
        self.setWindowTitle(config.APP_NAME)
        self.setWindowIcon(theme.make_app_icon())
        self.setMinimumSize(1120, 720)
        self.resize(1400, 880)

        self._build()
        self._connect()
        self._build_tray()
        self._install_shortcuts()

        geometry = self._settings.value("window/geometry")
        if geometry:
            self.restoreGeometry(geometry)
        self.navigate("dashboard")

    # ------------------------------------------------------------------- ui
    def _build(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # --- sidebar ------------------------------------------------------
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(232)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(14, 16, 14, 12)
        side_layout.setSpacing(6)

        brand = QHBoxLayout()
        brand.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(theme.make_app_icon(56).pixmap(34, 34))
        brand.addWidget(logo)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        name = QLabel("NETWORK")
        name.setObjectName("BrandName")
        tagline = QLabel("COMMAND CENTER")
        tagline.setObjectName("BrandTag")
        brand_text.addWidget(name)
        brand_text.addWidget(tagline)
        brand.addLayout(brand_text)
        brand.addStretch(1)
        side_layout.addLayout(brand)
        side_layout.addSpacing(18)

        monitoring_label = QLabel("MONITORING")
        monitoring_label.setObjectName("NavSection")
        side_layout.addWidget(monitoring_label)
        self.nav_buttons: dict[str, NavButton] = {}
        for key in ("dashboard", "devices", "topology"):
            self._add_nav(side_layout, key, PAGES[key][0])

        side_layout.addSpacing(12)
        ops_label = QLabel("OPERATIONS")
        ops_label.setObjectName("NavSection")
        side_layout.addWidget(ops_label)
        for key in ("alerts", "scanner"):
            self._add_nav(side_layout, key, PAGES[key][0])

        side_layout.addStretch(1)
        self._add_nav(side_layout, "settings", PAGES["settings"][0])

        footer = QFrame()
        footer.setObjectName("SidebarFooter")
        footer_layout = QVBoxLayout(footer)
        footer_layout.setContentsMargins(10, 12, 10, 4)
        footer_layout.setSpacing(4)
        self.footer_interface = QLabel("Detecting adapter…")
        self.footer_interface.setWordWrap(True)
        self.footer_interface.setStyleSheet(f"color: {theme.MUTED}; font-size: 8.2pt;")
        self.footer_network = QLabel("—")
        self.footer_network.setStyleSheet(f"color: {theme.DIM}; font-size: 8pt;")
        footer_layout.addWidget(self.footer_interface)
        footer_layout.addWidget(self.footer_network)
        side_layout.addWidget(footer)
        root_layout.addWidget(sidebar)

        # --- main area ----------------------------------------------------
        main = QWidget()
        main_layout = QVBoxLayout(main)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        root_layout.addWidget(main, 1)

        header = QFrame()
        header.setObjectName("Header")
        header.setFixedHeight(78)
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(22, 12, 22, 12)
        header_layout.setSpacing(12)

        title_box = QWidget()
        title_column = QVBoxLayout(title_box)
        title_column.setContentsMargins(0, 0, 0, 0)
        title_column.setSpacing(1)
        self.page_title = QLabel("Overview")
        self.page_title.setObjectName("PageTitle")
        self.page_subtitle = QLabel("")
        self.page_subtitle.setObjectName("PageSubtitle")
        title_column.addWidget(self.page_title)
        title_column.addWidget(self.page_subtitle)
        header_layout.addWidget(title_box, 1)

        self.header_scan = QPushButton("Scan now")
        self.header_scan.setObjectName("Primary")
        self.header_scan.setCursor(Qt.CursorShape.PointingHandCursor)
        self.header_scan.setMinimumHeight(34)
        header_layout.addWidget(self.header_scan)

        self.header_monitor = QPushButton("Pause")
        self.header_monitor.setObjectName("Ghost")
        self.header_monitor.setCursor(Qt.CursorShape.PointingHandCursor)
        self.header_monitor.setCheckable(True)
        self.header_monitor.setMinimumHeight(34)
        header_layout.addWidget(self.header_monitor)

        self.alert_button = QPushButton("Alerts")
        self.alert_button.setObjectName("Ghost")
        self.alert_button.setFont(theme.ui_font(9.5))
        self.alert_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.alert_button.setMinimumHeight(34)
        self.alert_button.setIcon(glyph_icon(theme.ICON["alerts"], theme.MUTED, 13))
        self._icon_bell = glyph_icon(theme.ICON["alerts"], theme.MUTED, 13)
        self._icon_bell_active = glyph_icon(theme.ICON["alerts"], theme.WARN, 13)
        self._icon_play = glyph_icon(theme.ICON["play"], theme.MUTED, 12)
        self._icon_stop = glyph_icon(theme.ICON["stop"], theme.MUTED, 12)
        header_layout.addWidget(self.alert_button)
        main_layout.addWidget(header)

        self.stack = QStackedWidget()
        main_layout.addWidget(self.stack, 1)

        self.dashboard = DashboardPage(self.controller)
        self.devices = DevicesPage(self.controller)
        self.topology = TopologyPage(self.controller)
        self.alerts = AlertsPage(self.controller)
        self.scanner = ScannerPage(self.controller)
        self.settings = SettingsPage(self.controller)
        self.pages = {
            "dashboard": self.dashboard,
            "devices": self.devices,
            "topology": self.topology,
            "alerts": self.alerts,
            "scanner": self.scanner,
            "settings": self.settings,
        }
        for page in self.pages.values():
            self.stack.addWidget(page)

        status = QStatusBar()
        status.setSizeGripEnabled(False)
        status.setFixedHeight(28)
        self.activity_label = QLabel("Ready")
        self.activity_label.setStyleSheet(f"color: {theme.MUTED}; font-size: 8.4pt;")
        status.addWidget(self.activity_label)
        self.stats_label = QLabel("")
        self.stats_label.setStyleSheet(f"color: {theme.DIM}; font-size: 8.4pt;")
        status.addPermanentWidget(self.stats_label)
        self.setStatusBar(status)

    def _add_nav(self, layout: QVBoxLayout, key: str, text: str) -> None:
        button = NavButton(key, text.replace("&", "&&"))
        button.clicked.connect(lambda _=False, k=key: self.navigate(k))
        self.nav_buttons[key] = button
        layout.addWidget(button)

    # ----------------------------------------------------------------- wiring
    def _connect(self) -> None:
        self.header_scan.clicked.connect(lambda: self.controller.scan(manual=True))
        self.header_monitor.clicked.connect(self._toggle_monitoring)
        self.alert_button.clicked.connect(lambda: self.navigate("alerts"))

        self.dashboard.scanRequested.connect(lambda: self.controller.scan(manual=True))
        self.dashboard.navigate.connect(self.navigate)
        self.devices.toolRequested.connect(self._open_tool)
        self.alerts.deviceSelected.connect(self._open_device)
        self.topology.nodeActivated.connect(self._open_device)
        self.scanner.deviceSelected.connect(self._open_device)

        controller = self.controller
        controller.scan_started.connect(self._on_scan_started)
        controller.scan_finished.connect(self._on_scan_finished)
        controller.scan_progress.connect(self._on_scan_progress)
        controller.activity.connect(self._set_activity)
        controller.monitoring_changed.connect(self._on_monitoring)
        controller.alerts_changed.connect(self._update_alert_badge)
        controller.health_changed.connect(lambda _: self._update_stats())
        controller.probe_batch.connect(lambda _: self._update_stats())
        controller.interface_changed.connect(self._on_interface)
        controller.notify.connect(self._on_notify)
        controller.devices_changed.connect(self._update_stats)

        self._stats_timer = QTimer(self)
        self._stats_timer.setInterval(2000)
        self._stats_timer.timeout.connect(self._update_stats)
        self._stats_timer.start()

        self._update_alert_badge()
        self._update_stats()

    def _install_shortcuts(self) -> None:
        shortcuts = {
            "F5": lambda: self.controller.scan(manual=True),
            "Ctrl+1": lambda: self.navigate("dashboard"),
            "Ctrl+2": lambda: self.navigate("devices"),
            "Ctrl+3": lambda: self.navigate("topology"),
            "Ctrl+4": lambda: self.navigate("alerts"),
            "Ctrl+5": lambda: self.navigate("scanner"),
            "Ctrl+6": lambda: self.navigate("settings"),
            "Ctrl+F": self._focus_search,
            "Ctrl+Q": self.quit,
        }
        for sequence, handler in shortcuts.items():
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.activated.connect(handler)

    def _focus_search(self) -> None:
        self.navigate("devices")
        self.devices.search.setFocus()
        self.devices.search.selectAll()

    # ------------------------------------------------------------ navigation
    def navigate(self, key: str) -> None:
        if key not in self.pages:
            return
        page = self.pages[key]
        self.stack.setCurrentWidget(page)
        title, subtitle = PAGES[key]
        self.page_title.setText(title)
        self.page_subtitle.setText(subtitle)
        for nav_key, button in self.nav_buttons.items():
            button.setChecked(nav_key == key)
            button.set_glyph_color(theme.ACCENT if nav_key == key else theme.MUTED)
        if key == "topology":
            self.topology._refresh_nodes()

    def _open_device(self, device_id: int) -> None:
        self.navigate("devices")
        self.devices.open_device(device_id)

    def _open_tool(self, tool: str, target: str) -> None:
        self.navigate("scanner")
        self.scanner.focus_tool(tool, target)

    # --------------------------------------------------------------- status
    def _set_activity(self, text: str) -> None:
        self.activity_label.setText(text)

    def _update_stats(self) -> None:
        summary = self.controller.summary()
        health = self.controller.health
        parts = [
            f"{summary['online']} online",
            f"{summary['offline']} offline",
        ]
        if health.avg_latency:
            parts.append(f"{health.avg_latency:.0f} ms avg")
        parts.append(f"health {health.score}")
        self.stats_label.setText("   ".join(parts))
        monitoring = self.controller.monitoring
        self.header_monitor.setText("Pause" if monitoring else "Resume")
        self.header_monitor.setIcon(self._icon_stop if monitoring else self._icon_play)
        self.header_monitor.setToolTip(
            "Pause continuous monitoring" if monitoring else "Resume continuous monitoring"
        )

    def _update_alert_badge(self) -> None:
        unread = self.controller.unacknowledged()
        self.alert_button.setText("Alerts" + (f"  ·  {unread}" if unread else ""))
        self.alert_button.setIcon(self._icon_bell_active if unread else self._icon_bell)
        self.alert_button.setObjectName("Ghost" if not unread else "Primary")
        self.alert_button.style().unpolish(self.alert_button)
        self.alert_button.style().polish(self.alert_button)
        button = self.nav_buttons.get("alerts")
        if button:
            button.setText("Alerts && events" + (f"  ·  {unread}" if unread else ""))

    def _on_interface(self, interface) -> None:
        if not interface:
            self.footer_interface.setText("No active adapter")
            self.footer_network.setText("—")
            return
        self.footer_interface.setText(f"{interface.name}")
        self.footer_network.setText(f"{interface.ip}/{interface.prefix}")
        self.footer_interface.setToolTip(
            f"IP {interface.ip}\nGateway {interface.gateway or 'unknown'}\n"
            f"MAC {interface.mac or 'unknown'}"
        )

    def _on_scan_started(self, scope: str) -> None:
        self._scanning = True
        self.header_scan.setEnabled(False)
        self.header_scan.setText("Scanning…")
        self._set_activity(f"Scanning {scope}")

    def _on_scan_progress(self, done: int, total: int, phase: str) -> None:
        self._set_activity(f"{phase} · {done}/{total}")

    def _on_scan_finished(self, _report) -> None:
        self._scanning = False
        self.header_scan.setEnabled(True)
        self.header_scan.setText("Scan now")
        self._update_stats()

    def _on_monitoring(self, monitoring: bool) -> None:
        self.header_monitor.setChecked(not monitoring)
        self._update_stats()
        if self.tray:
            self.tray_action_monitor.setText(
                "Pause monitoring" if monitoring else "Resume monitoring"
            )

    def _toggle_monitoring(self) -> None:
        if self.controller.monitoring:
            self.controller.stop_monitoring()
        else:
            self.controller.start_monitoring()

    # ----------------------------------------------------------------- tray
    def _build_tray(self) -> None:
        self.tray: QSystemTrayIcon | None = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(theme.make_app_icon(), self)
        self.tray.setToolTip(config.APP_NAME)
        menu = QMenu()
        show_action = menu.addAction("Open dashboard")
        show_action.triggered.connect(self._show_window)
        self.tray_action_scan = menu.addAction("Scan now")
        self.tray_action_scan.triggered.connect(lambda: self.controller.scan(manual=True))
        self.tray_action_monitor = menu.addAction("Pause monitoring")
        self.tray_action_monitor.triggered.connect(self._toggle_monitoring)
        menu.addSeparator()
        quit_action = menu.addAction("Quit")
        quit_action.triggered.connect(self.quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()
        self._tray_menu = menu

    def _tray_activated(self, reason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._show_window()

    def _show_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _on_notify(self, title: str, message: str, severity: str) -> None:
        if time.monotonic() < self._notify_ready_at:
            return
        if self.controller.settings.get("notifications", "1") != "1":
            return
        if self.controller.quiet_now():
            return
        if self.tray and self.tray.isVisible():
            icon = (
                QSystemTrayIcon.MessageIcon.Critical
                if severity == "critical"
                else QSystemTrayIcon.MessageIcon.Warning
                if severity == "warning"
                else QSystemTrayIcon.MessageIcon.Information
            )
            self.tray.showMessage(title, message, icon, 7000)
        if self.controller.settings.get("sound", "1") == "1":
            try:
                import winsound

                winsound.PlaySound(
                    "SystemNotification", winsound.SND_ALIAS | winsound.SND_ASYNC
                )
            except Exception:
                QApplication.beep()

    def quit(self) -> None:
        self._settings.setValue("window/geometry", self.saveGeometry())
        if self.tray:
            self.tray.hide()
        self.controller.shutdown()
        QApplication.quit()

    # --------------------------------------------------------------- events
    def closeEvent(self, event) -> None:  # noqa: N802
        if self.tray and self.tray.isVisible():
            event.ignore()
            self.hide()
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                self.tray.showMessage(
                    config.APP_NAME,
                    "Still monitoring in the background. Use the tray menu to quit.",
                    QSystemTrayIcon.MessageIcon.Information,
                    5000,
                )
            return
        self._settings.setValue("window/geometry", self.saveGeometry())
        self.controller.shutdown()
        event.accept()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape and self.stack.currentWidget() is self.topology:
            self.topology.view.fit()
        super().keyPressEvent(event)
