"""Setup and options forms."""

from collections.abc import Mapping
from typing import Any

import probatio
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
)

from .const import (
    CONF_DISTANCE_UNIT,
    CONF_IDLE_TIMEOUT,
    CONF_PORT,
    CONF_TOPIC,
    CONF_USE_GRIDTRACKER,
    CONF_WANTED_CALLS,
    CONF_WANTED_STATES,
    CONF_WANTED_ZONES,
    DEFAULT_DISTANCE_UNIT,
    DEFAULT_IDLE_TIMEOUT,
    DEFAULT_PORT,
    DEFAULT_TOPIC,
    DOMAIN,
)

DEFAULTS = {
    CONF_PORT: DEFAULT_PORT,
    CONF_USE_GRIDTRACKER: True,
    CONF_TOPIC: DEFAULT_TOPIC,
    CONF_DISTANCE_UNIT: DEFAULT_DISTANCE_UNIT,
    CONF_IDLE_TIMEOUT: DEFAULT_IDLE_TIMEOUT,
}
WANTED_DEFAULTS = {CONF_WANTED_CALLS: [], CONF_WANTED_ZONES: [], CONF_WANTED_STATES: []}


def _number(minimum: int, maximum: int, unit: str | None = None) -> NumberSelector:
    config = NumberSelectorConfig(
        min=minimum, max=maximum, step=1, mode=NumberSelectorMode.BOX
    )
    if unit:
        config["unit_of_measurement"] = unit
    return NumberSelector(config)


def _schema(values: Mapping[str, Any]) -> probatio.Schema:
    selectors = {
        CONF_PORT: _number(1, 65535),
        CONF_USE_GRIDTRACKER: BooleanSelector(),
        CONF_TOPIC: TextSelector(),
        CONF_DISTANCE_UNIT: SelectSelector(SelectSelectorConfig(options=["mi", "km"])),
        CONF_IDLE_TIMEOUT: _number(1, 1440, "min"),
    }
    return probatio.Schema(
        {
            probatio.Required(key, default=values.get(key, DEFAULTS[key])): selector
            for key, selector in selectors.items()
        }
    )


def _clean(user_input: Mapping[str, Any]) -> dict[str, Any]:
    return {
        **user_input,
        CONF_PORT: int(user_input[CONF_PORT]),
        CONF_IDLE_TIMEOUT: int(user_input[CONF_IDLE_TIMEOUT]),
    }


def _errors(hass: HomeAssistant, user_input: Mapping[str, Any]) -> dict[str, str]:
    if user_input[CONF_USE_GRIDTRACKER] and not hass.config_entries.async_entries(
        "mqtt"
    ):
        return {"base": "mqtt_missing"}
    return {}


class GridTrackerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up the GridTracker integration."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _errors(self.hass, user_input)
            if not errors:
                return self.async_create_entry(
                    title="GridTracker",
                    data={},
                    options={**_clean(user_input), **WANTED_DEFAULTS},
                )
        return self.async_show_form(
            step_id="user", data_schema=_schema(user_input or {}), errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> GridTrackerOptionsFlow:
        return GridTrackerOptionsFlow()


class GridTrackerOptionsFlow(OptionsFlowWithReload):
    """Change settings; the wanted lists are kept as they are."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _errors(self.hass, user_input)
            if not errors:
                return self.async_create_entry(
                    data={**self.config_entry.options, **_clean(user_input)}
                )
        return self.async_show_form(
            step_id="init",
            data_schema=_schema(user_input or self.config_entry.options),
            errors=errors,
        )
