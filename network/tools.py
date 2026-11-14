"""Actionable network utilities: Wake-on-LAN, traceroute and port checks."""

from __future__ import annotations

import re
import socket
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from .icmp import tcp_probe


@dataclass
class Hop:
    ttl: int
    ip: str
    rtt: float | None = None
    hostname: str = ""


@dataclass
class PortResult:
    port: int
    open: bool
    latency: float | None = None
    service: str = ""


SERVICE_NAMES = {
    21: "FTP", 22: "SSH", 23: "Telnet", 53: "DNS", 80: "HTTP", 110: "POP3",
    135: "RPC", 139: "NetBIOS", 143: "IMAP", 161: "SNMP", 389: "LDAP",
    443: "HTTPS", 445: "SMB", 515: "LPD", 631: "IPP", 993: "IMAPS",
    995: "POP3S", 1433: "MSSQL", 1900: "SSDP", 3306: "MySQL", 3389: "RDP",
    5000: "UPnP", 5432: "PostgreSQL", 5900: "VNC", 7547: "TR-069",
    8080: "HTTP alt", 8443: "HTTPS alt", 9100: "Printer", 62078: "iPhone sync",
}


def wake_on_lan(mac: str, broadcast: str = "255.255.255.255", port: int = 9) -> bool:
    digits = re.sub(r"[^0-9A-Fa-f]", "", mac or "")
    if len(digits) != 12:
        return False
    payload = b"\xff" * 6 + bytes.fromhex(digits) * 16
    sent = False
    for target in {broadcast, "255.255.255.255", "127.0.0.1"}:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                sock.sendto(payload, (target, port))
                sock.sendto(payload, (target, 7))
                sent = True
        except OSError:
            continue
    return sent


_HOP_LINE = re.compile(r"^\s*(\d{1,2})\s+(.*)$")
_IP = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b")
_RTT = re.compile(r"<?(\d+)\s*ms")


def traceroute(host: str, max_hops: int = 18, timeout_ms: int = 600) -> list[Hop]:
    """Trace the route to *host* using the Windows tracert utility."""
    try:
        completed = subprocess.run(
            ["tracert", "-d", "-h", str(max_hops), "-w", str(timeout_ms), host],
            capture_output=True,
            text=True,
            timeout=max_hops * (timeout_ms / 1000 + 1) + 10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:
        return []
    hops: list[Hop] = []
    for line in completed.stdout.splitlines():
        match = _HOP_LINE.match(line)
        if not match:
            continue
        ttl, rest = match.groups()
        rtts = [float(value) for value in _RTT.findall(rest)]
        address_match = _IP.search(rest)
        address = address_match.group(1) if address_match else "*"
        name = ""
        if address != "*":
            tail = rest[address_match.end() :].strip() if address_match else ""
            name = tail
        hops.append(
            Hop(
                ttl=int(ttl),
                ip=address,
                rtt=min(rtts) if rtts else None,
                hostname=name,
            )
        )
    return hops


def check_ports(ip: str, ports: list[int], timeout: float = 0.5) -> list[PortResult]:
    unique = sorted({p for p in ports if 0 < p < 65536})
    if not unique:
        return []
    results: list[PortResult] = []
    with ThreadPoolExecutor(max_workers=min(32, len(unique))) as pool:
        futures = {pool.submit(tcp_probe, ip, port, timeout): port for port in unique}
        for future, port in futures.items():
            try:
                is_open = future.result(timeout=timeout + 1.5)
            except Exception:
                is_open = False
            results.append(
                PortResult(port=port, open=is_open, service=SERVICE_NAMES.get(port, ""))
            )
    return sorted(results, key=lambda r: (not r.open, r.port))


DEFAULT_PORTS = [22, 23, 53, 80, 135, 139, 443, 445, 515, 631, 3389, 8080, 9100]
