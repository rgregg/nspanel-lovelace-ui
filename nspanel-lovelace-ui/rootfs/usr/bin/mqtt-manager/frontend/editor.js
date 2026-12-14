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
// Undo: every change to the draft records the state before it (with what was selected then).
let history = EditorModel.createHistory(), lastState = {json: "", selected: undefined, selectedCard: "saver"};
const snapshot = () => ({json: draftJson(), selected, selectedCard});
function changed() {
  for (const [parent, key, object] of attachOnEdit) if (parent[key] === undefined && Object.keys(object).length) parent[key] = object;
  const now = draftJson();
  if (!yamlMode && now !== lastState.json) { EditorModel.record(history, lastState); lastState = snapshot(); }
  updateStatus(); schedulePreview();
}
function restore(state) {
  config = JSON.parse(state.json); selected = state.selected; selectedCard = state.selectedCard; lastState = state;
  render(); updateStatus();
}
function undo() {
  if (yamlMode) return;
  const state = EditorModel.stepBack(history, snapshot());
  if (state) { restore(state); toast("Undone.", {actionLabel: "Redo", onAction: redo}); }
}
function redo() {
  if (yamlMode) return;
  const state = EditorModel.stepForward(history, snapshot());
  if (state) { restore(state); toast("Redone."); }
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
  if (spec.kind === "entity") { entityField(parent, card, spec.key, spec.label, spec.domains || EditorModel.domainsFor(card.type)); return; }
  if (spec.kind === "number") {
    const label = element("label", spec.label), input = element("input");
    input.type = "number"; input.min = "0"; input.placeholder = spec.placeholder || ""; input.value = card[spec.key] ?? "";
    input.onchange = () => { if (input.value === "") delete card[spec.key]; else card[spec.key] = Number(input.value); changed(); };
    label.append(input); parent.append(label); return;
  }
  if (spec.kind === "doorbellTest") {  // shows the saved page on the running screen, as if the doorbell rang
    parent.append(action(spec.label, async () => { await api("doorbell-test", {panel: selected}); message("Rang the doorbell page on the screen."); }, "btn"));
    return;
  }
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
// Entity rows, as in Home Assistant: a state badge, the name, the entity id and its state. A row opens in
// place to edit the entity, name, icon, colour and every other option (JSON); its handle drags it.
const openRows = new WeakSet();  // entity rows shown open (kept across redraws)
let entityInfo = new Map();      // entity_id -> {name, state, unit, icon, domain}, from Home Assistant
let entitiesLoaded = false;
async function loadEntityInfo() {
  const list = await EntityPicker.loadEntities(false);
  entityInfo = new Map(list.map(e => [e.entity_id, e])); entitiesLoaded = list.length > 0;
}
var DOMAIN_ICONS = {light: "lightbulb", switch: "toggle-switch-variant", sensor: "eye", binary_sensor: "checkbox-blank-circle-outline", climate: "thermostat",
  cover: "window-shutter", fan: "fan", lock: "lock", media_player: "cast", scene: "palette", script: "script-text-outline", automation: "robot",
  input_boolean: "toggle-switch-outline", input_number: "ray-vertex", input_select: "format-list-bulleted", button: "gesture-tap-button",
  input_button: "gesture-tap-button", person: "account", sun: "white-balance-sunny", weather: "weather-partly-cloudy", vacuum: "robot-vacuum",
  alarm_control_panel: "shield-home", camera: "video", timer: "timer-outline", number: "ray-vertex", select: "format-list-bulleted", update: "package-up"};
const ON_STATES = new Set(["on", "open", "home", "playing", "unlocked", "heat", "cool", "heat_cool", "auto", "armed_home", "armed_away", "cleaning"]);
// Values that are not Home Assistant entities: links to other pages, empty slots, text items and templates.
function specialEntity(id) { return !id || /^(navigate|iText|delete|itext)\b/.test(id) || /[{}:]/.test(id) || !/^[a-z_]+\.[\w-]+$/.test(id); }
function rowFacts(panel, entity) {
  const id = entity.entity || "", info = entityInfo.get(id), link = EditorModel.linkKey(id);
  if (link !== null || pendingLinks.has(entity)) {
    const target = EditorModel.cardList(panel).find(e => e.card.key === link);
    return {icon: "arrow-right-bold-box-outline", name: entity.name || (target ? pageTitle(target.card) : "Link"), sub: target ? `Opens ${pageTitle(target.card)}` : link ? `Opens ${link} (not a page of this screen)` : "Choose the page it opens", state: "", link: true};
  }
  const named = EditorModel.iconName(entity.icon) || EditorModel.iconName(info?.icon) || DOMAIN_ICONS[id.split(".")[0]] || "help-circle-outline";
  const missing = entitiesLoaded && id && !specialEntity(id) && !info;
  return {icon: missing ? "alert-circle-outline" : named, name: entity.name || info?.name || id || "New entity", sub: id || "No entity chosen",
    state: info ? `${info.state}${info.unit ? ` ${info.unit}` : ""}` : "", on: ON_STATES.has(info?.state), missing};
}
function dragRow(row, handle, list, index, onMove) {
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
    onMove(Number(dragging.dataset.dragFrom), EditorModel.dropIndex(Number(dragging.dataset.dragFrom), index, row.classList.contains("drop-after")));
  };
}
let searchFor = null;  // the entity list whose inline search is open
// Options for other kinds of rows (cardData items and alert rules): `key` is the list's key in `card`, `noun`
// names a row in labels, `facts(item)` describes a row and `fields(more, item)` fills an open one.
function entities(parent, card, title = "Entities", {slots = true, key = "entities", noun = "entity", facts: factsOf, fields: fieldsOf, domains, adds} = {}) {
  const panel = config.nspanels[selected], list = card[key] || [];
  const head = element("div", undefined, "section-title"), count = element("span", undefined, "count");
  head.append(element("h3", title), element("span", undefined, "grow"), count); parent.append(head);
  const warn = element("div", undefined, "inline-warn"); warn.hidden = true; parent.append(warn);
  if (slots) NSPreview.slots?.(panel.model, card.type).then(places => {
    const used = list.filter(e => e.entity !== "delete").length;
    count.textContent = places ? `${list.length} of ${places} places` : `${list.length} ${list.length === 1 ? "entity" : "entities"}`;
    if (places && list.length > places) {
      warn.replaceChildren(mdi("alert-outline"), element("span", `This page has ${places} places on the ${MODEL_LABELS[panel.model] || "panel"} screen: the last ${list.length - places} are not shown.`));
      warn.hidden = false;
    }
    count.dataset.used = used;
  });
  const rows = element("div", undefined, "list"); rows.setAttribute("role", "list"); parent.append(rows);
  const moveEntity = (from, to) => { if (EditorModel.moveItem(card[key], from, to) !== from || from === to) { changed(); render(); } };
  for (const [index, entity] of list.entries()) {
    const facts = factsOf ? factsOf(entity) : rowFacts(panel, entity), open = openRows.has(entity);
    const row = element("div", undefined, `entity-row erow${open ? " open" : ""}`); row.setAttribute("role", "listitem");
    const line = element("div", undefined, "eline"); line.tabIndex = 0; line.setAttribute("role", "button");
    line.setAttribute("aria-expanded", String(open)); line.setAttribute("aria-label", `${facts.name}, ${facts.sub}${facts.state ? `, ${facts.state}` : ""}. ${open ? "Close" : "Edit"}`);
    const handle = element("span", undefined, "drag-handle mdi mdi-drag-vertical"); handle.title = "Drag to reorder"; handle.setAttribute("aria-hidden", "true"); handle.draggable = true;
    const badge = element("span", undefined, `badge${facts.on ? " on" : ""}${facts.missing ? " bad" : ""}${facts.link ? " link" : ""}${facts.level ? ` ${facts.level}` : ""}`); badge.append(mdi(facts.icon));
    const text = element("div", undefined, "etext"); text.append(element("div", facts.name), element("div", facts.sub, "s"));
    line.append(handle, badge, text, element("span", facts.state, `estate${facts.level ? ` ${facts.level}` : ""}`), mdi(open ? "chevron-up" : "chevron-down", "chev"));
    const toggle = () => { if (openRows.has(entity)) openRows.delete(entity); else openRows.add(entity); render(); };
    line.onclick = event => { if (event.target !== handle) toggle(); };
    line.onkeydown = event => { if ((event.key === "Enter" || event.key === " ") && event.target === line) { event.preventDefault(); toggle(); } };
    dragRow(row, handle, card[key], index, moveEntity);
    row.append(line);
    if (facts.missing) row.append(element("p", `${entity.entity} is not in Home Assistant. Check the entity id, or choose another.`, "err row-err"));
    if (open) {
      const more = element("div", undefined, "emore");
      if (fieldsOf) fieldsOf(more, entity);
      else if (facts.link) {
        const label = element("label", "Opens page");
        label.append(cardLinkSelect(panel, card, entity.entity, "Opens page", (value, target) => {
          if (value) pendingLinks.delete(entity);
          setOrDelete(entity, "entity", value);
          if (target && !entity.name) entity.name = target.label;
          render();
        }));
        more.append(label);
      } else entityField(more, entity, "entity", "Entity", EditorModel.domainsFor(card.type));
      if (!fieldsOf) {
      field(more, entity, "name", "Display name");
      const iconLabel = element("div", undefined, "icon-label"); iconLabel.append(element("span", "Icon"));
      iconLabel.append(IconPicker.field({value: entity.icon, label: "Icon", onChange: value => { setOrDelete(entity, "icon", value); render(); }}));
      const colorLabel = element("div", undefined, "icon-label"); colorLabel.append(element("span", "Color"));
      colorLabel.append(colorField(entity.color, value => { setOrDelete(entity, "color", value); render(); }));
      more.append(iconLabel, colorLabel);
      const extra = element("div", undefined, "wide"); advanced(extra, entity, "Advanced (per-state color, state filters...)"); more.append(extra);
      }
      const actions = element("div", undefined, "actions");
      const up = iconButton("arrow-up", `Move ${noun} up`, () => moveEntity(index, index - 1)), down = iconButton("arrow-down", `Move ${noun} down`, () => moveEntity(index, index + 1));
      up.disabled = index === 0; down.disabled = index === list.length - 1;
      const remove = action("Remove", () => { card[key].splice(index, 1); changed(); render(); toast(`${facts.name} removed.`, {actionLabel: "Undo", onAction: undo}); }, "btn danger");
      remove.setAttribute("aria-label", `Remove ${noun}`);
      actions.append(up, down, remove); more.append(actions); row.append(more);
    }
    rows.append(row);
  }
  // Add: an inline search of Home Assistant's entities (Enter adds the highlighted one, and stays open for the next).
  const adder = element("div", undefined, "adder");
  if (searchFor === card) {
    const box = element("div", undefined, "search");
    let added = false;  // one entity per search box: the redraw that follows makes a fresh one
    const picker = EntityPicker.create({value: "", domains: domains !== undefined ? domains : EditorModel.domainsFor(card.type), label: "Search entities to add", listOnFocus: false, onChange: value => {
      if (!value.trim() || added) return;
      added = true;
      (card[key] ||= []).push(adds ? adds(value.trim()) : {entity: value.trim()}); changed(); render();
      const next = document.querySelector(".adder .picker input"); next?.focus();
    }});
    const input = picker.querySelector("input");
    input.addEventListener("keydown", event => { if (event.key === "Escape" && picker.querySelector(".picker-list").hidden) { searchFor = null; render(); } });
    box.append(mdi("magnify", "search-icon"), picker);
    const linkInstead = element("button", undefined, "btn"); linkInstead.type = "button"; linkInstead.append(mdi("arrow-right-bold-box-outline"), "Add a link to another page instead");
    linkInstead.onclick = () => { const entity = {entity: ""}; pendingLinks.add(entity); openRows.add(entity); (card.entities ||= []).push(entity); searchFor = null; changed(); render(); };
    const done = element("button", "Done", "btn"); done.type = "button"; done.onclick = () => { searchFor = null; render(); };
    const tools = element("div", undefined, "search-tools"); if (key === "entities" && !fieldsOf) tools.append(linkInstead); tools.append(done);
    adder.append(box, tools);
    requestAnimationFrame(() => { if (!adder.contains(document.activeElement)) input.focus(); });
  } else {
    const add = element("button", undefined, "addline"); add.type = "button";
    const plus = element("span", undefined, "badge"); plus.append(mdi("plus"));
    const addText = `Add ${noun}`; add.append(plus, element("span", addText)); add.setAttribute("aria-label", addText);
    add.onclick = () => { searchFor = card; render(); };
    adder.append(add);
  }
  parent.append(adder);
}
// Page types: their icon in the filmstrip and the page header.
const TYPE_ICONS = {cardEntities: "format-list-bulleted", cardGrid: "view-grid-outline", cardGrid2: "view-grid-plus-outline", cardThermo: "thermostat",
  cardMedia: "music", cardAlarm: "shield-home-outline", cardQR: "qrcode", cardPower: "lightning-bolt-outline", cardChart: "chart-line",
  cardUnlock: "lock-open-outline", cardData: "chart-box-outline", cardDoorbell: "doorbell-video", saver: "weather-night"};
