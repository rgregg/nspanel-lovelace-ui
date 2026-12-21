"""Homespeak's rings and alerts as the notification pop-up (homespeak.py, Homespeak issue #97)."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'nspanel-lovelace-ui/rootfs/usr/bin/mqtt-manager'))
import config_manager
import homespeak
from test_appdaemon_compat import load_panel

KITCHEN = homespeak.Target('kitchen', {'names': ['kitchen-panel'], 'area': 'Kitchen'})


def alert(eid, severity='urgent', to=(), title='High Wind Warning', text='Gusts to 60 mph', source='via HA'):
    return {'id': eid, 'severity': severity, 'to': list(to), 'title': title, 'text': text, 'source': source}


def timer(tid, ringing=True, kind='timer', name='pasta timer', room='kitchen', clock=''):
    return {'id': tid, 'kind': kind, 'name': name, 'ringing': ringing, 'room': room, 'clock': clock}


class SettingsTests(unittest.TestCase):
    def test_server_needs_url_and_token(self):
        self.assertIsNone(homespeak.server_settings({}))
        self.assertIsNone(homespeak.server_settings({'homespeak': {'url': 'https://h:8780'}}))
        self.assertIsNone(homespeak.server_settings({'homespeak': {'url': 'h:8780', 'token': 'x'}}))
        s = homespeak.server_settings({'homespeak': {'url': 'https://h:8780/', 'token': 'tok'}})
        self.assertEqual(s, {'url': 'https://h:8780', 'token': 'tok', 'ca_file': ''})

    def test_a_panel_opts_in(self):
        self.assertIsNone(homespeak.panel_target('p', {}))
        self.assertIsNotNone(homespeak.panel_target('p', {'homespeak': None}))

    def test_alert_targets(self):
        self.assertTrue(KITCHEN.wants(alert('a')))                        # no `to`: every screen
        self.assertTrue(KITCHEN.wants(alert('a', to=['Kitchen-Panel'])))
        self.assertTrue(KITCHEN.wants(alert('a', to=['kitchen'])))        # the panel's own name, or its area
        self.assertFalse(KITCHEN.wants(alert('a', to=['bedroom'])))

    def test_config_check(self):
        base = {'nspanels': {}}
        config_manager.validate(base)
        with self.assertRaises(config_manager.ConfigError):
            config_manager.validate({**base, 'homespeak': {'url': 'https://h'}})
        config_manager.validate({**base, 'homespeak': {'url': 'https://h', 'token_file': '/config/t'}})

    def test_a_bad_ca_file_turns_homespeak_off_not_the_addon(self):
        settings = {'homespeak': {'url': 'https://h', 'token': 't', 'ca_file': '/nonexistent/homespeak.crt'}}
        with patch.object(homespeak, '_poller', None):
            self.assertIsNone(homespeak.start(settings))

    def test_redirects_are_refused(self):
        handler = homespeak._NoRedirect()
        req = homespeak.urllib.request.Request('https://h/api/timers')
        with self.assertRaises(homespeak.urllib.error.HTTPError):
            handler.redirect_request(req, None, 302, 'Found', {}, 'http://elsewhere/')

    def test_untrusted_text_never_breaks_the_message(self):
        self.assertEqual(homespeak.clean('a~b\nc'), 'a b c')
        item = homespeak._alert_item(alert('a', title='x~y'))
        self.assertEqual(item.message().count('~'), 10)
        self.assertEqual(homespeak.clean('a\x7fb\x85c'), 'a b c')


class ChooseTests(unittest.TestCase):
    def view(self):
        return homespeak.PanelView(KITCHEN)

    def test_order_urgent_then_ring_then_normal_for_a_minute(self):
        v = self.view()
        state = {'timers': [timer('t1')], 'events': [alert('n', 'normal'), alert('u'), alert('i', 'info')]}
        self.assertEqual(v.choose(state, 0).ident, 'hs:alert:u')
        state['events'] = [alert('n', 'normal'), alert('i', 'info')]
        self.assertEqual(v.choose(state, 1).ident, 'hs:timer:t1')
        state['timers'] = []
        item = v.choose(state, 2)
        self.assertEqual((item.ident, item.b1, item.b2, item.color), ('hs:alert:n', 'Close', 'Got it', homespeak.AMBER))
        self.assertIsNone(v.choose(state, 61))                          # a normal alert's minute is over
        self.assertIsNone(v.choose({'timers': [], 'events': [alert('i', 'info')]}, 62))

    def test_the_doorbell_is_above_a_ring_but_not_an_urgent_alert(self):
        v = self.view()
        self.assertIsNone(v.choose({'timers': [timer('t1')], 'events': []}, 0, doorbell_up=True))
        self.assertEqual(v.choose({'timers': [], 'events': [alert('u')]}, 0, doorbell_up=True).ident, 'hs:alert:u')

    def test_rings_anywhere_in_the_house(self):
        v = self.view()
        item = v.choose({'timers': [timer('t0', ringing=False), timer('t1', room='bedroom')], 'events': []}, 0)
        self.assertEqual((item.heading, item.text, item.b1, item.b2), ('Pasta timer', '0:00  Ringing in Bedroom',
                                                                      '+1 min', 'Stop'))
        alarm = v.choose({'timers': [timer('a1', kind='alarm', name='6:30 AM alarm', clock='6:30 AM')], 'events': []}, 0)
        self.assertEqual((alarm.ident, alarm.heading, alarm.b1, alarm.b2), ('hs:alarm:a1', '6:30 AM alarm', 'Snooze', 'Stop'))

    def test_closed_urgent_comes_back_after_a_minute_closed_normal_never(self):
        v = self.view()
        v.close('hs:alert:u', 0)
        self.assertIsNone(v.choose({'timers': [], 'events': [alert('u')]}, 30))
        self.assertEqual(v.choose({'timers': [], 'events': [alert('u')]}, 61).ident, 'hs:alert:u')
        v.choose({'timers': [], 'events': [alert('n', 'normal')]}, 0)
        v.close('hs:alert:n', 1)
        self.assertIsNone(v.choose({'timers': [], 'events': [alert('n', 'normal')]}, 2))

    def test_buttons(self):
        self.assertEqual(homespeak.action('hs:timer:t1', 'yes'), ('POST', '/api/timers/stop', {'ids': ['t1']}))
        self.assertEqual(homespeak.action('hs:timer:t1', 'no'), ('POST', '/api/timers/extend', {'id': 't1', 's': 60}))
        self.assertEqual(homespeak.action('hs:alarm:a1', 'no'), ('POST', '/api/timers/snooze', {'id': 'a1'}))
        self.assertEqual(homespeak.action('hs:alert:x/y', 'yes'), ('POST', '/api/events/x%2Fy/ack', {}))
        self.assertIsNone(homespeak.action('hs:alert:n', 'no'))         # Close: this panel only
        self.assertIsNone(homespeak.action('other', 'yes'))


class RobustnessTests(unittest.TestCase):
    def test_a_failed_poll_does_not_pop_normal_alerts_up_again(self):
        v = homespeak.PanelView(KITCHEN)
        live = {'timers': [], 'events': [alert('n', 'normal')]}
        self.assertEqual(v.choose(live, 0).id, 'n')
        self.assertIsNone(v.choose({'timers': [], 'events': [], 'stale': True}, 30))   # Homespeak didn't answer
        self.assertIsNone(v.choose(live, 90))                         # back: its minute is still over

    def test_odd_ids_are_skipped(self):
        v = homespeak.PanelView(KITCHEN)
        for bad in ('a~b', 'a,b', 'x' * 22, 7, None):
            self.assertIsNone(v.choose({'timers': [timer(bad)], 'events': [alert(bad)]}, 0), bad)
        self.assertIsNone(v.choose({'timers': ['junk'], 'events': ['junk']}, 0))

    def test_the_poller_survives_anything(self):
        client = Mock()
        client.call.side_effect = [AttributeError('odd answer'), SystemExit]
        got = []
        homespeak.register('test-panel', got.append)
        try:
            poller = homespeak.Poller(client)
            with patch.object(homespeak, 'POLL_S', 0), self.assertRaises(SystemExit):
                poller.run()
        finally:
            homespeak._posts.pop('test-panel', None)
        self.assertEqual(got, [('HOMESPEAK:', {'timers': [], 'events': [], 'stale': True})])


class PanelTests(unittest.TestCase):
    def panel(self):
        module, panel = load_panel()
        panel.homespeak = homespeak.PanelView(KITCHEN)
        panel.current_card = Mock()
        panel.render_current_page = Mock()
        return module, panel

    def test_shows_once_then_goes_back(self):
        module, panel = self.panel()
        state = {'timers': [timer('t1')], 'events': []}
        with patch.object(module.libs.panel_cmd, 'custom_send') as send, \
             patch.object(module.libs.panel_cmd, 'page_type') as page:
            panel.homespeak_event(state)
            panel.homespeak_event(state)                                 # the same: not sent again
            self.assertEqual(page.call_count, 1)
            self.assertEqual(page.call_args[0][2], 'popupNotify')
            self.assertIn('entityUpdateDetail~hs:timer:t1~Pasta timer', send.call_args[0][2])
            panel.homespeak_event({'timers': [], 'events': []})          # stopped elsewhere
            panel.render_current_page.assert_called_once_with(switchPages=True)

    def test_stop_calls_homespeak_and_goes_back(self):
        module, panel = self.panel()
        with patch.object(module.libs.panel_cmd, 'custom_send'), patch.object(module.libs.panel_cmd, 'page_type'), \
             patch.object(homespeak, 'send') as send:
            panel.homespeak_event({'timers': [timer('t1')], 'events': []})
            panel.homespeak_button('hs:timer:t1', 'notifyAction', 'yes')
        send.assert_called_once_with(('POST', '/api/timers/stop', {'ids': ['t1']}))
        self.assertIsNone(panel.homespeak.shown)
        panel.render_current_page.assert_called_with(switchPages=True)

    def test_the_x_closes_the_pop_up_not_the_page(self):
        module, panel = self.panel()
        panel.privious_cards = [Mock()]
        with patch.object(module.libs.panel_cmd, 'custom_send'), patch.object(module.libs.panel_cmd, 'page_type'), \
             patch.object(homespeak, 'send') as send:
            panel.homespeak_event({'timers': [], 'events': [alert('u')]})
            panel.customrecv_event_callback('event,buttonPress2,popupNotify,bExit')
        send.assert_not_called()
        self.assertIsNone(panel.homespeak.shown)
        self.assertIn('hs:alert:u', panel.homespeak.closed)
        self.assertEqual(len(panel.privious_cards), 1)                 # the page history is untouched

    def test_nothing_during_a_firmware_update(self):
        module, panel = self.panel()
        panel.updater.active = True
        with patch.object(module.libs.panel_cmd, 'page_type') as page:
            panel.homespeak_event({'timers': [timer('t1')], 'events': []})
        page.assert_not_called()


if __name__ == '__main__':
    unittest.main()
