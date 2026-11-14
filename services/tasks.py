"""Small helpers to run blocking work off the UI thread."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QThread, Signal


class FunctionWorker(QThread):
    """Run any callable in a thread and emit its result."""

    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable, *args, parent=None, **kwargs) -> None:
        super().__init__(parent)
        self._fn = fn
        self._args = args
        self._kwargs = kwargs

    def run(self) -> None:  # pragma: no cover - thread body
        try:
            self.done.emit(self._fn(*self._args, **self._kwargs))
        except Exception as exc:
            self.failed.emit(str(exc))
