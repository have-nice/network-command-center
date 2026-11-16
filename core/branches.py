"""Downstream routers (guest / second-hop networks).

A branch router sits behind the main gateway. Its clients are either on their
own subnet (router/NAT mode, discoverable when that subnet is reachable) or on
the main LAN (bridge/AP mode, where they can only be attributed manually).
The definitions are stored as JSON in the ``branch_routers`` setting.
"""

from __future__ import annotations

import ipaddress
import json
import re
from dataclasses import dataclass, field
from typing import Any, Iterable


@dataclass(frozen=True)
class BranchRouter:
    """One downstream router under the main gateway."""

    ip: str
    label: str = ""
    subnet: str = ""
    members: tuple[str, ...] = field(default_factory=tuple)

    @property
    def title(self) -> str:
        return self.label or self.ip

    @property
    def network(self) -> ipaddress.IPv4Network | None:
        if not self.subnet:
            return None
        try:
            return ipaddress.ip_network(self.subnet, strict=False)
        except ValueError:
            return None

    def contains_ip(self, ip: str | None) -> bool:
        network = self.network
        if network is None or not ip:
            return False
        try:
            return ipaddress.ip_address(ip) in network
        except ValueError:
            return False

    def matches_member(self, ip: str | None, mac: str | None) -> bool:
        """True when *ip* or *mac* was explicitly assigned to this branch."""
        return any(member_matches(member, ip, mac) for member in self.members)

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"ip": self.ip}
        if self.label:
            payload["label"] = self.label
        if self.subnet:
            payload["subnet"] = self.subnet
        if self.members:
            payload["members"] = list(self.members)
        return payload


def _normalise_mac(mac: str | None) -> str | None:
    if not mac:
        return None
    cleaned = re.sub(r"[^0-9A-Fa-f]", "", mac)
    if len(cleaned) != 12:
        return None
    cleaned = cleaned.upper()
    return ":".join(cleaned[i : i + 2] for i in range(0, 12, 2))


def _is_ipv4(value: str) -> bool:
    try:
        ipaddress.IPv4Address(value)
    except ValueError:
        return False
    return True


def member_matches(member: str, ip: str | None, mac: str | None) -> bool:
    """True when a stored member value refers to the given IP or MAC."""
    if not member:
        return False
    if ip and member == ip:
        return True
    if _is_ipv4(member):
        return False  # an address is never a MAC, even if all of its digits are hex
    wanted = _normalise_mac(mac)
    return bool(wanted and _normalise_mac(member) == wanted)


def _split_members(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        chunks = re.split(r"[,\s;]+", value)
    elif isinstance(value, (list, tuple, set)):
        chunks = [str(item) for item in value]
    else:
        chunks = [str(value)]
    members: list[str] = []
    for chunk in chunks:
        chunk = chunk.strip()
        if not chunk:
            continue
        if _is_ipv4(chunk):
            member = chunk
        else:
            member = _normalise_mac(chunk) or chunk
        if member not in members:
            members.append(member)
    return tuple(members)


def _normalise_subnet(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if "/" not in text:
        text += "/24"  # a bare LAN address almost always means the usual /24
    try:
        return str(ipaddress.ip_network(text, strict=False))
    except ValueError:
        return ""


def parse_branch_routers(raw: Any) -> list[BranchRouter]:
    """Tolerantly parse the ``branch_routers`` setting.

    Accepts the stored JSON string, an already decoded list, or a mapping with
    a ``routers`` key. Invalid entries (bad IPs) are dropped rather than
    raising, so a typo in one row cannot break discovery.
    """
    if not raw:
        return []
    data = raw
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            return []
    if isinstance(data, dict):
        data = data.get("routers") or data.get("branch_routers") or []
    if not isinstance(data, (list, tuple)):
        return []

    routers: list[BranchRouter] = []
    seen: set[str] = set()
    for item in data:
        if isinstance(item, str):
            parts = [part.strip() for part in item.split("|")]
            item = {
                "ip": parts[0] if parts else "",
                "label": parts[1] if len(parts) > 1 else "",
                "subnet": parts[2] if len(parts) > 2 else "",
            }
        if not isinstance(item, dict):
            continue
        ip = str(item.get("ip") or item.get("router") or "").strip()
        try:
            ip = str(ipaddress.IPv4Address(ip))
        except ValueError:
            continue
        if ip in seen:
            continue
        seen.add(ip)
        subnet = _normalise_subnet(item.get("subnet") or item.get("network"))
        routers.append(
            BranchRouter(
                ip=ip,
                label=str(
                    item.get("label") or item.get("name") or item.get("ssid") or ""
                ).strip(),
                subnet=subnet,
                members=_split_members(item.get("members")),
            )
        )
    return routers


def serialize_branch_routers(routers: Iterable[BranchRouter]) -> str:
    """Compact JSON payload for the settings table."""
    payload = [router.to_dict() for router in routers]
    return json.dumps(payload, separators=(",", ":"))


def branch_targets(routers: Iterable[BranchRouter], limit: int = 4096) -> list[str]:
    """Host addresses on each configured downstream subnet (bounded)."""
    targets: list[str] = []
    for router in routers:
        network = router.network
        if network is None:
            continue
        for index, host in enumerate(network.hosts()):
            if index >= limit:
                break
            targets.append(str(host))
    return targets
