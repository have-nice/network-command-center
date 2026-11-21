"""Data access helpers and domain models."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Iterable

from .database import Database

ONLINE = "online"
OFFLINE = "offline"
UNKNOWN = "unknown"

# Columns a user (or a background service) is allowed to update.
EDITABLE_COLUMNS = {
    "label",
    "description",
    "group_name",
    "tags",
    "favorite",
    "monitored",
    "ping_interval",
    "device_type",
    "mac_address",
    "hostname",
    "manufacturer",
}

_PC_HINTS = (
    "desktop",
    "laptop",
    "workstation",
    "pc-",
    "-pc",
    "windows",
    "win10",
    "win11",
    "macbook",
    "imac",
    "thinkpad",
    "probook",
    "elitebook",
    "optiplex",
    "latitude",
)
_NON_PC_HINTS = (
    "iphone",
    "ipad",
    "android",
    "phone",
    "galaxy",
    "pixel",
    "printer",
    "canon",
    "epson",
    "brother",
    "router",
    "switch",
    "camera",
    "smart-tv",
    "chromecast",
)


def is_random_mac(mac: str | None) -> bool:
    """True when the locally administered bit is set (private/random MAC)."""
    if not mac:
        return False
    cleaned = "".join(ch for ch in mac if ch in "0123456789abcdefABCDEF")
    if len(cleaned) != 12:
        return False
    try:
        return bool(int(cleaned[:2], 16) & 0x02)
    except ValueError:
        return False


def is_pc_device(
    device_type: str | None, hostname: str | None, manufacturer: str | None = None
) -> bool:
    """Best-effort PC detection used only for colour coding."""
    if (device_type or "").strip().lower() in ("computer", "laptop", "desktop"):
        return True
    text = f"{hostname or ''} {manufacturer or ''}".strip().lower()
    if not text:
        return False
    if any(hint in text for hint in _NON_PC_HINTS):
        return False
    return any(hint in text for hint in _PC_HINTS)


@dataclass
class Device:
    id: int
    identity: str
    ip_address: str | None = None
    mac_address: str | None = None
    hostname: str | None = None
    manufacturer: str | None = None
    device_type: str | None = None
    label: str | None = None
    description: str | None = None
    group_name: str | None = None
    tags: str | None = None
    favorite: bool = False
    monitored: bool = True
    ping_interval: int | None = None
    status: str = UNKNOWN
    first_seen: float = 0.0
    last_seen: float | None = None
    last_online: float | None = None

    @property
    def display_name(self) -> str:
        return self.label or self.hostname or self.ip_address or self.identity

    @property
    def subtitle(self) -> str:
        if self.label and (self.hostname or self.ip_address):
            return self.hostname or self.ip_address or ""
        return self.ip_address or ""

    @property
    def is_random_mac(self) -> bool:
        return is_random_mac(self.mac_address)

    @property
    def is_pc(self) -> bool:
        return is_pc_device(self.device_type, self.hostname, self.manufacturer)

    @classmethod
    def from_row(cls, row: Any) -> "Device":
        keys = row.keys()
        data = {k: row[k] for k in keys}
        data["favorite"] = bool(data.get("favorite"))
        data["monitored"] = bool(data.get("monitored"))
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class Alert:
    id: int
    device_id: int | None
    event_type: str
    severity: str
    message: str
    timestamp: float
    acknowledged: bool = False
    device_name: str = ""

    @classmethod
    def from_row(cls, row: Any) -> "Alert":
        data = {k: row[k] for k in row.keys()}
        data["acknowledged"] = bool(data.get("acknowledged"))
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class DiscoveredDevice:
    """Raw result produced by the discovery engine, before persistence."""

    ip: str
    mac: str | None = None
    vendor: str | None = None
    hostname: str | None = None
    latency: float | None = None
    responded: bool = True
    interface: str = ""
    source: str = "arp"  # arp | icmp | cache

    @property
    def identity(self) -> str:
        return self.mac or f"ip:{self.ip}"


class DeviceRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def all(self) -> list[Device]:
        rows = self.db.query("SELECT * FROM devices ORDER BY ip_address")
        return [Device.from_row(r) for r in rows]

    def get(self, device_id: int) -> Device | None:
        row = self.db.query_one("SELECT * FROM devices WHERE id = ?", (device_id,))
        return Device.from_row(row) if row else None

    def by_mac(self, mac: str) -> Device | None:
        row = self.db.query_one(
            "SELECT * FROM devices WHERE mac_address = ? COLLATE NOCASE", (mac,)
        )
        return Device.from_row(row) if row else None

    def by_ip(self, ip: str) -> Device | None:
        row = self.db.query_one(
            "SELECT * FROM devices WHERE ip_address = ? ORDER BY last_seen DESC LIMIT 1", (ip,)
        )
        return Device.from_row(row) if row else None

    def upsert(self, found: DiscoveredDevice, now: float | None = None) -> tuple[Device, bool]:
        """Insert or refresh a discovered device. Returns (device, is_new)."""
        now = now or time.time()
        existing: Device | None = None
        if found.mac:
            existing = self.by_mac(found.mac)
        if existing is None and found.ip:
            # Only reuse an IP-only record; a MAC change means a different device.
            candidate = self.by_ip(found.ip)
            if candidate and (candidate.mac_address is None or not found.mac):
                existing = candidate

        if existing:
            fields: dict[str, Any] = {
                "last_seen": now,
                "ip_address": found.ip,
            }
            if found.mac and existing.mac_address != found.mac:
                fields["mac_address"] = found.mac
            if found.vendor and not existing.manufacturer:
                fields["manufacturer"] = found.vendor
            if found.hostname and not existing.hostname:
                fields["hostname"] = found.hostname
            assignments = ", ".join(f"{k} = ?" for k in fields)
            self.db.execute(
                f"UPDATE devices SET {assignments} WHERE id = ?",
                (*fields.values(), existing.id),
            )
            refreshed = self.get(existing.id)
            return (refreshed or existing), False

        cur = self.db.execute(
            "INSERT INTO devices(identity, ip_address, mac_address, hostname, manufacturer,"
            " device_type, status, first_seen, last_seen)"
            " VALUES(?, ?, ?, ?, ?, ?, 'unknown', ?, ?)",
            (
                found.identity,
                found.ip,
                found.mac,
                found.hostname,
                found.vendor,
                guess_device_type(found.vendor, found.hostname),
                now,
                now,
            ),
        )
        device = self.get(int(cur.lastrowid))
        assert device is not None
        return device, True

    def update(self, device_id: int, **fields: Any) -> None:
        payload = {k: v for k, v in fields.items() if k in EDITABLE_COLUMNS}
        if not payload:
            return
        assignments = ", ".join(f"{k} = ?" for k in payload)
        self.db.execute(
            f"UPDATE devices SET {assignments} WHERE id = ?", (*payload.values(), device_id)
        )

    def mark_status(
        self, device_id: int, status: str, now: float | None = None, saw_traffic: bool = True
    ) -> None:
        now = now or time.time()
        if saw_traffic:
            self.db.execute(
                "UPDATE devices SET status = ?, last_seen = ?,"
                " last_online = CASE WHEN ? = 'online' THEN ? ELSE last_online END"
                " WHERE id = ?",
                (status, now, status, now, device_id),
            )
        else:
            self.db.execute(
                "UPDATE devices SET status = ? WHERE id = ?", (status, device_id)
            )

    def delete(self, device_id: int) -> None:
        self.db.execute("DELETE FROM devices WHERE id = ?", (device_id,))

    def delete_all(self) -> int:
        """Remove every device; ping history and alerts cascade with them."""
        cur = self.db.execute("DELETE FROM devices")
        return max(cur.rowcount, 0)

    def groups(self) -> list[str]:
        rows = self.db.query(
            "SELECT DISTINCT group_name FROM devices WHERE group_name IS NOT NULL"
            " AND group_name <> '' ORDER BY group_name"
        )
        return [r["group_name"] for r in rows]

    def export_rows(self) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM devices ORDER BY ip_address")
        return [dict(r) for r in rows]

    def import_row(self, row: dict[str, Any]) -> bool:
        """Import a device description from CSV/JSON. Returns True when added."""
        ip = (row.get("ip_address") or row.get("ip") or "").strip()
        mac = (row.get("mac_address") or row.get("mac") or "").strip() or None
        if mac:
            mac = mac.upper().replace("-", ":")
            if len(mac) == 12:
                mac = ":".join(mac[i : i + 2] for i in range(0, 12, 2))
        if not ip and not mac:
            return False
        identity = mac or f"ip:{ip}"
        existing = self.db.query_one("SELECT id FROM devices WHERE identity = ?", (identity,))
        now = time.time()
        if existing:
            self.db.execute(
                "UPDATE devices SET ip_address = COALESCE(?, ip_address),"
                " hostname = COALESCE(?, hostname), manufacturer = COALESCE(?, manufacturer)"
                " WHERE id = ?",
                (ip or None, row.get("hostname") or None, row.get("manufacturer") or None,
                 existing["id"]),
            )
            return False
        self.db.execute(
            "INSERT INTO devices(identity, ip_address, mac_address, hostname, manufacturer,"
            " device_type, label, description, group_name, tags, favorite, monitored,"
            " status, first_seen, last_seen) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,'unknown',?,?)",
            (
                identity,
                ip or None,
                mac,
                row.get("hostname") or None,
                row.get("manufacturer") or None,
                row.get("device_type") or None,
                row.get("label") or None,
                row.get("description") or None,
                row.get("group_name") or None,
                row.get("tags") or None,
                int(str(row.get("favorite", "0")).lower() in ("1", "true", "yes")),
                1,
                now,
                now,
            ),
        )
        return True


class PingRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def add_batch(self, rows: Iterable[tuple[int, float | None, float, int, float]]) -> None:
        self.db.executemany(
            "INSERT INTO ping_history(device_id, latency_ms, packet_loss, success, timestamp)"
            " SELECT ?, ?, ?, ?, ?"
            " WHERE EXISTS (SELECT 1 FROM devices WHERE id = ?)",
            ((row[0], row[1], row[2], row[3], row[4], row[0]) for row in rows),
        )

    def history(self, device_id: int, since: float, limit: int = 4000) -> list[tuple[float, float]]:
        rows = self.db.query(
            "SELECT timestamp, latency_ms FROM ping_history"
            " WHERE device_id = ? AND timestamp >= ? AND success = 1"
            " ORDER BY timestamp DESC LIMIT ?",
            (device_id, since, limit),
        )
        return [(r["timestamp"], r["latency_ms"] or 0.0) for r in rows][::-1]

    def network_average_series(self, since: float, buckets: int = 60) -> list[tuple[float, float]]:
        """Average latency per bucket, aggregated inside SQLite."""
        end = time.time()
        span = max(end - since, 1.0)
        width = span / buckets
        rows = self.db.query(
            "SELECT CAST((timestamp - ?) / ? AS INTEGER) AS bucket, AVG(latency_ms) AS avg"
            " FROM ping_history WHERE timestamp >= ? AND success = 1 AND latency_ms IS NOT NULL"
            " GROUP BY bucket ORDER BY bucket",
            (since, width, since),
        )
        series: list[tuple[float, float]] = []
        for row in rows:
            bucket = max(0, min(buckets - 1, int(row["bucket"] or 0)))
            series.append((since + width * (bucket + 0.5), float(row["avg"] or 0.0)))
        return series

    def stats(self, device_id: int, since: float) -> tuple[float, float, int, int]:
        """Returns (avg_latency, loss_percent, sent, received)."""
        row = self.db.query_one(
            "SELECT COUNT(*) AS total, SUM(success) AS ok, AVG(CASE WHEN success = 1"
            " THEN latency_ms END) AS avg FROM ping_history"
            " WHERE device_id = ? AND timestamp >= ?",
            (device_id, since),
        )
        if not row or not row["total"]:
            return 0.0, 0.0, 0, 0
        total = int(row["total"])
        ok = int(row["ok"] or 0)
        return float(row["avg"] or 0.0), 100.0 * (total - ok) / total, total, ok

    def prune(self, retention_days: int) -> int:
        return self.db.prune_history(retention_days)


class AlertRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def add(self, device_id: int | None, event_type: str, severity: str, message: str) -> Alert:
        now = time.time()
        cur = self.db.execute(
            "INSERT INTO alerts(device_id, event_type, severity, message, timestamp)"
            " VALUES(?, ?, ?, ?, ?)",
            (device_id, event_type, severity, message, now),
        )
        return Alert(
            id=int(cur.lastrowid),
            device_id=device_id,
            event_type=event_type,
            severity=severity,
            message=message,
            timestamp=now,
            acknowledged=False,
        )

    def recent(self, limit: int = 200, include_ack: bool = True) -> list[Alert]:
        sql = (
            "SELECT a.*, COALESCE(NULLIF(d.label, ''), d.hostname, d.ip_address, '') AS device_name"
            " FROM alerts a LEFT JOIN devices d ON d.id = a.device_id"
        )
        if not include_ack:
            sql += " WHERE a.acknowledged = 0"
        sql += " ORDER BY a.timestamp DESC LIMIT ?"
        return [Alert.from_row(r) for r in self.db.query(sql, (limit,))]

    def last_event(self, device_id: int, event_type: str) -> Alert | None:
        row = self.db.query_one(
            "SELECT * FROM alerts WHERE device_id = ? AND event_type = ?"
            " ORDER BY timestamp DESC LIMIT 1",
            (device_id, event_type),
        )
        return Alert.from_row(row) if row else None

    def acknowledge(self, alert_id: int) -> None:
        self.db.execute("UPDATE alerts SET acknowledged = 1 WHERE id = ?", (alert_id,))

    def acknowledge_all(self) -> None:
        self.db.execute("UPDATE alerts SET acknowledged = 1 WHERE acknowledged = 0")

    def clear(self) -> None:
        self.db.execute("DELETE FROM alerts")

    def unacknowledged_count(self) -> int:
        row = self.db.query_one("SELECT COUNT(*) AS c FROM alerts WHERE acknowledged = 0")
        return int(row["c"]) if row else 0


def guess_device_type(vendor: str | None, hostname: str | None) -> str:
    """Very small heuristic; purely cosmetic for the device list."""
    vendor_l = (vendor or "").lower()
    host_l = (hostname or "").lower()
    if any(k in vendor_l for k in ("cisco", "ubiquiti", "netgear", "tp-link", "d-link",
                                   "zyxel", "mikrotik", "aruba", "juniper", "routerboard")):
        return "Network gear"
    if any(k in vendor_l for k in ("intel", "dell", "lenovo", "asustek", "micro-star",
                                   "gigabyte", "apple", "hp inc", "hewlett")):
        if any(k in host_l for k in ("phone", "iphone", "ipad", "android")):
            return "Phone"
        return "Computer"
    if any(k in vendor_l for k in ("samsung", "xiaomi", "huawei", "oneplus", "motorola",
                                   "vivo", "oppo", "realme")):
        return "Phone"
    if any(k in vendor_l for k in ("canon", "epson", "brother", "lexmark", "xerox", "ricoh")):
        return "Printer"
    if any(k in vendor_l for k in ("sonos", "roku", "google", "amazon", "espressif",
                                   "tuya", "philips", "lg electronics", "sony", "hikvision",
                                   "dahua", "nest")):
        return "Smart device"
    if any(k in vendor_l for k in ("synology", "qnap", "drobo")):
        return "NAS"
    if any(k in host_l for k in ("router", "gateway", "switch", "ap-", "accesspoint")):
        return "Network gear"
    if any(k in host_l for k in ("printer", "print", "hp-", "epson")):
        return "Printer"
    if any(k in host_l for k in ("desktop", "laptop", "pc-", "-pc")):
        return "Computer"
    return "Unknown"
