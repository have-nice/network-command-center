"""Local network interface discovery and subnet maths."""

from __future__ import annotations

import ipaddress
import re
import socket
import subprocess
from dataclasses import dataclass

import psutil

MAX_HOSTS_PER_SCAN = 4096


@dataclass
class InterfaceInfo:
    name: str
    ip: str
    netmask: str
    prefix: int
    mac: str | None = None
    gateway: str | None = None
    is_up: bool = True

    @property
    def network(self) -> ipaddress.IPv4Network:
        return ipaddress.IPv4Network(f"{self.ip}/{self.prefix}", strict=False)

    @property
    def cidr(self) -> str:
        return str(self.network)

    @property
    def broadcast(self) -> str:
        return str(self.network.broadcast_address)

    @property
    def host_count(self) -> int:
        return max(0, self.network.num_addresses - 2)

    def describe(self) -> str:
        return f"{self.ip}/{self.prefix} on {self.name}"


def _prefix_from_mask(mask: str) -> int:
    try:
        return ipaddress.IPv4Network(f"0.0.0.0/{mask}").prefixlen
    except ValueError:
        return 24


def _gateway_map() -> dict[str, str]:
    """Map local interface IP -> default gateway using the IPv4 routing table."""
    gateways: dict[str, str] = {}
    try:
        output = subprocess.run(
            ["route", "print", "-4"],
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except Exception:
        return gateways
    for line in output.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0] == "0.0.0.0" and parts[1] == "0.0.0.0":
            gateway, local_ip = parts[2], parts[3]
            if re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", gateway) and gateway != "0.0.0.0":
                gateways.setdefault(local_ip, gateway)
    return gateways


def list_interfaces(include_down: bool = False) -> list[InterfaceInfo]:
    gateways = _gateway_map()
    stats = psutil.net_if_stats()
    found: list[InterfaceInfo] = []
    for name, addresses in psutil.net_if_addrs().items():
        is_up = stats[name].isup if name in stats else True
        if not is_up and not include_down:
            continue
        for addr in addresses:
            if addr.family != socket.AF_INET:
                continue
            ip = addr.address
            if ip.startswith("127.") or ip.startswith("169.254."):
                continue
            info = InterfaceInfo(
                name=name,
                ip=ip,
                netmask=addr.netmask or "255.255.255.0",
                prefix=_prefix_from_mask(addr.netmask or "255.255.255.0"),
                gateway=gateways.get(ip),
                is_up=is_up,
            )
            found.append(info)
    # Attach MAC addresses from the AF_LINK style entries psutil exposes on Windows.
    for info in found:
        for addr in psutil.net_if_addrs().get(info.name, []):
            if addr.family == psutil.AF_LINK and addr.address and len(addr.address) >= 17:
                info.mac = addr.address.upper().replace("-", ":")
                break
    found.sort(key=lambda i: (i.gateway is None, not i.is_up, i.prefix))
    return found


def primary_interface(preferred_ip: str | None = None) -> InterfaceInfo | None:
    interfaces = list_interfaces()
    if not interfaces:
        return None
    if preferred_ip:
        for info in interfaces:
            if info.ip == preferred_ip:
                return info
    for info in interfaces:
        if info.gateway:
            return info
    return interfaces[0]


def hosts_in_subnet(network: ipaddress.IPv4Network) -> list[str]:
    if network.num_addresses > MAX_HOSTS_PER_SCAN:
        return [str(ip) for ip in list(network.hosts())[:MAX_HOSTS_PER_SCAN]]
    return [str(ip) for ip in network.hosts()]


_RANGE = re.compile(r"^(\d{1,3}(?:\.\d{1,3}){3})\s*-\s*(?:(\d{1,3}(?:\.\d{1,3}){3}))?(\d{1,3})?$")


def parse_targets(text: str) -> list[str]:
    """Parse user supplied targets: CIDR, ranges, or single addresses."""
    targets: list[str] = []
    for chunk in re.split(r"[,\s;]+", text.strip()):
        if not chunk:
            continue
        if "/" in chunk:
            try:
                network = ipaddress.IPv4Network(chunk, strict=False)
            except ValueError:
                continue
            targets.extend(hosts_in_subnet(network))
            continue
        match = _RANGE.match(chunk)
        if match:
            start_ip, end_ip, short_end = match.groups()
            try:
                start = ipaddress.IPv4Address(start_ip)
                if end_ip:
                    end = ipaddress.IPv4Address(end_ip)
                else:
                    base = start_ip.rsplit(".", 1)[0]
                    end = ipaddress.IPv4Address(f"{base}.{short_end or start_ip.rsplit('.', 1)[1]}")
            except ValueError:
                continue
            if int(end) < int(start):
                start, end = end, start
            count = int(end) - int(start) + 1
            if count > MAX_HOSTS_PER_SCAN:
                count = MAX_HOSTS_PER_SCAN
            targets.extend(str(ipaddress.IPv4Address(int(start) + i)) for i in range(count))
            continue
        try:
            targets.append(str(ipaddress.IPv4Address(chunk)))
        except ValueError:
            continue
    seen: set[str] = set()
    unique = []
    for ip in targets:
        if ip not in seen:
            seen.add(ip)
            unique.append(ip)
    return unique
