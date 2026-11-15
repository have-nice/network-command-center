"""LAN sweep: ARP first (works without admin), ICMP and DNS enrichment after."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Callable, Iterable

from config import DISCOVERY_WORKERS, PING_TIMEOUT_MS

from .arp import arp_cache, mac_for_ip, normalize_mac
from .icmp import ping
from .interfaces import InterfaceInfo
from .names import resolve_name
from .vendor import lookup

ProgressCallback = Callable[[int, int, str], None]


@dataclass
class ScanReport:
    devices: list["DiscoveredDevice"] = field(default_factory=list)
    total_targets: int = 0
    duration: float = 0.0
    method: str = "ARP"
    cancelled: bool = False
    error: str = ""
    arp_hits: int = 0
    icmp_hits: int = 0

    @property
    def found(self) -> int:
        return len(self.devices)


# Imported lazily to avoid a circular import at module load time.
from database.repositories import DiscoveredDevice, guess_device_type  # noqa: E402  (intentional)


def _resolve(ip: str, hint: str = "") -> str | None:
    return resolve_name(ip, hint)


def sweep(
    targets: Iterable[str],
    interface: InterfaceInfo | None = None,
    progress: ProgressCallback | None = None,
    cancel=None,
    resolve_names: bool = True,
    ping_timeout: int = PING_TIMEOUT_MS,
) -> ScanReport:
    """Scan *targets* and return everything that answered.

    ARP is the primary signal (a host answers ARP even when its firewall
    blocks ICMP). ICMP adds latency data, and reverse DNS adds hostnames.
    """
    started = time.perf_counter()
    target_list = list(dict.fromkeys(targets))
    report = ScanReport(total_targets=len(target_list))
    if not target_list:
        report.duration = time.perf_counter() - started
        report.error = "No targets to scan"
        return report

    src_ip = interface.ip if interface else None
    cached = arp_cache()
    macs: dict[str, str] = {}
    active: set[str] = set()
    total = len(target_list)
    done = 0

    def cancelled() -> bool:
        return bool(cancel and cancel.is_set())

    try:
        with ThreadPoolExecutor(max_workers=DISCOVERY_WORKERS) as pool:
            futures = {pool.submit(mac_for_ip, ip, src_ip): ip for ip in target_list}
            for future in as_completed(futures):
                ip = futures[future]
                try:
                    mac = normalize_mac(future.result())
                except Exception:
                    mac = None
                if mac:
                    macs[ip] = mac
                    active.add(ip)
                done += 1
                if cancelled():
                    report.cancelled = True
                    for pending in futures:
                        pending.cancel()
                    break
                if progress and (done % 16 == 0 or done == total):
                    progress(done, total, "Resolving MAC addresses")
    except Exception as exc:  # pragma: no cover - defensive
        report.error = str(exc)
        report.duration = time.perf_counter() - started
        return report

    # Passive cache hits for hosts that did not answer this round.
    for ip, mac in cached.items():
        if ip in target_list and ip not in macs:
            macs[ip] = mac

    report.arp_hits = len(macs)
    if cancelled():
        report.cancelled = True
        report.duration = time.perf_counter() - started
        return report

    if progress:
        progress(total, total, "Probing reachability")

    latencies: dict[str, float | None] = {}
    candidates = list(macs.keys())
    if candidates:
        with ThreadPoolExecutor(max_workers=min(48, len(candidates))) as pool:
            futures = {pool.submit(ping, ip, ping_timeout): ip for ip in candidates}
            for future in as_completed(futures):
                ip = futures[future]
                try:
                    latencies[ip] = future.result()
                except Exception:
                    latencies[ip] = None

    # Hosts that answer ICMP but not ARP (routed subnets, ICMP proxies).
    icmp_only: list[str] = []
    if not cancelled() and len(target_list) <= 512:
        unanswered = [ip for ip in target_list if ip not in macs]
        if unanswered:
            if progress:
                progress(total, total, "ICMP sweep")
            with ThreadPoolExecutor(max_workers=min(48, len(unanswered))) as pool:
                futures = {pool.submit(ping, ip, ping_timeout): ip for ip in unanswered}
                for future in as_completed(futures):
                    ip = futures[future]
                    try:
                        rtt = future.result()
                    except Exception:
                        rtt = None
                    if rtt is not None:
                        icmp_only.append(ip)
                        latencies[ip] = rtt

    responded = list(macs.keys()) + icmp_only
    report.icmp_hits = len(icmp_only)

    names: dict[str, str | None] = {}
    vendors = {
        ip: (lookup(macs[ip]) if macs.get(ip) else "Unknown") for ip in responded
    }
    if resolve_names and responded and not cancelled():
        if progress:
            progress(total, total, "Resolving device names")
        with ThreadPoolExecutor(max_workers=min(24, len(responded))) as pool:
            futures = {
                pool.submit(
                    _resolve,
                    ip,
                    f"{vendors.get(ip, '')} {guess_device_type(vendors.get(ip), None)}",
                ): ip
                for ip in responded
            }
            for future in as_completed(futures):
                ip = futures[future]
                try:
                    names[ip] = future.result()
                except Exception:
                    names[ip] = None

    for ip in responded:
        mac = macs.get(ip)
        if ip in active:
            source = "icmp" if latencies.get(ip) is not None else "arp"
        elif ip in icmp_only:
            source = "icmp"
        else:
            source = "cache"
        report.devices.append(
            DiscoveredDevice(
                ip=ip,
                mac=mac,
                vendor=vendors.get(ip, "Unknown"),
                hostname=names.get(ip),
                latency=latencies.get(ip),
                responded=True,
                interface=interface.name if interface else "",
                source=source,
            )
        )

    report.devices.sort(key=lambda d: tuple(int(p) for p in d.ip.split(".")))
    report.method = "ARP + ICMP" if macs else "ICMP"
    report.duration = time.perf_counter() - started
    return report
