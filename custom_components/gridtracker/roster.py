"""GridTracker2 call roster: parsing, wanted lists, matching and alert tracking."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

MAX_STATE_LEN = 255
_SPLIT = re.compile(r"[,\s]+")
_CALL = re.compile(r"^[A-Z0-9/]{3,15}$")
_STATE = re.compile(r"^[A-Z]{2}-[A-Z0-9]{1,3}$")
REASONS = ("call", "cq_zone", "state")


@dataclass(frozen=True)
class Station:
    call: str
    band: str
    mode: str
    freq: int | None
    cqz: int | None
    grid: str
    dxcc_name: str
    state: str | None
    distance: float | None
    worked: bool
    heard: float


@dataclass(frozen=True)
class Roster:
    stations: dict[str, Station]
    received: float


@dataclass(frozen=True)
class Match:
    station: Station
    reasons: tuple[str, ...]


def _int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(str(value).strip())
    except ValueError:
        return None


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _station(call: str, entry: dict[str, Any]) -> Station:
    flags = entry.get("callFlags")
    state = entry.get("state")
    return Station(
        call=call.upper(),
        band=str(entry.get("band") or ""),
        mode=str(entry.get("mode") or ""),
        freq=_int(entry.get("freq")),
        cqz=_int(entry.get("cqz")),
        grid=str(entry.get("grid") or ""),
        dxcc_name=str(entry.get("dxccName") or ""),
        state=state.strip().upper()
        if isinstance(state, str) and state.strip()
        else None,
        distance=_number(entry.get("distance")),
        worked=isinstance(flags, dict) and flags.get("worked") is True,
        heard=_number(entry.get("age")) or 0.0,
    )


def parse_roster(
    payload: bytes | str, now: float, max_age_s: float = 600
) -> Roster | None:
    """Parse a cr-alert.json payload; None if it is not a JSON object or is stale."""
    try:
        data = json.loads(payload)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    stations = {
        call.upper(): _station(call, entry)
        for call, entry in data.items()
        if isinstance(entry, dict)
    }
    if stations and max(s.heard for s in stations.values()) < now - max_age_s:
        return None
    return Roster(stations=stations, received=now)


def _tokens(text: str) -> list[str]:
    if len(text) > MAX_STATE_LEN:
        raise ValueError(f"too long ({len(text)} > {MAX_STATE_LEN} characters)")
    return [t for t in _SPLIT.split(text.strip().upper()) if t]


def _dedupe(items: list) -> list:
    return list(dict.fromkeys(items))


def _fits(items: list) -> list:
    """The list is shown joined with ', '; that must fit an HA state (255 characters)."""
    shown = ", ".join(str(item) for item in items)
    if len(shown) > MAX_STATE_LEN:
        raise ValueError(
            f"too many entries: {len(shown)} characters when listed, limit {MAX_STATE_LEN}"
        )
    return items


def parse_wanted_calls(text: str) -> list[str]:
    calls = _tokens(text)
    for call in calls:
        if not _CALL.match(call):
            raise ValueError(f"not a callsign: {call}")
    return _fits(_dedupe(calls))


def parse_wanted_zones(text: str) -> list[int]:
    zones = []
    for token in _tokens(text):
        zone = _int(token)
        if zone is None or not 1 <= zone <= 40:
            raise ValueError(f"not a CQ zone (1-40): {token}")
        zones.append(zone)
    return _fits(sorted(set(zones)))


def parse_wanted_states(text: str) -> list[str]:
    states = []
    for token in _tokens(text):
        code = f"US-{token}" if re.fullmatch(r"[A-Z]{2}", token) else token
        if not _STATE.match(code):
            raise ValueError(f"not a state code (e.g. CA or CA-BC): {token}")
        states.append(code)
    return _fits(sorted(set(states)))


def format_calls(items: list[str]) -> str:
    """Join with ', ', trimmed to 255 characters with a '+N more' suffix."""
    text = ", ".join(items)
    if len(text) <= MAX_STATE_LEN:
        return text
    for shown in range(len(items) - 1, -1, -1):
        rest = len(items) - shown
        text = ", ".join([*items[:shown], f"+{rest} more"])
        if len(text) <= MAX_STATE_LEN:
            return text
    return f"+{len(items)} more"


def match_roster(
    roster: Roster | None, calls: list[str], zones: list[int], states: list[str]
) -> list[Match]:
    """Unworked stations matching any rule, in roster order."""
    if roster is None:
        return []
    wanted_calls, wanted_zones, wanted_states = set(calls), set(zones), set(states)
    matches = []
    for station in roster.stations.values():
        if station.worked:
            continue
        reasons = tuple(
            reason
            for reason, hit in (
                ("call", station.call in wanted_calls),
                ("cq_zone", station.cqz is not None and station.cqz in wanted_zones),
                ("state", station.state is not None and station.state in wanted_states),
            )
            if hit
        )
        if reasons:
            matches.append(Match(station, reasons))
    return matches


def _message(match: Match) -> str:
    s = match.station
    parts = []
    if "call" in match.reasons:
        parts.append(f"Callsign {s.call} seen")
    if "cq_zone" in match.reasons:
        parts.append(f"Zone {s.cqz} seen")
    if "state" in match.reasons:
        parts.append(f"State {s.state.removeprefix('US-')} seen")
    return ", ".join(parts)


def event_data(match: Match, distance_unit: str) -> dict[str, Any]:
    s = match.station
    return {
        "call": s.call,
        "band": s.band,
        "mode": s.mode,
        "freq": s.freq,
        "cqz": s.cqz,
        "grid": s.grid,
        "dxcc_name": s.dxcc_name,
        "state": s.state,
        "distance": s.distance,
        "distance_unit": distance_unit,
        "reasons": list(match.reasons),
        "message": _message(match),
    }


class AlertTracker:
    """Reports each matching station once per continuous appearance in the roster."""

    def __init__(self) -> None:
        self._seen: set[str] = set()

    def update(self, matches: list[Match]) -> list[Match]:
        new = [m for m in matches if m.station.call not in self._seen]
        self._seen = {m.station.call for m in matches}
        return new

    def clear(self) -> None:
        self._seen = set()
