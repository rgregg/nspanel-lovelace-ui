"""Device types: Nextion NSPanels, and panels that run their own firmware (`model: custom`).

A panel running other firmware announces itself with extra `key=value` fields after the usual four:

    event,startup,<display version>,<model>[,<key>=<value>]...
    event,startup,55,eu,device=nightstand-screen,fw=v1.4,screen=800x480,board=crowpanel-7,caps=cardData+touch+lux

`device=` says it is not a Nextion/Tasmota NSPanel, so it is never sent a TFT update. The first two fields stay
the NSPanel protocol level it speaks, so add-ons that do not read the extra fields behave as before.
"""
from dataclasses import dataclass, field
import threading
import time

NSPANEL_MODELS = ("eu", "us-p", "us-l")
CUSTOM = "custom"
MODELS = NSPANEL_MODELS + (CUSTOM,)
# Card types only `model: custom` panels may have. cardDoorbell is not one: a panel kept on an NSPanel model
# but running nightstand-screen firmware (nightstand_dev) can show it, and the panel shows it only when the
# device announces the `doorbell` capability (a Nextion never does; panel.doorbell_supported).
CUSTOM_ONLY_CARDS = ("cardData",)


def model_of(settings):
    return settings.get("model", "eu")


def is_custom(settings):
    """True for a panel configured as `model: custom` (its own firmware, no Nextion, no Tasmota)."""
    return model_of(settings) == CUSTOM


def card_supported(settings, card_type):
    """Whether a card type can be shown on this panel's device type."""
    return card_type not in CUSTOM_ONLY_CARDS or is_custom(settings)


@dataclass
class DeviceInfo:
    """What a custom-firmware device said about itself in its startup event."""
    id: str
    firmware: str = ""
    screen: str = ""
    caps: frozenset = field(default_factory=frozenset)
    board: str = ""  # which board drew it (nightstand-screen: sunton-4.3, crowpanel-7, waveshare-7b)

    def supports(self, capability):
        return capability in self.caps

    def describe(self):
        parts = [self.id]
        if self.firmware:
            parts.append(self.firmware)
        if self.screen:
            parts.append(self.screen)
        if self.board:
            parts.append(self.board)
        text = " ".join(parts)
        return f"{text} ({', '.join(sorted(self.caps))})" if self.caps else text

    def as_dict(self):
        return {"device": self.id, "firmware": self.firmware, "screen": self.screen, "board": self.board,
                "caps": sorted(self.caps)}


def parse_startup(fields):
    """DeviceInfo from a split `event,startup,...` message, or None for a device that does not announce
    itself (a Nextion NSPanel, or older custom firmware)."""
    values = {}
    for item in fields[4:]:
        key, sep, value = item.partition("=")
        if sep and key.strip():
            values[key.strip()] = value.strip()
    if not values.get("device"):
        return None
    caps = frozenset(c for c in values.get("caps", "").split("+") if c)
    return DeviceInfo(values["device"], values.get("fw", ""), values.get("screen", ""), caps, values.get("board", ""))


# What each running panel's device last announced, by panel name, for the editor's preview (which runs in
# another thread and draws a custom panel at its real size with its own board's code).
_announced = {}
_announced_lock = threading.Lock()


def remember(panel_name, info):
    with _announced_lock:
        if info is None:
            _announced.pop(panel_name, None)
        else:
            _announced[panel_name] = info


def announced(panel_name):
    """The DeviceInfo the panel's device last announced, or None."""
    with _announced_lock:
        return _announced.get(panel_name)


# When each panel last sent anything (any message on its receive topic), by panel name: the editor shows
# which screens have been heard from since the add-on started.
_heard = {}


def heard(panel_name, now=None):
    with _announced_lock:
        _heard[panel_name] = time.time() if now is None else now


def status(now=None):
    """For each panel heard from or announced since the add-on started: seconds since it was last heard, and
    what it announced. Panels missing here have not sent anything since the add-on started."""
    now = time.time() if now is None else now
    with _announced_lock:
        names = set(_heard) | set(_announced)
        return {name: {"heardSecondsAgo": round(now - _heard[name]) if name in _heard else None,
                       "device": _announced[name].as_dict() if name in _announced else None} for name in sorted(names)}
