"""Topology layout: inferred hierarchy (internet -> routers -> branches -> devices).

The map is *logical*. Without SNMP/LLDP data we cannot see physical switch
ports, so branches are inferred from subnets plus device type, vendor and
hostname hints. Each branch is either an identifiable switch/access point or
a synthetic subnet node.
"""

from __future__ import annotations

import ipaddress
import math
from dataclasses import dataclass
from typing import Iterable, Mapping

from database.repositories import Device

INTERNET = "internet"

# Hints used only to place infrastructure devices on the map.
_ROUTER_HINTS = ("router", "gateway", "firewall", "modem", "edgerouter", "pfsense")
_SWITCH_HINTS = ("switch", "hub", "poe")
_AP_HINTS = ("access point", "accesspoint", "mesh node", "mesh point", "extender", "repeater")
_NETWORK_VENDORS = (
    "cisco",
    "ubiquiti",
    "netgear",
    "tp-link",
    "d-link",
    "zyxel",
    "mikrotik",
    "aruba",
    "juniper",
    "routerboard",
    "meraki",
    "ruckus",
    "fortinet",
    "linksys",
)

_FLOW_WIDTH = 2000.0
_MARGIN = 130.0
_COL_SPACING = 150.0
_ROW_SPACING = 112.0
_BRANCH_CHILD_GAP = 160.0
_BRANCH_GAP_X = 60.0
_BRANCH_GAP_Y = 80.0
_ROUTER_Y = 170.0
_INTERNET_Y = 40.0
_FIRST_BRANCH_Y = 360.0


@dataclass
class TopoNode:
    key: str
    label: str
    sublabel: str
    x: float
    y: float
    kind: str  # internet | router | switch | segment | device
    device_id: int | None = None
    status: str = "unknown"
    group: str = ""
    favorite: bool = False
    parent: str = ""
    branch: str = ""
    is_pc: bool = False
    is_random_mac: bool = False


