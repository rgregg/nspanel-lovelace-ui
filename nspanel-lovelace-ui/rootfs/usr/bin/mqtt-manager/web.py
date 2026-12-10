"""Configuration editor with ingress or opt-in standalone authentication."""
import base64
import binascii
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import urllib.error
import urllib.request

import yaml

from config_manager import CARD_TYPES, MAX_BYTES, ConfigError, ConfigStore, ConflictError, import_yaml, parse_yaml

FRONTEND = Path(__file__).with_name("frontend")
PREVIEW_PORT = 8098
PREVIEW_TOKEN_PATH = "/tmp/nspanel-preview.token"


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
    return forward_backend("/render", {"yaml": body.get("yaml"), "panel": body.get("panel")})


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
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; base-uri 'none'")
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
            if path == "/api/icons":
                self.respond(200, {"icons": icon_names()})
                return
            if path == "/api/thumbnails":
                try:
                    self.respond(200, forward_backend("/thumbnails", {}))
                except PreviewUnavailable as exc:
                    self.respond(exc.status, {"error": str(exc)})
                return
            assets = {"/": ("index.html", "text/html; charset=utf-8"),
                      "/editor.js": ("editor.js", "text/javascript; charset=utf-8"),
                      "/editor-model.js": ("editor-model.js", "text/javascript; charset=utf-8"),
                      "/card-info.js": ("card-info.js", "text/javascript; charset=utf-8"),
                      "/entity-picker.js": ("entity-picker.js", "text/javascript; charset=utf-8"),
                      "/card-gallery.js": ("card-gallery.js", "text/javascript; charset=utf-8"),
                      "/icon-picker.js": ("icon-picker.js", "text/javascript; charset=utf-8"),
                      "/style.css": ("style.css", "text/css; charset=utf-8"),
                      "/preview.js": ("preview.js", "text/javascript; charset=utf-8"),
                      "/mdi.css": ("mdi.css", "text/css; charset=utf-8"),
                      "/layouts/eu.json": ("layouts/eu.json", "application/json; charset=utf-8"),
                      "/layouts/us-l.json": ("layouts/us-l.json", "application/json; charset=utf-8"),
                      "/layouts/us-p.json": ("layouts/us-p.json", "application/json; charset=utf-8"),
                      "/fonts/materialdesignicons-webfont.woff2": ("fonts/materialdesignicons-webfont.woff2", "font/woff2")}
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
    ThreadingHTTPServer(("0.0.0.0", 8099), handler_for(store, credentials=credentials)).serve_forever()
