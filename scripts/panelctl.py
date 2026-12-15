#!/usr/bin/env python3
"""panelctl: change NSPanel / custom-panel screens through the add-on's config API (no SSH).

The token comes from the environment, never from an argument:

    NSPANEL_CONFIG_API_TOKEN   the bearer token (with the secret broker: asb nspanel-config-api -- python3 ...)
    NSPANEL_CONFIG_API_URL     the API, default http://homeassistant.local:8097 (or pass --url)

Examples:
    panelctl.py panels
    panelctl.py show nightstand_dev                      # a panel's settings (secrets redacted)
    panelctl.py cards voice_dev hiddenCards              # one card list
    panelctl.py card voice_dev hiddenCards doorbell      # one card, by index or key
    panelctl.py set-card voice_dev hiddenCards doorbell popup=always [--dry-run]
    panelctl.py add-card nightstand_dev hiddenCards '{"type": "cardDoorbell", ...}' [--dry-run]
    panelctl.py put-card PANEL LIST REF card.json        # replace a card with a JSON/YAML file (- for stdin)
    panelctl.py delete-card PANEL LIST REF
    panelctl.py set-panel nightstand_dev sleepTimeout=30 screenBrightness=80   # key=null removes a key
    panelctl.py validate panels.yaml                     # dry run of a whole file: errors and diff
    panelctl.py ring voice_dev                           # show the doorbell page as if it rang
    panelctl.py status
    panelctl.py screenshot nightstand_dev shot.bmp

Values in key=value are read as YAML (30 -> number, true -> bool, "07:00" stays text).
Every save prints the diff and the backup file name the add-on made first. See the add-on DOCS.md,
"Config API for agents".
"""
import argparse
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.parse
import urllib.request

import yaml


class Client:
    def __init__(self, url, token, name="panelctl"):
        self.url, self.token, self.name = url.rstrip("/"), token, name

    def call(self, method, path, body=None, raw=False):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.url + "/api/v1/" + path, data=data, method=method)
        request.add_header("Authorization", "Bearer " + self.token)
        request.add_header("X-Client", self.name)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = response.read()
        except urllib.error.HTTPError as exc:
            try:
                message = json.loads(exc.read()).get("error")
            except ValueError:
                message = None
            raise SystemExit(f"panelctl: {method} {path}: {exc.code} {message or exc.reason}")
        except OSError as exc:
            raise SystemExit(f"panelctl: cannot reach {self.url}: {exc}")
        return payload if raw else json.loads(payload)


def quote(*parts):
    return "/".join(urllib.parse.quote(str(p), safe="") for p in parts)


def assignments(pairs):
    out = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep or not key:
            raise SystemExit(f"panelctl: expected key=value, got '{pair}'")
        out[key] = yaml.safe_load(value) if value != "" else ""
    return out


def load(source):
    """A card or config from inline JSON, a file, or - (stdin); JSON or YAML."""
    if source == "-":
        text = sys.stdin.read()
    elif source.lstrip().startswith("{"):
        text = source
    else:
        text = Path(source).read_text(encoding="utf-8")
    return yaml.safe_load(text)


def show(value):
    print(yaml.safe_dump(value, sort_keys=False, allow_unicode=True), end="")