const typeLabel = type => CARD_INFO[type]?.label ?? type ?? "Page";
const pageTitle = card => card.title || typeLabel(card.type);
// A floating menu (the page's ⋮ menu): items are {label, icon, run, disabled, checked, danger, kbd}, or "-" for a divider.
function popupMenu(anchor, items) {
  closePopup();
  const list = element("div", undefined, "menu-list popup open"); list.id = "popup"; list.setAttribute("role", "menu");
  for (const item of items) {
    if (item === "-") { list.append(element("hr")); continue; }
    const button = element("button", undefined, item.danger ? "danger" : ""); button.type = "button";
    button.setAttribute("role", item.checked === undefined ? "menuitem" : "menuitemcheckbox");
    if (item.checked !== undefined) button.setAttribute("aria-checked", String(item.checked));
    button.append(mdi(item.checked ? "checkbox-marked-outline" : item.checked === false ? "checkbox-blank-outline" : item.icon), item.label);
    if (item.kbd) button.append(element("kbd", item.kbd));
    button.disabled = !!item.disabled;
    button.onclick = async () => { closePopup(); anchor.focus(); try { await item.run(); } catch (error) { message(error.message, true); } };
    list.append(button);
  }
  document.body.append(list);
  const box = anchor.getBoundingClientRect(), width = list.offsetWidth, height = list.offsetHeight;
  list.style.left = `${Math.max(8, Math.min(innerWidth - width - 8, box.right - width))}px`;
  list.style.top = `${box.bottom + height + 8 > innerHeight ? Math.max(8, box.top - height - 4) : box.bottom + 4}px`;
  anchor.setAttribute("aria-expanded", "true");
  list.onkeydown = event => {
    const buttons = [...list.querySelectorAll("button:not(:disabled)")], at = buttons.indexOf(document.activeElement);
    if (event.key === "Escape") { closePopup(); anchor.focus(); event.preventDefault(); event.stopPropagation(); }
    else if (event.key === "ArrowDown" || event.key === "ArrowUp") { buttons[(at + (event.key === "ArrowDown" ? 1 : -1) + buttons.length) % buttons.length]?.focus(); event.preventDefault(); }
  };
  list.querySelector("button:not(:disabled)")?.focus();
  popupAnchor = anchor;
}
let popupAnchor = null;
function closePopup() { $("popup")?.remove(); popupAnchor?.setAttribute("aria-expanded", "false"); popupAnchor = null; }
document.addEventListener("click", event => { if ($("popup") && !$("popup").contains(event.target) && !popupAnchor?.contains(event.target)) closePopup(); });
window.addEventListener("resize", closePopup);

