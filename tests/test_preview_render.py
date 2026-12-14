from pathlib import Path
import sys
import time
import unittest

BACKEND = Path(__file__).resolve().parents[1] / 'nspanel-lovelace-ui/rootfs/usr/bin/mqtt-manager'
sys.path.insert(0, str(BACKEND))

try:
    import babel  # noqa: F401
    import dateutil  # noqa: F401
    import scheduler  # noqa: F401
    import websocket  # noqa: F401
except ImportError as exc:  # CI does not install the add-on's runtime dependencies
    raise unittest.SkipTest(f'preview rendering needs the add-on dependencies: {exc}')

import libs.home_assistant as ha  # noqa: E402
import preview  # noqa: E402

DRAFT = '''
mqtt_server: mqtt.lan
timeZone: America/Los_Angeles
locale: en_US
nspanels:
  panel:
    model: us-p
    panelRecvTopic: tele/nspanel/RESULT
    panelSendTopic: cmnd/nspanel/CustomSend
    timeFormat: "%H:%M"
    dateFormat: "EEEE, dd.MMMM yyyy"
    screensaver:
      type: screensaver2
      entities:
        - entity: weather.home
    cards:
      - type: cardEntities
        title: Lights
        entities:
          - entity: light.interior_lights
'''


def state(entity_id, value, **attributes):
    return {'entity_id': entity_id, 'state': value, 'attributes': attributes, 'context': {}}


class PreviewRenderTests(unittest.TestCase):
    def setUp(self):
        self.saved = dict(ha.home_assistant_entity_state_cache)
        ha.home_assistant_entity_state_cache.clear()
        ha.home_assistant_entity_state_cache['light.interior_lights'] = state(
            'light.interior_lights', 'on', brightness=200, friendly_name='Interior')
        ha.home_assistant_entity_state_cache['weather.home'] = state(
            'weather.home', 'rainy', temperature=54, forecast=[])

    def tearDown(self):
        ha.home_assistant_entity_state_cache.clear()
        ha.home_assistant_entity_state_cache.update(self.saved)

    def render(self, draft=DRAFT, **kwargs):
        return preview.render_preview(draft, wait_seconds=kwargs.pop('wait_seconds', 0.2), **kwargs)

    def test_entities_card_uses_real_card_output(self):
        result = self.render()
        self.assertEqual(result['errors'], [])
        self.assertEqual(result['panel'], 'panel')
        self.assertEqual(result['model'], 'us-p')
        card = result['cards'][0]
        self.assertEqual(card['type'], 'cardEntities')
        self.assertEqual(card['title'], 'Lights')
        update = [c for c in card['commands'] if c.startswith('entityUpd~')][0]
        self.assertIn('Lights', update)
        self.assertIn('~light~', update)
        self.assertIn('Interior', update)

    def test_response_names_the_icons_used(self):
        result = self.render()
        update = [c for c in result['cards'][0]['commands'] if c.startswith('entityUpd~')][0]
        char = update.split('~')[-4]  # icon of the last entity
        self.assertEqual(len(char), 1)
        self.assertIn(char, result['icons'])
        self.assertTrue(result['icons'][char].startswith('lightbulb'))

    def test_icons_inside_pipe_separated_values_are_named(self):
        names = preview._icon_names(['entityUpd~T~shutter~iid~\ue334~1~Name~\ue334|\ue334|\ue334|enable|enable|enable'])
        self.assertEqual(list(names), ['\ue334'])

    def test_grid_icons_with_a_font_suffix_are_named(self):
        # Grid cells with a button size send the icon as "<icon>\u00ac<font id>".
        names = preview._icon_names(['entityUpd~T~light~iid~\ue334\u00ac3~1~Name~'])
        self.assertEqual(list(names), ['\ue334'])

    def test_grid_with_seven_entities_uses_grid2_layout(self):
        entities = ''.join(f'\n          - entity: light.l{i}' for i in range(7))
        draft = DRAFT.replace('- type: cardEntities\n        title: Lights\n        entities:\n'
                              '          - entity: light.interior_lights',
                              '- type: cardGrid\n        title: Grid\n        entities:' + entities)
        result = self.render(draft)
        self.assertEqual(result['cards'][0]['type'], 'cardGrid2')

    def test_screensaver_commands_and_time(self):
        result = self.render()
        commands = result['screensaver']['commands']
        self.assertTrue(any(c.startswith('weatherUpdate~') for c in commands))
        self.assertTrue(any(c.startswith('statusUpdate~') for c in commands))
        self.assertRegex(result['time'], r'^\d\d:\d\d')
        self.assertTrue(result['date'])

    def test_invalid_yaml_reports_error_without_raising(self):
        result = self.render('nspanels: [unclosed')
        self.assertTrue(result['errors'])
        self.assertEqual(result['cards'], [])

    def test_unknown_card_type_is_skipped_with_note(self):
        draft = DRAFT.replace('type: cardEntities', 'type: cardBogus')
        result = self.render(draft)
        self.assertEqual(result['cards'], [])
        self.assertTrue(any('cardBogus' in e for e in result['errors']))

    def test_one_failing_card_does_not_hide_the_others(self):
        from unittest.mock import patch
        import ha_cards
        two = DRAFT.replace('    cards:\n', '    cards:\n      - type: cardEntities\n        title: Broken\n        entities:\n'
                            '          - entity: light.interior_lights\n')
        original = ha_cards.EntitiesCard.render

        def render(card):
            if card.title == 'Broken':
                raise TypeError('bad attributes')
            return original(card)
        with patch.object(ha_cards.EntitiesCard, 'render', render):
            result = self.render(two)
        self.assertEqual([c['title'] for c in result['cards']], ['Lights'])
        self.assertTrue(any('Broken' in e and 'bad attributes' in e for e in result['errors']))
        self.assertTrue(result['screensaver']['commands'])

    def test_cards_report_their_position_in_their_own_list(self):
        draft = DRAFT.replace('type: cardEntities', 'type: cardBogus', 1).replace(
            '    cards:\n', '    hiddenCards:\n      - type: cardEntities\n        title: Secret\n        entities:\n'
            '          - entity: light.interior_lights\n    cards:\n')
        draft += '      - type: cardEntities\n        title: Second\n        entities:\n          - entity: light.interior_lights\n'
        result = self.render(draft)
        found = {(c['title'], c['hidden'], c['index']) for c in result['cards']}
        # the unsupported card at index 0 is skipped, so the visible card keeps index 1
        self.assertEqual(found, {('Secret', True, 0), ('Second', False, 1)})

    def test_missing_screensaver_gives_empty_commands(self):
        draft = DRAFT.replace('    screensaver:\n      type: screensaver2\n      entities:\n'
                              '        - entity: weather.home\n', '')
        result = self.render(draft)
        self.assertEqual(result['screensaver']['commands'], [])

    def test_missing_entity_returns_within_wait(self):
        started = time.monotonic()
        result = self.render(DRAFT.replace('light.interior_lights', 'light.never_seen'), wait_seconds=0.3)
        self.assertLess(time.monotonic() - started, 1.5)
        self.assertEqual(len(result['cards']), 1)

    def test_nothing_is_put_on_a_real_queue(self):
        import queue
        from unittest.mock import patch
        with patch.object(queue.Queue, 'put') as put:
            self.render()
        put.assert_not_called()

    def test_panel_selection(self):
        second = DRAFT.replace('nspanels:\n  panel:', 'nspanels:\n  other:\n    model: us-p\n    cards: []\n    screensaver: {}\n  panel:')
        result = self.render(second, panel_name='panel')
        self.assertEqual(result['panels'], ['other', 'panel'])
        self.assertEqual(result['panel'], 'panel')


