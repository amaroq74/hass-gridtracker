"""Parser for the WSJT-X UDP NetworkMessage protocol.

Messages are Qt QDataStream encoded, big-endian: a header of quint32 magic,
quint32 schema and quint32 message type, then a utf8 client id, then the
message body. Only the messages the integration needs are decoded in full;
any other well-formed message is returned as ``Other``.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

MAGIC = 0xADBCCBDA
SCHEMAS = (2, 3)
_NULL = 0xFFFFFFFF


@dataclass(frozen=True)
class Heartbeat:
    client_id: str
    max_schema: int
    version: str
    revision: str


@dataclass(frozen=True)
class Status:
    client_id: str
    dial_frequency: int
    mode: str
    tx_enabled: bool
    transmitting: bool
    decoding: bool


@dataclass(frozen=True)
class Close:
    client_id: str


@dataclass(frozen=True)
class Other:
    client_id: str
    msg_type: int


Packet = Heartbeat | Status | Close | Other


class _Reader:
    def __init__(self, data: bytes) -> None:
        self._data = data
        self._pos = 0

    def _take(self, size: int) -> bytes:
        end = self._pos + size
        if end > len(self._data):
            raise struct.error("short read")
        chunk = self._data[self._pos : end]
        self._pos = end
        return chunk

    def u32(self) -> int:
        return struct.unpack(">I", self._take(4))[0]

    def u64(self) -> int:
        return struct.unpack(">Q", self._take(8))[0]

    def boolean(self) -> bool:
        return self._take(1) != b"\x00"

    def utf8(self) -> str:
        length = self.u32()
        if length == _NULL:
            return ""
        return self._take(length).decode()


def parse_packet(data: bytes) -> Packet | None:
    """Return the decoded packet, or None for anything that isn't a valid WSJT-X message."""
    try:
        reader = _Reader(data)
        if reader.u32() != MAGIC or reader.u32() not in SCHEMAS:
            return None
        msg_type = reader.u32()
        client_id = reader.utf8()
        match msg_type:
            case 0:
                return Heartbeat(client_id, reader.u32(), reader.utf8(), reader.utf8())
            case 1:
                dial = reader.u64()
                mode = reader.utf8()
                for _ in range(3):  # dx call, report, tx mode
                    reader.utf8()
                return Status(
                    client_id,
                    dial,
                    mode,
                    reader.boolean(),
                    reader.boolean(),
                    reader.boolean(),
                )
            case 6:
                return Close(client_id)
        return Other(client_id, msg_type)
    except struct.error, UnicodeDecodeError:
        return None
