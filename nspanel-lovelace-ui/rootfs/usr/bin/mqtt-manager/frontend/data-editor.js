"use strict";
// The visual editor of a cardData page (model custom panels): the layout as pictures with numbered places, and
// the sections as cards numbered to match. Section items are rows with their live value, coloured by level;
// an open row edits the item. Every option keeps its panels.yaml name (see data_cards.py and docs/cards.md),
// and each section and item keeps an Advanced JSON box for the rest.
// Uses editor.js's helpers (element, mdi, field, entities, ...), which are loaded first.
(() => {
  const LAYOUTS = [
    ["full", "Full", "Sections stacked"],
    ["top-bottom", "Top and bottom", "The first across the top, the rest side by side under it"],
    ["columns", "Columns", "The last on the right, the others stacked on the left (50/50)"],
    ["columns-60", "Columns 60/40", "The last on the right, the others stacked on the left (60/40)"],
    ["grid", "Grid", "2 × 2, 60/40"],
  ];
  const TYPES = {
    stats: {label: "Stat tiles", icon: "numeric", items: "entities", noun: "item"},
    status: {label: "Status list", icon: "list-status", items: "entities", noun: "item"},
    gauge: {label: "Gauges", icon: "gauge", items: "entities", noun: "item"},
    trend: {label: "Trend", icon: "chart-line", items: null},
    alerts: {label: "Problems", icon: "alert-outline", items: "rules", noun: "rule"},
  };
  const SEVERITIES = ["warning", "serious", "critical"];
  const LEVEL_NAMES = ["ok", "warning", "serious", "critical"];
  const UP = new Set(["on", "home", "online", "connected", "running", "ok", "up", "true", "open", "idle", "playing"]);
  const DOWN = new Set(["off", "unavailable", "unknown", "not_home", "offline", "disconnected", "down", "false", "problem", "error", "stopped", "closed", "none", ""]);
  const MAX_SECTIONS = 4;

  // Where each section lands for a layout: [gridTemplateColumns, gridTemplateRows, [gridArea per section]].
  function places(layout, count) {
    const n = Math.max(1, count);
    if (layout === "grid") return ["3fr 2fr", "1fr 1fr", ["1 / 1", "1 / 2", "2 / 1", "2 / 2"]];
    if (n === 1) return ["1fr", "1fr", ["1 / 1"]];
    if (layout === "top-bottom") return [`repeat(${n - 1}, 1fr)`, "1fr 1fr", [`1 / 1 / 2 / ${n}`, ...Array.from({length: n - 1}, (_, i) => `2 / ${i + 1}`)]];
    if (layout === "columns" || layout === "columns-60") {
      return [layout === "columns" ? "1fr 1fr" : "3fr 2fr", `repeat(${n - 1}, 1fr)`, [...Array.from({length: n - 1}, (_, i) => `${i + 1} / 1`), `1 / 2 / ${n} / 3`]];
    }
    return ["1fr", `repeat(${n}, 1fr)`, Array.from({length: n}, (_, i) => `${i + 1} / 1`)];
  }
  function picture(layout, count) {
    const [columns, rows, areas] = places(layout, count), box = element("span", undefined, "lpic");
    box.setAttribute("aria-hidden", "true");
    Object.assign(box.style, {gridTemplateColumns: columns, gridTemplateRows: rows});
    areas.forEach((area, i) => {
      const cell = element("span", String(i + 1), i < count ? "" : "vacant");
      cell.style.gridArea = area; box.append(cell);
    });
    return box;
  }
  function layoutPicker(parent, card) {
    const count = (card.sections || []).length, current = LAYOUTS.some(([v]) => v === card.layout) ? card.layout : "full";
    const group = element("div", undefined, "layouts"); group.setAttribute("role", "radiogroup"); group.setAttribute("aria-label", "Layout");
    for (const [value, label, hint] of LAYOUTS) {
      const tile = element("button", undefined, `layout-tile${value === current ? " on" : ""}`); tile.type = "button";
      tile.setAttribute("role", "radio"); tile.setAttribute("aria-checked", String(value === current)); tile.title = hint;
      tile.setAttribute("aria-label", `${label}: ${hint}`); tile.tabIndex = value === current ? 0 : -1;
      tile.append(picture(value, value === "grid" ? Math.min(count, 4) : count || 3), element("span", label));
      // full is the default: choosing it again keeps whatever the file says (absent or "full").
      tile.onclick = () => { if (value === current) return; if (value === "full" && !card.layout) return; card.layout = value; changed(); render(); };
      group.append(tile);
    }
    group.onkeydown = event => {
      const tiles = [...group.children], at = tiles.indexOf(document.activeElement);
      const step = {ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1}[event.key];
      if (at < 0 || !step) return;
      event.preventDefault(); tiles[(at + step + tiles.length) % tiles.length].click();
      requestAnimationFrame(() => document.querySelector(".layout-tile.on")?.focus());
    };
    const head = element("div", undefined, "section-title"); head.append(element("h3", "Layout"));
    parent.append(head, group);
  }

  // Number inputs keep numbers in panels.yaml; empty removes the option.
  function numberField(parent, object, key, title, placeholder) {
    const label = element("label", title), input = element("input");
    input.type = "number"; input.step = "any"; input.value = object[key] ?? ""; if (placeholder !== undefined) input.placeholder = placeholder;
    input.onchange = () => { const n = Number(input.value); setOrDelete(object, key, input.value === "" || !Number.isFinite(n) ? "" : n); };
    label.append(input); parent.append(label);
  }
  function selectField(parent, object, key, title, options, {numbers = false, after} = {}) {
    const label = element("label", title), input = element("select");
    for (const [value, text] of options) { const option = element("option", text); option.value = value; input.append(option); }
    const now = object[key] === undefined ? "" : String(object[key]);
    if (!options.some(([value]) => value === now)) { const option = element("option", `${now} (from the file)`); option.value = now; input.append(option); }
    input.value = now;
    input.onchange = () => { setOrDelete(object, key, input.value === "" ? "" : numbers ? Number(input.value) : input.value); after?.(); };
    label.append(input); parent.append(label);
  }
  function checkField(parent, object, key, title, on = true) {
    const label = element("label", title, "check"), box = element("input");
    box.type = "checkbox"; box.checked = object[key] === on;
    box.onchange = () => setOrDelete(object, key, box.checked ? on : "");
    label.prepend(box); parent.append(label);
  }
  function iconField(parent, object) {
    const wrap = element("div", undefined, "icon-label"); wrap.append(element("span", "Icon"));
    wrap.append(IconPicker.field({value: object.icon, label: "Icon", onChange: value => { setOrDelete(object, "icon", value); render(); }}));
    parent.append(wrap);
  }
  // thresholds: {warning, serious, critical, below}: the level, and the screen's colour, of a value.
  function thresholdsField(parent, object) {
    const box = element("fieldset", undefined, "thresholds wide"); box.append(element("legend", "Thresholds"));
    const t = object.thresholds && typeof object.thresholds === "object" ? object.thresholds : {};
    const keep = () => { if (Object.keys(t).length) object.thresholds = t; else delete object.thresholds; };
    for (const name of SEVERITIES) {
      const label = element("label", name[0].toUpperCase() + name.slice(1)), input = element("input");
      input.type = "number"; input.step = "any"; input.value = t[name] ?? "";
      input.onchange = () => { const n = Number(input.value); if (input.value === "" || !Number.isFinite(n)) delete t[name]; else t[name] = n; keep(); changed(); render(); };
      label.append(input); box.append(label);
    }
    const low = element("label", "Bad when low", "check"), check = element("input");
    check.type = "checkbox"; check.checked = t.below === true;
    check.onchange = () => { if (check.checked) t.below = true; else delete t.below; keep(); changed(); render(); };
    low.prepend(check); box.append(low);
    box.append(element("p", t.below ? "At or below a number, the value takes that level." : "At or above a number, the value takes that level.", "hint"));
    parent.append(box);
  }
  function wideAdvanced(parent, object, title) { const extra = element("div", undefined, "wide"); advanced(extra, object, title); parent.append(extra); }

  // The level of a number with thresholds, as data_cards.level_for: "" (none) or 0-3.
  function levelFor(number, thresholds) {
    if (!thresholds || typeof thresholds !== "object" || !Number.isFinite(number)) return "";
    let level = 0;
    SEVERITIES.forEach((name, i) => {
      const limit = thresholds[name];
      if (typeof limit === "number" && (thresholds.below ? number <= limit : number >= limit)) level = i + 1;
    });
    return level;
  }
  const levelClass = level => level === "" ? "" : `lvl-${LEVEL_NAMES[level]}`;
  const isTemplate = value => typeof value === "string" && (value.startsWith("ha:") || value.includes("{{") || value.includes("{%"));
  function base(item) {
    const id = item.entity || "", info = entityInfo.get(id);
    const missing = entitiesLoaded && id && !specialEntity(id) && !info;
    const icon = EditorModel.iconName(item.icon) || EditorModel.iconName(info?.icon) || DOMAIN_ICONS[id.split(".")[0]];
    return {id, info, missing, icon, name: item.name || info?.name || id || "New item", sub: id || "No entity chosen"};
  }
  function valueFacts(item, fallbackIcon) {
    const b = base(item), unit = item.unit ?? b.info?.unit ?? "";
    const value = "value" in item ? (isTemplate(item.value) ? "template" : String(item.value)) : b.info?.state ?? "";
    const level = "level" in item ? "" : levelFor(parseFloat(b.info?.state), item.thresholds);
    return {icon: b.missing ? "alert-circle-outline" : b.icon || fallbackIcon, name: b.name, sub: b.sub, missing: b.missing,
      state: value ? `${value}${unit && value !== "template" ? ` ${unit}` : ""}` : "", level: levelClass(level)};
  }
  function statusFacts(item) {
    const b = base(item), state = String(b.info?.state ?? "").toLowerCase();
    const up = b.info && UP.has(state), down = b.info && DOWN.has(state);
    return {icon: b.missing ? "alert-circle-outline" : b.icon || "checkbox-blank-circle-outline", name: b.name, sub: b.sub, missing: b.missing,
      state: item.state ? "from a template" : b.info ? `${up ? "up" : down ? "down" : "unknown"} (${b.info.state})` : "",
      level: item.state ? "" : up ? "lvl-ok" : down ? "lvl-critical" : ""};
  }
  function ruleFacts(rule) {
    const b = base(rule), severity = SEVERITIES.includes(rule.severity) ? rule.severity : "warning";
    const active = !rule.when && b.info && String(b.info.state).toLowerCase() === String(rule.state ?? "on").toLowerCase();
    const when = rule.when ? "When a template is true" : `${b.id || "No entity chosen"} is ${rule.state ?? "on"}`;
    return {icon: b.missing ? "alert-circle-outline" : "alert-outline", name: rule.title || b.info?.name || b.id || "New rule", sub: when, missing: b.missing,
      state: active ? `Active now · ${severity}` : severity, level: active ? `lvl-${severity}` : ""};
  }

  const SPARKLINE = [["", "None"], ["true", "Last 24 h"], ["90m", "Last 90 min"], ["7d", "Last 7 days"]];
  function itemFields(section) {
    return (more, item) => {
      entityField(more, item, "entity", "Entity");
      if (section.type === "status") {
        field(more, item, "name", "Name");
        field(more, item, "detail", "Detail (default: how long up or down)");
        field(more, item, "state", "State template (up, warn, down or unknown)");
        field(more, item, "warning", "Degraded when (template)");
      } else {
        field(more, item, "name", "Name");
        if (section.type === "stats") iconField(more, item);
        field(more, item, "value", "Value (default: the entity's state)");
        field(more, item, "unit", "Unit");
        field(more, item, "sub", "Line under the value");
        if (section.type === "stats") {
          numberField(more, item, "precision", "Decimals");
          const label = element("label", "Sparkline"), input = element("select");
          for (const [value, text] of SPARKLINE) { const option = element("option", text); option.value = value; input.append(option); }
          const now = item.trend === true ? "true" : item.trend ? String(item.trend) : "";
          if (!SPARKLINE.some(([value]) => value === now)) { const option = element("option", `Last ${now}`); option.value = now; input.append(option); }
          input.value = now;
          input.onchange = () => setOrDelete(item, "trend", input.value === "true" ? true : input.value);
          label.append(input); more.append(label);
        } else {
          numberField(more, item, "min", "Minimum", "0"); numberField(more, item, "max", "Maximum", "100");
        }
        thresholdsField(more, item);
      }
      wideAdvanced(more, item, "Advanced (all options of this item as JSON)");
    };
  }
  function ruleFields(more, rule) {
    entityField(more, rule, "entity", "Entity");
    field(more, rule, "state", "Is in state (default: on)");
    selectField(more, rule, "severity", "Severity", [["", "Warning (default)"], ["serious", "Serious"], ["critical", "Critical"], ["warning", "Warning"]]);
    field(more, rule, "title", "Problem text (default: the entity's name)");
    field(more, rule, "sub", "Line under it (default: for how long)");
    field(more, rule, "when", "Or: active when (template, instead of entity and state)");
    wideAdvanced(more, rule, "Advanced (all options of this rule as JSON)");
  }
  function footerField(parent, section) {
    const label = element("label", "Quieter lines under the problems (one per line)", "wide"), input = element("textarea");
    input.rows = 2; input.value = Array.isArray(section.footer) ? section.footer.join("\n") : "";
    input.onchange = () => setOrDelete(section, "footer", input.value.split("\n").map(line => line.trim()).filter(Boolean));
    label.append(input); parent.append(label);
  }

  function sectionMenu(anchor, card, index) {
    const sections = card.sections, section = sections[index];
    const move = to => { sections.splice(to, 0, sections.splice(index, 1)[0]); changed(); render(); };
    popupMenu(anchor, [
      {label: "Move earlier", icon: "arrow-up", disabled: index === 0, run: () => move(index - 1)},
      {label: "Move later", icon: "arrow-down", disabled: index === sections.length - 1, run: () => move(index + 1)},
      {label: "Change type", icon: "swap-horizontal", run: () => typeMenu(anchor, type => { section.type = type; if (type === "trend" && typeof section.entity !== "string") section.entity = ""; changed(); render(); }, section.type)},
      "-",
      {label: "Remove section", icon: "delete-outline", danger: true, disabled: sections.length === 1, run: () => {
        sections.splice(index, 1); changed(); render(); toast(`Section ${index + 1} removed.`, {actionLabel: "Undo", onAction: undo});
      }},
    ]);
  }
  function typeMenu(anchor, choose, current) {
    popupMenu(anchor, Object.entries(TYPES).filter(([type]) => type !== current).map(([type, info]) => ({label: info.label, icon: info.icon, run: () => choose(type)})));
  }
  function newSection(type) {
    if (type === "trend") return {type, entity: ""};
    if (type === "alerts") return {type, title: "Problems", rules: []};
    return {type, entities: []};
  }

  function sectionCard(parent, card, section, index) {
    const info = TYPES[section.type] || {label: section.type, icon: "help-circle-outline"};
    const box = element("section", undefined, "dsec"); box.setAttribute("aria-label", `Section ${index + 1}: ${section.title || info.label}`);
    const head = element("div", undefined, "dsec-head");
    const more = element("button", undefined, "ib"); more.type = "button"; more.append(mdi("dots-vertical"));
    more.setAttribute("aria-label", `Section ${index + 1} actions`); more.title = "Section actions"; more.setAttribute("aria-haspopup", "menu"); more.setAttribute("aria-expanded", "false");
    more.onclick = event => { event.stopPropagation(); if ($("popup")) closePopup(); else sectionMenu(more, card, index); };
    const heading = section.title || (section.type === "trend" && section.entity ? base(section).name : "");
    head.append(element("span", String(index + 1), "num"), mdi(info.icon), element("h4", heading || info.label), element("span", undefined, "grow"));
    if (heading) head.append(element("span", info.label, "dtype"));
    head.append(more);
    box.append(head);
    const fields = element("div", undefined, "fields");
    if (section.type !== "stats" && section.type !== "trend") field(fields, section, "title", "Section title");
    if (section.type === "stats") selectField(fields, section, "columns", "Columns", [["", "Automatic"], ["1", "1"], ["2", "2"], ["3", "3"], ["4", "4"]], {numbers: true});
    if (section.type === "status") {
      selectField(fields, section, "columns", "Columns", [["", "Automatic"], ["1", "1"], ["2", "2"]], {numbers: true});
      field(fields, section, "summary", "Summary (default: how many are up)");
      checkField(fields, section, "sort", "Problems first", "problems_first");
    }
    if (section.type === "trend") {
      entityField(fields, section, "entity", "Entity");
      field(fields, section, "name", "Name");
      iconField(fields, section);
      selectField(fields, section, "window", "Time span", [["", "24 hours (default)"], ["90m", "90 minutes"], ["6h", "6 hours"], ["7d", "7 days"]]);
      numberField(fields, section, "points", "Points", "48");
      numberField(fields, section, "precision", "Decimals");
      numberField(fields, section, "floor", "Lowest value shown");
      const stats = [["", "(default)"], ["peak", "Peak"], ["avg", "Average"], ["min", "Minimum"], ["max", "Maximum"]];
      selectField(fields, section, "stat1", "First figure", stats); selectField(fields, section, "stat2", "Second figure", stats);
      thresholdsField(fields, section);
    }
    if (fields.children.length) box.append(fields);
    if (section.type === "alerts") {
      entities(box, section, "Rules", {slots: false, key: "rules", noun: "rule", facts: ruleFacts, fields: ruleFields, domains: null, adds: entity => ({entity})});
      const footer = element("div", undefined, "fields"); footerField(footer, section); box.append(footer);
    } else if (info.items) {
      const facts = section.type === "status" ? statusFacts : item => valueFacts(item, section.type === "gauge" ? "gauge" : "numeric");
      entities(box, section, "Items", {slots: false, noun: "item", facts, fields: itemFields(section), domains: null});
    }
    advanced(box, section, "Advanced (all options of this section as JSON)");
    parent.append(box);
  }

  function renderData(box, panel, card) {
    layoutPicker(box, card);
    const fields = element("div", undefined, "fields");
    for (const spec of (CARD_INFO.cardData?.fields || []).filter(spec => spec.key !== "layout")) optionField(fields, card, spec);
    if (fields.children.length) box.append(fields);
    const head = element("div", undefined, "section-title"), sections = Array.isArray(card.sections) ? card.sections : [];
    head.append(element("h3", "Sections"), element("span", undefined, "grow"), element("span", `${sections.length} of ${MAX_SECTIONS}`, "count"));
    const add = element("button", undefined, "btn"); add.type = "button"; add.append(mdi("plus"), "Add section");
    add.disabled = sections.length >= MAX_SECTIONS; if (add.disabled) add.title = `A data page has at most ${MAX_SECTIONS} sections`;
    add.setAttribute("aria-haspopup", "menu");
    add.onclick = event => { event.stopPropagation(); typeMenu(add, type => { (card.sections ||= []).push(newSection(type)); changed(); render(); }); };
    head.append(add); box.append(head);
    if (!Array.isArray(card.sections)) { box.append(element("p", "No sections yet. Add one; the page shows up to four.", "hint")); return; }
    card.sections.forEach((section, index) => {
      if (section && typeof section === "object") sectionCard(box, card, section, index);
      else box.append(element("p", `Section ${index + 1} is not an object: fix it under Advanced.`, "err"));
    });
  }

  window.DataEditor = {render: renderData, places, levelFor, TYPES};
})();
