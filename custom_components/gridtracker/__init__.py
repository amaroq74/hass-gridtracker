"""GridTracker: WSJT-X station state and GridTracker2 wanted-station alerts."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.components import mqtt
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later, async_track_time_interval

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
    EVENT_WANTED,
    ROSTER_MAX_AGE_S,
    SIGNAL_UPDATE,
    SILENCE_S,
)
from .roster import (
    AlertTracker,
    Match,
    Roster,
    event_data,
    match_roster,
    parse_roster,
)
from .station import StationTracker
from .wsjtx import parse_packet

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.TEXT]
TICK = timedelta(seconds=15)

type GridTrackerConfigEntry = ConfigEntry[GridTrackerRuntime]


class _UdpProtocol(asyncio.DatagramProtocol):
    def __init__(self, runtime: GridTrackerRuntime) -> None:
        self._runtime = runtime

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        self._runtime.handle_datagram(data)


class GridTrackerRuntime:
    """Everything one config entry runs: UDP listener, roster subscription, alerts."""

    def __init__(self, hass: HomeAssistant, entry: GridTrackerConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        options = entry.options
        self.port: int = options.get(CONF_PORT, DEFAULT_PORT)
        self.use_gridtracker: bool = options.get(CONF_USE_GRIDTRACKER, False)
        self.topic: str = options.get(CONF_TOPIC, DEFAULT_TOPIC)
        self.distance_unit: str = options.get(CONF_DISTANCE_UNIT, DEFAULT_DISTANCE_UNIT)
        idle_min = options.get(CONF_IDLE_TIMEOUT, DEFAULT_IDLE_TIMEOUT)
        self.station = StationTracker(idle_timeout_s=idle_min * 60, silence_s=SILENCE_S)
        self.roster: Roster | None = None
        self.matches: list[Match] = []
        # Last known values: kept when idle, restored by the sensors after a restart.
        self.last_roster: datetime | None = None
        self.last_band: str | None = None
        self._alerts = AlertTracker()
        self._transport: asyncio.DatagramTransport | None = None
        self._cancel_expiry: CALLBACK_TYPE | None = None
        self._last_state = "idle"
        self._unsubs: list[CALLBACK_TYPE] = []

    # ---- wanted lists (stored in the entry options) --------------------------------
    @property
    def wanted_calls(self) -> list[str]:
        return list(self.entry.options.get(CONF_WANTED_CALLS, []))

    @property
    def wanted_zones(self) -> list[int]:
        return list(self.entry.options.get(CONF_WANTED_ZONES, []))

    @property
    def wanted_states(self) -> list[str]:
        return list(self.entry.options.get(CONF_WANTED_STATES, []))

    @property
    def band(self) -> str | None:
        """Current band, or the last known one while there is no dial frequency."""
        return self.station.band if self.station.dial_frequency else self.last_band

    def state(self, now: float) -> str:
        return self.station.state(now)

    # ---- lifecycle -----------------------------------------------------------------
    async def async_start(self) -> None:
        if self.use_gridtracker and not await mqtt.async_wait_for_mqtt_client(
            self.hass
        ):
            raise ConfigEntryNotReady("MQTT is not available")
        try:
            self._transport, _ = await self.hass.loop.create_datagram_endpoint(
                lambda: _UdpProtocol(self), local_addr=("0.0.0.0", self.port)
            )
        except OSError as err:
            raise ConfigEntryNotReady(f"UDP port {self.port} in use: {err}") from err
        if self.use_gridtracker:
            try:
                self._unsubs.append(
                    await mqtt.async_subscribe(
                        self.hass, self.topic, self._handle_roster, encoding=None
                    )
                )
            except Exception:
                self._close_transport()
                raise
        self._unsubs.append(async_track_time_interval(self.hass, self._tick, TICK))

    @callback
    def async_stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        self._cancel_timer()
        self._close_transport()

    def _close_transport(self) -> None:
        if self._transport is not None:
            self._transport.close()
            self._transport = None

    # ---- WSJT-X --------------------------------------------------------------------
    @callback
    def handle_datagram(self, data: bytes) -> None:
        packet = parse_packet(data)
        if packet is None:
            return
        self.station.update(packet, time.time())
        self.last_band = self.station.band or self.last_band
        self._check_state()

    @callback
    def _tick(self, _now: Any) -> None:
        self._check_state()

    @callback
    def _check_state(self) -> None:
        state = self.station.state(time.time())
        if state == "idle" and self._last_state != "idle":
            # Keep the alert history: GridTracker may keep publishing while WSJT-X is
            # idle, and stations still on the air must not alert a second time.
            self._expire(reset_alerts=False)
        self._last_state = state
        self._dispatch()

    # ---- GridTracker roster --------------------------------------------------------
    @callback
    def _handle_roster(self, msg: mqtt.ReceiveMessage) -> None:
        roster = parse_roster(msg.payload, time.time(), ROSTER_MAX_AGE_S)
        if roster is None:
            _LOGGER.debug("Ignoring roster on %s (invalid or stale)", msg.topic)
            return
        self.roster = roster
        self.last_roster = datetime.fromtimestamp(roster.received, UTC)
        self._cancel_timer()
        self._cancel_expiry = async_call_later(
            self.hass, ROSTER_MAX_AGE_S, self._expire_later
        )
        self._evaluate()

    @callback
    def _expire_later(self, _now: Any) -> None:
        self._cancel_expiry = None
        self._expire()
        self._dispatch()

    @callback
    def _expire(self, reset_alerts: bool = True) -> None:
        self._cancel_timer()
        self.roster = None
        self.matches = []
        if reset_alerts:
            self._alerts.clear()

    def _cancel_timer(self) -> None:
        if self._cancel_expiry is not None:
            self._cancel_expiry()
            self._cancel_expiry = None

    @callback
    def _evaluate(self) -> None:
        self.matches = match_roster(
            self.roster, self.wanted_calls, self.wanted_zones, self.wanted_states
        )
        for match in self._alerts.update(self.matches):
            self.hass.bus.async_fire(
                EVENT_WANTED, event_data(match, self.distance_unit)
            )
        self._dispatch()

    async def async_set_wanted(
        self,
        calls: list[str] | None = None,
        zones: list[int] | None = None,
        states: list[str] | None = None,
    ) -> None:
        options = dict(self.entry.options)
        for key, value in (
            (CONF_WANTED_CALLS, calls),
            (CONF_WANTED_ZONES, zones),
            (CONF_WANTED_STATES, states),
        ):
            if value is not None:
                options[key] = list(value)
        self.hass.config_entries.async_update_entry(self.entry, options=options)
        self._evaluate()

    @callback
    def _dispatch(self) -> None:
        async_dispatcher_send(
            self.hass, SIGNAL_UPDATE.format(entry_id=self.entry.entry_id)
        )


async def async_setup_entry(hass: HomeAssistant, entry: GridTrackerConfigEntry) -> bool:
    runtime = GridTrackerRuntime(hass, entry)
    await runtime.async_start()
    entry.runtime_data = runtime
    entry.async_on_unload(runtime.async_stop)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: GridTrackerConfigEntry
) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        entry.runtime_data.async_stop()
        await asyncio.sleep(0)  # let the datagram transport finish closing the socket
    return unloaded
