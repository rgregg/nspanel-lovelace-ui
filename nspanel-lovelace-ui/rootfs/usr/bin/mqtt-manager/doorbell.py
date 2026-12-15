"""cardDoorbell: when a doorbell rings, show who is at the door on screens running their own firmware.

A panel with a cardDoorbell card watches its `doorbell` entity: an `event.*` entity (its state is the time of
the last press) or a `binary_sensor.*` (on = ringing). When it rings, the panel switches to the doorbell page
(it is never part of the page carousel) and this module streams the `camera` entity to it: frames are fetched
from Home Assistant here (the screen never holds a Home Assistant token), scaled to fit the screen and sent as
baseline JPEGs on the panel's image topic, `cmnd/<panel>/Image`:

    <seq>\\n<JPEG bytes>

The screen answers each frame it drew with `event,frameAck,<seq>`; the next frame goes out only then (or after
ACK_TIMEOUT without one), so nothing queues up behind a slow link. Frames aim at FRAME_TARGET_BYTES; a frame that
isn't acked in time shrinks the next ones (down to FRAME_MIN_BYTES), and acks let them grow back, so a screen on
weak Wi-Fi gets smaller frames rather than a backlog. The page closes itself after `timeout`
seconds (default 30) or on a tap (`bExit`), and the stream stops the moment the panel leaves the page.

Only screens that announce the `doorbell` capability (nightstand-screen firmware) get the page; a Nextion
NSPanel has no such page (device.CUSTOM_ONLY_CARDS).
"""
import datetime
import io
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import libs.home_assistant
import libs.panel_cmd
import panel_cards

DEFAULT_TIMEOUT = 30
MAX_FRAME_BYTES = 58 * 1024    # the screen drops frames over 60 KiB (its MQTT buffer); leave room for the header
MAX_FPS = 10.0                  # never faster than this, even on a fast screen
FRAME_TARGET_BYTES = 30 * 1024  # what a frame aims at: ~1 s at 30 KB/s, a weak link (voice_dev, RSSI -74)
FRAME_MIN_BYTES = 12 * 1024     # the smallest budget after missed acks
ACK_TIMEOUT = 3.0               # send the next frame anyway after this long without an ack (a lost frame)
STREAM_GRACE = 3.0              # the camera's MJPEG stream must deliver a frame within this, else snapshots
MIN_STREAM_FPS = 2.0            # a stream slower than this (Home Assistant's still-image stream) loses to snapshots
RING_MAX_AGE = 60               # an event entity's press older than this (s) is a restore, not a ring
SAFETY_MARGIN = 5               # the add-on ends the page itself this long after the screen should have
QUALITIES = (70, 60, 50, 40, 30)


def image_topic(send_topic):
    """The panel's image topic: cmnd/<panel>/CustomSend -> cmnd/<panel>/Image."""
    if send_topic.endswith("/CustomSend"):
        return send_topic[: -len("CustomSend")] + "Image"
    return send_topic.rstrip("/") + "/Image"


def screen_size(device_info, default=(800, 480)):
    """(width, height) from the device's announce (screen=800x480)."""
    try:
        w, h = (int(v) for v in str(getattr(device_info, "screen", "") or "").lower().split("x"))
        if 100 <= w <= 4096 and 100 <= h <= 4096:
            return w, h
    except ValueError:
        pass
    return default


POPUP_MODES = ("always", "quietHours", "never")


def parse_hhmm(text):
    """Minutes after midnight for "HH:MM" (00:00-23:59), else None."""
    if not isinstance(text, str):
        return None
    hours, sep, minutes = text.strip().partition(":")
    if not sep or not hours.isdigit() or not minutes.isdigit() or len(minutes) != 2 or len(hours) > 2:
        return None
    h, m = int(hours), int(minutes)
    return h * 60 + m if h < 24 and m < 60 else None


def popup_of(config):
    """(mode, quiet start, quiet end), start/end in minutes after midnight: when this screen pops up the page.
    `popup: always` (the default), `never`, or `quietHours` with `quietStart`/`quietEnd` ("22:00", "07:00"),
    which may wrap past midnight. Bad quiet hours fall back to always (the configuration check rejects them)."""
    mode = config.get("popup", "always")
    if mode not in POPUP_MODES:
        return "always", None, None
    if mode == "quietHours":
        start, end = parse_hhmm(config.get("quietStart")), parse_hhmm(config.get("quietEnd"))
        if start is None or end is None or start == end:
            return "always", None, None
        return mode, start, end
    return mode, None, None


