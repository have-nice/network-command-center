# User guide

This guide walks through every screen of Network Command Center and the
workflows it supports. For installation and build instructions see
[Development](development.md); for every setting and its default see
[Configuration](configuration.md).

## Getting started

### Requirements

- Windows 10 or 11 (x64)
- Python 3.10 or newer (developed against 3.15) if you run from source
- No administrator rights, Npcap or packet capture driver required

### Install and launch

```bat
python -m pip install -r requirements.txt
python main.py
```

Or double-click `dist\NetworkCommandCenter\NetworkCommandCenter.exe` if a
packaged build already exists.

### First launch

1. The app picks the active network adapter and shows it in the dashboard's
   **This computer** card.
2. It scans the adapter's subnet automatically (unless **Scan automatically
   while the app is running** is disabled).
3. Discovered devices appear on the **Devices** page; monitoring begins and
   the dashboard starts filling in within a few seconds.

Closing the window minimises the app to the notification area. It keeps
monitoring in the background until you quit from the tray menu or press
`Ctrl+Q`.

## The main window

The left sidebar switches between six pages:

| Page | Purpose |
| --- | --- |
| **Overview** | Health banner, counters, network latency chart, adapter, recent events |
| **Devices** | Searchable, sortable live table of every known device |
| **Topology** | Interactive logical map of the network |
| **Alerts & events** | Event history with filters and acknowledgement |
| **Scanner** | Targeted sweeps plus traceroute, port checks and Wake-on-LAN |
| **Settings** | Configuration, import/export and data maintenance |

The header is always visible:

- **Scan now** runs a discovery sweep immediately (`F5`).
- **Pause / Resume** stops or restarts monitoring without quitting. Paused
  state is reflected on the dashboard.
- **Alerts** opens the event history and shows the unread count.
- The status bar reports the active adapter, monitoring state, device counts
  and the last activity message.

## Overview (dashboard)

![Dashboard](images/dashboard.png)

The dashboard answers "is the network OK right now?" at a glance.

- **Health banner** — coloured by score: healthy, degraded or critical. It
  states the headline and the most important findings, for example
  *Default gateway is unreachable* or *Widespread outage: 4 devices offline*.
- **Stat cards** — total known devices, currently online, currently offline
  and average latency across online devices.
- **Network latency** — average response time for the last hour, with a
  dashed line at the configured high-latency threshold.
- **This computer** — adapter name, local IP/CIDR, default gateway and MAC.
- **Recent activity** — the newest events; **View all** opens the alerts page.
- **Slowest devices** — the online devices with the highest current latency.

Use **Scan now** to rediscover, or **Settings** to change cadence.

## Devices

![Devices](images/devices.png)

The device table is the operational heart of the app. Each row shows:

| Column | Meaning |
| --- | --- |
| **Status** | Online, offline or unknown, with a coloured pill |
| **Device** | Custom name, falling back to hostname, manufacturer or IP |
| **IP address** | Current IPv4 address |
| **MAC address** | Hardware address used as the stable identity |
| **Manufacturer** | IEEE OUI lookup, or "Private (random MAC)" |
| **Type** | Inferred category such as Network gear, Phone, Printer, Computer, Smart device, NAS |
| **Trend** | Latency sparkline; turns amber/red as latency rises |
| **Latency** | Most recent successful round-trip time |
| **Loss** | Rolling packet loss over the last 20 probes |
| **Last seen** | Human-readable age of the last successful contact |

### Finding devices

- Type in the search box to match name, IP, MAC, manufacturer, hostname,
  group, tags or type.
- Filter by **status** (online / offline / unknown) and by **group**.
- Tick **Favorites** to show only starred devices.
- Click a column header to sort. IP addresses sort numerically, not as text.

### Actions

Select a row and use the toolbar **Ping now**, or right-click for the full
menu:

