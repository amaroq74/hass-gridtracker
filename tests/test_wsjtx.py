import os
import random
import struct

from custom_components.gridtracker.wsjtx import (
    Close,
    Heartbeat,
    Other,
    Status,
    parse_packet,
)
from tests.wsjtx_encode import (
    MAGIC,
    encode_close,
    encode_decode,
    encode_heartbeat,
    encode_status,
)


def test_parse_heartbeat():
    assert parse_packet(encode_heartbeat("WSJT-X")) == Heartbeat(
        "WSJT-X", 3, "2.7.0", "abc"
    )


def test_parse_status():
    pkt = parse_packet(encode_status(dial=7074000, mode="FT8", tx_enabled=True))
    assert pkt == Status("WSJT-X", 7074000, "FT8", True, False, False)


def test_parse_status_transmitting():
    pkt = parse_packet(encode_status(transmitting=True, decoding=True))
    assert pkt.transmitting is True and pkt.decoding is True


def test_parse_close():
    assert parse_packet(encode_close("JTDX")) == Close("JTDX")


def test_parse_decode_is_other():
    assert parse_packet(encode_decode()) == Other("WSJT-X", 2)


def test_parse_null_string_is_empty():
    assert parse_packet(encode_status(mode=None)).mode == ""


def test_parse_schema_3_accepted():
    data = bytearray(encode_close())
    data[4:8] = struct.pack(">I", 3)
    assert parse_packet(bytes(data)) == Close("WSJT-X")


def test_parse_rejects_garbage():
    status = encode_status()
    wrong_magic = struct.pack(">I", 0x12345678) + status[4:]
    bad_schema = status[:4] + struct.pack(">I", 99) + status[8:]
    rng = random.Random(42)
    samples = [
        b"",
        b"\x00" * 3,
        wrong_magic,
        bad_schema,
        status[:30],
        encode_heartbeat()[:-2],
        struct.pack(">III", MAGIC, 2, 1)
        + struct.pack(">I", 1000),  # id length past end
        bytes(rng.getrandbits(8) for _ in range(64)),
        os.urandom(0),
    ]
    for data in samples:
        assert parse_packet(data) is None, data
