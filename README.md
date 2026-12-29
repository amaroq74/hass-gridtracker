# GridTracker for Home Assistant

Show what [WSJT-X](https://wsjt.sourceforge.io/) is doing in Home Assistant — idle, listening, TX enabled
or transmitting, with band, dial frequency and mode — and get an alert when a wanted station that you
haven't worked yet shows up in [GridTracker2](https://gridtracker.org/)'s call roster.

- Listens for WSJT-X's UDP messages directly; no add-on or extra service on the HA side.
- Wanted **callsigns**, **CQ zones** and **US states / Canadian provinces** are edited from Home Assistant
  and take effect immediately. Any one of them is enough for an alert.
- One Home Assistant event per newly appearing wanted station, so you hear about each one, plus sensors
  listing the wanted calls, zones and states currently on the air.
- GridTracker2 is optional. Without it you still get the WSJT-X station state.

This is an unofficial, community-made integration. It is not affiliated with or endorsed by the GridTracker or
WSJT-X projects.

See the [project page](https://n6amq.com/gridtracker/) for a write-up, including the sign in my shack that it drives.

## How it works

```
WSJT-X ──UDP──▶ GridTracker2 ──Forward UDP──▶ Home Assistant :2237   (station state, band, frequency, mode)
                     │
                     └─ call roster hook: cr-alert.json → cr-alert.sh → gridtracker-publish
                                       → MQTT gridtracker/<host>/roster ──▶ Home Assistant   (wanted stations)
```

GridTracker2 has no network interface for its call roster. Its only output is the **call roster script**:
when a new wanted station appears, it writes `cr-alert.json` and runs `cr-alert.sh` (`cr-alert.bat` on
Windows). This repository includes a small command, `gridtracker-publish`, for that hook to call: it
sends the roster to your MQTT broker, where the integration picks it up. Home Assistant then decides what
you want and whether you've worked it (from GridTracker's `worked` flag).

## Installation

### 1. The integration

1. Open **Settings → Marketplace** (Home Assistant 2026.11 or newer) or
   [HACS](https://hacs.xyz/) (older versions), search for **GridTracker**,
   download it and restart Home Assistant.
2. If it doesn't show up, open the menu there, choose **Custom repositories**,
   add `https://github.com/amaroq74/hass-gridtracker` with category
   **Integration**, and search again.
3. Go to **Settings → Devices & services → Add integration → GridTracker**.

| Setting | Default | |
|---|---|---|
| WSJT-X UDP port | 2237 | The integration listens on all interfaces. |
| Use the GridTracker roster | on | Needs Home Assistant's MQTT integration. |
| Roster MQTT topic | `gridtracker/+/roster` | Matches the publisher's default topic for any host. |
| Distance unit used by GridTracker | mi | The unit GridTracker shows distances in. |
| Idle after no activity for | 60 min | No frequency change or TX in this time means idle. |

### 2. Get WSJT-X's UDP messages to Home Assistant

WSJT-X sends to one address. If GridTracker2 receives it, turn on **Forward UDP messages** in GridTracker2
(Settings → General) and forward to your Home Assistant host, port 2237. Without GridTracker, point WSJT-X's
UDP server (Settings → Reporting) straight at Home Assistant.

### 3. The roster hook (only for GridTracker2)

On the computer running GridTracker2 (Python 3.10 or newer):

```bash
python3 -m venv ~/.venvs/gridtracker
~/.venvs/gridtracker/bin/pip install "git+https://github.com/amaroq74/hass-gridtracker#subdirectory=publisher"
```

Copy [`publisher/hooks/cr-alert.sh`](publisher/hooks/cr-alert.sh) (or `cr-alert.bat` on Windows) into
GridTracker2's **Call Roster Scripts** folder — `~/.config/GridTracker2/Call Roster Scripts` on Linux,
`~/Library/Application Support/GridTracker2/Call Roster Scripts` on macOS, `%APPDATA%\GridTracker2\Call Roster Scripts`
on Windows — make it executable (`chmod 755 cr-alert.sh`), and edit the virtualenv path and broker address
in it.

`gridtracker-publish` options (flags, or environment variables):

| Flag | Environment | Default |
|---|---|---|
| `--host` | `MQTT_HOST` | `localhost` |
| `--port` | `MQTT_PORT` | `1883` |
| `--username` / `--password` | `MQTT_USERNAME` / `MQTT_PASSWORD` | none |
| `--tls` | `MQTT_TLS` | off |
| `--prefix` | | `gridtracker` |
| `--topic` | | `<prefix>/<short hostname>/roster` |
| `--file` | | `cr-alert.json` in the current folder |

It never prints anything and always exits successfully, so GridTracker is never disturbed; problems are
written to `gridtracker-publish.log` next to the hook.

### 4. GridTracker2 settings

- **Hunting: Callsign** in the call roster. The hook only runs when a *new* wanted station appears, so with
  callsign hunting nearly every new station triggers it and the roster reaches Home Assistant about every
  FT8 cycle. Home Assistant applies its own wanted lists, so GridTracker's own idea of "wanted" doesn't
  matter (its roster highlighting will mark most stations).
- **Script Enabled**: the button appears in the roster controls once a wanted station has been seen.
  If it reads *Script Disabled* and won't toggle, press **Shift+-** in GridTracker's main window.
- The roster file only contains the stations shown in the roster window, so roster filters (CQ only,
  max age, …) also limit what Home Assistant sees.
- One GridTracker computer per Home Assistant is supported.

## Entities

| Entity | |
|---|---|
| `sensor.gridtracker_wsjt_x_state` | `idle`, `listen`, `enabled` (TX enabled) or `transmit` |
| `sensor.gridtracker_band`, `…_dial_frequency`, `…_mode` | From WSJT-X; the last values stay while idle, and the band also survives a restart |
| `sensor.gridtracker_roster_stations` | Stations in the latest roster |
| `sensor.gridtracker_longest_distance` | Furthest station in the latest roster |
| `sensor.gridtracker_last_roster` | When the latest roster arrived |
| `sensor.gridtracker_wanted_calls_seen` | Wanted callsigns on the air now, e.g. `RI1FJL, VK0EK` |
| `sensor.gridtracker_wanted_cq_zones_seen` | Wanted CQ zones heard now; attribute `zones` lists the calls |
| `sensor.gridtracker_wanted_states_seen` | Wanted states heard now; attribute `states` lists the calls |
| `text.gridtracker_wanted_callsigns` | e.g. `RI1FJL, VK0EK` |
| `text.gridtracker_wanted_cq_zones` | e.g. `23, 24` (1–40) |
| `text.gridtracker_wanted_states` | e.g. `HI, AK, CA-NU` — two letters mean a US state |

When no roster has arrived for 10 minutes or WSJT-X goes idle, the station count and longest distance go to `0`
and the wanted sensors to `None` (also shown when nothing wanted is on the air). `sensor.gridtracker_last_roster`
keeps the time of the last roster, also across restarts, so an old time while you're operating means the hook has
stopped. Each wanted list holds up to 255 characters.

## Alerts

When a wanted, unworked station first appears in the roster, the integration fires the event
`gridtracker_wanted_station` once. It fires again only if the station leaves the roster and comes back.

| Event data | Example |
|---|---|
| `call`, `band`, `mode`, `freq`, `grid`, `dxcc_name` | `RI1FJL`, `20m`, `FT8`, … |
| `cqz`, `state` | `17`, `US-CA` |
| `distance`, `distance_unit` | `5120`, `mi` |
| `reasons` | any of `call`, `cq_zone`, `state` |
| `message` | `Callsign RI1FJL seen, Zone 17 seen` |

```yaml
automation:
  - alias: Wanted station on the air
    triggers:
      - trigger: event
        event_type: gridtracker_wanted_station
    actions:
      - action: notify.mobile_app_my_phone
        data:
          title: GridTracker
          message: "{{ trigger.event.data.message }} ({{ trigger.event.data.band }})"
```

## Troubleshooting

- **Integration keeps retrying with "UDP port … in use"**: something else (an old listener, another
  integration) has the port.
- **Roster sensors stay at `0` / `None` and *Last roster* is old**: check
  `gridtracker-publish.log` in the Call Roster Scripts folder, that *Script Enabled* is on, and that hunting is
  set to Callsign.
- **State stays idle**: WSJT-X's UDP messages aren't reaching Home Assistant's port.

## License

GPL-3.0. See [LICENSE](LICENSE).
