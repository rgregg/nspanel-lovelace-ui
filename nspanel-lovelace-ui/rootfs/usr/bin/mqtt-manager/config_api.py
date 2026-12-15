"""Token-protected HTTP API for scripts and agents to read and change panels.yaml.

It runs inside the editor process (web.py) on its own port and goes through the same ConfigStore,
parse_yaml and validate as the ingress editor, so a change saved here is checked exactly like one saved
in the editor, and the backend reloads the panels on the file change as it does for the editor.

Rules (see DOCS.md "Config API for agents"):
- every request needs ``Authorization: Bearer <token>``; the token is compared in constant time, against
  the add-on option ``config_api_token`` or the file /config/config_api_token, each either the token
  itself or ``sha256:<hex digest of the token>``. With neither set the API does not start.
- secrets (any key that looks like a password, token or secret) are never returned: they read as
  ``<redacted>``, and a write that sends ``<redacted>`` back keeps the stored value.
- no CORS: no Access-Control headers are sent, and any request carrying an Origin header is refused.
- every save first copies panels.yaml to /config/backups/panels-<UTC time>.yaml, returns a diff of the
  redacted configuration, and is logged with the caller's address and X-Client name.
"""
import copy
import datetime
import difflib
import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import urllib.parse

import yaml

from config_manager import CARD_TYPES, MAX_BYTES, ConfigError, ConflictError, parse_yaml, validate

API_PORT = 8091
TOKEN_FILE = "/config/config_api_token"
BACKUP_KEEP = 50
REDACTED = "<redacted>"
SECRET_KEY = re.compile(r"pass(word|wd)$|token|secret|api_?key|private_?key|credential", re.IGNORECASE)
CARD_LISTS = ("cards", "hiddenCards")
log = logging.getLogger("config_api")


# --- tokens ------------------------------------------------------------------------------------------

def token_digest(value):
    """The SHA-256 digest a configured token stands for: 'sha256:<hex>' as given, anything else hashed."""
    value = (value or "").strip()
    if not value:
        return None
    if value.lower().startswith("sha256:"):
        hexdigest = value[7:].strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", hexdigest):
            raise ValueError("config_api_token: sha256: must be followed by 64 hex digits.")
        return bytes.fromhex(hexdigest)
    if len(value) < 24:
        raise ValueError("config_api_token must be at least 24 characters (use a long random token).")
    return hashlib.sha256(value.encode()).digest()


def configured_digests(environ=None, token_file=TOKEN_FILE):
    """Every accepted token digest: the add-on option (CONFIG_API_TOKEN) and the token file."""
    environ = os.environ if environ is None else environ
    digests = []
    sources = [environ.get("CONFIG_API_TOKEN", "")]
    try:
        sources.append(Path(token_file).read_text(encoding="utf-8"))
    except FileNotFoundError:
        pass
    except (OSError, UnicodeError):
        log.warning("Config API: cannot read %s", token_file)
    for source in sources:
        for line in source.splitlines() or [source]:
            line = line.strip()
            if line and not line.startswith("#"):
                digests.append(token_digest(line))
    return [d for d in digests if d]


def check_token(header, digests):
    scheme, _, supplied = (header or "").partition(" ")
    supplied = supplied.strip()
    if scheme.lower() != "bearer" or not supplied:
        return False
    candidate = hashlib.sha256(supplied.encode()).digest()
    ok = False
    for digest in digests:  # look at every one, so timing does not say which matched
        ok |= hmac.compare_digest(candidate, digest)
    return ok


# --- redaction -------------------------------------------------------------------------------------

