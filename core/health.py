"""Network Health Engine.

Turns raw device states into a plain-language assessment of the network:
one printer down is a minor incident, ten devices down at once is probably a
switch or router failure.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping

from database.repositories import Device, OFFLINE, ONLINE, UNKNOWN

CRITICAL = "critical"
WARNING = "warning"
INFO = "info"

LEVEL_HEALTHY = "healthy"
LEVEL_DEGRADED = "degraded"
LEVEL_CRITICAL = "critical"


@dataclass
class Finding:
    severity: str
    title: str
    detail: str


@dataclass
class HealthSnapshot:
    score: int = 100
    level: str = LEVEL_HEALTHY
    headline: str = "Network is healthy"
    findings: list[Finding] = field(default_factory=list)
    total: int = 0
    online: int = 0
    offline: int = 0
    unknown: int = 0
    avg_latency: float = 0.0
    avg_loss: float = 0.0
    gateway_ip: str | None = None
    gateway_online: bool | None = None

    @property
    def worst_severity(self) -> str:
        if any(f.severity == CRITICAL for f in self.findings):
            return CRITICAL
        if any(f.severity == WARNING for f in self.findings):
            return WARNING
        return INFO


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" + ("" if count == 1 else "s")


def evaluate(
    devices: Iterable[Device],
    runtime: Mapping[int, object],
    gateway_ip: str | None,
    high_latency_ms: int,
    loss_threshold: float,
) -> HealthSnapshot:
    devices = list(devices)
    monitored = [d for d in devices if d.monitored]
    snapshot = HealthSnapshot(gateway_ip=gateway_ip)
    snapshot.total = len(devices)

    if not monitored:
        snapshot.score = 0
        snapshot.level = LEVEL_DEGRADED
        snapshot.headline = "No devices are being monitored"
        snapshot.findings.append(
            Finding(INFO, "Run a network scan", "Scan the LAN, then enable monitoring.")
        )
        return snapshot

    latencies: list[float] = []
    losses: list[float] = []
    offline_devices: list[Device] = []
    gateway_device: Device | None = None

    for device in monitored:
        state = runtime.get(device.id)
        status = getattr(state, "status", None) or device.status
        latency = getattr(state, "latency", None)
        loss = getattr(state, "loss", 0.0)
        if device.ip_address and device.ip_address == gateway_ip:
            gateway_device = device
            snapshot.gateway_online = status == ONLINE
        if status == ONLINE:
            snapshot.online += 1
            if latency is not None:
                latencies.append(float(latency))
            losses.append(float(loss or 0.0))
        elif status == OFFLINE:
            snapshot.offline += 1
            offline_devices.append(device)
        else:
            snapshot.unknown += 1

    snapshot.avg_latency = sum(latencies) / len(latencies) if latencies else 0.0
    snapshot.avg_loss = sum(losses) / len(losses) if losses else 0.0

    known = snapshot.online + snapshot.offline
    offline_ratio = (snapshot.offline / known) if known else 0.0
    score = 100.0

    # -- gateway ----------------------------------------------------------
    if gateway_device is not None and snapshot.gateway_online is False:
        snapshot.findings.append(
            Finding(
                CRITICAL,
                "Default gateway is unreachable",
                f"{gateway_ip} is not responding. LAN traffic and internet access may be down.",
            )
        )
        score -= 45
    elif gateway_device is None and gateway_ip:
        snapshot.findings.append(
            Finding(
                INFO,
                "Gateway not mapped yet",
                f"Discover {gateway_ip} to monitor the router itself.",
            )
        )

    # -- widespread outage ------------------------------------------------
    threshold_outage = max(3, int(0.3 * max(known, 1)))
    if snapshot.offline >= threshold_outage and snapshot.offline > 1:
        snapshot.findings.append(
            Finding(
                CRITICAL,
                f"Widespread outage: {_plural(snapshot.offline, 'device')} offline",
                "Several devices dropped at the same time. Check the switch, access point "
                "or router before chasing individual devices.",
            )
        )
        score -= min(35, 10 + snapshot.offline * 2)
    elif snapshot.offline:
        for device in offline_devices[:6]:
            critical_device = bool(device.favorite) or (device.device_type or "") in (
                "Network gear",
                "NAS",
            )
            snapshot.findings.append(
                Finding(
                    WARNING if critical_device else INFO,
                    f"{device.display_name} is offline",
                    f"{device.ip_address or 'no address'} has not answered recent probes.",
                )
            )
        score -= min(20, snapshot.offline * 5)

    # -- latency ----------------------------------------------------------
    if latencies:
        if snapshot.avg_latency > high_latency_ms * 1.6:
            snapshot.findings.append(
                Finding(
                    WARNING,
                    "Latency is well above normal",
                    f"Average response time is {snapshot.avg_latency:.0f} ms across "
                    f"{_plural(len(latencies), 'device')}. Possible congestion or an "
                    "upstream problem.",
                )
            )
            score -= 12
        elif snapshot.avg_latency > high_latency_ms:
            snapshot.findings.append(
                Finding(
                    WARNING,
                    "Elevated latency",
                    f"Average response time is {snapshot.avg_latency:.0f} ms "
                    f"(threshold {high_latency_ms} ms).",
                )
            )
            score -= 6

    # -- packet loss ------------------------------------------------------
    if snapshot.avg_loss > loss_threshold:
        snapshot.findings.append(
            Finding(
                WARNING,
                "Packet loss detected",
                f"Average packet loss is {snapshot.avg_loss:.0f}% across online devices.",
            )
        )
        score -= 8

    if offline_ratio and not snapshot.findings:
        snapshot.findings.append(
            Finding(INFO, "Devices are offline", f"{snapshot.offline} device(s) unavailable.")
        )

    snapshot.score = int(max(0, min(100, round(score))))
    if snapshot.score >= 85:
        snapshot.level = LEVEL_HEALTHY
        snapshot.headline = "Network is healthy"
    elif snapshot.score >= 55:
        snapshot.level = LEVEL_DEGRADED
        snapshot.headline = "Network is degraded"
    else:
        snapshot.level = LEVEL_CRITICAL
        snapshot.headline = "Network incident in progress"

    if snapshot.findings:
        order = {CRITICAL: 0, WARNING: 1, INFO: 2}
        snapshot.findings.sort(key=lambda f: order.get(f.severity, 3))
    return snapshot
