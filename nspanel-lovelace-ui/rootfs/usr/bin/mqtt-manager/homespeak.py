"""Homespeak's rings and alerts on a panel, as the notification pop-up (Homespeak issue #97).

Homespeak (a voice assistant for the house) keeps the timers, alarms and text alerts; its own screens draw them.
A panel here shows them only when its settings opt in (`homespeak:` on the panel) and the top-level `homespeak:`
says where Homespeak is:

    homespeak:
      url: https://homespeak.example:8780
      token: <an API token of scope events+timers>    # or token_file: /config/homespeak_token
      ca_file: /config/homespeak.crt   # only for a Homespeak with a self-signed certificate (the certificate)
    nspanels:
      kitchen:
        homespeak: { names: [kitchen-panel], area: Kitchen }

One thread asks Homespeak every 2 s for its timers (GET /api/timers) and the alerts up (GET /api/events?active=1)
and hands both to every opted-in panel's own thread. Each panel picks one thing to show, in this order:

- an urgent alert for it (its `to` is empty, or names one of the panel's names or its area): Got it, until it is
  acknowledged anywhere; closed with the X it comes back after a minute;
- a timer or alarm ringing anywhere in the house (any screen can stop any ring): a timer offers +1 min and Stop, an
  alarm Snooze and Stop;
- a normal alert for it, for its first minute: Close and Got it;
- info alerts show nothing.

The doorbell page is above a ring or a normal alert (it is never covered). The buttons call Homespeak's API
(POST /api/timers/stop|snooze|extend, POST /api/events/<id>/ack). When nothing is left to show the panel goes back
to the page it was on.
"""
import json
import logging
import os
import ssl
import threading
import time
import urllib.error
import urllib.request

POLL_S = 2.0
NORMAL_S = 60.0          # a normal alert pops up for its first minute (then it would be a chip, which a panel lacks)
CLOSED_S = 60.0          # an urgent alert closed with the X comes back after this
TIMEOUT_S = 5.0
PREFIX = "hs:"           # the pop-up's entity id: hs:<kind>:<id>

RED, AMBER, WHITE = 63488, 64992, 65535   # RGB565

log = logging.getLogger("homespeak")


# --- settings ----------------------------------------------------------------------------------------

def server_settings(settings):
    """The top-level `homespeak:` block: {url, token, ca_file}, or None when it is off or incomplete."""
    hs = settings.get("homespeak") if isinstance(settings, dict) else None
    if not isinstance(hs, dict):
        return None
    url = str(hs.get("url") or "").strip().rstrip("/")
    token = str(hs.get("token") or "").strip()
    if not token and hs.get("token_file"):
        try:
            with open(str(hs["token_file"]), encoding="utf8") as f:
                token = f.read().strip()
        except OSError as exc:
            log.error("Homespeak: can't read token_file: %s", exc)
    token = token or os.getenv("HOMESPEAK_TOKEN", "").strip()
    if not url.startswith(("https://", "http://")) or not token:
        log.error("Homespeak: the homespeak block needs a url (https://...) and a token (or token_file)")
        return None
    return {"url": url, "token": token, "ca_file": str(hs.get("ca_file") or "").strip()}


class Target:
    """Which alerts are for a panel: the names Homespeak's `to` may use for it, and its area."""

    def __init__(self, panel_name, block):
        block = block if isinstance(block, dict) else {}
        names = block.get("names") or []
        if isinstance(names, str):
            names = [names]
        self.names = {str(n).strip().lower() for n in [panel_name, *names] if str(n).strip()}
        self.area = str(block.get("area") or "").strip().lower()

    def wants(self, event):
        to = [str(t).strip().lower() for t in (event.get("to") or [])]
        return not to or any(t in self.names or (self.area and t == self.area) for t in to)


def panel_target(panel_name, panel_settings):
    """A Target when the panel opts in (`homespeak:` on it, even empty), else None."""
    if "homespeak" not in (panel_settings or {}):
        return None
    return Target(panel_name, panel_settings.get("homespeak"))


