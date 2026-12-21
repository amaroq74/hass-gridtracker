# GridTracker page on amaroq.com — design

**Intent:** a page on the N6AMQ radio site (`~/projects/amaroq.com/ryan/radio/gridtracker/`) that describes the
hass-gridtracker integration for other hams, and shows how I use it to drive the backlit N6AMQ sign in the shack
as a WSJT-X status light.

**Approaches considered**
- Wiring: (1) publish the ESP8266 (`esp01_1m`) config as it runs, with a pin table and no diagram;
  (2) keep the ESP32/D23 diagram and publish an ESP32 version of the config; (3) redraw the diagram.
  **Picked (1)**: the diagram doesn't match the hardware actually in use.

**Design**
- Same layout and styles as `ryan/radio/psk-reporter/`.
- Sections: overview (with data-flow diagram, GitHub link), install & setup (condensed README),
  entities and the `gridtracker_wanted_station` event, my wanted-station alert automation, the shack status light
  (photo, state→colour table, pin table, ESPHome config, template light, WSJT-X automation).
- ESPHome config published transmit-only: no `remote_receiver`, no API key, no fallback AP password.
- Shack photo: metadata stripped; the child's photo on the shelf blurred.
- Also: entry on the radio page's Projects list, `sitemap.xml`, `llms.txt`. Commit locally; do not deploy.

**Builder's calls:** the "Ham Light 270" button sends `0x000C` (same as 30); the code pattern says `0x000E`, published
that way. The template light's "sync" steps target `light.ham_light_control`, which no longer exists; they are the last
step of their scripts, so they're left out of the published copy without changing behaviour.