class PreviewModelTests(unittest.TestCase):
    """Each panel is rendered with its own model; the frontend picks the layout from ``model``."""
    setUp = PreviewRenderTests.setUp
    tearDown = PreviewRenderTests.tearDown
    render = PreviewRenderTests.render

    def draft_for(self, model, entities=1):
        rows = ''.join(f'\n          - entity: light.interior_lights' for _ in range(entities))
        return DRAFT.replace('model: us-p', f'model: {model}').replace(
            'entities:\n          - entity: light.interior_lights', 'entities:' + rows)

    def entity_types(self, card):
        update = [c for c in card['commands'] if c.startswith('entityUpd~')][0].split('~')
        return [update[base] for base in range(14, len(update), 6) if update[base]]

    def test_result_reports_each_panels_model(self):
        for model in ('eu', 'us-l', 'us-p'):
            with self.subTest(model=model):
                result = self.render(self.draft_for(model))
                self.assertEqual(result['errors'], [])
                self.assertEqual(result['model'], model)

    def test_setup_commands_start_the_panel_like_the_add_on_does(self):
        result = self.render()
        self.assertEqual(result['setup'][0], 'dimmode~10~100~6371~~0')
        self.assertTrue(result['setup'][1].startswith('time~') and result['setup'][1].endswith('~'))
        self.assertEqual(result['setup'][2], 'date~' + result['date'])
        black = self.render(DRAFT.replace('    model: us-p\n', '    model: us-p\n    defaultBackgroundColor: black\n'))
        self.assertEqual(black['setup'][0], 'dimmode~10~100~0~~0')

    def test_custom_panel_reports_what_its_device_announced(self):
        import device
        draft = DRAFT.replace('model: us-p', 'model: custom')
        self.assertIsNone(self.render(draft)['device'])
        info = device.parse_startup('event,startup,55,eu,device=nightstand-screen,fw=v2,screen=1024x600,board=waveshare-7b'.split(','))
        try:
            device.remember('panel', info)
            result = self.render(draft)
            self.assertEqual(result['model'], 'custom')
            self.assertEqual(result['device']['board'], 'waveshare-7b')
            self.assertEqual(result['device']['screen'], '1024x600')
        finally:
            device.remember('panel', None)

    def test_data_cards_send_their_whole_page(self):
        # cardData sends only what changed, and throttles: the preview's second render must still get everything.
        card = ('      - type: cardData\n        title: Power\n        sections:\n          - type: stats\n'
                '            entities:\n              - entity: light.interior_lights\n')
        draft = DRAFT.replace('model: us-p', 'model: custom').replace('    cards:\n', '    cards:\n' + card)
        result = self.render(draft)
        self.assertEqual(result['errors'], [])
        commands = result['cards'][0]['commands']
        self.assertTrue(commands[0].startswith('entityUpd~Power~'), commands)
        self.assertTrue(any(c.startswith('sectionUpd~0~stats~') for c in commands), commands)

    def test_missing_model_reports_the_add_on_default(self):
        result = self.render(DRAFT.replace('    model: us-p\n', ''))
        self.assertEqual(result['model'], 'eu')

    def test_two_panels_with_different_models(self):
        draft = DRAFT.replace('nspanels:\n  panel:', 'nspanels:\n  nightstand:\n    model: eu\n    cards: []\n    screensaver: {}\n  panel:')
        self.assertEqual(self.render(draft, panel_name='nightstand')['model'], 'eu')
        self.assertEqual(self.render(draft, panel_name='panel')['model'], 'us-p')

    def test_every_entity_is_sent_whatever_the_model(self):
        # The screen fills as many rows as its page has (4 on eu/us-l, 6 on us-p); the add-on sends them all.
        for model in ('eu', 'us-l', 'us-p'):
            with self.subTest(model=model):
                card = self.render(self.draft_for(model, entities=6))['cards'][0]
                self.assertEqual(self.entity_types(card), ['light'] * 6)

    def test_grid_switches_to_grid2_above_six_on_every_model(self):
        for model in ('eu', 'us-l', 'us-p'):
            with self.subTest(model=model):
                draft = self.draft_for(model, entities=7).replace('type: cardEntities', 'type: cardGrid')
                card = self.render(draft)['cards'][0]
                self.assertEqual(card['type'], 'cardGrid2')
                self.assertEqual(len(self.entity_types(card)), 7)

    def test_sensor_values_are_shortened_only_on_us_portrait(self):
        ha.home_assistant_entity_state_cache['sensor.power'] = state(
            'sensor.power', '1234.5', unit_of_measurement='W', friendly_name='Power')
        values = {}
        for model in ('eu', 'us-l', 'us-p'):
            draft = self.draft_for(model).replace('light.interior_lights', 'sensor.power')
            update = [c for c in self.render(draft)['cards'][0]['commands'] if c.startswith('entityUpd~')][0]
            values[model] = update.split('~')[19]
        self.assertEqual(values['us-p'], '1234 W')
        self.assertEqual(values['eu'], values['us-l'])
        self.assertTrue(values['eu'].startswith('1234.5'), values)


