# Development

This guide covers running the project from source, the test and screenshot
tools, packaging, and the places to extend.

## Prerequisites

| Tool | Version |
| --- | --- |
| Windows | 10 or 11 (x64) |
| Python | 3.10+ (developed and packaged with 3.15) |
| PySide6 | 6.6+ (tested with 6.12) |
| psutil | 5.9+ |
| PyInstaller | only needed for packaging (tested with 6.22.3) |

```bat
git clone https://github.com/have-nice/network-command-center.git
cd network-command-center
python -m pip install -r requirements.txt
```

The repository is private; use an account with access or a personal access
token.

## Running

```bat
python main.py
```

Useful launch variants:

```bat
python main.py --tray    :: start hidden in the notification area
```

Logging goes to `%APPDATA%\NetworkCommandCenter\app.log`. The database is
created on first launch at `%APPDATA%\NetworkCommandCenter\network.db`. To
start from a clean slate, close the app and delete that file.

## Project layout

```
network-command-center/
├── main.py                    entry point, logging, crash handler
├── config.py                  paths, defaults, tuning constants
├── core/
│   ├── controller.py          state, services, signals, import/export
│   ├── branches.py            downstream / guest router definitions
│   ├── health.py              Network Health Engine
│   └── topology.py            inferred map layout
├── database/
│   ├── database.py            schema, connection, settings, pruning
│   └── repositories.py        device / ping / alert repositories
├── network/
│   ├── icmp.py                IcmpSendEcho + TCP probes (ctypes)
│   ├── arp.py                 SendARP + neighbour cache
│   ├── discovery.py           sweep pipeline and ScanReport
│   ├── interfaces.py          adapters, gateways, target parsing
│   ├── vendor.py              IEEE OUI lookup
│   ├── hostname.py            reverse DNS with a budget
│   ├── names.py               NetBIOS / mDNS / SNMP name resolution
│   └── tools.py               Wake-on-LAN, traceroute, port checks
├── services/
│   ├── monitor_service.py     scheduler + probe pool + batch writer
│   ├── discovery_service.py   QThread sweep wrapper
│   └── tasks.py               FunctionWorker
├── ui/                        pages, models, widgets, theme
├── resources/oui/oui.csv      40k manufacturer prefixes
├── tools/                     selftest, smoke test, screenshots, builders
├── docs/                      this documentation
├── build.bat                  PyInstaller packaging
└── requirements.txt
```

## Tests and quality checks

### Self test

```bat
python tools\selftest.py
```

Exercises the database, health engine, OUI table, vendor lookup, port probe,
traceroute, adapter discovery, gateway and ARP resolution, ICMP ping and a
small ARP/ICMP sweep. It prints one line per check and exits non-zero on
failure. It touches the live network, so run it on a connected machine.

### Headless GUI smoke test

```bat
set QT_QPA_PLATFORM=offscreen
python tools\smoke_gui.py
```

Builds the whole window, performs a scan, navigates every page, and fails on
uncaught exceptions. It uses a temporary database, so your real data is not
modified. Useful in CI or before a release.

### Screenshot renderer

```bat
python tools\screenshots.py
```

