# Home Assistant add-on: NSPanel Lovelace UI

Control NSPanel Lovelace UI displays from Home Assistant with the new Python backend. Manage panels, cards, entities, and screensavers through the ingress web editor or `panels.yaml`, and import existing add-on or AppDaemon YAML.

Supports `amd64` and `aarch64`. AppDaemon and HACS are not required.

- [Installation](../docs/prepare_ha.md)
- [Web editor and migration](DOCS.md)
- [Configuration reference](../docs/config-overview.md)
- [Test-branch installation](../docs/testing.md)

## Config API for agents

Scripts and agents change screens through a small HTTP API on the add-on's own port, **8097**, instead of
SSHing in to edit `panels.yaml`. It goes through the editor's own read, validate and save code
(`config_api.py` beside `web.py`), so a change is checked exactly like one saved in the editor, and the panels
reload on the file change the same way. The ingress editor is unchanged.

**Turn it on.** Set the add-on option `config_api_token` to a long random token (24+ characters), or put the
token, or `sha256:<hex SHA-256 of the token>`, one per line, in `/config/config_api_token`
(`/addon_configs/<slug>/config_api_token` from Home Assistant). The hashed form lets you hand the add-on a token
without the token itself ever sitting on the Home Assistant host. With neither set, the port does not answer.
The token is read when the add-on starts: restart it after changing the token.

**Rules.** Every request needs `Authorization: Bearer <token>` (compared in constant time); without it: 401.
No CORS: no `Access-Control-*` headers are sent and any request with an `Origin` header is refused, so a web
page cannot use it. Secrets (keys named like `*password`, `*token`, `*secret`, `*api_key`) are never returned:
they read as `<redacted>`, and sending `<redacted>` back keeps the stored value. `panel_devices.yaml` (device
passwords) is never returned. Every save first copies `panels.yaml` to
`/config/backups/panels-<UTC time>.yaml` (the last 50 are kept), returns a unified diff of the redacted
configuration and the new `revision`, and is logged with the caller's address and its `X-Client` header. Saves
are rewritten from the parsed configuration, as the visual editor does, so YAML comments do not survive.

| Method and path | What it does |
| --- | --- |
| `GET /api/v1/config` | Whole configuration (redacted), `revision`, panel names, card types |
| `POST /api/v1/validate` | Dry run: `{"config": {...}}` or `{"yaml": "..."}` → `ok`, `errors`, `diff` against the saved file |
| `GET /api/v1/status` | What each running panel reported (model, firmware, capabilities, last seen) |
| `GET` / `PUT` / `PATCH /api/v1/panels/{panel}` | One panel's settings. `PUT {"settings": {...}}` replaces them; `PATCH` merges top-level keys (`null` removes one) |
| `GET` / `POST /api/v1/panels/{panel}/{cards\|hiddenCards}` | One card list; `POST {"card": {...}, "index"?: n}` adds a card |
| `GET` / `PUT` / `DELETE /api/v1/panels/{panel}/{cards\|hiddenCards}/{ref}` | One card, by 0-based index or its `key`; `PUT {"card": {...}}` replaces it |
| `POST /api/v1/panels/{panel}/doorbell-test` | Show the panel's doorbell page as if it rang (no Home Assistant change) |
| `GET /api/v1/panels/{panel}/screenshot` | The live screen of a `model: custom` panel listed in `panel_devices.yaml` |

Every write also takes `"revision"` (refused with 409 if the file changed since) and `"dryRun": true`
(validate and return the diff, save nothing). Invalid changes get 400 with the editor's message and leave the
file untouched.

```sh
# With the secret broker (the token never reaches the agent):
asb http nspanel-config-api GET http://<ha-host>:8097/api/v1/panels/voice_dev/hiddenCards \
    -H 'Authorization: Bearer {{NSPANEL_CONFIG_API_TOKEN}}'
# Or the client in this repository, scripts/panelctl.py (token from NSPANEL_CONFIG_API_TOKEN):
asb nspanel-config-api -- python3 scripts/panelctl.py --url http://<ha-host>:8097 \
    set-card voice_dev hiddenCards doorbell popup=always
```

Homespeak's web app (`rgregg/homespeak`) will expose the same kind of API, so agents drive both the same way.
