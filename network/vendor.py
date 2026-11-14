"""IEEE OUI (MAC prefix) to manufacturer lookup."""

from __future__ import annotations

import csv
import functools
from pathlib import Path

from config import OUI_PATH

# A tiny fallback so the app still identifies the most common gear if the
# bundled OUI file is missing.
_BUILTIN = {
    "000C29": "VMware", "005056": "VMware", "080027": "Oracle VirtualBox",
    "001C42": "Parallels", "ACDE48": "Private (randomised MAC)",
    "00037F": "Atheros", "001A11": "Google", "3C5AB4": "Google",
    "F4F5D8": "Google", "D8D385": "HP", "3C5282": "HP", "9CB654": "HP",
    "001B21": "Intel", "A4C494": "Intel", "8C1645": "Intel",
    "000D3A": "Microsoft", "7C1E52": "Microsoft", "C83F26": "Microsoft",
    "001E58": "D-Link", "1CBDB9": "D-Link", "F07D68": "D-Link",
    "002454": "Cisco", "001B0C": "Cisco", "00000C": "Cisco",
    "F09FC2": "Ubiquiti", "245A4C": "Ubiquiti", "788A20": "Ubiquiti",
    "0018E7": "Fujitsu", "0019E3": "Apple", "F0DBE2": "Apple",
    "ACBC32": "Apple", "D0817A": "Apple", "F01898": "Apple",
    "8C8590": "Apple", "A483E7": "Apple", "04D3CF": "Apple",
    "B827EB": "Raspberry Pi", "DCA632": "Raspberry Pi", "E45F01": "Raspberry Pi",
    "001132": "Synology", "0011D8": "ASUSTek", "2C56DC": "ASUSTek",
    "001E2A": "Netgear", "A040A0": "Netgear", "9C3DCF": "Netgear",
    "50C7BF": "TP-Link", "A42BB0": "TP-Link", "F4F26D": "TP-Link",
    "001DD9": "Canon", "0021B7": "Lexmark", "3C2AF4": "Brother",
    "38F73D": "Amazon", "FCA667": "Amazon", "747548": "Amazon",
    "B0FC36": "Hon Hai (Foxconn)", "001A79": "Sony", "001DBA": "Sony",
    "0024E4": "Withings", "F8E61A": "Samsung", "5C0A5B": "Samsung",
    "8425DB": "Samsung", "E8508B": "Samsung", "D83134": "Roku",
    "B0A737": "Roku", "001788": "Philips Hue", "ECB5FA": "Philips",
    "18B430": "Nest Labs", "641666": "Nest Labs",
}


@functools.lru_cache(maxsize=1)
def _load_table() -> dict[str, str]:
    table: dict[str, str] = dict(_BUILTIN)
    path = Path(OUI_PATH)
    if not path.exists():
        return table
    try:
        with path.open("r", encoding="utf-8", errors="replace", newline="") as handle:
            reader = csv.reader(handle)
            for row in reader:
                if len(row) < 2:
                    continue
                prefix = row[0].strip().upper()
                if len(prefix) != 6 or not all(c in "0123456789ABCDEF" for c in prefix):
                    continue
                vendor = row[1].strip()
                if vendor:
                    table.setdefault(prefix, vendor)
    except OSError:
        pass
    return table


def _clean_vendor(name: str) -> str:
    """Trim the noise IEEE adds to company names."""
    for suffix in (" Co.,Ltd.", " Co., Ltd.", " CO.,LTD.", " Ltd.", " LTD.",
                   " Inc.", " INC.", " Corporation", " Corp.", " GmbH",
                   " Technologies", " Technology", " Company Limited",
                   " Co.,Ltd", " S.A.", " B.V.", " AG", " Oy", " AB", " PLC"):
        if name.endswith(suffix):
            name = name[: -len(suffix)]
    name = name.replace("  ", " ").strip(" ,.")
    if len(name) > 42:
        name = name[:39].rstrip() + "..."
    return name or "Unknown"


@functools.lru_cache(maxsize=8192)
def lookup(mac: str | None) -> str:
    """Vendor name for a MAC address, or 'Unknown'."""
    if not mac:
        return "Unknown"
    digits = "".join(c for c in mac if c.isalnum()).upper()
    if len(digits) < 6:
        return "Unknown"
    prefix = digits[:6]
    # Locally administered addresses are randomised/private MACs.
    try:
        if int(prefix[:2], 16) & 0x02:
            vendor = _load_table().get(prefix)
            return _clean_vendor(vendor) if vendor else "Private (random MAC)"
    except ValueError:
        pass
    vendor = _load_table().get(prefix)
    return _clean_vendor(vendor) if vendor else "Unknown"


def table_size() -> int:
    return len(_load_table())
