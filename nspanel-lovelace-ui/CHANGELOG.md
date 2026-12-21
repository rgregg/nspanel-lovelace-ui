## 4.8.13-rg.17

- Homespeak's rings and alerts on a panel (opt-in): with a top-level `homespeak:` block (its `url` and an API token of scope `events+timers`) and `homespeak:` on a panel, the panel shows a timer or alarm ringing anywhere in the house (+1 min and Stop, or Snooze and Stop), an urgent alert until Got it, and a normal alert for its first minute, as the notification pop-up. The buttons call Homespeak; the pop-up goes when the ring stops or the alert is acknowledged anywhere, and the panel goes back to its page. The doorbell page is above a ring or a normal alert. Needs Homespeak with `/api/timers` (TaskTask/homespeak#114). See DOCS.md, "Homespeak's rings and alerts".

## 4.8.13-rg.16

- Config API moves to port 8091: 8097 is already taken on some Home Assistant hosts, and rg.15 could not start there ("port 8097 is already in use").

## 4.8.13-rg.15

- Config API for agents: a token-protected HTTP API on its own port (8091) to read the configuration, read and change one panel's settings or one card, add or remove cards, and validate a change as a dry run, through the editor's own validation and save. Every save backs `panels.yaml` up to `/config/backups/panels-<time>.yaml` first, returns a diff and is logged with who made it; secrets are never returned; no CORS. Also a test ring, panel status and a live screenshot. Off until the `config_api_token` option (or `/config/config_api_token`, which may hold `sha256:<digest>`) is set. Client: `scripts/panelctl.py`. See README, "Config API for agents".

## 4.8.13-rg.14

