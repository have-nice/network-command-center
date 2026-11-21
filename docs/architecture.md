# Architecture

Network Command Center is a single-process PySide6 desktop application. A
central controller owns application state, two long-lived worker threads do
all network I/O, and the GUI only renders snapshots and reacts to signals.

## Layer overview

```mermaid
flowchart TD
    subgraph UI["ui/ — Qt main thread"]
        MW[MainWindow<br/>nav, header, tray] --> DB[Dashboard]
        MW --> DV[Devices + details]
        MW --> TP[Topology]
        MW --> AL[Alerts]
        MW --> SC[Scanner]
        MW --> ST[Settings]
    end

    subgraph CORE["core/ — orchestration (main thread)"]
        C[Controller<br/>state · signals · alerts] --> H[Health engine]
        C --> T[Topology layout]
    end

    subgraph SVC["services/ — worker threads"]
        M[MonitorEngine<br/>QThread + pool]
        D[DiscoveryWorker<br/>QThread]
        F[FunctionWorker<br/>ad-hoc tools]
    end

    subgraph NET["network/ — Windows I/O"]
        I[icmp.py<br/>IcmpSendEcho · TCP]
        A[arp.py<br/>SendARP · cache]
        DS[discovery.py<br/>sweep pipeline]
        IF[interfaces.py<br/>adapters · targets]
        V[vendor.py · hostname.py · names.py]
        TL[tools.py<br/>WoL · trace · ports]
    end

    DB[(SQLite<br/>WAL)] 

    UI --> C
    C --> M
    C --> D
    SC --> F
    M --> I
    M --> A
    D --> DS
    DS --> A
    DS --> I
    DS --> V
    DS --> IF
    F --> TL
    C --> DB
    M --> DB
```

| Package | Responsibility |
| --- | --- |
| `ui/` | Widgets, pages, models, painting, theme. No network calls. |
| `core/` | `Controller` (state and signal hub), downstream router definitions, health scoring, topology layout. |
| `services/` | Thread wrappers: continuous monitor, discovery sweep, generic background functions. |
| `network/` | Win32 ICMP/ARP bindings, discovery pipeline, adapter discovery, vendor/hostname/NetBIOS/mDNS/SNMP lookup, operational tools. |
| `database/` | SQLite schema, thread-safe connection, repositories, settings, pruning. |

## Threading model

```mermaid
sequenceDiagram
    participant GUI as Qt main thread
    participant C as Controller
    participant M as MonitorEngine (QThread)
    participant P as Probe pool (64)
    participant DB as SQLite

    GUI->>C: start()
    C->>M: start()
    loop every 200 ms
        M->>P: submit due probes
        P-->>M: ProbeOutcome
        M-->>C: statuses / probes signals
        C-->>GUI: devices_changed / alerts
    end
    loop every 5 s or 400 rows
        M->>DB: executemany(ping_history)
    end
```

- **Qt main thread** — all widget access, painting, timers and signal slots.
  It never performs a network request, DNS lookup or SQLite write on the
  critical path.
- **`MonitorEngine` (`QThread`)** — computes which devices are due, submits
  probes to a bounded `ThreadPoolExecutor` (`PROBE_WORKERS = 64`), aggregates
  outcomes, emits batched signals (`EMIT_INTERVAL = 0.2 s`), and flushes
  measurements to SQLite every 5 seconds or 400 rows.
- **`DiscoveryWorker` (`QThread`)** — runs one sweep with its own pool
  (`DISCOVERY_WORKERS = 192`). Progress is emitted as `(done, total, phase)`
  and cancellation uses a `threading.Event`.
- **`FunctionWorker`** — generic `QThread` used by the scanner and device
  details for traceroute, port checks and Wake-on-LAN.
- **SQLite** — one connection with `check_same_thread=False`, guarded by an
  `RLock`. WAL mode plus `synchronous=NORMAL` keeps batched writes cheap
  while allowing reads from other threads.

### Why batched writes

A 100-device LAN probed every 2 seconds produces 50 rows/s. Writing each row
individually would dominate runtime and cause UI jank. The monitor buffers
rows and writes them with one transaction, so cost stays roughly constant.
The visible trade-off is that charts may be up to five seconds behind and are
sparse during the first minute.

## Discovery pipeline

`network/discovery.py::sweep()` runs in this order:

1. **Normalise targets** — deduplicate the list (adapter subnet, extra
   subnets, or a manual scanner target).
