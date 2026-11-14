"""Convert a Wireshark manuf file into the compact OUI table used at runtime.

Usage: python tools/build_oui.py [path/to/manuf]
Writes resources/oui/oui.csv with lines of `AABBCC,Vendor`.
"""

from __future__ import annotations

import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "resources" / "oui" / "oui.csv"
DEFAULT_SOURCE = ROOT / "resources" / "oui" / "manuf.txt"

LINE = re.compile(r"^([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){2})[ \t]+(\S*)[ \t]+(.*)$")


def convert(source: Path) -> int:
    vendors: dict[str, str] = {}
    with source.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if not line or line.startswith("#"):
                continue
            match = LINE.match(line.rstrip("\n"))
            if not match:
                continue
            prefix, short, long = match.groups()
            vendor = (long or short).strip()
            if not vendor:
                continue
            key = prefix.replace(":", "").upper()
            vendors.setdefault(key, vendor)

    TARGET.parent.mkdir(parents=True, exist_ok=True)
    with TARGET.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, quoting=csv.QUOTE_MINIMAL)
        for key in sorted(vendors):
            writer.writerow([key, vendors[key]])
    return len(vendors)


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_SOURCE
    if not path.exists():
        raise SystemExit(f"Source file not found: {path}")
    count = convert(path)
    print(f"Wrote {count:,} OUI entries to {TARGET}")
