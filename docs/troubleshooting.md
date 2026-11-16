# Troubleshooting

Start with the log file:

```bat
notepad "%APPDATA%\NetworkCommandCenter\app.log"
```

It records startup, the data directory, scan and monitoring failures, database
errors and uncaught exceptions with tracebacks. The sections below cover the
most common symptoms.

## The app does not start

### `ModuleNotFoundError: No module named 'PySide6'`

Dependencies are missing or installed for a different interpreter.

```bat
python -m pip install -r requirements.txt
python -c "import PySide6, psutil; print(PySide6.__version__)"
```

If you use a virtual environment, make sure it is activated in the same
terminal that launches `main.py`.

### The window flashes and closes, or nothing happens

Launch from a terminal so the error is visible:

```bat
python main.py
```

Then check `app.log`. Common causes:

- an exception during startup is logged with a traceback;
- the app was started with `--tray`, so it is hidden in the notification area;
- a previous instance is still running (look for the tray icon);
- the packaged EXE was extracted to a read-only or quarantined folder.

### The packaged EXE does not start

- Check Windows SmartScreen: right-click the EXE → **Properties** →
  **Unblock** if it was downloaded from another machine.
- Extract the **whole** `NetworkCommandCenter` folder, not just the EXE; the
  `_internal` directory contains Qt and the OUI table.
- Try running it from `cmd` and inspect Windows Event Viewer → Application
  for a `.NET`/side-by-side error.
- Rebuild with `build.bat` on the target Windows version.

## No devices are discovered

### Only the router appears

This is expected on some networks. Discovery is ARP-based, so it sees devices
in the same Layer 2 segment that answer ARP. Guest Wi-Fi isolation, VLANs and
routed subnets hide everything else.

- Confirm you are on the intended adapter in **Settings → Network interface**.
- Add routed ranges explicitly under **Extra subnets** (for example
  `10.0.0.0/24`).
- Check that client isolation is disabled on the access point if you expect
  to see wireless clients.
- Run a scan from the scanner with the specific subnet to see whether any
  host answers.

### Nothing at all is found

```bat
ipconfig /all
arp -a
ping <gateway>
```

- If `arp -a` shows entries, the app should find them after a scan.
- If the adapter has an APIPA address (`169.254.x.x`), DHCP failed.
- A VPN or virtual adapter may be selected. Switch the interface in Settings.
- Windows Firewall does not block outgoing ARP/ICMP, but a third-party
  firewall or endpoint protection might.

### The scan finishes suspiciously fast

A sweep is capped at 4096 addresses. Very large ranges (for example `/16`)
are truncated. Split them into smaller subnets or use ranges.

## Devices flap between online and offline

### ICMP-blocking devices

Many IoT devices, printers and Windows hosts drop ICMP. The app re-checks
TCP (445/22/80) and ARP before declaring them offline, then switches them to
ARP-only monitoring. Ensure **Confirm disconnects with a TCP probe** is
enabled (default).

If a device still flaps:

- raise **Mark offline after** to 4–6;
- give the device a longer per-device ping interval in its details dialog;
- disable monitoring for devices you do not care about (right-click →
  **Stop monitoring**).

### Wi-Fi power saving

Laptops and phones may not answer while asleep. That is a real state, not a
bug. Increase the offline threshold if you only care about longer outages.

## Latency shows `—`

This is normal for ARP-only devices: ARP confirms presence but does not
measure round-trip time. Once ICMP succeeds again, latency values return.

If latency is missing for a device that should answer ICMP:

- the host firewall blocks echo requests;
- the probe timed out (900 ms) due to congestion or Wi-Fi power saving;
- the device is on a routed subnet and only answered ARP/TCP.

## Charts are empty or sparse

- History is written in batches every 5 seconds, so the first samples appear
  after a few seconds and the first minute looks sparse.
- The dashboard chart covers the **last hour**; the device dialog offers
  15 minutes, 1 hour and 24 hours.
- If **Pause monitoring** is active, no new samples are recorded.
- If you cleared monitoring history, the chart starts over.
- A device with `—` latency has no ICMP samples to plot.

## No desktop notifications

Check, in order:

1. **Settings → Notifications → Show desktop notifications** is on.
2. The event type is enabled (new device or latency/loss).
3. **Quiet hours** is off, or the current time is outside the window.
4. Windows **Focus Assist / Do Not Disturb** is not suppressing notifications.
5. The app is still running in the tray (closing the window does not quit).
6. The event was actually generated — check the **Alerts & events** page.

Disconnect and reconnect events are deliberately silent (they stay in the
event history), and notifications are muted for the first 12 seconds after
launch to avoid a startup burst.

Notifications use the Windows tray balloon API. On Windows 11 they appear in
the notification centre; check its history if the popup was missed.

## The tray icon is missing

- Windows may hide new tray icons; open the tray overflow (“^”) and pin the
  app.
- Explorer can lose tray icons after a restart. Restart Explorer or the app.
- If the system tray is unavailable (some remote sessions), the app still
  runs but closing the window quits it. Use `Ctrl+Q` to exit cleanly.

## The interface is wrong or missing

- **Settings → Network interface → Refresh**, then pick the adapter.
- The preferred adapter is saved as `last_interface`. If it disappears (USB
  dock removed, VPN off), the app falls back to auto-detection on the next
  launch.
