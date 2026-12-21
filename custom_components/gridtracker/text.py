"""Editable wanted lists: callsigns, CQ zones and states."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.components.text import TextEntity, TextMode
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import GridTrackerConfigEntry, GridTrackerRuntime
from .entity import GridTrackerEntity
from .roster import (
    MAX_STATE_LEN,
    parse_wanted_calls,
    parse_wanted_states,
    parse_wanted_zones,
)

# key -> (runtime attribute, parser, async_set_wanted keyword)
WANTED: dict[str, tuple[str, Callable[[str], list[Any]], str]] = {
    "wanted_callsigns": ("wanted_calls", parse_wanted_calls, "calls"),
    "wanted_cq_zones": ("wanted_zones", parse_wanted_zones, "zones"),
    "wanted_states": ("wanted_states", parse_wanted_states, "states"),
}


class WantedText(GridTrackerEntity, TextEntity):
    _attr_mode = TextMode.TEXT
    _attr_native_max = MAX_STATE_LEN
    _attr_native_min = 0

    def __init__(self, runtime: GridTrackerRuntime, key: str) -> None:
        super().__init__(runtime, key)
        self._attribute, self._parse, self._keyword = WANTED[key]

    @property
    def native_value(self) -> str:
        return ", ".join(str(v) for v in getattr(self.runtime, self._attribute))

    async def async_set_value(self, value: str) -> None:
        try:
            parsed = self._parse(value)
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err
        await self.runtime.async_set_wanted(**{self._keyword: parsed})


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GridTrackerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities(WantedText(entry.runtime_data, key) for key in WANTED)
