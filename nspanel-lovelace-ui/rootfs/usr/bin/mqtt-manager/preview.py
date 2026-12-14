"""Render a draft configuration offline, for the editor's Preview tab.

Cards are built by the same ``card_factory`` and ``Screensaver`` classes the
running panel uses, against a fake panel whose output queue only records the
commands. Nothing is sent to MQTT or to a real panel.
"""
import datetime
import logging
import threading
import time

from dateutil import tz

import config_manager
import device
import libs.home_assistant
import libs.panel_cmd
from ha_cards import Screensaver, card_factory
from libs.icon_mapping import icons
from libs.panel_format import format_date_text, format_time_text


class CapturingQueue:
    """Stands in for the panel's output queue and keeps what would have been sent."""

    def __init__(self):
        self.commands = []

    def put(self, item):
        self.commands.append(item[1])


class PreviewPanel:
    """The subset of LovelaceUIPanel that cards read while rendering."""

    def __init__(self, name, settings):
        self.name = name
        self.settings = settings
        self.msg_out_queue = CapturingQueue()
        self.sendTopic = "preview"
        self.model = settings.get("model", "eu")
        self.temp_unit = settings.get("temp_unit", "celsius")
        self.cards = {}
        self.hidden_cards = {}
        self.current_card = None  # never shown: a card's deferred resend (cardData) does nothing
        self.navigate_keys = {}

    def searchCard(self, iid):
        if iid in self.navigate_keys:
            iid = self.navigate_keys[iid]
        return self.cards.get(iid) or self.hidden_cards.get(iid)


def _panel_settings(config, name):
    settings = dict(config["nspanels"][name])
    settings.setdefault("timeZone", config.get("timeZone", "Europe/Berlin"))
    settings.setdefault("locale", config.get("locale", "en_US"))
    settings.setdefault("hiddenCards", config.get("hiddenCards", []))
    settings.setdefault("timeFormat", "%H:%M")
    settings.setdefault("dateFormat", "EEEE, dd.MMMM yyyy")
    return settings


def _wait_for_entities(entity_ids, wait_seconds):
    cache = libs.home_assistant.home_assistant_entity_state_cache
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline and any(e not in cache for e in entity_ids):
        time.sleep(0.05)


def _build(panel, settings, errors):
    """Create the cards the way LovelaceUIPanel.__init__ does, without its side effects."""
    cards = []
    for hidden, key in ((False, "cards"), (True, "hiddenCards")):
        for position, config in enumerate(settings.get(key) or []):
            iid, card = card_factory(settings["locale"], config, panel)
            if not card:
                errors.append(f"Card type {config.get('type')!r} is not supported and was skipped.")
                continue
            card.hidden = hidden
            card.preview_index = position  # index in its own list, so the editor can find the card
            carousel = not hidden and config.get("type") != "cardDoorbell"  # a doorbell page is never navigated to
            (panel.cards if carousel else panel.hidden_cards)[iid] = card
            if card.navigate_key:
                panel.navigate_keys[card.navigate_key] = iid
            cards.append(card)
    top = list(panel.cards.values())
    if len(top) > 1:
        for index, card in enumerate(top):
            card.iid_prev = top[index - 1].iid
            card.iid_next = top[(index + 1) % len(top)].iid
    return cards


_CHAR_TO_NAME = {}


def _icon_names(commands):
    """Map each single-character icon used in the commands back to its mdi icon name."""
    if not _CHAR_TO_NAME:
        for name, char in icons.items():
            _CHAR_TO_NAME.setdefault(char, name)
    used = {}
    for command in commands:
        for field in command.replace("|", "~").split("~"):  # shutter icons arrive as "up|stop|down|..."
            if len(field) == 3 and field[1] == "¬":  # grid icon with a forced font: "<icon>¬<font id>"
                field = field[0]
            if len(field) == 1 and field in _CHAR_TO_NAME:
                used[field] = _CHAR_TO_NAME[field]
    return used


def _drain(panel):
    commands, panel.msg_out_queue.commands = panel.msg_out_queue.commands, []
    return commands


def _safe_render(card, errors):
    """Render one card; a card that fails is reported and skipped instead of hiding the rest."""
    try:
        card.render()
        return True
    except Exception as exc:
        logging.exception("Preview could not render %s", card.type)
        errors.append(f"Could not render {card.config.get('title') or card.type}: {exc}")
        return False


# Entity ids the panel handles itself (links to other cards, fixed text, empty slots): Home Assistant never
# has a state for them, so waiting for one would always run the full timeout.
_PANEL_DOMAINS = {"navigate", "iText", "delete", "iid"}


def _card_entities(panel, settings):
    ids = set()
    for card in list(panel.cards.values()) + list(panel.hidden_cards.values()):
        ids.update(e for e in card.get_entities()
                   if e != card.iid and isinstance(e, str) and e.split(".", 1)[0] not in _PANEL_DOMAINS)
    return ids


