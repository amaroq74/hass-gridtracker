from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.gridtracker.const import (
    CONF_DISTANCE_UNIT,
    CONF_IDLE_TIMEOUT,
    CONF_PORT,
    CONF_TOPIC,
    CONF_USE_GRIDTRACKER,
    CONF_WANTED_CALLS,
    DOMAIN,
)
from tests.conftest import make_entry, setup_entry

USER = {
    CONF_PORT: 2237,
    CONF_USE_GRIDTRACKER: False,
    CONF_TOPIC: "gridtracker/+/roster",
    CONF_DISTANCE_UNIT: "mi",
    CONF_IDLE_TIMEOUT: 60,
}


async def test_user_flow_creates_entry(hass: HomeAssistant, free_port):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER, CONF_PORT: free_port}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "GridTracker"
    assert result["options"][CONF_PORT] == free_port
    assert result["options"][CONF_WANTED_CALLS] == []


async def test_flow_requires_mqtt_when_gridtracker_on(hass: HomeAssistant):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER, CONF_USE_GRIDTRACKER: True}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "mqtt_missing"}


async def test_single_instance_abort(hass: HomeAssistant, free_port):
    await setup_entry(hass, make_entry(free_port))
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_options_flow_updates_and_reloads(hass: HomeAssistant, free_port):
    entry = await setup_entry(
        hass, make_entry(free_port, **{CONF_WANTED_CALLS: ["RI1FJL"]})
    )
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**USER, CONF_PORT: free_port, CONF_IDLE_TIMEOUT: 30}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_IDLE_TIMEOUT] == 30
    assert entry.options[CONF_WANTED_CALLS] == [
        "RI1FJL"
    ]  # wanted lists survive the options form
    assert entry.state is config_entries.ConfigEntryState.LOADED