def redact(value):
    if isinstance(value, dict):
        return {k: (REDACTED if SECRET_KEY.search(str(k)) and v not in (None, "") and not isinstance(v, (dict, list))
                    else redact(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


def restore_redacted(new, old):
    """Put stored secrets back where a write sent the <redacted> placeholder."""
    if isinstance(new, dict):
        out = {}
        for key, value in new.items():
            previous = old.get(key) if isinstance(old, dict) else None
            if value == REDACTED:
                if previous is None:
                    raise ConfigError(f"{key}: '{REDACTED}' only keeps a value that is already set.")
                out[key] = previous
            else:
                out[key] = restore_redacted(value, previous)
        return out
    if isinstance(new, list):
        return [restore_redacted(v, old[i] if isinstance(old, list) and i < len(old) else None)
                for i, v in enumerate(new)]
    if new == REDACTED:
        raise ConfigError(f"'{REDACTED}' only keeps a value that is already set.")
    return new


def dump(config):
    return yaml.safe_dump(config, sort_keys=False, allow_unicode=True)


def redacted_diff(old, new):
    return "".join(difflib.unified_diff(dump(redact(old)).splitlines(True), dump(redact(new)).splitlines(True),
                                        "panels.yaml (before)", "panels.yaml (after)"))


# --- saving ----------------------------------------------------------------------------------------

class Saver:
    """Read-modify-write of panels.yaml through the editor's ConfigStore, with a timestamped backup."""

    def __init__(self, store, backup_dir=None, keep=BACKUP_KEEP):
        self.store = store
        self.backup_dir = Path(backup_dir) if backup_dir else store.path.parent / "backups"
        self.keep = keep
        self.lock = threading.Lock()  # one API change at a time; ConfigStore still guards against the editor

    def current(self):
        state = self.store.read()
        return parse_yaml(state["yaml"]), state

    def backup(self, text):
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
        path = self.backup_dir / f"panels-{stamp}.yaml"
        self.store._atomic_write(path, text)
        old = sorted(self.backup_dir.glob("panels-*.yaml"))
        for stale in old[:-self.keep] if self.keep else []:
            stale.unlink(missing_ok=True)
        return path

    def change(self, mutate, revision=None, dry_run=False):
        """Apply ``mutate(config)`` (which edits a copy in place), validate, back up, save. Returns the result."""
        with self.lock:
            before, state = self.current()
            if revision is not None and revision != state["revision"]:
                raise ConflictError("Configuration changed since that revision. Read it again and retry.")
            after = copy.deepcopy(before)
            mutate(after)
            validate(after)
            text = dump(after)
            parse_yaml(text)
            diff = redacted_diff(before, after)
            result = {"diff": diff, "changed": bool(diff), "dryRun": bool(dry_run)}
            if dry_run or not diff:
                result["revision"] = state["revision"]
                return result
            backup = self.backup(state["yaml"])
            saved = self.store.save(text, state["revision"])
            result.update(revision=saved["revision"], backup=backup.name)
            return result


# --- addressing --------------------------------------------------------------------------------------

def panel_of(config, name):
    panels = config.get("nspanels") or {}
    if name not in panels:
        raise LookupError(f"Unknown panel '{name}'.")
    return panels[name]


def card_list(panel, field):
    if field not in CARD_LISTS:
        raise LookupError("Card lists are cards and hiddenCards.")
    panel.setdefault(field, [])
    return panel[field]


def card_index(cards, ref):
    """A card by position (0-based) or by its key."""
    if re.fullmatch(r"-?\d+", ref):
        index = int(ref)
        if not -len(cards) <= index < len(cards):
            raise LookupError(f"No card at index {index}.")
        return index % len(cards)
    for index, card in enumerate(cards):
        if isinstance(card, dict) and card.get("key") == ref:
            return index
    raise LookupError(f"No card with key '{ref}'.")


# --- HTTP --------------------------------------------------------------------------------------------

class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def handler_for(saver, digests, backend=None):
    """``backend`` holds optional hooks: status(), doorbell_test(panel), screenshot(panel) -> (bytes, type)."""
    backend = backend or {}

    class Handler(BaseHTTPRequestHandler):
        server_version = "NSPanelConfigAPI/1"

        def log_message(self, fmt, *args):
            log.debug("Config API: " + fmt, *args)

        def client(self):
            name = re.sub(r"[^A-Za-z0-9_.@:/ -]", "", self.headers.get("X-Client", ""))[:60] or "unnamed"
            return f"{self.client_address[0]} ({name})"

        def respond(self, status, body, content_type="application/json"):
            if content_type == "application/json":
                body = json.dumps(body).encode()
            self.send_response(status)
            if status == 401:
                self.send_header("WWW-Authenticate", 'Bearer realm="nspanel-config-api"')
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def body(self):
            if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
                raise ApiError(415, "Expected application/json.")
            try:
                size = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                size = -1
            if not 0 < size <= MAX_BYTES:
                raise ApiError(400, "Request body must be JSON smaller than 1 MiB.")
            try:
                data = json.loads(self.rfile.read(size))
            except (ValueError, UnicodeError):
                raise ApiError(400, "Request body is not valid JSON.")
            if not isinstance(data, dict):
                raise ApiError(400, "Expected a JSON object.")
            return data

        def handle_any(self, method):
            if self.headers.get("Origin"):
                # Browsers send Origin on cross-site requests; this API is for scripts only.
                self.respond(403, {"error": "Browser requests are not accepted."})
                return
            if not check_token(self.headers.get("Authorization"), digests):
                log.warning("Config API: refused %s %s from %s (no valid token)", method,
                            self.path.split("?")[0], self.client_address[0])
                self.respond(401, {"error": "A valid bearer token is required."})
                return
            url = urllib.parse.urlsplit(self.path)
            parts = [urllib.parse.unquote(p) for p in url.path.split("/") if p]
            query = urllib.parse.parse_qs(url.query)
            try:
                if parts[:2] != ["api", "v1"]:
                    raise ApiError(404, "Not found. The API lives under /api/v1.")
                self.route(method, parts[2:], query)
            except ApiError as exc:
                self.respond(exc.status, {"error": str(exc)})
            except LookupError as exc:
                self.respond(404, {"error": str(exc).strip("'\"")})
            except ConflictError as exc:
                self.respond(409, {"error": str(exc)})
            except ConfigError as exc:
                self.respond(400, {"error": str(exc)})
            except OSError:
                log.exception("Config API: %s %s failed", method, url.path)
                self.respond(500, {"error": "Unable to read or save panels.yaml. Check add-on logs."})

        def do_GET(self):
            self.handle_any("GET")

        def do_PUT(self):
            self.handle_any("PUT")

        def do_PATCH(self):
            self.handle_any("PATCH")

        def do_POST(self):
            self.handle_any("POST")

        def do_DELETE(self):
            self.handle_any("DELETE")

        def do_OPTIONS(self):
            self.respond(405, {"error": "Method not allowed."})

        # -- routes --

        def write(self, method, what, mutate, body):
            dry_run = bool(body.get("dryRun"))
            result = saver.change(mutate, body.get("revision"), dry_run)
            if not dry_run and result["changed"]:
                log.warning("Config API: %s %s by %s saved (backup %s)", method, what, self.client(), result["backup"])
                log.info("Config API diff for %s:\n%s", what, result["diff"])
            else:
                log.info("Config API: %s %s by %s: %s", method, what, self.client(),
                         "dry run" if dry_run else "no change")
            self.respond(200, result)

        def route(self, method, parts, query):
            if parts == ["config"] and method == "GET":
                config, state = saver.current()
                self.respond(200, {"config": redact(config), "revision": state["revision"],
                                   "panels": list((config.get("nspanels") or {}).keys()), "cardTypes": CARD_TYPES})
                return
            if parts == ["validate"] and method == "POST":
                body = self.body()
                before, state = saver.current()
                if "yaml" in body:
                    candidate = parse_yaml(body["yaml"])
                elif isinstance(body.get("config"), dict):
                    candidate = body["config"]
                else:
                    raise ApiError(400, "Send {\"config\": {...}} or {\"yaml\": \"...\"}.")
                candidate = restore_redacted(candidate, before)
                try:
                    validate(copy.deepcopy(candidate))
                    errors = []
                except ConfigError as exc:
                    errors = [str(exc)]
                self.respond(200, {"ok": not errors, "errors": errors, "revision": state["revision"],
                                   "diff": redacted_diff(before, candidate)})
                return
            if parts == ["status"] and method == "GET":
                self.respond(200, self.hook("status"))
                return
            if len(parts) < 2 or parts[0] != "panels":
                raise ApiError(404, "Not found.")
            name, rest = parts[1], parts[2:]
            if not rest:
                self.panel_route(method, name)
            elif rest == ["doorbell-test"] and method == "POST":
                config, _ = saver.current()
                panel_of(config, name)
                log.warning("Config API: doorbell test on %s by %s", name, self.client())
                self.respond(200, self.hook("doorbell_test", name))
            elif rest == ["screenshot"] and method == "GET":
                config, _ = saver.current()
                panel_of(config, name)
                image, kind = self.hook("screenshot", name)
                self.respond(200, image, kind)
            elif rest[0] in CARD_LISTS and len(rest) <= 2:
                self.card_route(method, name, rest[0], rest[1] if len(rest) == 2 else None)
            else:
                raise ApiError(404, "Not found.")

        def hook(self, key, *args):
            if key not in backend:
                raise ApiError(501, f"{key} is not available.")
            try:
                return backend[key](*args)
            except ApiError:
                raise
            except Exception as exc:  # the editor's own errors carry a status
                status = getattr(exc, "status", 502)
                raise ApiError(status, str(exc) or "The panel backend did not answer.")

        def panel_route(self, method, name):
            if method == "GET":
                config, state = saver.current()
                self.respond(200, {"panel": name, "settings": redact(panel_of(config, name)),
                                   "revision": state["revision"]})
                return
            if method not in ("PUT", "PATCH"):
                raise ApiError(405, "Use GET, PUT (replace) or PATCH (merge top-level keys; null removes one).")
            body = self.body()
            settings = body.get("settings")
            if not isinstance(settings, dict):
                raise ApiError(400, "Send {\"settings\": {...}}.")

            def mutate(config):
                panels = config.setdefault("nspanels", {})
                if method == "PUT":
                    panels[name] = restore_redacted(settings, panels.get(name))
                else:
                    panel = panel_of(config, name)
                    for key, value in settings.items():
                        if value is None:
                            panel.pop(key, None)
                        else:
                            panel[key] = restore_redacted({key: value}, panel)[key]
            self.write(method, f"panel {name}", mutate, body)

        def card_route(self, method, name, field, ref):
            if ref is None:
                if method == "GET":
                    config, state = saver.current()
                    self.respond(200, {"panel": name, "list": field, "revision": state["revision"],
                                       "cards": redact(card_list(panel_of(config, name), field))})
                    return
                if method != "POST":
                    raise ApiError(405, f"Use GET or POST (append) on {field}.")
                body = self.body()
                card = body.get("card")
                if not isinstance(card, dict):
                    raise ApiError(400, "Send {\"card\": {...}} and an optional \"index\".")
                position = body.get("index")
                if position is not None and (isinstance(position, bool) or not isinstance(position, int)):
                    raise ApiError(400, "index must be a whole number.")

                def append(config):
                    cards = card_list(panel_of(config, name), field)
                    cards.insert(len(cards) if position is None else position, card)
                self.write(method, f"{name}.{field} (add {card.get('type')})", append, body)
                return
            if method == "GET":
                config, state = saver.current()
                cards = card_list(panel_of(config, name), field)
                index = card_index(cards, ref)
                self.respond(200, {"panel": name, "list": field, "index": index, "card": redact(cards[index]),
                                   "revision": state["revision"]})
                return
            if method not in ("PUT", "DELETE"):
                raise ApiError(405, "Use GET, PUT (replace) or DELETE on a card.")
            body = self.body() if method == "PUT" or int(self.headers.get("Content-Length") or 0) else {}
            card = body.get("card")
            if method == "PUT" and not isinstance(card, dict):
                raise ApiError(400, "Send {\"card\": {...}}.")

            def mutate(config):
                cards = card_list(panel_of(config, name), field)
                index = card_index(cards, ref)
                if method == "DELETE":
                    del cards[index]
                else:
                    cards[index] = restore_redacted(card, cards[index])
            self.write(method, f"{name}.{field}[{ref}]", mutate, body)

    return Handler


def start(store, port=API_PORT, environ=None, token_file=TOKEN_FILE, backend=None):
    """Start the API in a daemon thread when a token is configured; returns the server or None."""
    try:
        digests = configured_digests(environ, token_file)
    except ValueError as exc:
        log.error("Config API not started: %s", exc)
        return None
    if not digests:
        log.info("Config API off: set the add-on option config_api_token (or %s) to turn it on.", token_file)
        return None
    try:
        server = ThreadingHTTPServer(("0.0.0.0", port), handler_for(Saver(store), digests, backend))
    except OSError:
        log.exception("Config API could not listen on port %s", port)
        return None
    threading.Thread(target=server.serve_forever, daemon=True, name="config-api").start()
    log.info("Config API listening on port %s (%d token(s))", port, len(digests))
    return server
