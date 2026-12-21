"""Shared fixtures and helpers."""

import asyncio
import socket
import time
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.gridtracker.const import (
    CONF_DISTANCE_UNIT,
    CONF_IDLE_TIMEOUT,
    CONF_PORT,
    CONF_TOPIC,
    CONF_USE_GRIDTRACKER,
    CONF_WANTED_CALLS,
    CONF_WANTED_STATES,
    CONF_WANTED_ZONES,
    DOMAIN,
)

TOPIC = "gridtracker/office/roster"


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations):
    """Let Home Assistant load this integration in every test."""


@pytest.fixture
def free_port(socket_enabled) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def make_entry(port: int, **options: Any) -> MockConfigEntry:
    values = {
        CONF_PORT: port,
        CONF_USE_GRIDTRACKER: False,
        CONF_TOPIC: "gridtracker/+/roster",
        CONF_DISTANCE_UNIT: "mi",
        CONF_IDLE_TIMEOUT: 60,
        CONF_WANTED_CALLS: [],
        CONF_WANTED_ZONES: [],
        CONF_WANTED_STATES: [],
        **options,
    }
    return MockConfigEntry(
        domain=DOMAIN, title="GridTracker", unique_id=DOMAIN, data={}, options=values
    )


async def setup_entry(hass: HomeAssistant, entry: MockConfigEntry) -> MockConfigEntry:
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def send_udp(hass: HomeAssistant, port: int, data: bytes) -> None:
    """Send one datagram to the integration and let it be processed."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.sendto(data, ("127.0.0.1", port))
    for _ in range(50):
        await asyncio.sleep(0.01)
    await hass.async_block_till_done()


def now() -> float:
    return time.time()
