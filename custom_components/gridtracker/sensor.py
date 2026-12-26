"""Sensors: WSJT-X state, band, frequency, mode, and GridTracker roster results."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    RestoreSensor,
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

NOTHING_SEEN = "None"  # shown by the wanted sensors; an empty state looks broken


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


def _seen(items: list[str]) -> str:
    return format_calls(items) or NOTHING_SEEN


def _calls_seen(runtime: GridTrackerRuntime) -> str:
    return _seen([m.station.call for m in runtime.matches if "call" in m.reasons])


def _calls_attrs(runtime: GridTrackerRuntime) -> dict[str, Any]:
    stations = [
        event_data(m, runtime.distance_unit)
        for m in runtime.matches
        if "call" in m.reasons
    ]
    return {"count": len(stations), "stations": stations}


def _longest(runtime: GridTrackerRuntime) -> float:
    if runtime.roster is None:
        return 0
    distances = [
        s.distance for s in runtime.roster.stations.values() if s.distance is not None
    ]
    return max(distances, default=0)


@dataclass(frozen=True, kw_only=True)
class GridTrackerSensorDescription(SensorEntityDescription):
    value: Callable[[GridTrackerRuntime], Any]
    attrs: Callable[[GridTrackerRuntime], dict[str, Any]] | None = None
    restore: str | None = None  # runtime attribute to restore after a restart


STATION_SENSORS = (
    GridTrackerSensorDescription(
        key="wsjtx_state",
        device_class=SensorDeviceClass.ENUM,
        options=list(STATES),
        value=lambda rt: rt.state(time.time()),
    ),
    GridTrackerSensorDescription(
        key="band", restore="last_band", value=lambda rt: rt.band
    ),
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
        value=lambda rt: len(rt.roster.stations) if rt.roster else 0,
    ),
    GridTrackerSensorDescription(
        key="longest_distance",
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        value=_longest,
    ),
    GridTrackerSensorDescription(
        key="last_roster",
        device_class=SensorDeviceClass.TIMESTAMP,
        restore="last_roster",
        value=lambda rt: rt.last_roster,
    ),
    GridTrackerSensorDescription(
        key="wanted_calls_seen",
        value=_calls_seen,
        attrs=_calls_attrs,
    ),
    GridTrackerSensorDescription(
        key="wanted_cq_zones_seen",
        value=lambda rt: _seen([str(z) for z in _grouped(rt, "cq_zone", "cqz")]),
        attrs=lambda rt: {
            "count": len(zones := _grouped(rt, "cq_zone", "cqz")),
            "zones": zones,
        },
    ),
    GridTrackerSensorDescription(
        key="wanted_states_seen",
        value=lambda rt: _seen(list(_grouped(rt, "state", "state"))),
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
    def native_value(self) -> Any:
        return self.entity_description.value(self.runtime)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.attrs is None:
            return None
        return self.entity_description.attrs(self.runtime)


class GridTrackerRestoreSensor(GridTrackerSensor, RestoreSensor):
    """Hands the value from before a restart back to the runtime."""

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        attribute = self.entity_description.restore
        if getattr(self.runtime, attribute) is None and (
            last := await self.async_get_last_sensor_data()
        ):
            setattr(self.runtime, attribute, last.native_value)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GridTrackerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    runtime = entry.runtime_data
    descriptions = STATION_SENSORS + (ROSTER_SENSORS if runtime.use_gridtracker else ())
    async_add_entities(
        (GridTrackerRestoreSensor if d.restore else GridTrackerSensor)(runtime, d)
        for d in descriptions
    )
