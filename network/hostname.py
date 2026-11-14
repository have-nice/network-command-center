"""Reverse DNS with a hard time budget."""

from __future__ import annotations

import socket
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout

_pool = ThreadPoolExecutor(max_workers=12, thread_name_prefix="rdns")


def reverse(ip: str, timeout: float = 1.2) -> str | None:
    """Best-effort hostname for an IP address."""
    try:
        future = _pool.submit(socket.gethostbyaddr, ip)
        name = future.result(timeout=timeout)[0]
    except (FutureTimeout, OSError, socket.error):
        return None
    except Exception:
        return None
    name = (name or "").strip()
    if name.endswith("."):
        name = name[:-1]
    return name or None


def local_hostname() -> str:
    try:
        return socket.gethostname()
    except Exception:
        return ""
