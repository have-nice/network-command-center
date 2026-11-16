"""Application-wide constants and default settings."""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "Network Command Center"
APP_VERSION = "1.1.0"
APP_TAGLINE = "LAN discovery, continuous monitoring and incident awareness"

ROOT = Path(__file__).resolve().parent
RESOURCES = ROOT / "resources"
OUI_PATH = RESOURCES / "oui" / "oui.csv"

DATA_DIR = Path(os.environ.get("APPDATA") or Path.home()) / "NetworkCommandCenter"
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "network.db"
LOG_PATH = DATA_DIR / "app.log"

# ---------------------------------------------------------------------------
# Tunables that are not user facing
# ---------------------------------------------------------------------------
PING_TIMEOUT_MS = 900
PROBE_WORKERS = 64
DISCOVERY_WORKERS = 192
TCP_FALLBACK_PORTS = (445, 22, 80, 443, 3389, 8080)
TCP_FALLBACK_TIMEOUT = 0.35
MIN_OFFLINE_THRESHOLD = 1
MAX_OFFLINE_THRESHOLD = 20

# ---------------------------------------------------------------------------
# User configurable defaults (persisted in the settings table)
# ---------------------------------------------------------------------------
DEFAULT_SETTINGS: dict[str, str] = {
    "scan_interval": "60",          # seconds between automatic LAN scans
    "ping_interval": "2",           # seconds between probes per device
    "offline_threshold": "3",       # consecutive failures before OFFLINE
    "high_latency_ms": "120",       # latency considered degraded
    "loss_threshold": "10",         # % packet loss considered degraded
    "auto_monitor": "1",            # start monitoring on launch
    "auto_scan": "1",               # scan the LAN on launch
    "notifications": "1",           # desktop notifications on/off
    "notify_new_device": "1",
    "notify_reconnect": "1",
    "notify_latency": "0",
    "sound": "1",
    "quiet_hours": "0",
    "quiet_start": "23:00",
    "quiet_end": "07:00",
    "retention_days": "30",
    "extra_subnets": "",            # comma separated CIDR list
    "branch_routers": "",           # JSON list of downstream / guest routers
    "verify_offline_tcp": "1",      # confirm losses with a TCP probe
    "start_minimized": "0",
    "topology_positions": "{}",
    "last_interface": "",
}

EVENT_LABELS = {
    "offline": "Device offline",
    "online": "Device online",
    "new_device": "New device",
    "high_latency": "High latency",
    "packet_loss": "Packet loss",
    "network": "Network health",
    "scan": "Network scan",
}


def clamp_setting(name: str, value: str) -> str:
    """Keep numeric settings inside sane bounds."""
    bounds = {
        "scan_interval": (10, 3600),
        "ping_interval": (1, 300),
        "offline_threshold": (MIN_OFFLINE_THRESHOLD, MAX_OFFLINE_THRESHOLD),
        "high_latency_ms": (10, 5000),
        "loss_threshold": (1, 100),
        "retention_days": (1, 3650),
    }
    if name in bounds and value.lstrip("-").isdigit():
        low, high = bounds[name]
        return str(max(low, min(high, int(value))))
    return value
