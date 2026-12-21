"""Sensors: WSJT-X state, band, frequency, mode, and GridTracker roster results."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import UnitOfFrequency, UnitOfLength
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import GridTrackerConfigEntry, GridTrackerRuntime
from .entity import GridTrackerEntity
from .roster import event_data, format_calls
from .station import STATES


def _grouped(
    runtime: GridTrackerRuntime, reason: str, attr: str
) -> dict[Any, list[str]]:
    groups: dict[Any, list[str]] = {}
    for match in runtime.matches:
        if reason in match.reasons:
            groups.setdefault(getattr(match.station, attr), []).append(
                match.station.call
            )
    return dict(sorted(groups.items()))


def _calls_seen(runtime: GridTrackerRuntime) -> str:
    return format_calls(
        [m.station.call for m in runtime.matches if "call" in m.reasons]
    )


def _calls_attrs(runtime: GridTrackerRuntime) -> dict[str, Any]:
    stations = [
        event_data(m, runtime.distance_unit)
        for m in runtime.matches
        if "call" in m.reasons
    ]
    return {"count": len(stations), "stations": stations}


def _longest(runtime: GridTrackerRuntime) -> float | None:
    distances = [
        s.distance for s in runtime.roster.stations.values() if s.distance is not None
    ]
    return max(distances, default=None)


@dataclass(frozen=True, kw_only=True)
class GridTrackerSensorDescription(SensorEntityDescription):
    value: Callable[[GridTrackerRuntime], Any]
    attrs: Callable[[GridTrackerRuntime], dict[str, Any]] | None = None
    roster: bool = False


STATION_SENSORS = (
    GridTrackerSensorDescription(
        key="wsjtx_state",
        device_class=SensorDeviceClass.ENUM,
        options=list(STATES),
        value=lambda rt: rt.state(time.time()),
    ),
    GridTrackerSensorDescription(key="band", value=lambda rt: rt.station.band),
    GridTrackerSensorDescription(
        key="dial_frequency",
        device_class=SensorDeviceClass.FREQUENCY,
        native_unit_of_measurement=UnitOfFrequency.MEGAHERTZ,
        suggested_display_precision=6,
        value=lambda rt: (
            round(rt.station.dial_frequency / 1e6, 6)
            if rt.station.dial_frequency is not None
            else None
        ),
    ),
    GridTrackerSensorDescription(key="mode", value=lambda rt: rt.station.mode),
)

ROSTER_SENSORS = (
    GridTrackerSensorDescription(
        key="roster_stations",
        state_class=SensorStateClass.MEASUREMENT,
        roster=True,
        value=lambda rt: len(rt.roster.stations),
    ),
    GridTrackerSensorDescription(
        key="longest_distance",
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        roster=True,
        value=_longest,
    ),
    GridTrackerSensorDescription(
        key="last_roster",
        device_class=SensorDeviceClass.TIMESTAMP,
        roster=True,
        value=lambda rt: datetime.fromtimestamp(rt.roster.received, UTC),
    ),
    GridTrackerSensorDescription(
        key="wanted_calls_seen",
        roster=True,
        value=_calls_seen,
        attrs=_calls_attrs,
    ),
    GridTrackerSensorDescription(
        key="wanted_cq_zones_seen",
        roster=True,
        value=lambda rt: format_calls([str(z) for z in _grouped(rt, "cq_zone", "cqz")]),
        attrs=lambda rt: {
            "count": len(zones := _grouped(rt, "cq_zone", "cqz")),
            "zones": zones,
        },
    ),
    GridTrackerSensorDescription(
        key="wanted_states_seen",
        roster=True,
        value=lambda rt: format_calls(list(_grouped(rt, "state", "state"))),
        attrs=lambda rt: {
            "count": len(states := _grouped(rt, "state", "state")),
            "states": states,
        },
    ),
)


class GridTrackerSensor(GridTrackerEntity, SensorEntity):
    entity_description: GridTrackerSensorDescription

    def __init__(
        self, runtime: GridTrackerRuntime, description: GridTrackerSensorDescription
    ) -> None:
        super().__init__(runtime, description.key)
        self.entity_description = description
        if description.key == "longest_distance":
            self._attr_native_unit_of_measurement = (
                UnitOfLength.KILOMETERS
                if runtime.distance_unit == "km"
                else UnitOfLength.MILES
            )

    @property
    def available(self) -> bool:
        return not self.entity_description.roster or self.runtime.available_roster

    @property
    def native_value(self) -> Any:
        if not self.available:
            return None
        return self.entity_description.value(self.runtime)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.attrs is None or not self.available:
            return None
        return self.entity_description.attrs(self.runtime)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GridTrackerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    runtime = entry.runtime_data
    descriptions = STATION_SENSORS + (ROSTER_SENSORS if runtime.use_gridtracker else ())
    async_add_entities(GridTrackerSensor(runtime, d) for d in descriptions)