# --- what to show ------------------------------------------------------------------------------------

def clean(text, limit=200):
    """Untrusted text for the panel's ~-separated messages: no ~, no control characters, cut to `limit`."""
    s = "".join(" " if (c == "~" or ord(c) < 32) else c for c in str(text or "")).strip()
    return s if len(s) <= limit else s[:limit - 3].rstrip() + "..."


class Item:
    """One pop-up: `key` names what it is (it changes when the content does), the rest is what it says."""

    def __init__(self, kind, iid, heading, text, b1, b2, color, extra=None):
        self.kind, self.id, self.heading, self.text = kind, iid, clean(heading, 60), clean(text)
        self.b1, self.b2, self.color = b1, b2, color
        self.extra = extra or {}
        self.ident = f"{PREFIX}{kind}:{iid}"
        self.key = (self.ident, self.heading, self.text, b1, b2)

    def message(self):
        return (f"entityUpdateDetail~{self.ident}~{self.heading}~{self.color}~{self.b1}~{WHITE}~{self.b2}~{WHITE}"
                f"~{self.text}~{WHITE}~0")


def _alert_item(e):
    urgent = e.get("severity") == "urgent"
    source = clean(e.get("source"), 80)
    text = clean(e.get("text"), 160)
    body = f"{text}\r\n\r\n{source}" if text and source else (text or source)
    return Item("alert", e["id"], e.get("title") or "Alert", body, "" if urgent else "Close", "Got it",
                RED if urgent else AMBER, {"severity": e.get("severity")})


def _ring_item(t):
    room = clean(t.get("room"), 40)
    where = f"Ringing in {room[:1].upper()}{room[1:]}" if room else "Ringing"
    if t.get("kind") == "alarm":
        clock = t.get("clock") or ""
        return Item("alarm", t["id"], f"{clock} alarm" if clock else (t.get("name") or "Alarm"), where,
                    "Snooze", "Stop", WHITE)
    name = t.get("name") or "Timer"
    return Item("timer", t["id"], f"{name[:1].upper()}{name[1:]}", f"0:00  {where}", "+1 min", "Stop", WHITE)


class PanelView:
    """One panel's choice among Homespeak's rings and alerts, and what it closed. Used from the panel's thread."""

    def __init__(self, target):
        self.target = target
        self.first_seen = {}   # alert id -> monotonic time this panel first saw it
        self.closed = {}       # item ident -> monotonic time it was closed with the X or Close
        self.shown = None      # the Item on the panel now

    def choose(self, state, now, doorbell_up=False):
        events = [e for e in (state.get("events") or []) if e.get("id") and self.target.wants(e)]
        for e in events:
            self.first_seen.setdefault(e["id"], now)
        live = {e["id"] for e in events}
        self.first_seen = {k: v for k, v in self.first_seen.items() if k in live}
        self.closed = {k: v for k, v in self.closed.items() if now - v < 24 * 3600}

        def closed(ident, again_after=None):
            at = self.closed.get(ident)
            return at is not None and (again_after is None or now - at < again_after)

        urgent = [e for e in events if e.get("severity") == "urgent"]
        for e in reversed(urgent):                       # the newest first
            if not closed(f"{PREFIX}alert:{e['id']}", CLOSED_S):
                return _alert_item(e)
        if doorbell_up:
            return None
        for t in state.get("timers") or []:              # in the order they were set
            ident = f"{PREFIX}{'alarm' if t.get('kind') == 'alarm' else 'timer'}:{t['id']}" if t.get("id") else ""
            if t.get("ringing") and ident and not closed(ident, CLOSED_S):  # closed: back in a minute if it rings on
                return _ring_item(t)
        for e in reversed([e for e in events if e.get("severity") == "normal"]):
            if now - self.first_seen[e["id"]] < NORMAL_S and not closed(f"{PREFIX}alert:{e['id']}"):
                return _alert_item(e)
        return None

    def close(self, ident, now):
        self.closed[ident] = now