def build_nodes(
    devices: Iterable[Device],
    positions: Mapping[str, tuple[float, float]],
    gateway_ip: str | None,
    statuses: Mapping[int, str],
    width: float = 1200.0,
    subnet_prefix: int | None = None,
) -> list[TopoNode]:
    devices = list(devices)
    statuses = dict(statuses)

    internet = TopoNode(INTERNET, "Internet", "WAN", width / 2, _INTERNET_Y, "internet", status="online")

    gateway = next((d for d in devices if gateway_ip and d.ip_address == gateway_ip), None)
    routers: list[Device] = []
    if gateway:
        routers.append(gateway)
    for device in sorted(devices, key=lambda d: (_ip_key(d.ip_address), d.display_name)):
        if gateway and device.id == gateway.id:
            continue
        if _network_role(device) == "router":
            routers.append(device)

    router_nodes: list[TopoNode] = []
    router_devices: dict[str, Device] = {}
    for device in routers:
        label = device.display_name
        if label == device.ip_address:
            label = device.manufacturer or "Router"
        node = TopoNode(
            str(device.id),
            label,
            device.ip_address or "",
            0.0,
            0.0,
            "router",
            device_id=device.id,
            status=statuses.get(device.id, device.status),
            group=device.group_name or "",
            favorite=bool(device.favorite),
            parent=INTERNET,
        )
        router_nodes.append(node)
        router_devices[node.key] = device

    primary_router_key: str
    if routers:
        primary_router_key = str(routers[0].id)
    else:
        synthetic = TopoNode(
            "gateway",
            "Router",
            gateway_ip or "no gateway detected",
            0.0,
            0.0,
            "router",
            status="unknown",
            parent=INTERNET,
        )
        router_nodes.append(synthetic)
        primary_router_key = synthetic.key

    gateway_network = None
    prefix = subnet_prefix if subnet_prefix and 8 <= subnet_prefix <= 30 else 24
    if gateway_ip:
        try:
            gateway_network = ipaddress.ip_network(f"{gateway_ip}/{prefix}", strict=False)
        except ValueError:
            gateway_network = None

    # Routers sit directly under the Internet node.
    router_ids = {device.id for device in routers}
    segments: dict[str, list[Device]] = {}
    for device in devices:
        if device.id in router_ids:
            continue
        segment = _segment_key(device.ip_address, gateway_network)
        segments.setdefault(segment, []).append(device)

    branch_nodes: list[TopoNode] = []
    leaf_nodes: list[TopoNode] = []
    branch_children: dict[str, list[TopoNode]] = {}

    for segment, members in sorted(segments.items(), key=lambda item: _segment_sort_key(item[0])):
        segment_label = _segment_label(segment)
        parent_key = _segment_router_key(segment, router_devices, primary_router_key)
        anchors = sorted(
            (device for device in members if _network_role(device) in ("switch", "ap")),
            key=lambda d: (
                0 if _network_role(d) == "switch" else 1,
                _ip_key(d.ip_address),
                d.display_name,
            ),
        )
        anchor = anchors[0] if anchors else None

        if anchor is not None:
            label = anchor.display_name
            if label == anchor.ip_address:
                label = anchor.manufacturer or "Switch"
            branch = TopoNode(
                str(anchor.id),
                label,
                anchor.ip_address or segment_label,
                0.0,
                0.0,
                "switch",
                device_id=anchor.id,
                status=statuses.get(anchor.id, anchor.status),
                group=anchor.group_name or "",
                favorite=bool(anchor.favorite),
                parent=parent_key,
                branch=segment_label,
                is_pc=anchor.is_pc,
                is_random_mac=anchor.is_random_mac,
            )
        else:
            branch = TopoNode(
                f"segment:{segment}",
                segment_label,
                f"{len(members)} device{'s' if len(members) != 1 else ''}",
                0.0,
                0.0,
                "segment",
                status=_aggregate_status(members, statuses),
                parent=parent_key,
                branch=segment_label,
            )
        branch_nodes.append(branch)
        branch_children[branch.key] = []

        for device in sorted(members, key=lambda d: (_ip_key(d.ip_address), d.display_name)):
            if anchor is not None and device.id == anchor.id:
                continue
            role = _network_role(device)
            sublabel = device.ip_address or device.mac_address or ""
            if device.display_name == device.ip_address:
                sublabel = device.manufacturer or device.mac_address or sublabel
            node = TopoNode(
                str(device.id),
                device.display_name,
                sublabel,
                0.0,
                0.0,
                "switch" if role in ("switch", "ap") else "device",
                device_id=device.id,
                status=statuses.get(device.id, device.status),
                group=device.group_name or "",
                favorite=bool(device.favorite),
                parent=branch.key,
                branch=segment_label,
                is_pc=device.is_pc,
                is_random_mac=device.is_random_mac,
            )
            leaf_nodes.append(node)
            branch_children[branch.key].append(node)

    _layout(
        internet,
        router_nodes,
        branch_nodes,
        branch_children,
        width,
    )
    nodes = [internet, *router_nodes, *branch_nodes, *leaf_nodes]

    for node in nodes:
        if node.key in positions:
            node.x, node.y = positions[node.key]
        elif node.kind == "router" and node.key == primary_router_key and "gateway" in positions:
            node.x, node.y = positions["gateway"]
    return nodes


