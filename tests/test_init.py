import socket
from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    async_capture_events,
    async_fire_mqtt_message,
    async_fire_time_changed,
)

from custom_components.gridtracker.const import (
    CONF_USE_GRIDTRACKER,
    CONF_WANTED_CALLS,
    CONF_WANTED_STATES,
    CONF_WANTED_ZONES,
    EVENT_WANTED,
)
from tests.conftest import TOPIC, make_entry, now, send_udp, setup_entry
from tests.roster_util import roster_payload
from tests.wsjtx_encode import encode_close, encode_status

# HA's MQTT client leaves its own periodic timer behind in tests using mqtt_mock.
mqtt_timers = pytest.mark.parametrize("expected_lingering_timers", [True])


async def _gt_entry(hass, port, **options):
    return await setup_entry(
        hass, make_entry(port, **{CONF_USE_GRIDTRACKER: True, **options})
    )


async def test_setup_port_in_use_not_ready(hass: HomeAssistant, free_port):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("0.0.0.0", free_port))
        entry = await setup_entry(hass, make_entry(free_port))
        assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_unload_releases_port(hass: HomeAssistant, free_port):
    entry = await setup_entry(hass, make_entry(free_port))
    assert entry.state is ConfigEntryState.LOADED
    assert await hass.config_entries.async_unload(entry.entry_id)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("0.0.0.0", free_port))  # would raise if still bound


async def test_udp_status_updates_state(hass: HomeAssistant, free_port):
    entry = await setup_entry(hass, make_entry(free_port))
    await send_udp(hass, free_port, encode_status(tx_enabled=True))
    assert entry.runtime_data.state(now()) == "enabled"


async def test_garbage_udp_ignored(hass: HomeAssistant, free_port):
    entry = await setup_entry(hass, make_entry(free_port))
    await send_udp(hass, free_port, b"\x00garbage")
    assert entry.runtime_data.state(now()) == "idle"
    assert entry.state is ConfigEntryState.LOADED


async def test_gridtracker_needs_mqtt(hass: HomeAssistant, free_port):
    entry = await _gt_entry(hass, free_port)
    assert entry.state is ConfigEntryState.SETUP_RETRY


@mqtt_timers
async def test_roster_message_fires_event_once(
    hass: HomeAssistant, mqtt_mock, free_port
):
    events = async_capture_events(hass, EVENT_WANTED)
    entry = await _gt_entry(hass, free_port, **{CONF_WANTED_CALLS: ["W1AC", "KA0SPM"]})
    async_fire_mqtt_message(hass, TOPIC, roster_payload(now()))
    await hass.async_block_till_done()
    assert [e.data["call"] for e in events] == ["KA0SPM"]  # W1AC is worked
    assert events[0].data["message"] == "Callsign KA0SPM seen"
    async_fire_mqtt_message(hass, TOPIC, roster_payload(now()))
    await hass.async_block_till_done()
    assert len(events) == 1
    assert entry.runtime_data.available_roster


@mqtt_timers
async def test_station_leaving_and_returning_fires_again(
    hass: HomeAssistant, mqtt_mock, free_port
):
    events = async_capture_events(hass, EVENT_WANTED)
    await _gt_entry(hass, free_port, **{CONF_WANTED_ZONES: [5]})
    async_fire_mqtt_message(hass, TOPIC, roster_payload(now()))
    async_fire_mqtt_message(hass, TOPIC, roster_payload(now(), WB4EWS=None))
    async_fire_mqtt_message(hass, TOPIC, roster_payload(now()))
    await hass.async_block_till_done()
    assert [e.data["call"] for e in events] == ["WB4EWS", "WB4EWS"]
    assert events[0].data["message"] == "Zone 5 seen"


@mqtt_timers
async def test_state_rule_and_malformed_payload(
    hass: HomeAssistant, mqtt_mock, free_port
):
    events = async_capture_events(hass, EVENT_WANTED)
    entry = await _gt_entry(hass, free_port, **{CONF_WANTED_STATES: ["US-MO"]})
    async_fire_mqtt_message(hass, TOPIC, b"not json")
    await hass.async_block_till_done()
    assert entry.runtime_data.roster is None
    async_fire_mqtt_message(
        hass, TOPIC, roster_payload(now(), KA0SPM={"state": "US-MO"})
    )
    await hass.async_block_till_done()
    assert [e.data["message"] for e in events] == ["State MO seen"]


