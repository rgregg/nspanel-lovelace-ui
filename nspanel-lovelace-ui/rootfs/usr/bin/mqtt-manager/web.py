"""Configuration editor with ingress or opt-in standalone authentication."""
import base64
import binascii
import hmac
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request

import yaml

from config_manager import CARD_TYPES, MAX_BYTES, ConfigError, ConfigStore, ConflictError, import_yaml, parse_yaml

FRONTEND = Path(__file__).with_name("frontend")
PREVIEW_PORT = 8098
PREVIEW_TOKEN_PATH = "/tmp/nspanel-preview.token"
# The firmware's UI built for the browser (rgregg/nightstand-screen tools/web; see frontend/nightstand/README.md).
NIGHTSTAND_DIR = FRONTEND / "nightstand"
NIGHTSTAND_TYPES = {".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
                    ".wasm": "application/wasm", ".ttf": "font/ttf", ".json": "application/json; charset=utf-8",
                    ".txt": "text/plain; charset=utf-8"}
# Web access to panels that run their own firmware (model custom), for "Compare with live screen". A file of
# its own, beside panels.yaml: the editor sends panels.yaml to the browser, and a device password must not go
# there. Read only here, on each request; see DOCS.md "Compare with the live screen".
DEVICES_FILE = os.environ.get("DEVICES_FILE", "/config/panel_devices.yaml")
SCREENSHOT_MAX_BYTES = 8 * 1024 * 1024
_HOST = re.compile(r"^[A-Za-z0-9.-]+(:[0-9]{1,5})?$|^\[[0-9A-Fa-f:.]+\](:[0-9]{1,5})?$")


class DeviceAccessError(Exception):
    def __init__(self, message, status):
        super().__init__(message)
        self.status = status


def device_access(panel, path=None):
    """The panel's entry in panel_devices.yaml ({} when there is none). Raises DeviceAccessError for a bad file."""
    try:
        text = Path(path or DEVICES_FILE).read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeError):
        raise DeviceAccessError("Unable to read panel_devices.yaml. Check add-on logs.", 500)
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError:
        raise DeviceAccessError("panel_devices.yaml is not valid YAML.", 500)
    entry = data.get(panel) if isinstance(data, dict) else None
    return entry if isinstance(entry, dict) else {}


def device_summary(panel, path=None):
    """What the browser may know about a panel's device access: never the password."""
    try:
        entry = device_access(panel, path)
    except DeviceAccessError as exc:
        return {"board": None, "screenshot": False, "error": str(exc)}
    board = entry.get("board")
    return {"board": board if isinstance(board, str) else None,
            "screenshot": bool(entry.get("host")) and bool(entry.get("password"))}


def fetch_screenshot(panel, path=None, opener=None):
    """The panel's live screen as the device's /screenshot returns it (a BMP), fetched with its admin password.

    The device and password come only from panel_devices.yaml, never from the request."""
    entry = device_access(panel, path)
    host, password = entry.get("host"), entry.get("password")
    if not host or not password:
        raise DeviceAccessError(f"No host and password for panel '{panel}' in panel_devices.yaml.", 404)
    host = str(host).strip()
    if not _HOST.match(host):
        raise DeviceAccessError(f"panel_devices.yaml: '{panel}' host must be a host name or address, with an optional :port.", 400)
    url = f"http://{host}/screenshot"
    if opener is None:
        passwords = urllib.request.HTTPPasswordMgrWithDefaultRealm()
        passwords.add_password(None, url, "admin", str(password))
        # Digest only (what the firmware asks for): a Basic challenge from whatever answers at that address
        # would get the password in clear text.
        opener = urllib.request.build_opener(urllib.request.HTTPDigestAuthHandler(passwords))
    try:
        with opener.open(url, timeout=20) as response:
            body = response.read(SCREENSHOT_MAX_BYTES + 1)
            kind = response.headers.get("Content-Type", "").split(";")[0].strip()
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            raise DeviceAccessError(f"Panel '{panel}' refused the password in panel_devices.yaml.", 502)
        raise DeviceAccessError(f"Panel '{panel}' answered {exc.code} for its screenshot.", 502)
    except (OSError, ValueError) as exc:
        logging.info("Screenshot of %s failed: %s", panel, exc)
        raise DeviceAccessError(f"Could not reach panel '{panel}' at {host}.", 504)
    if len(body) > SCREENSHOT_MAX_BYTES or kind not in ("image/bmp", "image/png", "image/jpeg"):
        raise DeviceAccessError(f"Panel '{panel}' did not send an image.", 502)
    return body, kind


def icon_names():
    """Every icon name the panel's font can draw, sorted (the editor's icon chooser lists these)."""
    from libs.icon_mapping import icons
    return sorted(icons)