def in_quiet_hours(minute, start, end):
    """Whether `minute` (after local midnight) is inside [start, end), which may wrap past midnight."""
    return start <= minute < end if start < end else minute >= start or minute < end


def timeout_of(config):
    try:
        value = int(config.get("timeout", DEFAULT_TIMEOUT))
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT
    return max(0, min(value, 600))


def _parse_time(text):
    try:
        moment = datetime.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=datetime.timezone.utc)


class RingDetector:
    """Decides whether a state change of the doorbell entity is a ring.

    event.*: the state is the time of the last event; a new, recent time is a ring (a restored or replayed one is
    not). Anything else (binary_sensor.*): off -> on is a ring. The first state seen only primes the detector."""

    def __init__(self, entity_id, state=None):
        self.entity_id = entity_id
        self.is_event = str(entity_id).startswith("event.")
        self.last = state

    def update(self, state, now=None):
        previous, self.last = self.last, state
        if state in (None, "unknown", "unavailable") or previous is None:
            return False
        if self.is_event:
            if state == previous:
                return False
            moment = _parse_time(state)
            now = now or datetime.datetime.now(datetime.timezone.utc)
            return moment is not None and abs((now - moment).total_seconds()) <= RING_MAX_AGE
        return state == "on" and previous == "off"


class DoorbellCard(panel_cards.Card):
    """The page itself: entityUpd~<caption>~<no navigation>~<timeout s>. Rendering never starts the camera
    (the editor's preview renders cards too); the panel does that when it switches to the page."""

    def __init__(self, locale, config, panel):
        super().__init__(locale, config, panel)
        self.entities = []
        self.doorbell = config.get("doorbell") if isinstance(config.get("doorbell"), str) else None
        self.camera = config.get("camera") if isinstance(config.get("camera"), str) else None
        self.timeout = timeout_of(config)
        self.popup, self.quiet_start, self.quiet_end = popup_of(config)
        state = self._state(self.doorbell)
        self.detector = RingDetector(self.doorbell, state.get("state") if state else None) if self.doorbell else None

    @staticmethod
    def _state(entity_id):
        if not entity_id:
            return None
        return libs.home_assistant.home_assistant_entity_state_cache.get(entity_id)

    def caption(self):
        if self.title:
            return self.title
        camera = self._state(self.camera)
        return ((camera or {}).get("attributes") or {}).get("friendly_name") or "Doorbell"

    def get_iid_entities(self):
        return []

    def get_entities(self):
        return []  # nothing on the page follows Home Assistant states; the frames come from the stream

    def pops_up(self, now):
        """Whether a ring shows the page at `now` (the panel's local time): not with `never`, nor inside quiet
        hours, where the screen is left exactly as it is (no page, no wake, no brightness change)."""
        if self.popup == "never":
            return False
        if self.popup == "quietHours":
            return not in_quiet_hours(now.hour * 60 + now.minute, self.quiet_start, self.quiet_end)
        return True

    def watches(self, entity_id):
        return self.detector is not None and entity_id == self.doorbell

    def rang(self, entity_id):
        """The doorbell entity changed: True when that is a ring."""
        if not self.watches(entity_id):
            return False
        state = self._state(entity_id)
        return self.detector.update(state.get("state") if state else None)

    def render(self):
        caption = str(self.caption()).replace("~", "-")
        libs.panel_cmd.entityUpd(self.panel.msg_out_queue, self.panel.sendTopic,
                                 f"{caption}~delete~~~~~~delete~~~~~~{self.timeout}")


# ---- Home Assistant camera access -------------------------------------------------------------------------

def _api_base():
    settings = libs.home_assistant.settings
    base = str(settings["home_assistant_address"]).rstrip("/")
    return base + ("/core/api" if settings.get("is_addon") else "/api")


def _open(path, timeout):
    request = urllib.request.Request(_api_base() + path, headers={
        "Authorization": f"Bearer {libs.home_assistant.settings['home_assistant_token']}"})
    return urllib.request.urlopen(request, timeout=timeout)  # nosec: the configured Home Assistant only


def fetch_snapshot(camera, size, timeout=5.0):
    """One JPEG from /api/camera_proxy; Home Assistant scales it down when the camera supports that."""
    query = urllib.parse.urlencode({"width": size[0], "height": size[1]})
    with _open(f"/camera_proxy/{urllib.parse.quote(camera)}?{query}", timeout) as response:
        return response.read(8 * 1024 * 1024)