class ThumbnailTests(unittest.TestCase):
    def test_drawable_types_have_thumbnails_and_nothing_leaks(self):
        before = dict(ha.home_assistant_entity_state_cache)
        result = preview.render_thumbnails()
        self.assertEqual(sorted(result), ['cardEntities', 'cardGrid', 'cardThermo'])
        for card_type, entry in result.items():
            self.assertEqual(entry['errors'], [], card_type)
            self.assertTrue(any(c.startswith('entityUpd~') for c in entry['commands']), card_type)
            self.assertTrue(entry['icons'], card_type)
        self.assertEqual(ha.home_assistant_entity_state_cache, before)

    def test_samples_are_removed_even_when_rendering_fails(self):
        from unittest.mock import patch
        import ha_cards
        before = dict(ha.home_assistant_entity_state_cache)
        with patch.object(ha_cards.EntitiesCard, 'render', side_effect=TypeError('boom')):
            result = preview.render_thumbnails()
        self.assertEqual(ha.home_assistant_entity_state_cache, before)
        self.assertEqual(result['cardEntities']['commands'], [])
        self.assertTrue(any('boom' in e for e in result['cardEntities']['errors']))

    def test_one_failing_type_does_not_hide_the_other(self):
        from unittest.mock import patch
        import ha_cards
        original = ha_cards.EntitiesCard.render

        def render(card):
            if card.type == 'cardGrid':
                raise TypeError('grid broke')
            return original(card)
        with patch.object(ha_cards.EntitiesCard, 'render', render):
            result = preview.render_thumbnails()
        self.assertTrue(result['cardEntities']['commands'])
        self.assertTrue(result['cardGrid']['errors'])



