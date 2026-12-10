# Upstreaming the fork to joBr99/nspanel-lovelace-ui: plan

## Status (2026-12-09)

- **PR 1** (A1 sleep to default card) is open: https://github.com/joBr99/nspanel-lovelace-ui/pull/1502, from fork branch `upstream/sleep-default-card`.
- **PR 3** (A3 subscribe to used entities, `Fixes #1465`) is open: https://github.com/joBr99/nspanel-lovelace-ui/pull/1503, from fork branch `upstream/subscribe-used-entities`.
- **Still to do, after those land:** the feature-request issue (draft in section 8), then PR 2 (grid font), PR 4 (buttons), PR 5 (editor) and PR 6 (preview).

Date: 2026-12-09. Fork `main` at `96021604` (46 commits ahead of upstream, 3 behind `4062beef` / v4.8.14).
Investigation only: nothing was posted, pushed or opened. The rebase trials ran in a scratch worktree that has since been removed.

## Recommendation: go, in small PRs, starting with an issue

Upstream is active and takes outside PRs readily. A bundled "editor + preview" PR (about 14k lines, 10k of them generated JSON) would be hard to review. Send it as 5 or 6 PRs:
backend fixes first (each tied to an open upstream issue), then the editor, then the preview last. Before any code, open one issue
proposing the editor and preview work, because both extend the maintainer's own Web UI (#1457).

## 1. Upstream health

| | |
|---|---|
| Activity | Very active: releases 4.8.0 to 4.8.14 between 2026-10-25 and 2026-12-01, last push 2026-12-06. ~1k stars, 207 forks. |
| Maintainer | joBr99 is the only CODEOWNER (`* @joBr99`). Armilar merges the ioBroker parts. |
| Outside PRs | Merged quickly, usually within 0 to 3 days, with no review comments: #1501 (same day), #1498 (3 d), #1494 (2 d), #1484 (+357/-45, 14 files, 1 d), #1478 (+244/-227, 2 d), #1454. Only 1 open PR (#1447, a drive-by). Closed unmerged: #1443 "config checker" (open 4 months, closed when 4.8.4 replaced AppDaemon), #1432 and #1416 (junk). The maintainer often adds follow-up commits (`(add nextion2text)`) instead of asking for changes. |
| Rules | No CONTRIBUTING file and no code style config (no ruff/flake8/pyproject). Issue templates (bug, feature) say non-template issues get auto-closed. GitHub Discussions are **off**, so use an issue. |
| CI | `test-editor.yaml`: `python -m unittest discover -s tests` plus `node --check frontend/editor.js` (Python 3.11, Node 22, PyYAML only). Also an HA add-on lint, builder and CodeQL. `tests/test_editor_browser.cjs` (Playwright) already exists upstream but is **not** run in CI. |
| License | GPL-3.0. |
| Changelog | `nspanel-lovelace-ui/CHANGELOG.md`, one bullet per change, citing the issue or PR number, under a version heading the maintainer creates at release. |
| Existing editor | Yes. #1457 "Add minimal Web UI for HA Addon" (joBr99, 2026-10-20): ingress, `web.py`, `frontend/editor.js`, `index.html`, `style.css`, `config_manager.py`, and the `.cjs` browser test. The fork's editor is an extension of it, not a competitor. No preview exists. #1216 (2024, closed) asked for a preview; joBr99 answered "build an emulator with an ESP32". |
| Related open issues | **#1465** "Unfiltered state_changed subscription makes HA drop the websocket hourly" (open, no reply): exactly what the fork's entity subscription fixes. **#1500/#1501** (merged 2026-12-06) cut the CPU cost of the same flood, so the maintainer cares. **#1371** "No events in HA on physical button press" (open): the `buttons` setting answers it. **#1150 / #769** (use another card as the screensaver), close to sleep-to-default-card. #1490 (template in `defaultCard`). |

## 2. The fork as reviewable units

All units are stdlib-only (no new runtime dependencies). Sizes are from `git diff upstream/main...HEAD`.

