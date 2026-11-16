"""Application controller: owns state, services and the event flow."""

from __future__ import annotations

import csv
import ipaddress
import json
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from PySide6.QtCore import QObject, QTimer, Signal

from config import (
    DEFAULT_SETTINGS,
    OUI_PATH,
    clamp_setting,
)
from core.branches import (
    BranchRouter,
    branch_targets,
    parse_branch_routers,
    serialize_branch_routers,
)
from core.health import HealthSnapshot, evaluate
from database.database import Database
from database.repositories import (
    OFFLINE,
    ONLINE,
    UNKNOWN,
    AlertRepository,
    Device,
    DeviceRepository,
    PingRepository,
    guess_device_type,
)
from network.discovery import ScanReport
from network.icmp import ping
from network.interfaces import (
    MAX_HOSTS_PER_SCAN,
    InterfaceInfo,
    hosts_in_subnet,
    list_interfaces,
    parse_targets,
    primary_interface,
)
from network.names import resolve_name
from network.tools import wake_on_lan
from network.vendor import lookup as vendor_lookup
from services.discovery_service import DiscoveryWorker
from services.monitor_service import (
    MonitorEngine,
    ProbeResult,
    ProbeTarget,
    StatusUpdate,
)
from services.tasks import FunctionWorker

SPARK_LENGTH = 45
HIGH_LATENCY_COOLDOWN = 900
HEALTH_INTERVAL_MS = 5000
LATENCY_STREAK = 3


@dataclass
class RuntimeState:
    device_id: int
    status: str = UNKNOWN
    latency: float | None = None
    average_latency: float = 0.0
    loss: float = 0.0
    last_seen: float | None = None
    spark: deque = field(default_factory=lambda: deque(maxlen=SPARK_LENGTH))
    updated: float = 0.0

    def push(self, latency: float | None, success: bool) -> None:
        self.spark.append(latency if success else None)


@dataclass
class Activity:
    """A short lived message for the status bar."""

    text: str
    timestamp: float = field(default_factory=time.time)


