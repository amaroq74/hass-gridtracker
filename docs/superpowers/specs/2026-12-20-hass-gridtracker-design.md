# hass-gridtracker — design

Date: 2026-12-20. Owner: Ryan Herbst (N6AMQ). Repo: github.com/amaroq74/hass-gridtracker (public, GPLv3).

## Intent

Home Assistant should react to FT8/FT4 activity at the station: show what WSJT-X is doing (idle, listening,
TX enabled, transmitting) and raise an alert when a wanted, not-yet-worked station appears in GridTracker2's
call roster. Today this is two separate pieces the user maintains by hand:

- `docker/wsjtxmon/wsjtx_monitor.py` (amaroq74/hass): a Docker container on the HA server that listens for
  WSJT-X UDP on `172.16.20.1:2237` and publishes `wsjtx/status` (Idle/Listen/Enabled/Transmit) to MQTT.
- `~/bin/gtrack_listen.py` on the "office" PC: watches GridTracker2's `cr-alert.json` and publishes
  `gridtracker/{last,band,active,longest,alert,found,message}`. Wanted calls / CQ zones are hard-coded.

The goal is one project, usable by other hams, configured entirely from Home Assistant, with the wanted lists
editable live without restarting anything.

## Goals

- A HACS-installable Home Assistant integration `gridtracker` (repo `hass-gridtracker`) that:
  - listens for WSJT-X UDP itself and exposes the station state, band, dial frequency and mode;
  - consumes GridTracker2's call roster (delivered over MQTT) and raises an alert for wanted, unworked stations;
  - lets the user edit wanted callsigns and wanted CQ zones from HA, taking effect immediately.
- A tiny companion command for the PC running GridTracker2, shipped in the same repo, that GridTracker2's
  call-roster script hook runs to publish the roster to MQTT.
- GridTracker2 is optional: without it the integration still provides the WSJT-X state/band/frequency/mode.
- Usable by others: documented install for the integration (HACS) and the companion (Linux/macOS and Windows).

## Non-goals

- Controlling WSJT-X (no Reply/Clear/Halt-TX packets), logging QSOs, or reading WSJT-X/GridTracker logbooks.
- Deciding "worked before" ourselves: GridTracker2's `callFlags.worked` is the source of truth.
- A long-running service on the GridTracker PC (the hook runs a short-lived command instead).
- Replacing GridTracker2's own audio alerts (the user's audio alerts are done another way).

## Anti-goals

- Missed alerts because the roster silently stopped arriving and nothing showed it (must be visible in HA).
- Two places to edit wanted lists that can disagree.
- Requiring Docker or a system service on the office PC.

## Findings that shaped the design (verified 2026-12-20)

- GridTracker2 has no API, websocket, MQTT or TCP output for the roster. Its only roster output is the call
  roster script hook: when new *wanted* stations appear it writes `cr-alert.json` (the stations currently in
  the roster window, keyed by callsign) to its "Call Roster Scripts" folder and runs `cr-alert.sh`
  (`cr-alert.bat` on Windows) there. (docs.gridtracker.org, Using Call Roster.)
- Spike on the user's station: with GridTracker2 Hunting set to **Callsign**, nearly every station is
  "wanted", so the hook fires about once per FT8 cycle. Over 15 minutes: 41 runs, median gap 15 s, max 45 s,
  26–36 stations per roster, script stayed enabled, every run reached MQTT. With narrower hunting it fired
  only on rare new wanted stations, and the "Script Enabled" button was found disabled and had to be
  re-enabled with Shift+- in the main window — the source of the user's past trouble.
- Roster entry fields (real capture): `band`, `mode`, `freq`, `UTC`, `age` (epoch seconds), `distance`
  (GridTracker's display unit; miles on this station), `grid`, `dxccName`, `cqz` (a **string with a leading
  zero**, e.g. `"05"`), `ituz`, `callFlags` (`{"worked": true, "confirmed": true}` or `{}`), `hunting`
  (e.g. `{"call": "hunted"}`), `shouldRosterAlert`, `rosterAlerted`, `pota`, `sota`, and ~50 more.
- The user's existing `gtrack_listen.py` compared `cqz` to integers, so zone matching never worked.
- WSJT-X UDP already reaches the HA server today (GridTracker2's "Forward UDP" or WSJT-X itself sends to
  `172.16.20.1:2237`); HA runs with host networking, so an integration can bind that port.

## Approaches considered

- **A. Integration listens for WSJT-X; GridTracker hook publishes the roster over MQTT (chosen).** All logic
  and settings live in HA; the PC side is a one-shot publish command. Users without GridTracker need nothing
  on the PC. Requires WSJT-X/GridTracker UDP to reach the HA host (as today).
- B. A PC-side agent listens for WSJT-X and reads the file, publishing both; HA only displays. Works where
  UDP can't reach HA, but everyone needs the agent and the wanted lists must be pushed to it (two sources of
  truth). Rejected.
