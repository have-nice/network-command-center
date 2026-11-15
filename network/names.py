"""Best-effort device name resolution.

Order is chosen from the device hints: NetBIOS for Windows machines, mDNS for
phones and Apple devices, reverse DNS as a general fallback, and SNMP sysName
for printers and network gear. Every protocol has a short socket timeout and
results are cached so scans and manual refreshes stay responsive.
"""

from __future__ import annotations

import socket
import struct
import threading
import time

from .hostname import reverse

_CACHE_TTL = 1800.0
_FAILURE_TTL = 300.0
_cache: dict[str, tuple[float, str | None]] = {}
_lock = threading.Lock()

_MDNS_ADDR = ("224.0.0.251", 5353)
_SNMP_SYS_NAME = "1.3.6.1.2.1.1.5.0"

_PRINTER_HINTS = (
    "printer",
    "canon",
    "epson",
    "brother",
    "lexmark",
    "xerox",
    "ricoh",
    "kyocera",
    "sharp",
    "hp inc",
)
_NETWORK_HINTS = (
    "network gear",
    "router",
    "switch",
    "access point",
    "cisco",
    "ubiquiti",
    "netgear",
    "tp-link",
    "mikrotik",
    "aruba",
    "juniper",
    "zyxel",
)
_PHONE_HINTS = (
    "phone",
    "iphone",
    "ipad",
    "android",
    "samsung",
    "xiaomi",
    "oneplus",
    "pixel",
    "huawei",
    "oppo",
    "vivo",
)


# ------------------------------------------------------------------ public API
def resolve_name(
    ip: str | None,
    hint: str = "",
    timeout: float = 1.0,
    use_cache: bool = True,
) -> str | None:
    """Return the best name found for *ip*, or None.

    *hint* is typically ``"<vendor> <device type> <hostname>"`` and only
    changes the protocol order, not the result format.
    """
    if not ip:
        return None
    now = time.time()
    if use_cache:
        with _lock:
            cached = _cache.get(ip)
        if cached:
            age = now - cached[0]
            ttl = _CACHE_TTL if cached[1] else _FAILURE_TTL
            if age < ttl:
                return cached[1]

    name = _resolve_uncached(ip, hint, timeout)
    with _lock:
        _cache[ip] = (time.time(), name)
    return name


def clear_cache() -> None:
    with _lock:
        _cache.clear()


# ----------------------------------------------------------------- internals
def _resolve_uncached(ip: str, hint: str, timeout: float) -> str | None:
    hint_l = (hint or "").lower()
    if any(key in hint_l for key in _PRINTER_HINTS + _NETWORK_HINTS):
        order = (_snmp_name, _netbios_name, _mdns_name, _reverse_name)
    elif any(key in hint_l for key in _PHONE_HINTS):
        order = (_mdns_name, _netbios_name, _reverse_name, _snmp_name)
    else:
        order = (_netbios_name, _reverse_name, _mdns_name, _snmp_name)

    for resolver in order:
        if resolver is _reverse_name:
            name = _reverse_name(ip, timeout)
        else:
            try:
                name = resolver(ip, timeout)
            except Exception:
                name = None
        cleaned = _clean_name(name)
        if cleaned:
            return cleaned
    return None


def _clean_name(name: str | bytes | None) -> str | None:
    if not name:
        return None
    if isinstance(name, bytes):
        text = name.decode("utf-8", "ignore")
    else:
        text = str(name)
    text = text.replace("\x00", "").strip().strip(".")
    if not text:
        return None
    lower = text.lower()
    if lower in ("localhost", "unknown", "none", "-", "*", "workstation"):
        return None
    for suffix in (".local", ".localdomain"):
        if lower.endswith(suffix):
            text = text[: -len(suffix)]
            break
    text = text.strip()
    if not text or len(text) > 120:
        return None
    return text


# ------------------------------------------------------------------ reverse DNS
def _reverse_name(ip: str, timeout: float) -> str | None:
    return reverse(ip, max(0.4, timeout))