def forward_backend(route, body):
    """Ask the card backend (a separate process) for ``route``; raises PreviewUnavailable if it is down."""
    try:
        token = Path(PREVIEW_TOKEN_PATH).read_text().strip()
        request = urllib.request.Request(
            f"http://127.0.0.1:{PREVIEW_PORT}{route}", data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "X-Preview-Token": token})
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read()).get("error")
        except (ValueError, AttributeError):
            detail = None
        raise PreviewUnavailable(detail or "The preview service returned an error.", exc.code if exc.code == 400 else 502)
    except (OSError, ValueError):
        raise PreviewUnavailable("The preview service is not running yet. Wait for the add-on to finish starting.", 503)


def forward_preview(body):
    result = forward_backend("/render", {"yaml": body.get("yaml"), "panel": body.get("panel")})
    if isinstance(result, dict) and result.get("model") == "custom" and result.get("panel"):
        result["access"] = device_summary(result["panel"])
    return result


class PreviewUnavailable(Exception):
    def __init__(self, message, status):
        super().__init__(message)
        self.status = status


def standalone_credentials(environ):
    enabled = environ.get("WEB_STANDALONE", "false").lower()
    if enabled not in ("true", "false", "1", "0"):
        raise ValueError("WEB_STANDALONE must be true or false (or 1/0)")
    if enabled in ("false", "0"):
        return None
    username = environ.get("WEB_USERNAME", "admin")
    password = environ.get("WEB_PASSWORD", "")
    if not username or ":" in username or not password.strip():
        raise ValueError("Standalone editor requires WEB_PASSWORD and a non-empty WEB_USERNAME without ':'")
    return f"{username}:{password}".encode("utf-8")


