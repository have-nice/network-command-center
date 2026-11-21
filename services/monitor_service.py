"""Continuous monitoring engine.

One worker thread schedules probes on a per-device interval and hands the
actual network calls to a bounded thread pool. Results are batched before
being sent to the UI and to SQLite, so a few hundred devices stay cheap.

Liveness strategy: ICMP first. If a host does not answer ICMP, a TCP probe and
an ARP lookup confirm whether it is really gone before an alert is raised -
many IoT devices answer ARP but silently drop ICMP.
"""

from __future__ import annotations

import queue
import threading
import time
from collections import deque
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field

from PySide6.QtCore import QThread, Signal

from config import (
    PING_TIMEOUT_MS,
    PROBE_WORKERS,
    TCP_FALLBACK_PORTS,
    TCP_FALLBACK_TIMEOUT,
)
from database.repositories import ONLINE, OFFLINE, UNKNOWN, PingRepository
from network.arp import mac_for_ip
from network.icmp import close_thread_handle, ping, tcp_alive

LOSS_WINDOW = 20
EMIT_INTERVAL = 0.2
FLUSH_INTERVAL = 5.0
FLUSH_ROWS = 400
VERIFY_PORTS = tuple(TCP_FALLBACK_PORTS[:3])
ARP_ONLY_RETRY_SECONDS = 60.0


@dataclass
class ProbeTarget:
    device_id: int
    ip: str
    interval: int = 2
    monitored: bool = True
    name: str = ""
    arp_only: bool = False
    verify: bool = False
    source_ip: str | None = None


@dataclass
class ProbeOutcome:
    success: bool
    latency: float | None = None
    mac: str | None = None
    method: str = "icmp"      # icmp | tcp | arp | none
    timestamp: float = field(default_factory=time.time)
    icmp_retried: bool = False


@dataclass
class ProbeResult:
    device_id: int
    ip: str
    success: bool
    latency: float | None
    loss: float
    timestamp: float
    method: str = "icmp"
    mac: str | None = None


@dataclass
class StatusUpdate:
    device_id: int
    status: str
    previous: str
    latency: float | None
    loss: float
    timestamp: float
    note: str = ""


@dataclass
class _State:
    failures: int = 0
    status: str = UNKNOWN
    latency: float | None = None
    loss: float = 0.0
    window: deque = field(default_factory=lambda: deque(maxlen=LOSS_WINDOW))
    next_due: float = 0.0
    last_ok: float | None = None
    arp_only: bool = False
    icmp_retry_at: float = 0.0


def probe_host(
    ip: str,
    source_ip: str | None,
    verify: bool,
    arp_only: bool,
    timeout_ms: int = PING_TIMEOUT_MS,
    retry_icmp: bool = False,
) -> ProbeOutcome:
    """Runs inside a worker thread: never blocks the scheduler."""
    if not arp_only or retry_icmp:
        latency = ping(ip, timeout_ms)
        if latency is not None:
            return ProbeOutcome(
                True, latency, method="icmp", icmp_retried=retry_icmp
            )

    if verify or arp_only:
        if not arp_only and tcp_alive(ip, VERIFY_PORTS, TCP_FALLBACK_TIMEOUT):
            return ProbeOutcome(
                True, None, method="tcp", icmp_retried=retry_icmp
            )
        mac = mac_for_ip(ip, source_ip)
        if mac:
            return ProbeOutcome(
                True, None, mac=mac, method="arp", icmp_retried=retry_icmp
            )

    return ProbeOutcome(False, None, method="none", icmp_retried=retry_icmp)


