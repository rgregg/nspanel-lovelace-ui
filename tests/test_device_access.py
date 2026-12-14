"""The editor's device access for model custom panels: panel_devices.yaml, the live screenshot, the firmware's
drawing code served to the browser. The password must never reach the browser."""
import http.client
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
import urllib.error
from http.server import ThreadingHTTPServer
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / 'nspanel-lovelace-ui/rootfs/usr/bin/mqtt-manager'
sys.path.insert(0, str(BACKEND))
import web  # noqa: E402
from config_manager import ConfigStore  # noqa: E402

PANELS = '''nspanels:
  lab:
    model: custom
    panelRecvTopic: tele/lab/RESULT
    panelSendTopic: cmnd/lab/CustomSend
    cards: []
  bare:
    model: custom
    panelRecvTopic: tele/bare/RESULT
    panelSendTopic: cmnd/bare/CustomSend
    cards: []
'''
DEVICES = '''lab:
  host: lab-screen.lan
  password: "s3cret-pass"
  board: crowpanel-7
'''
BMP = b'BM' + b'\0' * 60


class FakeResponse(io.BytesIO):
    def __init__(self, body, kind):
        super().__init__(body)
        self.headers = {'Content-Type': kind}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeOpener:
    def __init__(self, body=BMP, kind='image/bmp', error=None):
        self.body, self.kind, self.error, self.urls = body, kind, error, []

    def open(self, url, timeout=None):
        self.urls.append(url)
        if self.error:
            raise self.error
        return FakeResponse(self.body, self.kind)


class DeviceAccessTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.devices = Path(self.dir.name) / 'panel_devices.yaml'
        self.devices.write_text(DEVICES)

    def tearDown(self):
        self.dir.cleanup()

    def test_summary_never_carries_the_password(self):
        self.assertEqual(web.device_summary('lab', self.devices), {'board': 'crowpanel-7', 'screenshot': True})
        self.assertEqual(web.device_summary('bare', self.devices), {'board': None, 'screenshot': False})
        self.assertEqual(web.device_summary('lab', Path(self.dir.name) / 'missing.yaml'), {'board': None, 'screenshot': False})
        self.assertNotIn('s3cret', json.dumps(web.device_summary('lab', self.devices)))

    def test_bad_file_is_reported_without_its_content(self):
        self.devices.write_text('lab: [unclosed\n  password: s3cret')
        summary = web.device_summary('lab', self.devices)
        self.assertFalse(summary['screenshot'])
        self.assertNotIn('s3cret', summary['error'])

    def test_screenshot_comes_from_the_configured_host(self):
        opener = FakeOpener()
        self.assertEqual(web.fetch_screenshot('lab', self.devices, opener), (BMP, 'image/bmp'))
        self.assertEqual(opener.urls, ['http://lab-screen.lan/screenshot'])

    def test_screenshot_errors(self):
        with self.assertRaises(web.DeviceAccessError) as missing:
            web.fetch_screenshot('bare', self.devices, FakeOpener())
        self.assertEqual(missing.exception.status, 404)
        refused = urllib.error.HTTPError('http://x/screenshot', 401, 'Unauthorized', {}, None)
        with self.assertRaises(web.DeviceAccessError) as denied:
            web.fetch_screenshot('lab', self.devices, FakeOpener(error=refused))
        self.assertIn('refused the password', str(denied.exception))
        self.assertNotIn('s3cret', str(denied.exception))
        with self.assertRaises(web.DeviceAccessError) as down:
            web.fetch_screenshot('lab', self.devices, FakeOpener(error=OSError('no route')))
        self.assertEqual(down.exception.status, 504)
        with self.assertRaises(web.DeviceAccessError):
            web.fetch_screenshot('lab', self.devices, FakeOpener(body=b'<html>', kind='text/html'))

    def test_host_must_be_a_plain_host(self):
        for host in ('evil.lan/x?', 'http://lab.lan', 'a b', 'lab.lan:99999999'):
            with self.subTest(host=host):
                self.devices.write_text(f'lab:\n  host: "{host}"\n  password: p\n')
                with self.assertRaises(web.DeviceAccessError):
                    web.fetch_screenshot('lab', self.devices, FakeOpener())
        self.devices.write_text('lab:\n  host: "192.0.2.7:8080"\n  password: p\n')
        opener = FakeOpener()
        web.fetch_screenshot('lab', self.devices, opener)
        self.assertEqual(opener.urls, ['http://192.0.2.7:8080/screenshot'])


class EditorRouteTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        path = Path(self.dir.name) / 'panels.yaml'
        path.write_text(PANELS)
        self.devices = Path(self.dir.name) / 'panel_devices.yaml'
        self.devices.write_text(DEVICES)
        self.patch = mock.patch.object(web, 'DEVICES_FILE', str(self.devices))
        self.patch.start()
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), web.handler_for(ConfigStore(path), '127.0.0.1'))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.patch.stop()
        self.dir.cleanup()

    def get(self, path):
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port)
        conn.request('GET', path)
        response = conn.getresponse()
        return response.status, response.getheader('Content-Type'), response.read()

    def test_screenshot_route(self):
        with mock.patch.object(web, 'fetch_screenshot', return_value=(BMP, 'image/bmp')) as fetch:
            self.assertEqual(self.get('/api/screenshot?panel=lab'), (200, 'image/bmp', BMP))
            fetch.assert_called_once_with('lab')
            status, _, body = self.get('/api/screenshot?panel=nope')
            self.assertEqual(status, 404)
            self.assertEqual(fetch.call_count, 1)

    def test_config_never_carries_device_passwords(self):
        status, _, body = self.get('/api/config')
        self.assertEqual(status, 200)
        self.assertNotIn(b's3cret', body)

    def test_preview_adds_device_access_for_custom_panels(self):
        reply = {'panel': 'lab', 'model': 'custom', 'cards': [], 'errors': []}
        with mock.patch.object(web, 'forward_backend', return_value=dict(reply)):
            result = web.forward_preview({'yaml': PANELS, 'panel': 'lab'})
        self.assertEqual(result['access'], {'board': 'crowpanel-7', 'screenshot': True})
        self.assertNotIn('s3cret', json.dumps(result))
        with mock.patch.object(web, 'forward_backend', return_value={'panel': 'x', 'model': 'eu'}):
            self.assertNotIn('access', web.forward_preview({'yaml': PANELS}))

    def test_wasm_is_allowed_and_served(self):
        status, kind, _ = self.get('/')
        self.assertEqual(status, 200)
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port)
        conn.request('GET', '/')
        self.assertIn("'wasm-unsafe-eval'", conn.getresponse().getheader('Content-Security-Policy'))
        status, kind, body = self.get('/nightstand/build-info.json')
        self.assertEqual((status, kind), (200, 'application/json; charset=utf-8'))
        self.assertEqual(json.loads(body)['repository'], 'rgregg/nightstand-screen')
        for name, mime in (('nightstand-ui.js', 'text/javascript'), ('nightstand-ui-800x480.wasm', 'application/wasm'),
                           ('nightstand-ui-1024x600.mjs', 'text/javascript'), ('fonts/mdi_subset.ttf', 'font/ttf')):
            with self.subTest(name=name):
                status, kind, _ = self.get('/nightstand/' + name)
                self.assertEqual(status, 200)
                self.assertTrue(kind.startswith(mime))

    def test_nightstand_route_serves_only_its_own_files(self):
        for path in ('/nightstand/../web.py', '/nightstand/..%2Fweb.py', '/nightstand/fonts/../../web.py',
                     '/nightstand/missing.js', '/nightstand/README.md', '/nightstand/a/b/c.js'):
            with self.subTest(path=path):
                self.assertEqual(self.get(path)[0], 404)


if __name__ == '__main__':
    unittest.main()
