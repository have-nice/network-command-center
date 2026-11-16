# Network Command Center

A Windows desktop network monitor: it discovers the LAN, keeps pinging every
device, charts latency, maps the network and tells you the moment something
disconnects — designed to feel like a small version of PRTG or Advanced IP
Scanner but with your own interface.

Built with Python + PySide6 + SQLite: modular engines, background workers and
batched database writes keep the interface responsive on busy networks.

## Features

**Discovery**
- ARP sweep of the local subnet using the Windows `SendARP` API — **no
  administrator rights and no Npcap required**
- Falls back to ICMP sweeping for hosts on routed subnets
- Reverse DNS, NetBIOS computer names, mDNS phone names and SNMP `sysName`
  for printers/network gear, plus IEEE OUI manufacturer lookup (40k prefixes bundled)
- Extra subnets / custom ranges (`192.168.1.0/24`, `10.0.0.5-60`, single IPs)
- Downstream/guest router definitions add their LAN subnet to every scan
- Periodic automatic rescans; new devices are announced
- Settings → **Clear device list** removes devices and history for a fresh scan

**Monitoring**
- Continuous per-device pinging with configurable interval
- Online/offline detection after N consecutive failures (no single-packet panic)
- ICMP-blocked devices are confirmed over TCP or ARP before being declared
  offline, and are then monitored via ARP so smart-home gear does not flap
- Latency, rolling packet loss, latency trend, last-seen timestamps
- Global pause/resume

**Insight**
- Network Health Engine: scores the network and explains incidents
  (gateway down, widespread outage, latency degradation, packet loss)
- Latency charts (network average and per-device, 15 min / 1 h / 24 h)
- Device history retained for 30 days by default, pruned automatically

**Topology**
- Interactive inferred map: Internet → router → downstream/guest router → switch / subnet branch → devices
- A branch is an identifiable switch/access point or a dashed synthetic subnet node
- Configure downstream/guest routers (router IP + their LAN subnet) to discover and nest their clients
- Assign clients manually from Device details when the guest router runs in bridge/AP mode
- Zoom, pan, drag nodes (positions are remembered), click for details
- Colour-coded state, PC names in cyan, randomised MACs in violet, guest routers ringed in violet
- Offline links dashed; clear "inferred, not physical" note

**Alerts**
- Tray notifications with sound, severity levels, quiet hours
- Offline / reconnect / new device / high latency / packet loss events
- Disconnects and reconnects stay in the event history without opening a popup
- Desktop popups are suppressed for the first seconds after launch
- Acknowledge individually or all, full event history

**Operations**
- Traceroute, port checks, Wake-on-LAN
- Device naming, groups, tags, favourites, per-device ping interval, notes
- Device details show 24-hour online uptime in hours, not a percentage
- CSV and JSON export, CSV/JSON import

## Documentation

![Network Command Center dashboard](docs/images/dashboard.png)

| Guide | Contents |
| --- | --- |
| [Documentation home](docs/index.md) | Overview, data locations, known limitations |
| [User guide](docs/user-guide.md) | Every screen, workflows, tray behaviour, shortcuts |
| [Configuration](docs/configuration.md) | Settings, defaults, ranges, import/export formats |
| [Architecture](docs/architecture.md) | Threading model, discovery/monitor pipelines, schema |
| [Development](docs/development.md) | Setup, tests, screenshots, packaging, extension points |
| [Troubleshooting](docs/troubleshooting.md) | Diagnostics and fixes for common problems |

## Quick start

```bat
python -m pip install -r requirements.txt
python main.py
```

Requires Windows 10/11 and Python 3.10+ (tested on 3.15 with PySide6 6.12).

First launch:
1. The app detects your active adapter and scans the local subnet.
2. Devices appear with IP, MAC and manufacturer.
3. Monitoring starts automatically and the dashboard fills in.

## Keyboard shortcuts

| Shortcut | Action |
| --- | --- |
| `F5` | Scan now |
| `Ctrl+F` | Search devices |
| `Ctrl+1` … `Ctrl+6` | Jump to a page |
| `Ctrl+Q` | Quit |

Closing the window keeps the app running in the notification area; quit from
the tray menu or `Ctrl+Q`.

## Where data lives

| Item | Location |
| --- | --- |
| Database (devices, history, alerts, settings) | `%APPDATA%\NetworkCommandCenter\network.db` |
| Log | `%APPDATA%\NetworkCommandCenter\app.log` |
| OUI table | `resources/oui/oui.csv` |

The database is SQLite (WAL mode). Delete `network.db` for a clean slate, or
use Settings → **Clear device list** (devices, ping history and alerts) followed
by a fresh scan.

## Project layout