# ---------------------------------------------------------------------- NetBIOS
def _netbios_name(ip: str, timeout: float) -> str | None:
    wildcard = b"CK" + b"A" * 30
    packet = (
        struct.pack(">HHHHHH", 0x4E42, 0x0000, 1, 0, 0, 0)
        + bytes([32])
        + wildcard
        + b"\x00"
        + struct.pack(">HH", 0x0021, 0x0001)
    )
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.settimeout(max(0.2, timeout * 0.55))
        sock.sendto(packet, (ip, 137))
        data, _ = sock.recvfrom(2048)
    except OSError:
        return None
    finally:
        sock.close()

    if len(data) < 12:
        return None
    qdcount, ancount, nscount, arcount = struct.unpack(">HHHH", data[4:12])
    offset = 12
    for _ in range(qdcount):
        offset = _skip_dns_name(data, offset) + 4
    best: str | None = None
    for _ in range(ancount + nscount + arcount):
        offset = _skip_dns_name(data, offset)
        if offset + 10 > len(data):
            return best
        rtype, _, _, rdlen = struct.unpack(">HHIH", data[offset : offset + 10])
        offset += 10
        rdata = data[offset : offset + rdlen]
        offset += rdlen
        if rtype != 0x21 or not rdata:
            continue
        count = rdata[0]
        for index in range(count):
            start = 1 + index * 18
            entry = rdata[start : start + 18]
            if len(entry) < 18:
                break
            name = _clean_name(entry[:15])
            suffix = entry[15]
            flags = struct.unpack(">H", entry[16:18])[0]
            if not name or name.startswith("__MSBROWSE__"):
                continue
            if suffix == 0x00 and not flags & 0x8000:
                return name
            if suffix == 0x20 and not flags & 0x8000 and best is None:
                best = name
    return best


def _skip_dns_name(data: bytes, offset: int) -> int:
    while offset < len(data):
        length = data[offset]
        if length == 0:
            return offset + 1
        if length & 0xC0 == 0xC0:
            return offset + 2
        offset += 1 + length
    return offset


# ------------------------------------------------------------------------ mDNS
def _mdns_name(ip: str, timeout: float) -> str | None:
    parts = ip.split(".")
    if len(parts) != 4:
        return None
    reverse_name = ".".join(reversed(parts)) + ".in-addr.arpa"
    query = (
        struct.pack(">HHHHHH", 0, 0, 1, 0, 0, 0)
        + _encode_dns_name(reverse_name)
        + struct.pack(">HH", 12, 0x8001)  # PTR, request a unicast response
    )
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
        sock.settimeout(max(0.2, timeout * 0.5))
        sock.sendto(query, (ip, 5353))
        try:
            sock.sendto(query, _MDNS_ADDR)
        except OSError:
            pass
        deadline = time.monotonic() + max(0.2, timeout * 0.5)
        while time.monotonic() < deadline:
            try:
                data, _ = sock.recvfrom(4096)
            except socket.timeout:
                break
            name = _parse_mdns_ptr(data)
            if name:
                return name
    except OSError:
        return None
    finally:
        sock.close()
    return None


def _encode_dns_name(name: str) -> bytes:
    payload = bytearray()
    for label in name.rstrip(".").split("."):
        if not label:
            continue
        encoded = label.encode("idna")
        payload.append(len(encoded))
        payload.extend(encoded)
    payload.append(0)
    return bytes(payload)


def _parse_mdns_ptr(data: bytes) -> str | None:
    if len(data) < 12:
        return None
    qdcount, ancount, nscount, arcount = struct.unpack(">HHHH", data[4:12])
    offset = 12
    for _ in range(qdcount):
        _, offset = _read_dns_name(data, offset)
        offset += 4
    for _ in range(ancount + nscount + arcount):
        _, offset = _read_dns_name(data, offset)
        if offset + 10 > len(data):
            return None
        rtype, _, _, rdlen = struct.unpack(">HHIH", data[offset : offset + 10])
        offset += 10
        if rtype == 12 and offset < len(data):
            value, _ = _read_dns_name(data, offset)
            cleaned = _clean_name(value)
            if cleaned:
                return cleaned
        offset += rdlen
    return None


