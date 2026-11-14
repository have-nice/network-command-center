"""ARP helpers: active MAC resolution through SendARP and passive cache reads."""

from __future__ import annotations

import ctypes
import re
import socket
import struct
import subprocess
from ctypes import wintypes

_iphlpapi = ctypes.WinDLL("iphlpapi", use_last_error=True)
_iphlpapi.SendARP.argtypes = [
    wintypes.ULONG,
    wintypes.ULONG,
    ctypes.c_void_p,
    ctypes.POINTER(wintypes.ULONG),
]
_iphlpapi.SendARP.restype = wintypes.DWORD

NO_ERROR = 0


def _ip_to_int(ip: str) -> int:
    return struct.unpack("<I", socket.inet_aton(ip))[0]


def mac_for_ip(ip: str, src_ip: str | None = None, timeout_ms: int = 40) -> str | None:
    """Send an ARP request to *ip* and return its MAC address.

    SendARP is available to standard users, which means LAN discovery works
    without administrator rights or a packet capture driver.
    """
    try:
        dest = _ip_to_int(ip)
        source = _ip_to_int(src_ip) if src_ip else 0
    except OSError:
        return None

    buffer = (ctypes.c_ubyte * 8)()
    length = wintypes.ULONG(6)
    try:
        result = _iphlpapi.SendARP(dest, source, buffer, ctypes.byref(length))
    except OSError:
        return None
    if result != NO_ERROR or length.value < 6:
        return None
    return ":".join(f"{buffer[i]:02X}" for i in range(6))


_ARP_LINE = re.compile(
    r"^\s*(\d{1,3}(?:\.\d{1,3}){3})\s+([0-9a-fA-F]{2}(?:[-:][0-9a-fA-F]{2}){5})\s",
    re.MULTILINE,
)


def arp_cache() -> dict[str, str]:
    """Parse the OS neighbour table (IP -> MAC) without sending packets."""
    entries: dict[str, str] = {}
    try:
        output = subprocess.run(
            ["arp", "-a"],
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except Exception:
        return entries
    for ip, mac in _ARP_LINE.findall(output):
        entries[ip] = mac.upper().replace("-", ":")
    return entries


def normalize_mac(mac: str | None) -> str | None:
    if not mac:
        return None
    cleaned = re.sub(r"[^0-9A-Fa-f]", "", mac)
    if len(cleaned) != 12:
        return None
    cleaned = cleaned.upper()
    return ":".join(cleaned[i : i + 2] for i in range(0, 12, 2))


def is_random_mac(mac: str | None) -> bool:
    """Locally administered bit set means a randomised / virtual MAC."""
    if not mac:
        return False
    try:
        first = int(mac.split(":")[0], 16)
    except (ValueError, IndexError):
        return False
    return bool(first & 0x02)