// Page actions, shared by the ⋮ menu, the filmstrip's keys and their shortcuts.
function deletePage(panel, selection) {
  const card = panel[selection.key][selection.index];
  EditorModel.deleteCard(panel, selection.key, selection.index);
  selectedCard = EditorModel.neighbour(panel, {key: selection.key, index: Math.max(0, selection.index - 1)}, 0);
  if (!(panel[selectedCard?.key] || [])[selectedCard?.index]) selectedCard = firstPage(panel);
  changed(); render();
  toast(`Page "${pageTitle(card)}" deleted.`, {actionLabel: "Undo", onAction: undo});
}
function duplicatePage(panel, selection) { selectedCard = EditorModel.duplicateCard(panel, selection.key, selection.index); changed(); render(); focusFrame(); }
function shiftPage(panel, selection, step) {
  const index = EditorModel.moveCard(panel, selection.key, selection.index, step);
  if (index === selection.index) return;
  selectedCard = {key: selection.key, index}; changed(); render(); focusFrame(); flashFrame();
}
function setLinkOnly(panel, selection, on) { selectedCard = EditorModel.setHidden(panel, selection.key, selection.index, on); changed(); render(); }
async function changeType(panel, card) {
  const type = await CardGallery.choose(card.type, panel);
  if (type && type !== card.type) { card.type = type; changed(); render(); }
}
function renamePage(head, card) {
  const input = element("input", undefined, "title"); input.value = card.title || ""; input.placeholder = typeLabel(card.type);
  input.setAttribute("aria-label", "Page title");
  const heading = head.querySelector(".ptitle");
  let done = false;
  const finish = commit => {
    if (done) return; done = true;
    if (commit && input.value.trim() !== (card.title || "")) { if (input.value.trim()) card.title = input.value.trim(); else delete card.title; changed(); }
    render(); document.querySelector(".ptitle")?.focus();
  };
  // preventDefault: the Enter must not go on to "click" the title button that gets the focus back.
  input.onkeydown = event => {
    if (event.key === "Enter") { event.preventDefault(); finish(true); }
    else if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); finish(false); }
  };
  input.onblur = () => finish(true);
  heading.replaceWith(input); input.focus(); input.select();
}
// A page or a whole screen as YAML, for options the form does not show; applied to the draft as one edit.
async function objectYaml(title, value, apply) {
  const dialog = $("page-yaml-dialog"), area = $("page-yaml");
  area.value = (await api("serialize", {config: value})).yaml; $("page-yaml-error").textContent = "";
  $("page-yaml-title").textContent = title;
  $("page-yaml-apply").onclick = async () => {
    try {
      const parsed = (await api("parse", {yaml: area.value})).config;
      if (Object.keys(parsed).some(key => unsafeKeys.has(key))) throw new Error("Reserved property name.");
      apply(parsed); dialog.close(); changed(); render();
    } catch (error) { $("page-yaml-error").textContent = error.message; }
  };
  dialog.showModal(); area.focus();
}
function pageYaml(panel, selection) {
  const card = panel[selection.key][selection.index];
  return objectYaml(`${pageTitle(card)} as YAML`, card, value => {
    if (typeof value.type !== "string") throw new Error("A page needs a type, such as type: cardEntities.");
    panel[selection.key][selection.index] = value;
  });
}
function pageMenu(button, panel, selection) {
  const card = panel[selection.key][selection.index], list = panel[selection.key], hidden = selection.key === "hiddenCards";
  popupMenu(button, [
    {label: "Rename", icon: "rename-box-outline", kbd: "F2", run: () => renamePage(button.closest(".card-head"), card)},
    {label: "Change page type", icon: "swap-horizontal", run: () => changeType(panel, card)},
    {label: "Duplicate", icon: "content-copy", kbd: "Ctrl D", run: () => duplicatePage(panel, selection)},
    {label: "Move earlier", icon: "arrow-left", kbd: "Alt ←", disabled: selection.index === 0, run: () => shiftPage(panel, selection, -1)},
    {label: "Move later", icon: "arrow-right", kbd: "Alt →", disabled: selection.index >= list.length - 1, run: () => shiftPage(panel, selection, 1)},
    {label: "Only open by a link", checked: hidden, run: () => setLinkOnly(panel, selection, !hidden)},
    "-",
    {label: "Edit as YAML", icon: "code-braces", run: () => pageYaml(panel, selection)},
    {label: "Delete page", icon: "delete-outline", kbd: "Del", danger: true, run: () => deletePage(panel, selection)},
  ]);
}
function pageHeader(box, panel, selection) {
  const card = panel[selection.key][selection.index], head = element("div", undefined, "card-head");
  const title = element("button", undefined, "ptitle"); title.type = "button";
  title.append(element("h2", pageTitle(card))); title.title = "Rename";
  title.setAttribute("aria-label", `Page title: ${pageTitle(card)}. Rename`);
  title.onclick = () => renamePage(head, card);
  const chip = element("button", undefined, "typechip"); chip.type = "button";
  chip.append(mdi(TYPE_ICONS[card.type] || "card-outline"), typeLabel(card.type));
  chip.setAttribute("aria-label", `Page type: ${typeLabel(card.type)}. Change`);
  chip.onclick = () => changeType(panel, card);
  const more = element("button", undefined, "ib"); more.type = "button"; more.append(mdi("dots-vertical"));
  more.setAttribute("aria-label", "Page actions"); more.title = "Page actions"; more.setAttribute("aria-haspopup", "menu"); more.setAttribute("aria-expanded", "false");
  more.onclick = event => { event.stopPropagation(); if ($("popup")) closePopup(); else pageMenu(more, panel, selection); };
  head.append(title, chip, more); box.append(head);
  if (selection.key === "hiddenCards") box.append(element("p", "Only opened by a link from another page (it is not in the screen's swipe order).", "sub link-only"));
}
function cardEditor(view, panel) {
  const {key, index} = selectedCard, card = panel[key][index];
  const box = element("article", undefined, "card page-card");
  pageHeader(box, panel, selectedCard);
  box.append(cantSlot());
  if (card.type === "cardData" && window.DataEditor) {
    DataEditor.render(box, panel, card);
    advanced(box, card, "Advanced (all card options as JSON)");
    view.append(box); return;
  }
  const fields = element("div", undefined, "fields");
  const info = CARD_INFO[card.type];
  // A card type we do not know keeps the generic fields; known types show only what they use.
  for (const spec of info ? info.fields : [{key: "key", label: "Navigation key", kind: "text"}, {key: "entity", label: "Main entity", kind: "entity"}]) optionField(fields, card, spec);
  box.append(fields);
  if (!info || info.entityList) entities(box, card, info?.listLabel || "Entities");
  advanced(box, card, "Advanced (all card options as JSON)");
  view.append(box);
}
function cantSlot() { const slot = element("div", undefined, "cant-slot"); slot.id = "cant-draw"; return slot; }
// When idle: what the screen does after nobody has touched it for a while. In panels.yaml: sleepTimeout 0 is
// Always on; screensaver.disable is Home page, dimmed; otherwise the screensaver.
const IDLE_MODES = [
  ["screensaver", "Screensaver", "weather-night", "Clock, weather and status. A tap opens the home page."],
  ["home", "Home page, dimmed", "home-outline", "Goes back to the home page and dims."],
  ["always", "Always on", "monitor", "Stays on the current page. For wall displays."],
];
const IDLE_AFTER = [5, 10, 15, 20, 30, 45, 60, 120, 300, 600, 1800, 3600];
const lastTimeout = new WeakMap();  // panel -> its idle time before Always on, to restore
function idleMode(panel) { return panel.sleepTimeout === 0 ? "always" : panel.screensaver?.disable === true ? "home" : "screensaver"; }
function setIdleMode(panel, saver, mode) {
  const from = idleMode(panel);
  if (mode === from) return;
  if (mode === "always") { if (panel.sleepTimeout !== undefined) lastTimeout.set(panel, panel.sleepTimeout); panel.sleepTimeout = 0; }
  else {
    if (from === "always") { const back = lastTimeout.get(panel); if (back) panel.sleepTimeout = back; else delete panel.sleepTimeout; }
    if (mode === "home") saver.disable = true; else delete saver.disable;
  }
  changed(); render();
}
// Styles the screen can't draw stay listed, marked and disabled (the current one stays choosable).
async function markSaverStyles() {
  const select = $("saver-style");
  if (!select || lastPreview?.panel !== selected) return;
  let drawn = null;
  try { drawn = await NSPreview.saverStyles(lastPreview, [...select.options].map(o => o.value)); } catch (error) { drawn = null; }
  if (!drawn || $("saver-style") !== select) return;
  for (const option of select.options) {
    const cant = drawn[option.value] === false;
    option.textContent = cant ? `${option.value} (not on this screen)` : option.value;
    option.disabled = cant && option.value !== select.value;
  }
}
function seconds(n) { return n < 60 ? `${n} seconds` : n % 3600 === 0 ? `${n / 3600} hour${n === 3600 ? "" : "s"}` : n % 60 === 0 ? `${n / 60} minute${n === 60 ? "" : "s"}` : `${n} seconds`; }
function saverEditor(view, panel) {
  const screen = element("article", undefined, "card page-card"), saver = panel.screensaver ?? {};
  if (!panel.screensaver) attachOnEdit.push([panel, "screensaver", saver]);
  const head = element("div", undefined, "card-head"); head.append(element("h2", "When nobody is using it")); screen.append(head);
  const mode = idleMode(panel);
  const choices = element("div", undefined, "idle-modes"); choices.setAttribute("role", "radiogroup"); choices.setAttribute("aria-label", "When idle");
  for (const [value, title, icon, hint] of IDLE_MODES) {
    const choice = element("label", undefined, `idle-mode${value === mode ? " on" : ""}`), radio = element("input");
    radio.type = "radio"; radio.name = "idle-mode"; radio.value = value; radio.checked = value === mode;
    radio.onchange = () => setIdleMode(panel, saver, value);
    const text = element("span"); text.append(element("b", title), element("small", hint));
    choice.append(radio, mdi(icon), text); choices.append(choice);
  }
  screen.append(choices, cantSlot());
  const fields = element("div", undefined, "fields");
  if (mode !== "always") {
    const after = element("label", "After"), select = element("select"), current = panel.sleepTimeout ?? 20;
    select.setAttribute("aria-label", "After");
    for (const n of [...new Set([...IDLE_AFTER, current])].sort((a, b) => a - b)) {
      const option = element("option", seconds(n) + (n === 20 && panel.sleepTimeout === undefined ? " (default)" : "")); option.value = n; option.selected = n === current; select.append(option);
    }
    select.onchange = () => { const n = Number(select.value); if (n === 20 && panel.sleepTimeout === undefined) return; panel.sleepTimeout = n; changed(); };
    after.append(select); fields.append(after);
  }
  const home = element("label", "Home page");
  home.append(cardLinkSelect(panel, null, panel.defaultCard, "Home page", value => { setOrDelete(panel, "defaultCard", value); render(); }));
  fields.append(home);
  if (mode !== "home") {
    const style = element("label", "Screensaver style"), select = element("select"), current = saver.type || "screensaver";
    select.id = "saver-style"; select.setAttribute("aria-label", "Screensaver style");
    for (const value of ["screensaver", "screensaver2", "screensaver3"]) {
      const option = element("option", value); option.value = value; option.selected = value === current; select.append(option);
    }
    select.onchange = () => { saver.type = select.value; changed(); render(); };
    style.append(select); fields.append(style);
    markSaverStyles();
  }
  screen.append(fields);
  screen.append(element("p", {
    screensaver: "After the idle time the screen dims and shows the screensaver. Tapping it opens the home page.",
    home: "After the idle time the screen dims and goes back to the home page. Touching it wakes it.",
    always: "The screen never goes idle: it stays on the page it shows. (In panels.yaml: sleepTimeout 0.)",
  }[mode], "hint"));
  entities(screen, saver, mode === "home" ? "Weather and status (not shown while the screensaver is off)" : "Weather and status on the screensaver", {slots: false});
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
  if (device?.caps?.length) {
    const chips = element("div", undefined, "chips caps"); chips.setAttribute("aria-label", "What the device says it can do");
    for (const cap of device.caps) { const chip = element("span", undefined, "pill"); chip.append(mdi("check"), cap); chips.append(chip); }
    about.append(chips);
  }
  if (lastPreview?.panel === selected && lastPreview.access?.screenshot) {
    const compare = element("button", undefined, "btn outlined"); compare.type = "button"; compare.append(mdi("compare"), "Compare with live screen");
    compare.onclick = () => { $("settings-sheet").close(); const view = document.querySelector("#preview-pane nspanel-screen-preview"); $("preview-pane").classList.add("sheeted"); view?.compare(); view?.scrollIntoView({block: "nearest"}); };
    about.append(compare);
  }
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
  const yaml = element("button", undefined, "btn"); yaml.type = "button"; yaml.append(mdi("code-braces"), "Edit screen as YAML");
  yaml.onclick = () => objectYaml(`${selected} as YAML`, panel, value => { config.nspanels[selected] = value; });
  more.append(yaml);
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
// The filmstrip: every page of the screen as a thumbnail, in swipe order. When idle comes first, then the pages,
// then those only opened by a link. Thumbnails are the preview's own drawings, refreshed with every preview.
const thumbs = new WeakMap();  // page (card object, or the panel for When idle) -> its last thumbnail
let thumbSeq = 0;
function thumbBox(panel) {
  if (panel.model === "us-p" || (!panel.model)) return [59, 88, "portrait"];
  const screen = panelState(selected)?.device?.screen || "";
  return screen === "1024x600" ? [102, 60, "wide"] : [100, 60, "landscape"];
}
const sameSelection = (a, b) => a === b || (a !== "saver" && b !== "saver" && a?.key === b?.key && a?.index === b?.index);
const selectionId = sel => sel === "saver" ? "page-saver" : `page-${sel.key}-${sel.index}`;
function frameFor(panel, selection, caption, icon, thing) {
  const frame = element("div", undefined, "frame"), selectedNow = sameSelection(selection, selectedCard);
  frame.id = selectionId(selection); frame.setAttribute("role", "option"); frame.setAttribute("aria-selected", String(selectedNow));
  frame.tabIndex = selectedNow ? 0 : -1; frame.dataset.key = selection === "saver" ? "saver" : selection.key; frame.dataset.index = selection === "saver" ? "" : selection.index;
  const box = element("span", undefined, "fthumb"), cached = thumbs.get(thing);
  if (cached) box.append(cached); else { box.classList.add("none"); box.append(mdi(icon)); }
  const cap = element("span", undefined, "cap"); cap.append(element("span", caption)); cap.title = caption;
  frame.append(box, cap); frame.setAttribute("aria-label", caption); markCant(frame, cached);
  frame.onclick = () => selectPage(selection);
  frame._thing = thing; frame._selection = selection;
  return frame;
}
// A page the screen can't draw gets a warning sign by its name (its thumbnail is the warning tile).
function markCant(frame, drawing) {
  const cant = !!drawing?.classList.contains("thumb-cant"), cap = frame.querySelector(".cap");
  frame.classList.toggle("cant", cant);
  cap.querySelector(".cant-mark")?.remove();
  if (cant) { const mark = mdi("alert"); mark.classList.add("cant-mark"); cap.append(mark); frame.setAttribute("aria-description", drawing.title || "This screen can't draw this page"); }
  else frame.removeAttribute("aria-description");
}
function selectPage(selection, focus = false) {
  if (!selection || sameSelection(selection, selectedCard)) { if (focus) focusFrame(); return; }
  selectedCard = selection; render(); if (focus) focusFrame();
}
function focusFrame() { $("film")?.querySelector(".frame[aria-selected=true]")?.focus(); }
function flashFrame() { const frame = $("film")?.querySelector(".frame[aria-selected=true]"); frame?.classList.add("moved"); setTimeout(() => frame?.classList.remove("moved"), 700); }
function renderStrip(panel) {
  const wrap = $("filmstrip"), film = element("div", undefined, "strip"), [, , shape] = thumbBox(panel);
  wrap.replaceChildren(); wrap.className = `strip-wrap ${shape}${wrap.classList.contains("compact") ? " compact" : ""}`;
  film.id = "film"; film.setAttribute("role", "listbox"); film.setAttribute("aria-label", `Pages of ${selected}`); film.setAttribute("aria-orientation", "horizontal");
  film.append(frameFor(panel, "saver", "When idle", TYPE_ICONS.saver, panel));
  const add = (entry, index) => {
    const card = entry.card, frame = frameFor(panel, {key: entry.key, index: entry.index}, pageTitle(card), TYPE_ICONS[card.type] || "card-outline", card);
    frame.draggable = true; dragFrame(frame, panel);
    film.append(frame);
  };
  const list = EditorModel.cardList(panel);
  list.filter(e => e.key === "cards").forEach(add);
  const hidden = list.filter(e => e.key === "hiddenCards");
  if (hidden.length) {
    const gap = element("span", undefined, "gap"); gap.setAttribute("role", "presentation");
    const label = element("span", "Opened by a link", "group-label"); label.setAttribute("role", "presentation");
    film.append(gap, label); hidden.forEach(add);
  }
  const addFrame = element("button", undefined, "addframe"); addFrame.type = "button";
  addFrame.append(mdi("plus"), element("span", "Add page")); addFrame.setAttribute("aria-label", "Add page");
  addFrame.onclick = async () => {
    const type = await CardGallery.choose(null, panel);
    if (!type) return;
    selectedCard = EditorModel.addCard(panel, type, CARD_INFO[type]?.label ?? "New page"); changed(); render(); focusFrame();
  };
  wrap.append(film, addFrame);
  film.onkeydown = event => stripKey(event, panel);
  requestAnimationFrame(() => { film.querySelector(".frame[aria-selected=true]")?.scrollIntoView({block: "nearest", inline: "nearest"}); stripHeight(); });
}
// Drag a page to a new place; dropping it among the link-only pages makes it link-only, and back.
function dragFrame(frame, panel) {
  frame.ondragstart = event => { event.dataTransfer.effectAllowed = "move"; event.dataTransfer.setData("text/plain", frame.id); frame.classList.add("dragging"); };
  frame.ondragend = () => { frame.classList.remove("dragging"); document.querySelectorAll(".frame.drop-before,.frame.drop-after").forEach(n => n.classList.remove("drop-before", "drop-after")); };
  frame.ondragover = event => {
    if (!$("film").querySelector(".frame.dragging")) return;
    event.preventDefault();
    const box = frame.getBoundingClientRect(), after = event.clientX > box.left + box.width / 2;
    frame.classList.toggle("drop-after", after); frame.classList.toggle("drop-before", !after);
  };
  frame.ondragleave = event => { if (!frame.contains(event.relatedTarget)) frame.classList.remove("drop-before", "drop-after"); };
  frame.ondrop = event => {
    const dragging = $("film").querySelector(".frame.dragging");
    if (!dragging || dragging === frame) return;
    event.preventDefault();
    const from = dragging._selection, over = frame._selection, after = frame.classList.contains("drop-after");
    let index = over.index + (after ? 1 : 0);
    if (from.key === over.key && from.index < index) index -= 1;
    selectedCard = EditorModel.movePage(panel, from, {key: over.key, index}); changed(); render(); focusFrame(); flashFrame();
  };
}
function stripKey(event, panel) {
  const selection = selectedCard, page = selection !== "saver";
  const ctrl = event.ctrlKey || event.metaKey;
  if (event.altKey && (event.key === "ArrowLeft" || event.key === "ArrowRight")) { if (page) shiftPage(panel, selection, event.key === "ArrowLeft" ? -1 : 1); }
  else if (event.key === "ArrowLeft" || event.key === "ArrowRight") selectPage(EditorModel.neighbour(panel, selection, event.key === "ArrowLeft" ? -1 : 1), true);
  else if (event.key === "Home") selectPage("saver", true);
  else if (event.key === "End") selectPage(EditorModel.neighbour(panel, selection, 1e6), true);
  else if ((event.key === "Delete" || event.key === "Backspace") && page) { deletePage(panel, selection); focusFrame(); }
  else if (ctrl && event.key.toLowerCase() === "d" && page) duplicatePage(panel, selection);
  else if (event.key === "F2" && page) { const head = document.querySelector(".page-card .card-head"); renamePage(head, panel[selection.key][selection.index]); }
  else if (event.key === "Enter") document.querySelector("#visual input, #visual select, #visual button")?.focus();
  else return;
  event.preventDefault();
}
// The strip's height, for the preview column's sticky offset.
function stripHeight() { document.documentElement.style.setProperty("--strip", `${$("filmstrip").offsetHeight || 0}px`); }
// The strip folds into one row of chips once the page scrolls.
window.addEventListener("scroll", () => {
  const compact = scrollY > 90, wrap = $("filmstrip");
  if (wrap.classList.contains("compact") !== compact) { wrap.classList.toggle("compact", compact); stripHeight(); }
  wrap.classList.toggle("stuck", scrollY > 0);
}, {passive: true});
// Each preview brings every page of the screen: redraw the thumbnails from it.
let lastPreview = null;
window.onPreviewData = async result => {
  lastPreview = result;
  updateCantDraw(); markSaverStyles();
  if (yamlMode || !config || result.panel !== selected) return;
  const panel = config.nspanels[selected], seq = ++thumbSeq, [width, height] = thumbBox(panel);
  for (const frame of [...($("film")?.querySelectorAll(".frame") || [])]) {
    let drawing = null;
    try { drawing = await NSPreview.thumbnail(result, frame._selection, width, height); } catch (error) { drawing = null; }
    if (seq !== thumbSeq) return;  // a newer preview arrived
    if (!drawing) continue;
    thumbs.set(frame._thing, drawing);
    const box = frame.querySelector(".fthumb"); box.classList.remove("none"); box.replaceChildren(drawing);
    markCant(frame, drawing);
  }
};
// The editor's notice for a page the screen can't draw, with a fix. Filled in from the latest preview.
let cantSeq = 0;
async function updateCantDraw() {
  const slot = $("cant-draw"), seq = ++cantSeq;
  if (!slot || !lastPreview || lastPreview.panel !== selected) return;
  const panel = config.nspanels[selected], selection = selectedCard;
  let problem = null;
  try { problem = await NSPreview.support(lastPreview, selection); } catch (error) { problem = null; }
  if (seq !== cantSeq || $("cant-draw") !== slot) return;
  // The preview is of the saved-or-drafted config at the time; a type changed since is not this page any more.
  const now = selection === "saver" ? panel.screensaver?.type || "screensaver" : panel[selection.key]?.[selection.index]?.type;
  slot.replaceChildren();
  if (!problem || problem.type !== now) return;
  const [head, body] = NSPreview.cantDrawText(problem);
  const banner = element("div", undefined, "banner warn"), text = element("div");
  banner.setAttribute("role", "status");
  text.append(element("b", head), " ", body, " ");
  if (selection === "saver") {
    text.append(action("Use \u201cscreensaver\u201d", () => { (panel.screensaver ||= {}).type = "screensaver"; changed(); render(); }, "link"));
  } else {
    if (problem.state === "nocap") text.append("Move it to a screen that can show it, or ");
    text.append(action(problem.state === "nocap" ? "change the page type" : "Change page type", () => changeType(panel, panel[selection.key][selection.index]), "link"));
  }
  banner.append(mdi("alert-outline"), text); slot.append(banner);
}
function renderPanel(view, panel) {
  if (selectedCard !== "saver" && !(panel[selectedCard?.key] || [])[selectedCard?.index]) selectedCard = firstPage(panel);
  renderStrip(panel);
  if (!EditorModel.cardList(panel).length && selectedCard === "saver") {
    const empty = element("div", undefined, "card empty"), icon = mdi("view-carousel-outline");
    empty.append(icon, element("b", "No pages yet"), element("p", "This screen only has its When idle page. Add the first page it shows."));
    const add = element("button", undefined, "btn filled"); add.type = "button"; add.append(mdi("plus"), "Add page");
    add.onclick = () => $("filmstrip").querySelector(".addframe").click();
    empty.append(add); view.append(empty);
  }
  if (selectedCard === "saver") saverEditor(view, panel);
  else cardEditor(view, panel);
  lastState.selected = selected; lastState.selectedCard = selectedCard;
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
  updateCantDraw();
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
  $("visual-wrap").hidden = $("screenbar").hidden = $("filmstrip").hidden = name !== "visual"; $("yaml-view").hidden = name !== "yaml";
  $("yaml-tab").disabled = name === "yaml";
}
async function visualMode() {
  if (yamlMode) {
    config = (await api("parse", {yaml: $("yaml").value})).config;
    if (draftJson() !== lastState.json && lastState.json) { EditorModel.record(history, lastState); }
    lastState = snapshot();
  }
  yamlMode = false; showTab("visual"); render();
}
async function loadStatus() {
  try { panelStatus = (await api("status")).panels || {}; } catch (error) { panelStatus = null; }
}
async function load() {
  updateStatus("loading");
  const [data] = await Promise.all([api("config"), loadStatus(), loadEntityInfo().catch(() => {})]);
  revision = data.revision; cardTypes = data.cardTypes;
  saved = {yaml: data.yaml, json: ""};
  $("yaml").value = data.yaml; yamlMode = true;
  try {
    config = (await api("parse", {yaml: data.yaml})).config; saved.json = draftJson();
    history = EditorModel.createHistory(); lastState = {json: "", selected: undefined, selectedCard: "saver"};
    selected = undefined; await visualMode();
  } catch (error) {
    showTab("yaml"); updateStatus();
    message(`Configuration needs repair: ${error.message}`, true); return;
  }
}
// Panel status changes slowly: refresh it every minute while the editor is open.
setInterval(async () => { if (document.hidden || yamlMode || !config) return; await loadStatus(); if (!yamlMode) { renderTabs(Object.keys(config.nspanels || {})); renderScreenbarOnly(); updateStatus(); } }, 60000);
function renderScreenbarOnly() { renderScreenbar(config?.nspanels?.[selected]); }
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
const SHORTCUTS = [["Ctrl S", "Save and apply"], ["Ctrl Z", "Undo"], ["Ctrl Shift Z", "Redo"],
  ["← →", "Previous or next page, in the filmstrip (or screen, in the tabs)"], ["Alt ← →", "Move the page earlier or later"],
  ["Ctrl D", "Duplicate the page"], ["Del", "Delete the page (Undo brings it back)"], ["F2", "Rename the page"],
  ["Enter", "From the filmstrip, go to the page's settings"], ["Esc", "Close a dialog, menu or the preview"]];
bind("shortcuts-open", () => {
  const list = $("shortcut-list"); list.replaceChildren();
  for (const [keys, what] of SHORTCUTS) { const dt = element("dt", what), dd = element("dd"); dd.append(element("kbd", keys)); list.append(dt, dd); }
  $("shortcuts-dialog").showModal();
});
$("shortcuts-close").onclick = () => $("shortcuts-dialog").close();
$("page-yaml-cancel").onclick = () => $("page-yaml-dialog").close();
document.addEventListener("keydown", event => {
  const ctrl = event.ctrlKey || event.metaKey, key = event.key.toLowerCase();
  const typing = event.target.closest?.("input, textarea, select, [contenteditable]"), modal = document.querySelector("dialog[open]");
  if (ctrl && key === "s") { event.preventDefault(); if (dirty) save(); }
  else if (ctrl && !typing && !modal && (key === "z" || key === "y")) { event.preventDefault(); if (key === "y" || event.shiftKey) redo(); else undo(); }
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
// After every deferred script has run (preview.js defines NSPreview after this file).
document.addEventListener("DOMContentLoaded", () => load().catch(error => { updateStatus("bad"); message(error.message, true); }));
