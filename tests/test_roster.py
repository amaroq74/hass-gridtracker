import json

import pytest

from custom_components.gridtracker.roster import (
    AlertTracker,
    Match,
    Roster,
    Station,
    event_data,
    format_calls,
    match_roster,
    parse_roster,
    parse_wanted_calls,
    parse_wanted_states,
    parse_wanted_zones,
)
from tests.roster_util import roster_payload

NOW = 1_800_000_000.0


def station(
    call="RI1FJL", cqz=17, state=None, worked=False, band="20m", distance=5000.0
):
    return Station(
        call=call,
        band=band,
        mode="FT8",
        freq=None,
        cqz=cqz,
        grid="",
        dxcc_name="",
        state=state,
        distance=distance,
        worked=worked,
        heard=NOW,
    )


def roster(*stations):
    return Roster(stations={s.call: s for s in stations}, received=NOW)


def test_parse_roster_fixture():
    r = parse_roster(roster_payload(NOW), NOW)
    assert set(r.stations) == {"W1AC", "KA0SPM", "WB4EWS"}
    w1ac = r.stations["W1AC"]
    assert w1ac.worked is True and w1ac.cqz == 5 and w1ac.distance == 1478
    assert w1ac.state == "US-KS" and w1ac.band == "40m"
    assert r.stations["KA0SPM"].cqz == 4 and r.stations["KA0SPM"].worked is False
    assert r.received == NOW


def test_parse_roster_tolerates_bad_entries():
    payload = json.dumps(
        {
            "A1A": {"cqz": "", "age": NOW},
            "B1B": {"cqz": None, "callFlags": None, "age": NOW},
            "C1C": {"cqz": "X", "distance": "far", "state": "us-ca", "age": NOW},
            "D1D": "not a dict",
            "E1E": {"cqz": " 7 ", "callFlags": {"worked": "yes"}, "age": NOW},
        }
    )
    r = parse_roster(payload, NOW)
    assert set(r.stations) == {"A1A", "B1B", "C1C", "E1E"}
    assert r.stations["A1A"].cqz is None and r.stations["B1B"].worked is False
    assert r.stations["C1C"].distance is None and r.stations["C1C"].state == "US-CA"
    assert r.stations["E1E"].cqz == 7 and r.stations["E1E"].worked is False


@pytest.mark.parametrize("payload", [b"not json", b"[1,2]", b"null", b"\xff\xfe"])
def test_parse_roster_rejects_non_object(payload):
    assert parse_roster(payload, NOW) is None


def test_parse_roster_empty_object_is_empty_roster():
    assert parse_roster(b"{}", NOW).stations == {}


def test_parse_roster_stale():
    assert parse_roster(roster_payload(NOW - 601), NOW) is None
    assert parse_roster(roster_payload(NOW - 599), NOW) is not None


def test_parse_wanted_calls():
    assert parse_wanted_calls("ri1fjl, VK0EK  ri1fjl") == ["RI1FJL", "VK0EK"]
    assert parse_wanted_calls("") == []
    with pytest.raises(ValueError):
        parse_wanted_calls("bad call!")
    with pytest.raises(ValueError):
        parse_wanted_calls("K1ABC " * 43)


def test_parse_wanted_zones():
    assert parse_wanted_zones("23, 5 23") == [5, 23]
    for bad in ("0", "41", "x"):
        with pytest.raises(ValueError):
            parse_wanted_zones(bad)


def test_parse_wanted_states():
    assert parse_wanted_states("ca, CA-BC tx ca") == ["CA-BC", "US-CA", "US-TX"]
    for bad in ("California", "C", "US-"):
        with pytest.raises(ValueError):
            parse_wanted_states(bad)