2. **ARP sweep** — call `SendARP` for every address in parallel. ARP works
   without administrator rights and succeeds on hosts whose firewall drops
   ICMP.
3. **Merge the ARP cache** — the Windows neighbour table can reveal hosts
   that did not answer the active sweep.
4. **ICMP probe** — ping every ARP hit to collect latency and catch routed
   hosts that do not appear in ARP.
5. **Resolve names** — try NetBIOS, reverse DNS and mDNS with a time budget,
   plus SNMP `sysName` for printers/network gear, then look up the OUI prefix
   in the bundled IEEE table.
6. **Report** — return `ScanReport(devices, duration, method, arp_hits,
   icmp_hits, cancelled, error)`.

Each `DiscoveredDevice` carries `ip`, `mac`, `vendor`, `hostname`, `latency`
and `source` (`arp`, `icmp` or `cache`). The controller upserts it through
`DeviceRepository`:

- **Identity is the MAC address** (`mac`), falling back to `ip:<address>`
  when no MAC is known. A DHCP lease change therefore updates the existing
  row instead of creating a duplicate.
- An IP-only record can be adopted by a MAC later, but a different MAC on the
  same IP is treated as a new device.
- User metadata (label, group, tags, notes) is never overwritten by a scan.

## Monitoring engine

`MonitorEngine` keeps a `ProbeTarget` and `_State` per device. State tracks
consecutive failures, current status, last latency, a 20-sample loss window,
the next due time and whether the host is in ARP-only mode.

### Probe decision

```mermaid
flowchart LR
    S[Due probe] --> ICMP{ICMP reply?}
    ICMP -->|yes| OK[online · latency]
    ICMP -->|no| VERIFY{verify_offline_tcp?}
    VERIFY -->|no| FAIL[failure++]
    VERIFY -->|yes| TCP{TCP 445/22/80?}
    TCP -->|yes| OKARP[online · no latency]
    TCP -->|no| ARP{ARP entry?}
    ARP -->|yes| ARPONLY[online · ARP-only mode]
    ARP -->|no| FAIL
    FAIL --> N{threshold reached?}
    N -->|yes| OFF[offline · alert]
    N -->|no| WAIT[stay online / unknown]
```

- ARP-only hosts skip ICMP between periodic retries (every 60 seconds) to
  avoid a guaranteed timeout on every cycle. If ICMP succeeds, the host
  returns to normal latency measurement.
- A device is only marked offline after `offline_threshold` consecutive
  failures, preventing a single dropped packet from generating an alert.
- Status transitions are emitted as `StatusUpdate`; the controller converts
  them into alert-history entries and health recalculations. Only new-device
  and network-quality events also request a desktop notification.
- Manual **Ping now** goes through `Controller.ping_once()` and does not alter
  the monitoring cadence.

## Controller

`core/controller.py` is the application's spine. It owns:

- the in-memory `devices` map and per-device `RuntimeState` (status, latency,
  loss, sparkline);
- repositories for devices, ping history and alerts;
- the monitor and discovery workers, and the scan timer;
- settings (loaded from SQLite, clamped through `config.clamp_setting`);
- the health snapshot and alert deduplication;
- import/export and pruning.

Public Qt signals include `devices_changed`, `scan_started`,
`scan_progress`, `scan_finished`, `alerts_changed`, `settings_changed`,
`interface_changed`, `activity` and `notify(title, message, severity)`.
Widgets connect to these signals; they do not call services directly.

### Alerting rules

- Alerts are deduplicated per `(device_id, event_type)` with a cooldown so a
  flapping device does not flood the history.
- Quiet hours suppress desktop notifications but still record events.
- Acknowledge state lives in the `alerts` table and drives the unread badges.
- Health findings are separate from device alerts: they describe aggregate
  conditions such as gateway loss or a widespread outage.

## Health engine

`core/health.py::evaluate()` starts at a score of 100 and subtracts:

| Condition | Penalty |
| --- | --- |
| Gateway unreachable | −45 |
| Widespread outage (≥30% of known devices, minimum 3) | −10 to −35 |
| Individual offline devices (non-widespread) | up to −20 |
| Average latency > 1.6 × threshold | −12 |
| Average latency > threshold | −6 |
| Average packet loss > threshold | −8 |

