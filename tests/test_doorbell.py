"""cardDoorbell: ring detection, the camera stream's framing and pacing, and the panel's page switching."""
from datetime import datetime, timedelta, timezone
import io
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'nspanel-lovelace-ui/rootfs/usr/bin/mqtt-manager'))
import config_manager
import device
from test_appdaemon_compat import ha_cards, load_panel

doorbell = ha_cards.doorbell  # the stubbed imports are gone from sys.modules again

try:
    from PIL import Image
except ImportError:  # CI installs Pillow; the add-on image does too (requirements.txt)
    Image = None

NOW = datetime(2026, 12, 14, 20, 0, 0, tzinfo=timezone.utc)
CARD = {'type': 'cardDoorbell', 'title': 'Front door', 'doorbell': 'binary_sensor.front_door_visitor',
        'camera': 'camera.front_door'}


def jpeg(width, height, noise=False):
    image = Image.new('RGB', (width, height), (120, 40, 36))
    if noise:
        image = Image.effect_noise((width, height), 90).convert('RGB')
    out = io.BytesIO()
    image.save(out, 'JPEG', quality=95)
    return out.getvalue()


class RingTests(unittest.TestCase):
    def test_binary_sensor_rings_on_off_to_on(self):
        ring = doorbell.RingDetector('binary_sensor.front_door_visitor', 'off')
        self.assertTrue(ring.update('on'))
        self.assertFalse(ring.update('on'))
        self.assertFalse(ring.update('off'))
        self.assertTrue(ring.update('on'))

    def test_binary_sensor_unavailable_and_first_sight_do_not_ring(self):
        ring = doorbell.RingDetector('binary_sensor.front_door_visitor', None)
        self.assertFalse(ring.update('on'))  # first state seen: primes only
        self.assertFalse(ring.update('unavailable'))
        self.assertFalse(ring.update('on'))  # unavailable -> on (a restart while pressed) is not a ring

    def test_event_entity_rings_on_a_new_recent_time(self):
        old = (NOW - timedelta(hours=3)).isoformat()
        ring = doorbell.RingDetector('event.front_door_ring', old)
        self.assertTrue(ring.update((NOW - timedelta(seconds=1)).isoformat(), now=NOW))
        self.assertFalse(ring.update((NOW - timedelta(seconds=1)).isoformat(), now=NOW))  # same press again
        self.assertFalse(ring.update('unavailable', now=NOW))
        self.assertFalse(ring.update(old, now=NOW))  # restored after a restart: an old press is not a ring
        self.assertTrue(ring.update('2026-12-14T19:59:58.123+00:00', now=NOW))
        self.assertFalse(ring.update('not a time', now=NOW))

    def test_card_watches_its_doorbell_only(self):
        cache = {'binary_sensor.front_door_visitor': {'state': 'off'}}
        with patch.dict(doorbell.libs.home_assistant.home_assistant_entity_state_cache, cache, clear=True):
            card = doorbell.DoorbellCard('en_US', CARD, Mock())
            self.assertFalse(card.rang('camera.front_door'))
            cache['binary_sensor.front_door_visitor'] = {'state': 'on'}
            doorbell.libs.home_assistant.home_assistant_entity_state_cache.update(cache)
            self.assertTrue(card.rang('binary_sensor.front_door_visitor'))