def test_match_rules():
    call = station("RI1FJL", cqz=16)
    zone = station("UA0ABC", cqz=23)
    st = station("K0ABC", cqz=4, state="US-KS")
    allr = station("VK0EK", cqz=29, state="AU-NSW")
    worked = station("RI1FJM", cqz=16, worked=True)
    nostate = station("XX1XX", cqz=1, state=None)
    r = roster(call, zone, st, allr, worked, nostate)
    got = {
        m.station.call: m.reasons
        for m in match_roster(
            r, ["RI1FJL", "VK0EK", "RI1FJM"], [23, 29], ["US-KS", "AU-NSW"]
        )
    }
    assert got == {
        "RI1FJL": ("call",),
        "UA0ABC": ("cq_zone",),
        "K0ABC": ("state",),
        "VK0EK": ("call", "cq_zone", "state"),
    }
    assert match_roster(None, ["RI1FJL"], [1], ["US-CA"]) == []


def test_match_roster_keeps_roster_order():
    r = roster(station("B1B"), station("A1A"))
    assert [m.station.call for m in match_roster(r, ["A1A", "B1B"], [], [])] == [
        "B1B",
        "A1A",
    ]


def test_alert_tracker_once_per_appearance():
    a, b = Match(station("A1A"), ("call",)), Match(station("B1B"), ("call",))
    t = AlertTracker()
    assert t.update([a]) == [a]
    assert t.update([a, b]) == [b]
    assert t.update([b]) == []
    assert t.update([a, b]) == [a]
    t.clear()
    assert t.update([b]) == [b]


def test_format_calls_trims():
    calls = [f"K{i:03d}AB" for i in range(60)]
    text = format_calls(calls)
    assert len(text) <= 255
    shown = text.split(", +")[0].split(", ")
    assert text.endswith(f"+{60 - len(shown)} more")
    assert format_calls(["A1A", "B1B"]) == "A1A, B1B"
    assert format_calls([]) == ""


def test_event_data():
    m = Match(station("RI1FJL", cqz=17), ("call", "cq_zone"))
    data = event_data(m, "mi")
    assert set(data) == {
        "call",
        "band",
        "mode",
        "freq",
        "cqz",
        "grid",
        "dxcc_name",
        "state",
        "distance",
        "distance_unit",
        "reasons",
        "message",
    }
    assert data["reasons"] == ["call", "cq_zone"]
    assert data["message"] == "Callsign RI1FJL seen, Zone 17 seen"
    assert (
        event_data(Match(station("RI1FJL"), ("call",)), "mi")["message"]
        == "Callsign RI1FJL seen"
    )
    assert (
        event_data(Match(station(cqz=5), ("cq_zone",)), "mi")["message"]
        == "Zone 5 seen"
    )
    us = Match(station("K6JO", state="US-CA"), ("state",))
    assert event_data(us, "km")["message"] == "State CA seen"
    assert event_data(us, "km")["distance_unit"] == "km"
    bc = Match(station("VE7X", state="CA-BC"), ("state",))
    assert event_data(bc, "mi")["message"] == "State CA-BC seen"
    every = Match(station("VK0EK", cqz=29, state="US-HI"), ("call", "cq_zone", "state"))
    assert (
        event_data(every, "mi")["message"]
        == "Callsign VK0EK seen, Zone 29 seen, State HI seen"
    )


def test_wanted_lists_limited_after_normalising():
    """The stored list is shown joined with ', ' (and states expand to US-XX): that must fit 255."""
    many_states = "CA,OR,WA,NV,AZ,UT,ID,MT,WY,CO,NM,TX,OK,KS,NE,SD,ND,MN,IA,MO,AR,LA,MS,AL,GA,FL,SC,NC,TN,KY,VA,WV,OH,IN,IL,MI,WI,PA,NY,VT,NH,ME,MA,RI,CT,NJ,DE,MD,AK,HI"
    assert len(many_states) < 255
    with pytest.raises(ValueError, match="255"):
        parse_wanted_states(many_states)
    calls = ",".join(f"K{i}ABC" for i in range(10, 46))
    assert len(calls) <= 255
    with pytest.raises(ValueError, match="255"):
        parse_wanted_calls(calls)
    zones = ",".join(str(z) for z in range(1, 41))
    assert parse_wanted_zones(zones) == list(range(1, 41))  # 40 zones fit