def _read_dns_name(data: bytes, offset: int) -> tuple[str, int]:
    labels: list[str] = []
    next_offset = offset
    jumped = False
    seen: set[int] = set()
    while 0 <= offset < len(data):
        length = data[offset]
        if length == 0:
            offset += 1
            if not jumped:
                next_offset = offset
            break
        if length & 0xC0 == 0xC0:
            if offset + 1 >= len(data):
                break
            pointer = ((length & 0x3F) << 8) | data[offset + 1]
            if not jumped:
                next_offset = offset + 2
            jumped = True
            if pointer in seen or pointer >= len(data):
                break
            seen.add(pointer)
            offset = pointer
            continue
        offset += 1
        label = data[offset : offset + length]
        offset += length
        labels.append(label.decode("utf-8", "ignore"))
        if not jumped:
            next_offset = offset
    return ".".join(labels), next_offset


# ------------------------------------------------------------------------ SNMP
def _snmp_name(ip: str, timeout: float) -> str | None:
    for community in (b"public", b"private"):
        request = _snmp_request(_SNMP_SYS_NAME, community)
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.settimeout(max(0.2, timeout * 0.5))
            sock.sendto(request, (ip, 161))
            data, _ = sock.recvfrom(4096)
        except OSError:
            continue
        finally:
            sock.close()
        name = _parse_snmp_response(data)
        cleaned = _clean_name(name)
        if cleaned:
            return cleaned
    return None


def _snmp_request(oid: str, community: bytes) -> bytes:
    varbind = _tlv(0x30, _ber_oid(oid) + _tlv(0x05, b""))
    varbinds = _tlv(0x30, varbind)
    pdu = _tlv(0xA0, _ber_int(1) + _ber_int(0) + _ber_int(0) + varbinds)
    return _tlv(0x30, _ber_int(1) + _tlv(0x04, community) + pdu)


def _parse_snmp_response(data: bytes) -> str | None:
    try:
        tag, body, _ = _read_tlv(data, 0)
        if tag != 0x30:
            return None
        _, _, offset = _read_tlv(body, 0)
        _, _, offset = _read_tlv(body, offset)
        tag, pdu, _ = _read_tlv(body, offset)
        if tag != 0xA2:
            return None
        _, _, offset = _read_tlv(pdu, 0)
        _, error_status, offset = _read_tlv(pdu, offset)
        if error_status and int.from_bytes(error_status, "big") != 0:
            return None
        _, _, offset = _read_tlv(pdu, offset)
        _, varbinds, _ = _read_tlv(pdu, offset)
        _, varbind, _ = _read_tlv(varbinds, 0)
        _, _, offset = _read_tlv(varbind, 0)
        tag, value, _ = _read_tlv(varbind, offset)
        if tag == 0x04:
            return value.decode("utf-8", "ignore")
    except (ValueError, IndexError):
        return None
    return None


def _ber_int(value: int) -> bytes:
    if value == 0:
        raw = b"\x00"
    else:
        raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
        if raw[0] & 0x80:
            raw = b"\x00" + raw
    return _tlv(0x02, raw)


def _ber_oid(oid: str) -> bytes:
    arcs = [int(part) for part in oid.split(".")]
    if len(arcs) < 2:
        raise ValueError("invalid OID")
    encoded = bytearray([40 * arcs[0] + arcs[1]])
    for value in arcs[2:]:
        chunks = [value & 0x7F]
        value >>= 7
        while value:
            chunks.append(value & 0x7F)
            value >>= 7
        for index in range(len(chunks) - 1, -1, -1):
            byte = chunks[index]
            if index:
                byte |= 0x80
            encoded.append(byte)
    return _tlv(0x06, bytes(encoded))


def _tlv(tag: int, value: bytes) -> bytes:
    length = len(value)
    if length < 0x80:
        header = bytes([tag, length])
    else:
        raw = length.to_bytes((length.bit_length() + 7) // 8, "big")
        header = bytes([tag, 0x80 | len(raw)]) + raw
    return header + value


def _read_tlv(data: bytes, offset: int) -> tuple[int, bytes, int]:
    if offset + 2 > len(data):
        raise ValueError("truncated TLV")
    tag = data[offset]
    length = data[offset + 1]
    offset += 2
    if length & 0x80:
        count = length & 0x7F
        if count == 0 or offset + count > len(data):
            raise ValueError("invalid length")
        length = int.from_bytes(data[offset : offset + count], "big")
        offset += count
    end = offset + length
    if end > len(data):
        raise ValueError("truncated value")
    return tag, data[offset:end], end