| # | Unit | Commits | Files | Size | Depends on | Changes things for existing users? |
|---|---|---|---|---|---|---|
| A1 | **Sleep to default card** when `screensaver.disable: true` | 5e9d3bb4, f542850d | `panel.py` (+7), `docs-standalone/docs/screensaver.md`, `tests/test_sleep_default_card.py` | ~60 lines | none (leave out its editor.js/style.css/cjs hunks, which go to C) | Yes, but only with `disable: true`: today a timeout still shows the screensaver page and pushes history. This change makes it go to `defaultCard` and clear history. It's arguably a bug fix. |
| A2 | **Grid `font` default** (Button size had no effect) | ae049938 | `ha_cards.py` (+4), `tests/test_sensor_precision.py` (+13), `docs-standalone/docs/entities.md` | ~20 lines | none (drop its `card-info.js` hunk) | Only for configs that set `font` on a `cardGrid`, which currently does nothing. Note: the "sensor precision" in the fork is only this test file, not a separate feature. |
| A3 | **Subscribe only to used entities** (+ `track_all_entities` opt-out, fallback on HA error) | 58a7c637, plus the subscription parts of 17d8df26 / ee0692f2 | `libs/home_assistant.py` (~+190), `tests/test_entity_subscription.py` (+188), `docs-standalone/docs/configuration.md` | ~400 lines | none | **Yes, for everyone**: uses HA `subscribe_entities` by default. Entities named only inside templates are found by a regex walk plus a runtime `track_entity()`. That is the main correctness risk. Fixes #1465. |
| A4 | **`buttons` panel setting** (Tasmota SetOption73 + Rule3, HA service actions) | 6de96a36, aaae9633 | `buttons.py` (+120), `mqtt.py` (+15), `panel.py` (+26), `main.py` (+2), `config_manager.py` (+5), `docs/phys-btn.md`, `docs-standalone/docs/configuration.md`, `tests/test_buttons.py` (+186) | ~380 lines backend | none (its editor hunks go to C) | Only when `buttons:` is set. It **writes Tasmota Rule3 and SetOption73** on the device, which upstream may see as overreach. Fixes #1371. |
| B | **Editor backend APIs**: `/api/entities`, `/api/icons`, `/api/thumbnails`, `/api/preview`, the localhost `preview_server.py` (port 8098, token in `/tmp`), `list_entities()` | 543ea78a, 17d8df26 (entity list), bdf43c6b (thumbnails) | `web.py` (+71), `preview_server.py` (+129), `main.py` (+2), `libs/home_assistant.py` (list_entities), `tests/test_preview_server.py`, `tests/test_entity_list.py` | ~500 lines | thumbnails and `/api/preview` need D's `preview.py`. Entities and icons stand alone. | Adds a second HTTP listener (127.0.0.1 only, token-guarded). No `config.yaml` port or permission change. |
| C | **Editor UI redesign**: panel dropdown, card tabs, gallery, per-type options, entity/icon/color pickers, Go to card, drag reorder, buttons section, sleep settings | aad43036 … d93b5202 (editor parts) | `frontend/editor.js` (+403/-~80), `editor-model.js` (+160), `card-info.js`, `entity-picker.js`, `icon-picker.js`, `card-gallery.js`, `index.html`, `style.css`, `tests/test_editor_browser.cjs`, `tests/test_editor_model.cjs`, `tests/test_config_editor.py` | ~1.1k lines JS/CSS + ~420 test | B (entities, icons, thumbnails), A1/A4 for their sections | Yes, the editor looks different. Config format is unchanged and "Advanced" keeps every option. |
| D | **Live preview**: offline renderer, HMI layout generator, layouts for eu / us-l / us-p, MDI font | d15560f6, bd183abd, bed91c1a, 327aee53, e8839650, 96021604 | `preview.py` (+246), `libs/panel_format.py` (+21), `frontend/preview.js` (+248), `scripts/gen_preview_layout.py` (+142), `frontend/layouts/*.json` (**9.8k lines, generated**), `frontend/fonts/materialdesignicons-webfont.woff2` (**403 KB**) + `LICENSE-mdi.txt` + `mdi.css`, `tests/test_preview_layout.py`, `tests/test_preview_render.py` | ~800 lines code + 10k generated + 400 KB binary | B, C (preview sits beside the card editor; the gallery uses thumbnails) | None on the panel. It adds image size and a build artifact that must be regenerated when an HMI changes (a test catches drift). |
| — | **Fork-only: do not send** | 2620bce6, c900081a, db2cf193, 07aa32b2, 234efad8, b7e217f4, 136cb62e, 00532393, 134ff36b, 114d57e8, 4642997e | `config.yaml` (name "NSPanel Lovelace UI Test", version `4.8.13-rg.1`, **`image:` line removed** so HA builds locally), `docs/superpowers/**` (4 specs and plans) | — | — | — |
| — | **Already upstream** | ec844ef8 (render fallback after page switch) | — | — | — | Upstream 4.8.12 "immediate page rendering" replaced it, and the 4.8.13 merge dropped it. Nothing to send. |

## 3. Rebase risk (cherry-picked onto `upstream/main` 4062beef in a scratch worktree)

Merging upstream into the fork today conflicts in `config.yaml` (version) and `libs/home_assistant.py`.