```
network-command-center/
├── main.py                  entry point, logging, crash handler
├── config.py                paths, defaults, tuning constants
├── core/
│   ├── controller.py        owns state, services and event flow
│   ├── branches.py          downstream / guest router definitions
│   ├── health.py            Network Health Engine
│   └── topology.py          inferred layout for the map
├── database/
│   ├── database.py          schema, connection, settings, pruning
│   └── repositories.py      device / ping / alert data access
├── network/
│   ├── icmp.py              IcmpSendEcho + TCP probes via Win32 API
│   ├── arp.py               SendARP lookups and neighbour cache
│   ├── discovery.py         sweep: ARP → ICMP → reverse DNS → OUI
│   ├── interfaces.py        adapters, gateways, subnet/target parsing
│   ├── vendor.py            IEEE OUI manufacturer lookup
│   ├── hostname.py          reverse DNS with a time budget
│   ├── names.py             NetBIOS / mDNS / SNMP name resolution
│   └── tools.py             Wake-on-LAN, traceroute, port checks
├── services/
│   ├── monitor_service.py   QThread scheduler + probe pool + batch writer
│   ├── discovery_service.py QThread wrapper around a sweep
│   └── tasks.py             generic background function runner
├── ui/
│   ├── main_window.py       shell, navigation, tray, notifications
│   ├── dashboard.py         health banner, counters, charts, activity
│   ├── devices.py           live device table with filters and actions
│   ├── device_details.py    per-device chart, metadata editor, tools
│   ├── topology.py          hand painted map with zoom / pan / drag
│   ├── alerts.py            event history
│   ├── scanner.py           target sweep + tools
│   ├── settings.py          configuration and data management
│   ├── models.py            table model, filters, delegates
│   ├── widgets.py           cards, sparklines, charts, badges
│   └── theme.py             palette, fonts, stylesheet, app icon
├── resources/oui/oui.csv    40k manufacturer prefixes
├── docs/                    user guide, configuration, architecture, development
└── tools/                   selftest, GUI smoke test, screenshots, icon + OUI builders
```

## How it works

```
Interface detected ─► Discovery sweep (ARP/ICMP/DNS/NetBIOS/mDNS/OUI)
                        │
                        ▼
                  SQLite devices  ◄──── periodic rescans
                        │
                        ▼
             MonitorEngine (QThread, 64 probe workers)
               ├── ICMP echo (IcmpSendEcho)
               ├── TCP/ARP verification when ICMP fails
               └── batched ping_history writes (every 5 s)
                        │
                        ▼
        Controller: status transitions ─► alerts ─► tray + sound
                        │
                        ▼
        Dashboard / device table / topology / health engine
```

Design rules kept from the plan:

- the UI never scans or pings; all network work happens off the GUI thread
- a bounded worker pool instead of a thread per device
- batched database writes from a single writer
- MAC (not IP) is the device identity, so DHCP changes do not duplicate rows
- offline threshold prevents false alarms from one lost packet

## Testing

```bat
python tools\selftest.py     :: database, ARP, ICMP, vendor, tools
python tools\smoke_gui.py    :: builds every page headlessly and scans
python tools\screenshots.py  :: renders every page to tools\shots for review
```

## Packaging

```bat
build.bat
```

Produces `dist\NetworkCommandCenter\NetworkCommandCenter.exe` (PyInstaller,
windowed, resources bundled). Run `python tools\make_icon.py` first if you want
to refresh `icon.ico`.

To build the Windows setup program (per-user install, Start-menu entry,
optional desktop shortcut and uninstaller):

```bat
build_installer.bat
```

The script packages the app and then compiles `installer.iss` with Inno Setup 6.
The result is `dist\installer\NetworkCommandCenter-Setup-<version>.exe`. If Inno
Setup is missing, install it with:

```bat
winget install --id JRSoftware.InnoSetup -e
```

## Notes and limitations

- ARP discovery only sees the local Layer 2 segment. Routed subnets need ICMP
  (and the firewall's cooperation) or an explicit subnet entry in Settings.
- Manufacturer comes from the MAC prefix; randomised/private MACs show as
  "Private (random MAC)" and are highlighted in violet. Locally administered
  MACs also receive a violet arc on the topology map.
- The topology is a logical, inferred map. It groups devices by subnet and
  places identifiable routers/switches between the Internet and end devices.
  Switch-port level accuracy would need SNMP/LLDP from managed switches.
- Clients behind a second router are only visible when its LAN subnet is
  reachable from this PC. A NAT-ed guest network is normally not reachable; in
  bridge/AP mode the clients share the main subnet, so assign them to the
  guest router from **Device details → Downstream router** or in Settings.
  Use `0.0.0.0` as the router IP when a bridged AP has no management address.
- Wake-on-LAN must be enabled in the target's BIOS and adapter settings.
- Devices that block ICMP are monitored via ARP, so their latency column shows
  "—" while their status stays accurate.