class MjpegReader:
    """Reads /api/camera_proxy_stream (multipart JPEG) on its own thread and keeps only the newest frame."""

    def __init__(self, camera):
        self.camera = camera
        self.frame = None
        self.frames = 0
        self.error = None
        self.started = time.monotonic()
        self._stop = threading.Event()
        self._cond = threading.Condition()
        self._response = None
        threading.Thread(target=self._run, name="doorbell-mjpeg", daemon=True).start()

    def fps(self):
        elapsed = time.monotonic() - self.started
        return self.frames / elapsed if elapsed > 0 else 0.0

    def stop(self):
        self._stop.set()
        response = self._response
        if response is not None:
            try:
                response.close()
            except Exception:  # pylint: disable=broad-exception-caught
                pass

    def take(self, timeout):
        with self._cond:
            if self.frame is None and self.error is None:
                self._cond.wait(timeout)
            frame, self.frame = self.frame, None
            return frame

    def _publish(self, jpeg):
        with self._cond:
            self.frame = jpeg
            self.frames += 1
            self._cond.notify_all()

    def _run(self):
        try:
            self._response = _open(f"/camera_proxy_stream/{urllib.parse.quote(self.camera)}", 10)
            buffer = b""
            while not self._stop.is_set():
                chunk = self._response.read1(65536) if hasattr(self._response, "read1") else self._response.read(16384)
                if not chunk:
                    raise EOFError("stream ended")
                buffer += chunk
                while True:
                    start = buffer.find(b"\xff\xd8")
                    end = buffer.find(b"\xff\xd9", start + 2) if start >= 0 else -1
                    if start < 0:
                        buffer = buffer[-1:]
                        break
                    if end < 0:
                        buffer = buffer[start:]
                        if len(buffer) > 8 * 1024 * 1024:
                            raise ValueError("no JPEG end marker in 8 MiB")
                        break
                    self._publish(buffer[start:end + 2])
                    buffer = buffer[end + 2:]
        except Exception as exc:  # pylint: disable=broad-exception-caught
            if not self._stop.is_set():
                self.error = exc
                with self._cond:
                    self._cond.notify_all()


def fit_jpeg(jpeg, size, quality_hint=QUALITIES[0], budget=MAX_FRAME_BYTES):
    """The frame scaled to fit `size` (never up), as a baseline JPEG: the best quality (at most `quality_hint`)
    within `budget` bytes, else the lowest quality if that is still under MAX_FRAME_BYTES. (bytes, quality),
    bytes None if even that is too big."""
    from PIL import Image  # imported here: only a panel with a doorbell needs it
    image = Image.open(io.BytesIO(jpeg))
    image.draft("RGB", size)  # decode at a reduced scale straight from the DCT: fast
    image = image.convert("RGB")
    if image.width > size[0] or image.height > size[1]:
        image.thumbnail(size, Image.Resampling.BILINEAR)
    qualities = [q for q in QUALITIES if q <= quality_hint] or [QUALITIES[-1]]
    data = b""
    for quality in qualities:
        out = io.BytesIO()
        image.save(out, "JPEG", quality=quality, progressive=False, optimize=False, subsampling=2)
        data = out.getvalue()
        if len(data) <= min(budget, MAX_FRAME_BYTES):
            return data, quality
    return (data, qualities[-1]) if len(data) <= MAX_FRAME_BYTES else (None, qualities[-1])


