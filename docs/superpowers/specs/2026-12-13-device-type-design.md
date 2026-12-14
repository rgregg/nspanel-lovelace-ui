# Custom-firmware panels: `model: custom` and the device announcement

Date: 2026-12-13. Fork `main` at `45df67e0` (cardData, not deployed). Firmware: rgregg/nightstand-screen.

## Why

The ESP32 screens (Sunton 4.3" nightstands, Waveshare 7B, CrowPanel 7.0 lab wall) run their own firmware that
speaks the NSPanel protocol over MQTT. Until now they pose as an EU NSPanel (`event,startup,55,eu`, panel
`model: eu`, `updateMode: manual`). That worked while the add-on sent them only what a Nextion NSPanel understands.
It no longer does: `cardData` is for these screens only, and every NSPanel-only flow (TFT updates, Tasmota button
rules) is kept off them by a config convention rather than by the add-on knowing what the device is.

## Inventory

### What the add-on sends that a real NSPanel does not support

| Where | What | Today |
|---|---|---|
| `data_cards.py`, `ha_cards.py` `card_factory` | `pageType~cardData`, its `entityUpd` format, `sectionUpd~`, `trendUpd~` | Sent to any panel whose config has a `cardData`; the editor offers it on every model. A Nextion has no such page. |

Everything else the fork adds for the screens lives in the firmware, not the add-on: light-sensor brightness (the
add-on's `dimmode~` levels are a ceiling, the firmware applies a lux curve), the voice overlay (its own voice
server link), the "return home" behaviour (A1, sleep to default card, which is also for NSPanels), and popups
(the standard `popupLight`/`popupShutter`/`popupNotify` protocol, drawn in full).

### What the add-on does that only makes sense on a Nextion/Tasmota NSPanel

| Where | What | Effect on an ESP32 screen |
|---|---|---|
| `firmware.py` `FirmwareUpdater` | Compares the startup's TFT version/model with its target; `auto-notify` shows an Install prompt (`popupNotify`), `auto` flashes: `FlashNextion` on Tasmota, `nspanelui_api_call` command 255 on ESPHome. | Prompt drawn on the screen; a flash goes to a topic nobody reads. Kept off only by `updateMode: manual`. While a prompt or flash is pending the add-on stops sending pages. |
| `config_manager.py`, `firmware_settings` | `model` must be `eu`/`us-p`/`us-l`; `updateMode`, `displayFirmwareVersion`, `displayURL-*` validated. | The screens must claim to be `eu`. |
| `buttons.py`, `panel.setup_buttons`, `mqtt.py` | `buttons:` writes Tasmota `SetOption73` and `Rule3`, and subscribes `stat/<name>/RESULT`. | Commands go to `cmnd/<name>/SetOption73` etc., which the firmware ignores (it has no buttons). |
| `ha_cards.py` | `us-p` specifics (value length on cardEntities, screensaver icon slots). | None (`eu`). |
| `preview.py`, `frontend/preview.js` | Layout per model from the Nextion HMI. | Drawn as EU, which matches (the firmware scales the EU grid). |
| AppDaemon backend (`apps/`) | Berry driver version check, TFT updates. | Not used by the screens (add-on only). |

### What the firmware depends on that is NSPanel-only

- `event,startup,55,eu`: version 55 is the add-on's `DISPLAY_VERSION`, so `auto-notify` would not prompt; `eu` so the
  model matches. Hard-coded in `core/protocol.cpp`.
- `updateMode: manual` in each screen's config (belt and braces for the above).
- EU page sizes (4 entity rows, 6 grid tiles) and EU layout, scaled.
- `dimmode~`, `timeout~`, `color~` (RGB565), `sleepReached` exactly as the Nextion TFT uses them.
- The portal hint ("model eu, updateMode manual") and the HA discovery device model string.

## Design

Two parts, both generic, so they can go upstream as "panels running other firmware" without naming ours.

### 1. The device announces itself (firmware → add-on)

The startup event keeps its four fields and may carry more, as `key=value`:

```
event,startup,<display version>,<model>[,<key>=<value>]...
event,startup,55,eu,device=nightstand-screen,fw=v1.4-3-gabc1234,screen=800x480,caps=cardData+touch+lux
```

- Fields 2 and 3 stay the NSPanel protocol level the device speaks (55, EU layout). Add-ons that do not know the
  extra fields, upstream's included (and the AppDaemon backend), split on commas and read only those, so they
  behave exactly as today. No add-on version has to come first.
- `device=<id>`: this is not a Nextion/Tasmota NSPanel. Its presence is what matters; the id is for logs.
- `fw=<version>`: firmware version, for logs and support.
- `screen=<w>x<h>`: pixels.
- `caps=<a>+<b>...`: features. Defined: `cardData` (draws data pages), `touch`, `lux` (light sensor drives the
  backlight; `dimmode` levels are a ceiling), `voice`. Unknown keys and capabilities are ignored.
- Values never contain `,`; the firmware replaces any.

A real NSPanel (Tasmota Berry driver, ESPHome) sends no extra fields and is unaffected.

### 2. The panel's device type in the add-on config

`model` gets one new value, **`custom`**: "a device with its own firmware that speaks this protocol and announces
itself". Our screens use it. Decided by model:

| | `eu`, `us-p`, `us-l` (NSPanel) | `custom` |
|---|---|---|
| Page layout (`us-p` quirks, preview) | per model | landscape, as `eu` |
| TFT updates (`updateMode`, `displayURL-*`, `displayFirmwareVersion`) | yes, unless the device announced `device=` | never; the settings are ignored |
| `buttons:` (Tasmota rules) | yes | refused by validation, never sent |
| `cardData` | refused by validation; skipped at runtime with an error (a Nextion has no such page) | yes |

At startup the add-on parses the announcement into the panel's `device` and logs it once per change:
`Panel 'lab_wall': nightstand-screen v1.4 800x480 (cardData, touch, lux)`.

- `device=` announced on an NSPanel model (a screen whose config still says `eu`): the TFT flow is skipped whatever
  `updateMode` says, and its startups no longer resend Tasmota button rules (the add-on still sends them once when
  it starts, before the device has spoken, if the panel has `buttons:`). Everything else as for `eu`, so it keeps
  working until its config changes.
- `custom` with no announcement (old screen firmware, or a misconfigured NSPanel): warning in the log, then runs
  as `custom`.
- `custom` with a `cardData` card but a device whose `caps` lack `cardData`: warning in the log.

Why not `model: nightstand-screen`? A model named after one private firmware would not be taken upstream, and the
add-on has nothing it would do differently for it beyond what `custom` plus the announcement gives. The device id
is still visible in the log.

### Editor

- Panel model: `eu`, `us-p`, `us-l`, `custom` (labelled "custom (own firmware)").
- With `custom`: no "TFT firmware updates" field and no Buttons section; the card gallery offers Data. With an
  NSPanel model the gallery leaves Data out.
- Preview: `custom` draws with the EU layout, without the "unknown model" note.

## Compatibility and order

- Real NSPanel (`eu`, Tasmota): no change. Its startup has no extra fields; its config has no `cardData`.
- Screen on new firmware, old add-on: the old add-on reads `55,eu` and behaves as today.
- Screen on old firmware, new add-on, config `eu`: as today (`updateMode: manual` still keeps the TFT flow off).
- Screen on new firmware, new add-on, config `eu`: works; TFT flow off by the announcement; no `cardData`.
- Screen on any firmware, new add-on, config `custom`: works; `cardData` allowed.

So the deploy order is free; the only rule is that a `cardData` panel needs the new add-on and `model: custom`.

## Upstreaming

Fits after the PRs in `docs/superpowers/plans/2026-12-09-upstreaming-plan.md` as its own small PR: the
announcement parser, `model: custom`, the gating table and docs. `cardData` itself would follow later, if at
all, as the first capability-gated feature. joBr99 suggested an ESP32 emulator in #1216, so a "panels running
other firmware" hook is plausibly welcome; ask in the feature-request issue.

## Rollout (status 2026-12-13: built and tested, nothing deployed)

Commits: fork: this commit (branch `rgregg/device-type`, on top of `main` 45df67e0); nightstand-screen `f98b6b6`
(branch `rgregg/device-type`, a fast-forward of `origin/main` a02951e). Neither is pushed.

Tests: fork `python -m unittest discover -s tests` 212 OK with the add-on's requirements installed (187 OK, 5
skipped without them), `tests/test_editor_model.cjs` OK, `tests/test_editor_browser.cjs` OK. Firmware `pio test -e
native-tests -e native-tests-7b` 316 OK; `pio run` for nightstand, nightstand-7b and crowpanel-7 all succeed
(crowpanel-7 flash 92.6%).

What each panel in the live `panels.yaml` needs (read 2026-12-13):

| Panel | Today | Change |
|---|---|---|
| `kitchen_panel` (the real NSPanel, Tasmota) | `model: us-p`, `updateMode: manual` | None. |
| `nightstand_dev` | `model: eu`, `updateMode: manual` | `model: custom`; drop `updateMode` (ignored). |
| `voice_dev` | `model: eu`, `updateMode: manual` | `model: custom`; drop `updateMode`. |
| `homelab_display` | `model: eu`, `updateMode: manual`, no `cardData` yet | `model: custom`; drop `updateMode`; then add its `cardData` cards. |

Deploy order (each step works on its own; see Compatibility):

1. Push both repos' commits to `main`.
2. Add-on: bump `config.yaml` to the next `-rg.N` and update it in HA. All panels keep working with their current
   config; the log shows each ESP32 screen's announcement once its firmware is updated.
3. Firmware: OTA each screen (any order). The add-on log should show `Panel '<name>': nightstand-screen <fw>
   <w>x<h> (...)`.
4. Config: in the editor, set the three screens to `custom`. Then add the lab wall's `cardData` pages.