class CardTests(unittest.TestCase):
    def test_render_sends_caption_no_navigation_and_timeout(self):
        panel = Mock(sendTopic='cmnd/voice_dev/CustomSend')
        card = doorbell.DoorbellCard('en_US', {**CARD, 'timeout': 45}, panel)
        with patch.object(doorbell.libs.panel_cmd, 'custom_send') as send:
            card.render()
        send.assert_called_once_with(panel.msg_out_queue, 'cmnd/voice_dev/CustomSend',
                                     'entityUpd~Front door~delete~~~~~~delete~~~~~~45')
        self.assertEqual(card.get_entities(), [])

    def test_caption_falls_back_to_the_camera_name(self):
        cache = {'camera.front_door': {'state': 'idle', 'attributes': {'friendly_name': 'Front Door'}}}
        with patch.dict(doorbell.libs.home_assistant.home_assistant_entity_state_cache, cache, clear=True):
            card = doorbell.DoorbellCard('en_US', {**CARD, 'title': ''}, Mock())
            self.assertEqual(card.caption(), 'Front Door')

    def test_timeout(self):
        self.assertEqual(doorbell.timeout_of({}), 30)
        self.assertEqual(doorbell.timeout_of({'timeout': '12'}), 12)
        self.assertEqual(doorbell.timeout_of({'timeout': 'x'}), 30)
        self.assertEqual(doorbell.timeout_of({'timeout': 9000}), 600)

    def test_topics_and_screen_size(self):
        self.assertEqual(doorbell.image_topic('cmnd/voice_dev/CustomSend'), 'cmnd/voice_dev/Image')
        self.assertEqual(doorbell.image_topic('panel/send'), 'panel/send/Image')
        self.assertEqual(doorbell.screen_size(Mock(screen='1024x600')), (1024, 600))
        self.assertEqual(doorbell.screen_size(None), (800, 480))
        self.assertEqual(doorbell.screen_size(Mock(screen='garbage')), (800, 480))

    def test_any_model_may_have_a_doorbell_card(self):
        # nightstand_dev stays on model eu with nightstand-screen firmware; the device's cap decides at runtime.
        self.assertTrue(device.card_supported({'model': 'eu'}, 'cardDoorbell'))
        self.assertTrue(device.card_supported({'model': 'custom'}, 'cardDoorbell'))
        self.assertFalse(device.card_supported({'model': 'eu'}, 'cardData'))

    def test_popup_modes(self):
        self.assertEqual(doorbell.popup_of({}), ('always', None, None))
        self.assertEqual(doorbell.popup_of({'popup': 'never'}), ('never', None, None))
        self.assertEqual(doorbell.popup_of({'popup': 'quietHours', 'quietStart': '22:00', 'quietEnd': '07:00'}),
                         ('quietHours', 22 * 60, 7 * 60))
        for bad in ({'popup': 'sometimes'}, {'popup': 'quietHours'}, {'popup': 'quietHours', 'quietStart': '25:00', 'quietEnd': '07:00'},
                    {'popup': 'quietHours', 'quietStart': '07:00', 'quietEnd': '07:00'}):
            self.assertEqual(doorbell.popup_of(bad)[0], 'always', bad)

    def test_quiet_hours_wrap_past_midnight(self):
        night = 22 * 60, 7 * 60
        for hhmm, quiet in (('21:59', False), ('22:00', True), ('23:30', True), ('00:00', True), ('06:59', True),
                            ('07:00', False), ('12:00', False)):
            self.assertEqual(doorbell.in_quiet_hours(doorbell.parse_hhmm(hhmm), *night), quiet, hhmm)
        self.assertTrue(doorbell.in_quiet_hours(13 * 60, 12 * 60, 14 * 60))
        self.assertFalse(doorbell.in_quiet_hours(14 * 60, 12 * 60, 14 * 60))