class CameraStream:
    """Streams one camera to one panel until stopped or until `deadline` (monotonic seconds)."""

    def __init__(self, panel_name, camera, size, topic, out_queue, deadline, on_deadline=None):
        self.panel_name = panel_name
        self.camera = camera
        self.size = size
        self.topic = topic
        self.out_queue = out_queue
        self.deadline = deadline
        self.on_deadline = on_deadline
        self._stop = threading.Event()
        self._acked = threading.Event()
        self._lock = threading.Lock()
        self.seq = 0
        self.sent = 0
        self.acked = 0
        self.bytes = 0
        self.mode = None
        self.started = time.monotonic()
        self._thread = threading.Thread(target=self._run, name=f"doorbell-{panel_name}", daemon=True)
        self._thread.start()

    def extend(self, deadline):
        self.deadline = deadline

    def ack(self, seq):
        with self._lock:
            if seq == self.seq:
                self.acked += 1
                self._acked.set()

    def stop(self):
        self._stop.set()
        self._acked.set()

    def running(self):
        return self._thread.is_alive() and not self._stop.is_set()

    def _send(self, jpeg):
        with self._lock:
            self.seq += 1
            self._acked.clear()
            payload = f"{self.seq}\n".encode() + jpeg
        self.out_queue.put((self.topic, payload))
        self.sent += 1
        self.bytes += len(jpeg)

    def _run(self):
        reader = None
        quality = QUALITIES[0]
        budget = FRAME_TARGET_BYTES
        last_sent = 0.0
        try:
            try:
                reader = MjpegReader(self.camera)
                self.mode = "stream"
            except Exception as exc:  # pylint: disable=broad-exception-caught
                logging.info("Doorbell on '%s': %s stream unavailable (%s); using snapshots", self.panel_name, self.camera, exc)
                self.mode = "snapshots"
            while not self._stop.is_set():
                if time.monotonic() >= self.deadline:
                    logging.info("Doorbell on '%s': page timeout passed without the screen closing it; closing", self.panel_name)
                    if self.on_deadline:
                        self.on_deadline()
                    break
                # Pace: one frame in flight, at most MAX_FPS.
                if self.sent:
                    acked = self._acked.wait(max(0.0, min(ACK_TIMEOUT, self.deadline - time.monotonic())))
                    if self._stop.is_set():
                        break
                    if time.monotonic() >= self.deadline:
                        continue  # the deadline check above closes the page
                    # A missed ack: the link (or the screen) is slower than the frames; send smaller ones.
                    budget = (min(FRAME_TARGET_BYTES, int(budget * 1.15)) if acked
                              else max(FRAME_MIN_BYTES, int(budget * 0.6)))
                wait = last_sent + 1.0 / MAX_FPS - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                frame = None
                if self.mode == "stream":
                    frame = reader.take(STREAM_GRACE if reader.frames == 0 else ACK_TIMEOUT)
                    elapsed = time.monotonic() - reader.started
                    slow = elapsed > STREAM_GRACE + 1 and reader.fps() < MIN_STREAM_FPS
                    if reader.error is not None or (frame is None and reader.frames == 0) or slow:
                        why = (f"error {reader.error}" if reader.error is not None
                               else "no frame" if reader.frames == 0 else f"only {reader.fps():.1f} fps")
                        logging.info("Doorbell on '%s': %s stream %s; using snapshots", self.panel_name, self.camera, why)
                        reader.stop()
                        self.mode = "snapshots"
                if self.mode == "snapshots":
                    try:
                        frame = fetch_snapshot(self.camera, self.size)
                    except (urllib.error.URLError, OSError, ValueError) as exc:
                        logging.warning("Doorbell on '%s': snapshot of %s failed: %s", self.panel_name, self.camera, exc)
                        self._stop.wait(1.0)
                        continue
                if not frame or self._stop.is_set():
                    continue
                try:
                    data, quality = fit_jpeg(frame, self.size, quality, budget)
                except Exception:  # pylint: disable=broad-exception-caught
                    logging.warning("Doorbell on '%s': could not decode a frame of %s", self.panel_name, self.camera, exc_info=True)
                    continue
                if data is None:
                    continue
                if quality < QUALITIES[0] and len(data) < budget // 2:
                    quality = min(QUALITIES[0], quality + 10)  # room again: try a better quality next time
                last_sent = time.monotonic()
                self._send(data)
        except Exception:  # pylint: disable=broad-exception-caught
            logging.exception("Doorbell stream on '%s' failed", self.panel_name)
        finally:
            if reader is not None:
                reader.stop()
            elapsed = max(time.monotonic() - self.started, 0.001)
            logging.info("Doorbell on '%s': %s via %s, %d frames sent (%d drawn) in %.1f s = %.1f fps, %.1f KiB per frame",
                         self.panel_name, self.camera, self.mode or "-", self.sent, self.acked, elapsed,
                         self.acked / elapsed, self.bytes / max(self.sent, 1) / 1024)


# ---- Tests from the editor: ring a panel's doorbell page without the doorbell --------------------------------

_posts = {}
_posts_lock = threading.Lock()


def register(panel_name, post):
    """`post(message)` puts a message on the panel's own thread (main.panel_thread_target)."""
    with _posts_lock:
        _posts[panel_name] = post


def test_ring(panel_name):
    """Show the panel's doorbell page as if it rang. False when there is no such running panel."""
    with _posts_lock:
        post = _posts.get(panel_name)
    if post is None:
        return False
    post(("DOORBELL:", "test"))
    return True

