# Screen platform: from NSPanel add-on to a general screen extension for Home Assistant

Date: 2026-12-14. Fork `main` at `7dd706c9` (4.8.13-rg.4). Research and planning only: nothing here is built, deployed
or changed on a device.

## Recommendation

1. **Don't build a general-purpose screen product for other people yet.** That space filled up in the last few
   weeks. **Tessera** (formerly ESP Screens) is a Home Assistant app with ESPHome-based LVGL firmware for about 30
   ESP32 boards, a drag-and-drop editor, layouts sent without a reflash, OTA from HA, and every setting as an HA
   entity. It has ~1.5k stars, was covered widely in November 2026, and ships almost daily. HomeTiles,
   openHASP and ESPHomeDesigner cover the rest. A second "cheap ESP32 screens for HA" project would compete with
   all of them without an edge.
2. **Build a platform for our own fleet, around what only we have.** No other project has all of these: one
   backend that drives a real Nextion NSPanel *and* our own LVGL firmware over the same MQTT protocol; dark-room
   lux control and the voice overlay on the nightstand; data pages (`cardData`) for an always-on ops wall; and,
   once item 146 lands, an editor preview that runs the firmware's own UI. Make that solid and easy to run, not
   broad.
3. **Use Home Assistant's own machinery instead of writing an integration first.** Phase 1 has the add-on (and the
   firmware) publish **MQTT discovery**. Every screen then becomes an HA device with entities (online, firmware,
   current page, brightness, screen on/off, wake, a screenshot image, later an update entity). This is additive, needs
   no config flow, and works on any install with an MQTT broker. The add-on stays the runtime, and the existing
   standalone container covers non-Supervisor installs. Write a custom integration later, thin, and only for what
   MQTT discovery can't do.
4. **Keep upstreaming NSPanel fixes, and don't split or rename yet.** The NSPanel path is upstream's product;
   PRs #1502 and #1503 are open. Move to a new repo with NSPanel as one driver only when the device-agnostic model
   (Phase 3) exists and the diff no longer fits upstream. GPL-3.0 carries over to anything taken from the fork.
5. **Spend two days on Tessera before Phase 3**, on a spare board, not a live panel. Its runtime-layout design over
   the ESPHome native API is the strongest argument for using ESPHome as our firmware toolkit later. If it does
   ~80% of what the lab wall and a voice screen need, move those screens to it and keep our firmware for the
   nightstand.