- C. Like A but the hook POSTs to an HA webhook instead of MQTT. No broker needed, but needs HA URL and a
  secret on the PC and gives no retained state or liveness. Rejected; the user runs an MQTT broker.
- Within A, the roster trigger: the hook (GridTracker runs us right after writing the file) was chosen over
  a long-running file watcher, since the spike showed the hook is reliable with Callsign hunting and it needs
  no service.

## Design

### Components

1. **Integration** `custom_components/gridtracker/` (domain `gridtracker`).
2. **Companion** `gridtracker-publish`: a Python console script in the same repo, installed on the GridTracker
   PC into a virtualenv (`pip install "git+https://github.com/amaroq74/hass-gridtracker#subdirectory=publisher"`),
   plus example `cr-alert.sh` and `cr-alert.bat` hook scripts that call it.

### Data flow

```
WSJT-X ──UDP──▶ GridTracker2 ──Forward UDP──▶ HA host :2237 ──▶ integration (state, band, freq, mode)
                     │
                     └─ roster hook: cr-alert.json → cr-alert.sh → gridtracker-publish
                                       → MQTT  gridtracker/<host>/roster (retained) ──▶ integration (alerts)
```

### Companion: `gridtracker-publish`

- Reads `cr-alert.json` (default: current directory, which is where GridTracker runs the hook; `--file`
  overrides), validates it is a JSON object, and publishes it unchanged to `<prefix>/<host>/roster`
  (default prefix `gridtracker`, host = short hostname; `--topic` overrides) with retain, QoS 1.
- Broker settings from flags or environment: `--host/MQTT_HOST`, `--port/MQTT_PORT` (1883),
  `--username/MQTT_USERNAME`, `--password/MQTT_PASSWORD`, `--tls/MQTT_TLS`.
- Always exits 0 and never prints to the console (GridTracker may react badly to script errors); errors go to
  a log file next to the hook (`gridtracker-publish.log`, rotated at ~1 MB).
- Finishes within a few seconds (connect timeout 5 s).
- Hook scripts: `cr-alert.sh` (`#!/bin/sh`, `exec /path/to/venv/bin/gridtracker-publish --host … "$@"`) and
  `cr-alert.bat` equivalents, documented in the README with the GridTracker setup (Hunting: Callsign,
  Script Enabled via the roster button or Shift+- in the main window).

### Integration

**Setup (config flow, editable later via options):**

- WSJT-X UDP port (default 2237; binds all interfaces).
- Use GridTracker roster: on/off. When on: MQTT roster topic (default `gridtracker/+/roster`) and distance
  unit of the roster (`mi`/`km`, default `mi`). Requires HA's MQTT integration; the flow says so if missing.
- Idle timeout (minutes, default 60).

**WSJT-X listener:** an asyncio UDP endpoint parsing the WSJT-X NetworkMessage protocol itself (magic
`0xADBCCBDA`, schema 2/3, Qt `QDataStream` big-endian) — Heartbeat (0), Status (1), Decode (2), Close (6);
others ignored. No third-party parser dependency (bmo/py-wsjtx is not on PyPI).

**WSJT-X state** (`sensor`, enum `idle` / `listen` / `enabled` / `transmit`), matching the old monitor:

- `transmit` while Status.transmitting; else `enabled` while Status.tx_enabled.
- `listen` when WSJT-X is running and there has been activity (dial frequency change, TX enabled or
  transmitting) within the idle timeout.
- `idle` after the idle timeout with no such activity, on a Close message, or when no packet of any kind has
  arrived for 60 s (WSJT-X sends a Heartbeat every 15 s) — fixing the old monitor, which stayed in Listen
  forever when WSJT-X was closed. Starts as `idle`.

**GridTracker roster:** subscribe to the roster topic; on each message parse the JSON object; ignore a message
whose newest entry `age` is older than 10 minutes (stale retained roster after a restart). Hold the latest
roster. If more than one PC publishes, whichever roster arrived last is used (one GridTracker PC is the
supported setup; the README says so).

**Roster expiry:** the held roster expires 10 minutes after the last accepted roster, and immediately when the
WSJT-X state becomes `idle`. On expiry the roster is cleared (so all matches end and their alerts reset) and the
roster-derived sensors become unavailable — that is how "the hook stopped" shows in HA.

**Wanted rules (HA-side, option A):** the three rules are alternatives (OR): a station matches when
`callFlags.worked` is not true **and** any of: its callsign is in *wanted callsigns* (case-insensitive exact match) or its `cqz`, parsed as an integer, is in
*wanted CQ zones*, or its `state` (ISO 3166-2 code from GridTracker, e.g. `US-CA`, `CA-BC`; `null` outside
the US/Canada) is in *wanted states*. GridTracker's own `shouldRosterAlert`/`hunting` are ignored for alerting.

