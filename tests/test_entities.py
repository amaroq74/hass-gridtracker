from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from homeassistant.components.sensor import SensorExtraStoredData
from homeassistant.const import STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM
from pytest_homeassistant_custom_component.common import (
    async_capture_events,
    async_fire_mqtt_message,
    async_fire_time_changed,
    mock_restore_cache_with_extra_data,
)

from custom_components.gridtracker.const import CONF_USE_GRIDTRACKER, EVENT_WANTED
from tests.conftest import TOPIC, make_entry, now, send_udp, setup_entry
from tests.roster_util import roster_payload
from tests.wsjtx_encode import encode_status

mqtt_timers = pytest.mark.parametrize("expected_lingering_timers", [True])

BASE = [
    "sensor.gridtracker_wsjt_x_state",
    "sensor.gridtracker_band",
    "sensor.gridtracker_dial_frequency",
    "sensor.gridtracker_mode",
    "text.gridtracker_wanted_callsigns",
    "text.gridtracker_wanted_cq_zones",
    "text.gridtracker_wanted_states",
]
ROSTER = [
    "sensor.gridtracker_roster_stations",
    "sensor.gridtracker_longest_distance",
    "sensor.gridtracker_last_roster",
    "sensor.gridtracker_wanted_calls_seen",
    "sensor.gridtracker_wanted_cq_zones_seen",
    "sensor.gridtracker_wanted_states_seen",
]


async def _gt(hass, port):
    return await setup_entry(hass, make_entry(port, **{CONF_USE_GRIDTRACKER: True}))


async def _set_text(hass, entity_id, value):
    await hass.services.async_call(
        "text", "set_value", {"entity_id": entity_id, "value": value}, blocking=True
    )
    await hass.async_block_till_done()


@mqtt_timers
async def test_entities_created(hass: HomeAssistant, mqtt_mock, free_port):
    await _gt(hass, free_port)
    for entity_id in BASE + ROSTER:
        assert hass.states.get(entity_id) is not None, entity_id


async def test_entities_without_gridtracker(hass: HomeAssistant, free_port):
    await setup_entry(hass, make_entry(free_port))
    for entity_id in BASE:
        assert hass.states.get(entity_id) is not None, entity_id
    for entity_id in ROSTER:
        assert hass.states.get(entity_id) is None, entity_id


async def test_state_sensor_follows_udp(hass: HomeAssistant, free_port):
    await setup_entry(hass, make_entry(free_port))
    assert hass.states.get("sensor.gridtracker_wsjt_x_state").state == "idle"
    await send_udp(hass, free_port, encode_status(tx_enabled=True))
    assert hass.states.get("sensor.gridtracker_wsjt_x_state").state == "enabled"
    assert hass.states.get("sensor.gridtracker_band").state == "20m"
    assert float(
        hass.states.get("sensor.gridtracker_dial_frequency").state
    ) == pytest.approx(14.074)
    assert hass.states.get("sensor.gridtracker_mode").state == "FT8"


def _assert_no_roster(hass: HomeAssistant) -> None:
    assert hass.states.get("sensor.gridtracker_roster_stations").state == "0"
    assert float(hass.states.get("sensor.gridtracker_longest_distance").state) == 0
    for entity_id, attr, empty in (
        ("sensor.gridtracker_wanted_calls_seen", "stations", []),
        ("sensor.gridtracker_wanted_cq_zones_seen", "zones", {}),
        ("sensor.gridtracker_wanted_states_seen", "states", {}),
    ):
        state = hass.states.get(entity_id)
        assert state.state == "None", entity_id
        assert state.attributes["count"] == 0 and state.attributes[attr] == empty


@mqtt_timers
async def test_roster_sensors_before_and_after_roster(
    hass: HomeAssistant, mqtt_mock, free_port
):
    hass.config.units = (
        US_CUSTOMARY_SYSTEM  # HA shows distances in the user's unit system
    )
    await _gt(hass, free_port)
    _assert_no_roster(hass)
    assert hass.states.get("sensor.gridtracker_last_roster").state == STATE_UNKNOWN
    async_fire_mqtt_message(hass, TOPIC, roster_payload(now()))
    await hass.async_block_till_done()
    assert hass.states.get("sensor.gridtracker_roster_stations").state == "3"
    distance = hass.states.get("sensor.gridtracker_longest_distance")
    assert (
        float(distance.state) == 1595
        and distance.attributes["unit_of_measurement"] == "mi"
    )
    assert hass.states.get("sensor.gridtracker_last_roster").state != STATE_UNKNOWN
    assert hass.states.get("sensor.gridtracker_wanted_calls_seen").state == "None"


@mqtt_timers
async def test_roster_sensors_reset_on_expiry(
    hass: HomeAssistant, mqtt_mock, free_port
):
    await _gt(hass, free_port)
    await _set_text(hass, "text.gridtracker_wanted_callsigns", "KA0SPM")
    async_fire_mqtt_message(hass, TOPIC, roster_payload(now()))
    await hass.async_block_till_done()
    assert hass.states.get("sensor.gridtracker_wanted_calls_seen").state == "KA0SPM"
    last = hass.states.get("sensor.gridtracker_last_roster").state
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=601))
    await hass.async_block_till_done()
    _assert_no_roster(hass)
    assert hass.states.get("sensor.gridtracker_last_roster").state == last


