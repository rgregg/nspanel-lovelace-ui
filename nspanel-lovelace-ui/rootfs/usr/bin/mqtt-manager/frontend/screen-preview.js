"use strict";
// <nspanel-screen-preview>: a panel that runs its own firmware (model custom, rgregg/nightstand-screen),
// drawn by that firmware's own UI code built for the browser (frontend/nightstand/, see its README.md).
// What it draws is what the panel draws for the same messages, pixel for pixel.
//
//   const view = document.createElement("nspanel-screen-preview");
//   view.board = "crowpanel-7";                        // sunton-4.3, crowpanel-7, waveshare-7b
//   view.payloads = ["dimmode~10~100~6371~~0", "pageType~cardGrid", "entityUpd~..."];
//   view.screenshotSrc = "api/screenshot?panel=lab";   // optional: offers "Compare with live screen"
//
// Self-contained: place it anywhere; it fills its container's width and keeps the panel's aspect ratio.
// A click on the drawing is a tap on the panel: the element fires "panel-event" with the events the panel
// would send to the add-on (detail: {events: [...]}), and draws what the panel shows after the tap.
(() => {
  const LIB = new URL("nightstand/nightstand-ui.js", document.baseURI).href;
  let lib = null;
  const screens = new Map();  // board -> Promise<Screen>; drawing is synchronous, so elements share them

  function load() {
    lib ||= import(LIB).catch(error => { lib = null; throw error; });
    return lib;
  }
  function screenFor(board) {
    if (!screens.has(board)) {
      screens.set(board, load().then(m => m.createScreen(board)).catch(error => { screens.delete(board); throw error; }));
    }
    return screens.get(board);
  }
  function node(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }

  class ScreenPreview extends HTMLElement {
    constructor() {
      super();
      this._payloads = [];
      this._board = null;
      this._screenshot = null;
      this._token = 0;
    }
    static get observedAttributes() { return ["board", "screenshot-src"]; }
    attributeChangedCallback(name, _old, value) {
      if (name === "board") this.board = value;
      else this.screenshotSrc = value;
    }
    get board() { return this._board; }
    set board(value) {
      if (value === this._board) return;
      this._board = value || null;
      this._draw();
    }
    get payloads() { return this._payloads.slice(); }
    set payloads(list) {
      this._payloads = Array.isArray(list) ? list.map(String) : [];
      this._draw();
    }
    get screenshotSrc() { return this._screenshot; }
    set screenshotSrc(value) {
      this._screenshot = value || null;
      this._buildCompare();
    }
    // Problems in the drawn page (text cut off, off screen or covered), as the firmware's lint finds them.
    get lint() { return this._lint ? this._lint.slice() : []; }

    connectedCallback() {
      if (this._built) return;
      this._built = true;
      this.classList.add("nsp-screen-preview");
      this._row = node("div", "nsp-row");
      this._own = node("figure", "nsp-figure");
      this._canvas = node("canvas", "nsp-canvas");
      this._canvas.setAttribute("role", "img");
      this._caption = node("figcaption", "nsp-caption", "Preview");
      this._own.append(this._canvas, this._caption);
      this._row.append(this._own);
      this._status = node("p", "nsp-status");
      this._tools = node("div", "nsp-tools");
      this.append(this._tools, this._row, this._status);
      this._canvas.addEventListener("click", event => this._tap(event));
      this._buildCompare();
      this._draw();
    }

    _buildCompare() {
      if (!this._tools) return;
      this._tools.replaceChildren();
      if (this._live) { this._live.remove(); this._live = null; }
      if (!this._screenshot) return;
      const button = node("button", "nsp-compare", "Compare with live screen");
      button.type = "button";
      button.addEventListener("click", () => this.compare());
      this._tools.append(button);
    }

    // Fetches the live screen (through the add-on, which holds the device's password) and shows it beside the preview.
    async compare() {
      if (!this._screenshot) return;
      if (!this._live) {
        this._live = node("figure", "nsp-figure nsp-live");
        this._liveImage = node("img", "nsp-canvas");
        this._liveImage.alt = "The panel's screen now";
        this._liveCaption = node("figcaption", "nsp-caption", "Live screen");
        this._live.append(this._liveImage, this._liveCaption);
        this._row.append(this._live);
      }
      this._liveCaption.textContent = "Live screen: loading…";
      try {
        const response = await fetch(this._screenshot, {cache: "no-store"});
        if (!response.ok) {
          let detail = `HTTP ${response.status}`;
          try { detail = (await response.json()).error || detail; } catch (_) { /* not JSON */ }
          throw new Error(detail);
        }
        const url = URL.createObjectURL(await response.blob());
        if (this._liveUrl) URL.revokeObjectURL(this._liveUrl);
        this._liveUrl = url;
        this._liveImage.src = url;
        this._liveCaption.textContent = `Live screen, ${new Date().toLocaleTimeString()}`;
      } catch (error) {
        this._liveImage.removeAttribute("src");
        this._liveCaption.textContent = `Live screen unavailable: ${error.message}`;
      }
    }

    async _draw() {
      if (!this._canvas) return;
      const token = ++this._token, board = this._board;
      if (!board) {
        this._status.textContent = "Choose the panel's board to draw the preview.";
        return;
      }
      this._status.textContent = "";
      let screen;
      try {
        screen = await screenFor(board);
      } catch (error) {
        if (token === this._token) this._status.textContent = `Preview unavailable: ${error.message}`;
        return;
      }
      if (token !== this._token) return;  // a newer draw superseded this one
      screen.reset().feed(this._payloads).advance(200);
      screen.draw(this._canvas);
      screen.events();  // what the page sent while it was built is not a tap
      this._lint = screen.lint();
      this._screen = screen;
      this._canvas.setAttribute("aria-label", `Preview of the panel's screen (${screen.width}×${screen.height})`);
      this._caption.textContent = `Preview (${screen.width}×${screen.height})`;
      this.dispatchEvent(new CustomEvent("panel-drawn", {detail: {board, width: screen.width, height: screen.height, lint: this.lint}}));
    }

    _tap(event) {
      const screen = this._screen;
      if (!screen || screen.board !== this._board) return;
      const box = this._canvas.getBoundingClientRect();
      const x = Math.round((event.clientX - box.left) * screen.width / box.width);
      const y = Math.round((event.clientY - box.top) * screen.height / box.height);
      // Shared screens: put this element's page back first, in case another element drew since.
      screen.reset().feed(this._payloads).advance(200);
      screen.events();
      const events = screen.tap(x, y);
      screen.advance(200).draw(this._canvas);
      if (events.length) this.dispatchEvent(new CustomEvent("panel-event", {detail: {events, x, y}, bubbles: true}));
    }
  }

  if (!customElements.get("nspanel-screen-preview")) customElements.define("nspanel-screen-preview", ScreenPreview);
  // A still of the page for `payloads`, scaled into `canvas` (at most maxWidth x maxHeight): the filmstrip's
  // thumbnails. Resolves with the screen's size and the firmware's lint for the page.
  async function snapshot(board, payloads, canvas, maxWidth, maxHeight) {
    const screen = await screenFor(board);
    const full = document.createElement("canvas");
    screen.reset().feed(payloads.map(String)).advance(200);
    screen.draw(full);
    screen.events();
    const lint = screen.lint();
    const scale = Math.min(maxWidth / screen.width, maxHeight / screen.height);
    canvas.width = Math.round(screen.width * scale); canvas.height = Math.round(screen.height * scale);
    const context = canvas.getContext("2d");
    context.imageSmoothingQuality = "high";
    context.drawImage(full, 0, 0, canvas.width, canvas.height);
    return {width: screen.width, height: screen.height, lint};
  }
  // Whether the firmware draws the page for `payloads`, asked of its own UI code (nothing here lists page types):
  //   "drawn"        it builds the page;
  //   "stale"        it never builds it: the screen keeps the page it showed before (after a restart, its
  //                  startup page); found by showing the page after two different pages;
  //   "startup"      it builds its startup page ("Waiting for Home Assistant") instead;
  //   "unsupported"  it shows its "<page> is not supported on this panel yet" notice instead: the frame equals
  //                  the one for a made-up card type except on the notice's rows (found from two made-up names),
  //                  and those rows show text.
  const supportCache = new Map();
  async function support(board, payloads) {
    const list = payloads.map(String), key = `${board}\n${list.join("\n")}`;
    if (!supportCache.has(key)) {
      supportCache.set(key, screenFor(board).then(screen => supportOf(screen, list)));
      supportCache.get(key).catch(() => supportCache.delete(key));
    }
    return supportCache.get(key);
  }
  function supportOf(screen, list) {
    const at = list.findLastIndex(p => p.startsWith("pageType~"));
    if (at < 0) return "drawn";
    const show = l => { screen.reset().feed(l).advance(200); screen.events(); return screen.pixels(); };
    const setup = list.slice(0, at), withType = name => list.map((p, i) => i === at ? `pageType~${name}` : p);
    const width = screen.width * 4;
    const rows = (a, b, skip) => {  // [first, last] row where a and b differ, outside the rows in `skip`
      let first = -1, last = -1;
      for (let y = 0; y < screen.height; y += 1) {
        if (skip && y >= skip[0] && y <= skip[1]) continue;
        for (let i = y * width, end = i + width; i < end; i += 1) if (a[i] !== b[i]) { if (first < 0) first = y; last = y; break; }
      }
      return first < 0 ? null : [first, last];
    };
    const startup = show([...setup, "pageType~pageStartup"]), page = show(list);
    show([...setup, "pageType~screensaver"]);
    if (rows(page, show(list))) return "stale";
    if (!rows(page, startup)) return "startup";
    const probe = show(withType("cardZq")), band = rows(probe, show(withType("cardZqZqZqZqZqZqZqZqZq")));
    if (!band) return "drawn";
    const skip = [Math.max(0, band[0] - 6), band[1] + 6];
    if (rows(page, probe, skip)) return "drawn";
    // A page the firmware draws but leaves empty also matches outside the band: the notice has text in it.
    let ink = 0;
    const bg = skip[0] * width;
    for (let i = bg; i < (skip[1] + 1) * width; i += 4) if (page[i] !== page[bg] || page[i + 1] !== page[bg + 1] || page[i + 2] !== page[bg + 2]) ink += 1;
    return ink > 20 ? "unsupported" : "drawn";
  }
  window.NSScreenPreview = {load, snapshot, support,boards: () => load().then(m => m.BOARDS), boardForScreen: (s, b) => load().then(m => m.boardForScreen(s, b))};
})();
