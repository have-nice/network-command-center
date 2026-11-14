"""ICMP echo and TCP probes implemented through the Windows IP helper API."""

from __future__ import annotations

import ctypes
import socket
import struct
import threading
import time
from ctypes import wintypes

# ---------------------------------------------------------------------------
# Win32 bindings
# ---------------------------------------------------------------------------
_iphlpapi = ctypes.WinDLL("iphlpapi", use_last_error=True)
_icmp = ctypes.WinDLL("icmp", use_last_error=True)

INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value
IP_SUCCESS = 0

# Winsock error code for a destination that did not answer in time.
IP_REQ_TIMED_OUT = 11010


class _IP_OPTION_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("Ttl", ctypes.c_ubyte),
        ("Tos", ctypes.c_ubyte),
        ("Flags", ctypes.c_ubyte),
        ("OptionsSize", ctypes.c_ubyte),
        ("OptionsData", ctypes.c_void_p),
    ]


class _ICMP_ECHO_REPLY(ctypes.Structure):
    _fields_ = [
        ("Address", wintypes.ULONG),
        ("Status", wintypes.ULONG),
        ("RoundTripTime", wintypes.ULONG),
        ("DataSize", wintypes.USHORT),
        ("Reserved", wintypes.USHORT),
        ("Data", ctypes.c_void_p),
        ("Options", _IP_OPTION_INFORMATION),
    ]


_icmp.IcmpCreateFile.restype = wintypes.HANDLE
_icmp.IcmpCloseHandle.argtypes = [wintypes.HANDLE]
_icmp.IcmpCloseHandle.restype = wintypes.BOOL
_icmp.IcmpSendEcho.argtypes = [
    wintypes.HANDLE,
    wintypes.ULONG,
    ctypes.c_void_p,
    wintypes.USHORT,
    ctypes.POINTER(_IP_OPTION_INFORMATION),
    ctypes.c_void_p,
    wintypes.DWORD,
    wintypes.DWORD,
]
_icmp.IcmpSendEcho.restype = wintypes.DWORD

REPLY_BUFFER_SIZE = 1600
_tls = threading.local()


def _handle() -> int:
    handle = getattr(_tls, "handle", None)
    if handle is None:
        handle = _icmp.IcmpCreateFile()
        if handle == INVALID_HANDLE_VALUE or handle is None:
            raise OSError("IcmpCreateFile failed; ICMP probing is unavailable")
        _tls.handle = handle
    return handle


def close_thread_handle() -> None:
    handle = getattr(_tls, "handle", None)
    if handle is not None:
        try:
            _icmp.IcmpCloseHandle(handle)
        except Exception:  # pragma: no cover - best effort cleanup
            pass
        _tls.handle = None


def _ping_ctypes(ip: str, timeout_ms: int) -> float | None:
    try:
        address = struct.unpack("<I", socket.inet_aton(ip))[0]
    except OSError:
        return None

    payload = b"ncc-ping"
    buffer = ctypes.create_string_buffer(REPLY_BUFFER_SIZE)
    try:
        replies = _icmp.IcmpSendEcho(
            _handle(), address, payload, len(payload), None, buffer, REPLY_BUFFER_SIZE, timeout_ms
        )
    except OSError:
        return None
    if replies == 0:
        return None
    reply = ctypes.cast(buffer, ctypes.POINTER(_ICMP_ECHO_REPLY)).contents
    if reply.Status != IP_SUCCESS:
        return None
    return float(reply.RoundTripTime)


def _ping_subprocess(ip: str, timeout_ms: int) -> float | None:
    import re
    import subprocess

    try:
        completed = subprocess.run(
            ["ping", "-n", "1", "-w", str(timeout_ms), ip],
            capture_output=True,
            text=True,
            timeout=max(2.0, timeout_ms / 1000 + 2),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:
        return None
    if completed.returncode != 0:
        return None
    match = re.search(r"(?:time|Time|temps|tiempo)[=<]\s*(\d+)\s*ms", completed.stdout)
    if match:
        return float(match.group(1))
    return 0.0 if ("TTL=" in completed.stdout or "ttl=" in completed.stdout) else None


def ping(ip: str, timeout_ms: int = 900) -> float | None:
    """Round trip time in milliseconds, or None when the host did not reply."""
    result = _ping_ctypes(ip, timeout_ms)
    if result is None and not hasattr(_tls, "icmp_broken"):
        # If the ICMP API is unavailable fall back to the ping executable once.
        try:
            return _ping_subprocess(ip, timeout_ms)
        except Exception:
            _tls.icmp_broken = True
    return result


def tcp_probe(ip: str, port: int, timeout: float = 0.35) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        return sock.connect_ex((ip, port)) == 0


def tcp_alive(ip: str, ports: tuple[int, ...], timeout: float = 0.35) -> bool:
    """True when any of the ports accepts a connection."""
    for port in ports:
        if tcp_probe(ip, port, timeout):
            return True
    return False


def measure_tcp_latency(ip: str, port: int, timeout: float = 0.8) -> float | None:
    start = time.perf_counter()
    if tcp_probe(ip, port, timeout):
        return (time.perf_counter() - start) * 1000.0
    return None