- The gateway is read from `route print -4`. If no default route exists
  (isolated LAN), the gateway card shows “not detected” and topology uses a
  generic hub.

## High CPU or sluggish UI

- Lower the scan frequency (`Automatic scan every`) or disable automatic
  scanning.
- Increase the ping interval. Probing 200 devices every second is expensive.
- Close the topology page when not needed; it repaints continuously during
  interaction.
- Check the log for repeated scan failures or database retries.
- Exclude the data folder from real-time antivirus scanning if the database
  grows large.

The app is designed for home/small-office networks (tens to a few hundred
devices), not thousands.

## Database errors

Symptoms include “database is locked”, failed writes in the log, or an empty
device list after a crash.

1. Quit the app completely (tray → **Quit**).
2. Back up `%APPDATA%\NetworkCommandCenter\` (especially `network.db`,
   `network.db-wal`, `network.db-shm`).
3. Restart. SQLite should recover the WAL automatically.
4. If it still fails, rename `network.db` and start fresh; the app recreates
   the schema. Device metadata and history are lost, but the app is usable.
5. Check free disk space and that `%APPDATA%` is writable (roaming profiles
   and some sandboxing tools can block it).

Do not copy only `network.db` while the app is running; copy the `-wal` and
`-shm` files too, or use **Settings → Open data folder** after quitting.

## Scans are slow or time out

- A `/24` sweep takes a few seconds; larger ranges take longer.
- Some hosts never answer and consume the 900 ms timeout. This is normal.
- Cancel a long scan with the scanner's **Cancel** button.
- A VPN can route probe traffic unexpectedly; switch to the LAN adapter.
- Endpoint protection may throttle ICMP; check its logs.

## Wake-on-LAN does nothing

Wake-on-LAN is a hardware feature and needs all of the following:

- WoL enabled in the target's BIOS/UEFI;
- WoL enabled in the adapter's advanced settings and power management;
- the target connected by Ethernet (Wi-Fi WoL is rare);
- the magic packet reaching the target's broadcast domain.

The app sends to the selected adapter's broadcast address. If the target is
on another subnet, WoL will not cross the router unless directed broadcasts
are configured.

## Traceroute or port checks produce no output

- Both run in a worker; a slow trace can take tens of seconds. Watch the
  **Tool output** panel.
- ICMP-based traceroute may be filtered. Hops showing `*` are normal.
- Port checks only report TCP connect results. A closed/filtered port looks
  the same; a host firewall may silently drop instead of rejecting.
- Ensure the target is reachable at all (`ping`, then the scanner).

## Manufacturer is “Unknown” or “Private (random MAC)”

- The OUI table only knows registered prefixes. Very new or unregistered
  devices show **Unknown**.
- Phones and modern laptops often use randomised MACs; these are labelled
  **Private (random MAC)** and cannot be mapped to a vendor.
- Refresh with right-click → **Refresh information → Look up manufacturer**
  after updating `resources/oui/oui.csv`.

## Topology nodes overlap or disappear

- Click **Fit** to re-enable automatic fitting.
- **Auto arrange** clears saved drag positions.
- Very large device counts are split across branches and shelves; zoom out or
  use the device table instead.
- The map is logical, not physical. Switches/access points are identified from
  type/vendor/hostname hints; otherwise each subnet gets a dashed branch node.
  A device may therefore appear under a subnet branch instead of under the
  gateway.

## Guest router clients are missing from the topology

- Add the router under **Settings → Downstream routers** with its address on
  the main LAN and its own LAN subnet, then run a scan (`F5`).
- A NAT-ed guest network is normally unreachable from the upstream LAN; its
  clients cannot be discovered without logging into the router.
- In bridge/AP mode the clients share the main subnet and cannot be attributed
  automatically. Open each client's **Device details**, choose the router under
  **Downstream router** and save. The same list can be edited in Settings under
  **Assigned devices**.
- Scanning an unrelated subnet is limited by the 4096-address sweep cap; huge
  subnets are truncated.

## Settings do not stick

- Press **Save settings**; changes are not applied until saved.
- If the database is read-only or the profile is locked down, writes fail and
  the log records the error. Check `%APPDATA%\NetworkCommandCenter` write
  permissions.
- **Restore defaults** resets every key; re-apply your preferences afterward.

## Collecting diagnostics for a bug report

Include:

1. Windows version and whether you run from source or the packaged EXE.
2. Python, PySide6 and psutil versions (`python -c "import PySide6, psutil;
   print(PySide6.__version__, psutil.__version__)"`).
3. The relevant tail of `%APPDATA%\NetworkCommandCenter\app.log`.
4. `ipconfig /all` and `route print -4` output (redact public IPs if needed).
5. Steps to reproduce, and whether a manual scan finds the same devices.

Do not attach `network.db` unless necessary; it contains device names, IPs,
MACs and your settings.

## Full reset

To return the app to a completely fresh state:

1. Quit from the tray (or `Ctrl+Q`).
2. Delete or rename `%APPDATA%\NetworkCommandCenter\`.
3. Start the app again.

This removes devices, history, alerts, settings and logs. It does not touch
the application files or the bundled OUI table.