**Alerting (decided with the user):** an HA event `gridtracker_wanted_station` fires **once** when a matching
station first appears in the roster, with data: `call`, `band`, `mode`, `freq`, `cqz` (int), `grid`,
`dxcc_name`, `state`, `distance`, `distance_unit`, `reasons` (subset of `["call", "cq_zone", "state"]`) and
`message`, one phrase per matching rule in the order call, zone, state, joined with `", "`: `Callsign RI1FJL seen`,
`Zone 17 seen`, `State CA seen` (US states without the `US-` prefix; other codes in full, e.g.
`State CA-BC seen`); e.g. `Callsign RI1FJL seen, Zone 17 seen` (user's wording). It does not fire again for that station while it remains in consecutive rosters.
When the station is absent from an accepted roster, or the roster expires, it is reset and will fire again if
it reappears. A station matching several rules fires one event with all its reasons. Changing the wanted lists
re-evaluates the current roster immediately: newly matching stations fire, stations that no longer match are
dropped (no event).

**Entities** (one device "GridTracker" per config entry):

| Entity | Notes |
|---|---|
| `sensor` WSJT-X state | enum above |
| `sensor` Band | from dial frequency via an amateur band table (160m–70cm); unknown outside bands |
| `sensor` Dial frequency | MHz |
| `sensor` Mode | from Status (e.g. FT8) |
| `sensor` Roster stations | count of stations in the latest roster (GridTracker only) |
| `sensor` Longest distance | max `distance` in the latest roster, in the configured unit (GridTracker only) |
| `sensor` Last roster | timestamp of the latest accepted roster (GridTracker only) — shows if the hook stopped |
| `sensor` Wanted calls seen | wanted callsigns currently in the roster, comma separated in order of appearance, empty when none; attributes: per-station details (as the event data) and `count`. Over 255 characters the state is trimmed with `+N more` (attributes stay complete) |
| `sensor` Wanted CQ zones seen | wanted zones currently heard, comma separated ascending, empty when none; attributes: zone → list of calls heard in it, and `count` |
| `sensor` Wanted states seen | wanted states currently heard, comma separated ascending, empty when none; attributes: state → list of calls heard in it, and `count` |
| `text` Wanted callsigns | comma/space separated; normalised to upper case, de-duplicated; stored in the config entry options; change applies to the current roster immediately; max 255 characters (≈35 calls), longer input rejected with an error |
| `text` Wanted CQ zones | integers 1–40, comma/space separated; same storage, behaviour and limit |
| `text` Wanted states | comma/space separated; a 2-letter entry means a US state (`CA` → `US-CA`), otherwise the full ISO code (`CA-BC`); upper-cased, must match `^[A-Z]{2}-[A-Z0-9]{1,3}$` after normalising; same storage, behaviour and limit |

There is no binary sensor and no alert-message sensor: automations trigger on the event (for notifications)
or on the three "seen" sensors (for dashboards/conditions).

Roster-derived sensors are unavailable when GridTracker is off, no roster has been accepted, or the roster
expired.

**Several WSJT-X instances** on one port (distinguished by the packet's client id): the state sensor shows the
busiest instance (transmit > enabled > listen > idle); band, frequency and mode come from the most recently
active instance.

**Repo conventions:** start from `~/projects/hass-satpasses` (pytest-homeassistant-custom-component pin, ruff
py314, CI with pytest + hassfest + HACS action, tag-triggered release that checks the tag against the manifest
version). GPLv3. Repo description and topics (`hacs`, `hacs-integration`, `home-assistant`, `amateur-radio`,
`wsjt-x`, `gridtracker`) set before the first CI run. The companion has its own `pyproject.toml` under
`publisher/` with tests.

### Cutover on the user's station (amaroq74/hass)

1. Install the integration via HACS; configure port 2237 and the roster topic.
2. Stop and remove the `wsjtxmon` container and `docker/wsjtxmon/` (frees UDP 2237).
3. On the office PC: install the companion into a venv, install `cr-alert.sh`, keep Hunting = Callsign; stop
   using `~/bin/gtrack_listen.py`.
4. Point `wsjtx_monitor` at the new state sensor (values become lower-case) and change `gridtracker_alarm` to
   trigger on the `gridtracker_wanted_station` event, using the event's `message` for the speech/phone text;
   update the dashboard; remove the old `gridtracker/*` and `wsjtx/status` sensors from `config/mqtt.yaml`.

## Left to the builder

- Internal structure, coordinator vs. plain callbacks, test layout.
- Exact band table edges; how dial frequency maps to band at band edges.
- Log file rotation details for the companion.

## Decisions from the builder check

- Re-alerting: per newly appearing wanted station via the event, reset when it leaves the roster (user).
- "Seen" sensors replace the binary sensor and message sensor (user).
- Wanted US states / Canadian provinces added as a third rule, matched on GridTracker's `state` code (user).
- Roster expiry after 10 min / on idle (designer's call).
- Last roster wins with several PCs; one PC supported (designer's call).
- 255-character limit on the wanted lists and seen sensors, with validation / trimming (designer's call).
- Several WSJT-X instances aggregated into one set of entities (designer's call).
