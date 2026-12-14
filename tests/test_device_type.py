"""Device types: Nextion NSPanels keep their flows; model custom panels (own firmware) get theirs."""
from pathlib import Path
from queue import Queue
import sys
import types
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'nspanel-lovelace-ui/rootfs/usr/bin/mqtt-manager'))
import config_manager
import device
from firmware import FirmwareUpdater, firmware_settings
from test_appdaemon_compat import ha_cards, load_panel

ANNOUNCE = 'event,startup,55,eu,device=nightstand-screen,fw=v1.4-3-gabc1234,screen=800x480,caps=cardData+touch+lux'
TOPIC = 'cmnd/panel/CustomSend'


class AnnouncementTests(unittest.TestCase):
    def test_nspanel_startup_announces_nothing(self):
        self.assertIsNone(device.parse_startup('event,startup,55,eu'.split(',')))
        self.assertIsNone(device.parse_startup('event,startup,54,us-p'.split(',')))

    def test_custom_firmware_announcement(self):
        info = device.parse_startup(ANNOUNCE.split(','))
        self.assertEqual(info.id, 'nightstand-screen')
        self.assertEqual(info.firmware, 'v1.4-3-gabc1234')
        self.assertEqual(info.screen, '800x480')
        self.assertEqual(info.caps, {'cardData', 'touch', 'lux'})
        self.assertTrue(info.supports('cardData'))
        self.assertFalse(info.supports('voice'))
        self.assertEqual(info.describe(), 'nightstand-screen v1.4-3-gabc1234 800x480 (cardData, lux, touch)')

    def test_board_is_announced_and_remembered_per_panel(self):
        self.assertEqual(device.parse_startup(ANNOUNCE.split(',')).board, '')
        info = device.parse_startup((ANNOUNCE + ',board=crowpanel-7').split(','))
        self.assertEqual(info.board, 'crowpanel-7')
        self.assertEqual(info.as_dict(), {'device': 'nightstand-screen', 'firmware': 'v1.4-3-gabc1234', 'screen': '800x480',
                                          'board': 'crowpanel-7', 'caps': ['cardData', 'lux', 'touch']})
        try:
            device.remember('lab', info)
            self.assertIs(device.announced('lab'), info)
            self.assertIsNone(device.announced('other'))
            device.remember('lab', None)
            self.assertIsNone(device.announced('lab'))
        finally:
            device.remember('lab', None)

    def test_unknown_and_malformed_fields_are_ignored(self):
        info = device.parse_startup('event,startup,55,eu,junk,=x,colour=blue,device=x'.split(','))
        self.assertEqual((info.id, info.firmware, info.screen, info.caps), ('x', '', '', frozenset()))
        self.assertIsNone(device.parse_startup('event,startup,55,eu,device='.split(',')))
        self.assertEqual(info.describe(), 'x')


class FirmwareUpdateTests(unittest.TestCase):
    def test_custom_model_never_updates(self):
        queue = Queue()
        settings = {'model': 'custom', 'panelSendTopic': TOPIC, 'updateMode': 'auto', 'displayURL-EU': 'not a url'}
        self.assertEqual(firmware_settings(settings)[:2], ('custom', 'manual'))
        updater = FirmwareUpdater(settings, queue)
        self.assertFalse(updater.startup('event,startup,20,eu'.split(',')))
        self.assertFalse(updater.active)
        self.assertTrue(queue.empty())

    def test_announced_device_on_an_nspanel_model_is_not_updated(self):
        queue = Queue()
        updater = FirmwareUpdater({'model': 'eu', 'panelSendTopic': TOPIC, 'updateMode': 'auto-notify'}, queue)
        fields = 'event,startup,54,eu,device=nightstand-screen'.split(',')
        self.assertFalse(updater.startup(fields, device.parse_startup(fields)))
        self.assertTrue(queue.empty())

    def test_real_nspanel_still_prompts(self):
        queue = Queue()
        updater = FirmwareUpdater({'model': 'eu', 'panelSendTopic': TOPIC}, queue)
        fields = 'event,startup,54,eu'.split(',')
        self.assertTrue(updater.startup(fields, device.parse_startup(fields)))
        self.assertEqual(queue.get(), (TOPIC, 'pageType~popupNotify'))


