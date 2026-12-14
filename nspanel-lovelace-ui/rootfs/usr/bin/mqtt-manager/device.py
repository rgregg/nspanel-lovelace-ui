"""Device types: Nextion NSPanels, and panels that run their own firmware (`model: custom`).

A panel running other firmware announces itself with extra `key=value` fields after the usual four:

    event,startup,<display version>,<model>[,<key>=<value>]...
    event,startup,55,eu,device=nightstand-screen,fw=v1.4,screen=800x480,caps=cardData+touch+lux

`device=` says it is not a Nextion/Tasmota NSPanel, so it is never sent a TFT update. The first two fields stay
the NSPanel protocol level it speaks, so add-ons that do not read the extra fields behave as before.
"""
from dataclasses import dataclass, field

NSPANEL_MODELS = ("eu", "us-p", "us-l")
CUSTOM = "custom"
MODELS = NSPANEL_MODELS + (CUSTOM,)
# Card types a Nextion NSPanel has no page for.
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

    def supports(self, capability):
        return capability in self.caps

    def describe(self):
        parts = [self.id]
        if self.firmware:
            parts.append(self.firmware)
        if self.screen:
            parts.append(self.screen)
        text = " ".join(parts)
        return f"{text} ({', '.join(sorted(self.caps))})" if self.caps else text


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
    return DeviceInfo(values["device"], values.get("fw", ""), values.get("screen", ""), caps)
