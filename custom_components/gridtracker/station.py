"""WSJT-X station state: idle / listen / enabled / transmit, plus band and frequency."""

from __future__ import annotations

from dataclasses import dataclass

from .wsjtx import Close, Packet, Status

STATES = ("idle", "listen", "enabled", "transmit")  # ascending priority

# (band, low Hz, high Hz), inclusive
BANDS = (
    ("160m", 1_800_000, 2_000_000),
    ("80m", 3_500_000, 4_000_000),
    ("60m", 5_250_000, 5_450_000),
    ("40m", 7_000_000, 7_300_000),
    ("30m", 10_100_000, 10_150_000),
    ("20m", 14_000_000, 14_350_000),
    ("17m", 18_068_000, 18_168_000),
    ("15m", 21_000_000, 21_450_000),
    ("12m", 24_890_000, 24_990_000),
    ("10m", 28_000_000, 29_700_000),
    ("6m", 50_000_000, 54_000_000),
    ("2m", 144_000_000, 148_000_000),
    ("1.25m", 222_000_000, 225_000_000),
    ("70cm", 420_000_000, 450_000_000),
)


def band_for_frequency(hz: int) -> str | None:
    for band, low, high in BANDS:
        if low <= hz <= high:
            return band
    return None


@dataclass
class _Instance:
    last_packet: float
    last_activity: float | None = None
    closed: bool = False
    status: Status | None = None

    def state(self, now: float, idle_timeout_s: float, silence_s: float) -> str:
        if self.closed or self.status is None or now - self.last_packet > silence_s:
            return "idle"
        if self.status.transmitting:
            return "transmit"
        if self.status.tx_enabled:
            return "enabled"
        if self.last_activity is None or now - self.last_activity > idle_timeout_s:
            return "idle"
        return "listen"


class StationTracker:
    """Tracks every WSJT-X instance sending to us and summarises them."""

    def __init__(self, idle_timeout_s: float, silence_s: float = 60) -> None:
        self._idle_timeout_s = idle_timeout_s
        self._silence_s = silence_s
        self._instances: dict[str, _Instance] = {}

    def update(self, packet: Packet, now: float) -> None:
        inst = self._instances.get(packet.client_id)
        if inst is None:
            inst = self._instances[packet.client_id] = _Instance(last_packet=now)
        inst.last_packet = now
        if isinstance(packet, Close):
            inst.closed = True
            return
        inst.closed = False
        if isinstance(packet, Status):
            previous = inst.status
            if (
                previous is None
                or previous.dial_frequency != packet.dial_frequency
                or packet.tx_enabled
                or packet.transmitting
            ):
                inst.last_activity = now
            inst.status = packet

    def state(self, now: float) -> str:
        states = [
            i.state(now, self._idle_timeout_s, self._silence_s)
            for i in self._instances.values()
        ]
        return max(states, key=STATES.index, default="idle")

    def _latest(self) -> Status | None:
        active = [i for i in self._instances.values() if i.status is not None]
        if not active:
            return None
        return max(active, key=lambda i: i.last_activity or 0).status

    @property
    def dial_frequency(self) -> int | None:
        latest = self._latest()
        return latest.dial_frequency if latest else None

    @property
    def mode(self) -> str | None:
        latest = self._latest()
        return latest.mode if latest else None

    @property
    def band(self) -> str | None:
        dial = self.dial_frequency
        return band_for_frequency(dial) if dial is not None else None
