# One app for our screens and voice agents

Date: 2026-12-14. Planning only: nothing here is built, deployed or changed on a device, in Home Assistant or on a
server. Name: **Homespeak** (Ryan's choice, 2026-12-14; see [section 7](#7-name)).

Read with: [screen platform plan](https://github.com/rgregg/nspanel-lovelace-ui/blob/rgregg/screen-platform-plan/docs/plans/2026-12-14-screen-platform.md)
(branch `rgregg/screen-platform-plan`), `rgregg/nightstand-voice` (README, `docs/deploy.md`, `docs/protocol.md`),
`rgregg/nightstand-screen` (README, `docs/design.md`), home-docs `home-lab/services.md`, `home-lab/home-assistant.md`,
`projects/home-mqtt-auth.md`.

> Licensing notes in this plan are an engineer's reading, **not legal advice**.

## Summary (decisions first)

**What it is.** One service, one web UI, that runs our **custom-firmware screens** (nightstand-screen on the
bedroom `nightstand_dev`, the spare `voice_dev`, the lab wall `homelab_display`, and any new Waveshare 7B or
CrowPanel) and our **voice agents** (prompt, voice and model per agent, which device runs which agent, satellites
and clients). It replaces the custom-screen half of the NSPanel add-on fork and the whole `nightstand-voice` server.

**What it is not (Ryan, 2026-12-14).** NSPanels and Tasmota stay on the existing GPL add-on (`kitchen_panel`
keeps running exactly as today). NSPanel support comes back into the app later, once the custom side works
([section 6](#6-later-bringing-nspanels-in)).

**Shape.**

- **MIT, new repo, no fork code in it** except Ryan's own new files after a check ([section 3](#3-repo-and-licence)).
  Ryan's lines inside upstream files are rewritten, not copied.
- **Python 3.12, asyncio, one container image** with three supervised processes: web/core, voice engine, screen
  engine. The voice engine survives restarts of the other two (alarms keep ringing while you edit a page).
- **Standalone first** as a Komodo stack on VM 122 (where the voice server and the MQTT broker already run).
  Built so that the Home Assistant add-on later is a `config.yaml` and a Dockerfile line, not a rewrite
  ([checklist](#29-the-add-on-later-packaging-checklist)).
- **Config** in one directory of plain files (screens, devices, voice, agents), **secrets** in a separate
  backend-only store, **state** in SQLite. Replaces `panels.yaml` (custom screens only),
  `panel_devices.yaml` and the voice server's Komodo variables.
- **Migration with no downtime:** voice moves first by a port swap on the same host (same certificate, same device
  tokens, devices untouched); then the custom screens move one at a time by moving their config between backends
  (same MQTT topics, firmware untouched). Every step has a one-command rollback.

**Smallest useful first step (about 1 to 1.5 weeks):** the new app runs the voice server we have today, plus a web
page to edit voice agents and pick an agent per device, with no redeploy. Screens follow in phase 2.

### Decisions needed

| # | Decision | Recommendation |
|---|---|---|
| U1 | Name | **Decided: Homespeak** (Ryan, 2026-12-14; [section 7](#7-name)) |
| U2 | Protocol to the custom screens at cutover | **Keep protocol 1.0 (tilde strings) first**, so a screen moves with no firmware change; JSON 2.0 later (phase 5) |
| U3 | Repo visibility | **Private to start, public before the add-on phase**, with house data (entities, prompts' personal details, calendars) kept in config, not code |
| U4 | Process layout | **One image, one container, three supervised processes** |
| U5 | Where voice agents' prompts live | **Shared base prompt in the code; personas and voices in app config**, edited in the UI with version history |
| U6 | Web UI login when standalone | **App's own login**, optionally behind the existing reverse proxy for a real certificate |
| U7 | Voice cutover | **Same host, same ports, one swap at a quiet daytime moment**, after a dry run on spare ports |
| U8 | Home Assistant accounts | **Two HA users**: one for screens, one for voice (voice keeps its own, for the logbook and least privilege) |
| U9 | NSPanels later | **First just show and link to the add-on**; a clean-room NSPanel driver only if the kitchen panel needs to live in the app |
| U10 | When to become an add-on | **After all three screens and voice run on the app for 4 weeks without a rollback**, and the config format is at v1 |

Plain-words versions with options are in [section 8](#8-open-questions-for-ryan).

### What this changes in the screen-platform plan's accepted decisions

| Accepted earlier | Now |
|---|---|
| Own fleet only | **Unchanged.** The app is for our devices, published as is. |
| Add-on plus MQTT discovery now, thin HA integration later | **Changed for custom screens:** they run on the new app, standalone first, add-on later. MQTT discovery for them is built in the new app (phase 3). The NSPanel add-on keeps its role for NSPanels (discovery there stays optional and upstream-friendly). Thin integration later: unchanged. |
| Keep upstreaming NSPanel fixes to joBr99, split later | **Upstreaming unchanged.** The split happens **now** for custom screens and voice, as a fresh MIT repo, not a history split of the fork. |
| Versioned announce now, JSON protocol 2.0 later | **Unchanged.** `proto=1.0` in the announcement; 2.0 is phase 5. |
| GPL add-on, MIT firmware | **Changed:** the new app is **MIT**. The fork stays GPL and keeps serving NSPanels. Firmware stays MIT. |
| A test backend for the spare screen | **Kept, and it is the new app:** `voice_dev` is the first screen to move. |
| Name deferred to the split | **Pick it now** (U1). |
| Tessera spike before the device model (D2) | **Dropped** (Ryan, 2026-12-14): custom screens stay on our own firmware. |

---

## 1. What the app is

One service with one web UI, for one household's fleet.

| Area | It does | Today lives in |
|---|---|---|
| **Devices** | One list of every device: custom screens, voice satellites, clients (laptop, Mac app). Identity, room, side of the bed, MQTT topic, firmware, online state, credentials. A screen and the voice board next to it are paired here. | `panels.yaml`, `panel_devices.yaml`, voice.yaml `devices:`, `DEVICE_TOKENS`, `VOICE_SCREEN` |
| **Screens** | Pages per screen (entities, grid, thermostat, data pages, doorbell, screensaver), sleep and brightness, the exact WASM preview, "compare with live screen", screenshots. Later: OTA, health, adoption. | The add-on's engine and editor |
| **Voice agents** | An agent = persona (markdown) + voice (ElevenLabs or Fish, voice id, model) + optional brain + lines. Which agent each device uses. The shared base prompt. Evals and recent turns. | `prompts/`, voice.yaml `agents:`, `VOICE_DEVICE_AGENTS`, the voice server's web page |
| **Voice runtime** | Everything nightstand-voice does today: wake arbitration, turns, tools, timers, alarms, reminders, sleep sounds, calendar, safe mode, TLS with a pinned certificate. | `nightstand-voice` |
| **Connections** | Home Assistant, MQTT, cloud model keys, CalDAV: set once, shown as healthy or not. | Env vars, `panels.yaml` top level |

Out of scope for now: NSPanels and Tasmota (stay on the add-on), ESPHome devices, other households.

## 2. Architecture

### 2.1 Process layout

| Option | Good | Bad |
|---|---|---|
| (a) One process | Simplest | A bug in page rendering or a config reload can take voice (and a ringing alarm) down |
| **(b) One image, one container, 3 supervised processes** (recommended) | Same shape as an add-on (one container); each part restarts alone; one thing to deploy | A small supervisor to run (s6-overlay, already used by the add-on) |
| (c) One image, 3 containers in one stack | Per-part limits and redeploys | The add-on later is one container, so this shape doesn't carry over |

Processes in (b):

- **core**: web UI and API, config store, device registry, secrets, auth, health. The only process that writes
  config. Tells the engines to reload over a localhost API with a per-boot token in `/run`.
- **voice**: today's nightstand-voice server, moved in. Device ports 8765 (ws/http) and 8766 (wss/https). Reloads
  agents and devices between turns, never mid-turn, never by restarting.
- **screens**: the new engine for custom screens: MQTT to the screens, HA state, page rendering, doorbell, data
  pages, screenshots.

Base image: `python:3.12-slim` plus s6-overlay, not the HA add-on base image (no `bashio`; Python reads add-on
options itself), so the same image runs anywhere. Read-only root filesystem, `tmpfs` on `/run` and `/tmp`, no
capabilities, non-root, as the voice stack runs today.

### 2.2 Language and runtime

- **Python 3.12, asyncio, aiohttp** for everything new. The voice server already is this; the screen engine is new
  code (see [section 3](#3-repo-and-licence)), so it is async from the start instead of porting the add-on's threads.
- MQTT: `aiomqtt` (BSD) over paho-mqtt 2.x (EPL/EDL).
- Web UI: plain JavaScript modules and web components, no build step, as the editor is today. The
  `<nspanel-screen-preview>` element becomes `<screen-preview>`, loading the firmware's WASM build.
- Tests: pytest as both repos do today; the voice evals come along unchanged.

### 2.3 Home Assistant connection

One resolver, used by every process, so the add-on later is a branch in one function:

| | Standalone (now) | Add-on (later) |
|---|---|---|
| URL | `HA_URL` (`http://10.0.2.206:8123`) | `http://supervisor/core` |
| Auth | Long-lived token per HA user (secrets store or env) | `SUPERVISOR_TOKEN` (`homeassistant_api: true`) |
| WebSocket | `ws://.../api/websocket` | `ws://supervisor/core/websocket` |

- Two HA users (U8): `homespeak-screens` (read states, call the services pages use, camera proxy for the doorbell)
  and `voice` (exists today). Voice keeps its own token even as an add-on, if wanted, so the HA logbook shows
  "voice" did it.
- Each engine keeps its own WebSocket at first (isolation, same as today's two). Share one later only if it helps.
- Snapshot fallback stays: voice already starts from its last HA snapshot when HA is down; the screen engine gets
  the same.

### 2.4 Config storage

Replace `panels.yaml` (custom screens), `panel_devices.yaml` and the voice env vars with one config directory
(`/config`, the add-on's `addon_config` later) and one data directory (`/data`):

```
/config/                       plain files, no secrets, people and agents can read them, versioned
  app.yaml                     connections (HA URL, MQTT host, ports, time zone), feature switches
  devices.yaml                 every device: kind, room, side, MQTT topic, screen<->voice pairing, agent
  screens/<screen>.yaml        pages, sleep, brightness, default page (new schema; importer reads old panels.yaml)
  voice/voice.yaml             brains, turns, night, tools settings (today's voice.yaml minus devices/agents)
  voice/entities.yaml          what voice can see (today's file)
  agents/<agent>.yaml          voice (vendor, id, model), brain, human name, lines
  agents/<agent>.md            persona (needs {rules} once)
  .history/                    a git repo: every save is a commit (who, when, diff, restore)
/data/                         backend only, never served
  secrets.yaml                 mode 600 (see 2.5)
  state.sqlite                 timers, alarms, reminders, turn index, device last-seen
  tls/                         the voice certificate and key (moved from today's volume)
  turns/, sounds/, cache/      turn audio (14 days), built sleep sounds, HA snapshot, preview cache
```

- The **shared base prompt** (`prompts/base.md`) ships in the image, because it describes the tools of that code
  version. Personas and voices are config (U5).
- `.history` gives restore and diffs, and an optional "push to a private git remote" for an off-box copy.
- Backups: today `panels.yaml` is in HA backups and the voice volume's backup is unverified. Standalone, both
  directories are bind mounts under `/opt/stacks/homespeak/` on VM 122, and phase 1 verifies they are in the
  nightly PBS backup. As an add-on, HA backups cover both.

### 2.5 Secrets

- One store, `/data/secrets.yaml` (mode 600), written only by core, **write-only in the UI** (you can set or
  replace a value, never read it back), never in API responses or the config directory.
- **Env vars win**, so the current asb-to-Komodo flow still works (`OPENROUTER_API_KEY`, `ELEVENLABS_API_KEY`,
  `FISH_AUDIO_API_KEY`, `HA_TOKEN`, CalDAV login). As an add-on, the same names come from add-on options with
  `password` fields.
- What moves in: HA tokens, MQTT password, cloud keys, CalDAV login, UI admin password, voice device token
  **hashes** (today `DEVICE_TOKENS`), each screen's admin password (today `panel_devices.yaml`, used for
  screenshots and OTA).
- Per-device secrets are generated by the app at adoption later (phase 3) and stored here; the firmware keeps
  compiling in none.

### 2.6 MQTT

- Broker stays on VM 122 (`mqtt.lan:1883`). The app gets **its own broker user** (`homespeak`, password asb
  `home-mqtt-homespeak`), per the house rule that no client reuses another's login.
- ACL: `cmnd|tele|stat/<screen>/#` for each custom screen it drives, `homeassistant/#` for discovery,
  `homespeak/#` for its own status. The add-on's `nspanel` user keeps its ACL; tighten it to NSPanel topics once
  the custom screens have moved.
- Topics to the screens **don't change** (`cmnd/<screen>/CustomSend`, `tele/<screen>/RESULT`), so a screen doesn't
  know which backend drives it. Protocol 2.0 (phase 5) adds `screens/<id>/...`.
- Add-on later: broker details from the Supervisor's MQTT service if present, else from config.
- MQTT over TLS: later, with the broker (home-mqtt-auth plan says TLS is a separate step).

### 2.7 TLS and ports

| Port | What | Notes |
|---|---|---|
| 8765 | voice ws://, http:// (sounds, healthz) | Until `VOICE_PLAIN=false` |
| 8766 | voice wss://, https:// | The existing self-signed certificate and key move with the data, so **the pin stays** (`577fea77...`) and no client re-pins |
| 8780 | web UI (http) | Behind the reverse proxy for HTTPS, or direct on the LAN with the app's login |

- Clients don't check names, only the pin, so the certificate can move hosts. Still, give devices a DNS name now
  (`voice.lan` → 10.0.1.175): moving to the HA host later becomes a DNS change instead of a visit to every
  device's settings page.

### 2.8 Web UI and auth

- One UI: Devices, Screens (page editor and preview), Voice agents, Voice (recent turns, evals, timers), Settings
  (connections, secrets, backups).
- Standalone: the app's own login (session cookie, password in secrets), the same rule as today's editor: no
  password, no UI. Optional: publish it through Nginx Proxy Manager for a real certificate.
- Add-on: HA ingress. Core trusts only the Supervisor's ingress address and uses `X-Ingress-Path` as the base.

### 2.9 The add-on later: packaging checklist

Build these in from day one, and the add-on is packaging:

1. Every URL in the UI is relative; the base path comes from `X-Ingress-Path` (empty standalone).
2. Paths from env: `HOMESPEAK_CONFIG=/config`, `HOMESPEAK_DATA=/data` (add-on maps `addon_config` and `/data`).
3. One HA resolver and one MQTT resolver ([2.3](#23-home-assistant-connection), [2.6](#26-mqtt)).
4. Settings from env standalone, from `/data/options.json` as an add-on, through one loader.
5. Device ports fixed and declared (`ports:` in the add-on's `config.yaml`); no host networking, no mDNS needed.
6. Logs to stdout; healthcheck on `/healthz`.
7. Image multi-arch (amd64, aarch64) built by CI to GHCR. The add-on's `config.yaml` points `image:` at it.
8. Everything needed to restore is in `/config` and `/data`.
9. Auth has two modes (login, ingress) behind one interface.

## 3. Repo and licence

### 3.1 New repo, MIT

| Option | Verdict |
|---|---|
| Grow the fork `rgregg/nspanel-lovelace-ui` | No: GPL, NSPanel-named, and the vehicle for upstream PRs. |
| Grow `rgregg/nightstand-voice` | Close, but the name is voice-only and its docs and history carry house details. |
| **New repo `rgregg/homespeak`, MIT** (recommended) | Seeded from nightstand-voice (Ryan's code, MIT-compatible) and Ryan's own new files from the fork after the check below. |

- **Voice code:** Ryan wrote it; it can be MIT. The parts from desk-robot are MIT, so keep `NOTICE`. Bring the
  history over after a scrub (secrets scan; IPs, names and house details out of docs and evals into config or
  home-docs), or start fresh with a pointer to the archived repo. Archive `nightstand-voice` after cutover.
- **Firmware** stays in `rgregg/nightstand-screen` (MIT, PlatformIO). The app takes its WASM build as a versioned
  artifact (same tag as the firmware), as the editor does now.
- **Clients** (laptop client, macOS app) move into `clients/` of the new repo.
- **Visibility (U3):** private to start; public before the add-on phase (Supervisor and users need to reach the
  image). With house data in config, there is nothing private in the code.

### 3.2 What the app takes from the fork

Fork `main` at `0515d3a4`; merge base with upstream `9f272cb5`. All 62 commits since are Ryan's. Three groups:

**A. Ryan's own new files: take, after a line-by-line check** (no copied upstream passages; then add an MIT
header). Most import upstream modules, so they need new adapters, not copying of those modules.

| File (under `mqtt-manager/`) | What | Upstream code it leans on | Plan |
|---|---|---|---|
| `device.py` (115) | Custom device type, announcement parsing, capabilities | none | **Take** |
| `doorbell.py` (391) | cardDoorbell takes over a screen, JPEG frames over MQTT | `libs.home_assistant`, `libs.panel_cmd`, `panel_cards` | **Take**, rewire to the new engine's HA client and sender |
| `data_cards.py` (473) | cardData: data pages | `home_assistant`, `panel_cmd`, `panel_cards`, `icon_mapping` (7 uses) | **Take**, rewire; icons from MDI's own metadata (Apache-2.0) instead of upstream's 6.9k-line `icon_mapping.py` |
| `libs/ha_history.py` (157) | History cache for data pages | `libs.home_assistant` | **Take**, rewire |
| `libs/panel_format.py` (21) | Date/time formatting (Babel) | none | **Take** |
| `preview_server.py` (156) | Token-guarded localhost preview endpoint | none, but it serves the upstream-based renderer | **Rewrite** around the WASM preview; reuse its auth pattern |
| `preview.py` (274) | Offline renderer for NSPanel-style preview | `ha_cards` (`Screensaver`, `card_factory`), `icon_mapping` | **Leave** (NSPanel preview, built on upstream renderers) |
| `buttons.py` (120) | NSPanel physical buttons | Tasmota rules | **Leave** (NSPanel only) |
| `frontend/editor-model.js`, `data-editor.js`, `card-gallery.js`, `card-info.js`, `entity-picker.js`, `icon-picker.js` (~800 lines) | Editor model, cardData editor, gallery, pickers | Globals of upstream `editor.js` | **Take**, as modules of the new UI |
| `frontend/screen-preview.js`, `frontend/nightstand/*` | Exact preview: the firmware's LVGL UI as WASM | none (WASM is MIT, from nightstand-screen) | **Take** |
| `frontend/preview.js`, `frontend/layouts/*.json` | NSPanel preview; layouts generated from upstream's `.HMI` by `scripts/gen_preview_layout.py` | Derived from GPL HMI files | **Leave** (NSPanel only; GPL-derived data) |
| `tests/test_device_type.py`, `test_doorbell.py`, `test_data_card.py`, `test_device_access.py`, `test_editor_model.cjs`, `test_entity_subscription.py` ... | Ryan's tests | Upstream fixtures and modules | **Take as behaviour references**, port to the new engine |
| `docs/superpowers/specs/*`, `plans/*` (device type, editor redesign, preview tab, upstreaming) | Ryan's design docs | none | **Take**: they are clean specs for the rewrite |

**B. Ryan's changes inside upstream files: rewrite, don't copy.** His lines are his, but they are woven into GPL
files and call GPL code; lifting them cleanly isn't practical. Rewrite from Ryan's own specs and tests.

| Upstream file | Ryan's change | In the new app |
|---|---|---|
| `frontend/editor.js` (+1027/-89; base by Johannes Braun, 4.8.4) | Filmstrip, page menu, undo, notices, entity rows | New editor shell; the pieces in group A plug into it |
| `web.py` (+189) | `panel_devices.yaml`, "compare with live screen", screenshot proxy | Core API: device credentials from secrets, screenshot fetch. The `panel_devices.yaml` *format* is Ryan's design and the importer reads it |
| `panel.py` (+163) | Announcement handling, capability gating, skip TFT for custom | Screen engine (spec: `2026-12-13-device-type-design.md`) |
| `libs/home_assistant.py` (+185), `mqtt.py`, `main.py`, `config_manager.py`, `firmware.py` | Entity subscription filter, stat topics, config validation, no TFT offers for custom | Fresh async HA and MQTT clients; config store with `.history` |
| `frontend/style.css` (+344), `index.html` | Editor look | New UI styles, same design language |

**C. Untouched upstream: don't take.** `ha_cards.py`, `panel_cards.py`, `libs/panel_cmd.py`, `libs/icon_mapping.py`,
`libs/translations/`, `ha_colors.py`, `ha_icons.py`, the HMI files, the Tasmota Berry driver, add-on packaging.

**How the screen engine is written without upstream code.** The custom screens' protocol 1.0 is already
implemented, from the device side, by Ryan's MIT firmware (`nightstand-screen/src/core`: `pageType`, `entityUpd`,
`time`, `date`, `dimmode`, `timeout`, `notify`, `weatherUpdate`, `color`; cardEntities, cardGrid, cardThermo,
cardData, cardDoorbell). The engine's spec comes from three clean sources:

1. The firmware's parser and page models (Ryan's, MIT).
2. **Recorded MQTT traffic** between the add-on and each custom screen (what the backend sends for each page and
   entity state, what the screen sends on taps). Observed behaviour, not code.
3. Ryan's design docs and tests (group A).

Rules for the agents doing it: the implementing worker's workspace holds only the new repo, the firmware repo and
the spec; no checkout of the fork or upstream; its brief says not to fetch them; review checks for that. This is the
same discipline as the clean-room process in [section 6](#clean-room-process-for-an-nspanel-driver), lighter,
because the spec sources are Ryan's own. Wire formats and topic names are an interface, not expression; the firmware
already relies on that.

Size of the check itself (group A, line by line, plus MIT headers): about a day.

### 3.3 Upstreaming NSPanel fixes

- Unchanged in spirit: PRs #1502 and #1503 stay open; NSPanel fixes keep going to joBr99 from fork branches cut
  from `upstream/main`.
- Ryan owns his contributions. He can give them to upstream under GPL and also use his own code under MIT in the
  new app. What he can't do is carry **upstream's** lines across.
- Direction of flow: **app → fork only as re-expressed patches**, never fork → app. An agent that worked on an
  upstream patch doesn't then write the same area of the app in the same session.
- The fork's `main` stops getting custom-screen features once phase 2 starts. It keeps building the add-on for
  the kitchen panel, takes upstream merges and NSPanel fixes, and nothing else.

## 4. Migration with no downtime

Live today: add-on `dea250f0_nspanel-lovelace-ui` 4.8.13-rg.N on HA (10.0.2.206) drives `kitchen_panel`
(NSPanel, stays), `nightstand_dev` (bedroom), `voice_dev` (spare), `homelab_display` (lab wall). Voice server:
Komodo stack `nightstand-voice` on VM 122 (10.0.1.175), ws 8765 / wss 8766, clients `voice-ryan` (laptop client on
the Surface), `voice-mac`, and the `voice_dev` screen's overlay link, with `voice-ryan=rocky`.

Rules: one thing at a time; the spare first, the bedroom last and in the daytime; every step reversible in minutes;
old services stopped, not deleted, for two weeks.

### 4.1 Voice: one swap on the same host

1. **Dry run.** New stack `homespeak` on VM 122 with the voice engine on spare ports 8775/8776, a **copy** of
   `/data/tls` (same pin), and only the `voice-mac` token. Point the Mac app at `wss://10.0.1.175:8776`. Run the
   evals and a few spoken turns. Nothing else changes.
2. **Prepare.** Import `voice.yaml`, `entities.yaml`, agents and `DEVICE_TOKENS` hashes; set secrets from the same
   asb entries (env vars in the stack, as today). Check `/healthz` matches the old one (entities, agent per device,
   pin).
3. **Swap (daytime, no timer or alarm running, about a minute).** Stop `nightstand-voice`; copy its `voice-data`
   volume (`tls/`, timers, alarms, reminders, turn log) into the app's `/data`; move the app's voice engine to
   8765/8766; start. Clients reconnect on their own: same IP, ports, pin and tokens. No device settings change.
4. **Check:** every client in `/healthz`, `voice_dev`'s overlay shows a turn, a 1-minute timer rings on voice-ryan.
5. **Rollback:** stop the app's voice engine, start `nightstand-voice` (its volume is untouched). Only reminders
   made after the swap are lost; the app can export them first.

### 4.2 Custom screens: move the config, not the device

Nothing on a screen changes: same MQTT topics, same firmware, same MQTT login, same voice token. Only which backend
answers it changes.

| Piece | Today (add-on) | After the move (app) |
|---|---|---|
| Pages and settings | Entry in `panels.yaml` | `screens/<screen>.yaml`, made by the importer from that entry |
| Identity | Panel name, MQTT topic, announcement | `devices.yaml`; topic unchanged |
| Admin password (screenshots, compare, OTA) | `panel_devices.yaml` | Secrets store (UI, write-only) |
| MQTT | Add-on's `nspanel` login | App's `homespeak` login, ACL for that screen's topics |
| OTA | `scripts/ota_upload.py` by hand, admin password | Same script until phase 3; then the app (update entity, staged, rollback) |
| Voice pairing | `VOICE_SCREEN=voice_dev` | `devices.yaml` pairs `voice-ryan` with `voice_dev` |
| Doorbell page | Add-on | App (from Ryan's `doorbell.py`) |

Per screen:

1. Import its entry into the app, **disabled**. Compare the app's preview with the live screen.
2. In one step: remove the entry from the add-on's `panels.yaml` (the add-on reloads on file change) and enable
   it in the app. The app sends the screen its pages; if the screen doesn't re-announce, restart it from the app
   (its web restart with the admin password). Verify this on `voice_dev` first.
3. Soak: a day for `voice_dev`, two for the lab wall, a weekend for the bedroom.
4. **Rollback:** disable in the app, put the entry back in `panels.yaml` (kept in the add-on's backups and in
   `.history`).

Two backends never drive one screen: the importer refuses to enable a screen whose topic the add-on still has in
its config (the app can read the add-on's `panels.yaml` read-only, or Ryan ticks a box).

### 4.3 Order

| Step | `voice_dev` (spare) | `homelab_display` (lab wall) | `nightstand_dev` (bedroom) | `kitchen_panel` (NSPanel) |
|---|---|---|---|---|
| Phase 1: voice swap | its voice overlay link moves with the swap | n/a | n/a | n/a |
| Phase 2: screens | first, then a day | second, then two days | last, daytime, then a weekend | stays on the add-on |
| Phase 3: OTA from the app | first | second | last | n/a (TFT flow unchanged) |
| Phase 5: protocol 2.0 | first | second | last; keep 1.0 firmware to roll back | stays 1.0 on the add-on |

## 5. Roadmap

| Phase | What | Size |
|---|---|---|
| **0. Decide and set up** | U1 to U10; create the repo; MQTT user `homespeak` and HA user `homespeak-screens` (asb entries); the group-A check of fork files; record MQTT traffic of each custom screen for a day | 1 to 2 days |
| **1. Voice moves in** (smallest useful step) | Repo seeded from nightstand-voice; core process with login, Devices (read-only), **Voice agents page** (edit persona, pick voice and model, device → agent, saved with history, hot reload: no redeploy); secrets store with env override; image and Komodo stack; dry run, then the swap ([4.1](#41-voice-one-swap-on-the-same-host)); PBS backup verified | 1 to 1.5 weeks |
| **2. Custom screens move in** | Spec from the firmware, recordings and Ryan's docs; async screen engine (protocol 1.0, the page types the three screens use, announcement and capabilities, doorbell, data pages, screenshots); importer for `panels.yaml` and `panel_devices.yaml`; editor shell with Ryan's modules and the WASM preview; move the three screens ([4.2](#42-custom-screens-move-the-config-not-the-device)) | 3 to 4 weeks |
| **3. Fleet in Home Assistant** | MQTT discovery for every device (online, firmware, page, brightness, screen on/off, wake, screenshot image, voice state, agent select); OTA with update entities, hash check and staged rollout; health; adoption with per-device logins | 2 to 3 weeks |
| **4. Add-on** | `config.yaml`, ingress, Supervisor token and MQTT service, ports, options; try on HA with a copy of the config driving `voice_dev` only; then move the stack (voice DNS name to the HA host). Criteria: U10 | about 1 week, plus a soak |
| **5. Protocol 2.0 and the device model** | The screen-platform plan's phase 3, in this repo: JSON 2.0, screen classes, layouts per class; firmware lays out its own grid | 4 to 6 weeks |
| **Later** | NSPanels back in ([section 6](#6-later-bringing-nspanels-in)); thin HA integration if needed; browser-kiosk screen from the WASM build | see section 6 |

No Tessera trial (Ryan, 2026-12-14): the custom screens stay on our own nightstand-screen firmware, so phase 5
builds on it.

## 6. Later: bringing NSPanels in

When the custom side has run on the app for a while. Options:

| Option | What | Size | Licence |
|---|---|---|---|
| **(a) Show and link** (recommended first) | The app lists the kitchen panel as a device managed by the add-on: online and page from MQTT (read-only on `tele/kitchen_panel/#`) or from the add-on's own MQTT discovery; a link to the add-on's editor | 2 to 3 days | Nothing GPL in the app |
| (b) **Clean-room NSPanel driver** in the app | The app drives the NSPanel itself, talking over MQTT to upstream's TFT and Tasmota Berry driver, which stay on the panel as separate programs. The add-on is retired | 4 to 6 weeks including spec | MIT app; TFT and Berry stay GPL, flashed from upstream's releases, never shipped by us |
| (c) Change the kitchen panel's firmware | NSPanel Easy (ESPHome + its own TFT, MIT) and drive it through HA, or a custom Nextion HMI of our own | NSPanel Easy: a weekend plus re-making pages; own HMI: large (Nextion Editor, proprietary tool) | MIT |

On the panel side, whatever we pick: **keep flashing upstream's `.tft` and Berry driver as they are**, as separate
programs the app talks to over MQTT. Making our own HMI or driver isn't worth it for one panel. If (b) happens,
TFT updates point at upstream's published release files; we don't host or modify them.

### Clean-room process for an NSPanel driver

Only for option (b), where the behaviour to match lives in upstream GPL code (`ha_cards.py`, `panel_cards.py`,
popups, colours, icons).

- **Spec writer** (one agent, its own workspace with an upstream checkout): reads upstream code and docs, observes
  the running add-on and the panel, and writes a behaviour and protocol spec: message tables (fields, order,
  meaning, when sent), per-card behaviour in prose, per-entity-type rules, timing, and test vectors as recorded
  traffic (config + HA states in, messages out). **No code, no pseudo-code shaped like upstream's functions, no
  upstream comments or doc text**, no identifiers beyond what is on the wire.
- **Spec review** (Ryan, plus a reviewing agent with both sides): a similarity scan of the spec against upstream
  source and docs (n-gram overlap; flag anything over a few words), and a read for copied structure.
- **Implementer** (a different agent, a workspace with only the new repo and the spec): never has the fork or
  upstream checked out; its brief forbids fetching them; its tool log is kept as a record. Questions go to the spec
  writer and come back as spec text.
- **Tests**: conformance tests from the vectors. The spec side may run them against the real add-on (black-box)
  to check the vectors are right.
- **After**: a similarity scan of the finished driver against upstream (e.g. `copydetect` or JPlag), different
  architecture by design (async, new module layout, new names).
- **Honest limit:** the models doing this were very likely trained on public GitHub, joBr99's repo included. Two
  agents with separate workspaces aren't the human separation a classic clean room relies on. The scans, the
  review and the different design reduce the risk; they don't remove it. For a fleet of our own, that's a
  reasonable risk; for a product, ask a lawyer. Also unsettled: who owns code an AI wrote. Not legal advice.

Size: spec 1 to 1.5 weeks (cards used by the kitchen panel only: entities, grid, popups for lights and covers,
screensaver, buttons), implementation 3 to 4 weeks.

## 7. Name

Checked 2026-12-14: GitHub repository search (names), PyPI (`pypi.org/pypi/<name>/json`), HA core integrations
(all `homeassistant/components` names), the HACS default lists (integrations, plugins, AppDaemon), the
`hassio-addons` org, and a web search for products. Not a trademark search (USPTO TESS would be the next step for
the winner).

| Name | Why | Clashes found |
|---|---|---|
| Roomtone (was the recommendation) | The sound of a room when nobody speaks: the always-on screens are the room's tone, voice is what speaks over it. Short, easy to say, not tied to a device | PyPI free; ~80 small GitHub repos (largest 6 stars), none HA; nothing in HA core, HACS or add-ons; no product found |
| Panelvox | Panels + voice, says what it does | Nothing on GitHub or PyPI. But tied to "panels", and "-vox" is crowded in speech products (LumenVox) |
| Wallspeak | Screens on walls that talk | PyPI free, 3 tiny repos. Fits the lab wall, less the nightstand |
| Roomkeeper | Keeps each room's screen and voice | PyPI free, 15 tiny repos. A "RoomKeeper" iPad meeting-room booking app exists: same kind of product, some risk |
| Homeroom | A room per screen; friendly | PyPI free; ~340 repos (school word), a few tiny HA ones; hard to search for |
| Hallkeeper | The keeper of the house's halls | PyPI free, 1 repo. Sounds like a game character |
| **Homespeak** (chosen by Ryan) | Says what it is: the home speaks, on its screens and through its voice agents | PyPI free; nothing in HA core, HACS or add-ons. `randomaccess3/homespeak` (11 stars) is a small Google Home script, inactive since 2018: **low risk** |

Rejected: **Hearth** (`knowald/ha-hearth`, an HA integration and add-on), **Alcove** (Alcove's video carephone, a
home screen-and-voice product), **Mantel** (several HA projects), **Nightjar** (PyPI taken, a 360-star repo),
**RoomVox** (a Nextcloud app), **Sconce**, **Lintel**, **Fenestra**, **Bellhop** (PyPI taken). Still avoid
Tessera lookalikes and "Lovelace".

With Homespeak: repo `rgregg/homespeak`, image `ghcr.io/rgregg/homespeak`, package `homespeak`, add-on slug
`homespeak`, MQTT user and client prefix `homespeak`, Komodo stack `homespeak`. A USPTO search on the name is still
worth doing before the repo goes public.

## 8. Open questions for Ryan

1. **Name.** *Decided: Homespeak* (Ryan, 2026-12-14).
2. **How screens move (U2).**
   (a) The app speaks the screens' current protocol, so a screen moves with no firmware change.
   (b) New JSON protocol first, so each screen gets new firmware when it moves.
   *Recommend (a):* moving and rolling back is just config; (b) comes in phase 5 on its own.
3. **Public or private repo (U3).** (a) Private now, public before the add-on. (b) Public from day one. (c) Always
   private (the add-on then needs a private image login on HA). *Recommend (a).*
4. **One container or several (U4).** (a) One container, three processes inside. (b) Three containers in one
   stack. *Recommend (a):* it is exactly what the add-on will be.
5. **Where prompts live (U5).** (a) Base prompt in code, personas and voices in the app's config, edited in the
   UI with history. (b) Everything in the repo, changed by commits with evals. (c) Everything in the UI.
   *Recommend (a):* the base describes the code's tools, so it versions with the code; personas are taste and
   change often. The UI offers "run evals" on save.
6. **UI login when standalone (U6).** (a) The app's own password. (b) Only behind the reverse proxy with
   Authentik. (c) Both. *Recommend (a), with (b) optional* for a real certificate.
7. **Voice cutover (U7).** (a) Swap on the same host and ports, one minute in the daytime. (b) New ports and move
   each client by hand. *Recommend (a):* no device changes; per-device state (timers, reminders) moves at once.
8. **HA accounts (U8).** (a) Separate HA users for screens and voice. (b) One. *Recommend (a).*
9. **NSPanels later (U9).** (a) Show and link to the add-on. (b) Clean-room driver. (c) Change the kitchen panel's
   firmware. *Recommend (a) first;* (b) only if you want the add-on gone.
10. **When it becomes an add-on (U10).** (a) After 4 weeks with all three screens and voice on the app and no
    rollback, with the config format at v1. (b) As soon as phase 2 ends. (c) Never; stay standalone.
    *Recommend (a).*
11. **nightstand-voice's history.** (a) Bring it over after a scrub. (b) Start fresh, archive the old repo.
    *Recommend (a)* if the scrub is clean in a day; else (b).
12. **Voice DNS name.** Give the voice server a name (`voice.lan`) on the screens and clients now, so the later
    move to the HA host is a DNS change. *Recommend yes,* done device by device during phase 2 visits.

## Sources

- This repo: fork `main` `0515d3a4`, merge base `9f272cb5`; `nspanel-lovelace-ui/config.yaml`, `rootfs/` (s6
  services, `mqtt-manager/`), `docs/standalone-runtime.md`, `docs/superpowers/specs/2026-12-13-device-type-design.md`,
  `docs/superpowers/plans/2026-12-09-upstreaming-plan.md`; branch `rgregg/screen-platform-plan`.
- `rgregg/nightstand-voice` at `04b53e1`: README, `voice.yaml`, `deploy/compose.yaml`, `deploy/Dockerfile`,
  `docs/deploy.md`, `docs/protocol.md`, `src/nightstand_voice/agents.py`, `NOTICE`, `pyproject.toml`.
- `rgregg/nightstand-screen` at `613cdaf`: README, `src/core`, `LICENSE` (MIT).
- home-docs: `home-lab/services.md` (VM 122), `home-lab/home-assistant.md`, `home-lab/apps/nightstand-voice.md`,
  `projects/home-mqtt-auth.md`.
- Name checks: GitHub search API, PyPI JSON API, `home-assistant/core` components tree, `hacs/default`,
  `hassio-addons` org, web search (2026-12-14).