def report(result):
    if result.get("diff"):
        print(result["diff"], end="" if result["diff"].endswith("\n") else "\n")
    if result.get("dryRun"):
        print("dry run: nothing saved")
    elif result.get("changed"):
        print(f"saved; backup {result.get('backup')}; revision {result.get('revision', '')[:12]}")
    else:
        print("no change")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default=os.environ.get("NSPANEL_CONFIG_API_URL", "http://homeassistant.local:8097"))
    parser.add_argument("--client", default=os.environ.get("NSPANEL_CONFIG_API_CLIENT", "panelctl"),
                        help="name logged by the add-on for each change")
    parser.add_argument("--dry-run", action="store_true", help="validate and show the diff without saving")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("panels")
    sub.add_parser("config")
    sub.add_parser("status")
    p = sub.add_parser("show"); p.add_argument("panel")
    p = sub.add_parser("cards"); p.add_argument("panel"); p.add_argument("list", choices=["cards", "hiddenCards"])
    for name in ("card", "delete-card"):
        p = sub.add_parser(name); p.add_argument("panel"); p.add_argument("list", choices=["cards", "hiddenCards"])
        p.add_argument("ref", help="index (0-based) or the card's key")
    p = sub.add_parser("set-card"); p.add_argument("panel"); p.add_argument("list", choices=["cards", "hiddenCards"])
    p.add_argument("ref"); p.add_argument("values", nargs="+", metavar="key=value")
    p = sub.add_parser("put-card"); p.add_argument("panel"); p.add_argument("list", choices=["cards", "hiddenCards"])
    p.add_argument("ref"); p.add_argument("card", help="JSON text, a JSON/YAML file, or - for stdin")
    p = sub.add_parser("add-card"); p.add_argument("panel"); p.add_argument("list", choices=["cards", "hiddenCards"])
    p.add_argument("card", help="JSON text, a JSON/YAML file, or - for stdin")
    p.add_argument("--index", type=int, help="insert at this position (default: the end)")
    p = sub.add_parser("set-panel"); p.add_argument("panel"); p.add_argument("values", nargs="+", metavar="key=value")
    p = sub.add_parser("validate"); p.add_argument("file", help="a whole panels.yaml (- for stdin)")
    p = sub.add_parser("ring"); p.add_argument("panel")
    p = sub.add_parser("screenshot"); p.add_argument("panel"); p.add_argument("output")
    args = parser.parse_args(argv)

    token = os.environ.get("NSPANEL_CONFIG_API_TOKEN", "").strip()
    if not token:
        raise SystemExit("panelctl: set NSPANEL_CONFIG_API_TOKEN (e.g. asb nspanel-config-api -- python3 panelctl.py ...)")
    api = Client(args.url, token, args.client)
    write = {"dryRun": True} if args.dry_run else {}

    if args.command == "panels":
        print("\n".join(api.call("GET", "config")["panels"]))
    elif args.command == "config":
        show(api.call("GET", "config")["config"])
    elif args.command == "status":
        show(api.call("GET", "status"))
    elif args.command == "show":
        show(api.call("GET", quote("panels", args.panel))["settings"])
    elif args.command == "cards":
        show(api.call("GET", quote("panels", args.panel, args.list))["cards"])
    elif args.command == "card":
        show(api.call("GET", quote("panels", args.panel, args.list, args.ref))["card"])
    elif args.command == "delete-card":
        report(api.call("DELETE", quote("panels", args.panel, args.list, args.ref), write))
    elif args.command == "set-card":
        current = api.call("GET", quote("panels", args.panel, args.list, args.ref))
        card = current["card"]
        for key, value in assignments(args.values).items():
            if value is None:
                card.pop(key, None)
            else:
                card[key] = value
        report(api.call("PUT", quote("panels", args.panel, args.list, args.ref),
                        {"card": card, "revision": current["revision"], **write}))
    elif args.command == "put-card":
        report(api.call("PUT", quote("panels", args.panel, args.list, args.ref), {"card": load(args.card), **write}))
    elif args.command == "add-card":
        body = {"card": load(args.card), **write}
        if args.index is not None:
            body["index"] = args.index
        report(api.call("POST", quote("panels", args.panel, args.list), body))
    elif args.command == "set-panel":
        report(api.call("PATCH", quote("panels", args.panel), {"settings": assignments(args.values), **write}))
    elif args.command == "validate":
        text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
        result = api.call("POST", "validate", {"yaml": text})
        print("valid" if result["ok"] else "invalid: " + "; ".join(result["errors"]))
        if result.get("diff"):
            print(result["diff"], end="")
        return 0 if result["ok"] else 1
    elif args.command == "ring":
        api.call("POST", quote("panels", args.panel, "doorbell-test"), {})
        print(f"rang {args.panel}")
    elif args.command == "screenshot":
        Path(args.output).write_bytes(api.call("GET", quote("panels", args.panel, "screenshot"), raw=True))
        print(f"saved {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