class ConfigTests(unittest.TestCase):
    def config(self, card, cards=None):
        panel = {'panelRecvTopic': 'tele/p/RESULT', 'panelSendTopic': 'cmnd/p/CustomSend', 'model': 'custom',
                 'locale': 'en_US', 'timeFormat': '%H:%M', 'dateFormat': 'full',
                 'screensaver': {'entities': []}, 'cards': cards if cards is not None else [{'type': 'cardGrid', 'entities': []}],
                 'hiddenCards': [card]}
        return {'nspanels': {'p': panel}}

    def test_valid_doorbell(self):
        config_manager.validate(self.config(CARD))
        config_manager.validate(self.config({**CARD, 'doorbell': 'event.front_door_ring', 'timeout': 0}))

    def test_popup_config(self):
        config_manager.validate(self.config({**CARD, 'popup': 'never'}))
        config_manager.validate(self.config({**CARD, 'popup': 'quietHours', 'quietStart': '22:00', 'quietEnd': '7:00'}))
        eu = self.config(CARD)
        eu['nspanels']['p']['model'] = 'eu'
        config_manager.validate(eu)
        for bad in ({**CARD, 'popup': 'quiet'}, {**CARD, 'popup': 'quietHours'},
                    {**CARD, 'popup': 'quietHours', 'quietStart': '22:00', 'quietEnd': '22:00'},
                    {**CARD, 'popup': 'quietHours', 'quietStart': '10pm', 'quietEnd': '07:00'}):
            with self.assertRaises(config_manager.ConfigError, msg=bad):
                config_manager.validate(self.config(bad))

    def test_invalid_doorbells(self):
        for bad in ({**CARD, 'doorbell': None}, {**CARD, 'doorbell': 'light.porch'}, {**CARD, 'camera': 'sensor.x'},
                    {**CARD, 'timeout': -1}, {**CARD, 'timeout': 'soon'}, {**CARD, 'timeout': True}):
            with self.assertRaises(config_manager.ConfigError, msg=bad):
                config_manager.validate(self.config(bad))

    def test_a_doorbell_alone_is_not_a_page(self):
        with self.assertRaises(config_manager.ConfigError):
            config_manager.validate(self.config(CARD, cards=[CARD]))


