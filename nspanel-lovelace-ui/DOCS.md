# NSPanel Lovelace UI add-on

The add-on drives existing NSPanel Lovelace UI displays using MQTT or the Home Assistant event API. It also provides a configuration editor through Home Assistant ingress.

## Open the editor

Start the add-on, then select **Open Web UI**. Enable **Show in sidebar** for quick access. Home Assistant provides authentication; in the default add-on mode, the editor has no exposed host port and accepts only Supervisor ingress connections. Standalone Docker access is described below.

Select a panel to edit its connection topics, locale, clock formats, cards, entities, and screensaver. Use **Advanced options** for settings outside the forms. Advanced edits use JSON and must be applied to the draft using the button below the field. The **YAML editor** exposes the complete configuration, including global connection settings. Switching from forms to YAML regenerates YAML formatting and comments; values and additional fields are preserved.

**Save & apply** validates the draft, backs up the previous file to `/config/panels.yaml.bak`, atomically writes `/config/panels.yaml`, and reloads the panel backend. Other open editors must reload before saving over a newer revision. **Export YAML** downloads the current draft, including any connection credentials explicitly stored in it. Environment-provided credentials are never injected into the editor.

The editor stays available while the backend is waiting for Home Assistant or MQTT. Saving confirms the file was accepted, not that a physical panel is connected.

## Config API for agents

Scripts and agents can read and change `panels.yaml` over a token-protected HTTP API on port 8091, with the
same validation as the editor, a timestamped backup and a diff for every save, and secrets redacted. It is off
until the `config_api_token` option (or `/config/config_api_token`) is set. See the add-on README,
"Config API for agents", and `scripts/panelctl.py`.

## Homespeak's rings and alerts