- Doorbell page, per screen: `popup` on the `cardDoorbell` card: `always` (default), `never`, or `quietHours` with `quietStart`/`quietEnd` (`"22:00"` to `"07:00"`, the panel's time zone, may run past midnight). In quiet hours a ring leaves that screen exactly as it is: no page, no wake, no brightness change. In the editor: **Pop up**, **Quiet hours start** and **end** on the page.
- `cardDoorbell` may now be on any panel model: a screen kept on an NSPanel model (`eu`) but running nightstand-screen firmware gets the page when its device announces `doorbell`. A Nextion still never does.

## 4.8.13-rg.13

- Doorbell page on a slow link: frames now aim at 30 KiB (they were up to 58 KiB), a frame the screen hasn't acked within 3 s makes the next ones smaller (down to 12 KiB), and acks let them grow back. Before, a screen on weak Wi-Fi got a new ~56 KiB frame every second whether or not it had drawn the last, and drew none. Needs nightstand-screen dfb75d8 or later on the screen, which keeps a slow frame from tripping its task watchdog.

## 4.8.13-rg.12

- Doorbell page (`cardDoorbell`, custom-firmware panels): when a doorbell rings (an `event.*` or `binary_sensor.*` entity), the panel shows the doorbell camera full screen with a small caption, then goes back to where it was after 30 s (`timeout`) or a tap. It is never part of the page carousel. The add-on fetches the camera from Home Assistant (MJPEG stream, or snapshots when the stream is missing or slow), scales each frame to the screen and sends it as a small JPEG over MQTT, one frame at a time as the screen acks them, and stops the moment the page closes. Only screens that announce the `doorbell` capability (nightstand-screen firmware from 2026-12-14) get it. In the editor: the page type with its doorbell, camera and timeout, and **Ring now (test)** to try it on the running screen. Adds Pillow to the add-on image.
- The editor's preview of custom-firmware panels now comes from nightstand-screen with the doorbell page.

## 4.8.13-rg.11

- Web editor, step 5 of 5: `cardData` pages are edited visually. The layout is a row of pictures with numbered places, and the sections are cards numbered to match, so you can see where each one lands. Section items are rows with their live value, coloured by level; open a row to set its entity, name, icon, value, unit, line under it, decimals, sparkline and thresholds (warning, serious, critical, bad when low). Problems sections list their rules ("light.x is on", severity, active now) with entity, state or template, severity, text and footer lines. Sections can be added (up to four), moved, retyped and removed with Undo. Every option keeps its `panels.yaml` name, and each section and item still has its Advanced JSON box.

## 4.8.13-rg.10

- Web editor, step 4 of 5: pages a screen can't draw are marked instead of previewed. The preview shows a notice rather than another page, the filmstrip tile gets a warning sign, and the editor says what the screen shows instead and offers a fix (**Use "screensaver"**, or **Change page type**). Nothing in the editor lists page types: for `model: custom` panels it asks the firmware's own UI code (a page it never builds leaves the previous page on screen, or it shows its "not supported" notice), and data pages need the `cardData` capability the device announces. Today this catches `screensaver2`/`screensaver3` and Media pages on nightstand-screen.
- **When idle** is now three choices: **Screensaver**, **Home page, dimmed** and **Always on**, then after how long, the home page and the screensaver style (styles the screen can't draw are listed but disabled). They map onto the same `panels.yaml` options as before: `screensaver.disable` and `sleepTimeout` (0 is Always on). Leaving Always on restores the earlier idle time.

## 4.8.13-rg.9

- Web editor, step 3 of 5: a page's entities are Home Assistant style rows: an icon badge, the name, the entity id and its current state. An entity Home Assistant doesn't know shows an error on its row. Click a row to edit it in place (entity, display name, icon, colour, every option as JSON, move up or down, remove with Undo). Rows that open another page say which page.
- **Add entity** opens a search right in the list; the list says how many of the page's places are used ("5 of 6 places") and warns when entities won't fit.
- Screen settings show what the device reported (model, firmware, screen size, board, what it can draw, when it was last heard) and have **Edit screen as YAML**. The entity list from Home Assistant now includes each entity's state, unit and icon.
- Fixed: on some loads the editor started before the preview code and showed no thumbnails.

## 4.8.13-rg.8

- Web editor, step 2 of 5: a filmstrip of the screen's pages replaces the row of page buttons. Each page is shown as a real thumbnail: the preview's own drawing, and for `model: custom` panels the firmware's own drawing. When idle (the screensaver) comes first and pages opened only by a link come last. Drag a page to reorder it, or into or out of the "Opened by a link" group. Once you scroll, the strip folds into one row of chips.
- Page header: click the title to rename it; the type chip changes the type; the ⋮ menu has Rename, Change page type, Duplicate, Move earlier/later, Only open by a link, Edit as YAML (every option of the page) and Delete.
- Undo and redo for every edit (Ctrl+Z, Ctrl+Shift+Z); deleting a page offers Undo. Filmstrip keys: ←/→ select, Alt+←/→ move, Ctrl+D duplicate, Delete, F2 rename, Enter goes to the page's settings. The ⋮ menu lists every shortcut.

## 4.8.13-rg.7

- Web editor, new look (step 1 of 5): styled like Home Assistant (Roboto, bundled with the add-on, and Home Assistant's colours, light and dark). Screens are tabs in the toolbar, with a dot on a screen not heard from since the add-on started (new `/api/status`) and on a screen with unsaved edits. The editor opens on the first page of the first screen, and on the first page of a screen you switch to.
- Save states: the toolbar says "All changes applied" or "Unsaved changes", and a floating **Save and apply** button appears only when something changed (Ctrl+S also saves). Undoing an edit by hand clears it again. Errors stay on screen; a YAML error selects its line.
- Saving without changes writes `panels.yaml` back exactly as it was loaded, comments and formatting included. Opening a page no longer adds an empty `screensaver:` section to the draft.
- Screen settings (name, model, time and language, physical buttons, connection, all options as JSON, remove) moved to a side sheet; Discard, Edit all as YAML, Import, Export and keyboard shortcuts moved to the ⋮ menu. A new screen gets its model when it is added. On narrow windows the preview opens as a bottom sheet.

## 4.8.13-rg.6

- Web editor preview: `cardData` cards showed nothing (the card only sends changes and throttles resends, so the preview's second pass got no commands, and a deferred resend then failed in the log). The preview now starts each card like a page switch.

## 4.8.13-rg.5

- Web editor preview of `model: custom` panels (nightstand-screen): drawn by the firmware's own UI code built for the browser (WebAssembly, `frontend/nightstand/`, pinned to the nightstand-screen commit in its `build-info.json`; `scripts/update_nightstand_preview.sh` refreshes it), at the panel's real size (800×480 or 1024×600) with its board's fonts, instead of the NSPanel EU layout. Works for unsaved edits. The board comes from the device's startup announce (new `board=` field), `panel_devices.yaml`, or a pick in the preview. A click on the drawing is a tap on the panel. NSPanel models are previewed as before.
- **Compare with live screen** for `model: custom` panels: the add-on fetches the device's `/screenshot` with its admin password from the new, optional `/config/panel_devices.yaml` (never sent to the browser) and shows it beside the preview.

## 4.8.13-rg.4

- Add `model: custom` for panels running their own firmware (such as nightstand-screen): no TFT update offers or Tasmota button rules, and `cardData` cards. Such a device announces itself (`device=`, `fw=`, `screen=`, `caps=` after the usual startup fields), the add-on logs it and never offers a TFT update to it, even on a panel still set to `eu`. NSPanels are unchanged.
- Add `cardData`, a read-only data page for panels with `model: custom` (the nightstand-screen ESP32 firmware): stat tiles with sparklines, status lists, trends, gauges and a problems list, in five layouts, with a problem badge in the header. Sparklines come from Home Assistant's recorder statistics (24 h by default). Only changed sections are sent again. NSPanel models cannot use it.

## 4.8.13-rg.3

- Web editor Preview tab: draw thermostat (`cardThermo`) cards on every panel model, including hidden ones reached by navigation, with one set point or a high/low pair; they used to show only "This card type is not drawn in the preview yet". The card-type gallery gets a real thermostat thumbnail, icons without a known name now draw the right glyph, and links to other cards (`navigate.*`) no longer make every preview wait 2 seconds for a Home Assistant state that never comes.

## 4.8.13-rg.2

- Web editor Preview tab: render every panel model (EU, US landscape, US portrait) from that model's own HMI layout, instead of only US portrait, and say when a card has more entities than the model's page can show.

## 4.8.13

- Skip Supervisor-only base-image banner and log-level initialization in standalone containers, preventing Supervisor DNS errors and the fatal empty log_level error.
- Use environment logging settings when Supervisor credentials are absent, while preserving normal add-on initialization.

## 4.8.12

- Render page content immediately after page switches, including startup, navigation, and returning to the screensaver, without waiting for a firmware request or Home Assistant state change.

## 4.8.11

- Add cover/shutter toggle actions and hidden-card `navItem1` icon/color customization.
- Add HMI ready notifications on `cardGrid` and `cardGrid2`.
- Update the container base image and multi-architecture build tooling.

- Add a `buttons` panel setting (and a **Physical buttons** section in the web editor) to choose what the panel's two buttons do: toggle their own relay, run Home Assistant services on a single, double, triple or hold press, or nothing. The add-on configures Tasmota (`SetOption73` and rule 3) to match.
- Make `screensaver: {disable: true}` return the panel to its `defaultCard` when the idle time (`sleepTimeout`) is reached, instead of only skipping the screensaver at startup. The web editor's Screensaver tab has the checkbox, the idle time and the default card.
- Fix the grid card's **Button size** having no effect: `font` set on a `cardGrid` card is now the default for all its buttons (an entity's own `font` still wins).
- Reorder entities in the web editor by dragging the grip on each row, or with the up and down buttons beside it.
- Add an icon chooser to the web editor: each entity row has an **Icon** button that opens a searchable list of the icons the panel can draw. Add a **Go to card** row type (the second plus button) that links to another card, including hidden ones, by creating the `navigate.<key>` entity and giving the target card a navigation key when it has none. The Unlock card's destination uses the same card list.
- Redesign the web editor's visual editor. Panels are chosen from a dropdown with **New panel** and **Import YAML** (the left rail is gone), panels can be renamed, and panel-wide settings sit under **Advanced panel settings**. Cards are tabs with one editor for the selected card, editable titles, and icon buttons for add, remove and reorder. Adding or changing a card type opens a gallery showing what each type looks like. Each card shows only the options its type uses, and entity fields are a searchable Home Assistant entity picker. Every option stays editable under **Advanced**.
- Show a live preview beside the card editor (replacing the separate Preview tab): `cardEntities`, `cardGrid` and the screensaver on the US portrait panel (`model: us-p`), for the draft configuration, using current Home Assistant states. Text and icons are exactly what the panel will be sent; layout follows the HMI project, while fonts and the on/off switch are approximations. Nothing is sent to the panel.
- Subscribe only to the entities used in `panels.yaml` (plus `sun.sun`, and entities looked up at runtime) instead of loading every Home Assistant state and every state change. On large installations the initial load no longer takes tens of seconds or stalls. Set `track_all_entities: true` to restore the previous behavior; it is also the automatic fallback if Home Assistant rejects the subscription.
- Restore AppDaemon `timeAdditionalTemplate` (text below the time) and `dateAdditionalTemplate` (text after the date). Both update when their template result changes.
- Support `sunrise`/`sunset` brightness schedule times, with optional offsets such as `"sunset + 1:00:00"`, from Home Assistant's `sun.sun`. One-digit hours such as `"7:00:00"` are accepted.
- Restore AppDaemon `service.<domain>.<action>` buttons with `data` and optional `status`. Only configured card items can call actions.
- Show the date in the panel's `timeZone`, like the time.
- Fix a panel startup crash when `sleepBrightness` is an entity ID and `screenBrightness` is a number.

## 4.8.10

- Show the light-detail color wheel for RGBWW lights, including WLED entities supporting both color temperature and RGBWW.
- Use Kelvin attributes and `color_temp_kelvin` for light temperature control and popup rendering, preserving cold-to-warm slider direction.
- Safely handle missing or invalid light temperature limits, with compatibility for legacy mired attributes.
- Update only the open detail popup and suppress identical payloads instead of redrawing the parent card and both light popups on every state update.

## 4.8.9

- Retry unavailable Supervisor MQTT discovery every 10 seconds instead of starting with empty settings.
- Validate MQTT host and port with actionable errors; keep the editor available while retrying. Explicit broker settings and ESPHome mode bypass discovery.

## 4.8.8

- Restore AppDaemon-compatible `state_template`: true hides an item without reserving a grid slot; false shows it.
- Refresh conditional items when templates referencing other entities change. Support bare Jinja and `ha:` templates.
- Remove outdated migration warnings for supported state filters.

## 4.8.7

- Suppress unchanged screensaver weather, theme, and status messages; force a full refresh on page entry, panel requests, and connection recovery.
- Keep sensor display precision during Home Assistant reconnects and ignore older registry responses that arrive late.

## 4.8.6

- Fix icon templates displaying an exclamation mark instead of text or embedded `<I>mdi:...</I>` icons, including screensaver status icons and empty results.

## 4.8.5

- Restore dynamic entity names, hidden-card `navItem2`, and numeric or templated `cardPower` animation speeds, including reverse flow.
- Accept safe RGB color strings from Home Assistant templates, with fallback for invalid colors.
- Serialize WebSocket request IDs and correlate responses before sending; restore template and ESPHome subscriptions after reconnects.
- Share template subscriptions and refresh displayed entities when template results change; keep QR templates dynamic across renders.
- Refresh weather forecasts in the background with shared caching, an eight-second forecast timeout, and last-good results after transient errors. Support forecast index zero.

- Omit units from sensor values displayed in the icon area of `cardGrid` and its automatic `cardGrid2` layout, restoring AppDaemon behavior.
- Keep grid sensor text shorter so units do not get clipped or crowd out the font-selection suffix sent to the TFT.
- Preserve Home Assistant display precision and units on entity cards and screensavers.

## 4.8.4

- Add authenticated standalone web editor access using WEB_STANDALONE, WEB_USERNAME, and WEB_PASSWORD.
- Require a password for standalone access while preserving Supervisor ingress as the default.
- Use LOGLEVEL and LOGTOFILE environment settings outside Supervisor.
- Document Docker Compose configuration and standalone editor authentication.

## 4.8.3

- Restore per-entity grid font selection: `small`, `medium`, `medium-icon`, and `large` now work on `cardGrid` and its automatic `cardGrid2` layout.
- Apply font selection to sensor values displayed in place of grid icons, allowing more compact humidity and other numeric readings.
- Preserve existing screensaver status-icon font handling and non-grid card rendering.

## 4.8.2

- Respect Home Assistant sensor display precision on cards and screensavers, with automatic refresh when precision settings change.
- Restore daily schedules for `sleepBrightness` and `screenBrightness`, using the panel time zone and handling overnight periods and backend restarts.
- Support importing AppDaemon daily brightness schedules, with validation of schedule times and values.
- Clamp entity-driven brightness to 0–100 for dynamic control through numeric sensors or Home Assistant helpers.
- Fix brightness `0` being ignored, including in sleep overrides.
- Update configuration and migration documentation for sensor precision and dynamic brightness.

## 4.8.1

- Restore TFT update prompts and automatic/manual update modes for MQTT and compatible ESPHome panels.
- Support model-specific firmware URLs and custom target versions.
- Prevent duplicate update requests and keep normal page updates from replacing the firmware prompt.

## 4.8.0

- Add an ingress configuration editor for panels, cards, entities, and screensavers.
- Preview/import add-on and AppDaemon YAML, with migration warnings and validation.
- Back up configuration before atomic saves and reject stale editor revisions.
- Keep the editor available independently of panel connections.
- Handle atomic config changes, fix global locale inheritance and use_ha_api false, and respect shutdown signals.

<!-- https://developers.home-assistant.io/docs/add-ons/presentation#keeping-a-changelog -->

## 4.7.91

- Keep the new runtime entity and screensaver features while reverting the add-on config mount change

## 4.7.90

- Add support for `status` entities in HAEntity state lookup and subscriptions
- Add support for `state` and `state_not` entity filters, including YAML `on`/`off` normalization
- Support dict-style `icon` and `color` for internal `navigate` and `iText` entities
- Preserve configured `icon`, `color`, and `name` when `navigate` entities use a `status` entity
- Add `screensaver.disable: true` to skip the screensaver on startup

## 4.7.0

- Initial test of addon
