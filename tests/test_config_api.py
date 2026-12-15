"""Config API for agents (config_api.py). Run with python -m unittest discover -s tests."""
import hashlib
import http.client
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / 'nspanel-lovelace-ui/rootfs/usr/bin/mqtt-manager'
sys.path.insert(0, str(BACKEND))
import config_api  # noqa: E402
from config_manager import ConfigStore, parse_yaml  # noqa: E402
import yaml  # noqa: E402

TOKEN = "test-token-0123456789abcdefghij"

CONFIG = {
    "mqtt_server": "mqtt.lan",
    "mqtt_username": "nspanel",
    "mqtt_password": "hunter2-mqtt",
    "home_assistant_token": "ha-long-lived",
    "nspanels": {
        "nightstand_dev": {
            "panelRecvTopic": "nightstand/tele/RESULT", "panelSendTopic": "nightstand/cmnd/CustomSend",
            "model": "custom", "locale": "en_US", "timeFormat": "%H:%M", "dateFormat": "full",
            "screensaver": {"entities": []},
            "cards": [{"type": "cardEntities", "key": "main", "entities": [{"entity": "light.lamp"}]}],
        },
        "voice_dev": {
            "panelRecvTopic": "voice/tele/RESULT", "panelSendTopic": "voice/cmnd/CustomSend",
            "model": "custom", "locale": "en_US", "timeFormat": "%H:%M", "dateFormat": "full",
            "screensaver": {"entities": []},
            "cards": [{"type": "cardEntities", "entities": [{"entity": "light.desk"}]}],
            "hiddenCards": [{"type": "cardDoorbell", "key": "doorbell", "doorbell": "binary_sensor.front_door_visitor",
                             "camera": "camera.front_door", "popup": "never"}],
        },
    },
}

DOORBELL = {"type": "cardDoorbell", "key": "doorbell", "doorbell": "binary_sensor.front_door_visitor",
            "camera": "camera.front_door", "timeout": 30, "popup": "quietHours",
            "quietStart": "22:00", "quietEnd": "07:00"}