Scores map to levels: **healthy** ≥ 85, **degraded** ≥ 55, otherwise
**critical**. Findings are sorted critical → warning → info and rendered as
the dashboard banner. The engine treats a router or NAS as a more serious
loss than an unknown client, and it prefers a single "widespread outage"
finding over listing every device individually.

## Topology layout

`core/topology.py::build_nodes()` produces a deterministic inferred hierarchy:

1. An **Internet** node at the top centre.
2. **Routers** below it: the gateway matched by the adapter's default gateway
   IP, plus any additional device classified as a router.
3. **Downstream / guest routers** (configured in Settings) below the primary
   router. Their clients come from the router's scanned LAN subnet or from
   manual IP/MAC assignments; a synthetic subnet node groups them.
4. **Branches** below each router: an identifiable switch/access point, or a
   dashed synthetic subnet node. Devices are grouped by subnet (`/24` unless
   the adapter prefix is known).
5. **End devices** below their branch.

Every node carries a `parent` key, so the painter draws the actual parent/child
links instead of a single gateway hub. PC, randomised-MAC and guest-router
flags travel with the node for the cyan/violet styling. `ui/topology.py` paints
the map by hand (no graphing dependency), supports zoom, pan and node dragging,
trims link lines at node outlines, and persists positions as JSON in the
`topology_positions` setting. Automatic fitting is enabled until the user pans,
zooms or drags; the **Fit** button restores it.

## Database schema

The schema is created idempotently on startup:

```sql
CREATE TABLE devices (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    identity        TEXT    NOT NULL UNIQUE,
    ip_address      TEXT,
    mac_address     TEXT,
    hostname        TEXT,
    manufacturer    TEXT,
    device_type     TEXT,
    label           TEXT,
    description     TEXT,
    group_name      TEXT,
    tags            TEXT,
    favorite        INTEGER NOT NULL DEFAULT 0,
    monitored       INTEGER NOT NULL DEFAULT 1,
    ping_interval   INTEGER,
    status          TEXT    NOT NULL DEFAULT 'unknown',
    first_seen      REAL    NOT NULL,
    last_seen       REAL,
    last_online     REAL
);

CREATE TABLE ping_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id   INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    latency_ms  REAL,
    packet_loss REAL,
    success     INTEGER NOT NULL,
    timestamp   REAL    NOT NULL
);

CREATE TABLE alerts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id    INTEGER REFERENCES devices(id) ON DELETE CASCADE,
    event_type   TEXT    NOT NULL,
    severity     TEXT    NOT NULL,
    message      TEXT    NOT NULL,
    timestamp    REAL    NOT NULL,
    acknowledged INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
```

Indexes: `devices(ip_address)`, `ping_history(device_id, timestamp)`,
`ping_history(timestamp)`, `alerts(timestamp)`.

Connection pragmas: `journal_mode=WAL`, `synchronous=NORMAL`,
`foreign_keys=ON`, `timeout=15`. Timestamps are Unix seconds (`REAL`).

## Rendering and theme

- `ui/theme.py` defines the palette, fonts, a single Qt stylesheet and the
  generated app icon. Base backgrounds apply only to `QMainWindow`/`QDialog`
  so rounded cards keep their gradients.
- Charts, sparklines, badges and status pills are hand-painted with
  `QPainter`; there is no matplotlib or QtCharts dependency.
- Device data uses a `QAbstractTableModel` plus a `QSortFilterProxyModel`;
  numeric sort keys (packed IPv4 integers, sentinel values for missing
  latency) live in a custom sort role.
- Expensive visual updates are driven by timers (1 s table age refresh,
  4 s alert reload) rather than per-probe repaints.

## Design rules

1. **The UI never does network work.** Every blocking call lives in a worker
   thread or an `IcmpSendEcho` call made inside one.
2. **Bounded concurrency.** Fixed pools prevent hundreds of devices from
   spawning hundreds of threads.
3. **Single writer.** Ping measurements are batched through one repository
   and one connection.
4. **Stable identity.** MAC-first matching keeps history attached to the
   device across DHCP changes.
5. **Explain, don't just alert.** The health engine converts raw failures
   into a probable cause.

## Security and privacy

- The application talks only to the local network; there is no telemetry,
  cloud service or account.
- No packet capture driver is installed. ARP uses the documented `SendARP`
  API, and ICMP uses `IcmpSendEcho`.
- All data stays in `%APPDATA%\NetworkCommandCenter\`.
- Traceroute and port checks send ordinary probes to targets you specify.
  Use them only on networks you are authorised to inspect.
