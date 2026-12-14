# nightstand-screen UI for the editor preview

The UI code of the nightstand-screen firmware (rgregg/nightstand-screen, `tools/web`), built for the browser.
The editor draws `model: custom` panels with it (`../screen-preview.js`), so the preview is what the panel
draws for the same messages, pixel for pixel.

Generated files, do not edit. `build-info.json` names the nightstand-screen commit they were built from. To
refresh (Docker needed; builds from a fresh clone with the pinned Emscripten image, reproducibly):

```sh
scripts/update_nightstand_preview.sh            # nightstand-screen main
scripts/update_nightstand_preview.sh <commit>   # or a given commit, tag or branch
```

Fonts: Roboto and Material Design Icons, as embedded in the firmware; their licences are in `fonts/`.