class TokenTests(unittest.TestCase):
    def test_plain_and_hashed_tokens_match(self):
        hashed = "sha256:" + hashlib.sha256(TOKEN.encode()).hexdigest()
        for configured in (TOKEN, hashed, hashed.upper().replace("SHA256:", "sha256:")):
            digests = [config_api.token_digest(configured)]
            self.assertTrue(config_api.check_token(f"Bearer {TOKEN}", digests))
            self.assertFalse(config_api.check_token(f"Bearer {TOKEN}x", digests))
            self.assertFalse(config_api.check_token(f"Basic {TOKEN}", digests))
            self.assertFalse(config_api.check_token("", digests))

    def test_short_or_bad_tokens_are_refused(self):
        with self.assertRaises(ValueError):
            config_api.token_digest("short")
        with self.assertRaises(ValueError):
            config_api.token_digest("sha256:abc")
        self.assertIsNone(config_api.token_digest("  "))

    def test_token_file_and_option(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "token"
            path.write_text("# agents\nsha256:" + hashlib.sha256(b"y" * 30).hexdigest() + "\n")
            digests = config_api.configured_digests({"CONFIG_API_TOKEN": TOKEN}, path)
            self.assertEqual(len(digests), 2)
            self.assertTrue(config_api.check_token("Bearer " + "y" * 30, digests))
            self.assertEqual(config_api.configured_digests({}, Path(folder) / "missing"), [])

    def test_api_stays_off_without_token(self):
        with tempfile.TemporaryDirectory() as folder:
            store = ConfigStore(Path(folder) / "panels.yaml")
            self.assertIsNone(config_api.start(store, port=0, environ={}, token_file=Path(folder) / "none"))


class RedactionTests(unittest.TestCase):
    def test_secrets_are_redacted_and_restored(self):
        shown = config_api.redact(CONFIG)
        text = json.dumps(shown)
        self.assertNotIn("hunter2-mqtt", text)
        self.assertNotIn("ha-long-lived", text)
        self.assertEqual(shown["mqtt_username"], "nspanel")
        self.assertEqual(shown["nspanels"]["voice_dev"]["hiddenCards"][0]["key"], "doorbell")
        self.assertEqual(config_api.restore_redacted(shown, CONFIG), CONFIG)

    def test_placeholder_without_a_stored_value_is_refused(self):
        with self.assertRaises(config_api.ConfigError):
            config_api.restore_redacted({"mqtt_password": config_api.REDACTED}, {})


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name) / "panels.yaml"
        self.original = "# hand written\n" + yaml.safe_dump(CONFIG, sort_keys=False)
        self.path.write_text(self.original)
        self.store = ConfigStore(self.path)
        self.rings = []
        backend = {"status": lambda: {"panels": {"voice_dev": "online"}},
                   "doorbell_test": lambda panel: self.rings.append(panel) or {"ok": True}}
        handler = config_api.handler_for(config_api.Saver(self.store), [config_api.token_digest(TOKEN)], backend)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.folder.cleanup()

    def call(self, method, path, body=None, token=TOKEN, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        sent = {"X-Client": "unittest", **(headers or {})}
        if token:
            sent["Authorization"] = f"Bearer {token}"
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            sent["Content-Type"] = "application/json"
        connection.request(method, path, data, sent)
        response = connection.getresponse()
        raw = response.read()
        connection.close()
        kind = response.getheader("Content-Type", "")
        return response.status, (json.loads(raw) if kind == "application/json" else raw), response

    def on_disk(self):
        return parse_yaml(self.path.read_text())

    def test_requires_token(self):
        for token in (None, "wrong-token-0123456789abcdef"):
            status, body, response = self.call("GET", "/api/v1/config", token=token)
            self.assertEqual(status, 401)
            self.assertNotIn("nspanels", json.dumps(body))
        self.assertEqual(self.call("PUT", "/api/v1/panels/voice_dev", {"settings": {}}, token=None)[0], 401)
        self.assertEqual(self.path.read_text(), self.original)

    def test_no_cors(self):
        status, _, response = self.call("GET", "/api/v1/config", headers={"Origin": "https://evil.example"})
        self.assertEqual(status, 403)
        self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
        status, _, response = self.call("OPTIONS", "/api/v1/config", token=None)
        self.assertEqual(status, 405)
        self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
        status, _, response = self.call("GET", "/api/v1/config")
        self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))

    def test_get_config_redacts_secrets(self):
        status, body, _ = self.call("GET", "/api/v1/config")
        self.assertEqual(status, 200)
        text = json.dumps(body)
        self.assertNotIn("hunter2-mqtt", text)
        self.assertNotIn("ha-long-lived", text)
        self.assertEqual(body["panels"], ["nightstand_dev", "voice_dev"])
        self.assertEqual(body["config"]["mqtt_password"], "<redacted>")
        self.assertEqual(len(body["revision"]), 64)

    def test_get_panel_and_card(self):
        status, body, _ = self.call("GET", "/api/v1/panels/voice_dev")
        self.assertEqual((status, body["settings"]["model"]), (200, "custom"))
        status, body, _ = self.call("GET", "/api/v1/panels/voice_dev/hiddenCards/doorbell")
        self.assertEqual((status, body["index"], body["card"]["popup"]), (200, 0, "never"))
        status, body, _ = self.call("GET", "/api/v1/panels/voice_dev/cards/0")
        self.assertEqual(body["card"]["type"], "cardEntities")
        self.assertEqual(self.call("GET", "/api/v1/panels/nope")[0], 404)
        self.assertEqual(self.call("GET", "/api/v1/panels/voice_dev/cards/7")[0], 404)
        self.assertEqual(self.call("GET", "/api/v1/panels/voice_dev/hiddenCards/missing")[0], 404)

    def test_add_hidden_doorbell_card_backs_up_and_diffs(self):
        status, body, _ = self.call("POST", "/api/v1/panels/nightstand_dev/hiddenCards", {"card": DOORBELL})
        self.assertEqual(status, 200, body)
        self.assertTrue(body["changed"])
        self.assertIn("+  - type: cardDoorbell", body["diff"].replace("    - type", "  - type"))
        self.assertIn("quietHours", body["diff"])
        self.assertNotIn("hunter2-mqtt", body["diff"])
        backup = Path(self.folder.name) / "backups" / body["backup"]
        self.assertEqual(backup.read_text(), self.original)
        saved = self.on_disk()
        self.assertEqual(saved["nspanels"]["nightstand_dev"]["hiddenCards"], [DOORBELL])
        self.assertEqual(saved["mqtt_password"], "hunter2-mqtt")  # secrets survive the rewrite
        self.assertEqual(body["revision"], self.store.read()["revision"])

    def test_patch_card_field(self):
        status, body, _ = self.call("GET", "/api/v1/panels/voice_dev/hiddenCards/doorbell")
        card = {**body["card"], "popup": "always"}
        status, body, _ = self.call("PUT", "/api/v1/panels/voice_dev/hiddenCards/doorbell", {"card": card})
        self.assertEqual(status, 200, body)
        self.assertIn("-      popup: never", body["diff"])
        self.assertIn("+      popup: always", body["diff"])
        self.assertEqual(self.on_disk()["nspanels"]["voice_dev"]["hiddenCards"][0]["popup"], "always")

    def test_invalid_change_is_refused_and_not_saved(self):
        bad = {**DOORBELL, "popup": "quietHours", "quietEnd": "22:00"}
        status, body, _ = self.call("POST", "/api/v1/panels/nightstand_dev/hiddenCards", {"card": bad})
        self.assertEqual(status, 400)
        self.assertIn("quiet hours", body["error"])
        self.assertEqual(self.path.read_text(), self.original)
        self.assertFalse((Path(self.folder.name) / "backups").exists())

    def test_dry_run_and_validate(self):
        status, body, _ = self.call("POST", "/api/v1/panels/nightstand_dev/hiddenCards",
                                    {"card": DOORBELL, "dryRun": True})
        self.assertEqual(status, 200)
        self.assertTrue(body["dryRun"])
        self.assertIn("cardDoorbell", body["diff"])
        self.assertEqual(self.path.read_text(), self.original)
        config = self.call("GET", "/api/v1/config")[1]["config"]
        config["nspanels"]["voice_dev"]["sleepTimeout"] = -1
        status, body, _ = self.call("POST", "/api/v1/validate", {"config": config})
        self.assertEqual(status, 200)
        self.assertFalse(body["ok"])
        self.assertIn("sleepTimeout", body["errors"][0])
        config["nspanels"]["voice_dev"]["sleepTimeout"] = 30
        status, body, _ = self.call("POST", "/api/v1/validate", {"config": config})
        self.assertTrue(body["ok"], body)
        self.assertIn("sleepTimeout: 30", body["diff"])
        self.assertEqual(self.path.read_text(), self.original)

    def test_put_and_patch_panel_keep_redacted_secrets(self):
        settings = self.call("GET", "/api/v1/panels/voice_dev")[1]["settings"]
        settings["sleepTimeout"] = 45
        status, body, _ = self.call("PUT", "/api/v1/panels/voice_dev", {"settings": settings})
        self.assertEqual(status, 200, body)
        status, body, _ = self.call("PATCH", "/api/v1/panels/voice_dev", {"settings": {"sleepTimeout": None,
                                                                                       "screenBrightness": 80}})
        self.assertEqual(status, 200, body)
        panel = self.on_disk()["nspanels"]["voice_dev"]
        self.assertNotIn("sleepTimeout", panel)
        self.assertEqual(panel["screenBrightness"], 80)
        self.assertEqual(len(list((Path(self.folder.name) / "backups").glob("panels-*.yaml"))), 2)

    def test_stale_revision_conflicts(self):
        status, body, _ = self.call("PATCH", "/api/v1/panels/voice_dev",
                                    {"settings": {"sleepTimeout": 9}, "revision": "0" * 64})
        self.assertEqual(status, 409)
        self.assertEqual(self.path.read_text(), self.original)

    def test_delete_card(self):
        status, body, _ = self.call("DELETE", "/api/v1/panels/voice_dev/hiddenCards/doorbell")
        self.assertEqual(status, 200, body)
        self.assertEqual(self.on_disk()["nspanels"]["voice_dev"]["hiddenCards"], [])

    def test_doorbell_test_and_status(self):
        status, body, _ = self.call("POST", "/api/v1/panels/voice_dev/doorbell-test", {})
        self.assertEqual((status, self.rings), (200, ["voice_dev"]))
        self.assertEqual(self.call("POST", "/api/v1/panels/nope/doorbell-test", {})[0], 404)
        self.assertEqual(self.call("GET", "/api/v1/status")[1], {"panels": {"voice_dev": "online"}})
        self.assertEqual(self.call("GET", "/api/v1/panels/voice_dev/screenshot")[0], 501)

    def test_panelctl_client(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        import contextlib
        import io
        import os
        import panelctl
        url = f"http://127.0.0.1:{self.server.server_port}"
        os.environ["NSPANEL_CONFIG_API_TOKEN"] = TOKEN
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                panelctl.main(["--url", url, "add-card", "nightstand_dev", "hiddenCards", json.dumps(DOORBELL)])
                panelctl.main(["--url", url, "set-card", "voice_dev", "hiddenCards", "doorbell", "popup=always"])
                panelctl.main(["--url", url, "--dry-run", "set-panel", "voice_dev", "sleepTimeout=30"])
                panelctl.main(["--url", url, "card", "voice_dev", "hiddenCards", "doorbell"])
        finally:
            del os.environ["NSPANEL_CONFIG_API_TOKEN"]
        text = out.getvalue()
        self.assertIn("dry run: nothing saved", text)
        self.assertIn("popup: always", text)
        saved = self.on_disk()["nspanels"]
        self.assertEqual(saved["nightstand_dev"]["hiddenCards"], [DOORBELL])
        self.assertEqual(saved["voice_dev"]["hiddenCards"][0]["popup"], "always")
        self.assertNotIn("sleepTimeout", saved["voice_dev"])

    def test_backups_are_pruned(self):
        saver = config_api.Saver(self.store, keep=2)
        for timeout in (11, 12, 13):
            saver.change(lambda c, t=timeout: c["nspanels"]["voice_dev"].update(sleepTimeout=t))
        self.assertEqual(len(list(saver.backup_dir.glob("panels-*.yaml"))), 2)


if __name__ == "__main__":
    unittest.main()