First phase (small, about a week): MQTT discovery for every panel, a protocol version in the device
announcement, and a canary path so changes reach the spare screen before the bedroom. Details in
[Roadmap](#7-roadmap).

## Decisions to make

| # | Decision | Options | Recommendation |
|---|---|---|---|
| D1 | **Scope** | (a) a platform for our own fleet, published as-is; (b) a public product that competes for users | **(a).** Revisit after Phase 3 if a real gap remains next to Tessera, HomeTiles and openHASP. |
| D2 | **Move the ESP32 screens to Tessera?** | (a) no; (b) all of them; (c) the lab wall and voice screens only | **Not now; spike first (2 days).** Our firmware does things Tessera doesn't: lux dark-room, voice overlay to our own server, data pages, an MQTT link with no ESPHome. Tessera does things ours doesn't: OTA from HA, multi-board, on-screen settings. Decide with the spike's results. |
| D3 | **Architecture** | (a) add-on only; (b) custom integration only; (c) add-on as runtime plus MQTT discovery now, thin integration later | **(c).** See [section 3](#3-architecture-add-on-integration-or-both). |
| D4 | **Upstream or split** | (a) stay a fork and upstream everything; (b) split now; (c) upstream NSPanel fixes, split when the device model lands | **(c).** |
| D5 | **Name** (only when splitting) | e.g. "Panelkit", "Screenhouse", "HA Screens" (check that none is taken) | Defer to Phase 3. Avoid "Tessera"/"Tesserae" lookalikes and "Lovelace" (HA's retired dashboard name). |
| D6 | **Protocol** | (a) keep the NSPanel tilde strings forever; (b) JSON protocol 2.0 for custom devices now; (c) add a version to the announcement now, JSON 2.0 with the device model | **(c).** |
| D7 | **Licence of new code** | GPL-3.0 (forced for fork-derived code); MIT for fresh code such as an integration or the firmware | Everything in this repo stays **GPL-3.0**. Firmware stays **MIT**. Don't copy Tessera code (AGPL-3.0); read it for ideas. |
| D8 | **Canary path** | (a) as today, every push to `main` reaches all four panels; (b) a standalone backend instance for the spare screen | **(b)**, from Phase 1. |

## 1. Where things stand

Confirmed from the code and docs in this repo, `rgregg/nightstand-screen` and `rgregg/nightstand-voice`.

- **Add-on** (`nspanel-lovelace-ui/`, Python, ~4.2k lines in `mqtt-manager/`): one process talks to HA over the
  websocket API (state cache, service calls) and to panels over MQTT (`cmnd/<panel>/CustomSend`,
  `tele/<panel>/RESULT`) or HA's ESPHome events (`use_ha_api`). A second process serves the ingress editor
  (`web.py`), with a token-guarded localhost preview server. Config is one `panels.yaml` in `addon_config`, so it
  goes into HA backups. There's also a standalone mode (plain Python or Docker, with a long-lived token) for HA
  Container installs.
- **Device types** (`device.py`, spec `docs/superpowers/specs/2026-12-13-device-type-design.md`): `eu`, `us-p`,
  `us-l` for NSPanels, and `custom` for our firmware. A custom device announces itself in the startup event:
  `event,startup,55,eu,device=nightstand-screen,fw=...,screen=800x480,caps=cardData+touch+lux`. Capabilities gate
  `cardData`. TFT updates and Tasmota button rules never go to an announcing device.
- **Firmware** (`nightstand-screen`, MIT, PlatformIO + Arduino + LVGL 9): a portable C++ core (protocol, page
  models, brightness, wake guard), board code for the Sunton 4.3", Waveshare 7B and CrowPanel 7.0, a SoftAP portal,
  web OTA (`/update`), `/screenshot`, MQTT discovery for a lux sensor, and the voice overlay over its own link.
  It scales the EU 480x320 layout to the panel.
- **Editor**: card tabs, gallery, entity, icon and colour pickers, and a preview generated from the Nextion HMI
  files. Item 146 (in progress) runs the firmware's LVGL UI in the browser as WASM for an exact preview. Item 147
  (next) fixes an editor that's too busy and page selection that's awkward.
- **Voice** (`nightstand-voice`): its own WebSocket protocol, now **1.0** with `{major, minor}` versions in
  `hello`/`welcome` and TLS with a pinned certificate. `docs/protocol-comparison.md` weighed ESPHome's native API
  and Wyoming, kept its own protocol, and suggested trying ESPHome as a *firmware toolkit*.
- **Live panels**: `kitchen_panel` (real NSPanel, Tasmota, `us-p`), `nightstand_dev` (bedroom), `voice_dev`
  (spare voice screen), `homelab_display` (lab wall). Every push to fork `main` that bumps the version reaches all
  four, because HA builds the add-on from `main`.
- **Upstream**: PR #1502 (sleep to default card, the nightstand's one hard dependency) and #1503 (subscribe to the
  entities in use) are open with no review yet. The upstreaming plan is
  `docs/superpowers/plans/2026-12-09-upstreaming-plan.md`.

## 2. Prior art

Facts checked on 2026-12-14 (GitHub API and project pages; stars rounded).

| Project | What it is | Licence, activity | Strong at | Weak for us |
|---|---|---|---|---|
| **Tessera** (MaxGramser/homeassistant_espscreen) | HA app (add-on) + ESPHome firmware with custom LVGL components. Editor in an HA panel; layouts go to the screen as ESPHome actions (`esphome.<screen>_screen_message`), no reflash. | AGPL-3.0; ~1.5k stars; releases daily (screens-v0.4.124 on 2026-12-13). One maintainer, asking for funding; GitHub issues are for bugs only, features go through a wishlist on its site. | Breadth: ~30 boards from 2.8" to 10.1" (Waveshare 7B and Sunton 7" "experimental"; our Sunton 4.3" and CrowPanel 7.0 not listed). Grid sized per glass, portrait or landscape. OTA from the app (builds per screen with the ESPHome CLI, nightly auto-update). Every setting is an HA entity. Alerts and page changes from automations. Per-screen override YAML. Layout revision ping and resend. | Needs Supervisor and the ESPHome toolchain. No NSPanel. No lux dark-room, no link to our voice server, no ops-wall data pages. Governance runs through one person. |
| **openHASP** (HASwitchPlate) | ESP32 firmware (LVGL), pages as JSONL objects (`p1b2.text=...`) over MQTT; HA custom component maps objects to entities. | MIT; ~1k stars. Firmware: last release 0.7.0-rc13 (2024-08), nightlies since; component 0.7.10 (2026-12-08). | Generic object model over MQTT, which is the right idea; many boards; the custom component shows how to put JSONL pages in HA config. | Release stalled two years; layout by hand in JSONL with absolute coordinates; no visual editor in the box (third-party ones exist). |
| **ESPHome LVGL** | `lvgl:` component in ESPHome firmware: pages and widgets declared in YAML, updated by lambdas/actions; LVGL 9.6 since 2026.11. | ESPHome (MIT Python, GPLv3 C++); core of the HA ecosystem. | OTA (signed since 2026.4), Noise-encrypted API, update entities, Improv, dashboard, huge board support. | Static layout at compile time. A runtime layout needs custom C++ (what Tessera did), which our firmware design doc rejected as "fighting the framework". |
| **NSPanel HA Blueprint** (Blackymas) → **NSPanel Easy** (edwardtfn) | ESPHome firmware + Nextion TFT + an HA blueprint for the NSPanel. Blueprint moved to NSPanel Easy in 2026. | NSPanel Easy MIT, ~0.4k stars, active; Blueprint ~2k stars, last push 2026-07. | The most-used NSPanel route; config by blueprint UI. | NSPanel only; versions of ESPHome, TFT and blueprint must move in lockstep (their own release notes warn about it). |
| **HomeTiles** (GalusPeres) | Tile firmware for ESP32-P4/S3 displays + "HomeTiles Bridge" custom integration (from the Marketplace) that discovers and pairs displays and hands over MQTT credentials. | MIT; ~330 stars; active. | Discovery and pairing done in an integration; credential handover to the device. | Few boards (Tab5, Waveshare P4); young. |
| **ESPHomeDesigner** (koosoli) | Drag-and-drop editor that writes ESPHome display YAML, as an HA integration or a standalone web app. | GPL-3.0; ~1.2k stars. | Shows that an editor can be an integration panel. | Generates YAML, so every change is a rebuild and flash. |
| **Browser kiosks**: Fully Kiosk, WallPanel (j-a-n), browser_mod, kiosk-mode | A tablet or browser shows a Lovelace dashboard. browser_mod makes the browser an HA device; Fully Kiosk has an official HA integration (screen, brightness, screenshot, camera). | browser_mod MIT ~1.9k; WallPanel GPL-3.0 ~0.9k; Fully Kiosk proprietary app. | Real dashboards and every custom card; the Fully Kiosk integration is the model for "a screen as an HA device". | Android tablets, power and heat, reliability complaints (freezes, device id drift); not ESP32. |
| **Server-rendered screens**: RemoteWebViewClient (strange-v), our own `marina-board-screen` | A headless browser renders a page and streams pixels or JPEGs to an ESP32. | MIT; ~170 stars. | Any web page on a cheap screen. | Laggy touch; a server per screen fleet. |

### Would joining one of them beat our own platform?

- **For ESP32 screens in general: probably yes, Tessera.** If the goal were "make it easy for anyone to put
  screens around a house", contributing to Tessera (boards, cards) beats building a rival. Two catches: it's AGPL
  and run by one person through a wishlist, so our needs wait in their queue; and it's ESPHome-only, so the NSPanel
  and our MQTT firmware don't fit.
- **For our fleet: not yet.** The nightstand is our firmware's reason to exist (lux to zero, wake guard, voice
  overlay, alarms on screen). The lab wall's data pages and the NSPanel have no equivalent elsewhere. The spike
  (D2) tells us whether the lab wall and voice screens could move.
- **What to borrow rather than reinvent:**
  - From Tessera: the grid sized per screen in physical units, and a layout revision ping with full resend on
    mismatch (we resend on `startup` only). Also every screen setting as an entity, alerts and page changes as
    actions, and "Identify" (blink the screen).
  - From the Fully Kiosk integration: which entities a screen device should have (screen on, brightness, screenshot
    image, current URL/page, restart).
  - From HomeTiles: pairing that hands per-device MQTT credentials to the screen.
  - From openHASP: a generic object model over MQTT as the long-term shape of protocol 2.0.
  - From ESPHome: signed OTA, update entities, and maybe the whole firmware toolkit later ([section 4](#4-a-device-agnostic-model)).

## 3. Architecture: add-on, integration, or both

| | Supervisor add-on (today) | HA custom integration | Both: add-on as runtime + thin integration |
|---|---|---|---|
| Runs on | HA OS / Supervised (Container via our standalone image) | Every install type; Marketplace (HACS built in since HA 2026.11) | Every install; the backend is an add-on or a container |
| Devices and entities | None today. With **MQTT discovery**, any install with a broker | Native (device registry, config entries) | MQTT discovery for state; integration adds services and repairs |
| Editor | Ingress panel in the sidebar (works now) | `panel_custom` / frontend panel; must be rewritten to run inside HA's frontend or proxied | Keep ingress; the integration can register a sidebar link |
| Long-running work (HA websocket, MQTT, history fetches, preview server) | Own process; a crash doesn't touch HA | Inside HA's event loop; must be fully async; a bug slows HA | Stays in its own process |
| Effort | Done | Port ~4k lines of threaded Python to async HA code, plus tests against HA's harness | Phase 1 is a few hundred lines in the add-on |
| Upstream fit | Upstream is an add-on | Far from upstream | Discovery is a small, optional add-on feature |

**Recommendation: both, in that order.** Phase 1 is MQTT discovery from the add-on. Each panel becomes an HA device
with these entities:

| Entity | Type | NSPanel | Custom firmware |
|---|---|---|---|
| Online | `binary_sensor` (connectivity), from the last message or LWT | yes (add-on side) | yes (LWT) |
| Firmware / device / protocol | sensors, and `sw_version` in the device | Tasmota/TFT versions from startup | from the announcement |
| Current page | `sensor`; `select` to change page | yes | yes |
| Brightness, screen on/off | `number`, `switch` (maps to `dimmode~`/`timeout~`) | yes | yes; lux stays the firmware's ceiling |
| Wake, sleep, restart, identify | `button` | partly | yes |
| Screenshot | `image` (MQTT image entity) after a "take screenshot" button | no (Nextion can't) | yes (firmware has `/screenshot`) |
| Firmware update | `update` (MQTT update entity) | no (TFT flow stays as is) | Phase 2 |
| Lux | `sensor` | no | already published by the firmware |

Then, only if needed: a **thin custom integration** that finds the backend (Supervisor discovery or zeroconf), adds
a config flow, HA repair issues ("panel X doesn't announce itself", "card needs a capability the device lacks"),
and services such as `screen.show_alert` and `screen.show_page`. It should not hold the runtime. Non-Supervisor
installs keep using the standalone container, which already exists.

Why not move the backend into HA: the backend keeps its own HA websocket, MQTT client, history cache and preview
server. As an integration all of that would run in HA's process, and a slow history fetch or a protocol bug would
then hurt HA itself. The add-on boundary is a feature.

## 4. A device-agnostic model

### Objects

- **Screen**: one physical device (today a "panel" in `panels.yaml`). It has a driver, an identity (MQTT topic
  name, device id from the announcement), a screen class, capabilities, and settings (sleep, brightness, default
  page).
- **Page**: what a screen shows at once (today a "card": `cardEntities`, `cardGrid`, `cardThermo`, `cardData`...).
  A page has a *type* and *content* (entities, sections, rules) and no pixel positions.
- **Widget**: a unit inside a page (an entity row, a grid tile, a data section, a gauge). Today these are implicit
  in each card type; `cardData` sections are the first explicit ones.
- **Layout**: how a page's widgets fit a **screen class**. Classes come from the announced `screen=` and a
  physical size: `small` (NSPanel 480x320 or 320x480), `medium` (800x480 at 4.3" to 7"), `large` (1024x600 and up). The
  NSPanel driver keeps its fixed Nextion layouts (4 rows, 6 tiles). Custom firmware lays widgets out on its own grid,
  as Tessera does, instead of scaling the EU grid.

`panels.yaml` stays the source of truth through Phase 2. Phase 3 adds a `screens:` view of the same data; old
configs keep loading.

### Drivers

One interface in the backend: `connect`, `send_page(page, layout)`, `update(widgets)`, `on_event`, `capabilities`,
`health`. Driver by driver:

| Driver | Transport | Status | Notes |
|---|---|---|---|
| **NSPanel (Nextion)** | MQTT (Tasmota) or HA ESPHome events | Today's code | Frozen protocol; TFT updates; Tasmota button rules. Stays upstream-compatible. |
| **Custom LVGL firmware** | MQTT, tilde strings now, JSON 2.0 later | Today, via `model: custom` | The driver that grows. |
| **Browser kiosk** | MQTT over WebSocket, or the editor's own connection | Nearly free after item 146 | The WASM build of the firmware UI *is* a screen. Open it full screen on a tablet and it becomes another custom device with `device=browser`. Worth a prototype; no Android app needed. |
| **ESPHome device** | ESPHome native API (HA's ESPHome integration) | Option, Phase 5 | Either our UI core as an ESPHome external component (ESPHome brings OTA, encryption, provisioning, update entities) or driving a Tessera-style device. Decide with the spike. |

### Capability negotiation

Already started: `caps=` in the announcement gates `cardData`, `touch`, `lux` and `voice`. Extend it the same way:

- The backend checks each page against the device's capabilities **at config validation** (editor warning) and
  **at runtime** (skip with a log line and a repair issue). It never sends a page the device can't draw.
- New capabilities are additive names (`gauge`, `trend`, `alert`, `screenshot`, `ota`, `json2`). Unknown ones are
  ignored, as now.
- Size limits (rows, tiles, memory) are capabilities too (`maxTiles=24`) rather than per-model constants.

### Protocol versioning

Follow nightstand-voice's 1.0 rules (major/minor; a major mismatch stops the link; a missing version means the
oldest).

- **Now (Phase 1):** add `proto=1.0` to the announcement. 1.0 is the NSPanel tilde protocol plus the `cardData`
  messages as they are today. An announcement without `proto` counts as 1.0. Nothing changes on the wire for
  NSPanels or upstream.
- **Phase 3:** **protocol 2.0** for custom devices that announce `caps=json2`. It uses JSON over MQTT on its own
  topics (`screens/<id>/cmd`, `screens/<id>/evt`, retained `screens/<id>/state`) with `{"v":"2.0","t":...}`
  messages, page and widget objects (borrowing openHASP's object model), and a layout revision for resync (Tessera's
  idea). The backend speaks 1.0 to everything else. The firmware keeps 1.0 support until every screen runs 2.0.
- **Security on the device link.** Today: MQTT with per-device logins. Before anything leaves the LAN, or when
  screens carry secrets (voice tokens), use MQTT over TLS with a pinned broker certificate, the same pattern as
  voice's TLS. The voice link stays separate (it's 1.0 and TLS already).

## 5. Fleet features

| Feature | How | Phase |
|---|---|---|
| **Discovery and onboarding** | The device's portal already takes Wi-Fi, MQTT and panel name. Next: the device publishes a retained `screens/<id>/hello` (announcement fields) before it's configured; the backend lists "new screens" in the editor; one click adds a `panels.yaml` entry and (later) hands over a per-device MQTT login (HomeTiles' pairing). Until then, an unknown topic sending `event,startup` shows as "unknown panel" in the log and editor. | 1 (list), 2 (adopt) |
| **OTA** | Firmware builds go to GitHub Releases with a SHA-256 and a manifest. The backend serves or links them; an MQTT `update` entity per screen shows installed vs latest; "Install" sends `ota~<url>~<sha256>`, and the device pulls, verifies the hash, flashes the spare partition and rolls back if it doesn't reach MQTT in N minutes. Later: signed images (ESP-IDF app signing). The web `/update` stays for the bench. The fleet goes **spare screen first, then lab wall, then bedroom**, each waiting until the previous one reports healthy. | 2 |
| **Screenshots** | A `button` entity asks for one; the device publishes a PNG to `screens/<id>/screenshot` (or the backend fetches `/screenshot` over HTTP with the device's admin login); an `image` entity shows it. Without a device, the WASM renderer (146) draws the same page from the same state, for docs and the editor. | 1 (entity), 3 (WASM) |
| **Health** | The device publishes RSSI, free heap/PSRAM, uptime, reset reason, MQTT reconnects and protocol errors every 60 s; the backend adds last-seen and message rates; HA entities for each, and a repair issue or notification when a screen is offline for over 10 min. | 1 (online, last seen), 2 (rest) |
| **Config backups** | `panels.yaml` is in HA backups through `addon_config`. Add: the editor keeps the last N saved versions with a diff and "restore" (and a git export option); devices keep only NVS settings, which the portal can export. | 2 |
| **Per-device secrets** | One MQTT login per screen (already the design), the OTA/admin password per device, and the voice token per device. The backend generates them at adoption and stores them in the add-on's private data, never in `panels.yaml`. Rotating one means re-pairing that screen only. The firmware already compiles in no secrets. | 2 |

## 6. Upstream, naming, licence

- **Keep upstreaming** the NSPanel-side work exactly as the upstreaming plan says: PR #1502, #1503, then grid font,
  buttons, editor, preview, then "panels running other firmware" (the announcement and `model: custom`). It all
  helps NSPanel users, and every merge shrinks what we carry. MQTT discovery (Phase 1) is a good upstream candidate
  too, as an opt-in.
- **Don't upstream** the device-agnostic model, protocol 2.0, OTA for our firmware, or `cardData`. Upstream's
  product is "Lovelace look-alike on an NSPanel"; joBr99 answered a preview request with "build an emulator with an
  ESP32", which suggests interest in hooks, not in a platform.
- **When to split:** when Phase 3 starts, the fork no longer stays mergeable with upstream. Then create a new
  repo, bring the backend over with history, and run the NSPanel code as a driver that keeps tracking upstream
  (merge upstream's `mqtt-manager` changes into the driver). Until then the fork is the cheapest home.
- **Naming:** keep "NSPanel Lovelace UI (fork)" until the split. Pick the new name then (D5).
- **Licence:** the fork is **GPL-3.0** (upstream's). Anything derived from it, the backend and the editor, stays
  GPL-3.0, including after a split. A fresh integration with no fork code could be MIT, but keeping one licence is
  simpler. The firmware is **MIT** and talks over MQTT, so it is a separate work and can stay MIT. Don't copy Tessera
  code into either: AGPL-3.0 would make the combined backend AGPL. openHASP and HomeTiles are MIT, so their code is
  fine to borrow, with attribution.

## 7. Roadmap

### Phase 0: decide and spike (this week, about 2 days)

- Ryan settles D1 to D8.
- **Tessera spike** on a spare supported board (a Waveshare 7B, if one is free), *not* a live panel. Try: the lab
  wall's pages as tiles, a voice screen without the overlay, OTA, entities, how layouts go across. Write up what
  carries over and what doesn't, as `docs/plans/2026-12-xx-tessera-spike.md`.
- Item 146 (WASM preview) goes on as planned; item 147 (editor polish) goes on too, scoped as below.

### Phase 1: the fleet in Home Assistant (about a week, all additive)

- Add-on: MQTT discovery per panel (device + online, firmware, current page, page select, brightness, screen on/off,
  wake/sleep/restart buttons), behind a top-level `mqtt_discovery: true`, off by default for upstream's sake. Removing
  it clears the retained configs.
- Firmware: `proto=1.0` in the announcement; health sensors; screenshot on request to an `image` entity; restart
  and identify commands.
- Backend: list unknown panels that announce themselves.
- **Canary:** a standalone container of the backend (the existing standalone mode) on the branch, driving only
  `voice_dev`, whose entry moves out of the add-on's `panels.yaml`. Changes run there for a day before going to
  `main`.
- Done when all four panels show as HA devices with correct online/page/brightness, and nothing else changed.

### Phase 2: fleet operations (2 to 3 weeks)

- OTA with update entities, hash check, rollback, staged across the fleet.
- Adopt a new screen from the editor; per-device MQTT logins and secrets generated by the backend.
- Health in full; repair issues or notifications for offline screens.
- Editor: saved versions with diff and restore.

### Phase 3: device-agnostic model (4 to 6 weeks; the split happens here)

- `screens:` / pages / widgets / layouts per screen class, loading old `panels.yaml` unchanged.
- Driver interface; the NSPanel and custom-firmware drivers moved behind it.
- Protocol 2.0 (JSON) in the firmware and the custom driver; layout revision resync.
- Firmware lays out widgets on its own grid per screen class instead of scaling EU.
- The editor uses the WASM renderer for every custom device and screen class; thumbnails and screenshots come from it.
- New repo, new name, NSPanel driver tracking upstream.

### Phase 4: optional

- Thin HA integration (config flow, repairs, `screen.show_alert` / `screen.show_page` services), published to the
  Marketplace, but only if D1 changes to a public product.
- Browser-kiosk driver from the WASM build.
- ESPHome as the firmware toolkit (our UI core as an external component), if the spike shows it pays off.

## 8. Migration of the live panels, with no downtime

Rules: one panel at a time; the spare screen first and the bedroom last; the kitchen NSPanel only gets additive
changes; every step can be undone by reverting a commit and updating the add-on, or by moving a panel back.

| Step | `voice_dev` (spare) | `homelab_display` (lab wall) | `nightstand_dev` (bedroom) | `kitchen_panel` (NSPanel) |
|---|---|---|---|---|
| Device type (2026-12-13 spec; skip what's done) | `model: custom` | `model: custom`, then `cardData` pages | `model: custom` | no change |
| Phase 1 canary | moves to the standalone canary backend | stays on the add-on | stays | stays |
| Phase 1 release (add-on with discovery on) | back to the add-on after a day on canary | gets entities | gets entities (daytime update, so a problem shows before night) | gets entities; the HA websocket and MQTT paths are unchanged |
| Phase 2 OTA | first OTA through the update entity | second, after the spare reports healthy for a day | last | n/a (TFT flow unchanged) |
| Phase 3 protocol 2.0 | first to run `json2` firmware; the backend keeps 1.0 for the rest | second | last; keep 1.0 firmware on hand to roll back | stays on 1.0 forever |

Two things make this safe. The backend picks the protocol per device from the announcement, so mixed firmware
versions run at once. And no device has to change on the same day as the backend: every step works with the old
firmware, as the device-type spec already showed.

### Where items 146 and 147 fit

- **146 (WASM preview)** is the most important piece of the platform, not a side feature. One UI codebase serves
  three places: the device, the editor preview (and thumbnails), and screenshots without a device. It could also
  become a fourth: a browser kiosk. Two asks for the worker. Build the WASM as a versioned artifact of
  `nightstand-screen` (same tag as the firmware), and let the editor load the build that matches a device's
  announced `fw=` (falling back to the newest). Keep the HMI-based preview for NSPanels; it's the right renderer
  for a Nextion.
- **147 (editor polish)** should go ahead now, scoped to today's `panels.yaml`. Shape the navigation the way Phase 3
  will need it anyway: pick a **screen** first (with its device type, online state and announced capabilities
  visible), then its **pages** as a list or strip, then the page editor with the preview. That ordering survives
  the move to `screens:` and makes page selection less awkward now. Hide what a device can't use (already done for
  `custom`) instead of greying it out.

## Sources

- Tessera: https://github.com/MaxGramser/homeassistant_espscreen (README, README_EXTENDED.md, boards.yaml, read
  2026-12-14); https://www.cnx-software.com/2026/11/23/tessera-open-source-dashboard-for-home-assistant-runs-on-esp32-touchscreen-devkits/
- openHASP: https://github.com/HASwitchPlate/openHASP/releases, https://github.com/HASwitchPlate/openHASP-custom-component/releases
- ESPHome: https://esphome.io/components/lvgl/, https://esphome.io/changelog/2026.11.0.html, https://esphome.io/changelog/2026.4.0/
- NSPanel HA Blueprint / NSPanel Easy: https://github.com/Blackymas/NSPanel_HA_Blueprint, https://github.com/edwardtfn/NSPanel-Easy
- HomeTiles: https://github.com/GalusPeres/HomeTiles, https://github.com/GalusPeres/HomeTiles-Bridge
- ESPHomeDesigner: https://github.com/koosoli/ESPHomeDesigner
- Kiosks: https://github.com/thomasloven/hass-browser_mod, https://github.com/j-a-n/lovelace-wallpanel, https://www.home-assistant.io/integrations/fully_kiosk/
- RemoteWebViewClient: https://github.com/strange-v/RemoteWebViewClient
- HA 2026.11 Marketplace (HACS built in): https://www.home-assistant.io/blog/2026/11/04/release-202611/
- In our repos: `docs/superpowers/plans/2026-12-09-upstreaming-plan.md`, `docs/superpowers/specs/2026-12-13-device-type-design.md`,
  `nightstand-screen/docs/design.md`, `nightstand-voice/docs/protocol.md` and `docs/protocol-comparison.md`.