class MonitorEngine(QThread):
    probes = Signal(object)          # list[ProbeResult]
    statuses = Signal(object)        # list[StatusUpdate]
    flushed = Signal(int)            # ping rows written
    failed = Signal(str)

    def __init__(self, ping_repo: PingRepository, settings: dict, parent=None) -> None:
        super().__init__(parent)
        self._ping_repo = ping_repo
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._targets: dict[int, ProbeTarget] = {}
        self._states: dict[int, _State] = {}
        self._commands: queue.Queue = queue.Queue()
        self._settings = dict(settings)
        self._history_rows: list[tuple[int, float | None, float, int, float]] = []
        self._active = False

    # ------------------------------------------------------------------ api
    def update_settings(self, settings: dict) -> None:
        with self._lock:
            self._settings.update(settings)

    def update_devices(self, targets: list[ProbeTarget]) -> None:
        now = time.time()
        with self._lock:
            incoming = {t.device_id: t for t in targets}
            for device_id, target in incoming.items():
                state = self._states.get(device_id)
                if state is None:
                    state = _State(next_due=now + 0.2 + len(self._states) * 0.01)
                    self._states[device_id] = state
                if state.status == OFFLINE:
                    state.next_due = min(state.next_due, now + target.interval)
            for device_id in list(self._states):
                if device_id not in incoming:
                    del self._states[device_id]
            self._targets = incoming

    def probe_now(self, device_id: int) -> None:
        self._commands.put(("probe", device_id))

    def stop(self) -> None:
        self._stop.set()

    @property
    def active(self) -> bool:
        return self._active

    # --------------------------------------------------------------- worker
    def run(self) -> None:  # pragma: no cover - timing driven
        self._active = True
        pool = ThreadPoolExecutor(max_workers=PROBE_WORKERS, thread_name_prefix="probe")
        pending: dict[Future, ProbeTarget] = {}
        results: list[ProbeResult] = []
        updates: list[StatusUpdate] = []
        last_emit = 0.0
        last_flush = time.time()
        try:
            while not self._stop.is_set():
                self._drain_commands(pending, pool)
                now = time.time()
                threshold = max(1, int(self._settings.get("offline_threshold", 3)))
                verify_enabled = self._settings.get("verify_offline_tcp", "1") == "1"

                with self._lock:
                    targets = list(self._targets.values())
                    states = self._states

                for target in targets:
                    state = states.get(target.device_id)
                    if state is None or not target.monitored:
                        continue
                    if now < state.next_due or len(pending) >= PROBE_WORKERS:
                        continue
                    state.next_due = now + max(1, target.interval)
                    retry_icmp = state.arp_only and now >= state.icmp_retry_at
                    verify = state.status != OFFLINE and (
                        state.arp_only
                        or (
                            verify_enabled
                            and state.failures + 1 >= threshold
                        )
                    )
                    pending[
                        pool.submit(
                            probe_host,
                            target.ip,
                            target.source_ip,
                            verify,
                            state.arp_only,
                            retry_icmp=retry_icmp,
                        )
                    ] = target

                if pending:
                    done, _ = wait(list(pending), timeout=0.08, return_when=FIRST_COMPLETED)
                else:
                    done = set()
                    time.sleep(0.05)

                for future in done:
                    target = pending.pop(future)
                    try:
                        outcome = future.result()
                    except Exception:
                        outcome = ProbeOutcome(False)
                    recorded = self._record(target, outcome)
                    if recorded is None:
                        continue
                    result, update = recorded
                    results.append(result)
                    if update:
                        updates.append(update)

                now = time.time()
                if results and (now - last_emit >= EMIT_INTERVAL or len(results) >= 200):
                    self.probes.emit(results)
                    results = []
                    last_emit = now
                if updates:
                    self.statuses.emit(updates)
                    updates = []
                if self._history_rows and (
                    now - last_flush >= FLUSH_INTERVAL or len(self._history_rows) >= FLUSH_ROWS
                ):
                    self._flush()
                    last_flush = now
        except Exception as exc:  # pragma: no cover - defensive
            self.failed.emit(str(exc))
        finally:
            for future in pending:
                future.cancel()
            pool.shutdown(wait=False, cancel_futures=True)
            if results:
                self.probes.emit(results)
            if updates:
                self.statuses.emit(updates)
            self._flush()
            self._active = False
            close_thread_handle()

    # -------------------------------------------------------------- helpers
    def _drain_commands(self, pending: dict, pool) -> None:
        while True:
            try:
                command, payload = self._commands.get_nowait()
            except queue.Empty:
                return
            if command == "probe":
                with self._lock:
                    target = self._targets.get(payload)
                    state = self._states.get(payload)
                if target and state and len(pending) < PROBE_WORKERS:
                    state.next_due = 0
                    pending[
                        pool.submit(
                            probe_host,
                            target.ip,
                            target.source_ip,
                            True,
                            state.arp_only,
                            retry_icmp=True,
                        )
                    ] = target

    def _record(
        self, target: ProbeTarget, outcome: ProbeOutcome
    ) -> tuple[ProbeResult, StatusUpdate | None] | None:
        now = outcome.timestamp
        threshold = max(1, int(self._settings.get("offline_threshold", 3)))
        with self._lock:
            state = self._states.get(target.device_id)
            current = self._targets.get(target.device_id)
            if state is None or current is None or current.ip != target.ip:
                return None

            success = outcome.success
            if success:
                if outcome.method == "arp":
                    if not state.arp_only:
                        state.arp_only = True
                        state.icmp_retry_at = now + ARP_ONLY_RETRY_SECONDS
                    elif outcome.icmp_retried:
                        state.icmp_retry_at = now + ARP_ONLY_RETRY_SECONDS
                else:
                    state.arp_only = False
                    state.icmp_retry_at = 0.0

            state.window.append(1 if success else 0)
            state.loss = (
                100.0 * (1 - sum(state.window) / len(state.window)) if state.window else 0.0
            )

            update: StatusUpdate | None = None
            if success:
                state.failures = 0
                state.last_ok = now
                if outcome.latency is not None:
                    state.latency = (
                        outcome.latency
                        if state.latency is None
                        else state.latency * 0.7 + outcome.latency * 0.3
                    )
                if state.status != ONLINE:
                    note = {
                        "arp": "answers ARP but blocks ICMP",
                        "tcp": "reachable over TCP but blocks ICMP",
                    }.get(outcome.method, "")
                    update = StatusUpdate(
                        target.device_id, ONLINE, state.status, state.latency,
                        state.loss, now, note=note,
                    )
                    state.status = ONLINE
            else:
                state.failures += 1
                if state.arp_only:
                    state.arp_only = False
                    state.icmp_retry_at = 0.0
                if state.failures >= threshold and state.status != OFFLINE:
                    update = StatusUpdate(
                        target.device_id, OFFLINE, state.status, None, state.loss, now,
                        note=f"{state.failures} failed probes",
                    )
                    state.status = OFFLINE

            result = ProbeResult(
                device_id=target.device_id,
                ip=target.ip,
                success=success,
                latency=outcome.latency,
                loss=state.loss,
                timestamp=now,
                method=outcome.method,
                mac=outcome.mac,
            )
            self._history_rows.append(
                (target.device_id, outcome.latency, state.loss, 1 if success else 0, now)
            )
        return result, update

    def _flush(self) -> None:
        rows, self._history_rows = self._history_rows, []
        if not rows:
            return
        with self._lock:
            active = set(self._targets)
        rows = [row for row in rows if row[0] in active]
        if not rows:
            return
        try:
            self._ping_repo.add_batch(rows)
            self.flushed.emit(len(rows))
        except Exception as exc:
            self.failed.emit(f"Database write failed: {exc}")