def handler_for(store, allowed_peer="172.30.32.2", credentials=None):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            logging.info("Editor: " + fmt, *args)

        def respond(self, status, body, content_type="application/json"):
            if content_type == "application/json":
                body = json.dumps(body).encode()
            self.send_response(status)
            if status == 401:
                self.send_header("WWW-Authenticate", 'Basic realm="NSPanel editor", charset="UTF-8"')
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self'; object-src 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(body)

        def authorized(self):
            if credentials is not None:
                scheme, _, token = self.headers.get("Authorization", "").partition(" ")
                try:
                    supplied = base64.b64decode(token, validate=True) if scheme.lower() == "basic" else b""
                except (ValueError, binascii.Error):
                    supplied = b""
                if not hmac.compare_digest(supplied, credentials):
                    self.respond(401, {"error": "Authentication required"})
                    return False
                return True
            # Never trust forwarding headers: only the Supervisor may reach this port.
            if self.client_address[0] != allowed_peer:
                self.respond(403, {"error": "Use Home Assistant ingress to open the editor."})
                return False
            return True

        def do_GET(self):
            if not self.authorized():
                return
            path = self.path.split("?", 1)[0]
            if path == "/api/config":
                try:
                    self.respond(200, {**store.read(), "cardTypes": CARD_TYPES})
                except (OSError, UnicodeError):
                    self.respond(500, {"error": "Unable to read panels.yaml. Check add-on logs."})
                return
            if path == "/api/entities":
                try:
                    self.respond(200, forward_backend("/entities", {"refresh": "refresh=1" in self.path.partition("?")[2].split("&")}))
                except PreviewUnavailable as exc:
                    self.respond(exc.status, {"error": str(exc)})
                return
            if path == "/api/screenshot":
                query = urllib.parse.parse_qs(self.path.partition("?")[2])
                panel = (query.get("panel") or [""])[0]
                try:
                    if not panel or panel not in (parse_yaml(store.read()["yaml"]).get("nspanels") or {}):
                        raise DeviceAccessError("Unknown panel.", 404)
                    image, kind = fetch_screenshot(panel)
                    self.respond(200, image, kind)
                except DeviceAccessError as exc:
                    self.respond(exc.status, {"error": str(exc)})
                except (ConfigError, OSError, UnicodeError):
                    self.respond(500, {"error": "Unable to read panels.yaml. Check add-on logs."})
                return
            if path.startswith("/nightstand/"):
                name = path[len("/nightstand/"):]
                file = NIGHTSTAND_DIR / name
                kind = NIGHTSTAND_TYPES.get(file.suffix)
                if not re.fullmatch(r"[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)?", name) or ".." in name or not kind or not file.is_file():
                    self.respond(404, {"error": "Not found"})
                    return
                self.respond(200, file.read_bytes(), kind)
                return
            if path == "/api/icons":
                self.respond(200, {"icons": icon_names()})
                return
            if path == "/api/status":
                try:
                    self.respond(200, forward_backend("/status", {}))
                except PreviewUnavailable as exc:
                    self.respond(exc.status, {"error": str(exc)})
                return
            if path == "/api/thumbnails":
                try:
                    self.respond(200, forward_backend("/thumbnails", {}))
                except PreviewUnavailable as exc:
                    self.respond(exc.status, {"error": str(exc)})
                return
            assets = {"/": ("index.html", "text/html; charset=utf-8"),
                      "/editor.js": ("editor.js", "text/javascript; charset=utf-8"),
                      "/data-editor.js": ("data-editor.js", "text/javascript; charset=utf-8"),
                      "/editor-model.js": ("editor-model.js", "text/javascript; charset=utf-8"),
                      "/card-info.js": ("card-info.js", "text/javascript; charset=utf-8"),
                      "/entity-picker.js": ("entity-picker.js", "text/javascript; charset=utf-8"),
                      "/card-gallery.js": ("card-gallery.js", "text/javascript; charset=utf-8"),
                      "/icon-picker.js": ("icon-picker.js", "text/javascript; charset=utf-8"),
                      "/style.css": ("style.css", "text/css; charset=utf-8"),
                      "/preview.js": ("preview.js", "text/javascript; charset=utf-8"),
                      "/screen-preview.js": ("screen-preview.js", "text/javascript; charset=utf-8"),
                      "/mdi.css": ("mdi.css", "text/css; charset=utf-8"),
                      "/layouts/eu.json": ("layouts/eu.json", "application/json; charset=utf-8"),
                      "/layouts/us-l.json": ("layouts/us-l.json", "application/json; charset=utf-8"),
                      "/layouts/us-p.json": ("layouts/us-p.json", "application/json; charset=utf-8"),
                      "/fonts/materialdesignicons-webfont.woff2": ("fonts/materialdesignicons-webfont.woff2", "font/woff2"),
                      "/fonts/roboto-400.woff2": ("fonts/roboto-400.woff2", "font/woff2"),
                      "/fonts/roboto-500.woff2": ("fonts/roboto-500.woff2", "font/woff2")}
            if path not in assets:
                self.respond(404, {"error": "Not found"})
                return
            filename, mime = assets[path]
            self.respond(200, (FRONTEND / filename).read_bytes(), mime)

        def do_POST(self):
            if not self.authorized():
                return
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                self.respond(415, {"error": "Expected application/json"})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= MAX_BYTES:
                    raise ConfigError("Request must be smaller than 1 MiB.")
                body = json.loads(self.rfile.read(size))
                if not isinstance(body, dict):
                    raise ConfigError("Expected an object.")
                if self.path == "/api/import":
                    result = import_yaml(body.get("yaml"))
                    result["yaml"] = yaml.safe_dump(result["config"], sort_keys=False, allow_unicode=True)
                elif self.path == "/api/parse":
                    result = {"config": parse_yaml(body.get("yaml"))}
                elif self.path == "/api/serialize":
                    text = yaml.safe_dump(body.get("config"), sort_keys=False, allow_unicode=True)
                    parse_yaml(text)
                    result = {"yaml": text}
                elif self.path == "/api/preview":
                    result = forward_preview(body)
                elif self.path == "/api/doorbell-test":
                    # Shows a running panel's doorbell page as if the doorbell rang (no Home Assistant change).
                    result = forward_backend("/doorbell-test", {"panel": str(body.get("panel") or "")})
                elif self.path == "/api/config":
                    result = store.save(body.get("yaml"), body.get("revision"))
                else:
                    self.respond(404, {"error": "Not found"})
                    return
                self.respond(200, result)
            except PreviewUnavailable as exc:
                self.respond(exc.status, {"error": str(exc)})
            except ConflictError as exc:
                self.respond(409, {"error": str(exc)})
            except (ConfigError, ValueError, TypeError, UnicodeError, RecursionError) as exc:
                self.respond(400, {"error": str(exc)})
            except OSError:
                logging.exception("Editor could not save configuration")
                self.respond(500, {"error": "Unable to save configuration. Check add-on logs."})
    return Handler


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    store = ConfigStore(os.environ.get("CONFIG_FILE", "/config/panels.yaml"))
    credentials = standalone_credentials(os.environ)
    logging.info("Editor access mode: %s", "standalone (authentication required)" if credentials else "Supervisor ingress")
    import config_api
    config_api.start(store, backend={
        "status": lambda: forward_backend("/status", {}),
        "doorbell_test": lambda panel: forward_backend("/doorbell-test", {"panel": panel}),
        "screenshot": fetch_screenshot})
    ThreadingHTTPServer(("0.0.0.0", 8099), handler_for(store, credentials=credentials)).serve_forever()