| Action | Effect |
| --- | --- |
| **Open details** | Opens the device details dialog (same as double-click) |
| **Ping now** | Sends one immediate probe |
| **Traceroute** | Opens the scanner's traceroute tab pre-filled with the IP |
| **Check open ports** | Opens the port checker pre-filled with the IP |
| **Wake on LAN** | Sends a magic packet to the device's MAC |
| **Add / remove favourite** | Pins the device in the favourites filter |
| **Start / stop monitoring** | Excludes the device from probes and alerts |
| **Refresh information** | Re-resolves hostname or re-runs the vendor lookup |
| **Remove device** | Deletes the device and its history |

## Device details

![Device details](images/details.png)

Double-click any device (or choose **Open details**) to see everything known
about it.

- **Latency history** — switch between the last 15 minutes, 1 hour and
  24 hours. The dashed line marks the high-latency threshold. Summary stats
  show average latency, packet loss and 24-hour online uptime **in hours**
  (estimated from successful probes).
- **Identity** — IP, MAC, MAC type (hardware or randomised), device name,
  manufacturer, first seen, last seen and current status.
- **Organise** — edit the display name, type, group, tags, per-device ping
  interval (0 = use the global setting), monitoring state and free-form notes.
  **Downstream router** places the device under a configured guest/second-hop
  router on the topology map. **Save** applies changes, **Revert** restores the
  stored values.
- **Actions** — Ping, Resolve name, Wake, Traceroute and Ports run without
  blocking the UI; output appears in **Tool output** below the chart.
  **Resolve name** retries reverse DNS, NetBIOS, mDNS and SNMP `sysName`.
- The star button in the dialog header toggles favourite status.

## Topology

![Topology](images/topology.png)

The map draws an inferred hierarchy: **Internet → routers → switches / subnet
branches → end devices**. It is not a physical switch-port diagram.

- Routers are the gateway plus any additional device that looks like a router.
- Each subnet becomes a branch. If a switch or access point is identified in
  that subnet it becomes the branch node; otherwise a dashed segment node is
  shown. Devices are grouped under their branch.
- **Downstream / guest routers** configured in Settings get their own violet,
  ringed node between the main router and their clients. Enter the router's
  address on the main LAN plus its own LAN subnet (for example `192.168.2.0/24`);
  that subnet is scanned with every discovery sweep and its devices are nested
  under the guest router. The subnet must be reachable from this PC — a NAT-ed
  guest network normally is not.
- If the guest router runs in **bridge/AP mode**, its clients share the main
  subnet and cannot be attributed automatically. Use **Device details →
  Downstream router** (or right-click a device → **Downstream router**) to
  assign individual devices, or list their IPs/MACs in the router row under
  **Assigned devices** in Settings. If the AP has no management address, enter
  `0.0.0.0` as the router IP.
- Nodes are coloured by status; offline links are dashed.
- **Cyan** device names/rings mark computers. **Violet** MAC text/arcs mark
  randomised (locally administered) MAC addresses; violet rings mark guest
  routers.
- **Drag** a node to reposition it; positions are saved automatically.
- **Scroll** to zoom, drag the background to pan.
- Click a node to select it and open details. Selecting a segment node shows
  how many devices it contains.
- **Fit** re-enables automatic fitting, which also applies on window resize.
- **Auto arrange** clears saved positions and returns to the automatic layout.

Because switch-port tables are not visible without SNMP/LLDP, the branch
structure is a best-effort inference from subnet, device type, vendor and
hostname.

## Alerts & events

![Alerts](images/alerts.png)

Every meaningful transition becomes an event: device offline, device online,
new device, high latency, packet loss, network health changes and scans.

- Filter by **Unread only**, **severity** (critical / warning / info) and
  **event type**.
- **Acknowledge** marks one selected event as read; **Acknowledge all**
  clears the unread badge.
- **Clear history** deletes the stored event list (devices and measurements
  are untouched).
- The badge in the header and on the dashboard shows the unread count.

Notifications are delivered through the system tray. Severity controls the
icon; **Settings → Notifications** controls sound, event types and quiet
hours.

## Scanner

![Scanner](images/scanner.png)