@mqtt_timers
async def test_stale_retained_roster_ignored(hass: HomeAssistant, mqtt_mock, free_port):
    events = async_capture_events(hass, EVENT_WANTED)
    entry = await _gt_entry(hass, free_port, **{CONF_WANTED_CALLS: ["KA0SPM"]})
    async_fire_mqtt_message(hass, TOPIC, roster_payload(now() - 660), retain=True)
    await hass.async_block_till_done()
    assert events == []
    assert entry.runtime_data.roster is None


@mqtt_timers
async def test_roster_expires_after_10_minutes(
    hass: HomeAssistant, mqtt_mock, free_port
):
    events = async_capture_events(hass, EVENT_WANTED)
    entry = await _gt_entry(hass, free_port, **{CONF_WANTED_CALLS: ["KA0SPM"]})
    async_fire_mqtt_message(hass, TOPIC, roster_payload(now()))
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=601))
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    assert (
        runtime.roster is None
        and runtime.matches == []
        and not runtime.available_roster
    )
    async_fire_mqtt_message(hass, TOPIC, roster_payload(now()))
    await hass.async_block_till_done()
    assert len(events) == 2


@mqtt_timers
async def test_idle_clears_roster(hass: HomeAssistant, mqtt_mock, free_port):
    entry = await _gt_entry(hass, free_port, **{CONF_WANTED_CALLS: ["KA0SPM"]})
    await send_udp(hass, free_port, encode_status())
    async_fire_mqtt_message(hass, TOPIC, roster_payload(now()))
    await hass.async_block_till_done()
    assert entry.runtime_data.roster is not None
    await send_udp(hass, free_port, encode_close())
    assert entry.runtime_data.roster is None


@mqtt_timers
async def test_roster_kept_while_idle_from_start(
    hass: HomeAssistant, mqtt_mock, free_port
):
    """No WSJT-X packets yet: the roster is not dropped (only a transition to idle clears it)."""
    entry = await _gt_entry(hass, free_port)
    async_fire_mqtt_message(hass, TOPIC, roster_payload(now()))
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=30))
    await hass.async_block_till_done()
    assert entry.runtime_data.roster is not None


@mqtt_timers
async def test_set_wanted_does_not_reload(hass: HomeAssistant, mqtt_mock, free_port):
    events = async_capture_events(hass, EVENT_WANTED)
    entry = await _gt_entry(hass, free_port)
    async_fire_mqtt_message(hass, TOPIC, roster_payload(now()))
    await hass.async_block_till_done()
    with patch.object(hass.config_entries, "async_reload") as reload:
        await entry.runtime_data.async_set_wanted(calls=["KA0SPM"])
        await hass.async_block_till_done()
    reload.assert_not_called()
    assert entry.options[CONF_WANTED_CALLS] == ["KA0SPM"]
    assert [e.data["call"] for e in events] == ["KA0SPM"]


@mqtt_timers
async def test_idle_does_not_realert_stations_still_on_air(
    hass: HomeAssistant, mqtt_mock, free_port
):
    """Listen -> idle (e.g. an hour without activity) while GridTracker keeps publishing: no duplicate alerts."""
    events = async_capture_events(hass, EVENT_WANTED)
    entry = await _gt_entry(hass, free_port, **{CONF_WANTED_CALLS: ["KA0SPM"]})
    await send_udp(hass, free_port, encode_status())
    async_fire_mqtt_message(hass, TOPIC, roster_payload(now()))
    await hass.async_block_till_done()
    assert len(events) == 1
    await send_udp(hass, free_port, encode_close())  # state -> idle, roster cleared
    assert entry.runtime_data.roster is None
    async_fire_mqtt_message(hass, TOPIC, roster_payload(now()))
    await hass.async_block_till_done()
    assert len(events) == 1  # KA0SPM never left the air
    async_fire_mqtt_message(hass, TOPIC, roster_payload(now(), KA0SPM=None))
    async_fire_mqtt_message(hass, TOPIC, roster_payload(now()))
    await hass.async_block_till_done()
    assert len(events) == 2  # it left and came back
