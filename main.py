"""Network Command Center - entry point."""

from __future__ import annotations

import logging
import sys
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

import config


def setup_logging() -> None:
    handler = RotatingFileHandler(
        config.LOG_PATH, maxBytes=1_500_000, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s  %(levelname)-8s %(name)s: %(message)s")
    )
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    root.addHandler(console)


def install_excepthook(app: QApplication) -> None:
    log = logging.getLogger("crash")

    def hook(exc_type, exc_value, exc_tb) -> None:
        message = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        log.error("Unhandled exception:\n%s", message)
        if app.property("shuttingDown"):
            return
        box = QMessageBox()
        box.setIcon(QMessageBox.Icon.Critical)
        box.setWindowTitle(f"{config.APP_NAME} - unexpected error")
        box.setText("Something went wrong, but the app kept running.")
        box.setDetailedText(message)
        box.exec()

    sys.excepthook = hook


def main() -> int:
    setup_logging()
    log = logging.getLogger("main")
    log.info("Starting %s %s", config.APP_NAME, config.APP_VERSION)

    # Imported late so logging is active for import time errors.
    from core.controller import Controller
    from database.database import Database
    from ui import theme
    from ui.main_window import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName(config.APP_NAME)
    app.setApplicationDisplayName(config.APP_NAME)
    app.setOrganizationName("NetworkCommandCenter")
    app.setStyle("Fusion")
    app.setFont(theme.ui_font(9.5))
    app.setWindowIcon(theme.make_app_icon())
    app.setStyleSheet(theme.stylesheet())
    install_excepthook(app)

    database = Database(config.DB_PATH)
    controller = Controller(database)
    window = MainWindow(controller)
    window.show()

    if window.tray is not None:
        app.setQuitOnLastWindowClosed(False)
    if "--tray" in sys.argv:
        QTimer.singleShot(300, window.hide)

    QTimer.singleShot(0, controller.start)
    log.info("Data directory: %s", config.DATA_DIR)

    try:
        code = app.exec()
    finally:
        app.setProperty("shuttingDown", True)
        try:
            controller.shutdown()
        except Exception:
            log.exception("Shutdown error")
        database.close()
        log.info("Exited with code %s", code)
    return code


if __name__ == "__main__":
    sys.exit(main())
