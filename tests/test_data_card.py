"""cardData: the data pages for ESP32 screens (data_cards.py, libs/ha_history.py)."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

BACKEND = Path(__file__).resolve().parents[1] / 'nspanel-lovelace-ui/rootfs/usr/bin/mqtt-manager'
sys.path.insert(0, str(BACKEND))
with patch.dict(sys.modules, {name: types.ModuleType(name) for name in
                             ('websocket', 'dateutil', 'dateutil.parser', 'babel')}):
    import data_cards
    import libs.ha_history as ha_history
import config_manager


def ago(**kw):
    return (datetime.now(timezone.utc) - timedelta(**kw)).isoformat()


STATES = {
    'sensor.ups_load': {'state': '27', 'attributes': {'unit_of_measurement': '%', 'friendly_name': 'UPS load'}},
    'sensor.closet_power': {'state': '424.37', 'attributes': {'unit_of_measurement': 'W'}},
    'sensor.ups_runtime': {'state': '11.2666666', 'attributes': {'unit_of_measurement': 'min'}},
    'binary_sensor.router': {'state': 'on', 'attributes': {'device_class': 'connectivity', 'friendly_name': 'router'},
                             'last_changed': ago(days=12, hours=1)},
    'binary_sensor.server': {'state': 'off', 'attributes': {'device_class': 'connectivity'}, 'last_changed': ago(minutes=14)},
    'binary_sensor.disk': {'state': 'on', 'attributes': {'device_class': 'problem'}, 'last_changed': ago(hours=2)},
    'sensor.frigate_status': {'state': 'running', 'attributes': {}},
}
TEMPLATES = {'{{ 1 + 1 }}': '2', "{{ is_state('sensor.frigate_status', 'running') }}": 'True',
             '{{ false }}': 'False', '{{ "4 updates" }}': '4 updates'}


class FakePanel:
    def __init__(self):
        self.cards, self.hidden_cards = {}, {}
        self.msg_out_queue, self.sendTopic = [], 'cmnd/test/CustomSend'
        self.current_card = None

    def searchCard(self, iid):
        return self.cards.get(iid)


def card(config, panel=None):
    panel = panel or FakePanel()
    c = data_cards.DataCard('en_US', {'type': 'cardData', **config}, panel)
    panel.cards[c.iid] = c
    panel.current_card = c
    return c


class DataCardTests(unittest.TestCase):
    def setUp(self):
        self.series = {}
        self.sent = []
        patches = [
            patch.object(data_cards.libs.home_assistant, 'get_entity_data', side_effect=STATES.get),
            patch.object(data_cards.libs.home_assistant, 'get_template', side_effect=lambda t, d=None: TEMPLATES.get(t)),
            patch.object(data_cards.libs.home_assistant, 'sensor_display_precision', {}),
            patch.object(data_cards.libs.ha_history, 'get_series', side_effect=lambda e, h, p: self.series.get(e, [])),
            patch.object(data_cards.libs.panel_cmd, 'custom_send', side_effect=lambda q, t, m: self.sent.append(m)),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def fields(self, payload):
        return payload.split('~')

    def test_header_carries_layout_page_and_section_types(self):
        panel = FakePanel()
        a = card({'title': 'Servers', 'layout': 'top-bottom', 'sections': [{'type': 'stats'}, {'type': 'status'}]}, panel)
        b = card({'title': 'Net', 'sections': [{'type': 'trend', 'entity': 'sensor.closet_power'}]}, panel)
        a.iid_next = b.iid
        f = self.fields(a.messages()[0][1])
        self.assertEqual(f[0], 'entityUpd')
        self.assertEqual(f[1], 'Servers')
        self.assertEqual(f[9], f'navigate.{b.iid}')     # next nav entity
        self.assertEqual(f[14:], ['top-bottom', '0', '2', '0', '0', '', '2', 'stats', 'status'])

    def test_stats_value_unit_threshold_level_and_sub(self):
        c = card({'sections': [{'type': 'stats', 'columns': 2, 'entities': [
            {'entity': 'sensor.ups_load', 'name': 'Load', 'icon': 'mdi:flash', 'thresholds': {'warning': 25, 'critical': 80},
             'sub': '{{ 1 + 1 }}', 'trend': True},
            {'entity': 'sensor.ups_runtime', 'precision': 0, 'thresholds': {'warning': 15, 'critical': 5, 'below': True}},
            {'entity': 'sensor.closet_power'}]}]})
        f = self.fields(dict(c.messages())['section0'])
        self.assertEqual(f[:7], ['sectionUpd', '0', 'stats', '', '', '2', '3'])
        self.assertEqual(f[7:15], ['sensor.ups_load', f[8], 'Load', '27', '%', '2', '1', '1'])
        self.assertNotEqual(f[8], '')                     # the icon glyph
        self.assertEqual(f[15:23], ['sensor.ups_runtime', '', 'sensor.ups_runtime', '11', 'min', '', '1', '0'])
        self.assertEqual(f[26:27], ['424'])               # auto precision: 0 decimals at 100+

    def test_status_states_details_sort_and_summary(self):
        c = card({'sections': [{'type': 'status', 'title': 'Hosts', 'sort': 'problems_first', 'entities': [
            {'entity': 'binary_sensor.router'},
            {'entity': 'binary_sensor.server', 'name': 'dibble-server'},
            {'entity': 'binary_sensor.disk', 'name': 'disk 3'},
            {'entity': 'sensor.frigate_status', 'name': 'Frigate', 'detail': '{{ "4 updates" }}',
             'warning': '{{ is_state(\'sensor.frigate_status\', \'running\') }}'},
            {'entity': 'sensor.missing', 'name': 'gone'}]}]})
        f = self.fields(dict(c.messages())['section0'])
        self.assertEqual(f[3:7], ['Hosts', '1 of 5 up', '0', '5'])
        rows = [f[7 + i * 4: 11 + i * 4] for i in range(5)]
        self.assertEqual([r[1] for r in rows], ['down', 'down', 'warn', 'unknown', 'up'])
        self.assertEqual(rows[0][2:], ['dibble-server', 'for 14 min'])
        self.assertEqual(rows[1][2:], ['disk 3', 'for 2 h'])       # a problem sensor that is on is down
        self.assertEqual(rows[2][3], '4 updates')
        self.assertEqual(rows[4][2:], ['router', 'up 12 d'])

    def test_gauge_permille_and_level(self):
        c = card({'sections': [{'type': 'gauge', 'entities': [
            {'entity': 'sensor.ups_load', 'name': 'UPS', 'min': 0, 'max': 50, 'thresholds': {'warning': 50}}]}]})
        f = self.fields(dict(c.messages())['section0'])
        self.assertEqual(f[7:14], ['sensor.ups_load', 'UPS', '27', '%', '', '540', '0'])

    def test_alerts_rules_footer_and_badge_across_cards(self):
        panel = FakePanel()
        servers = card({'title': 'Servers', 'sections': [{'type': 'stats', 'entities': []}]}, panel)
        alerts = card({'title': 'Alerts', 'key': 'alerts', 'sections': [{'type': 'alerts', 'rules': [
            {'entity': 'binary_sensor.server', 'state': 'off', 'severity': 'critical', 'title': 'Server down'},
            {'entity': 'binary_sensor.disk', 'severity': 'serious'},
            {'when': '{{ false }}', 'title': 'never'},
            {'when': "{{ is_state('sensor.frigate_status', 'running') }}", 'severity': 'warning', 'title': 'Frigate',
             'sub': 'running'}],
            'footer': ['{{ "4 updates" }}']}]}, panel)
        f = self.fields(dict(alerts.messages())['section0'])
        self.assertEqual(f[6], '4')
        self.assertEqual(f[7:11], ['binary_sensor.server', 'critical', 'Server down', '14 min'])
        self.assertEqual(f[11:15], ['binary_sensor.disk', 'serious', 'binary_sensor.disk', '2 h'])
        self.assertEqual(f[15:19], ['', 'warning', 'Frigate', 'running'])
        self.assertEqual(f[19:23], ['', 'note', '4 updates', ''])
        # The badge on the other card counts the same problems and links to the alerts card.
        header = self.fields(servers.messages()[0][1])
        self.assertEqual(header[17:20], ['3', '3', 'navigate.alerts'])
        self.assertIn('binary_sensor.disk', servers.get_entities())

    def test_trend_section_stats_and_points(self):
        self.series['sensor.closet_power'] = [400, None, 420, 440]
        c = card({'sections': [{'type': 'trend', 'entity': 'sensor.closet_power', 'name': 'Closet', 'floor': 0}]})
        msgs = dict(c.messages())
        f = self.fields(msgs['section0'])
        self.assertEqual(f[3:7], ['', '-24h', '0', '1'])
        self.assertEqual(f[7:15], ['sensor.closet_power', '', 'Closet', '424', 'W', 'peak 440', 'avg 420', ''])
        self.assertEqual(msgs['trend0.0'], 'trendUpd~0~0~0~440~232,,243,255')

    def test_stat_tile_trend_names_its_window(self):
        asked = []
        with patch.object(data_cards.libs.ha_history, 'get_series', side_effect=lambda e, h, p: asked.append((e, h, p)) or []):
            c = card({'sections': [{'type': 'stats', 'entities': [
                {'entity': 'sensor.ups_load', 'trend': '7d'}, {'entity': 'sensor.closet_power', 'trend': True},
                {'entity': 'sensor.ups_runtime'}]}]})
            c.messages()
        self.assertEqual(asked, [('sensor.ups_load', 168.0, 48), ('sensor.closet_power', 24.0, 48)])

    def test_render_sends_only_changes_and_invalidate_resends(self):
        c = card({'sections': [{'type': 'stats', 'entities': [{'entity': 'sensor.ups_load'}]}]})
        c.render()
        first = list(self.sent)
        self.assertEqual([m.split('~')[0] for m in first], ['entityUpd', 'sectionUpd'])
        self.sent.clear()
        c._last_send = 0
        c.render()
        self.assertEqual(self.sent, [])
        STATES['sensor.ups_load']['state'] = '30'
        try:
            c._last_send = 0
            c.render()
            self.assertEqual([m.split('~')[0] for m in self.sent], ['sectionUpd'])
        finally:
            STATES['sensor.ups_load']['state'] = '27'
        self.sent.clear()
        c.invalidate()
        c.render()
        self.assertEqual(len(self.sent), 2)

    def test_tilde_in_text_cannot_split_fields(self):
        c = card({'title': 'a~b', 'sections': [{'type': 'stats', 'entities': [{'entity': 'sensor.ups_load', 'name': 'x~y'}]}]})
        self.assertEqual(self.fields(c.messages()[0][1])[1], 'a-b')
        self.assertIn('~x-y~', dict(c.messages())['section0'])


class HistoryTests(unittest.TestCase):
    def test_bucket_is_time_weighted_and_holds_values(self):
        samples = [(0, 10.0), (50, 20.0), (150, None), (175, 40.0)]
        self.assertEqual(ha_history.bucket(samples, 0, 200, 4), [10.0, 20.0, 20.0, 40.0])

    def test_bucket_before_first_sample_is_unknown(self):
        self.assertEqual(ha_history.bucket([(100, 5.0)], 0, 200, 2), [None, 5.0])

    def test_samples_from_recorder_formats(self):
        stats = {'sensor.x': [{'start': 1_700_000_000_000, 'mean': 1.5}, {'start': 1_700_000_300_000, 'mean': None}]}
        self.assertEqual(ha_history.samples_from_statistics(stats, 'sensor.x'), [(1_700_000_000.0, 1.5), (1_700_000_300.0, None)])
        hist = {'sensor.x': [{'s': '3.25', 'lu': 1_700_000_000.5}, {'s': 'unavailable', 'lu': 1_700_000_100}]}
        self.assertEqual(ha_history.samples_from_history(hist, 'sensor.x'), [(1_700_000_000.5, 3.25), (1_700_000_100.0, None)])

    def test_window_and_age_text(self):
        self.assertEqual(data_cards.window_hours('7d'), 168)
        self.assertEqual(data_cards.window_hours('bad'), 24)
        self.assertEqual(data_cards.relative_age(90000), '1 d')
        self.assertEqual(data_cards.format_number(0.40612), '0.41')
        self.assertEqual(data_cards.format_number(11.26), '11.3')


class ConfigTests(unittest.TestCase):
    def config(self, card, model='custom'):
        return {'nspanels': {'wall': {'panelRecvTopic': 'tele/wall/RESULT', 'panelSendTopic': 'cmnd/wall/CustomSend',
                                      'model': model, 'locale': 'en_US', 'timeFormat': '%H:%M', 'dateFormat': '%d.%m',
                                      'screensaver': {}, 'cards': [card]}}}

    def test_valid_data_card(self):
        card = {'type': 'cardData', 'layout': 'grid', 'sections': [
            {'type': 'trend', 'entity': 'sensor.x'}, {'type': 'alerts', 'rules': [{'entity': 'binary_sensor.y'}]}]}
        config_manager.validate(self.config(card))

    def test_data_card_needs_model_custom(self):
        card = {'type': 'cardData', 'sections': [{'type': 'trend', 'entity': 'sensor.x'}]}
        for model in ('eu', 'us-p', 'us-l'):
            with self.subTest(model=model), self.assertRaisesRegex(config_manager.ConfigError, 'model custom'):
                config_manager.validate(self.config(card, model))

    def test_invalid_data_cards(self):
        for card in ({'type': 'cardData'}, {'type': 'cardData', 'layout': 'diagonal', 'sections': [{'type': 'stats'}]},
                     {'type': 'cardData', 'sections': [{'type': 'pie'}]},
                     {'type': 'cardData', 'sections': [{'type': 'trend'}]},
                     {'type': 'cardData', 'sections': [{'type': 'stats', 'entities': [{'name': 'x'}]}]}):
            with self.subTest(card=card), self.assertRaises(config_manager.ConfigError):
                config_manager.validate(self.config(card))


if __name__ == '__main__':
    unittest.main()