class Controller(QObject):
    devices_changed = Signal()
    probe_batch = Signal(object)          # list[ProbeResult]
    device_status = Signal(object)        # StatusUpdate
    alerts_changed = Signal()
    scan_started = Signal(str)
    scan_progress = Signal(int, int, str)
    scan_finished = Signal(object)        # ScanReport
    health_changed = Signal(object)       # HealthSnapshot
    settings_changed = Signal(dict)
    interface_changed = Signal(object)    # InterfaceInfo | None
    devices_meta_changed = Signal(int)    # device id
    notify = Signal(str, str, str)        # title, message, severity
    activity = Signal(str)
    monitoring_changed = Signal(bool)

    def __init__(self, db: Database, parent=None) -> None:
        super().__init__(parent)
        self.db = db
        self.devices_repo = DeviceRepository(db)
        self.ping_repo = PingRepository(db)
        self.alert_repo = AlertRepository(db)

        self.settings: dict[str, Any] = dict(DEFAULT_SETTINGS)
        self.settings.update(db.get_settings())

        self.devices: dict[int, Device] = {}
        self.runtime: dict[int, RuntimeState] = {}
        self.interface: InterfaceInfo | None = None
        self.health = HealthSnapshot()
        self.alerts: list = []

        self._discovery: DiscoveryWorker | None = None
        self._monitor: MonitorEngine | None = None
        self._scanning = False
        self._first_scan = True
        self._last_alert: dict[tuple[int, str], float] = {}
        self._latency_streak: dict[int, int] = {}
        self._loss_streak: dict[int, int] = {}
        self._last_prune = 0.0
        self._tasks: list[FunctionWorker] = []

        self.scan_timer = QTimer(self)
        self.scan_timer.setSingleShot(False)
        self.scan_timer.timeout.connect(lambda: self.scan(manual=False))

        self.health_timer = QTimer(self)
        self.health_timer.setInterval(HEALTH_INTERVAL_MS)
        self.health_timer.timeout.connect(self.refresh_health)

        self.alert_refresh_timer = QTimer(self)
        self.alert_refresh_timer.setInterval(4000)
        self.alert_refresh_timer.timeout.connect(self._reload_alerts)

        self.activity_timer = QTimer(self)
        self.activity_timer.setInterval(30000)
        self.activity_timer.timeout.connect(self._refresh_slow_metrics)

    # ------------------------------------------------------------------ start
    def start(self) -> None:
        self._select_interface(self.settings.get("last_interface") or None)
        self.reload_devices()
        self._reload_alerts()
        self.prune_history(force=True)
        self.health_timer.start()
        self.alert_refresh_timer.start()
        self.activity_timer.start()
        self._apply_scan_timer()

        self.emit_activity(f"Loaded {len(self.devices)} known devices")
        if self.settings.get("auto_scan") == "1":
            QTimer.singleShot(700, lambda: self.scan(manual=False))
        if self.settings.get("auto_monitor") == "1":
            self.start_monitoring()

    def shutdown(self) -> None:
        self.stop_monitoring()
        if self._discovery and self._discovery.isRunning():
            self._discovery.cancel()
            self._discovery.wait(4000)
        for task in self._tasks:
            task.wait(1500)
        self.scan_timer.stop()
        self.health_timer.stop()
        self.alert_refresh_timer.stop()

    # -------------------------------------------------------------- interface
    def _select_interface(self, preferred: str | None) -> None:
        chosen: InterfaceInfo | None = None
        if preferred:
            for info in list_interfaces():
                if preferred in (info.name, info.ip, info.cidr):
                    chosen = info
                    break
        if chosen is None:
            chosen = primary_interface()
        self.interface = chosen
        self.interface_changed.emit(chosen)

    def set_interface(self, name_or_ip: str) -> None:
        self._select_interface(name_or_ip)
        if self.interface:
            self.settings["last_interface"] = self.interface.name
            self.db.set_setting("last_interface", self.interface.name)
        self.refresh_health()

    def available_interfaces(self) -> list[InterfaceInfo]:
        return list_interfaces()

    @property
    def gateway_ip(self) -> str | None:
        return self.interface.gateway if self.interface else None

    # ------------------------------------------------------- branch routers
    def branch_routers(self) -> list[BranchRouter]:
        """Downstream / guest routers configured in Settings."""
        return parse_branch_routers(self.settings.get("branch_routers", ""))

    def set_branch_routers(self, routers: Iterable[BranchRouter]) -> None:
        self.update_settings({"branch_routers": serialize_branch_routers(routers)})

    # --------------------------------------------------------------- devices
    def reload_devices(self) -> None:
        devices = self.devices_repo.all()
        self.devices = {d.id: d for d in devices}
        for device_id, device in self.devices.items():
            state = self.runtime.setdefault(device_id, RuntimeState(device_id=device_id))
            state.status = device.status
            state.last_seen = device.last_seen
        for device_id in list(self.runtime):
            if device_id not in self.devices:
                del self.runtime[device_id]
        self.devices_changed.emit()
        self.sync_monitor_devices()
        self.refresh_health()

    def device(self, device_id: int) -> Device | None:
        return self.devices.get(device_id)

    def state(self, device_id: int) -> RuntimeState:
        return self.runtime.setdefault(device_id, RuntimeState(device_id=device_id))

    def visible_status(self, device_id: int) -> str:
        state = self.runtime.get(device_id)
        if state and state.status:
            return state.status
        device = self.devices.get(device_id)
        return device.status if device else UNKNOWN

    def update_device(self, device_id: int, **fields: Any) -> None:
        self.devices_repo.update(device_id, **fields)
        device = self.devices_repo.get(device_id)
        if device:
            self.devices[device_id] = device
            self.devices_meta_changed.emit(device_id)
            self.devices_changed.emit()
            self.sync_monitor_devices()
            self.refresh_health()

    def delete_device(self, device_id: int) -> None:
        self.devices_repo.delete(device_id)
        self.devices.pop(device_id, None)
        self.runtime.pop(device_id, None)
        self.devices_changed.emit()
        self.sync_monitor_devices()
        self.refresh_health()
        self.emit_activity("Device removed")

    def delete_offline_devices(self) -> int:
        removed = 0
        for device_id in list(self.devices):
            if self.visible_status(device_id) == OFFLINE:
                self.devices_repo.delete(device_id)
                self.devices.pop(device_id, None)
                self.runtime.pop(device_id, None)
                removed += 1
        if removed:
            self.devices_changed.emit()
            self.sync_monitor_devices()
            self.refresh_health()
        return removed

    def clear_devices(self) -> int:
        """Remove every device and its history so the next scan starts fresh."""
        removed = self.devices_repo.delete_all()
        self.alert_repo.clear()
        self.devices.clear()
        self.runtime.clear()
        self._latency_streak.clear()
        self._loss_streak.clear()
        self._last_alert.clear()
        self._first_scan = True
        self.save_topology_positions({})
        self.sync_monitor_devices()
        self._reload_alerts()
        self.refresh_health()
        self.devices_changed.emit()
        self.emit_activity(f"Cleared {removed} devices — ready for a fresh scan")
        return removed

    def sync_monitor_devices(self) -> None:
        if not self._monitor:
            return
        default_interval = max(1, int(self.settings.get("ping_interval", 2)))
        source_ip = self.interface.ip if self.interface else None
        targets = [
            ProbeTarget(
                device_id=device.id,
                ip=device.ip_address or "",
                interval=int(device.ping_interval or default_interval),
                monitored=bool(device.monitored),
                name=device.display_name,
                source_ip=source_ip,
            )
            for device in self.devices.values()
            if device.ip_address
        ]
        self._monitor.update_devices(targets)
        self._monitor.update_settings(
            {
                "offline_threshold": self.settings.get("offline_threshold", 3),
                "verify_offline_tcp": self.settings.get("verify_offline_tcp", 1),
            }
        )

    # ------------------------------------------------------------ monitoring
    def start_monitoring(self) -> None:
        if self._monitor and self._monitor.isRunning():
            return
        self._monitor = MonitorEngine(self.ping_repo, self._settings_for_engine(), self)
        self._monitor.probes.connect(self._on_probes)
        self._monitor.statuses.connect(self._on_statuses)
        self._monitor.failed.connect(lambda msg: self.emit_activity(f"Monitor: {msg}"))
        self.sync_monitor_devices()
        self._monitor.start()
        self.monitoring_changed.emit(True)
        self.emit_activity("Monitoring started")

    def stop_monitoring(self) -> None:
        if not self._monitor:
            return
        self._monitor.stop()
        self._monitor.wait(5000)
        self._monitor = None
        self.monitoring_changed.emit(False)
        self.emit_activity("Monitoring stopped")

    @property
    def monitoring(self) -> bool:
        return bool(self._monitor and self._monitor.isRunning())

    def _settings_for_engine(self) -> dict[str, Any]:
        return {
            "offline_threshold": self.settings.get("offline_threshold", 3),
            "verify_offline_tcp": self.settings.get("verify_offline_tcp", 1),
        }

    def _on_probes(self, results: list[ProbeResult]) -> None:
        high_latency = int(self.settings.get("high_latency_ms", 120))
        loss_threshold = float(self.settings.get("loss_threshold", 10))
        now = time.time()
        for result in results:
            state = self.state(result.device_id)
            state.latency = result.latency
            state.loss = result.loss
            state.updated = now
            if result.success:
                state.last_seen = result.timestamp
                if result.latency is not None:
                    state.average_latency = (
                        state.average_latency * 0.8 + result.latency * 0.2
                        if state.average_latency
                        else result.latency
                    )
            state.push(result.latency, result.success)

            if result.mac:
                device = self.devices.get(result.device_id)
                if device and not device.mac_address:
                    self.devices_repo.update(result.device_id, mac_address=result.mac)
                    device.mac_address = result.mac

            if result.success and result.latency is not None:
                streak = self._latency_streak.get(result.device_id, 0) + 1
                self._latency_streak[result.device_id] = streak
                if streak == LATENCY_STREAK and result.latency > high_latency:
                    self._raise_alert(
                        result.device_id,
                        "high_latency",
                        "warning",
                        f"Latency above {high_latency} ms ({result.latency:.0f} ms)",
                        cooldown=HIGH_LATENCY_COOLDOWN,
                    )
            else:
                self._latency_streak[result.device_id] = 0

            if result.success:
                streak = self._loss_streak.get(result.device_id, 0) + 1
                self._loss_streak[result.device_id] = streak
                if streak == LATENCY_STREAK and result.loss > loss_threshold:
                    self._raise_alert(
                        result.device_id,
                        "packet_loss",
                        "warning",
                        f"Packet loss at {result.loss:.0f}% over the last probes",
                        cooldown=HIGH_LATENCY_COOLDOWN,
                    )
            else:
                self._loss_streak[result.device_id] = 0

        self.probe_batch.emit(results)

    def _on_statuses(self, updates: list[StatusUpdate]) -> None:
        for update in updates:
            device = self.devices.get(update.device_id)
            if not device:
                continue
            previous = update.previous
            self.devices_repo.mark_status(
                update.device_id, update.status, update.timestamp, saw_traffic=update.status == ONLINE
            )
            state = self.state(update.device_id)
            state.status = update.status
            if update.status == ONLINE:
                state.last_seen = update.timestamp
                if update.latency is not None:
                    state.latency = update.latency

            if update.status == OFFLINE:
                severity = "critical" if self._is_critical_device(device) else "warning"
                self.add_alert(
                    update.device_id,
                    "offline",
                    severity,
                    f"{device.display_name} stopped responding"
                    + (f" ({device.ip_address})" if device.ip_address else "")
                    + (f" — {update.note}" if update.note else ""),
                )
            elif update.status == ONLINE and previous == OFFLINE:
                if self.settings.get("notify_reconnect", "1") == "1":
                    self.add_alert(
                        update.device_id,
                        "online",
                        "info",
                        f"{device.display_name} reconnected"
                        + (f" ({device.ip_address})" if device.ip_address else ""),
                    )
            self.device_status.emit(update)

        self.refresh_health()

    def refresh_health(self) -> None:
        self.health = evaluate(
            self.devices.values(),
            self.runtime,
            self.gateway_ip,
            int(self.settings.get("high_latency_ms", 120)),
            float(self.settings.get("loss_threshold", 10)),
        )
        self.health_changed.emit(self.health)

    def _refresh_slow_metrics(self) -> None:
        self.prune_history()
        self.refresh_health()

    def _is_critical_device(self, device: Device) -> bool:
        if device.ip_address and device.ip_address == self.gateway_ip:
            return True
        if device.favorite:
            return True
        return (device.device_type or "") in ("Network gear", "NAS")

    # ------------------------------------------------------------------ scan
    @property
    def scanning(self) -> bool:
        return self._scanning

    def scan(self, targets: list[str] | None = None, manual: bool = True) -> None:
        if self._scanning:
            if manual:
                self.emit_activity("A scan is already running")
            return
        target_list = targets or self.default_targets()
        if not target_list:
            self.emit_activity("No interface detected — set a subnet manually in Settings")
            return
        self._scanning = True
        self._first_scan = not self.devices
        scope = (
            f"{len(target_list)} addresses · {self.interface.cidr}"
            if self.interface
            else f"{len(target_list)} addresses"
        )
        self.scan_started.emit(scope)
        self._discovery = DiscoveryWorker(target_list, self.interface, True, self)
        self._discovery.progress.connect(self.scan_progress.emit)
        self._discovery.completed.connect(self._on_scan_finished)
        self._discovery.start()

    def default_targets(self) -> list[str]:
        targets: list[str] = []
        if self.interface:
            try:
                targets.extend(hosts_in_subnet(self.interface.network))
            except Exception:
                pass
        extras = str(self.settings.get("extra_subnets", "") or "").strip()
        if extras:
            targets.extend(parse_targets(extras))
        interface_network = self.interface.network if self.interface else None
        for router in self.branch_routers():
            network = router.network
            if network is None:
                continue
            if interface_network is not None:
                try:
                    if network.subnet_of(interface_network):
                        continue  # already covered by the main-LAN sweep
                except TypeError:
                    pass
            room = MAX_HOSTS_PER_SCAN - len(targets)
            if room <= 0:
                break
            targets.extend(branch_targets([router], limit=room))
        if not targets:
            # Fall back to the last known device subnet.
            for device in self.devices.values():
                if device.ip_address:
                    try:
                        network = ipaddress.IPv4Network(
                            device.ip_address + "/24", strict=False
                        )
                    except ValueError:
                        continue
                    targets.extend(str(ip) for ip in network.hosts())
                    break
        return list(dict.fromkeys(targets))

    def cancel_scan(self) -> None:
        if self._discovery:
            self._discovery.cancel()
            self.emit_activity("Scan cancelled")

    def _on_scan_finished(self, report: ScanReport) -> None:
        self._scanning = False
        if report.error:
            self.emit_activity(f"Scan failed: {report.error}")
            self.scan_finished.emit(report)
            return

        new_devices: list[Device] = []
        for found in report.devices:
            device, is_new = self.devices_repo.upsert(found)
            self.devices[device.id] = device
            state = self.state(device.id)
            state.last_seen = device.last_seen
            alive = found.source in ("arp", "icmp")
            if found.latency is not None:
                state.latency = found.latency
                state.push(found.latency, True)
            if alive and state.status in (UNKNOWN, OFFLINE):
                state.status = ONLINE
                if not device.status == ONLINE:
                    self.devices_repo.mark_status(device.id, ONLINE, time.time())
                    device.status = ONLINE
            if is_new:
                new_devices.append(device)

        self.devices_changed.emit()
        self.sync_monitor_devices()
        self.refresh_health()

        if new_devices and not self._first_scan:
            for device in new_devices:
                if self.settings.get("notify_new_device", "1") == "1":
                    self.add_alert(
                        device.id,
                        "new_device",
                        "info",
                        f"New device appeared: {device.display_name}"
                        + (f" · {device.manufacturer}" if device.manufacturer else ""),
                    )
            if self.settings.get("notify_new_device", "1") == "1":
                names = ", ".join(d.display_name for d in new_devices[:3])
                extra = "" if len(new_devices) <= 3 else f" (+{len(new_devices) - 3} more)"
                self.notify.emit(
                    "New device discovered", f"{names}{extra}", "info"
                )

        summary = (
            f"Scan complete · {report.found} devices in {report.duration:.1f}s"
            f" · {len(new_devices)} new"
        )
        if report.cancelled:
            summary = f"Scan cancelled · {report.found} devices seen"
        self.emit_activity(summary)
        self.scan_finished.emit(report)

    # ---------------------------------------------------------------- alerts
    def _reload_alerts(self) -> None:
        self.alerts = self.alert_repo.recent(400)
        self.alerts_changed.emit()

    def add_alert(self, device_id: int | None, event_type: str, severity: str, message: str):
        alert = self.alert_repo.add(device_id, event_type, severity, message)
        self.alerts.insert(0, alert)
        del self.alerts[400:]
        self.alerts_changed.emit()
        return alert

    def _raise_alert(
        self,
        device_id: int,
        event_type: str,
        severity: str,
        message: str,
        cooldown: float = 600,
    ) -> None:
        now = time.time()
        key = (device_id, event_type)
        if now - self._last_alert.get(key, 0) < cooldown:
            return
        self._last_alert[key] = now
        device = self.devices.get(device_id)
        prefix = device.display_name if device else "Device"
        alert = self.add_alert(device_id, event_type, severity, f"{prefix}: {message}")
        if self.settings.get("notify_latency", "0") == "1":
            self.notify.emit("Network quality", alert.message, severity)

    def acknowledge_alert(self, alert_id: int) -> None:
        self.alert_repo.acknowledge(alert_id)
        self._reload_alerts()

    def acknowledge_all_alerts(self) -> None:
        self.alert_repo.acknowledge_all()
        self._reload_alerts()

    def clear_alerts(self) -> None:
        self.alert_repo.clear()
        self._reload_alerts()

    def unacknowledged(self) -> int:
        return sum(1 for a in self.alerts if not a.acknowledged)

    # --------------------------------------------------------------- actions
    def ping_once(self, device_id: int) -> None:
        device = self.devices.get(device_id)
        if not device or not device.ip_address:
            return
        ip = device.ip_address

        def report(rtt: float | None) -> None:
            if rtt is not None:
                state = self.state(device_id)
                state.latency = rtt
                state.push(rtt, True)
                self.probe_batch.emit(
                    [ProbeResult(device_id, ip, True, rtt, state.loss, time.time())]
                )
                self.emit_activity(f"{device.display_name} replied in {rtt:.0f} ms")
            else:
                self.emit_activity(f"{device.display_name} did not respond")

        worker = FunctionWorker(ping, ip)
        worker.done.connect(report)
        worker.finished.connect(lambda: self._cleanup_task(worker))
        self._tasks.append(worker)
        worker.start()

    def _cleanup_task(self, worker: FunctionWorker) -> None:
        if worker in self._tasks:
            self._tasks.remove(worker)

    def wake_device(self, device_id: int) -> None:
        device = self.devices.get(device_id)
        if not device or not device.mac_address:
            self.emit_activity("Wake-on-LAN needs a MAC address")
            return
        broadcast = self.interface.broadcast if self.interface else "255.255.255.255"
        ok = wake_on_lan(device.mac_address, broadcast)
        self.emit_activity(
            f"Magic packet sent to {device.display_name}" if ok else "Could not send magic packet"
        )

    def refresh_hostname(self, device_id: int) -> None:
        device = self.devices.get(device_id)
        if not device or not device.ip_address:
            return

        def apply(name: str | None) -> None:
            if name:
                fields: dict[str, Any] = {"hostname": name}
                if (device.device_type or "Unknown") == "Unknown":
                    fields["device_type"] = guess_device_type(device.manufacturer, name)
                self.update_device(device_id, **fields)
                self.emit_activity(f"Resolved {device.ip_address} to {name}")
            else:
                self.emit_activity(f"No device name found for {device.ip_address}")

        hint = f"{device.manufacturer or ''} {device.device_type or ''}"
        worker = FunctionWorker(resolve_name, device.ip_address, hint, use_cache=False)
        worker.done.connect(apply)
        worker.finished.connect(lambda: self._cleanup_task(worker))
        self._tasks.append(worker)
        worker.start()

    def refresh_vendor(self, device_id: int) -> None:
        device = self.devices.get(device_id)
        if not device:
            return
        vendor = vendor_lookup(device.mac_address)
        self.update_device(device_id, manufacturer=vendor, device_type=guess_device_type(
            vendor, device.hostname
        ))
        self.emit_activity(f"Manufacturer: {vendor}")

    def estimate_device_type(self, device_id: int) -> None:
        device = self.devices.get(device_id)
        if not device:
            return
        kind = guess_device_type(device.manufacturer, device.hostname)
        self.update_device(device_id, device_type=kind)

    # -------------------------------------------------------------- settings
    def _apply_scan_timer(self) -> None:
        self.scan_timer.stop()
        if self.settings.get("auto_scan") == "1":
            interval = max(10, int(self.settings.get("scan_interval", 60)))
            self.scan_timer.start(interval * 1000)

    def update_settings(self, values: dict[str, Any]) -> None:
        changed: dict[str, Any] = {}
        for key, value in values.items():
            value = clamp_setting(key, str(value))
            if self.settings.get(key) != value:
                changed[key] = value
                self.settings[key] = value
                self.db.set_setting(key, value)
        if not changed:
            return
        if "ping_interval" in changed or "offline_threshold" in changed:
            self.sync_monitor_devices()
        if any(k in changed for k in ("auto_scan", "scan_interval")):
            self._apply_scan_timer()
        if "branch_routers" in changed:
            count = len(self.branch_routers())
            self.emit_activity(
                f"Downstream routers updated ({count}) — their subnets are scanned next"
            )
        if self._monitor:
            self._monitor.update_settings(self._settings_for_engine())
        self.settings_changed.emit(dict(self.settings))
        self.refresh_health()

    def reset_settings(self) -> None:
        self.settings.update(DEFAULT_SETTINGS)
        for key, value in DEFAULT_SETTINGS.items():
            self.db.set_setting(key, value)
        self.settings_changed.emit(dict(self.settings))
        self._apply_scan_timer()
        self.refresh_health()

    def quiet_now(self) -> bool:
        if self.settings.get("quiet_hours", "0") != "1":
            return False
        try:
            start = datetime.strptime(self.settings.get("quiet_start", "23:00"), "%H:%M").time()
            end = datetime.strptime(self.settings.get("quiet_end", "07:00"), "%H:%M").time()
        except ValueError:
            return False
        now = datetime.now().time()
        if start <= end:
            return start <= now <= end
        return now >= start or now <= end

    # ------------------------------------------------------------ import/export
    def export_json(self, path: str | Path) -> int:
        payload = {
            "app": "Network Command Center",
            "version": 1,
            "exported": datetime.now().isoformat(timespec="seconds"),
            "settings": self.settings,
            "devices": self.devices_repo.export_rows(),
        }
        Path(path).write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return len(payload["devices"])

    def export_csv(self, path: str | Path) -> int:
        rows = self.devices_repo.export_rows()
        columns = [
            "ip_address", "mac_address", "hostname", "manufacturer", "device_type",
            "label", "description", "group_name", "tags", "favorite", "monitored",
            "status", "first_seen", "last_seen",
        ]
        with Path(path).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()
            for row in rows:
                for key in ("first_seen", "last_seen"):
                    if isinstance(row.get(key), (int, float)):
                        row[key] = datetime.fromtimestamp(row[key]).isoformat(timespec="seconds")
                writer.writerow(row)
        return len(rows)

    def import_devices(self, path: str | Path) -> tuple[int, int]:
        path = Path(path)
        added = updated = 0
        if path.suffix.lower() == ".json":
            data = json.loads(path.read_text(encoding="utf-8"))
            rows = data.get("devices", []) if isinstance(data, dict) else data
            if isinstance(data, dict) and data.get("settings"):
                pass  # settings are intentionally not imported
        else:
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
        for row in rows:
            if not isinstance(row, dict):
                continue
            if self.devices_repo.import_row(row):
                added += 1
            else:
                updated += 1
        self.reload_devices()
        self.emit_activity(f"Imported {added} new devices ({updated} merged)")
        return added, updated

    def prune_history(self, force: bool = False) -> None:
        now = time.time()
        if not force and now - self._last_prune < 86400:
            return
        self._last_prune = now
        days = int(self.settings.get("retention_days", 30))
        removed = self.ping_repo.prune(days)
        if removed:
            self.emit_activity(f"Pruned {removed} old measurements")

    def clear_history(self) -> None:
        self.db.execute("DELETE FROM ping_history")
        for state in self.runtime.values():
            state.spark.clear()
        self.emit_activity("Monitoring history cleared")

    # --------------------------------------------------------------- topology
    def topology_positions(self) -> dict[str, tuple[float, float]]:
        try:
            raw = json.loads(self.settings.get("topology_positions", "{}") or "{}")
        except (ValueError, TypeError):
            return {}
        return {
            str(key): (float(value[0]), float(value[1]))
            for key, value in raw.items()
            if isinstance(value, (list, tuple)) and len(value) == 2
        }

    def save_topology_positions(self, positions: dict[str, tuple[float, float]]) -> None:
        payload = {k: [round(v[0], 1), round(v[1], 1)] for k, v in positions.items()}
        self.settings["topology_positions"] = json.dumps(payload)
        self.db.set_setting("topology_positions", json.dumps(payload))

    # ---------------------------------------------------------------- helpers
    def emit_activity(self, text: str) -> None:
        self.activity.emit(text)

    def summary(self) -> dict[str, int]:
        total = len(self.devices)
        online = sum(1 for d in self.devices if self.visible_status(d) == ONLINE)
        offline = sum(1 for d in self.devices if self.visible_status(d) == OFFLINE)
        return {
            "total": total,
            "online": online,
            "offline": offline,
            "unknown": total - online - offline,
            "unack": self.unacknowledged(),
        }

    def oui_ready(self) -> bool:
        return Path(OUI_PATH).exists()

    def device_types(self) -> list[str]:
        types = {d.device_type for d in self.devices.values() if d.device_type}
        return sorted(types)

    def groups(self) -> list[str]:
        groups = {d.group_name for d in self.devices.values() if d.group_name}
        return sorted(groups)
