"use strict";
const $ = id => document.getElementById(id);
let config = null, revision, selected, selectedCard = "saver", cardTypes = [], dirty = false, yamlMode = false, preview;
// What is on disk: its text and the configuration it parses to. Saving an unchanged draft writes this text back
// as it is, so comments and formatting survive.
let saved = {yaml: "", json: ""}, saving = false, panelStatus = null;
const unsafeKeys = new Set(["__proto__", "constructor", "prototype"]);
function element(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
// Messages are shown as a toast; errors stay until dismissed.
let toastTimer;
function toast(text, {error = false, actionLabel, onAction, timeout} = {}) {
  const box = $("toast"), act = $("toast-action");
  $("toast-text").textContent = text; box.classList.toggle("error", error); box.classList.add("show");
  act.hidden = !actionLabel; act.textContent = actionLabel || "";
  act.onclick = () => { hideToast(); onAction?.(); };
  clearTimeout(toastTimer);
  const wait = timeout ?? (error ? 0 : actionLabel ? 8000 : 5000);
  if (wait) toastTimer = setTimeout(hideToast, wait);
}
// A decorative icon: hidden from screen readers, so it never becomes part of a button's name.
function mdi(name, cls = "") { const icon = element("span", undefined, `mdi mdi-${name} ${cls}`.trim()); icon.setAttribute("aria-hidden", "true"); return icon; }
function hideToast() { $("toast").classList.remove("show"); clearTimeout(toastTimer); }
function message(text, error = false) { toast(text, {error}); }
// Objects shown in the form before they exist in the draft (a missing screensaver section): they join the draft
// on the first edit, so merely opening a page never changes the configuration.
let attachOnEdit = [];
function changed() {
  for (const [parent, key, object] of attachOnEdit) if (parent[key] === undefined && Object.keys(object).length) parent[key] = object;
  updateStatus(); schedulePreview();
}
function draftJson() { return JSON.stringify(config); }
function isDirty() { return yamlMode ? $("yaml").value !== saved.yaml : draftJson() !== saved.json; }
function savedPanel(name) { try { return JSON.stringify(JSON.parse(saved.json).nspanels?.[name]); } catch (error) { return undefined; } }
// The toolbar status and the Save button follow the draft: unchanged, unsaved changes, or applying.
function updateStatus(state) {
  dirty = isDirty();
  const status = $("status"), mode = state || (saving ? "saving" : dirty ? "dirty" : "ok");
  const [icon, text] = {ok: ["check-circle-outline", "All changes applied"], dirty: ["circle-edit-outline", "Unsaved changes"],
    saving: ["progress-upload", "Applying…"], bad: ["alert-circle-outline", "Not saved"], loading: ["progress-clock", "Loading…"]}[mode];
  status.className = `status ${mode}`;
  status.firstElementChild.className = `mdi mdi-${icon}`; status.lastElementChild.textContent = text;
  const save = $("save");
  save.hidden = !(dirty || saving); save.disabled = saving;
  save.firstElementChild.className = saving ? "mdi mdi-loading spin" : "mdi mdi-content-save-outline";
  save.lastElementChild.textContent = saving ? "Applying…" : "Save and apply";
  $("reload").disabled = !dirty;
  for (const tab of $("screen-tabs").children) {
    const edited = !yamlMode && config?.nspanels && JSON.stringify(config.nspanels[tab.dataset.panel]) !== savedPanel(tab.dataset.panel);
    tab.querySelector(".edited").hidden = !edited;
  }
}
// The preview pane redraws shortly after any edit or selection change; only the newest request is shown.
let previewTimer, previewSeq = 0;
function schedulePreview(delay = 600) { clearTimeout(previewTimer); previewTimer = setTimeout(() => refreshPreview(), delay); }
async function refreshPreview() {
  if (yamlMode || !config || !selected || $("visual-wrap").hidden) return;
  const seq = ++previewSeq;
  try {
    const yaml = (await api("serialize", {config})).yaml;
    await NSPreview.show(yaml, selected, selectedCard, () => seq === previewSeq);
  } catch (error) { if (seq === previewSeq) NSPreview.error(error.message); }
}
window.refreshPreview = refreshPreview;
async function api(path, body) {
  const response = await fetch(`api/${path}`, body === undefined ? {} : {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
  return data;
}
function action(text, callback, cls) {
  const button = element("button", text, cls);
  button.type = "button";
  button.onclick = async () => {
    button.disabled = true;
    try { await callback(); } catch (error) { message(error.message, true); }
    finally { button.disabled = false; }
  };
  return button;
}
// options: values, or [value, text] pairs. onChange runs after the draft has the new value.
function field(parent, object, key, title, options, onChange) {
  const label = element("label", title);
  const input = element(options ? "select" : "input");
  const pairs = (options || []).map(entry => Array.isArray(entry) ? entry : [entry, entry]);
  for (const [value, text] of pairs) {
    const option = element("option", text); option.value = value; input.append(option);
  }
  input.value = object[key] ?? (options ? pairs[0][0] : "");
  input.onchange = () => { if (input.value === "") delete object[key]; else object[key] = input.value; changed(); onChange?.(); };
  label.append(input); parent.append(label);
}
function advanced(parent, object, title = "Advanced options (JSON)") {
  const details = element("details"), summary = element("summary", title), input = element("textarea");
  input.setAttribute("aria-label", title);
  details.append(summary, input);
  details.ontoggle = () => { if (details.open) input.value = JSON.stringify(object, null, 2); };
  details.append(action("Apply advanced options to draft", () => {
    const replacement = JSON.parse(input.value);
    if (!replacement || Array.isArray(replacement) || typeof replacement !== "object") throw new Error("Expected a JSON object.");
    if (Object.keys(replacement).some(key => unsafeKeys.has(key))) throw new Error("Reserved property name.");
    for (const key of Object.keys(object)) delete object[key];
    Object.assign(object, replacement); changed(); render();
  }));
  parent.append(details);
}
function iconButton(icon, label, callback, cls) {
  const button = action("", callback, cls ? `icon-button ${cls}` : "icon-button");
  button.append(element("span", undefined, `mdi mdi-${icon}`));
  button.firstChild.setAttribute("aria-hidden", "true");
  button.setAttribute("aria-label", label); button.title = label;
  return button;
}
// A heading with a pencil that swaps it for an input; Enter or leaving the box commits, Escape cancels.
function editableTitle(text, fallback, label, commit, level = "h2") {
  const box = element("div", undefined, "title-edit"), heading = element(level, text || fallback);
  const pencil = iconButton("pencil", label, () => {
    const input = element("input"); input.value = text || ""; input.setAttribute("aria-label", label); input.placeholder = fallback;
    let done = false;
    const finish = save => {
      if (done) return; done = true;
      if (save) { try { commit(input.value.trim()); } catch (error) { message(error.message, true); render(); } } else render();
    };
    input.onkeydown = event => { if (event.key === "Enter") finish(true); else if (event.key === "Escape") finish(false); };
    input.onblur = () => finish(true);
    box.replaceChildren(input); input.focus(); input.select();
  });
  box.append(heading, pencil);
  return box;
}
function setOrDelete(object, key, value) { if (value === "" || value === undefined || (Array.isArray(value) && !value.length)) delete object[key]; else object[key] = value; changed(); }
// A swatch that opens the browser's colour picker, plus a reset when a colour is set. Templates ("ha:...") and
// per-state maps are shown as such and kept; edit those in the Advanced box.
function colorField(value, onChange) {
  const wrap = element("div", undefined, "icon-field"), hex = EditorModel.colorHex(value);
  const choose = element("label", undefined, "icon-choose color-choose"), input = element("input"), swatch = element("span", undefined, "swatch");
  input.type = "color"; input.value = hex || "#ffffff";
  const describe = () => (hex ? input.value : value === undefined ? "Default" : typeof value === "string" ? "Template" : "Per state");
  const text = element("small", describe());
  input.setAttribute("aria-label", `Color: ${describe()}. Choose color`);
  swatch.classList.toggle("unset", !hex);
  if (hex) swatch.style.background = hex;
  input.oninput = () => { swatch.classList.remove("unset"); swatch.style.background = input.value; text.textContent = input.value; };
  input.onchange = () => onChange(EditorModel.colorValue(input.value));
  choose.append(input, swatch, text); wrap.append(choose);
  if (value !== undefined) wrap.append(iconButton("restore", "Use the default color", () => onChange(""), "icon-reset"));
  return wrap;
}
function entityField(parent, object, key, title, domains) {
  const label = element("label", title);
  label.append(EntityPicker.create({value: object[key] ?? "", domains, label: title, onChange: value => setOrDelete(object, key, value)}));
  parent.append(label);
}
// One option of a card, drawn from CARD_INFO: text, select, entity picker or a group of checkboxes.
function optionField(parent, card, spec) {
  if (spec.kind === "entity") { entityField(parent, card, spec.key, spec.label, EditorModel.domainsFor(card.type)); return; }
  if (spec.kind === "cardlink") {
    const label = element("label", spec.label);
    label.append(cardLinkSelect(config.nspanels[selected], card, card[spec.key], spec.label, value => { setOrDelete(card, spec.key, value); render(); }));
    parent.append(label); return;
  }
  if (spec.kind === "modes") {
    const group = element("fieldset", undefined, "modes"); group.append(element("legend", spec.label));
    const chosen = Array.isArray(card[spec.key]) ? card[spec.key] : [];
    for (const mode of spec.options) {
      const label = element("label", mode.replaceAll("_", " "), "check"), box = element("input");
      box.type = "checkbox"; box.checked = chosen.includes(mode);
      box.onchange = () => setOrDelete(card, spec.key, EditorModel.toggleMode(card[spec.key], mode, box.checked));
      label.prepend(box); group.append(label);
    }
    group.append(element("p", "None ticked: the modes Home Assistant reports are used.", "hint"));
    parent.append(group); return;
  }
  if (spec.kind === "select" || spec.kind === "font") {
    const label = element("label", spec.label), input = element("select");
    for (const value of ["", ...spec.options]) { const option = element("option", value || "(default)"); option.value = value; input.append(option); }
    input.value = card[spec.key] ?? ""; input.onchange = () => setOrDelete(card, spec.key, input.value);
    label.append(input); parent.append(label); return;
  }
  field(parent, card, spec.key, spec.label);
}
// A dropdown of the panel's other cards; picking one stores navigate.<card key> (the card gets a key if it has none).
function cardLinkSelect(panel, card, value, title, onChange) {
  const targets = EditorModel.linkTargets(panel, card), key = EditorModel.linkKey(value);
  const select = element("select");
  select.setAttribute("aria-label", title);
  const add = (text, val) => { const option = element("option", text); option.value = val; select.append(option); };
  add("(choose a card)", "");
  targets.forEach((target, index) => add(target.label + (target.hidden ? " (hidden card)" : ""), String(index)));
  const match = key === null ? -1 : targets.findIndex(target => target.card.key === key);
  if (key !== null && match < 0) add(`${value} (not one of this panel's cards)`, "custom");
  select.value = match >= 0 ? String(match) : key !== null ? "custom" : "";
  select.onchange = () => {
    if (select.value === "custom") return;
    if (select.value === "") { onChange("", null); return; }
    const target = targets[Number(select.value)];
    onChange(`navigate.${EditorModel.ensureKey(panel, target.card)}`, target);
  };
  return select;
}
const pendingLinks = new WeakSet();  // rows added with "Go to card" that have no target yet
// Drag handle plus up/down buttons for one entity row. Only the handle is draggable, so text in the fields stays selectable.
function reorderControls(row, list, index, onMove) {
  const box = element("div", undefined, "reorder");
  const handle = element("span", undefined, "drag-handle mdi mdi-drag");
  handle.title = "Drag to reorder"; handle.setAttribute("aria-hidden", "true"); handle.draggable = true;
  const up = iconButton("chevron-up", "Move entity up", () => onMove(index, index - 1));
  const down = iconButton("chevron-down", "Move entity down", () => onMove(index, index + 1));
  up.disabled = index === 0; down.disabled = index === list.length - 1;
  box.append(handle, up, down);
  handle.ondragstart = event => {
    event.dataTransfer.effectAllowed = "move"; event.dataTransfer.setData("text/plain", String(index));
    event.dataTransfer.setDragImage(row, 20, 20);
    row.classList.add("dragging"); row.dataset.dragFrom = String(index);
  };
  handle.ondragend = () => { row.classList.remove("dragging"); document.querySelectorAll(".drop-before,.drop-after").forEach(n => n.classList.remove("drop-before", "drop-after")); };
  row.ondragover = event => {
    if (!document.querySelector(".entity-row.dragging")) return;
    event.preventDefault();
    const box = row.getBoundingClientRect(), after = event.clientY > box.top + box.height / 2;
    row.classList.toggle("drop-after", after); row.classList.toggle("drop-before", !after);
  };
  row.ondragleave = event => { if (!row.contains(event.relatedTarget)) row.classList.remove("drop-before", "drop-after"); };
  row.ondrop = event => {
    const dragging = document.querySelector(".entity-row.dragging");
    if (!dragging) return;
    event.preventDefault();
    const after = row.classList.contains("drop-after");
    onMove(Number(dragging.dataset.dragFrom), EditorModel.dropIndex(Number(dragging.dataset.dragFrom), index, after));
  };
  return box;
}
function entities(parent, card, title = "Entities") {
  parent.append(element("h3", title));
  const list = element("div"), panel = config.nspanels[selected]; parent.append(list);
  const moveEntity = (from, to) => { if (EditorModel.moveItem(card.entities, from, to) !== from || from === to) { changed(); render(); } };
  for (const [index, entity] of (card.entities || []).entries()) {
    const row = element("div", undefined, "entity-row"), body = element("div", undefined, "entity-body"), main = element("div", undefined, "entity-main");
    const link = pendingLinks.has(entity) || EditorModel.linkKey(entity.entity) !== null;
    if (link) {
      const label = element("label", "Go to card");
      label.append(cardLinkSelect(panel, card, entity.entity, "Go to card", (value, target) => {
        if (value) pendingLinks.delete(entity);
        setOrDelete(entity, "entity", value);
        if (target && !entity.name) entity.name = target.label;
        render();
      }));
      main.append(label);
    } else entityField(main, entity, "entity", "Entity", null);
    field(main, entity, "name", "Display name");
    const look = element("div", undefined, "entity-look");
    const iconLabel = element("div", undefined, "icon-label"); iconLabel.append(element("span", "Icon"));
    iconLabel.append(IconPicker.field({value: entity.icon, label: "Icon", onChange: value => { setOrDelete(entity, "icon", value); render(); }}));
    const colorLabel = element("div", undefined, "icon-label"); colorLabel.append(element("span", "Color"));
    colorLabel.append(colorField(entity.color, value => { setOrDelete(entity, "color", value); render(); }));
    look.append(iconLabel, colorLabel); main.append(look);
    main.append(iconButton("trash-can-outline", "Remove entity", () => { card.entities.splice(index, 1); changed(); render(); }, "danger"));
    body.append(main); advanced(body, entity, "Advanced (per-state color, state filters...)");
    row.append(reorderControls(row, card.entities, index, moveEntity), body);
    list.append(row);
  }
  const buttons = element("div", undefined, "add-row");
  buttons.append(iconButton("plus", "Add entity", () => { (card.entities ||= []).push({entity: ""}); changed(); render(); }, "add"),
    iconButton("arrow-right-bold-box-outline", "Add a link to another card", () => {
      const entity = {entity: ""}; pendingLinks.add(entity); (card.entities ||= []).push(entity); changed(); render();
    }, "add"));
  parent.append(buttons);
}
function cardTab(panel, entry) {
  const label = entry.card.title || (window.CARD_INFO?.[entry.card.type]?.label ?? entry.card.type);
  const tab = action(entry.key === "hiddenCards" ? `${label} (hidden)` : label, () => { selectedCard = {key: entry.key, index: entry.index}; render(); }, "tab");
  const current = selectedCard !== "saver" && selectedCard.key === entry.key && selectedCard.index === entry.index;
  tab.setAttribute("aria-pressed", String(current));
  return tab;
}
function cardEditor(view, panel) {
  const {key, index} = selectedCard, card = panel[key][index];
  const box = element("article", undefined, "card"), head = element("div", undefined, "card-heading");
  head.append(editableTitle(card.title, card.type, "Edit card title", value => { if (value) card.title = value; else delete card.title; changed(); render(); }, "h3"));
  const controls = element("div", undefined, "actions");
  controls.append(
    iconButton("chevron-left", "Move card earlier", () => { selectedCard = {key, index: EditorModel.moveCard(panel, key, index, -1)}; changed(); render(); }),
    iconButton("chevron-right", "Move card later", () => { selectedCard = {key, index: EditorModel.moveCard(panel, key, index, 1)}; changed(); render(); }),
    iconButton("trash-can-outline", "Delete card", () => {
      if (!confirm("Remove this card from the draft?")) return;
      EditorModel.deleteCard(panel, key, index); selectedCard = {key, index: Math.max(0, index - 1)}; changed(); render();
    }, "danger"));
  head.append(controls); box.append(head);
  const hidden = element("label", "Hidden card (reached by navigation only)", "check"), checkbox = element("input");
  checkbox.type = "checkbox"; checkbox.checked = key === "hiddenCards";
  checkbox.onchange = () => { selectedCard = EditorModel.setHidden(panel, key, index, checkbox.checked); changed(); render(); };
  hidden.prepend(checkbox); box.append(hidden);
  const fields = element("div", undefined, "fields");
  const typeLabel = element("label", "Card type"), typeButton = action(CARD_INFO[card.type]?.label ?? card.type, async () => {
    const type = await CardGallery.choose(card.type, panel);
    if (type && type !== card.type) { card.type = type; changed(); render(); }
  }, "type-button");
  typeButton.setAttribute("aria-label", `Card type: ${CARD_INFO[card.type]?.label ?? card.type}. Change`);
  typeLabel.append(typeButton); fields.append(typeLabel);
  const info = CARD_INFO[card.type];
  // A card type we do not know keeps the generic fields; known types show only what they use.
  for (const spec of info ? info.fields : [{key: "key", label: "Navigation key", kind: "text"}, {key: "entity", label: "Main entity", kind: "entity"}]) optionField(fields, card, spec);
  box.append(fields);
  if (!info || info.entityList) entities(box, card, info?.listLabel || "Entities");
  advanced(box, card, "Advanced (all card options as JSON)");
  view.append(box);
}
function saverEditor(view, panel) {
  const screen = element("article", undefined, "card"), saver = panel.screensaver ?? {};
  if (!panel.screensaver) attachOnEdit.push([panel, "screensaver", saver]);
  screen.append(element("h3", "Screensaver"));
  const fields = element("div", undefined, "fields");
  field(fields, saver, "type", "Screensaver style", ["screensaver", "screensaver2", "screensaver3"]);
  screen.append(fields);
  // What the panel does when it has been idle: show the screensaver, or go back to a chosen card.
  const idle = element("fieldset", undefined, "idle"); idle.append(element("legend", "When the panel is idle"));
  const off = element("label", "No screensaver: return to the default card instead", "check"), offBox = element("input");
  offBox.type = "checkbox"; offBox.checked = saver.disable === true;
  offBox.onchange = () => { setOrDelete(saver, "disable", offBox.checked ? true : ""); render(); };
  off.prepend(offBox); idle.append(off);
  const seconds = element("label", "Idle time before this happens (seconds, 0 = never)"), secondsInput = element("input");
  secondsInput.type = "number"; secondsInput.min = "0"; secondsInput.step = "1"; secondsInput.value = panel.sleepTimeout ?? "";
  secondsInput.placeholder = "20";
  secondsInput.onchange = () => { const n = Math.floor(Number(secondsInput.value)); setOrDelete(panel, "sleepTimeout", secondsInput.value === "" || !(n >= 0) ? "" : n); };
  seconds.append(secondsInput); idle.append(seconds);
  const home = element("label", "Default card");
  home.append(cardLinkSelect(panel, null, panel.defaultCard, "Default card", value => { setOrDelete(panel, "defaultCard", value); render(); }));
  idle.append(home);
  idle.append(element("p", offBox.checked ? "After the idle time the panel dims and returns to the default card. Touching it wakes it." : "After the idle time the panel dims and shows the screensaver. The default card is where tapping the screensaver leads.", "hint"));
  screen.append(idle); entities(screen, saver, "Weather and status entities");
  advanced(screen, saver, "Advanced (all screensaver options as JSON)"); view.append(screen);
}
const BUTTON_MODES = [["relay", "Toggles its own relay"], ["actions", "Runs Home Assistant actions"], ["off", "Does nothing"]];
const GESTURE_LABELS = {single: "Single press", double: "Double press", triple: "Triple press", hold: "Hold"};
// The panel's two physical buttons. The add-on sets Tasmota up to match and calls the Home Assistant services.
function buttonsEditor(view, panel) {
  const details = element("details", undefined, "panel-buttons");
  details.open = !!panel.buttons;
  details.append(element("summary", "Physical buttons"));
  details.append(element("p", "The two buttons on the panel. The add-on configures the panel's firmware (Tasmota) to match when it connects.", "hint"));
  for (const [side, title] of [["left", "Left button"], ["right", "Right button"]]) {
    const box = element("fieldset", undefined, "button-box"); box.append(element("legend", title));
    const mode = element("label", "When pressed"), select = element("select");
    for (const [value, label] of BUTTON_MODES) { const o = element("option", label); o.value = value; select.append(o); }
    select.value = EditorModel.buttonMode(panel, side);
    select.setAttribute("aria-label", `${title} mode`);
    select.onchange = () => { EditorModel.setButtonMode(panel, side, select.value); changed(); render(); };
    mode.append(select); box.append(mode);
    if (select.value === "actions") for (const gesture of EditorModel.GESTURES) {
      const current = EditorModel.buttonAction(panel, side, gesture), row = element("div", undefined, "gesture-row");
      row.append(element("strong", GESTURE_LABELS[gesture]));
      const service = element("label", "Service"), input = element("input"), list = element("datalist");
      list.id = `services-${side}-${gesture}`; input.setAttribute("list", list.id); input.value = current.service; input.placeholder = "e.g. scene.turn_on";
      const suggest = entityId => {
        list.replaceChildren();
        for (const name of EditorModel.servicesFor(entityId)) { const o = element("option"); o.value = name; list.append(o); }
      };
      suggest(current.entity);
      input.onchange = () => { EditorModel.setButtonAction(panel, side, gesture, {service: input.value.trim()}); changed(); };
      service.append(input, list);
      // Updated in place: re-rendering here would remove the picker while it still has focus.
      const entity = element("label", "Entity");
      entity.append(EntityPicker.create({value: current.entity, domains: null, label: `${title} ${GESTURE_LABELS[gesture]} entity`,
        onChange: value => {
          EditorModel.setButtonAction(panel, side, gesture, {entity: value}); changed();
          input.value = EditorModel.buttonAction(panel, side, gesture).service; suggest(value);
        }}));
      const data = element("label", "Extra data (JSON, optional)"), dataInput = element("input");
      dataInput.value = Object.keys(current.data).length ? JSON.stringify(current.data) : "";
      dataInput.onchange = () => {
        try {
          const value = dataInput.value.trim() ? JSON.parse(dataInput.value) : {};
          if (!value || Array.isArray(value) || typeof value !== "object") throw new Error("Expected a JSON object.");
          if (Object.keys(value).some(key => unsafeKeys.has(key))) throw new Error("Reserved property name.");
          dataInput.removeAttribute("aria-invalid"); EditorModel.setButtonAction(panel, side, gesture, {data: value}); changed();
        } catch (error) { dataInput.setAttribute("aria-invalid", "true"); message(`${title} ${GESTURE_LABELS[gesture]}: ${error.message}`, true); }
      };
      data.append(dataInput); row.append(entity, service, data); box.append(row);
    }
    details.append(box);
  }
  view.append(details);
}
// The screen's settings (name, model, time and language, buttons, connection) live in a side sheet.
const MODEL_LABELS = {"eu": "NSPanel EU", "us-p": "NSPanel US portrait", "us-l": "NSPanel US landscape", "custom": "Own firmware"};
function modelIcon(panel) { return EditorModel.isCustomModel(panel) ? "monitor" : panel?.model === "us-p" ? "cellphone" : "tablet"; }
function panelState(name) {
  if (!panelStatus) return null;  // unknown: the backend is not running yet
  const entry = panelStatus[name];
  return entry && entry.heardSecondsAgo !== null ? {online: true, ...entry} : {online: false, ...(entry || {})};
}
function ago(seconds) {
  if (seconds < 90) return "just now";
  if (seconds < 5400) return `${Math.round(seconds / 60)} min ago`;
  if (seconds < 129600) return `${Math.round(seconds / 3600)} h ago`;
  return `${Math.round(seconds / 86400)} days ago`;
}
function section(parent, title) { const box = element("section"); if (title) box.append(element("h3", title)); parent.append(box); return box; }
const openSections = new Set();
function folded(parent, title, key) {
  const details = element("details", undefined, "exp"); details.open = openSections.has(key);
  details.ontoggle = () => { if (details.open) openSections.add(key); else openSections.delete(key); };
  details.append(element("summary", title)); parent.append(details); return details;
}
function renderSettings() {
  const body = $("settings-body"), panel = config?.nspanels?.[selected];
  body.replaceChildren();
  if (!panel) return;
  $("settings-title").textContent = `${selected} settings`;
  const about = section(body, "Device"), facts = element("dl", undefined, "facts"), state = panelState(selected), device = state?.device;
  const fact = (term, value) => { facts.append(element("dt", term), element("dd", value)); };
  fact("Model", MODEL_LABELS[panel.model] || panel.model || "NSPanel US portrait");
  if (device) {
    fact("Device", [device.device, device.firmware].filter(Boolean).join(" "));
    if (device.screen) fact("Screen", device.screen.replace("x", " × "));
    if (device.board) fact("Board", device.board);
    if (device.caps?.length) fact("Can do", device.caps.join(", "));
  }
  fact("Last heard", !state ? "unknown (the add-on is still starting)" : state.online ? ago(state.heardSecondsAgo) : "not since the add-on started");
  about.append(facts);
  const general = section(body, "Screen");
  const name = element("label", "Screen name"), nameInput = element("input");
  nameInput.value = selected; nameInput.autocomplete = "off"; nameInput.spellcheck = false;
  nameInput.onchange = () => {
    const value = nameInput.value.trim();
    if (value === selected) return;
    const problem = EditorModel.validPanelName(value, config.nspanels);
    if (problem) { nameInput.setAttribute("aria-invalid", "true"); message(problem, true); return; }
    const topicsChanged = EditorModel.renamePanel(config, selected, value); selected = value; changed(); render();
    if (topicsChanged) message(`Renamed. The MQTT topics now use "${value}" (tele/${value}/RESULT, cmnd/${value}/CustomSend): update the panel device to match, or set custom topics under Connection.`);
  };
  name.append(nameInput); general.append(name);
  const fields = element("div", undefined, "fields");
  field(fields, panel, "model", "Panel model", EditorModel.PANEL_MODELS, () => render());
  if (!EditorModel.isCustomModel(panel)) field(fields, panel, "updateMode", "TFT firmware updates", ["auto-notify", "manual", "auto"]);
  general.append(fields);
  const time = section(body, "Time and language"), timeFields = element("div", undefined, "fields");
  for (const [key, title] of [["locale", "Locale"], ["timeZone", "Time zone"], ["timeFormat", "Time format"], ["dateFormat", "Date format"]]) field(timeFields, panel, key, title);
  time.append(timeFields);
  if (!EditorModel.isCustomModel(panel)) buttonsEditor(section(body), panel);
  const more = section(body);
  const connection = folded(more, "Connection", "connection"), topics = element("div", undefined, "fields");
  for (const [key, title] of [["panelRecvTopic", "Receive topic"], ["panelSendTopic", "Send topic"]]) field(topics, panel, key, title);
  connection.append(topics);
  advanced(more, panel, "All screen options (JSON)");
  const remove = section(body);
  remove.append(action("Remove screen", () => {
    if (!confirm(`Remove ${selected} from the draft? It is gone once you save.`)) return;
    delete config.nspanels[selected]; selected = undefined; $("settings-sheet").close(); changed(); render();
  }, "btn danger"));
}
function openSettings() { renderSettings(); if (!$("settings-sheet").open) $("settings-sheet").showModal(); }
$("settings-close").onclick = () => $("settings-sheet").close();
$("settings-sheet").addEventListener("click", event => { if (event.target === $("settings-sheet")) $("settings-sheet").close(); });

function renderTabs(names) {
  const tabs = $("screen-tabs"); tabs.replaceChildren();
  for (const name of names) {
    const panel = config.nspanels[name], tab = element("button", undefined, "tab"), state = panelState(name);
    tab.type = "button"; tab.dataset.panel = name; tab.id = `screen-tab-${names.indexOf(name)}`;
    tab.setAttribute("role", "tab"); tab.setAttribute("aria-selected", String(name === selected)); tab.tabIndex = name === selected ? 0 : -1;
    const icon = mdi(modelIcon(panel));
    tab.append(icon, element("span", name));
    if (state && !state.online) {
      const off = element("span", undefined, "off"); off.title = "Not heard from since the add-on started"; tab.append(off);
      tab.setAttribute("aria-description", "not heard from since the add-on started");
    }
    const edited = element("span", undefined, "edited"); edited.title = "Unsaved changes"; edited.hidden = true; tab.append(edited);
    tab.onclick = () => selectPanel(name);
    tabs.append(tab);
  }
}
// Arrow keys move between screen tabs, as in any tab list.
$("screen-tabs").addEventListener("keydown", event => {
  const tabs = [...$("screen-tabs").children], at = tabs.indexOf(document.activeElement);
  if (at < 0 || !["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
  const next = {ArrowLeft: at - 1, ArrowRight: at + 1, Home: 0, End: tabs.length - 1}[event.key];
  const target = tabs[(next + tabs.length) % tabs.length];
  event.preventDefault(); selectPanel(target.dataset.panel); $("screen-tabs").querySelector("[aria-selected=true]")?.focus();
});
function firstPage(panel) {
  const cards = EditorModel.cardList(panel), first = cards.find(entry => entry.key === "cards") || cards[0];
  return first ? {key: first.key, index: first.index} : "saver";
}
function selectPanel(name) {
  if (yamlMode) return;
  selected = name; selectedCard = firstPage(config.nspanels[name]); render();
}
function renderScreenbar(panel) {
  const bar = $("screenbar"); bar.replaceChildren();
  if (!panel) return;
  const state = panelState(selected), device = state?.device;
  bar.append(element("strong", selected), element("span", device ? [device.device, device.firmware].filter(Boolean).join(" ") : MODEL_LABELS[panel.model] || panel.model || "NSPanel"));
  if (device?.screen) bar.append(element("span", device.screen.replace("x", " × ")));
  if (state) {
    const pill = element("span", undefined, "pill"), dot = element("span", undefined, state.online ? "dot" : "dot off");
    pill.append(dot, state.online ? `Connected, heard ${ago(state.heardSecondsAgo)}` : "Not heard from since the add-on started");
    bar.append(pill);
  }
  bar.append(element("span", undefined, "grow"));
  const show = element("button", undefined, "btn show-narrow"); show.type = "button";
  show.append(mdi("eye-outline"), "Preview");
  show.onclick = () => { $("preview-pane").classList.toggle("sheeted"); refreshPreview(); };
  const settings = element("button", undefined, "btn"); settings.type = "button";
  settings.append(mdi("cog-outline"), "Screen settings");
  settings.onclick = openSettings;
  bar.append(show, settings);
}
function renderPanel(view, panel) {
  const cards = EditorModel.cardList(panel), strip = element("div", undefined, "strip");
  if (selectedCard !== "saver" && !(panel[selectedCard?.key] || [])[selectedCard?.index]) selectedCard = firstPage(panel);
  for (const entry of cards) strip.append(cardTab(panel, entry));
  strip.append(iconButton("plus", "Add card", async () => {
    const type = await CardGallery.choose(null, panel);
    if (!type) return;
    selectedCard = EditorModel.addCard(panel, type, CARD_INFO[type]?.label ?? "New card"); changed(); render();
  }, "add"));
  const saver = action("Screensaver", () => { selectedCard = "saver"; render(); }, "tab saver-tab");
  saver.setAttribute("aria-pressed", String(selectedCard === "saver")); strip.append(saver);
  $("screenbar").append(strip);
  if (!cards.length && selectedCard === "saver") {
    const empty = element("div", undefined, "card empty"), icon = mdi("view-carousel-outline");
    empty.append(icon, element("b", "No pages yet"), element("p", "Press + above to add the first page this screen shows."));
    view.append(empty);
  }
  if (selectedCard === "saver") saverEditor(view, panel);
  else cardEditor(view, panel);
}
function render() {
  schedulePreview(200);
  attachOnEdit = [];
  const view = $("visual"); view.replaceChildren();
  if (!config || !config.nspanels || Array.isArray(config.nspanels) || typeof config.nspanels !== "object") {
    $("screen-tabs").replaceChildren(); renderScreenbar(null);
    view.append(element("p", "Use the YAML editor or import a configuration to get started.")); updateStatus(); return;
  }
  const names = Object.keys(config.nspanels);
  if (!Object.hasOwn(config.nspanels, selected)) { selected = names[0]; selectedCard = selected ? firstPage(config.nspanels[selected]) : "saver"; }
  renderTabs(names);
  const panel = config.nspanels[selected];
  renderScreenbar(panel && typeof panel === "object" && !Array.isArray(panel) ? panel : null);
  $("visual-wrap").classList.toggle("portrait-screen", panel?.model === "us-p" || (!panel?.model && !EditorModel.isCustomModel(panel)));
  if (!selected) {
    const empty = element("div", undefined, "card empty"), icon = mdi("monitor-dashboard");
    empty.append(icon, element("b", "No screens yet"), element("p", "Add a screen with + in the toolbar, or import your existing configuration from the ⋮ menu."));
    view.append(empty); updateStatus(); return;
  }
  if (!panel || typeof panel !== "object" || Array.isArray(panel)) { view.append(element("p", "Invalid screen. Fix it in the YAML editor.")); updateStatus(); return; }
  renderPanel(view, panel);
  if ($("settings-sheet").open) renderSettings();
  updateStatus();
}
// The YAML of the draft. Unchanged, it is the file exactly as it was loaded.
async function draftYaml() {
  if (yamlMode) return $("yaml").value;
  if (draftJson() === saved.json) return saved.yaml;
  return (await api("serialize", {config})).yaml;
}
function showTab(name) {
  $("visual-wrap").hidden = name !== "visual"; $("screenbar").hidden = name !== "visual"; $("yaml-view").hidden = name !== "yaml";
  $("yaml-tab").disabled = name === "yaml";
}
async function visualMode() {
  if (yamlMode) config = (await api("parse", {yaml: $("yaml").value})).config;
  yamlMode = false; showTab("visual"); render();
}
async function loadStatus() {
  try { panelStatus = (await api("status")).panels || {}; } catch (error) { panelStatus = null; }
}
async function load() {
  updateStatus("loading");
  const [data] = await Promise.all([api("config"), loadStatus()]);
  revision = data.revision; cardTypes = data.cardTypes;
  saved = {yaml: data.yaml, json: ""};
  $("yaml").value = data.yaml; yamlMode = true;
  try {
    config = (await api("parse", {yaml: data.yaml})).config; saved.json = draftJson();
    selected = undefined; await visualMode();
  } catch (error) {
    showTab("yaml"); updateStatus();
    message(`Configuration needs repair: ${error.message}`, true); return;
  }
}
// Panel status changes slowly: refresh it every minute while the editor is open.
setInterval(async () => { if (document.hidden || yamlMode || !config) return; await loadStatus(); if (!yamlMode) { renderTabs(Object.keys(config.nspanels || {})); renderScreenbarOnly(); updateStatus(); } }, 60000);
function renderScreenbarOnly() {
  const strip = $("screenbar").querySelector(".strip"), panel = config?.nspanels?.[selected];
  renderScreenbar(panel); if (strip) $("screenbar").append(strip);
}
function bind(id, fn) { $(id).onclick = async () => { closeMenu(); try { await fn(); } catch (error) { message(error.message, true); } }; }
bind("visual-tab", visualMode);
bind("yaml-tab", async () => {
  $("yaml").value = await draftYaml(); yamlMode = true; showTab("yaml"); updateStatus();
});
$("yaml").oninput = () => updateStatus();
bind("reload", async () => { if (!dirty || confirm("Discard all unsaved changes?")) { await load(); toast("Changes discarded."); } });
// The line a YAML error points at, selected in the YAML editor.
function showErrorLine(text) {
  const match = /line (\d+)/i.exec(text);
  if (!match || !yamlMode) return;
  const lines = $("yaml").value.split("\n"), line = Math.min(Number(match[1]), lines.length) - 1;
  const start = lines.slice(0, line).join("\n").length + (line ? 1 : 0);
  $("yaml").focus(); $("yaml").setSelectionRange(start, start + lines[line].length);
}
async function save() {
  if (saving) return;
  saving = true; updateStatus();
  try {
    const yaml = await draftYaml();
    const data = await api("config", {yaml, revision}); revision = data.revision;
    saved = {yaml, json: yamlMode ? "" : draftJson()};
    if (yamlMode) { try { saved.json = JSON.stringify((await api("parse", {yaml})).config); } catch (error) { /* stays YAML only */ } }
    saving = false; updateStatus();
    toast("Saved. The panel backend will reload. Previous configuration: panels.yaml.bak.");
  } catch (error) {
    saving = false; updateStatus("bad"); $("save").hidden = false;
    toast(`Not saved: ${error.message}`, {error: true}); showErrorLine(error.message);
  }
}
$("save").onclick = save;
bind("export", async () => {
  const url = URL.createObjectURL(new Blob([await draftYaml()], {type: "text/yaml"}));
  const link = element("a"); link.href = url; link.download = "panels.yaml"; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
});
// The ⋮ menu.
function closeMenu() { $("menu").classList.remove("open"); $("menu-button").setAttribute("aria-expanded", "false"); }
$("menu-button").onclick = event => {
  event.stopPropagation();
  const open = !$("menu").classList.contains("open");
  $("menu").classList.toggle("open", open); $("menu-button").setAttribute("aria-expanded", String(open));
  if (open) $("menu-list").querySelector("button:not(:disabled)")?.focus();
};
document.addEventListener("click", event => { if (!$("menu").contains(event.target)) closeMenu(); });
$("menu-list").addEventListener("keydown", event => {
  const items = [...$("menu-list").querySelectorAll("button:not(:disabled)")], at = items.indexOf(document.activeElement);
  if (event.key === "Escape") { closeMenu(); $("menu-button").focus(); event.preventDefault(); }
  else if (event.key === "ArrowDown" || event.key === "ArrowUp") { items[(at + (event.key === "ArrowDown" ? 1 : -1) + items.length) % items.length]?.focus(); event.preventDefault(); }
});
// Keyboard shortcuts (also listed in the ⋮ menu).
const SHORTCUTS = [["Ctrl S", "Save and apply"], ["← →", "Next or previous screen tab, when a tab has focus"], ["Esc", "Close a dialog, menu or the preview"]];
bind("shortcuts-open", () => {
  const list = $("shortcut-list"); list.replaceChildren();
  for (const [keys, what] of SHORTCUTS) { const dt = element("dt", what), dd = element("dd"); dd.append(element("kbd", keys)); list.append(dt, dd); }
  $("shortcuts-dialog").showModal();
});
$("shortcuts-close").onclick = () => $("shortcuts-dialog").close();
document.addEventListener("keydown", event => {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") { event.preventDefault(); if (dirty) save(); }
  else if (event.key === "Escape" && $("preview-pane").classList.contains("sheeted")) $("preview-pane").classList.remove("sheeted");
});
// Add a screen.
for (const [value, text] of EditorModel.PANEL_MODELS) { const option = element("option", text); option.value = value; $("new-panel-model").append(option); }
bind("add-panel", async () => {
  await visualMode(); $("new-panel-name").value = ""; $("new-panel-error").textContent = ""; $("new-panel-model").value = "us-p";
  $("new-panel-dialog").showModal(); $("new-panel-name").focus();
});
$("new-panel-cancel").onclick = () => $("new-panel-dialog").close();
$("new-panel-form").onsubmit = event => {
  event.preventDefault();
  const name = $("new-panel-name").value.trim(), problem = EditorModel.validPanelName(name, config?.nspanels);
  if (problem) { $("new-panel-error").textContent = problem; return; }
  const panel = EditorModel.newPanel(name); panel.model = $("new-panel-model").value;
  (config.nspanels ||= {})[name] = panel;
  selected = name; selectedCard = "saver"; $("new-panel-dialog").close(); changed(); render();
};
function clearPreview() { preview = null; $("import-result").textContent = ""; $("import-merge").hidden = true; $("import-replace").hidden = true; }
bind("import-open", () => { clearPreview(); $("import-dialog").showModal(); });
bind("import-cancel", () => $("import-dialog").close());
$("import-yaml").oninput = clearPreview;
$("file").onchange = async event => {
  const file = event.target.files[0]; if (!file) return; clearPreview();
  if (file.size > 1024 * 1024) { $("import-result").textContent = "File exceeds 1 MiB."; return; }
  $("import-yaml").value = await file.text();
};
bind("preview-import", async () => {
  clearPreview();
  try {
    preview = await api("import", {yaml: $("import-yaml").value});
    $("import-result").textContent = `${preview.format}: ${Object.keys(preview.config.nspanels || {}).join(", ")}\n${preview.warnings.join("\n")}\n${preview.errors.map(e => `Fix before saving: ${e}`).join("\n")}`;
    $("import-merge").hidden = false; $("import-replace").hidden = false;
  } catch (error) { $("import-result").textContent = error.message; }
});
async function applyImport(merge) {
  if (!preview) return;
  let next = structuredClone(preview.config);
  if (merge) {
    const existing = yamlMode ? (await api("parse", {yaml: $("yaml").value})).config : config;
    const collisions = Object.keys(next.nspanels).filter(name => Object.hasOwn(existing.nspanels || {}, name));
    if (collisions.length) throw new Error(`Panel names already exist: ${collisions.join(", ")}. Rename them in the import YAML or replace the draft.`);
    next = {...existing, nspanels: {...existing.nspanels, ...next.nspanels}};
  } else if (!confirm("Replace the entire draft, including connection settings, with this import?")) return;
  config = next; $("yaml").value = (await api("serialize", {config})).yaml; yamlMode = true;
  // Keep migration errors editable without requiring the visual form to understand invalid values.
  showTab("yaml");
  updateStatus(); $("import-dialog").close(); message("Import added to draft. Review YAML and migration warnings before saving.");
}
for (const [id, merge] of [["import-merge", true], ["import-replace", false]]) {
  bind(id, async () => {
    try { await applyImport(merge); }
    catch (error) { $("import-result").textContent = error.message; }
  });
}
$("toast-close").onclick = hideToast;
window.addEventListener("beforeunload", event => { if (dirty) { event.preventDefault(); event.returnValue = ""; } });
load().catch(error => { updateStatus("bad"); message(error.message, true); });