# --------------------------------------------------------------------- layout
def _layout(
    internet: TopoNode,
    routers: list[TopoNode],
    branches: list[TopoNode],
    children: Mapping[str, list[TopoNode]],
    width: float,
) -> None:
    clusters = []
    for branch in branches:
        leaves = children.get(branch.key, [])
        count = max(1, len(leaves))
        cols = min(4, count)
        rows = math.ceil(len(leaves) / cols) if leaves else 0
        cluster_width = max(280.0, cols * _COL_SPACING + 40.0)
        cluster_height = _BRANCH_CHILD_GAP + max(1, rows) * _ROW_SPACING + 50.0
        clusters.append((branch, leaves, cols, rows, cluster_width, cluster_height))

    x_cursor = _MARGIN
    y_cursor = _FIRST_BRANCH_Y
    shelf_height = 0.0
    for branch, leaves, cols, rows, cluster_width, cluster_height in clusters:
        if x_cursor > _MARGIN and x_cursor + cluster_width > _FLOW_WIDTH:
            x_cursor = _MARGIN
            y_cursor += shelf_height + _BRANCH_GAP_Y
            shelf_height = 0.0
        center_x = x_cursor + cluster_width / 2
        branch.x = center_x
        branch.y = y_cursor
        for index, leaf in enumerate(leaves):
            row = index // cols
            col = index % cols
            leaf.x = center_x + (col - (cols - 1) / 2) * _COL_SPACING
            leaf.y = y_cursor + _BRANCH_CHILD_GAP + row * _ROW_SPACING
        x_cursor += cluster_width + _BRANCH_GAP_X
        shelf_height = max(shelf_height, cluster_height)

    branches_by_router: dict[str, list[TopoNode]] = {}
    for branch in branches:
        branches_by_router.setdefault(branch.parent, []).append(branch)

    pending: list[TopoNode] = []
    for router in routers:
        own = branches_by_router.get(router.key, [])
        if own:
            router.x = sum(branch.x for branch in own) / len(own)
            router.y = _ROUTER_Y
        else:
            pending.append(router)

    if pending:
        placed = [router.x for router in routers if router not in pending]
        left = min(placed) if placed else _MARGIN
        right = max(placed) if placed else max(width - _MARGIN, left + 300)
        if len(pending) == 1:
            pending[0].x = (left + right) / 2
        else:
            for index, router in enumerate(pending):
                router.x = left + (right - left) * index / (len(pending) - 1)
        for router in pending:
            router.y = _ROUTER_Y

    center = sum(router.x for router in routers) / len(routers) if routers else width / 2
    internet.x = center
    internet.y = _INTERNET_Y


# -------------------------------------------------------------------- helpers
def _network_role(device: Device) -> str:
    dtype = (device.device_type or "").strip().lower()
    text = " ".join(
        part for part in (device.display_name, device.hostname, device.manufacturer) if part
    ).lower()
    if dtype in ("router", "gateway", "firewall") or any(hint in text for hint in _ROUTER_HINTS):
        return "router"
    if dtype in ("switch", "hub") or any(hint in text for hint in _SWITCH_HINTS):
        return "switch"
    if dtype in ("access point", "ap") or any(hint in text for hint in _AP_HINTS):
        return "ap"
    if dtype == "network gear":
        return "switch"
    if dtype in ("computer", "phone", "printer", "nas", "server", "camera", "smart device"):
        return ""
    if any(vendor in text for vendor in _NETWORK_VENDORS):
        return "switch"
    return ""


def _segment_key(ip: str | None, gateway_network) -> str:
    if not ip:
        return "unplaced"
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return "unplaced"
    if gateway_network is not None and address in gateway_network:
        return str(gateway_network)
    try:
        return str(ipaddress.ip_network(f"{ip}/24", strict=False))
    except ValueError:
        return "unplaced"


def _segment_label(segment: str) -> str:
    if segment == "unplaced":
        return "Unplaced devices"
    try:
        return ipaddress.ip_network(segment, strict=False).with_prefixlen
    except ValueError:
        return segment


def _segment_sort_key(segment: str) -> tuple:
    if segment == "unplaced":
        return (999, 999, 999, 999, "")
    try:
        network = ipaddress.ip_network(segment, strict=False)
    except ValueError:
        return (999, 999, 999, 999, segment)
    octets = tuple(int(part) for part in str(network.network_address).split("."))
    return (*octets, str(network))


def _segment_router_key(
    segment: str,
    router_devices: Mapping[str, Device],
    fallback: str,
) -> str:
    if segment == "unplaced":
        return fallback
    try:
        network = ipaddress.ip_network(segment, strict=False)
    except ValueError:
        return fallback
    for key, device in router_devices.items():
        if not device.ip_address:
            continue
        try:
            if ipaddress.ip_address(device.ip_address) in network:
                return key
        except ValueError:
            continue
    return fallback


def _aggregate_status(members: Iterable[Device], statuses: Mapping[int, str]) -> str:
    states = [statuses.get(device.id, device.status) for device in members]
    if "online" in states:
        return "online"
    if "unknown" in states:
        return "unknown"
    return "offline"


def _ip_key(ip: str | None) -> tuple[int, ...]:
    if not ip:
        return (999, 999, 999, 999)
    try:
        return tuple(int(part) for part in ip.split("."))
    except ValueError:
        return (999, 999, 999, 999)
