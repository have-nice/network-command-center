"""Render the application icon and write assets (icon.ico + icon.png)."""

from __future__ import annotations

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QBuffer, QByteArray, QIODevice  # noqa: E402
from PySide6.QtGui import QIcon  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ui import theme  # noqa: E402

SIZES = (16, 24, 32, 48, 64, 128, 256)


def png_bytes(icon: QIcon, size: int) -> bytes:
    pixmap = icon.pixmap(size, size)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    pixmap.save(buffer, "PNG")
    buffer.close()
    return bytes(data)


def write_ico(path: Path, frames: list[bytes]) -> None:
    header = struct.pack("<HHH", 0, 1, len(frames))
    offset = 6 + 16 * len(frames)
    entries = b""
    for frame, size in zip(frames, SIZES):
        width = 0 if size >= 256 else size
        entries += struct.pack(
            "<BBBBHHII", width, width, 0, 0, 1, 32, len(frame), offset
        )
        offset += len(frame)
    path.write_bytes(header + entries + b"".join(frames))


def main() -> None:
    app = QApplication([])  # noqa: F841 - needed for QPixmap
    icon = theme.make_app_icon(256)
    frames = [png_bytes(icon, size) for size in SIZES]
    write_ico(ROOT / "icon.ico", frames)
    (ROOT / "icon.png").write_bytes(frames[-1])
    print(f"Wrote icon.ico ({len(frames)} sizes) and icon.png")


if __name__ == "__main__":
    main()