@unittest.skipIf(Image is None, 'needs Pillow')
class FrameTests(unittest.TestCase):
    def test_fit_scales_down_to_the_screen_keeping_the_shape(self):
        data, quality = doorbell.fit_jpeg(jpeg(1920, 1080), (800, 480))
        image = Image.open(io.BytesIO(data))
        self.assertEqual(image.size, (800, 450))
        self.assertNotIn('progressive', image.info)
        self.assertLessEqual(len(data), doorbell.MAX_FRAME_BYTES)
        self.assertEqual(quality, doorbell.QUALITIES[0])

    def test_small_frames_are_not_enlarged(self):
        data, _ = doorbell.fit_jpeg(jpeg(640, 360), (1024, 600))
        self.assertEqual(Image.open(io.BytesIO(data)).size, (640, 360))

    def test_a_budget_lowers_the_quality(self):
        best, q_best = doorbell.fit_jpeg(jpeg(1920, 1080), (800, 480))
        small, q_small = doorbell.fit_jpeg(jpeg(1920, 1080), (800, 480), budget=len(best) * 3 // 4)
        self.assertIsNotNone(small)
        self.assertLess(q_small, q_best)
        self.assertLess(len(small), len(best))

    def test_busy_frames_drop_quality_to_fit(self):
        data, quality = doorbell.fit_jpeg(jpeg(1024, 600, noise=True), (1024, 600))
        self.assertTrue(data is None or len(data) <= doorbell.MAX_FRAME_BYTES)
        self.assertLess(quality, doorbell.QUALITIES[0])


class StreamTests(unittest.TestCase):
    def test_one_frame_in_flight_then_stop(self):
        sent = []
        queue = Mock()
        queue.put.side_effect = sent.append
        frames = iter(range(1000))
        with patch.object(doorbell, 'MjpegReader', side_effect=OSError('no stream')), \
             patch.object(doorbell, 'fetch_snapshot', side_effect=lambda camera, size: b'jpeg%d' % next(frames)), \
             patch.object(doorbell, 'fit_jpeg', side_effect=lambda frame, size, quality, budget=None: (frame, quality)), \
             patch.object(doorbell, 'ACK_TIMEOUT', 0.3):
            stream = doorbell.CameraStream('p', 'camera.front_door', (800, 480), 'cmnd/p/Image', queue,
                                           time.monotonic() + 30)
            deadline = time.monotonic() + 2
            while not sent and time.monotonic() < deadline:
                time.sleep(0.01)
            time.sleep(0.15)
            self.assertEqual(len(sent), 1, 'waits for the ack')
            self.assertEqual(sent[0], ('cmnd/p/Image', b'1\njpeg0'))
            stream.ack(1)
            deadline = time.monotonic() + 2
            while len(sent) < 2 and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(sent[1][1].split(b'\n')[0], b'2')
            stream.stop()
            stream._thread.join(2)
            self.assertFalse(stream._thread.is_alive())

    def test_missed_acks_shrink_the_frames(self):
        budgets = []
        queue = Mock()
        def fit(frame, size, quality, budget=None):
            budgets.append(budget)
            return frame, quality
        with patch.object(doorbell, 'MjpegReader', side_effect=OSError('no stream')), \
             patch.object(doorbell, 'fetch_snapshot', return_value=b'jpeg'), \
             patch.object(doorbell, 'fit_jpeg', side_effect=fit), \
             patch.object(doorbell, 'ACK_TIMEOUT', 0.05):
            stream = doorbell.CameraStream('p', 'camera.front_door', (800, 480), 't', queue, time.monotonic() + 30)
            deadline = time.monotonic() + 3
            while len(budgets) < 6 and time.monotonic() < deadline:
                time.sleep(0.01)
            stream.stop()
            stream._thread.join(2)
        self.assertEqual(budgets[0], doorbell.FRAME_TARGET_BYTES)
        self.assertLess(budgets[1], budgets[0])  # nothing acked: smaller
        self.assertEqual(min(budgets), doorbell.FRAME_MIN_BYTES)  # never below the floor

    def test_deadline_closes_the_page(self):
        closed = threading.Event()
        with patch.object(doorbell, 'MjpegReader', side_effect=OSError('no stream')), \
             patch.object(doorbell, 'fetch_snapshot', return_value=b'x'), \
             patch.object(doorbell, 'fit_jpeg', return_value=(b'x', 70)):
            stream = doorbell.CameraStream('p', 'camera.front_door', (800, 480), 't', Mock(), time.monotonic() + 0.2,
                                           on_deadline=closed.set)
            self.assertTrue(closed.wait(3))
            stream._thread.join(2)


class PanelTests(unittest.TestCase):
    def panel(self, caps='cardData+touch+doorbell', card_config=CARD, tz_name='America/Los_Angeles'):
        module, panel = load_panel()
        db = module.doorbell  # panel.py's own import
        panel.settings = {'model': 'custom', 'locale': 'en_US', 'screensaver': {}, 'timeZone': tz_name}
        panel.cards, panel.hidden_cards, panel.navigate_keys = {}, {}, {}
        panel.doorbells, panel._doorbell_stream, panel._doorbell_warned = [], None, False
        panel.privious_cards = []
        panel.screensaver = Mock(config={})
        panel.device = device.parse_startup(f'event,startup,55,eu,device=nightstand-screen,screen=800x480,caps={caps}'.split(','))
        with patch.dict(db.libs.home_assistant.home_assistant_entity_state_cache,
                        {'binary_sensor.front_door_visitor': {'state': 'off'}}, clear=True):
            card = db.DoorbellCard('en_US', card_config, panel)
        panel._keep_doorbell(card.iid, card)
        panel.render_current_page = Mock()
        panel.post = Mock()
        return module, panel, card

    def test_doorbell_is_kept_out_of_the_carousel(self):
        module, panel, card = self.panel()
        self.assertEqual(panel.cards, {})
        self.assertIs(panel.hidden_cards[card.iid], card)
        self.assertTrue(card.hidden)

    def test_ring_shows_the_page_and_streams_then_bexit_goes_back(self):
        module, panel, card = self.panel()
        grid = Mock()
        panel.current_card = grid
        with patch.object(module.doorbell, 'CameraStream') as stream_class:
            panel.show_doorbell(card, 'rang')
        self.assertIs(panel.current_card, card)
        self.assertEqual(panel.privious_cards, [grid])
        panel.render_current_page.assert_called_with(switchPages=True)
        args = stream_class.call_args.args
        self.assertEqual(args[:5], ('test', 'camera.front_door', (800, 480), 'cmnd/test/Image', panel.msg_out_queue))
        stream = panel._doorbell_stream
        panel.customrecv_event_callback('event,frameAck,7')
        stream.ack.assert_called_once_with(7)
        panel.customrecv_event_callback('event,buttonPress2,cardDoorbell,bExit')
        stream.stop.assert_called_once()
        self.assertIs(panel.current_card, grid)
        # A late close (the add-on already went back) does not pop the history again.
        panel.privious_cards = [Mock()]
        panel.customrecv_event_callback('event,buttonPress2,cardDoorbell,bExit')
        self.assertIs(panel.current_card, grid)
        self.assertEqual(len(panel.privious_cards), 1)

    def test_second_ring_extends_the_stream(self):
        module, panel, card = self.panel()
        panel.current_card = Mock()
        with patch.object(module.doorbell, 'CameraStream') as stream_class:
            panel.show_doorbell(card, 'rang')
            stream_class.return_value.running.return_value = True
            stream_class.return_value.camera = 'camera.front_door'
            panel.show_doorbell(card, 'rang')
        self.assertEqual(stream_class.call_count, 1)
        stream_class.return_value.extend.assert_called_once()
        self.assertEqual(len(panel.privious_cards), 1)

    def ring_at(self, card_config, hhmm):
        module, panel, card = self.panel(card_config=card_config)
        before = panel.current_card = Mock()
        hour, minute = map(int, hhmm.split(':'))
        fixed = datetime(2026, 12, 14, hour, minute, tzinfo=module.tz.gettz('America/Los_Angeles'))
        fake = Mock(wraps=datetime)
        fake.now = Mock(return_value=fixed)
        with patch.object(module.doorbell, 'CameraStream') as stream_class, patch.object(module.datetime, 'datetime', fake):
            panel.show_doorbell(card, 'rang')
        return panel.current_card is not before, stream_class.called, panel

    def test_quiet_hours_leave_the_screen_alone(self):
        quiet = {**CARD, 'popup': 'quietHours', 'quietStart': '22:00', 'quietEnd': '07:00'}
        shown, streamed, panel = self.ring_at(quiet, '23:15')
        self.assertEqual((shown, streamed), (False, False))
        panel.render_current_page.assert_not_called()  # no page, no wake
        self.assertEqual(self.ring_at(quiet, '07:00')[:2], (True, True))
        self.assertEqual(self.ring_at(quiet, '21:59')[:2], (True, True))
        self.assertEqual(self.ring_at({**CARD, 'popup': 'never'}, '12:00')[:2], (False, False))
        self.assertEqual(self.ring_at(CARD, '03:00')[:2], (True, True))

    def test_screens_without_the_capability_never_get_it(self):
        module, panel, card = self.panel(caps='cardData+touch')
        before = panel.current_card = Mock()
        with patch.object(module.doorbell, 'CameraStream') as stream_class:
            panel.show_doorbell(card, 'rang')
        self.assertIs(panel.current_card, before)
        stream_class.assert_not_called()

    def test_test_ring_and_deadline(self):
        module, panel, card = self.panel()
        grid = panel.current_card = Mock()
        with patch.object(module.doorbell, 'CameraStream'):
            panel.doorbell_event('test')
            self.assertIs(panel.current_card, card)
            panel.doorbell_event('deadline')
        self.assertIs(panel.current_card, grid)

    def test_registry_posts_to_the_panel_thread(self):
        post = Mock()
        doorbell.register('voice_dev', post)
        self.assertTrue(doorbell.test_ring('voice_dev'))
        post.assert_called_once_with(('DOORBELL:', 'test'))
        self.assertFalse(doorbell.test_ring('nope'))


if __name__ == '__main__':
    unittest.main()
