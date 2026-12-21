"""Test-only encoder for WSJT-X UDP NetworkMessage packets (Qt QDataStream, big-endian)."""

import struct

MAGIC = 0xADBCCBDA


def _utf8(value: str | None) -> bytes:
    if value is None:
        return struct.pack(">I", 0xFFFFFFFF)
    raw = value.encode()
    return struct.pack(">I", len(raw)) + raw


def _header(msg_type: int, client_id: str, schema: int = 2) -> bytes:
    return struct.pack(">III", MAGIC, schema, msg_type) + _utf8(client_id)


def encode_heartbeat(client_id: str = "WSJT-X") -> bytes:
    return _header(0, client_id) + struct.pack(">I", 3) + _utf8("2.7.0") + _utf8("abc")


def encode_status(
    client_id: str = "WSJT-X",
    dial: int = 14074000,
    mode: str | None = "FT8",
    tx_enabled: bool = False,
    transmitting: bool = False,
    decoding: bool = False,
) -> bytes:
    return (
        _header(1, client_id)
        + struct.pack(">Q", dial)
        + _utf8(mode)
        + _utf8("")  # dx call
        + _utf8("")  # report
        + _utf8("FT8")  # tx mode
        + struct.pack(">???", tx_enabled, transmitting, decoding)
        + struct.pack(">II", 1500, 1500)  # rx/tx df
        + _utf8("N6AMQ")
        + _utf8("CM87")
        + _utf8("")
    )


def encode_close(client_id: str = "WSJT-X") -> bytes:
    return _header(6, client_id)


def encode_decode(client_id: str = "WSJT-X") -> bytes:
    return (
        _header(2, client_id)
        + struct.pack(">?Ii", True, 1000, -10)
        + struct.pack(">dI", 0.1, 1200)
        + _utf8("~")
        + _utf8("CQ K1ABC FN42")
        + struct.pack(">??", False, False)
    )
