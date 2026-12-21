# GridTracker page on amaroq.com Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Publishable page `ryan/radio/gridtracker/` in `~/projects/amaroq.com`, linked from the radio page.

**Architecture:** Static HTML page copying the `<head>`, `<style>`, header/TOC/footer structure of
`ryan/radio/psk-reporter/index.html`; one image in `images/`. No build step.

**Tech Stack:** HTML/CSS, Python (Pillow) for image prep, `python3 -m html.parser`-based checks.

**Spec:** `docs/superpowers/specs/2026-12-20-website-page-design.md` (hass-gridtracker repo)

## Global Constraints

- Never publish: ESPHome `api.encryption.key`, `ap.password`, `!secret` values, the mobile app notify entity name, the email entity.
- ESPHome config shown transmit-only (`remote_transmitter` on GPIO12, `esp8266: board: esp01_1m`), with `0x000E` for "Ham Light 270".
- Template light shown without the steps targeting `light.ham_light_control`.
- Commit in amaroq.com locally; do not run `deploy.sh`.

## Review Focus

- Photo carries no EXIF/GPS and the child's photo on the right shelf is blurred beyond recognition.
- Every in-page `#anchor` in the TOC resolves to an `id`; every relative link/image resolves to a file.
- YAML blocks escape `<`, `>`, `&` so `{{ }}` / `{% %}` templates render literally.
- Page reads on a 375px-wide screen (code blocks scroll horizontally, don't widen the page).
- Facts match the integration README (entity ids, defaults, event fields).

---

### Task 1: Shack photo

**Files:** Create `~/projects/amaroq.com/ryan/radio/gridtracker/images/status-light.jpg`

- [ ] Resize `~/Desktop/ir_controlled_light/20261220_224917.jpg` to 1200px wide, Gaussian-blur the framed child photo (approx. x 1030–1204, y 380–600), save JPEG q=85 with no EXIF.
- [ ] Verify: `python3 -c "from PIL import Image;i=Image.open(p);print(i.size, i.getexif())"` → size printed, empty EXIF; view the image to confirm the blur.

### Task 2: Page and site links

**Files:** Create `ryan/radio/gridtracker/index.html`; Modify `ryan/radio/index.html`, `sitemap.xml`, `llms.txt`.

- [ ] Write the page: sections Overview, How it works, Installing and setting up, Entities and alerts, My shack status light (photo, state→colour table, parts and pin table, ESPHome config, template light, automations), footer with GitHub link.
- [ ] Add Projects list entry after PSK Reporter, sitemap `<url>` with lastmod 2026-12-20, llms.txt line in the same style.
- [ ] Verify with a check script: no secret strings (`OSczhoKch9`, `g1ZCKRxh0Qg3`, `mobile_app_sm_`, `ryan_amaroq_com`, `remote_receiver`, `light.ham_light_control`) present; TOC anchors and relative links resolve; HTML parses.
- [ ] Render the page in a browser at desktop and 375px widths and look at it.
- [ ] Commit: `git add -- ryan/radio/gridtracker ryan/radio/index.html sitemap.xml llms.txt && git commit`.
