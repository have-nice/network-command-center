"""Render every page to PNG files for visual inspection.

Run: python tools/screenshots.py [output_dir]
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from core.controller import Controller  # noqa: E402
from database.database import Database  # noqa: E402
from ui import theme  # noqa: E402

PAGES = ["dashboard", "devices", "topology", "alerts", "scanner", "settings"]


def main() -> int:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "tools" / "shots")
    out.mkdir(parents=True, exist_ok=True)

    folder = tempfile.mkdtemp(prefix="ncc-shots-")
    database = Database(Path(folder) / "shots.db")
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    app.setFont(theme.ui_font(9.5))
    app.setStyleSheet(theme.stylesheet())

    from ui.main_window import MainWindow

    controller = Controller(database)
    window = MainWindow(controller)
    window.resize(1440, 920)
    window.show()
    controller.start()

    def shoot(name: str, widget=None) -> None:
        target = widget or window
        pixmap = target.grab()
        path = out / f"{name}.png"
        pixmap.save(str(path))
        print("saved", path)

    def capture_pages() -> None:
        window.navigate("devices")
        shoot("devices")
        window.navigate("topology")
        shoot("topology")
        window.navigate("alerts")
        shoot("alerts")
        window.navigate("scanner")
        shoot("scanner")
        window.navigate("settings")
        shoot("settings")
        window.navigate("dashboard")
        shoot("dashboard")
        QTimer.singleShot(900, capture_details)

    def capture_details() -> None:
        devices = list(controller.devices.values())
        if not devices:
            print("no devices discovered before details screenshot")
            QTimer.singleShot(1200, capture_details)
            return
        window.navigate("devices")
        window.devices.open_device(devices[0].id)
        dialog = app.activeModalWidget() or next(
            (w for w in app.topLevelWidgets() if w.__class__.__name__ == "DeviceDetailsDialog"),
            None,
        )
        if dialog is None:
            print("device details dialog not found")
            QTimer.singleShot(400, capture_final)
            return
        QTimer.singleShot(
            900,
            lambda: (shoot("details", dialog), dialog.close(), QTimer.singleShot(400, capture_final)),
        )

    def capture_final() -> None:
        window.navigate("topology")
        QTimer.singleShot(500, lambda: (shoot("topology-final"), window.quit()))

    captured = False

    def maybe_capture(_report=None) -> None:
        nonlocal captured
        if captured or controller.scanning:
            return
        captured = True
        QTimer.singleShot(6500, capture_pages)

    controller.scan_finished.connect(maybe_capture)
    QTimer.singleShot(9000, maybe_capture)
    QTimer.singleShot(45000, window.quit)
    app.exec()
    return 0


if __name__ == "__main__":
    sys.exit(main())