def render_preview(draft_yaml, panel_name=None, wait_seconds=2.0):
    """Return what each card and the screensaver of ``panel_name`` would send to the panel."""
    result = {"panels": [], "panel": None, "model": None, "device": None, "setup": [], "cards": [],
              "screensaver": {"commands": []}, "time": "", "date": "", "icons": {}, "errors": []}
    errors = result["errors"]
    try:
        config = config_manager.parse_yaml(draft_yaml)
        panels = config.get("nspanels")
        if not isinstance(panels, dict) or not panels:
            raise config_manager.ConfigError("The configuration has no panels.")
    except (config_manager.ConfigError, ValueError, TypeError, AttributeError) as exc:
        errors.append(str(exc) or "Invalid configuration.")
        return result
    result["panels"] = sorted(panels)
    name = panel_name if panel_name in panels else result["panels"][0]
    result["panel"] = name
    try:
        settings = _panel_settings(config, name)
        panel = PreviewPanel(name, settings)
        result["model"] = panel.model
        info = device.announced(name)
        if info is not None:
            result["device"] = info.as_dict()
        cards = _build(panel, settings, errors)
        saver_config = settings.get("screensaver")
        screensaver = Screensaver(settings["locale"], saver_config, panel) if isinstance(saver_config, dict) and saver_config else None

        # First pass subscribes to unseen entities; then wait (bounded) for their values.
        wanted = _card_entities(panel, settings)
        if screensaver:
            wanted.update(screensaver.get_entities())
        for card in cards:
            _safe_render(card, errors)
        if screensaver:
            _safe_render(screensaver, errors)
        _drain(panel)
        _wait_for_entities(wanted, wait_seconds)

        for card in cards:
            if hasattr(card, "invalidate"):
                card.invalidate()  # like a page switch: cards that send only changes (cardData) send everything
            if _safe_render(card, errors):
                result["cards"].append({"iid": card.iid, "type": card.type, "title": card.title,
                                        "hidden": card.hidden, "index": card.preview_index,
                                        "commands": _drain(panel)})
            _drain(panel)
        if screensaver:
            screensaver.invalidate()
            if _safe_render(screensaver, errors):
                result["screensaver"] = {"type": screensaver.type, "commands": _drain(panel)}
            _drain(panel)
        result["icons"] = _icon_names([c for card in result["cards"] for c in card["commands"]]
                                      + result["screensaver"]["commands"])
        now = datetime.datetime.now(tz.gettz(settings["timeZone"]))
        for key, formatter in (("time", format_time_text), ("date", format_date_text)):
            try:
                result[key] = formatter(settings, now)
            except Exception as exc:  # e.g. a malformed timeFormat or dateFormat
                errors.append(f"Could not format the {key}: {exc}")
        result["setup"] = _setup_commands(settings, result["time"], result["date"])
    except Exception as exc:  # a bad draft must never break the editor
        logging.exception("Preview failed")
        errors.append(f"Preview failed: {exc}")
    return result


def _setup_commands(settings, time_text, date_text):
    """What the panel is sent before its first page (LovelaceUIPanel.dimmode, update_time, update_date), so a
    preview that runs the panel's own code (model custom) starts from the same background and clock."""
    background = settings.get("defaultBackgroundColor", "ha-dark")
    background = {"ha-dark": 6371, "black": 0}.get(background, background)
    return [f"dimmode~10~100~{background}~~{settings.get('featExperimentalSliders', 0)}",
            f"time~{time_text}~", f"date~{date_text}"]


def _sample_state(entity_id, state, **attributes):
    return {"entity_id": entity_id, "state": state, "attributes": attributes, "context": {}}


SAMPLE_STATES = {s["entity_id"]: s for s in (
    _sample_state("light.preview_sample_1", "on", friendly_name="Ceiling", brightness=200),
    _sample_state("light.preview_sample_2", "off", friendly_name="Lamp"),
    _sample_state("switch.preview_sample_3", "on", friendly_name="Fan"),
    _sample_state("sensor.preview_sample_4", "21.5", friendly_name="Temperature", unit_of_measurement="\u00b0C"),
    _sample_state("light.preview_sample_5", "on", friendly_name="Porch", brightness=120),
    _sample_state("switch.preview_sample_6", "off", friendly_name="Heater"),
    _sample_state("climate.preview_sample_7", "heat", friendly_name="Thermostat", temperature=21,
                  current_temperature=19.5, min_temp=7, max_temp=35, target_temp_step=0.5,
                  hvac_modes=["off", "heat", "auto"], hvac_action="heating", supported_features=1),
)}

# Card types the offline layout can draw (see frontend/layouts/<model>.json). Thumbnails use us-p.
SAMPLES = {
    "cardEntities": {"type": "cardEntities", "title": "Entities", "entities": [
        {"entity": "light.preview_sample_1"}, {"entity": "light.preview_sample_2"},
        {"entity": "switch.preview_sample_3"}, {"entity": "sensor.preview_sample_4"}]},
    "cardGrid": {"type": "cardGrid", "title": "Grid", "entities": [
        {"entity": entity_id} for entity_id in ("light.preview_sample_1", "light.preview_sample_2",
                                                "switch.preview_sample_3", "light.preview_sample_5",
                                                "switch.preview_sample_6", "sensor.preview_sample_4")]},
    "cardThermo": {"type": "cardThermo", "title": "Thermostat", "entity": "climate.preview_sample_7"},
}
_sample_lock = threading.Lock()


def render_thumbnails():
    """Render one sample card per drawable type, from fixed fake entities.

    The fake states are put in the shared state cache only while rendering and are
    always removed again. A failing type reports its error and does not affect the others.
    """
    cache = libs.home_assistant.home_assistant_entity_state_cache
    results = {}
    with _sample_lock:
        cache.update(SAMPLE_STATES)
        try:
            for card_type, sample in SAMPLES.items():
                errors, commands = [], []
                try:
                    settings = {"locale": "en_US", "timeZone": "UTC", "model": "us-p", "cards": [dict(sample)]}
                    panel = PreviewPanel("thumbnail", settings)
                    for card in _build(panel, settings, errors):
                        if _safe_render(card, errors):
                            commands = _drain(panel)
                except Exception as exc:
                    logging.exception("Thumbnail failed for %s", card_type)
                    errors.append(f"Could not render {card_type}: {exc}")
                results[card_type] = {"type": card_type, "commands": commands,
                                      "icons": _icon_names(commands), "errors": errors}
        finally:
            for entity_id in SAMPLE_STATES:
                cache.pop(entity_id, None)
    return results
