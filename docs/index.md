# Network Command Center — Documentation

Network Command Center is a Windows desktop application that discovers the
devices on your local network, monitors them continuously, charts their
latency, and tells you when something goes offline. It is built with Python,
PySide6 and SQLite, and is designed to feel like a small, self-hosted version
of PRTG or Advanced IP Scanner.

![Dashboard overview](images/dashboard.png)

## Documentation map

| Guide | What it covers |
| --- | --- |
| [User guide](user-guide.md) | Every screen, everyday workflows, tray behaviour, shortcuts |
| [Configuration](configuration.md) | All settings, defaults, valid ranges, imports and exports |
| [Architecture](architecture.md) | Layers, threads, discovery and probe pipelines, database schema |
| [Development](development.md) | Local setup, tests, screenshots, packaging, extension points |
| [Troubleshooting](troubleshooting.md) | Common problems, diagnostics, log locations |

## At a glance

| | |
| --- | --- |
| **Platform** | Windows 10 / 11 (x64) |
| **Runtime** | Python 3.10+ (developed on 3.15), PySide6 6.6+ (tested with 6.12) |
| **Storage** | SQLite in WAL mode, no server required |
| **Privileges** | None — discovery uses the Windows `SendARP` API, not Npcap |
| **Data folder** | `%APPDATA%\NetworkCommandCenter\` |
| **Packaging** | PyInstaller (`build.bat`) produces a standalone folder |

## What it does

- **Discovers** the LAN with an ARP sweep (fast, admin-free), falls back to
  ICMP for routed subnets, then resolves names through reverse DNS, NetBIOS,
  mDNS and SNMP `sysName`, plus IEEE OUI manufacturer names.
- **Monitors** every device on its own cadence with a bounded thread pool.
  ICMP failures are re-checked over TCP and ARP before a device is declared
  offline, so ICMP-blocking smart-home gear does not flap.
- **Explains** the network with a health engine that distinguishes a single
  offline printer from a gateway failure or a widespread outage.
- **Visualises** latency history (15 min / 1 h / 24 h), sparklines per device,
  and an interactive logical topology map.
- **Alerts** through the system tray with severity, sound, quiet hours,
  acknowledgement and full history.
- **Operates** with traceroute, port checks, Wake-on-LAN, device naming,
  groups, tags, favourites and per-device ping intervals.

## First run

```bat
git clone https://github.com/have-nice/network-command-center.git
cd network-command-center
python -m pip install -r requirements.txt
python main.py
```

On first launch the app detects the active adapter, scans its subnet and
starts monitoring. Devices appear on the **Devices** page with IP, MAC,
manufacturer and live latency.

> The repository is private. If `git clone` asks for credentials, sign in with
> a GitHub account that has access, or use a personal access token.

## Quick links

- **Scan now:** `F5`, the **Scan now** button on the dashboard, or the tray menu
- **Find a device:** `Ctrl+F`
- **Jump to a page:** `Ctrl+1` … `Ctrl+6`
- **Quit completely:** `Ctrl+Q` (closing the window only hides it to the tray)
- **Log file:** `%APPDATA%\NetworkCommandCenter\app.log`

## Known limitations

- ARP discovery only reaches the local Layer 2 segment. Routed subnets need
  ICMP cooperation or an explicit extra subnet in Settings.
- The topology is **inferred** (Internet → routers → downstream/guest router →
  switch/subnet branches → devices), not a physical switch-port map. Physical
  accuracy would require SNMP/LLDP.
- Clients behind a guest router are visible only when its LAN subnet is
  reachable, or when you assign them manually (bridge/AP mode).
- Devices that block ICMP are monitored over ARP and show `—` for latency
  while their online/offline status remains accurate.
- Charts are sparse during the first minute because ping results are written
  in batches every five seconds.
- Wake-on-LAN requires the target to have WoL enabled in firmware and adapter
  settings.

See [Troubleshooting](troubleshooting.md) if something does not behave as
described here.
