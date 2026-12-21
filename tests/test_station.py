from custom_components.gridtracker.station import (
    STATES,
    StationTracker,
    band_for_frequency,
)
from custom_components.gridtracker.wsjtx import Close, Heartbeat, Status


def status(
    dial=14074000, tx_enabled=False, transmitting=False, client="WSJT-X", mode="FT8"
):
    return Status(client, dial, mode, tx_enabled, transmitting, False)


def hb(client="WSJT-X"):
    return Heartbeat(client, 3, "2.7.0", "x")


def test_states_order():
    assert STATES == ("idle", "listen", "enabled", "transmit")


def test_band_edges():
    assert band_for_frequency(14074000) == "20m"
    assert band_for_frequency(7074000) == "40m"
    assert band_for_frequency(50313000) == "6m"
    assert band_for_frequency(14350000) == "20m"
    assert band_for_frequency(13999999) is None
    assert band_for_frequency(1840000) == "160m"
    assert band_for_frequency(432065000) == "70cm"


def test_starts_idle():
    t = StationTracker(idle_timeout_s=3600)
    assert t.state(0) == "idle"
    assert t.band is None and t.dial_frequency is None and t.mode is None


def test_status_listen_enabled_transmit():
    t = StationTracker(idle_timeout_s=3600)
    t.update(status(), 0)
    assert t.state(0) == "listen"
    t.update(status(tx_enabled=True), 1)
    assert t.state(1) == "enabled"
    t.update(status(tx_enabled=True, transmitting=True), 2)
    assert t.state(2) == "transmit"
    t.update(status(), 3)
    assert t.state(3) == "listen"
    assert (t.band, t.dial_frequency, t.mode) == ("20m", 14074000, "FT8")


def _heartbeats(t, until, start=15):
    for s in range(start, until + 1, 15):
        t.update(hb(), s)


def test_idle_after_timeout_without_activity():
    t = StationTracker(idle_timeout_s=3600)
    t.update(status(), 0)
    _heartbeats(t, 3615)
    assert t.state(3599) == "listen"
    assert t.state(3601) == "idle"


def test_frequency_change_is_activity():
    t = StationTracker(idle_timeout_s=3600)
    t.update(status(), 0)
    t.update(status(dial=7074000), 3500)
    _heartbeats(t, 7005)
    assert t.state(7000) == "listen"
    assert t.band == "40m"


def test_idle_on_close():
    t = StationTracker(idle_timeout_s=3600)
    t.update(status(), 0)
    t.update(Close("WSJT-X"), 5)
    assert t.state(5) == "idle"
    t.update(status(dial=7074000), 10)
    assert t.state(10) == "listen"


def test_idle_after_silence():
    t = StationTracker(idle_timeout_s=3600, silence_s=60)
    t.update(status(), 0)
    assert t.state(60) == "listen"
    assert t.state(61) == "idle"
    t.update(status(), 70)
    assert t.state(70) == "listen"


def test_heartbeat_alone_is_idle():
    t = StationTracker(idle_timeout_s=3600)
    t.update(hb(), 0)
    assert t.state(0) == "idle"


def test_multiple_instances_busiest_wins():
    t = StationTracker(idle_timeout_s=3600)
    t.update(status(client="A", dial=14074000, transmitting=True, tx_enabled=True), 0)
    t.update(status(client="B", dial=7074000), 1)
    assert t.state(1) == "transmit"
    assert t.dial_frequency == 7074000  # B's activity is newest
    t.update(status(client="A", dial=21074000, tx_enabled=True), 2)
    assert t.dial_frequency == 21074000 and t.band == "15m"
    assert t.state(2) == "enabled"