| Unit | Result |
|---|---|
| A1 sleep | `panel.py` applies cleanly. Conflicts only in `CHANGELOG.md` and the editor hunks (`editor.js`, `style.css`, `.cjs`), which belong to C. Easy. |
| A2 grid font | `ha_cards.py` applies cleanly (after upstream's 4.8.14 navItem rework). Conflicts in `CHANGELOG.md` and the fork-only `card-info.js`. Easy. |
| A3 subscribe | **Conflicts in `home_assistant.py`.** Upstream #1501 converted the file from CRLF to LF (and added `skip_utf8_validation=True`), so every hunk clashes on line endings. The fork's copy has **mixed CRLF/LF** (136 of 619 lines CRLF). Fix: normalise to LF, then re-apply. The logic itself doesn't overlap with #1501. Moderate effort. |
| A4 buttons | Backend applies cleanly; `aaae9633` is clean. Conflicts only in the editor files and CHANGELOG. Easy. |
| B + C + D | 19 commits in order: 15 clean. Conflicts: `CHANGELOG.md` (bed91c1a), `home_assistant.py` line endings (17d8df26), and `editor-model.js` / `style.css` / `.cjs` (d93b5202, 96021604) because those build on the buttons and sleep editor hunks. Applying A1 and A4 first, editor hunks included, removes those. |

Bottom line: no logic conflicts. The real work is (1) normalising `home_assistant.py` line endings and (2) splitting the A1 and A4 commits into backend and editor halves. Build each PR as a fresh branch from `upstream/main` (per the existing note), not by rebasing fork `main`.

## 4. Cleanup before any PR

1. **Never send** `config.yaml` changes (name, `-rg.N`/`-test.N` versions, removed `image:`) or `docs/superpowers/`. Leave version bumps and release headings to the maintainer. Add CHANGELOG bullets without a new version heading, citing the issue (`(#1465)`).
2. **Line endings:** convert `libs/home_assistant.py` to LF (as upstream did) before building A3/B.
3. **CI:** extend `test-editor.yaml` to `node --check` each new JS file (`editor-model.js`, `card-info.js`, `entity-picker.js`, `icon-picker.js`, `card-gallery.js`, `preview.js`), and run `tests/test_editor_model.cjs` (plain Node, no Playwright). The `.cjs` style is already upstream's, so it's acceptable; don't make Playwright a CI requirement unless asked.
4. **Bundled font (D):** the MDI webfont is Pictogrammers Free License (font and icons Apache 2.0), compatible with GPL-3.0. Keep `LICENSE-mdi.txt` next to it and say so in the PR. Offer to subset it to the icons in `libs/icon_mapping.py` (most of the 403 KB isn't needed), or to fetch it at image build time.
5. **Generated layouts (D):** 10k lines of JSON. Either commit them with a test that checks they match the HMI sources (already in the fork), or generate them in the Dockerfile from `HMI/**/n2t-out`. Ask the maintainer which in the issue.
6. **Second listener (B):** `preview_server.py` on 127.0.0.1:8098 with a token file in `/tmp`. Explain why: `web.py` is a separate process from the backend that holds the HA state cache. Make the port a constant that can't clash, and confirm it isn't exposed in `config.yaml` (it isn't).
7. **Defaults:** A3 changes behaviour for everyone. In the PR, offer to ship it as opt-in (`track_entities: used`) first if the maintainer prefers. A4 rewrites Tasmota rules, so make that only happen when `buttons:` is present (it already is) and document it in the PR.
8. Test data is generic (`kitchen_panel`, `light.kitchen`). Nothing personal turned up in code or docs-standalone.
9. Today the fork's suite passes: `python3 -m unittest discover -s tests` ran 150 tests, OK, 5 skipped. Re-run it on each PR branch.

## 5. What the nightstand firmware needs from the add-on

From `nightstand-screen/triton/docs/design.md` and its config:

| Behaviour | Stock 4.8.14? | Notes |
|---|---|---|
| `sleepReached` with `screensaver.disable: true` goes to `defaultCard` (`navigate.home`) and clears history: the 30 s "return home" | **No, fork-only (A1)** | **The one hard dependency.** On stock, a timeout shows the screensaver page instead. The firmware can draw it, so the screen doesn't break, but it stops returning home and keeps page history. |
| `timeFormat: '%-I:%M %p'` | Yes | Stock per-panel setting (`config_manager.py`). Nothing to upstream. |
| `updateMode: manual`, display version 55 in `event,startup,55,eu` | Yes | TFT 55 since 4.8.11. |
| Hidden cards with icon-only `navItem1` (house) and `navItem2` on the Climate card | Yes | Upstream 4.8.14 (#1470, #1489) reworked this. **Retest the nightstand on 4.8.14**, since the fork is still on 4.8.13 here. |
| Card contents sent after a page switch without `renderCurrentPage` | Yes | Upstream 4.8.12 covers it (the fork's ec844ef8 was dropped). |
| Editor, preview, entity subscription, buttons | Not needed by the firmware | The kitchen panel uses `buttons` (A4), and large-HA stability benefits from A3. |

So for the nightstand to run on the stock add-on, upstream needs **A1** only, plus a check that 4.8.14's navItem changes still draw the nightstand's header the way the firmware expects.

## 6. Proposed PR sequence

1. **PR 1: A1 sleep to default card** (panel.py, test, screensaver doc, CHANGELOG). Tiny and nightstand-critical, so it's a good first contribution. Link #1150/#769 as related.
2. **PR 2: A2 grid `font` default.** Tiny. Can go in parallel with PR 1.
3. **PR 3: A3 entity subscription**, `Fixes #1465`. LF-normalised, on top of #1501. Include the CPU and reconnect numbers from Ryan's install if available.
4. **PR 4: A4 `buttons` setting** (backend and docs only), `Fixes #1371`.
5. **PR 5: B + C editor** (APIs for entities and icons, then the UI). Thumbnails and the preview tab are left out or stubbed. Split it in two if the maintainer asks: 5a APIs, pickers, gallery without thumbnails; 5b layout and tabs.
6. **PR 6: D preview** (renderer, layouts, font, thumbnails, live preview pane). Shape it by what the maintainer says about the generated JSON and the font.

Wait for PR 1 to merge before sending PR 3 or later, to learn the maintainer's taste.

## 7. Risks

- **Maintainer bandwidth and taste.** Merges are fast but unreviewed. A large UI PR may sit, as #1443 did for 4 months. The maintainer may also rework the Web UI himself, so the issue comes first.
- **Upstream churn.** Releases happen every few days and `home_assistant.py`, `ha_cards.py` and `panel.py` change often. Keep PRs small and rebase just before opening each one.
- **Template-only entities (A3).** A missed entity means a blank value on a panel. The runtime `track_entity()` and the `track_all_entities` opt-out reduce the risk. Call it out in the PR.
- **Tasmota side effects (A4).** It overwrites Rule3 and SetOption73. Users with their own Rule3 would lose it. Document it, or pick a less-used rule slot.
- **Image size and HMI drift (D).** 400 KB font and 10k-line JSON, which must be regenerated whenever an HMI changes.
- **Fork divergence.** Until the PRs merge, the nightstand and kitchen keep running the fork. Keep syncing upstream into fork `main` by merging.

## 8. Suggested first step: open one feature-request issue (on the template)

Use the repo's feature-request template without deleting any template text (or the issue gets auto-closed). Draft body:

> **Title:** [Feature Request] Extend the add-on Web UI: visual card editor and live preview (offering PRs)
>
> Hi, thanks for the add-on and the new Web UI (#1457). I've been running a fork that builds on it and would like to upstream the parts you're interested in, as small PRs:
>
> 1. `screensaver.disable: true` returns to `defaultCard` on `sleepReached` instead of showing the screensaver (small, panel.py).
> 2. Grid card `font` applies to all its buttons (small, ha_cards.py).
> 3. Subscribe only to the entities used in panels.yaml via `subscribe_entities`, with a `track_all_entities` fallback (fixes #1465, complements #1501).
> 4. A `buttons` panel setting for the two physical buttons (single/double/triple/hold to an HA service, or relay toggle), which sets SetOption73/Rule3 (fixes #1371).
> 5. A visual editor in the existing Web UI: card tabs, a card-type gallery, a searchable entity picker from HA, an icon picker using the panel's icon set, drag to reorder, and "Go to card" rows. YAML and all options stay editable.
> 6. A live preview beside the editor that renders the draft config with current HA states (text and icons exactly as sent to the panel, layout generated from the HMI files, for eu, us-l and us-p). It needs a ~400 KB MDI webfont (Apache 2.0) and generated layout JSON.
>
> Screenshots: _(add 2 or 3)_. Everything is covered by unittest and the existing .cjs browser test style; no new Python dependencies.
>
> Questions: are 5 and 6 welcome, or do you have other plans for the Web UI? For 6, would you rather commit the generated layout JSON (with a drift test) or generate it at image build time? I'll start with 1 and 2 if that's OK.

After that, open **PR 1** (A1) whatever the answer, since it stands alone and is the nightstand's only hard dependency.