class ConfigTests(unittest.TestCase):
    def config(self, **panel):
        base = {'panelRecvTopic': 'tele/p/RESULT', 'panelSendTopic': TOPIC, 'locale': 'en_US',
                'timeFormat': '%H:%M', 'dateFormat': 'full', 'screensaver': {},
                'cards': [{'type': 'cardGrid', 'entities': []}]}
        base.update(panel)
        return {'nspanels': {'p': base}}

    def test_models(self):
        for model in ('eu', 'us-p', 'us-l', 'custom'):
            with self.subTest(model=model):
                config_manager.validate(self.config(model=model))
        with self.assertRaisesRegex(config_manager.ConfigError, 'custom'):
            config_manager.validate(self.config(model='nightstand'))

    def test_custom_ignores_tft_settings(self):
        config_manager.validate(self.config(model='custom', updateMode='sometimes', displayFirmwareVersion='x'))

    def test_custom_has_no_tasmota_buttons(self):
        with self.assertRaisesRegex(config_manager.ConfigError, 'Tasmota'):
            config_manager.validate(self.config(model='custom', buttons={'left': {'mode': 'relay'}}))
        config_manager.validate(self.config(model='eu', buttons={'left': {'mode': 'relay'}}))

    def test_card_data_only_on_custom(self):
        card = {'type': 'cardData', 'sections': [{'type': 'status', 'entities': []}]}
        config_manager.validate(self.config(model='custom', cards=[card]))
        for field in ('cards', 'hiddenCards'):
            with self.subTest(field=field), self.assertRaisesRegex(config_manager.ConfigError, 'model custom'):
                config_manager.validate(self.config(**{field: [card], 'cards': [card] if field == 'cards' else
                                                       [{'type': 'cardGrid', 'entities': []}]}))


class PanelTests(unittest.TestCase):
    def make(self, model, **settings):
        module, panel = load_panel()
        panel.settings = {'model': model, 'locale': 'en_US', 'screensaver': {}, **settings}
        panel.buttons = None
        panel.cards, panel.hidden_cards = {}, {}
        panel.updater.startup.return_value = False
        panel.current_card = None
        panel.get_default_card = Mock()
        panel.screensaver = Mock(config={})
        panel.update_time = panel.update_date = panel.dimmode = Mock()
        panel.render_current_page = Mock()
        return module, panel

    def sent(self, panel):
        return [call.args[0] for call in panel.msg_out_queue.put.call_args_list]

    def test_startup_keeps_the_announcement_and_passes_it_to_the_updater(self):
        _, panel = self.make('eu')
        with self.assertLogs(level='INFO') as logs:
            panel.customrecv_event_callback(ANNOUNCE)
        self.assertEqual(panel.device.id, 'nightstand-screen')
        self.assertIs(panel.updater.startup.call_args.args[1], panel.device)
        self.assertIn("Panel 'test': nightstand-screen", '\n'.join(logs.output))

    def test_real_nspanel_startup(self):
        _, panel = self.make('eu')
        panel.customrecv_event_callback('event,startup,55,eu')
        self.assertIsNone(panel.device)
        self.assertIsNone(panel.updater.startup.call_args.args[1])

    def test_custom_without_announcement_warns(self):
        _, panel = self.make('custom')
        with self.assertLogs(level='WARNING') as logs:
            panel.customrecv_event_callback('event,startup,55,eu')
        self.assertIn('did not announce', logs.output[0])

    def test_custom_with_card_data_but_no_capability_warns(self):
        _, panel = self.make('custom')
        panel.cards = {'d': types.SimpleNamespace(type='cardData')}
        with self.assertLogs(level='WARNING') as logs:
            panel.customrecv_event_callback('event,startup,55,eu,device=old-screen,caps=touch')
        self.assertIn('does not announce cardData', '\n'.join(logs.output))

    def test_tasmota_buttons_only_on_a_tasmota_nspanel(self):
        rules = {'left': {'mode': 'relay'}}
        import buttons
        for model, startup, expected in (('eu', 'event,startup,55,eu', True), ('eu', ANNOUNCE, False),
                                         ('custom', ANNOUNCE, False)):
            with self.subTest(model=model, startup=startup):
                _, panel = self.make(model, buttons=rules)
                panel.buttons = buttons.normalize({'buttons': rules})
                panel.customrecv_event_callback(startup)
                topics = [message[0] for message in self.sent(panel)]
                self.assertEqual('cmnd/test/SetOption73' in topics, expected)


class CardFactoryTests(unittest.TestCase):
    def test_card_data_skipped_on_an_nspanel(self):
        panel = types.SimpleNamespace(name='p', settings={'model': 'eu'})
        with self.assertLogs(level='ERROR'):
            self.assertEqual(ha_cards.card_factory('en_US', {'type': 'cardData', 'sections': []}, panel),
                             ('NotImplemented', None))


if __name__ == '__main__':
    unittest.main()
