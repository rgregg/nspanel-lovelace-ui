# Cards

## Supported card types

- `cardEntities`
- `cardGrid`
- `cardQR`
- `cardPower`
- `cardMedia`
- `cardThermo`
- `cardAlarm`
- `cardUnlock`
- `cardData` (panels with `model: custom` only, see below)
- `cardDoorbell` (panels whose firmware announces `doorbell`, see below)

## Common card keys

key | required | type | description
-- | -- | -- | --
`type` | yes | string | Card type.
`title` | no | string | Card title.
`key` | no | string | Navigation key used by `navigate.<key>`.

## `cardEntities` and `cardGrid`

```yaml
- type: cardEntities
  title: Main
  key: main
  entities:
    - entity: light.kitchen
    - entity: navigate.settings
      icon: mdi:cog
```

- `entities` is required.
- `cardGrid` auto-switches to `cardGrid2` if more than 6 entities are present.

## `cardQR`

```yaml
- type: cardQR
  title: Guest WiFi
  qrCode: "WIFI:S:myssid;T:WPA;P:mypassword;;"
  entities:
    - entity: iText.myssid
      name: SSID
      icon: mdi:wifi
```

Keys:

- `qrCode` optional (default value exists, but set it explicitly)
- supports optional `entity` / `entities`

## `cardPower`

```yaml
- type: cardPower
  title: Energy
  entities:
    - entity: sensor.house_power
    - entity: delete
    - entity: sensor.solar_power
```

Notes:

- `entities` is required.
- Set `speed` on each entity to control animation. It accepts numbers or Home Assistant templates, with or without the `ha:` prefix.
- Speeds are clamped to the TFT range of -120 to 120. Negative values reverse the flow; zero stops it. Invalid or unavailable values use zero. Fractional values are truncated toward zero.

```yaml
- type: cardPower
  title: Energy
  entities:
    - entity: sensor.house_power
    - entity: delete
    - entity: sensor.solar_power
      speed: '{{ states("sensor.solar_animation_speed") }}'
```

## `cardMedia`

```yaml
- type: cardMedia
  title: Living Room
  entity: media_player.living_room
  entities:
    - entity: light.ambient
    - entity: switch.tv_bias_light
```

Notes:

- Set `entity` to the main media entity; the editor requires it for media, thermostat, and alarm cards.
- Additional `entities` are rendered as action buttons on the bottom row.

## `cardThermo`

```yaml
- type: cardThermo
  title: Heating
  entity: climate.downstairs
  supported_modes: ["heat", "off"]
```

Keys:

- `entity` required
- `supported_modes` optional (filters shown HVAC mode buttons)

## `cardAlarm`

```yaml
- type: cardAlarm
  title: House Alarm
  entity: alarm_control_panel.house
  supported_modes: ["arm_home", "arm_away", "arm_night"]
```

Keys:

- `entity` required
- `supported_modes` optional

## `cardUnlock`

```yaml
- type: cardUnlock
  title: Admin
  pin: 1234
  destination: navigate.admin
```

Keys:

- `pin` required
- `destination` required

Typical target in `hiddenCards`:

```yaml
hiddenCards:
  - type: cardGrid
    key: admin
    title: Admin
    entities:
      - entity: switch.maintenance_mode
```

## `cardData` (custom-firmware panels)

A read-only data page for panels with `model: custom` (see
[Custom-firmware panels](configuration.md#custom-firmware-panels)), such as the
[nightstand-screen](https://github.com/rgregg/nightstand-screen) ESP32 firmware (for example a 7" wall screen in a
server room). A Nextion NSPanel has no such page, so the editor refuses a `cardData` on an NSPanel model and the
add-on skips it. The page is a header strip (title, page dots, a problem badge, the clock) over up to four
**sections**. Every value is formatted here and every colour level chosen here; the screen only lays out and
draws. Nothing on it is touchable but the badge (opens the card holding the problems list) and the swipe
between cards.

For a screen that should always show its data pages, set the panel's `screensaver: {disable: true}` and
`sleepTimeout: 0`. `sleepTimeout: 0` alone keeps the screensaver clock: every panel starts on its screensaver
unless it is disabled.

```yaml
- type: cardData
  title: Servers
  layout: top-bottom          # full, top-bottom, columns, columns-60, grid
  sections:
  - type: stats
    columns: 4
    entities:
    - entity: sensor.ups_load
      name: UPS load
      icon: mdi:battery-charging-high
      trend: 24h              # sparkline from the recorder (5-minute statistics), 24 h by default
      thresholds: {warning: 60, critical: 85}
      sub: "{{ states('sensor.ups_runtime') | int(0) }} min runtime"
  - type: status
    title: Services
    columns: 2
    sort: problems_first
    entities:
    - entity: binary_sensor.server
      name: Server
      detail: "{{ states('sensor.server_round_trip_time_average') }} ms"
```

Layouts: `full` stacks the sections; `top-bottom` puts the first across the top and the rest side by side
under it; `columns` and `columns-60` put the last section on the right (50/50 or 60/40) and stack the others on
the left; `grid` is 2×2 with a 60/40 split.

Section types and their keys (any text field can be a template):

type | keys | items (`entities:`)
-- | -- | --
`stats` | `columns` (1-4) | `entity`, `name`, `icon`, `value`, `unit`, `precision`, `sub`, `thresholds`, `level`, `trend` (`true` or a window such as `7d`)
`status` | `title`, `columns` (1-2), `sort: problems_first`, `summary` | `entity`, `name`, `detail`, `state` (template giving `up`, `warn`, `down` or `unknown`), `warning` (template; true marks an up row as degraded)
`gauge` | `title` | `entity`, `name`, `value`, `unit`, `sub`, `min`, `max`, `thresholds`
`trend` | `entity`, `name`, `icon`, `window` (`90m`, `24h`, `7d`), `points` (48), `floor`, `precision`, `thresholds`, `stat1`/`stat2` (`peak`, `avg`, `min`, `max`) | none: one series per section
`alerts` | `title`, `rules`, `footer` | none

`thresholds: {warning: 70, serious: 80, critical: 90}` sets an item's level (and the colour the screen uses for
it); add `below: true` for values that are bad when low (battery). A status row without `state:` is up when its
entity is `on`, `home`, `online`, `running` and so on, and down when it is `off`, `unavailable` or similar; a
`device_class: problem` sensor is down when `on`. Without `detail:` a row shows how long it has been up or down.

An `alerts` section lists the rules that are true now, worst first. A rule is an `entity` with a `state` (default
`on`) or a `when:` template, plus `severity` (`critical`, `serious`, `warning`), `title` and `sub` (default: how
long the entity has been in that state). `footer:` lines are quieter one-liners under the problems. The problem
count of every `cardData` of the panel feeds the header badge on all of them.

```yaml
  - type: alerts
    title: Problems
    rules:
    - entity: binary_sensor.router
      state: "off"
      severity: critical
      title: Router not answering ping
    - when: "{{ not is_state('sensor.ups_status', 'Online') }}"
      entity: sensor.ups_status
      severity: critical
      title: "UPS: {{ states('sensor.ups_status') }}"
    footer:
    - "{{ states.update | selectattr('state', 'eq', 'on') | list | count }} updates available"
```

Sparklines and trends come from Home Assistant's recorder: `recorder/statistics_during_period` (5-minute means,
for sensors with a `state_class`), or `history/history_during_period` for anything else. They are fetched when
first shown and refreshed every 5 minutes. The add-on sends only what changed: a section when its text changes, a
sparkline when its points change, and at most once a second.

