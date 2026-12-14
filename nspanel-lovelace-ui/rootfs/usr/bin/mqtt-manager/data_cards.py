"""cardData: read-only data pages (stat tiles, status lists, trends, gauges, problems).

For panels that draw their own pages from these messages (the nightstand-screen ESP32 firmware, which
reports itself as an NSPanel). A Nextion NSPanel has no cardData page; it is never sent one unless a
panel's config asks for it. Wire format (fields separated by ~):

    pageType~cardData
    entityUpd~<title>~<prev nav, 6 fields>~<next nav, 6 fields>~<layout>~<page>~<pages>
             ~<problems>~<problem level>~<problems card>~<n sections>~<section type>...
    sectionUpd~<i>~<type>~<title>~<summary>~<columns>~<n items>~<item fields>...
    trendUpd~<i>~<item>~<lo>~<hi>~<v,v,...>        values 0-255 between lo and hi; empty = no data

Item fields by section type:
    stats   entity~icon~label~value~unit~sub~level~trend(1/0)
    status  entity~state~name~detail                      state: up, warn, down, unknown
    gauge   entity~name~value~unit~sub~permille~level
    alerts  entity~severity~title~sub                     severity: critical, serious, warning, note
    trend   entity~icon~label~value~unit~stat1~stat2~level

level: "" none, 0 ok, 1 warning, 2 serious, 3 critical. Only what changed is sent again: the header
when it changes, each section when its text changes, each sparkline when its points change.
"""
import logging
import math
import threading
import time
from datetime import datetime, timezone

import libs.ha_history
import libs.home_assistant
import libs.panel_cmd
import panel_cards
from libs.icon_mapping import get_icon_char
from libs.sensor_display import format_sensor_value

LAYOUTS = ("full", "top-bottom", "columns", "columns-60", "grid")
SECTION_TYPES = ("stats", "status", "trend", "gauge", "alerts")
SEVERITIES = ("warning", "serious", "critical")
LEVEL = {"ok": 0, "warning": 1, "serious": 2, "critical": 3}
SEVERITY_ORDER = {"critical": 0, "serious": 1, "warning": 2, "note": 3}
UP_STATES = {"on", "home", "online", "connected", "running", "ok", "up", "true", "open", "idle", "playing"}
DOWN_STATES = {"off", "unavailable", "unknown", "not_home", "offline", "disconnected", "down", "false",
               "problem", "error", "stopped", "closed", "none", ""}
DEFAULT_WINDOW = "24h"
DEFAULT_POINTS = 48
MIN_SEND_INTERVAL = 1.0  # seconds between two sends of the same card; later changes are coalesced


def _clean(text):
    """No ~ in a field (it splits the message); newlines become spaces except where a field allows them."""
    return str(text).replace("~", "-").replace("\r", "").replace("\n", " ")


def is_template(value):
    return isinstance(value, str) and (value.startswith("ha:") or "{{" in value or "{%" in value)


def window_hours(window):
    """'24h' -> 24, '90m' -> 1.5, '7d' -> 168. Anything else is the 24 h default."""
    if isinstance(window, (int, float)) and window > 0:
        return float(window)
    text = str(window or DEFAULT_WINDOW).strip().lower()
    try:
        number, unit = float(text[:-1]), text[-1]
    except ValueError:
        return 24.0
    factor = {"m": 1 / 60, "h": 1, "d": 24}.get(unit)
    return number * factor if factor and number > 0 else 24.0


def relative_age(seconds):
    """A short age: '45 s', '14 min', '3 h', '12 d'."""
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds} s"
    if seconds < 3600:
        return f"{seconds // 60} min"
    if seconds < 86400:
        return f"{seconds // 3600} h"
    return f"{seconds // 86400} d"