[Homespeak](https://github.com/TaskTask/homespeak) keeps the house's timers, alarms and text alerts. A panel can show
them as the notification pop-up. Make Homespeak a token for the add-on (`homespeak api-token nspanel --scope
events+timers`), then in `panels.yaml`:

```yaml
homespeak:
  url: https://homespeak.example:8780
  token_file: /config/homespeak_token    # or token: <the token>; ca_file: for a self-signed certificate
nspanels:
  kitchen:
    homespeak: { names: [kitchen-panel], area: Kitchen }   # opt in; names and area match an alert's `to`
```

The add-on asks Homespeak every 2 seconds. A panel that opted in shows, in this order:
- an urgent alert for it, with **Got it**, until it is acknowledged anywhere. Closed with the X, it comes back after a minute.
- a timer ringing anywhere in the house (**+1 min**, **Stop**) or an alarm (**Snooze**, **Stop**).
- a normal alert for its first minute (**Close**, **Got it**).

Info alerts show nothing. An alert is for the panel when its `to` is empty or names the panel, one of its `names` or
its `area`. The doorbell page is above a ring or a normal alert. When nothing is left the panel goes back to the page
it was on. While Homespeak doesn't answer the panels show nothing from it.

Use an `https://` url: over plain `http://` the token crosses the network unencrypted (the add-on logs a warning). The
add-on refuses redirects, so the token only ever goes to the url you set. A bad `ca_file` turns Homespeak off (logged);
the rest of the add-on runs on.

## Preview a custom-firmware panel

A `model: custom` panel running [nightstand-screen](https://github.com/rgregg/nightstand-screen) is previewed by that firmware's own drawing code (shipped with the add-on), at the panel's real size and with its board's fonts, so the preview is what the panel shows. **Compare with live screen** puts the panel's own screenshot beside it; for that, add the panel's address and admin password to `/config/panel_devices.yaml`, a file the editor never sends to the browser:

```yaml
lab_wall:                 # the panel's name in panels.yaml
  host: 192.0.2.69        # address or host name, optionally :port
  password: "admin password from the panel's setup portal"
  board: crowpanel-7      # optional: sunton-4.3, crowpanel-7 or waveshare-7b, when the firmware does not announce it
```

See "Custom-firmware panels" in the configuration documentation for details.

## Import an existing configuration

1. Select **Import YAML** and upload or paste either your existing add-on `panels.yaml` or AppDaemon `apps.yaml`.
2. Select **Preview import**. Review the detected panels, conversions, warnings, and validation errors.
3. **Add to draft** merges panels and preserves your current global connection settings. Duplicate panel names are rejected; rename them in the imported YAML first. **Replace draft** replaces the complete configuration, including connection settings.
4. Review the draft in the YAML editor and fix any reported errors. Select **Save & apply** when ready.

AppDaemon imports recognize `module: nspanel-lovelace-ui` and `class: NsPanelLovelaceUIManager`. Other apps are skipped. The importer maps `timezone`, `dateFormatBabel`, experimental sliders, screensaver default navigation, and card temperature units. A legacy weather screensaver becomes an explicit entity/forecast list. Missing locale/date/time settings receive defaults shown in the draft.

Migration is not a guarantee of identical display behavior. Daily brightness schedules are supported; invalid times/values and unsupported card types must be corrected before saving. Legacy Berry driver update options, conditional entity visibility, and service actions are retained with warnings where recognized, but are not implemented by this backend. Review weather forecasts and navigation after migration. AppDaemon plugin connection settings are not imported; the add-on normally discovers MQTT and uses the Supervisor HA API.

YAML anchors are supported within bounded size/depth limits. Duplicate mapping keys, recursive aliases, and custom tags such as `!include` or `!secret` are rejected. Inline those values before importing; the editor does not read arbitrary files from uploaded YAML paths. Imports are limited to 1 MiB.

## Local development

Run configuration and HTTP tests with Python and PyYAML installed:

```sh
python -m unittest discover -s tests -v
```

With Playwright installed, run `node tests/test_editor_browser.cjs` for the end-to-end browser smoke test. Set `PYTHON` if your Python executable is not `python3`. Screenshots and the test configuration are written to a temporary directory.

The HTTP tests start temporary loopback servers and check that direct access to the production ingress handler is denied. The editor service runs on port 8099. Build the add-on image from this directory to test changes in Home Assistant; the repository's configured prebuilt image must be published before installations using that image receive this version.

From version 4.8.1, the panel editor includes **TFT firmware updates** (`auto-notify`, `manual`, `auto`). Update confirmation appears on the physical panel. AppDaemon `updateMode` and model-specific TFT URL overrides are supported; Berry driver updates remain manual.

## Standalone Docker web editor (4.8.4+)

Enable direct browser access with `WEB_STANDALONE: "true"` and set `WEB_PASSWORD`. `WEB_USERNAME` defaults to `admin`. Without this opt-in, only Home Assistant Supervisor ingress is accepted. Standalone mode refuses to start the editor if the password is missing or blank; every page and API request requires HTTP Basic authentication.

```yaml
services:
  nspanel-lovelace-ui:
    image: ghcr.io/jobr99/nspanel-lovelace-ui:latest
    environment:
      STANDALONE: "1"
      WEB_STANDALONE: "true"
      WEB_USERNAME: admin
      WEB_PASSWORD: "${NSPANEL_WEB_PASSWORD:?Set NSPANEL_WEB_PASSWORD}"
      LOGLEVEL: INFO
    ports:
      - "8099:8099"
    volumes:
      - ./nspanel-config:/config
    restart: unless-stopped
```

Set `NSPANEL_WEB_PASSWORD` in your Compose environment or `.env`, then recreate the container. Open `http://<docker-host>:8099` and enter the username/password in the browser login prompt. Basic authentication is not encrypted over HTTP; use a trusted local network or an HTTPS reverse proxy for remote access. Restrict the published port to the intended network.

`STANDALONE` disables Supervisor MQTT discovery and uses `LOGLEVEL`/`LOGTOFILE` for logging; `WEB_STANDALONE` independently enables authenticated direct access to the editor. The panel backend still needs a Home Assistant connection and MQTT settings in `/config/panels.yaml`. This enables the editor without Supervisor, not operation of panels without Home Assistant. Environment-provided editor credentials are not included in YAML exports. Use an image built with this feature; older images do not recognize these variables.

Standalone startup also skips the base image's Supervisor banner and log-level discovery. This applies when `STANDALONE` is set or `SUPERVISOR_TOKEN` is absent. `LOGLEVEL` defaults to `INFO`; `WEB_STANDALONE` and its authentication settings remain separate. Setting `LOGLEVEL` alone does not fix the early base-image startup failure in older images; update to an image containing this fix.
