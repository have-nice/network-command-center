"""GUI smoke test: builds every page headlessly, runs a scan and exits.

Run: set QT_QPA_PLATFORM=offscreen && python tools/smoke_gui.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import config  # noqa: E402
from core.controller import Controller  # noqa: E402
from database.database import Database  # noqa: E402
from ui import theme  # noqa: E402


def main() -> int:
    folder = tempfile.mkdtemp(prefix="ncc-smoke-")
    database = Database(Path(folder) / "smoke.db")
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setFont(theme.ui_font(9.5))
    app.setStyleSheet(theme.stylesheet())

    from ui.main_window import MainWindow

    controller = Controller(database)
    window = MainWindow(controller)
    window.resize(1400, 900)
    window.show()

    errors: list[str] = []

    def guard(fn, name: str):
        def wrapped():
            try:
                fn()
            except Exception:
                errors.append(f"{name}:\n{traceback.format_exc()}")
        return wrapped

    controller.start()

    pages = ["dashboard", "devices", "topology", "alerts", "scanner", "settings"]
    for index, page in enumerate(pages):
        QTimer.singleShot(1500 + index * 900, guard(lambda p=page: window.navigate(p), f"page {page}"))

    def open_details():
        devices = list(controller.devices.values())
        if devices:
            window.devices.open_device(devices[0].id)

    QTimer.singleShot(8000, guard(open_details, "device details"))
    QTimer.singleShot(10000, guard(lambda: window.navigate("topology"), "topology 2"))
    QTimer.singleShot(12000, guard(controller.scan, "rescan"))

    def finish():
        try:
            summary = controller.summary()
            print(
                f"devices={summary['total']} online={summary['online']} "
                f"offline={summary['offline']} alerts={len(controller.alerts)} "
                f"health={controller.health.score}"
            )
            if controller.interface:
                print(
                    f"interface={controller.interface.name} "
                    f"{controller.interface.ip}/{controller.interface.prefix} "
                    f"gateway={controller.interface.gateway}"
                )
        finally:
            window.quit()

    QTimer.singleShot(22000, finish)
    app.exec()

    if errors:
        print("\n".join(errors))
        return 1
    print("GUI smoke test finished without exceptions")
    return 0


if __name__ == "__main__":
    sys.exit(main())