def _parse_time(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def format_number(value, precision=None):
    """A number as text: the configured or HA display precision, else 0-2 decimals by size."""
    if precision is not None:
        return format_sensor_value(str(value), precision)
    magnitude = abs(value)
    digits = 0 if magnitude >= 100 or value == int(value) else (1 if magnitude >= 10 else 2)
    text = f"{value:.{digits}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def level_for(number, thresholds):
    """thresholds: {warning: 70, serious: 80, critical: 90} (higher is worse), or with `below: true`
    (lower is worse, e.g. UPS runtime). Returns '' without thresholds or a number."""
    if not isinstance(thresholds, dict) or number is None:
        return ""
    below = bool(thresholds.get("below"))
    level = 0
    for name in SEVERITIES:
        limit = thresholds.get(name)
        if not isinstance(limit, (int, float)):
            continue
        if (number <= limit) if below else (number >= limit):
            level = LEVEL[name]
    return str(level)


class DataCard(panel_cards.Card):
    def __init__(self, locale, config, panel):
        super().__init__(locale, config, panel)
        self.layout = config.get("layout", "full") if config.get("layout") in LAYOUTS else "full"
        self.sections = [s for s in config.get("sections", []) if isinstance(s, dict) and s.get("type") in SECTION_TYPES][:4]
        # Other cards look for HAEntity objects here (navigation, iid lookups); a data card has none.
        self.entities = []
        self._lock = threading.Lock()
        self._sent = {}
        self._last_send = 0.0
        self._timer = None

    # ------------------------------------------------------------ what the card listens to

    def _section_entities(self, section):
        found = []
        if section.get("entity"):
            found.append(section["entity"])
        for item in section.get("entities", []) + section.get("rules", []):
            if isinstance(item, dict) and isinstance(item.get("entity"), str):
                found.append(item["entity"])
        return found

    def get_iid_entities(self):
        return []

    def navigation_entities(self):
        return []

    def get_entities(self):
        found = []
        for section in self.sections:
            found.extend(self._section_entities(section))
        # Problems on any data card of this panel feed the header badge.
        for card in self._panel_data_cards():
            for section in card.sections:
                if section.get("type") == "alerts":
                    found.extend(self._section_entities(section))
        return list(dict.fromkeys(found)) + [self.iid]

    def _panel_data_cards(self):
        cards = list(getattr(self.panel, "cards", {}).values()) + list(getattr(self.panel, "hidden_cards", {}).values())
        return [c for c in cards if isinstance(c, DataCard)] or [self]

    # ------------------------------------------------------------ values

    def _text(self, value, display=None):
        """Config text: a template is rendered, and the card shown (`display`, default this one) is
        rendered again when the template's result changes."""
        if value is None:
            return ""
        if is_template(value):
            result = libs.home_assistant.get_template(value, display or self.iid)
            return "" if result is None else str(result)
        return str(value)

    def _state(self, entity_id):
        return libs.home_assistant.get_entity_data(entity_id) if entity_id else None

    def _number(self, entity_id, item):
        """The item's numeric value, or None."""
        raw = self._text(item["value"]) if "value" in item else (self._state(entity_id) or {}).get("state")
        try:
            number = float(raw)
        except (TypeError, ValueError):
            return None
        return number if math.isfinite(number) else None

    def _value_text(self, entity_id, item):
        """(value, unit, number) as shown: number formatted, unit from config or the entity."""
        state = self._state(entity_id) or {}
        attributes = state.get("attributes") or {}
        unit = item["unit"] if "unit" in item else attributes.get("unit_of_measurement", "")
        number = self._number(entity_id, item)
        if number is not None:
            precision = item.get("precision")
            if precision is None:
                precision = libs.home_assistant.sensor_display_precision.get(entity_id)
            return format_number(number, precision), self._text(unit), number
        raw = self._text(item["value"]) if "value" in item else state.get("state", "")
        if raw in (None, "unavailable", "unknown", ""):
            return "--", "", None
        return str(raw), self._text(unit) if "unit" in item else "", None

    def _name(self, entity_id, item):
        if "name" in item:
            return self._text(item["name"])
        state = self._state(entity_id) or {}
        return (state.get("attributes") or {}).get("friendly_name", entity_id or "")

    def _icon(self, entity_id, item):
        icon = item.get("icon")
        if not icon:
            state = self._state(entity_id) or {}
            icon = (state.get("attributes") or {}).get("icon")
        return get_icon_char(icon) if icon else ""

    def _level(self, entity_id, item, number):
        if "level" in item:
            text = self._text(item["level"]).strip().lower()
            return str(LEVEL[text]) if text in LEVEL else ""
        return level_for(number, item.get("thresholds"))

    def _age(self, entity_id):
        changed = _parse_time((self._state(entity_id) or {}).get("last_changed"))
        return None if changed is None else (datetime.now(timezone.utc) - changed).total_seconds()

    # ------------------------------------------------------------ sections

    def _stats(self, section):
        items = []
        for item in section.get("entities", []):
            entity_id = item.get("entity", "")
            value, unit, number = self._value_text(entity_id, item)
            trend = "1" if item.get("trend") else "0"
            items.append([entity_id, self._icon(entity_id, item), self._name(entity_id, item), value, unit,
                          self._text(item.get("sub", "")), self._level(entity_id, item, number), trend])
        return "", items

    def _status_state(self, entity_id, item):
        if "state" in item:
            text = self._text(item["state"]).strip().lower()
            return text if text in ("up", "warn", "down", "unknown") else ("up" if text in UP_STATES else "down")
        state = self._state(entity_id)
        if state is None:
            return "unknown"
        value = str(state.get("state", "")).lower()
        if (state.get("attributes") or {}).get("device_class") == "problem":
            return "down" if value == "on" else ("up" if value == "off" else "unknown")
        if value in UP_STATES:
            up = True
        elif value in DOWN_STATES:
            up = False
        else:
            up = True  # a sensor with some other value (a version, a count) is there
        if up and "warning" in item and self._text(item["warning"]).strip().lower() in ("true", "1", "yes", "on"):
            return "warn"
        return "up" if up else "down"

    def _status(self, section):
        rows = []
        for index, item in enumerate(section.get("entities", [])):
            entity_id = item.get("entity", "")
            state = self._status_state(entity_id, item)
            if "detail" in item:
                detail = self._text(item["detail"])
            else:
                age = self._age(entity_id)
                detail = "" if age is None else ("for " if state != "up" else "up ") + relative_age(age)
            rows.append((index, [entity_id, state, self._name(entity_id, item), detail]))
        if section.get("sort") == "problems_first":
            rank = {"down": 0, "warn": 1, "unknown": 2, "up": 3}
            rows.sort(key=lambda row: (rank[row[1][1]], row[0]))
        up = sum(1 for _, row in rows if row[1] == "up")
        summary = section["summary"] if "summary" in section else (f"{up} of {len(rows)} up" if rows else "")
        return self._text(summary), [row for _, row in rows]

    def _gauge(self, section):
        items = []
        for item in section.get("entities", []):
            entity_id = item.get("entity", "")
            value, unit, number = self._value_text(entity_id, item)
            low, high = float(item.get("min", 0)), float(item.get("max", 100))
            permille = 0 if number is None or high <= low else int(round(1000 * min(max((number - low) / (high - low), 0), 1)))
            items.append([entity_id, self._name(entity_id, item), value, unit, self._text(item.get("sub", "")),
                          str(permille), self._level(entity_id, item, number)])
        return "", items

    def _trend(self, section):
        entity_id = section.get("entity", "")
        value, unit, number = self._value_text(entity_id, section)
        series = self._series(entity_id, section)
        stats = [v for v in series if v is not None]
        stat1 = section.get("stat1", "peak")
        stat2 = section.get("stat2", "avg")

        def stat(kind):
            if not stats or kind not in ("peak", "min", "avg", "max"):
                return ""
            figure = {"peak": max, "max": max, "min": min, "avg": lambda v: sum(v) / len(v)}[kind](stats)
            return f"{kind} {format_number(figure, section.get('precision'))}"

        item = [entity_id, self._icon(entity_id, section), self._name(entity_id, section), value, unit,
                stat(stat1), stat(stat2), self._level(entity_id, section, number)]
        window = str(section.get("window", DEFAULT_WINDOW))
        return f"-{window}", [item]

    def problems(self, section, display=None):
        """[(severity, title, sub, entity)] for the rules of an alerts section that are true now.
        `display` is the card being shown, when it is another card counting problems for its badge."""
        found = []
        for rule in section.get("rules", []):
            if not isinstance(rule, dict):
                continue
            entity_id = rule.get("entity", "")
            if "when" in rule:
                active = self._text(rule["when"], display).strip().lower() in ("true", "1", "yes", "on")
            elif entity_id:
                state = self._state(entity_id) or {}
                active = str(state.get("state", "")).lower() == str(rule.get("state", "on")).lower()
            else:
                active = False
            if not active:
                continue
            severity = rule.get("severity", "warning")
            if severity not in SEVERITIES:
                severity = "warning"
            title = self._text(rule.get("title", ""), display) or self._name(entity_id, {})
            if "sub" in rule:
                sub = self._text(rule["sub"], display)
            else:
                age = self._age(entity_id)
                sub = "" if age is None else relative_age(age)
            found.append((severity, title, sub, entity_id))
        found.sort(key=lambda p: SEVERITY_ORDER[p[0]])
        return found

    def _alerts(self, section):
        items = [[entity_id, severity, title, sub] for severity, title, sub, entity_id in self.problems(section)]
        for line in section.get("footer", []):
            text = self._text(line).strip()
            if text:
                items.append(["", "note", text, ""])
        summary = section.get("summary", "")
        return self._text(summary), items

    # ------------------------------------------------------------ sparklines

    def _series(self, entity_id, item):
        if not entity_id:
            return []
        # A stat tile names its window in `trend` ("trend: 7d"); a trend section in `window`.
        window = item.get("window") or (item.get("trend") if isinstance(item.get("trend"), str) else None)
        return libs.ha_history.get_series(entity_id, window_hours(window or DEFAULT_WINDOW),
                                          int(item.get("points", DEFAULT_POINTS)))

    @staticmethod
    def scale_series(series, floor=None):
        """(lo, hi, 'v,v,...') with values 0-255; missing points are empty."""
        values = [v for v in series if v is not None]
        if not values:
            return "", "", ""
        lo = min(values) if floor is None else min(float(floor), min(values))
        hi = max(values)
        if hi <= lo:
            hi = lo + 1
        points = ",".join("" if v is None else str(int(round(255 * (v - lo) / (hi - lo)))) for v in series)
        return format_number(lo), format_number(hi), points

    # ------------------------------------------------------------ header

    def _page_position(self):
        cards = list(getattr(self.panel, "cards", {}).values())
        if self in cards:
            return cards.index(self), len(cards)
        return -1, len(cards)

    def _badge(self):
        count, level, target = 0, "", ""
        for card in self._panel_data_cards():
            for section in card.sections:
                if section.get("type") != "alerts":
                    continue
                if not target:
                    target = f"navigate.{card.navigate_key or card.iid}"
                problems = card.problems(section, display=self.iid)
                count += len(problems)
                for severity, *_ in problems:
                    level = str(max(int(level or 0), LEVEL[severity]))
        return str(count), level if count else "0", target

    def _nav(self):
        left = right = "delete~~~~~"
        if self.hidden:
            icon = (self.config.get("navItem1") or {}).get("icon", "mdi:arrow-up-bold")
            left = panel_cards.Entity(self.locale, {"entity": "navigate.UP", "icon": icon, "color": [255, 255, 255]},
                                      self.panel).render()[1:]
        elif self.iid_prev:
            left = panel_cards.Entity(self.locale, {"entity": f"navigate.{self.iid_prev}", "icon": "mdi:arrow-left-bold",
                                                    "color": [255, 255, 255]}, self.panel).render()[1:]
        if self.iid_next and not self.hidden:
            right = panel_cards.Entity(self.locale, {"entity": f"navigate.{self.iid_next}", "icon": "mdi:arrow-right-bold",
                                                     "color": [255, 255, 255]}, self.panel).render()[1:]
        return f"{left}~{right}"

    # ------------------------------------------------------------ messages

    def messages(self):
        """Every message the page is made of, as (key, payload), header first."""
        page, pages = self._page_position()
        count, level, target = self._badge()
        types = [s["type"] for s in self.sections]
        header = "~".join([_clean(self.title), self._nav(), self.layout, str(page), str(pages), count, level, target,
                           str(len(types))] + types)
        out = [("header", f"entityUpd~{header}")]
        builders = {"stats": self._stats, "status": self._status, "gauge": self._gauge, "alerts": self._alerts,
                    "trend": self._trend}
        for index, section in enumerate(self.sections):
            try:
                summary, items = builders[section["type"]](section)
            except Exception:
                logging.exception("cardData %s: section %d failed", self.title, index)
                summary, items = "", []
            columns = str(section.get("columns", 0))
            fields = [str(index), section["type"], _clean(self._text(section.get("title", ""))), _clean(summary), columns,
                      str(len(items))]
            for item in items:
                fields.extend(_clean(f) for f in item)
            out.append((f"section{index}", "sectionUpd~" + "~".join(fields)))
            for item_index, item in enumerate(self._trend_items(section)):
                lo, hi, points = self.scale_series(self._series(item.get("entity", ""), item), item.get("floor"))
                out.append((f"trend{index}.{item_index}", f"trendUpd~{index}~{item_index}~{lo}~{hi}~{points}"))
        return out

    @staticmethod
    def _trend_items(section):
        if section["type"] == "trend":
            return [section]
        if section["type"] == "stats":
            return [item if item.get("trend") else {} for item in section.get("entities", [])]
        return []

    def invalidate(self):
        """A new page view: send everything again."""
        with self._lock:
            self._sent = {}

    def render(self):
        with self._lock:
            wait = self._last_send + MIN_SEND_INTERVAL - time.monotonic()
            if self._sent and wait > 0:
                if self._timer is None:
                    self._timer = threading.Timer(wait, self._deferred)
                    self._timer.daemon = True
                    self._timer.start()
                return
            self._send()

    def _deferred(self):
        with self._lock:
            self._timer = None
            if self.panel.current_card is self:
                self._send()

    def _send(self):
        for key, payload in self.messages():
            if self._sent.get(key) == payload:
                continue
            if key.startswith("trend") and payload.endswith("~~~") and key not in self._sent:
                self._sent[key] = payload  # no history (yet): nothing to draw
                continue
            self._sent[key] = payload
            libs.panel_cmd.custom_send(self.panel.msg_out_queue, self.panel.sendTopic, payload)
        self._last_send = time.monotonic()
