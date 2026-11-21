# Configuration

All settings are stored in the `settings` table of
`%APPDATA%\NetworkCommandCenter\network.db` and are editable from
**Settings** in the app. They survive restarts and upgrades.

![Settings page](images/settings.png)

## Discovery

| Setting | Default | Range | Description |
| --- | --- | --- | --- |
| **Network interface** | auto-detected | any active adapter | Adapter used for scanning and probing. Changing it re-detects the subnet and gateway. |
| **Extra subnets** | *(empty)* | CIDR, range or IP list | Additional targets scanned alongside the adapter subnet. Comma separated, e.g. `10.0.0.0/24, 192.168.50.1-254`. |
| **Automatic scan every** | `60` s | 10–3600 s | Cadence of background rediscovery. |
| **Scan automatically while the app is running** | on | on/off | Enables the periodic scan timer. `F5` and **Scan now** always work. |

Discovery targets accept the same syntax as the scanner (see the
[user guide](user-guide.md#target-syntax)). A sweep is capped at 4096
addresses.

> Routed subnets are not reachable with ARP. Add them explicitly to **Extra
> subnets**; whether they answer depends on ICMP and firewall rules.

### Downstream routers

The **Downstream routers** card tracks guest Wi-Fi or second-hop routers that
sit behind the main gateway. Each row has four fields:

| Field | Example | Purpose |
| --- | --- | --- |
| **Router IP** | `192.168.1.2` | Address of the downstream router on the main LAN; it becomes the router node on the topology map. Use `0.0.0.0` when a bridged AP has no management address |
| **Name / SSID** | `KAKIMOTORS` | Label shown on the map |
| **Downstream subnet** | `192.168.2.0/24` | The router's own LAN. Added to every scan; discovered devices are nested under this router. A bare address defaults to `/24` |
| **Assigned devices** | `192.168.1.55, AA:BB:CC:DD:EE:FF` | Manual members (IP or MAC), useful in bridge/AP mode where clients share the main subnet |

Use **Add router** for a new row, **Detect from devices…** to pick a known
network-gear address, and **Remove selected** to delete a row. The same manual
assignment is available per device in **Device details → Downstream router**.

> A NAT-ed guest network usually cannot be reached from the upstream LAN, so its
> subnet scan may find nothing. The router node still appears; assign clients
> manually or rely on the guest router's DHCP/AP client list.
>
> If the downstream subnet overlaps the main LAN (for example `192.168.1.0/24`),
> the row is treated as bridge/AP mode: the main sweep already covers that range
> and only explicitly assigned devices are nested under the guest router.

The rows are stored as JSON in the `branch_routers` setting:

```json
[
  {
    "ip": "192.168.1.2",
    "label": "KAKIMOTORS",
    "subnet": "192.168.2.0/24",
    "members": ["AA:BB:CC:DD:EE:FF"]
  }
]
```

## Monitoring

| Setting | Default | Range | Description |
| --- | --- | --- | --- |
| **Ping each device every** | `2` s | 1–300 s | Default probe interval. A device can override this in its details dialog. |
| **Mark offline after** | `3` failed probes | 1–20 | Consecutive failures required before a device becomes offline. |
| **High latency above** | `120` ms | 10–5000 ms | Threshold for the chart line, sparkline colours and health findings. |
| **Packet loss alert above** | `10` % | 1–100 % | Rolling loss threshold over the last 20 probes. |
| **Start monitoring automatically** | on | on/off | Starts probing on launch. |
| **Confirm disconnects with a TCP probe** | on | on/off | Before declaring a host offline, try TCP ports `445, 22, 80` and an ARP lookup. Hosts that answer are monitored in ARP-only mode. |

### How a probe is evaluated

1. **ICMP echo** with a 900 ms timeout.
2. If ICMP fails and TCP verification is enabled, try TCP on ports
   `445, 22, 80` (350 ms per attempt).
3. If TCP also fails, look the IP up in the ARP table. A valid MAC means the
   host is alive; it is then monitored via ARP, with an ICMP retry every
   60 seconds so latency resumes when the host starts answering again.
4. Only after the configured number of consecutive failures does the status
   change to offline and an alert fire.

## Notifications

| Setting | Default | Description |
| --- | --- | --- |
| **Show desktop notifications** | on | Master switch for tray balloons. |
| **Play a sound with notifications** | on | Plays the system notification sound. |
| **Notify when a new device appears** | on | Fires on first discovery of a device. |
| **Notify about high latency and packet loss** | off | Opt-in to noisy-but-useful performance alerts. |
| **Quiet hours** | off | Suppresses notification display during the window. |
| **Quiet start / end** | `23:00` / `07:00` | Window boundaries; supports windows that cross midnight. |

Alerts are still recorded in the event history during quiet hours — only the
desktop notification is suppressed. Disconnect/reconnect events are recorded
but never open a popup. The first 12 seconds after launch are notification
silent, which prevents a burst of balloons while discovery and monitoring
settle.

## Data

| Setting | Default | Range | Description |
| --- | --- | --- | --- |
| **Keep monitoring history** | `30` days | 1–3650 days | Measurements older than this are pruned automatically (checked at most once per day). |
| **Export CSV** | — | — | Writes one row per device (metadata only, no measurements). |
| **Export JSON** | — | — | Writes device metadata plus a snapshot of settings. |
| **Import devices** | — | `.csv` / `.json` | Adds new devices and merges existing ones by MAC (or `ip:` identity). |
| **Prune old history** | — | — | Forces the retention job immediately. |
| **Clear monitoring history** | — | — | Deletes all `ping_history` rows; devices and alerts remain. |
| **Clear device list** | — | — | Deletes devices, their measurements and alert history; optionally starts a fresh scan. |
| **Open data folder** | — | — | Opens `%APPDATA%\NetworkCommandCenter`. |

### Export formats

**CSV** columns:

```
ip_address, mac_address, hostname, manufacturer, device_type, label,
description, group_name, tags, favorite, monitored, status, first_seen, last_seen
```

**JSON** shape:

```json
{
  "app": "Network Command Center",
  "version": 1,
  "exported": "2026-11-14T08:47:33",
  "settings": { "ping_interval": "2", "...": "..." },
  "devices": [
    {
      "ip_address": "192.168.1.20",
      "mac_address": "A4:5E:60:11:22:33",
      "label": "Office printer",
      "group_name": "Office",
      "tags": "printer,floor-2",
      "favorite": 1,
      "monitored": 1
    }
  ]
}
```

Import accepts either the JSON object above or a bare list of device
dictionaries. Settings in an imported JSON are **not** applied. Identity is
resolved in this order: `mac_address`, then `ip:<ip_address>`.

## Per-device overrides

The device details dialog stores additional fields directly on the device row:

| Field | Effect |
| --- | --- |
| `label` | Display name, takes precedence over hostname and manufacturer |
| `device_type` | Category used by the health engine (e.g. `Network gear`, `NAS`) |
| `group_name` | Powers the group filter |
| `tags` | Free-form labels, searchable |
| `description` | Notes shown in details and tooltips |
| `favorite` | Pins the device in the favourites filter and raises severity |
| `monitored` | Excludes the device from probes, health scoring and alerts |
| `ping_interval` | Per-device probe cadence, overriding the global default (`0` = global) |

## Internal settings

These keys exist in the settings table and are managed by the application;
they are listed for completeness and support.

| Key | Default | Purpose |
| --- | --- | --- |
| `topology_positions` | `{}` | JSON map of node key → `[x, y]` for dragged topology nodes |
| `last_interface` | `""` | Adapter name restored on the next launch |
| `start_minimized` | `0` | Reserved for launching hidden to the tray |

Resetting every value to its default is available through **Restore
defaults** at the bottom of the Settings page.

## Tuning constants (developer)

Values that are deliberately not exposed in the UI live in
[`config.py`](../config.py):

| Constant | Value | Why |
| --- | --- | --- |
| `PING_TIMEOUT_MS` | 900 | Balance between accuracy and sweep time |
| `PROBE_WORKERS` | 64 | Bounded pool for monitoring probes |
| `DISCOVERY_WORKERS` | 192 | Higher concurrency for short sweep probes |
| `TCP_FALLBACK_PORTS` | 445, 22, 80, 443, 3389, 8080 | Common services used for liveness checks |
| `TCP_FALLBACK_TIMEOUT` | 0.35 s | Keeps fallback checks cheap |
| `MIN_OFFLINE_THRESHOLD` / `MAX_OFFLINE_THRESHOLD` | 1 / 20 | Bounds enforced by the UI |

Change these only when you understand the effect on scan duration and CPU
load; see [Development](development.md) for the test workflow.