def action(ident, value):
    """The API call for a pop-up button: (method, path, body), or None for a local close.
    `value` is "no" (the left button) or "yes" (the right one)."""
    if not ident.startswith(PREFIX):
        return None
    kind, _, iid = ident[len(PREFIX):].partition(":")
    if not iid:
        return None
    if kind == "alert":
        return ("POST", f"/api/events/{urllib.request.quote(iid, safe='')}/ack", {}) if value == "yes" else None
    if kind == "timer":
        if value == "yes":
            return ("POST", "/api/timers/stop", {"ids": [iid]})
        return ("POST", "/api/timers/extend", {"id": iid, "s": 60})
    if kind == "alarm":
        if value == "yes":
            return ("POST", "/api/timers/stop", {"ids": [iid]})
        return ("POST", "/api/timers/snooze", {"id": iid})
    return None


# --- talking to Homespeak ----------------------------------------------------------------------------

class Client:
    def __init__(self, server):
        self.url, self.token = server["url"], server["token"]
        self.context = None
        if self.url.startswith("https://") and server.get("ca_file"):
            # a self-signed Homespeak: its certificate is the trust anchor (the host name is still checked)
            self.context = ssl.create_default_context(cafile=server["ca_file"])

    def call(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.url + path, data=data, method=method,
                                     headers={"Authorization": f"Bearer {self.token}",
                                              "Content-Type": "application/json", "X-Client": "nspanel-addon"})
        with urllib.request.urlopen(req, timeout=TIMEOUT_S, context=self.context) as resp:  # noqa: S310
            return json.loads(resp.read() or b"{}")


_posts = {}
_posts_lock = threading.Lock()
_poller = None


def register(panel_name, post):
    """`post(message)` puts a message on an opted-in panel's own thread."""
    with _posts_lock:
        _posts[panel_name] = post


class Poller(threading.Thread):
    def __init__(self, client):
        super().__init__(daemon=True, name="homespeak")
        self.client = client
        self.wake = threading.Event()
        self.failing = False

    def run(self):
        while True:
            try:
                timers = self.client.call("GET", "/api/timers").get("timers") or []
                events = self.client.call("GET", "/api/events?active=1").get("events") or []
                state = {"timers": timers, "events": events}
                if self.failing:
                    log.info("Homespeak: reachable again")
                self.failing = False
            except (urllib.error.URLError, OSError, ValueError) as exc:
                if not self.failing:
                    log.warning("Homespeak: can't read timers and alerts (%s); the panels show nothing from it", exc)
                self.failing = True
                state = {"timers": [], "events": []}
            # every poll goes out, changed or not: a normal alert's minute and a closed urgent one's return
            # depend on the time
            with _posts_lock:
                posts = list(_posts.values())
            for post in posts:
                try:
                    post(("HOMESPEAK:", state))
                except Exception:  # noqa: BLE001 - a full queue: the next poll catches up
                    log.debug("Homespeak: a panel's queue is full")
            self.wake.wait(POLL_S)
            self.wake.clear()

    def send(self, call):
        """A button's API call, off the panel's thread; the panels hear the result at once."""
        def go():
            method, path, body = call
            try:
                self.client.call(method, path, body)
                log.info("Homespeak: %s %s", method, path)
            except (urllib.error.URLError, OSError, ValueError) as exc:
                log.warning("Homespeak: %s %s failed: %s", method, path, exc)
            self.wake.set()
        threading.Thread(target=go, daemon=True, name="homespeak-call").start()


def start(settings):
    """Start the poller when the top-level homespeak block is set. Returns it, or None."""
    global _poller
    server = server_settings(settings)
    if server is None:
        return None
    if _poller is None:
        _poller = Poller(Client(server))
        _poller.start()
        log.info("Homespeak: rings and alerts from %s", server["url"])
    return _poller


def send(call):
    if _poller is not None:
        _poller.send(call)
