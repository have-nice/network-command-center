"""Headless self test for the non-GUI layers (run: python tools/selftest.py)."""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.health import evaluate  # noqa: E402
from database.database import Database  # noqa: E402
from database.repositories import (  # noqa: E402
    AlertRepository,
    DeviceRepository,
    DiscoveredDevice,
    PingRepository,
)
from network.arp import mac_for_ip  # noqa: E402
from network.discovery import sweep  # noqa: E402
from network.hostname import reverse  # noqa: E402
from network.icmp import ping, tcp_alive  # noqa: E402
from network.interfaces import primary_interface  # noqa: E402
from network.tools import check_ports, traceroute, wake_on_lan  # noqa: E402
from network.vendor import lookup, table_size  # noqa: E402


def check_database(tmp: Path) -> None:
    db = Database(tmp / "test.db")
    devices = DeviceRepository(db)
    pings = PingRepository(db)
    alerts = AlertRepository(db)

    device, is_new = devices.upsert(
        DiscoveredDevice(ip="192.168.1.50", mac="AA:BB:CC:11:22:33", vendor="Dell Inc",
                         hostname="desk", latency=4.0)
    )
    assert is_new, "first upsert must create"
    again, is_new = devices.upsert(DiscoveredDevice(ip="192.168.1.50", mac="aa:bb:cc:11:22:33"))
    assert not is_new and again.id == device.id, "MAC keyed upsert must dedupe"

    pings.add_batch([(device.id, 4.0, 0.0, 1, time.time()) for _ in range(10)])
    avg, loss, sent, ok = pings.stats(device.id, time.time() - 3600)
    assert sent == 10 and ok == 10 and loss == 0, (avg, loss, sent, ok)

    devices.update(device.id, label="Office PC", group_name="Lab", favorite=1)
    refreshed = devices.get(device.id)
    assert refreshed.label == "Office PC" and refreshed.favorite

    alerts.add(device.id, "offline", "warning", "test")
    assert alerts.recent(5)[0].event_type == "offline"
    assert alerts.unacknowledged_count() == 1

    csv_path = tmp / "devices.csv"
    import csv as csv_module
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv_module.DictWriter(handle, fieldnames=["ip_address", "mac_address", "label"])
        writer.writeheader()
        writer.writerow({"ip_address": "10.0.0.9", "mac_address": "11-22-33-44-55-66", "label": "Test"})
    added, merged = 0, 0
    with csv_path.open(encoding="utf-8") as handle:
        for row in csv_module.DictReader(handle):
            if devices.import_row(row):
                added += 1
            else:
                merged += 1
    assert added == 1, (added, merged)

    snapshot = evaluate(devices.all(), {}, "192.168.1.1", 120, 10)
    assert 0 <= snapshot.score <= 100
    db.close()
    print("  database      ok")
    print(f"  health        score={snapshot.score} level={snapshot.level}")


def check_network() -> None:
    interface = primary_interface()
    print(f"  interface     {interface.name if interface else 'none'} "
          f"{interface.ip + '/' + str(interface.prefix) if interface else ''}")
    if interface:
        print(f"  gateway       {interface.gateway or 'not detected'}")
        if interface.gateway:
            rtt = ping(interface.gateway, 900)
            print(f"  ping gateway  {'%.1f ms' % rtt if rtt is not None else 'no reply'}")
            mac = mac_for_ip(interface.gateway, interface.ip)
            print(f"  arp gateway   {mac or 'no arp reply'}")
            if mac:
                print(f"  vendor        {lookup(mac)}")

        base = interface.ip.rsplit(".", 1)[0]
        targets = [f"{base}.{i}" for i in range(1, 9)]
        report = sweep(targets, interface, resolve_names=True)
        print(f"  sweep         {report.found}/{len(targets)} answered in {report.duration:.1f}s "
              f"({report.method})")
        for device in report.devices[:5]:
            print(f"                {device.ip:<15} {device.mac or '—':<18} "
                  f"{(device.hostname or '')[:18]:<18} {device.vendor}")

        if report.devices:
            target = report.devices[0].ip
            print(f"  tcp check     {target}: {tcp_alive(target, (80, 443, 445), 0.3)}")


def check_tools() -> None:
    print(f"  oui table     {table_size():,} prefixes")
    print(f"  vendor lookup {lookup('F0:9F:C2:11:22:33')}")
    assert wake_on_lan("AA:BB:CC:DD:EE:FF")
    ports = check_ports("127.0.0.1", [22, 80, 443], 0.2)
    print(f"  port probe    {[(p.port, p.open) for p in ports]}")
    hops = traceroute("127.0.0.1", 3, 300)
    print(f"  traceroute    {len(hops)} hop(s)")


def main() -> int:
    print("Network Command Center self test")
    with tempfile.TemporaryDirectory() as folder:
        check_database(Path(folder))
    check_tools()
    check_network()
    print("All checks completed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
