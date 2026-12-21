# hass-gridtracker Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A HACS Home Assistant integration (`gridtracker`) that listens for WSJT-X UDP and consumes GridTracker2's call roster from MQTT to show station state and alert on wanted, unworked stations, plus a one-shot `gridtracker-publish` command GridTracker2's roster hook runs.

**Architecture:** Pure, HA-free modules (`wsjtx.py` packet parser, `station.py` state tracker, `roster.py` roster/wanted/alert logic) carry all behaviour and are unit-tested directly. A thin HA layer (`__init__.py` runtime + config flow + sensor/text platforms) wires them to a UDP endpoint, an MQTT subscription, timers, events and entities. The publisher is a separate small Python package under `publisher/`.

**Tech Stack:** Python 3.14, Home Assistant ≥ 2026.10.4 (MQTT integration), pytest-homeassistant-custom-component 0.13.375, ruff; publisher: paho-mqtt ≥ 2.1, < 3.

**Spec:** `docs/superpowers/specs/2026-12-20-hass-gridtracker-design.md`

## Global Constraints

- Domain `gridtracker`, integration name "GridTracker", repo `amaroq74/hass-gridtracker`, GPLv3 (`LICENSE` = GPL-3.0 text), version `0.1.0` in `manifest.json`.
- Layout and tooling copied from `~/projects/hass-satpasses`: `custom_components/<domain>/`, `tests/`, `requirements_test.txt` (`pytest-homeassistant-custom-component==0.13.375`, `ruff`), `pyproject.toml` (`asyncio_mode = "auto"`, ruff `target-version = "py314"`), `hacs.json` (`"homeassistant": "2026.10.4"`, `render_readme: true`), CI (pytest + ruff check/format + hassfest + HACS action), tag-triggered release checking the tag against the manifest version.
- `manifest.json`: `"config_flow": true`, `"iot_class": "local_push"`, `"integration_type": "service"`, `"dependencies": []`, `"after_dependencies": ["mqtt"]`, `"requirements": []`, `"codeowners": ["@amaroq74"]`.
- No third-party Python requirements in the integration (own WSJT-X parser).
- Event name `gridtracker_wanted_station`; event data keys exactly: `call, band, mode, freq, cqz, grid, dxcc_name, state, distance, distance_unit, reasons, message`; `reasons` ⊆ `["call", "cq_zone", "state"]` (in that order); message = one phrase per reason in the order call, zone, state, joined with `", "`: `"Callsign <CALL> seen"`, `"Zone <n> seen"` (n without leading zero), `"State <S> seen"` where S is the state code with a leading `US-` removed (e.g. `US-CA` → `CA`, `CA-BC` stays `CA-BC`). The three rules are alternatives (OR).
- WSJT-X state values exactly `idle`, `listen`, `enabled`, `transmit` (enum sensor, translated).
- HA state strings ≤ 255 characters everywhere.
- Constants: default UDP port `2237`; default roster topic `gridtracker/+/roster`; default distance unit `mi`; default idle timeout `60` min; silence-to-idle `60` s; stale/expiry `600` s.
- Publisher: console script `gridtracker-publish`, package `gridtracker_publish` in `publisher/`; default topic `gridtracker/<short hostname>/roster`, retain, QoS 1, connect timeout 5 s, always exit 0, log to `gridtracker-publish.log` beside the hook (rotate at 1 MB, 1 backup).

## Review Focus