## `cardDoorbell` (nightstand-screen firmware, 4.8.13-rg.12+)

Shows who is at the door: when the doorbell rings, the panel switches to this page and shows the camera full screen
with a small caption, then goes back to the page it was on after `timeout` seconds or a tap anywhere. The page is
never part of the page carousel (no arrows or swipes lead to it, and it is never the default page), whether it is
listed under `cards` or `hiddenCards`. A ring wakes a dark screen like a tap does.

```yaml
- type: cardDoorbell
  title: Front door                          # the caption; default: the camera's name
  doorbell: binary_sensor.front_door_visitor  # or an event.* doorbell entity
  camera: camera.front_door
  timeout: 30                                # seconds, default 30; 0 = only a tap closes it
  popup: quietHours                          # always (default), quietHours or never
  quietStart: "22:00"                        # with quietHours: no pop-up from 22:00 ...
  quietEnd: "07:00"                          # ... to 07:00 (the panel's timeZone)
```

key | required | type | description
-- | -- | -- | --
`doorbell` | yes | string | What rings the page. An `event.*` entity rings when its state (the time of the last press) changes to a new, recent time; a restored or replayed press does not. A `binary_sensor.*` rings when it turns from `off` to `on`.
`camera` | yes | string | The `camera.*` entity to show.
`timeout` | no | number | Seconds until the page closes itself (0 to 600, default 30; 0: only a tap).
`popup` | no | string | When a ring pops the page up on this screen: `always` (default), `never`, or `quietHours`: not from `quietStart` until `quietEnd`. A ring then leaves the screen exactly as it is: no page, no wake, no brightness change. Each panel has its own card, so each screen has its own setting.
`quietStart`, `quietEnd` | with `quietHours` | string | `"HH:MM"` in the panel's `timeZone`, different from each other; the hours may run past midnight (`"22:00"` to `"07:00"`). Quote them in YAML.

Only panels whose device announces the `doorbell` capability get the page (nightstand-screen firmware from
2026-12-14), whatever their `model` (since 4.8.13-rg.14, a screen kept on `model: eu` with that firmware can have
it); a Nextion NSPanel has no such page, and other screens log a warning when it rings.

How the camera gets to the screen: the add-on fetches the camera from Home Assistant (the screen never holds a
Home Assistant token). It reads the camera's MJPEG stream (`/api/camera_proxy_stream`) and falls back to fetching
snapshots (`/api/camera_proxy`) when the stream gives no frame within 3 s or runs slower than 2 frames a second
(Home Assistant's still-image stream). Each frame is scaled to fit the screen's announced size and sent as a
baseline JPEG on `cmnd/<panel>/Image` (the send topic with `CustomSend` replaced by `Image`), as
`<seq>\n<JPEG bytes>`: about 30 KiB, never more than 58 KiB. The screen acks each frame it drew
(`event,frameAck,<seq>`) and the next frame goes out only then, at most 10 a second, so frames never queue up. A
frame not acked within 3 s (a slow link) makes the next ones smaller, down to 12 KiB, and acks let them grow back. The add-on stops fetching the moment the page closes,
and closes the page itself 5 s after its timeout if the screen did not. The log says how many frames were sent and
drawn, and the frame rate, each time the page closes. Needs MQTT (not `use_ha_api`).

To try it without ringing the doorbell, save the configuration and use **Ring now (test)** on the page in the
editor: the running panel shows the page as if the doorbell rang.

## Hidden-card navigation (4.8.5+)

Hidden cards retain their left-hand Back/Up button. Configure `navItem2` to add a right-hand button, for example a shortcut to a card with `key: home`:

```yaml
hiddenCards:
  - type: cardGrid
    title: Lights
    key: lights
    navItem2:
      entity: navigate.home
      icon: mdi:home
    entities:
      - entity: light.kitchen
```

Main cards continue to use automatic previous/next navigation.