@mqtt_timers
async def test_roster_sensors_reset_when_wsjtx_goes_silent(
    hass: HomeAssistant, mqtt_mock, free_port
):
    """No Close packet and no further updates: the periodic check resets the values."""
    await _gt(hass, free_port)
    await send_udp(hass, free_port, encode_status())
    async_fire_mqtt_message(hass, TOPIC, roster_payload(now()))
    await hass.async_block_till_done()
    assert hass.states.get("sensor.gridtracker_roster_stations").state == "3"
    later = now() + 61
    with patch("custom_components.gridtracker.time.time", return_value=later):
        # 20 s past the patched clock: one periodic check, well before roster expiry
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=81))
        await hass.async_block_till_done()
        assert hass.states.get("sensor.gridtracker_wsjt_x_state").state == "idle"
    _assert_no_roster(hass)


@mqtt_timers
async def test_last_roster_restored_after_restart(
    hass: HomeAssistant, mqtt_mock, free_port
):
    received = datetime(2026, 12, 20, 18, 30, tzinfo=UTC)
    entity_id = "sensor.gridtracker_last_roster"
    mock_restore_cache_with_extra_data(
        hass,
        [
            (
                State(entity_id, received.isoformat()),
                SensorExtraStoredData(received, None).as_dict(),
            )
        ],
    )
    await _gt(hass, free_port)
    assert hass.states.get(entity_id).state == received.isoformat()
    _assert_no_roster(hass)


async def test_band_restored_after_restart(hass: HomeAssistant, free_port):
    entity_id = "sensor.gridtracker_band"
    mock_restore_cache_with_extra_data(
        hass,
        [(State(entity_id, "40m"), SensorExtraStoredData("40m", None).as_dict())],
    )
    await setup_entry(hass, make_entry(free_port))
    assert hass.states.get(entity_id).state == "40m"
    await send_udp(hass, free_port, encode_status())
    assert hass.states.get(entity_id).state == "20m"


async def test_band_kept_without_dial_frequency(hass: HomeAssistant, free_port):
    """A frequency of 0 (no radio) keeps the last band; a real one outside the bands doesn't."""
    await setup_entry(hass, make_entry(free_port))
    await send_udp(hass, free_port, encode_status())
    await send_udp(hass, free_port, encode_status(dial=0))
    assert hass.states.get("sensor.gridtracker_band").state == "20m"
    await send_udp(hass, free_port, encode_status(dial=70_154_000))
    assert hass.states.get("sensor.gridtracker_band").state == STATE_UNKNOWN


@mqtt_timers
async def test_wanted_seen_sensors(hass: HomeAssistant, mqtt_mock, free_port):
    await _gt(hass, free_port)
    await _set_text(hass, "text.gridtracker_wanted_callsigns", "KA0SPM")
    await _set_text(hass, "text.gridtracker_wanted_cq_zones", "5")
    async_fire_mqtt_message(hass, TOPIC, roster_payload(now()))
    await hass.async_block_till_done()
    calls = hass.states.get("sensor.gridtracker_wanted_calls_seen")
    assert calls.state == "KA0SPM" and calls.attributes["count"] == 1
    assert calls.attributes["stations"][0]["call"] == "KA0SPM"
    zones = hass.states.get("sensor.gridtracker_wanted_cq_zones_seen")
    assert zones.state == "5" and zones.attributes["zones"] == {
        5: ["WB4EWS"]
    }  # W1AC is worked
    await _set_text(hass, "text.gridtracker_wanted_states", "KS")
    assert (
        hass.states.get("sensor.gridtracker_wanted_states_seen").state == "None"
    )  # W1AC (US-KS) worked
    await _set_text(hass, "text.gridtracker_wanted_states", "MO")
    async_fire_mqtt_message(
        hass, TOPIC, roster_payload(now(), KA0SPM={"state": "US-MO"})
    )
    await hass.async_block_till_done()
    st = hass.states.get("sensor.gridtracker_wanted_states_seen")
    assert st.state == "US-MO" and st.attributes["states"] == {"US-MO": ["KA0SPM"]}
    assert hass.states.get("text.gridtracker_wanted_states").state == "US-MO"


@mqtt_timers
async def test_wanted_edit_reevaluates_roster(
    hass: HomeAssistant, mqtt_mock, free_port
):
    events = async_capture_events(hass, EVENT_WANTED)
    await _gt(hass, free_port)
    async_fire_mqtt_message(hass, TOPIC, roster_payload(now()))
    await hass.async_block_till_done()
    await _set_text(hass, "text.gridtracker_wanted_callsigns", "ka0spm")
    assert hass.states.get("text.gridtracker_wanted_callsigns").state == "KA0SPM"
    assert hass.states.get("sensor.gridtracker_wanted_calls_seen").state == "KA0SPM"
    assert len(events) == 1
    await _set_text(hass, "text.gridtracker_wanted_callsigns", "")
    assert hass.states.get("sensor.gridtracker_wanted_calls_seen").state == "None"
    assert len(events) == 1
    await _set_text(hass, "text.gridtracker_wanted_callsigns", "KA0SPM")
    assert len(events) == 2


async def test_text_rejects_too_long(hass: HomeAssistant, free_port):
    await setup_entry(hass, make_entry(free_port))
    with pytest.raises((ServiceValidationError, ValueError)):
        await _set_text(hass, "text.gridtracker_wanted_callsigns", "K1ABC " * 43)
    assert hass.states.get("text.gridtracker_wanted_callsigns").state == ""


async def test_text_rejects_bad_zone(hass: HomeAssistant, free_port):
    await setup_entry(hass, make_entry(free_port))
    with pytest.raises(ServiceValidationError):
        await _set_text(hass, "text.gridtracker_wanted_cq_zones", "41")
    assert hass.states.get("text.gridtracker_wanted_cq_zones").state == ""