Renders every page (dashboard, devices, topology, alerts, scanner, settings,
device details) to `tools\shots\`. It uses a temporary database and scans the
live LAN, waiting for discovery before capturing; it can take up to a minute
and needs at least one discovered device for the details shot. Output is
ignored by git — copy chosen images into `docs/images/` if you want to update
the documentation.

### Compile check

```bat
python -m compileall -q core database network services ui main.py tools
```

## Editing the UI

The visual language is centralised in `ui/theme.py`:

- palette constants (`BG`, `CARD`, `TEXT`, `MUTED`, `ACCENT`, status colours);
- fonts (`ui_font`, `mono_font`, `icon_font`);
- `STYLESHEET` for standard widgets and custom object names
  (`Card`, `Primary`, `Ghost`, `Danger`, `NavButton`, …);
- `stylesheet()` adds the runtime-generated check-mark image;
- `make_app_icon()` draws the application icon.

Reusable building blocks live in `ui/widgets.py`: `Card`, `StatCard`, `Badge`,
`StatusPill`, `Sparkline`, `LatencyChart`, `Toast`/activity rows and layout
helpers. Charts are painted by hand — keep them dependency-free.

When adding a page:

1. Create `ui/my_page.py` exposing a `QWidget` (take the `Controller` in the
   constructor and connect to controller signals rather than doing I/O).
2. Register it in `ui/main_window.py`: import it, add it to `PAGES` and the
   `NAV_ICONS`/navigation construction, and add to `self.pages`.
3. Add a `Ctrl+N` shortcut in `_install_shortcuts()` if appropriate.
4. Render it with `python tools\screenshots.py` and inspect the PNG.

Qt gotchas already handled in this codebase:

- `QWidget` base backgrounds are transparent; only `QMainWindow`/`QDialog`
  paint the main background, otherwise cards become opaque boxes.
- Sidebar labels escape `&` as `&&` so Qt does not treat it as a mnemonic.
- Numeric table sorting uses a dedicated sort role; returning Python tuples
  from `data()` breaks Qt's proxy comparisons.
- QSS `image:` URLs need forward slashes, even on Windows.

## Adding a setting

1. Add the key and default to `config.DEFAULT_SETTINGS`.
2. If numeric, add bounds to `config.clamp_setting`.
3. Expose a control in `ui/settings.py`: build it in `_build()`, load it in
   `load()`, persist it in `save()`.
4. Read it through `controller.settings.get(key, default)` where it is used.
   Settings are strings; compare flags with `== "1"`.

Settings changed through `Controller.update_settings()` are clamped, written
to SQLite, emitted via `settings_changed` and applied to the monitor without a
restart. A few keys require a restart or re-scan (for example the interface).

## Adding a scanner tool

1. Implement a pure function in `network/tools.py` (or `network/`) that
   returns a plain dataclass/list — no Qt imports.
2. Add a tab or controls in `ui/scanner.py`.
3. Run the function through `FunctionWorker` via `self._run(...)`, and update
   widgets in the `done` callback on the main thread.
4. Add a self-test line in `tools/selftest.py` for the underlying function.

Never call the function directly from a button handler; a slow DNS lookup or
socket connect would freeze the window.

## Changing the database schema

The schema is in `database/database.py::SCHEMA` and is executed with
`CREATE TABLE IF NOT EXISTS` on every start. That means:

- adding a new table or index is safe;
- adding a column to an existing table is **not** applied to databases that
  already exist. Either add a small migration in `Database.__init__`
  (`PRAGMA table_info(...)` + `ALTER TABLE ... ADD COLUMN`), or bump the app
  version and document a reset.
- keep timestamps in Unix seconds and foreign keys with
  `ON DELETE CASCADE`.

## Packaging

```bat
build.bat
```

The script upgrades PyInstaller, generates `icon.ico` if missing, then runs:

```bat
python -m PyInstaller --noconfirm --clean --windowed --name NetworkCommandCenter ^
    --icon icon.ico ^
    --add-data "resources;resources" ^
    --collect-submodules psutil ^
    main.py
```

Output:

```
dist\NetworkCommandCenter\NetworkCommandCenter.exe
dist\NetworkCommandCenter\_internal\...   (runtime, Qt, resources)
```

The folder is roughly 124 MB. Verify a build by launching the EXE, confirming
the window appears, waiting for a scan, and checking that
`%APPDATA%\NetworkCommandCenter\app.log` records a clean start.

`build/`, `dist/`, `*.spec`, `icon.png`, `tools/shots/` and the raw
`resources/oui/manuf.txt` are ignored by git. `resources/oui/oui.csv` **is**
committed because the app needs it at runtime.

### Refreshing the OUI table

```bat
python tools\build_oui.py
```

This regenerates `resources/oui/oui.csv` from the IEEE registry (and the
fuller `manuf.txt`). Keep the CSV committed; the text file is optional and
ignored.

### Regenerating the icon

```bat
python tools\make_icon.py
```

Writes `icon.ico` (7 sizes) and `icon.png`. `icon.ico` is committed so
`build.bat` works on a fresh clone.

## Versioning and releases

- Bump `APP_VERSION` in `config.py` and update the README/docs screenshots if
  the UI changed.
- Run the self test, the headless smoke test and a manual launch.
- Build with `build.bat`, launch the EXE, then zip
  `dist\NetworkCommandCenter\` if you distribute it.
- Commit and push; the default branch is `main`.

## Continuous integration ideas

The project has no CI configuration yet. A minimal Windows workflow would:

1. install Python and `pip install -r requirements.txt`;
2. run `python -m compileall -q ...`;
3. run `python tools\selftest.py` (needs a network adapter; skip or allow
   failure on hosted runners without a LAN);
4. run `set QT_QPA_PLATFORM=offscreen && python tools\smoke_gui.py`.

The smoke test already uses a temporary database and does not require a
display.

## Code conventions

- Type hints and `from __future__ import annotations` throughout.
- Dataclasses for value objects (`Device`, `ScanReport`, `ProbeResult`,
  `HealthSnapshot`).
- No network or database work in widget methods; use signals and workers.
- Keep public controller methods cohesive; UI code should read state and
  emit intents.
- Prefer the existing helpers (`label`, `Card`, `divider`, `glyph_icon`) over
  ad-hoc styling so the theme stays consistent.
- Log through `logging` (`log = logging.getLogger(__name__)`), never `print`,
  in application code. Tools may print.
