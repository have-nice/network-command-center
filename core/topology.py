"""Topology layout: inferred logical map (internet -> gateway -> devices)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Mapping

from database.repositories import Device

INTERNET = "internet"


@dataclass
class TopoNode:
    key: str
    label: str
    sublabel: str
    x: float
    y: float
    kind: str  # internet | gateway | device
    device_id: int | None = None
    status: str = "unknown"
    group: str = ""
    favorite: bool = False


def build_nodes(
    devices: Iterable[Device],
    positions: Mapping[str, tuple[float, float]],
    gateway_ip: str | None,
    statuses: Mapping[int, str],
    width: float = 1200.0,
) -> list[TopoNode]:
    devices = list(devices)
    cx = width / 2
    nodes: list[TopoNode] = [
        TopoNode("internet", "Internet", "WAN", cx, 40, "internet", status="online")
    ]

    gateway = next((d for d in devices if gateway_ip and d.ip_address == gateway_ip), None)
    gw_key = str(gateway.id) if gateway else "gateway"
    gw_status = statuses.get(gateway.id, gateway.status) if gateway else "unknown"
    gw_label = "Gateway"
    if gateway and gateway.display_name and gateway.display_name != gateway.ip_address:
        gw_label = gateway.display_name
    nodes.append(
        TopoNode(
            gw_key,
            gw_label,
            gateway.ip_address if gateway else (gateway_ip or "no gateway detected"),
            cx,
            150,
            "gateway",
            device_id=gateway.id if gateway else None,
            status=gw_status,
        )
    )

    others = [d for d in devices if gateway is None or d.id != gateway.id]
    others.sort(key=lambda d: (d.group_name or "zzz", _ip_key(d.ip_address), d.display_name))
    ring_capacity = 10
    start_radius = 240.0
    for index, device in enumerate(others):
        ring = index // ring_capacity
        slot = index % ring_capacity
        per_ring = min(ring_capacity, len(others) - ring * ring_capacity)
        radius_x = start_radius + ring * 170.0
        radius_y = 170.0 + ring * 120.0
        angle = -math.pi / 2 + (2 * math.pi * slot / max(per_ring, 1)) + (
            math.pi / max(per_ring, 1)
        )
        x = cx + math.cos(angle) * radius_x
        y = 420 + math.sin(angle) * radius_y
        key = str(device.id)
        if key in positions:
            x, y = positions[key]
        sublabel = device.ip_address or device.mac_address or ""
        if device.display_name == device.ip_address:
            sublabel = device.manufacturer or device.mac_address or sublabel
        nodes.append(
            TopoNode(
                key,
                device.display_name,
                sublabel,
                x,
                y,
                "device",
                device_id=device.id,
                status=statuses.get(device.id, device.status),
                group=device.group_name or "",
                favorite=bool(device.favorite),
            )
        )

    for node in nodes:
        if node.key in positions and node.kind != "device":
            node.x, node.y = positions[node.key]
    return nodes


def _ip_key(ip: str | None) -> tuple[int, ...]:
    if not ip:
        return (999, 999, 999, 999)
    try:
        return tuple(int(part) for part in ip.split("."))
    except ValueError:
        return (999, 999, 999, 999)