The scanner runs one-off operations without changing monitoring settings.

### Target syntax

The target box accepts a space-, comma- or semicolon-separated list of:

| Form | Example |
| --- | --- |
| CIDR subnet | `192.168.1.0/24` |
| Full range | `192.168.1.10-192.168.1.60` |
| Short range (last octet) | `192.168.1.10-60` |
| Single address | `10.0.0.5` |

A single operation is capped at 4096 addresses. The field is pre-filled with
the active adapter's subnet plus any extra subnets and downstream router
subnets from Settings.

Press **Scan** to sweep; the progress bar and label show the current phase and
host count. Results list IP, MAC, manufacturer, hostname and RTT. Selecting a
result and choosing **Open device** (or double-clicking) jumps to the matching
known device. **Cancel** stops a running sweep.

### Traceroute tab

Enter a hostname or IP and run a trace. Each hop is shown with TTL, address,
RTT and reverse-DNS name. Traces run in a background worker, so the interface
stays responsive.

### Ports tab

Enter a host and a comma-separated port list (default
`22, 80, 135, 139, 443, 445, 3389, 8080, 9100`). Results show port, service
name and state. Open ports are listed first; if none are open, the table says
so explicitly.

### Wake-on-LAN tab

Enter a MAC address (for example `A4:5E:60:11:22:33`) and send a magic packet
to the adapter's broadcast address. The target must have Wake-on-LAN enabled
in its BIOS/firmware and network adapter settings.

## Tray behaviour and notifications

The tray icon provides:

- **Open dashboard**
- **Scan now**
- **Pause / resume monitoring**
- **Quit**

Left-click or double-click the icon restores the window. The first time you
close the window, a one-time notification explains that the app is still
running.

Desktop notifications are raised for new devices, high latency, packet loss
and health changes, subject to the notification and quiet-hours settings.
Disconnects and reconnects are still written to **Alerts & events** but do not
open a desktop popup. Notifications are also suppressed for the first seconds
after launch so a scan cannot produce a burst of balloons.

## Keyboard shortcuts

| Shortcut | Action |
| --- | --- |
| `F5` | Scan now |
| `Ctrl+F` | Focus the device search box |
| `Ctrl+1` | Overview |
| `Ctrl+2` | Devices |
| `Ctrl+3` | Topology |
| `Ctrl+4` | Alerts & events |
| `Ctrl+5` | Scanner |
| `Ctrl+6` | Settings |
| `Ctrl+Q` | Quit the application |

## Where your data lives

| Item | Location |
| --- | --- |
| Database (devices, measurements, alerts, settings) | `%APPDATA%\NetworkCommandCenter\network.db` |
| Log | `%APPDATA%\NetworkCommandCenter\app.log` |
| Bundled OUI table | `resources\oui\oui.csv` next to the app |

The database uses SQLite in WAL mode. Settings → **Open data folder** opens
the directory; **Clear monitoring history** deletes measurements but keeps
devices; **Clear device list** removes devices, measurements and alert history
and offers to start a fresh scan. Deleting `network.db` while the app is
closed gives a completely clean slate.

## Limitations to keep in mind

- Discovery uses ARP, so it only sees the local Layer 2 segment. Add routed
  subnets under **Settings → Extra subnets**, and expect firewalls to limit
  what is visible.
- A device that blocks ICMP is confirmed over TCP/ARP and then monitored via
  ARP; its latency column shows `—` because ARP does not measure round-trip
  time.
- Manufacturer names come from MAC prefixes; randomised MACs are labelled
  **Private (random MAC)** and highlighted in violet.
- Device names are best effort: reverse DNS, NetBIOS, mDNS and SNMP `sysName`.
  A host may expose none of them, in which case the IP remains the name.
- The first minute of chart data is sparse because samples are flushed to
  SQLite every five seconds.
- Topology branches are inferred from subnets and device hints, not from
  switch port tables.
- Wake-on-LAN depends on target hardware configuration.

For fixes and diagnostics, continue with [Troubleshooting](troubleshooting.md).