1. **Garbage or truncated UDP datagrams, wrong magic, unknown schema/message types** → ignored without exceptions or log spam (Task 1: `test_parse_rejects_garbage`).
2. **Malformed roster payloads** (not JSON, a JSON list, entries that aren't objects, `cqz` `""`/`null`/`"X"`, missing `callFlags`, string `distance`) → bad payload ignored, bad fields tolerated per entry (Task 3: `test_parse_roster_tolerates_bad_entries`, `test_parse_roster_rejects_non_object`).
3. **UDP port already in use** (old `wsjtxmon` container still running) → setup fails with `ConfigEntryNotReady` and a log line naming the port, and retries (Task 4: `test_setup_port_in_use_not_ready`).
4. **HA restart with an old retained roster on the broker** → ignored; no events fire for it (Task 4: `test_stale_retained_roster_ignored`).
5. **Editing the wanted list while matching stations are in the roster** → newly matching stations fire once immediately; removed ones vanish from "seen" without events (Task 5: `test_wanted_edit_reevaluates_roster`).

---

## File Structure

```
custom_components/__init__.py              empty (as satpasses)
custom_components/gridtracker/
  __init__.py        setup/unload, GridTrackerRuntime (UDP endpoint, MQTT sub, timers, events, dispatcher)
  const.py           domain, option keys, defaults, signal names, event name
  manifest.json
  config_flow.py     config + options flow
  wsjtx.py           WSJT-X NetworkMessage parser (pure)
  station.py         band table + StationTracker state machine (pure)
  roster.py          roster parsing, wanted-list parsing, matching, AlertTracker, seen-sensor formatting (pure)
  sensor.py          8 sensors
  text.py            2 text entities
  strings.json, translations/en.json
publisher/
  pyproject.toml     package gridtracker-publish
  gridtracker_publish/__init__.py, cli.py
  hooks/cr-alert.sh, hooks/cr-alert.bat
  tests/test_cli.py
tests/
  conftest.py, wsjtx_encode.py (test-only encoder)
  test_wsjtx.py, test_station.py, test_roster.py, test_init.py, test_config_flow.py, test_entities.py
README.md, LICENSE, hacs.json, pyproject.toml, requirements_test.txt, .github/workflows/{ci,release}.yml
```

---

### Task 1: Scaffold + WSJT-X packet parser

**Files:**
- Create: repo scaffolding per Global Constraints (`pyproject.toml`, `requirements_test.txt`, `LICENSE`, `hacs.json`, `custom_components/__init__.py`, `custom_components/gridtracker/{__init__.py (empty for now), const.py, manifest.json}`, `tests/__init__.py`), `custom_components/gridtracker/wsjtx.py`, `tests/wsjtx_encode.py`, `tests/test_wsjtx.py`

**Interfaces:**
- Produces (`wsjtx.py`):
  ```python
  MAGIC = 0xADBCCBDA
  @dataclass(frozen=True) class Heartbeat: client_id: str; max_schema: int; version: str; revision: str
  @dataclass(frozen=True) class Status: client_id: str; dial_frequency: int; mode: str; tx_enabled: bool; transmitting: bool; decoding: bool
  @dataclass(frozen=True) class Close: client_id: str
  @dataclass(frozen=True) class Other: client_id: str; msg_type: int     # Decode and any other known-good header
  Packet = Heartbeat | Status | Close | Other
  def parse_packet(data: bytes) -> Packet | None
  ```
- Produces (`tests/wsjtx_encode.py`, test-only): `encode_heartbeat(client_id="WSJT-X") -> bytes`, `encode_status(client_id="WSJT-X", dial=14074000, mode="FT8", tx_enabled=False, transmitting=False, decoding=False) -> bytes`, `encode_close(client_id="WSJT-X") -> bytes`, `encode_decode(client_id="WSJT-X") -> bytes`.

Wire format (Qt QDataStream, big-endian): header `quint32 magic, quint32 schema (2 or 3), quint32 type, utf8 id`. `utf8` = `quint32 length` + bytes; length `0xFFFFFFFF` = null → `""`. Heartbeat(0): `quint32 max_schema, utf8 version, utf8 revision`. Status(1): `quint64 dial, utf8 mode, utf8 dx_call, utf8 report, utf8 tx_mode, bool tx_enabled, bool transmitting, bool decoding, …` (ignore the rest; bool = 1 byte). Close(6): no body. Every other type → `Other`.

- [ ] **Step 1:** Scaffold the repo files listed above (copy from hass-satpasses and adapt names/versions; `const.py` holds `DOMAIN = "gridtracker"` and the Global Constraints defaults).
- [ ] **Step 2: Write failing tests** in `tests/test_wsjtx.py`:
  - `test_parse_heartbeat`: `parse_packet(encode_heartbeat("WSJT-X")) == Heartbeat("WSJT-X", 3, "2.7.0", "abc")` (encoder uses those values).
  - `test_parse_status`: `encode_status(dial=7074000, mode="FT8", tx_enabled=True)` → `Status("WSJT-X", 7074000, "FT8", True, False, False)`.
  - `test_parse_close`, `test_parse_decode_is_other` (`Other(client_id, 2)`).
  - `test_parse_null_string_is_empty`: a Status whose mode is the null string → `mode == ""`.
  - `test_parse_rejects_garbage`: `None` for `b""`, `b"\x00"*3`, wrong magic, schema 99, a Status truncated mid-field, and `os.urandom(64)` seeded; never raises.
- [ ] **Step 3:** Run `pytest tests/test_wsjtx.py -v` → FAIL (import error).
- [ ] **Step 4:** Implement `parse_packet` with `struct` and a small cursor; any `struct.error`/`UnicodeDecodeError`/short read → `None`.
- [ ] **Step 5:** Run `pytest tests/test_wsjtx.py -v && ruff check . && ruff format --check .` → PASS.
- [ ] **Step 6:** Commit `"Scaffold integration and WSJT-X packet parser"`.

### Task 2: Band table + station state tracker

**Files:** Create `custom_components/gridtracker/station.py`, `tests/test_station.py`

**Interfaces:**
- Consumes: `Heartbeat, Status, Close, Other` (Task 1).
- Produces:
  ```python
  STATES = ("idle", "listen", "enabled", "transmit")   # ascending priority
  def band_for_frequency(hz: int) -> str | None
  class StationTracker:
      def __init__(self, idle_timeout_s: float, silence_s: float = 60) -> None
      def update(self, packet: Packet, now: float) -> None
      def state(self, now: float) -> str
      @property def dial_frequency(self) -> int | None      # most recently active instance
      @property def mode(self) -> str | None
      @property def band(self) -> str | None
  ```

Per instance (keyed by `client_id`): `last_packet` time (any packet), `last_activity` time (dial frequency changed vs. previous Status, `tx_enabled`, or `transmitting`), latest Status. Instance state: `idle` if a Close was received (until a later packet), or `now - last_packet > silence_s`, or no activity within `idle_timeout_s`; else `transmit` if transmitting, `enabled` if tx_enabled, else `listen`. The first Status of an instance counts as activity (old monitor: frequency change from None). Overall state = max priority across instances; no instances → `idle`.

Bands (Hz, inclusive): 160m 1.8–2.0 M, 80m 3.5–4.0 M, 60m 5.25–5.45 M, 40m 7.0–7.3 M, 30m 10.1–10.15 M, 20m 14.0–14.35 M, 17m 18.068–18.168 M, 15m 21.0–21.45 M, 12m 24.89–24.99 M, 10m 28.0–29.7 M, 6m 50–54 M, 2m 144–148 M, 1.25m 222–225 M, 70cm 420–450 M; else `None`.

- [ ] **Step 1: Write failing tests:**
  - `test_band_edges`: `band_for_frequency(14074000) == "20m"`, `(7074000) == "40m"`, `(50313000) == "6m"`, `(14350000) == "20m"`, `(13999999) is None`.
  - `test_starts_idle`: new tracker → `state(0) == "idle"`.
  - `test_status_listen_enabled_transmit`: Status(dial=14074000) at t=0 → `listen`; tx_enabled at t=1 → `enabled`; transmitting at t=2 → `transmit`; plain Status at t=3 → `listen`.
  - `test_idle_after_timeout_without_activity`: idle_timeout 3600, heartbeats every 15 s, same dial, no TX → `listen` at t=3599, `idle` at t=3601 (keep feeding heartbeats so silence doesn't trigger).
  - `test_frequency_change_is_activity`: at t=3500 a Status with a new dial → still `listen` at t=7000.
  - `test_idle_on_close` and `test_idle_after_silence`: Close → `idle`; no packets for 61 s → `idle`; a new Status afterwards → `listen`.
  - `test_multiple_instances_busiest_wins`: instance A transmitting, B listening → `transmit`; `dial_frequency`/`mode` follow the instance whose last activity is newest.
- [ ] **Step 2:** Run `pytest tests/test_station.py -v` → FAIL.
- [ ] **Step 3:** Implement `station.py`.
- [ ] **Step 4:** Run `pytest tests/test_station.py -v && ruff check .` → PASS.
- [ ] **Step 5:** Commit `"Add band table and WSJT-X station state tracker"`.

### Task 3: Roster, wanted lists, matching and alert tracking

**Files:** Create `custom_components/gridtracker/roster.py`, `tests/test_roster.py`, `tests/fixtures/roster.json`, `tests/roster_util.py`

Fixture `tests/fixtures/roster.json`: three entries taken from the real 2026-12-20 capture, with all their real fields (take the field set from any file in `spike/snapshots/`): `W1AC` (`callFlags {"worked": true, "confirmed": true}`, `cqz "05"`, `distance 1478`, `grid "EM28"`, `state "US-KS"`, `band "40m"`, `mode "FT8"`), `KA0SPM` (`callFlags {}`, `cqz "04"`, `distance 1595`, `grid "EM37"`), `WB4EWS` (`callFlags {}`, `cqz "05"`, `distance 0`, `grid ""`). `tests/roster_util.py`: `def roster_payload(now: float, **entries_override) -> bytes` loads the fixture, sets every entry's `age` to `int(now)`, applies overrides (`{call: dict | None}`; `None` removes the entry) and returns JSON bytes.

**Interfaces:**
- Produces:
  ```python
  @dataclass(frozen=True) class Station: call: str; band: str; mode: str; freq: int | None; cqz: int | None; grid: str; dxcc_name: str; state: str | None; distance: float | None; worked: bool; heard: float   # epoch s from "age"
  @dataclass(frozen=True) class Roster: stations: dict[str, Station]; received: float
  def parse_roster(payload: bytes | str, now: float, max_age_s: float = 600) -> Roster | None
  def parse_wanted_calls(text: str) -> list[str]          # raises ValueError on >255 chars or bad call
  def parse_wanted_zones(text: str) -> list[int]          # raises ValueError on >255 chars or zone outside 1–40
  def parse_wanted_states(text: str) -> list[str]         # "ca, CA-BC" -> ["CA-BC", "US-CA"]; raises ValueError on >255 chars or bad code
  def format_calls(calls: list[str]) -> str               # "A, B"; trimmed to ≤255 with ", +N more"
  @dataclass(frozen=True) class Match: station: Station; reasons: tuple[str, ...]   # subset of ("call", "cq_zone", "state"), in that order
  def match_roster(roster: Roster | None, calls: list[str], zones: list[int], states: list[str]) -> list[Match]   # roster order
  def event_data(match: Match, distance_unit: str) -> dict
  class AlertTracker:
      def update(self, matches: list[Match]) -> list[Match]   # returns matches whose call was not in the previous update
      def clear(self) -> None
  ```
Parsing rules: `cqz` → `int(str.strip())` else `None`; `worked` = `callFlags.worked is True`; `distance` float or `None`; `heard` = `age` (int) else `0`; entry not a dict → skipped. Payload not a JSON object → `None`. Stale: if the newest `heard` is older than `now - max_age_s` → `None` (an empty object `{}` is a valid empty roster). Calls: split on commas/whitespace, upper-case, de-duplicate preserving order, each must match `^[A-Z0-9/]{3,15}$`. Zones: split likewise, ints, de-duplicated, sorted. States: split likewise, upper-case; 2 letters → `"US-" + s`; must then match `^[A-Z]{2}-[A-Z0-9]{1,3}$`; de-duplicated, sorted. Station `state`: the roster's `state` string upper-cased, or `None`.

- [ ] **Step 1: Write failing tests:**
  - `test_parse_roster_fixture`: `parse_roster(roster_payload(now), now)` → 3 stations; `W1AC` has `worked is True`, `cqz == 5`, `distance == 1478`; `KA0SPM.cqz == 4`.
  - `test_parse_roster_tolerates_bad_entries`: entries with `cqz` `""`, `None`, `"X"`, no `callFlags`, `distance: "far"`, and a non-dict entry → those fields become `None`/`False`, non-dict skipped, others kept.
  - `test_parse_roster_rejects_non_object`: `b"not json"`, `b"[1,2]"`, `b"null"` → `None`.
  - `test_parse_roster_stale`: newest `age` = now − 601 → `None`; now − 599 → Roster.
  - `test_parse_wanted_calls`: `"ri1fjl, VK0EK  ri1fjl"` → `["RI1FJL", "VK0EK"]`; `"bad call!"` and a 256-char string raise `ValueError`.
  - `test_parse_wanted_zones`: `"23, 5 23"` → `[5, 23]`; `"0"`, `"41"`, `"x"` raise.
  - `test_parse_wanted_states`: `"ca, CA-BC tx ca"` → `["CA-BC", "US-CA", "US-TX"]`; `"California"`, `"C"`, `"US-"` raise.
  - `test_match_rules`: unworked RI1FJL matches `("call",)`; unworked station in zone 23 matches `("cq_zone",)`; unworked station with `state "US-KS"` and wanted states `["US-KS"]` matches `("state",)`; all three → `("call", "cq_zone", "state")`; a worked wanted call does not match; a station with `state None` never matches a state rule; `match_roster(None, …) == []`.
  - `test_alert_tracker_once_per_appearance`: update([A]) → [A]; update([A, B]) → [B]; update([B]) → []; update([A, B]) → [A]; `clear()` then update([B]) → [B].
  - `test_format_calls_trims`: 60 calls → length ≤ 255 and ends with `"+N more"` with the right N.
  - `test_event_data`: keys exactly as Global Constraints; message `"Callsign RI1FJL seen, Zone 17 seen"` for a call+zone match, `"Callsign RI1FJL seen"` for call only, `"Zone 5 seen"` for zone only (cqz `"05"`), `"State CA seen"` for `US-CA`, `"State CA-BC seen"` for `CA-BC`, and all three joined in that order.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement `roster.py`. **Step 4:** Run `pytest tests/test_roster.py -v && ruff check .` → PASS.
- [ ] **Step 5:** Commit `"Add roster parsing, wanted lists, matching and alert tracking"`.

### Task 4: Runtime and config flow

**Files:** Create `custom_components/gridtracker/{config_flow.py, strings.json, translations/en.json}`, fill `custom_components/gridtracker/__init__.py`; Create `tests/conftest.py`, `tests/test_config_flow.py`, `tests/test_init.py`

**Interfaces:**
- Consumes: Tasks 1–3.
- Produces (`const.py` keys): `CONF_PORT="port"`, `CONF_USE_GRIDTRACKER="use_gridtracker"`, `CONF_TOPIC="topic"`, `CONF_DISTANCE_UNIT="distance_unit"`, `CONF_IDLE_TIMEOUT="idle_timeout"` (minutes), `CONF_WANTED_CALLS="wanted_calls"` (list[str]), `CONF_WANTED_ZONES="wanted_zones"` (list[int]), `CONF_WANTED_STATES="wanted_states"` (list[str]); `SIGNAL_UPDATE = "gridtracker_update_{entry_id}"`; `EVENT_WANTED = "gridtracker_wanted_station"`.
- Produces (`__init__.py`): `class GridTrackerRuntime` stored as `entry.runtime_data` with: `station: StationTracker`, `roster: Roster | None`, `matches: list[Match]`, `available_roster: bool` (property), `state(now) -> str`, `async def async_set_wanted(calls: list[str] | None = None, zones: list[int] | None = None, states: list[str] | None = None) -> None` (updates entry options without reloading, re-evaluates, fires events for new matches, dispatches `SIGNAL_UPDATE`).

Behaviour: setup binds `asyncio` UDP datagram endpoint on `0.0.0.0:<port>`; `OSError` → `ConfigEntryNotReady(f"UDP port {port} in use")`. Each datagram → `parse_packet` → `station.update` → dispatch. A 15 s `async_track_time_interval` re-dispatches so idle transitions appear without packets. If `use_gridtracker`: `mqtt.async_subscribe(topic, callback, encoding=None)` (fail setup with `ConfigEntryNotReady` if MQTT not loaded); each message → `parse_roster(payload, now)`; accepted → store, `matches = match_roster(...)`, `AlertTracker.update` → fire `EVENT_WANTED` per new match with `event_data`, schedule expiry 600 s later (cancel previous). Expiry, or station state becoming `idle`, → roster `None`, matches `[]`, `AlertTracker.clear()`, dispatch. Options update listener reloads the entry **only** if a key other than `wanted_calls`/`wanted_zones`/`wanted_states` changed.

Config flow: single instance (`async_set_unique_id(DOMAIN)`), one step with port (1–65535), use_gridtracker (bool, default True), topic, distance_unit (`mi`/`km`), idle_timeout (1–1440). Error `mqtt_missing` if use_gridtracker and the MQTT integration isn't set up. Options flow: same fields, defaults from current options/data.

- [ ] **Step 1: Write failing tests** (`tests/test_config_flow.py`, `tests/test_init.py`; send datagrams with a real UDP socket to a free port chosen by the test; use `async_fire_mqtt_message` from the MQTT test helpers with the `mqtt_mock` fixture):
  - `test_user_flow_creates_entry`, `test_flow_requires_mqtt_when_gridtracker_on` (error `mqtt_missing`), `test_single_instance_abort`, `test_options_flow_updates_and_reloads`.
  - `test_setup_port_in_use_not_ready`: bind the port first → entry state `SETUP_RETRY`.
  - `test_udp_status_updates_state`: send `encode_status(tx_enabled=True)` → `runtime.state(now) == "enabled"`.
  - `test_roster_message_fires_event_once`: options wanted_calls `["W1AC"]` is worked → no event; with `["KA0SPM"]` → exactly one `gridtracker_wanted_station` event with `call == "KA0SPM"`; same roster again → no second event.
  - `test_stale_retained_roster_ignored`: roster whose newest `age` is 11 min old → no event, `runtime.roster is None`.
  - `test_roster_expires_after_10_minutes`: after `async_fire_time_changed(+601 s)` → `runtime.roster is None`, matches cleared; same roster re-sent → event fires again.
  - `test_idle_clears_roster`: roster accepted, then Close packet → roster `None`.
  - `test_set_wanted_does_not_reload`: `async_set_wanted(calls=["X1ABC"])` → options updated, entry not reloaded (patch `async_reload` and assert not called).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run `pytest -v && ruff check .` → PASS.
- [ ] **Step 5:** Commit `"Add runtime: UDP listener, MQTT roster, events, config flow"`.

### Task 5: Sensors and text entities

**Files:** Create `custom_components/gridtracker/{sensor.py, text.py}`; Modify `strings.json`, `translations/en.json`, `__init__.py` (`PLATFORMS = ["sensor", "text"]`); Create `tests/test_entities.py`

**Interfaces:** Consumes `GridTrackerRuntime`, `SIGNAL_UPDATE`, `format_calls`, `parse_wanted_calls/zones`.

Entities (device "GridTracker", identifiers `{(DOMAIN, entry_id)}`, `has_entity_name`, unique_id `f"{entry_id}_{key}"`):

| key | platform | details |
|---|---|---|
| `state` | sensor | `device_class enum`, options `STATES`, translated |
| `band` | sensor | `None` when unknown |
| `dial_frequency` | sensor | MHz, 6 dp, `device_class frequency`, unit `MHz` |
| `mode` | sensor | |
| `roster_stations` | sensor | int, `state_class measurement`; unavailable unless roster |
| `longest_distance` | sensor | max distance, `device_class distance`, unit `mi`/`km` per option, `state_class measurement`; unavailable unless roster |
| `last_roster` | sensor | `device_class timestamp` of `roster.received`; unavailable unless roster |
| `wanted_calls_seen` | sensor | `format_calls([m.station.call for m in matches if "call" in m.reasons])`; attributes `count`, `stations` (list of `event_data`); unavailable unless roster |
| `wanted_zones_seen` | sensor | zones matched (ascending, `", "`-joined, trimmed like `format_calls`); attributes `count`, `zones` ({zone: [calls]}); unavailable unless roster |
| `wanted_states_seen` | sensor | states matched (ascending, `", "`-joined, trimmed like `format_calls`); attributes `count`, `states` ({state: [calls]}); unavailable unless roster |
| `wanted_calls` | text | native value `", ".join(calls)`, `max=255`, `mode text`; `async_set_value` parses with `parse_wanted_calls` (ValueError → `ServiceValidationError`) then `runtime.async_set_wanted(calls=…)` |
| `wanted_zones` | text | same with zones |
| `wanted_states` | text | same with states (`parse_wanted_states`) |

Roster-derived sensors are only created when `use_gridtracker` is on.

- [ ] **Step 1: Write failing tests:**
  - `test_entities_created`: all 13 entity ids exist with GridTracker on; only `state`, `band`, `dial_frequency`, `mode`, and the three text entities with it off.
  - `test_state_sensor_follows_udp`: Status with tx_enabled → `sensor.gridtracker_wsjt_x_state` state `enabled`; band `20m`; dial frequency `14.074`.
  - `test_roster_sensors_unavailable_until_roster`, then after a fixture roster: `roster_stations` = entry count, `longest_distance` = max distance.
  - `test_wanted_seen_sensors`: fixture roster; wanted calls `KA0SPM`, zones `5` → calls-seen state `"KA0SPM"`; zones-seen state `"5"` with attribute `zones == {5: ["WB4EWS"]}` (W1AC is in zone 5 but worked, so excluded); calls-seen attribute `count == 1`; with wanted states `KS` → states-seen state `""` (W1AC in US-KS is worked); with wanted states `MO` and the fixture's `KA0SPM` given `"state": "US-MO"` via a `roster_payload` override → states-seen `"US-MO"`.
  - `test_wanted_edit_reevaluates_roster`: roster in place with KA0SPM unworked; set text `wanted_calls` to `"ka0spm"` → state `KA0SPM`, one event; set it to `""` → calls-seen `""`, no new event; set back → event fires again.
  - `test_text_rejects_too_long`: 256 chars → `ServiceValidationError`, value unchanged.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run `pytest -v && ruff check . && ruff format --check .` → PASS.
- [ ] **Step 5:** Commit `"Add sensors and wanted-list text entities"`.

### Task 6: Publisher (`gridtracker-publish`) and hook scripts

**Files:** Create `publisher/pyproject.toml` (name `gridtracker-publish`, version `0.1.0`, `requires-python >=3.10` — GridTracker PCs may run older Pythons, deps `paho-mqtt>=2.1,<3`, script `gridtracker-publish = "gridtracker_publish.cli:main"`), `publisher/gridtracker_publish/{__init__.py, cli.py}`, `publisher/hooks/cr-alert.sh`, `publisher/hooks/cr-alert.bat`, `publisher/tests/test_cli.py`

**Interfaces:**
- Produces: `def main(argv: list[str] | None = None) -> int` (always returns 0), `def build_topic(prefix: str, host: str | None) -> str`, `def publish(payload: str, topic: str, *, host, port, username, password, tls, timeout=5.0) -> None` (uses `paho.mqtt.publish.single(..., retain=True, qos=1)`; raises on failure — caught in `main`).
- Flags/env: `--file` (default `./cr-alert.json`), `--host/MQTT_HOST` (default `localhost`), `--port/MQTT_PORT` (1883), `--username/MQTT_USERNAME`, `--password/MQTT_PASSWORD`, `--tls/MQTT_TLS`, `--prefix` (default `gridtracker`), `--topic` (overrides), `--log` (default `gridtracker-publish.log` next to `--file`).

- [ ] **Step 1: Write failing tests** (`publisher/tests/test_cli.py`, monkeypatch `publish`):
  - `test_publishes_file_unchanged`: tmp `cr-alert.json` with `{"K1ABC": {...}}` → publish called once with the exact file text, topic `gridtracker/<short host>/roster`.
  - `test_topic_override_and_env`: `MQTT_HOST=broker`, `--topic x/y` → host `broker`, topic `x/y`.
  - `test_invalid_json_not_published`: file `[]` or `not json` → publish not called, log file has an error line, return 0.
  - `test_missing_file_returns_zero`, `test_publish_error_logged_returns_zero` (publish raises `OSError`).
  - `test_no_console_output`: capsys out and err empty in all cases.
  - `test_log_rotates`: pre-fill log to 1.1 MB → after a run, `gridtracker-publish.log.1` exists.
- [ ] **Step 2:** Run `cd publisher && pytest -v` → FAIL. **Step 3:** Implement (`logging.handlers.RotatingFileHandler(maxBytes=1_000_000, backupCount=1)`). Hooks: `cr-alert.sh` = `#!/bin/sh` + `exec "$HOME/.venvs/gridtracker/bin/gridtracker-publish" --host 192.168.1.10 "$@"` with a comment to edit the path/host; `cr-alert.bat` equivalent using `%USERPROFILE%\.venvs\gridtracker\Scripts\gridtracker-publish.exe`.
- [ ] **Step 4:** Run `cd publisher && pytest -v && ruff check .` → PASS.
- [ ] **Step 5:** Commit `"Add gridtracker-publish command and roster hook scripts"`.

### Task 7: README, CI, release, repo metadata

**Files:** Create `README.md`, `.github/workflows/ci.yml`, `.github/workflows/release.yml`

- [ ] **Step 1:** CI as hass-satpasses (pytest + ruff check + ruff format --check + hassfest + HACS action) plus a `publisher` job (`pip install -e "publisher[dev]"` or `pip install pytest ruff ./publisher`; `pytest publisher/tests`). Release: tag `v*` must equal `manifest.json` version, then `gh release create`.
- [ ] **Step 2:** README: what it does; install via HACS custom repository; config options; WSJT-X/GridTracker UDP forwarding to the HA host; GridTracker setup (Hunting = Callsign so the hook fires every cycle; "Script Enabled" button / Shift+- in the main window; only one GridTracker PC); publisher install (`python3 -m venv ~/.venvs/gridtracker && ~/.venvs/gridtracker/bin/pip install "git+https://github.com/amaroq74/hass-gridtracker#subdirectory=publisher"`, copy and edit the hook); entities table; event data table and an example automation triggering on `gridtracker_wanted_station` with `{{ trigger.event.data.message }}`; troubleshooting (roster sensors unavailable = hook stopped; port in use).
- [ ] **Step 3:** Repo metadata via the GitHub API (git credential helper token): description "Home Assistant integration for WSJT-X station state and GridTracker2 wanted-station alerts", topics `hacs, hacs-integration, home-assistant, amateur-radio, wsjt-x, gridtracker`.
- [ ] **Step 4:** Run `pytest -v && (cd publisher && pytest -q) && ruff check . && ruff format --check .` → PASS. Commit `"Add README, CI and release workflows"`; push `main`; CI green (watch runs named "CI" for the pushed SHA); tag `v0.1.0`; release green.

### Task 8: Cutover on the user's station (amaroq74/hass + office PC)

User-run steps are marked **(user)**; Claude verifies via MQTT/HA API.

- [ ] **Step 1 (user):** HACS → custom repository `amaroq74/hass-gridtracker` (Integration) → install → restart HA.
- [ ] **Step 2 (user):** `!cd /amaroq/hass/docker && sudo docker compose stop wsjtxmon && sudo docker compose rm -f wsjtxmon` (never `--remove-orphans`). Then add the integration (port 2237, topic `gridtracker/+/roster`, unit mi, idle 60). Claude: set wanted calls `RI1FJL` via the text entity; confirm state sensor changes when WSJT-X runs.
- [ ] **Step 3 (user, office PC):** create the venv, install the publisher from the repo checkout (`pip install /amaroq/home/ryan/projects/hass-gridtracker/publisher`), replace the spike `cr-alert.sh` with the hook pointing at the venv and `--host 172.16.20.1`; stop/remove `~/bin/gtrack_listen.py`.
- [ ] **Step 4 (Claude):** in amaroq74/hass: remove `docker/wsjtxmon/` and its compose service; remove the `gridtracker/*` and `wsjtx/status` sensors from `config/mqtt.yaml`; change `wsjtx_monitor` triggers to the new state sensor with lower-case states; change `gridtracker_alarm` to trigger on event `gridtracker_wanted_station` and use `{{ trigger.event.data.message }}` for TTS/phone/persistent text; update dashboard references (`sensor.wsjtx_state`, `automation.gridtracker_alarm` entries in `.storage/lovelace.lovelace` via the lovelace WS API); update `CLAUDE.md` service table. Reload automations; commit and push.
- [ ] **Step 5 (Claude):** verify for 10 minutes of operation: roster sensors available and `last_roster` advancing ~every 15 s; state sensor tracks WSJT-X; a test wanted call (an active station from the current roster) fires exactly one event, and the automation runs.