THERMO_DRAFT = """
locale: en_US
nspanels:
  nightstand:
    model: MODEL
    panelRecvTopic: tele/nightstand/RESULT
    panelSendTopic: cmnd/nightstand/CustomSend
    screensaver:
      type: screensaver
      disable: true
    cards:
      - type: cardGrid
        title: Home
        key: home
        entities:
          - entity: navigate.climate
            name: Climate
    hiddenCards:
      - type: cardThermo
        title: Bedroom AC
        key: climate
        entity: climate.bedroom_ac
        navItem1:
          icon: mdi:home
        navItem2:
          entity: navigate.floors
          icon: mdi:heating-coil
      - type: cardThermo
        title: Heated Floors
        key: floors
        entity: climate.floor_heat
"""


class ThermoPreviewTests(unittest.TestCase):
    """Hidden thermostat cards reached by navigation, like the nightstand panel's Climate pages."""
    setUp = PreviewRenderTests.setUp
    tearDown = PreviewRenderTests.tearDown
    render = PreviewRenderTests.render

    def setUp(self):
        PreviewRenderTests.setUp(self)
        ha.home_assistant_entity_state_cache['climate.bedroom_ac'] = state(
            'climate.bedroom_ac', 'cool', friendly_name='Bedroom AC', temperature=68, current_temperature=71,
            min_temp=60, max_temp=86, target_temp_step=1, hvac_modes=['heat_cool', 'cool', 'heat', 'off'],
            hvac_action='cooling', supported_features=385)
        ha.home_assistant_entity_state_cache['climate.floor_heat'] = state(
            'climate.floor_heat', 'heat_cool', friendly_name='Heated Floors', target_temp_high=80, target_temp_low=72,
            current_temperature=74, min_temp=41, max_temp=104, hvac_modes=['heat_cool', 'off'], hvac_action='idle')

    def test_hidden_thermostats_render_on_every_model(self):
        for model in ('eu', 'us-l', 'us-p'):
            with self.subTest(model=model):
                result = self.render(THERMO_DRAFT.replace('MODEL', model))
                self.assertEqual(result['errors'], [])
                thermo = {c['title']: c for c in result['cards'] if c['type'] == 'cardThermo'}
                self.assertEqual(sorted(thermo), ['Bedroom AC', 'Heated Floors'])
                ac = thermo['Bedroom AC']
                self.assertEqual((ac['hidden'], ac['index']), (True, 0))
                f = [c for c in ac['commands'] if c.startswith('entityUpd~')][0].split('~')
                self.assertEqual((f[1], f[3], f[9], f[12]), ('Bedroom AC', 'navigate.UP', 'navigate.floors', 'Heated Floors'))
                self.assertEqual((f[16], f[57]), ('680', ''))
                self.assertEqual([f[b + 3] for b in range(21, 53, 4) if f[b]], ['heat_cool', 'cool', 'heat', 'off'])
                floors = [c for c in thermo['Heated Floors']['commands'] if c.startswith('entityUpd~')][0].split('~')
                self.assertEqual((floors[16], floors[57]), ('800', '720'))  # high, low

    def test_links_to_other_cards_do_not_hold_up_the_preview(self):
        # navigate.* never gets a Home Assistant state: waiting for it used to cost the full wait on every refresh.
        started = time.monotonic()
        result = self.render(THERMO_DRAFT.replace('MODEL', 'eu'), wait_seconds=3)
        self.assertLess(time.monotonic() - started, 1.5)
        self.assertEqual(len(result['cards']), 3)

    def test_thermostat_thumbnail(self):
        before = dict(ha.home_assistant_entity_state_cache)
        entry = preview.render_thumbnails()['cardThermo']
        self.assertEqual(entry['errors'], [])
        f = [c for c in entry['commands'] if c.startswith('entityUpd~')][0].split('~')
        self.assertEqual((f[1], f[16]), ('Thermostat', '210'))
        self.assertEqual(ha.home_assistant_entity_state_cache, before)


if __name__ == '__main__':
    unittest.main()
