"""Runs a LAN sweep off the UI thread."""

from __future__ import annotations

import threading

from PySide6.QtCore import QThread, Signal

from network.discovery import ScanReport, sweep
from network.interfaces import InterfaceInfo


class DiscoveryWorker(QThread):
    progress = Signal(int, int, str)
    completed = Signal(object)

    def __init__(
        self,
        targets: list[str],
        interface: InterfaceInfo | None,
        resolve_names: bool = True,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._targets = targets
        self._interface = interface
        self._resolve_names = resolve_names
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:  # pragma: no cover - exercised through the UI
        try:
            report = sweep(
                self._targets,
                self._interface,
                progress=lambda done, total, phase: self.progress.emit(done, total, phase),
                cancel=self._cancel,
                resolve_names=self._resolve_names,
            )
        except Exception as exc:
            report = ScanReport(total_targets=len(self._targets), error=str(exc))
        self.completed.emit(report)
