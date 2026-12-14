import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
HMI_DIR = ROOT / 'HMI/US/portrait/n2t-out-visual'
LAYOUTS = ROOT / 'nspanel-lovelace-ui/rootfs/usr/bin/mqtt-manager/frontend/layouts'
LAYOUT = LAYOUTS / 'us-p.json'

spec = importlib.util.spec_from_file_location('gen_preview_layout', ROOT / 'scripts/gen_preview_layout.py')
gen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen)

EXCERPT = '''Page cardEntities
    Attributes
        ID                 : 0
        Width              : 320
        Back. Color        : 6371

    Events
        Preinitialize Event
            vis p0,0

Text tEntity1
    Attributes
        ID                  : 3
        x coordinate        : 49
        y coordinate        : 86
        Width               : 115
        Height              : 53
        Font ID             : 0
        Back. Color         : 6371
        Font Color          : 65535
        Horizontal Alignment: left
        Vertical Alignment  : center
        Text                : tEntity1
        Word wrap           : enabled

Variable (string) entn1
    Attributes
        ID                 : 9
'''


class ParsePageTests(unittest.TestCase):
    def test_component_geometry_and_style(self):
        page = gen.parse_page(EXCERPT)
        self.assertEqual(page['name'], 'cardEntities')
        self.assertEqual(page['width'], 320)
        self.assertEqual(page['bco'], 6371)
        by_name = {c['name']: c for c in page['components']}
        entity = by_name['tEntity1']
        self.assertEqual((entity['type'], entity['x'], entity['y'], entity['w'], entity['h']),
                         ('Text', 49, 86, 115, 53))
        self.assertEqual((entity['font'], entity['pco'], entity['bco']), (0, 65535, 6371))
        self.assertEqual((entity['xcen'], entity['ycen']), ('left', 'center'))
        self.assertIs(entity['wrap'], True)

    def test_variables_are_not_visual_components(self):
        page = gen.parse_page(EXCERPT)
        self.assertNotIn('entn1', {c['name'] for c in page['components']})


HANDLER = '''            if(tInstruction.txt=="weatherUpdate")
            {
                spstr strCommand.txt,tMainText.txt,"~",6
                spstr strCommand.txt,d1Icon.txt,"~",9
                spstr strCommand.txt,tTmp.txt,"~",10
                covx tTmp.txt,d1Icon.pco,0,0
            }
            if(tInstruction.txt=="other")
            {
                spstr strCommand.txt,x.txt,"~",1
            }
'''


class BindingTests(unittest.TestCase):
    def test_bindings_read_text_and_colour_fields_of_one_instruction(self):
        self.assertEqual(gen.parse_bindings(HANDLER, 'weatherUpdate'), [
            {'comp': 'tMainText', 'attr': 'txt', 'field': 6},
            {'comp': 'd1Icon', 'attr': 'txt', 'field': 9},
            {'comp': 'd1Icon', 'attr': 'pco', 'field': 10},
        ])

    def test_missing_instruction_gives_no_bindings(self):
        self.assertEqual(gen.parse_bindings(HANDLER, 'nope'), [])


@unittest.skipUnless(HMI_DIR.is_dir(), 'HMI sources not present')
class GeneratedLayoutTests(unittest.TestCase):
    def test_entities_page_has_expected_components(self):
        layout = gen.build_layout(HMI_DIR)['us-p']
        names = {c['name'] for c in layout['cardEntities']['components']}
        for expected in ['tHeading', 'bPrev', 'bNext'] + [f'tIcon{i}' for i in range(1, 7)] + \
                        [f'tEntity{i}' for i in range(1, 7)]:
            self.assertIn(expected, names)
        self.assertEqual(layout['cardEntities']['width'], 320)

    def test_all_needed_pages_present(self):
        layout = gen.build_layout(HMI_DIR)['us-p']
        for page in ('cardEntities', 'cardGrid', 'cardGrid2', 'screensaver', 'screensaver2', 'screensaver3'):
            self.assertIn(page, layout)
            self.assertTrue(layout[page]['components'])

    def test_screensaver2_bindings_match_the_hmi_script(self):
        saver = gen.build_layout(HMI_DIR)['us-p']['screensaver2']['bindings']
        weather = {(b['comp'], b['attr']): b['field'] for b in saver['weatherUpdate']}
        self.assertEqual(weather[('tMainIcon', 'txt')], 3)
        self.assertEqual(weather[('tMainText', 'txt')], 6)
        self.assertEqual(weather[('d1Val', 'txt')], 12)
        self.assertEqual(weather[('e1Name', 'txt')], 29)
        status = {(b['comp'], b['attr']): b['field'] for b in saver['statusUpdate']}
        self.assertEqual(status[('tIcon1', 'txt')], 1)
        self.assertEqual(status[('tIcon2', 'pco')], 4)

    def test_entity_card_field_layout_matches_the_hmi_script(self):
        # The preview assumes: navigation at fields 2-13, first entity at field 14, six fields each.
        script = (HMI_DIR.parent / 'n2t-out/cardEntities.txt').read_text(errors='replace')
        for expected in ('spstr strCommand.txt,type1.txt,"~",14', 'spstr strCommand.txt,tEntity1.txt,"~",18',
                         'spstr strCommand.txt,type2.txt,"~",20', 'bText1.pco=1374', 'tTmp.txt=="disable"'):
            self.assertIn(expected, script)
        grid = (HMI_DIR.parent / 'n2t-out/cardGrid.txt').read_text(errors='replace')
        for expected in ('spstr strCommand.txt,bEntity1.txt,"~",16', 'spstr strCommand.txt,tEntity1.txt,"~",18'):
            self.assertIn(expected, grid)

    def test_committed_layout_matches_hmi_sources(self):
        self.assertTrue(LAYOUT.is_file(), 'run scripts/gen_preview_layout.py')
        self.assertEqual(json.loads(LAYOUT.read_text()), gen.build_layout(HMI_DIR))


# What each model's screen has room for, from the HMI pages (the add-on sends every entity;
# the screen fills as many slots as its page has).
MODEL_PAGES = {
    'eu': {'size': (480, 320), 'entities': 4, 'grid': 6, 'grid2': 8},
    'us-l': {'size': (480, 320), 'entities': 4, 'grid': 6, 'grid2': 8},
    'us-p': {'size': (320, 480), 'entities': 6, 'grid': 6, 'grid2': 9},
}


def slots(page, prefix):
    names = {c['name'] for c in page['components']}
    count = 0
    while f'{prefix}{count + 1}' in names:
        count += 1
    return count


class ModelLayoutTests(unittest.TestCase):
    def test_every_supported_model_has_a_generator_entry(self):
        # The NSPanel models (model custom is drawn with the EU layout).
        source = (ROOT / 'nspanel-lovelace-ui/rootfs/usr/bin/mqtt-manager/device.py').read_text()
        self.assertIn('NSPANEL_MODELS = ("eu", "us-p", "us-l")', source)
        self.assertEqual(set(gen.MODELS), set(MODEL_PAGES))

    def test_each_model_writes_its_own_file(self):
        for model in MODEL_PAGES:
            self.assertEqual(gen.output_path(model), LAYOUTS / f'{model}.json')

    def test_screen_size_comes_from_the_model(self):
        page = gen.parse_page(EXCERPT, {'width': 480, 'height': 320})
        self.assertEqual((page['width'], page['height']), (320, 320))  # the page's own width wins


@unittest.skipUnless(all(m['hmi'].is_dir() for m in gen.MODELS.values()), 'HMI sources not present')
class PerModelGeneratedLayoutTests(unittest.TestCase):
    def test_committed_layouts_match_hmi_sources(self):
        for model in MODEL_PAGES:
            with self.subTest(model=model):
                path = LAYOUTS / f'{model}.json'
                self.assertTrue(path.is_file(), f'run scripts/gen_preview_layout.py {model}')
                self.assertEqual(json.loads(path.read_text()), gen.build_layout(model=model))

    def test_pages_screen_size_and_slot_counts(self):
        for model, expected in MODEL_PAGES.items():
            layout = json.loads((LAYOUTS / f'{model}.json').read_text())[model]
            with self.subTest(model=model):
                for name in ('cardEntities', 'cardGrid', 'cardGrid2', 'screensaver', 'screensaver2', 'screensaver3'):
                    self.assertIn(name, layout)
                    self.assertEqual((layout[name]['width'], layout[name]['height']), expected['size'], name)
                    width, height = expected['size']
                    for comp in layout[name]['components']:
                        self.assertLessEqual(comp['x'] + comp['w'], width, (name, comp['name']))
                        self.assertLessEqual(comp['y'] + comp['h'], height, (name, comp['name']))
                self.assertEqual(slots(layout['cardEntities'], 'tEntity'), expected['entities'])
                self.assertEqual(slots(layout['cardGrid'], 'bEntity'), expected['grid'])
                self.assertEqual(slots(layout['cardGrid2'], 'bEntity'), expected['grid2'])
                for name in ('tHeading', 'bPrev', 'bNext'):
                    self.assertIn(name, {c['name'] for c in layout['cardEntities']['components']})

    def test_field_layout_is_the_same_on_every_model(self):
        # preview.js reads every model's entityUpd the same way: first entity at field 14, six fields each.
        for model, settings in gen.MODELS.items():
            scripts = settings['hmi'].parent / 'n2t-out'
            with self.subTest(model=model):
                entities = (scripts / 'cardEntities.txt').read_text(errors='replace')
                for expected in ('spstr strCommand.txt,type1.txt,"~",14', 'spstr strCommand.txt,tEntity1.txt,"~",18',
                                 'spstr strCommand.txt,type2.txt,"~",20', 'bText1.pco=1374'):
                    self.assertIn(expected, entities)
                for page in ('cardGrid', 'cardGrid2'):
                    grid = (scripts / f'{page}.txt').read_text(errors='replace')
                    self.assertIn('spstr strCommand.txt,bEntity1.txt,"~",16', grid)

    def test_screensaver_bindings_on_every_model(self):
        for model in MODEL_PAGES:
            layout = json.loads((LAYOUTS / f'{model}.json').read_text())[model]
            with self.subTest(model=model):
                for name in ('screensaver', 'screensaver2', 'screensaver3'):
                    bindings = layout[name]['bindings']
                    weather = {(b['comp'], b['attr']): b['field'] for b in bindings['weatherUpdate']}
                    status = {(b['comp'], b['attr']): b['field'] for b in bindings['statusUpdate']}
                    self.assertIn(('tMainIcon', 'txt'), weather, name)
                    self.assertEqual(status.get(('tIcon1', 'txt')), 1, name)



# A Dual-state button as the HMI export writes it: its icon is UTF-8 that was decoded as Latin-1 once
# (U+E142, chevron-up, comes out as "î" + U+0085 + U+0082), and U+0085 is a line break to str.splitlines().
THERMO_EXCERPT = ('Page cardThermo\n    Attributes\n        Width              : 480\n        Back. Color        : 6371\n\n'
                  'Dual-state Button btUp\n    Attributes\n        x coordinate              : 365\n'
                  '        y coordinate              : 129\n        Width                     : 75\n'
                  '        Height                    : 75\n        Font ID                   : 4\n'
                  '        Back. Color (Unpressed)   : 6371\n        Font Color (Unpressed)    : 50712\n'
                  '        Font Color (Pressed)      : 64512\n'
                  '        Text                      : ' + ''.encode('utf-8').decode('latin-1') + '\n'
                  '        Word wrap                 : disabled\n\n'
                  'XFloat xTempDest\n    Attributes\n        x coordinate              : 218\n'
                  '        y coordinate              : 133\n        Width                     : 120\n'
                  '        Height                    : 60\n        Font ID                   : 4\n'
                  '        Significant digits right: 1\n')


class ThermoLayoutTests(unittest.TestCase):
    def test_dual_state_button_keeps_its_icon_and_colours(self):
        comps = {c['name']: c for c in gen.parse_page(THERMO_EXCERPT, {'width': 480, 'height': 320})['components']}
        self.assertEqual(comps['btUp']['txt'], '')
        self.assertEqual((comps['btUp']['pco'], comps['btUp']['pco2'], comps['btUp']['bco']), (50712, 64512, 6371))
        self.assertIs(comps['btUp']['wrap'], False)  # the line after the garbled icon is still read

    def test_xfloat_set_point_is_a_visual_component(self):
        comps = {c['name']: c for c in gen.parse_page(THERMO_EXCERPT, {'width': 480, 'height': 320})['components']}
        self.assertEqual((comps['xTempDest']['type'], comps['xTempDest']['decimals'], comps['xTempDest']['w']), ('XFloat', 1, 120))

    def test_static_text_is_kept_only_on_the_thermostat_page(self):
        self.assertNotIn('txt', gen.parse_page(EXCERPT)['components'][0])


@unittest.skipUnless(all(m['hmi'].is_dir() for m in gen.MODELS.values()), 'HMI sources not present')
class PerModelThermoTests(unittest.TestCase):
    def test_every_model_has_a_thermostat_page_that_fits(self):
        needed = {'tHeading', 'bPrev', 'bNext', 'tCurTemp', 'tCurTempLbl', 'tStateLbl', 'tStatus', 'tCF', 'tCF1', 'tCF2',
                  'xTempDest', 'xTempDest1', 'xTempDest2', 'btUp', 'btDown', 'btUp1', 'btDown1', 'bUp2', 'bDown2',
                  'btDetail'} | {f'bt{i}' for i in range(8)}
        for model, expected in MODEL_PAGES.items():
            page = json.loads((LAYOUTS / f'{model}.json').read_text())[model]['cardThermo']
            with self.subTest(model=model):
                self.assertEqual((page['width'], page['height']), expected['size'])
                comps = {c['name']: c for c in page['components']}
                self.assertLessEqual(needed, set(comps))
                for name in needed:
                    self.assertLessEqual(comps[name]['x'] + comps[name]['w'], expected['size'][0], name)
                    self.assertLessEqual(comps[name]['y'] + comps[name]['h'], expected['size'][1], name)
                # Fixed icons drawn by the HMI: chevron up / down on the set-point buttons, dots on the detail button.
                self.assertEqual([comps[n]['txt'] for n in ('btUp', 'btDown', 'btDetail')], ['', '', ''])
                self.assertEqual(comps['xTempDest']['decimals'], 1)

    def test_thermostat_field_layout_is_the_same_on_every_model(self):
        # preview.js reads cardThermo's entityUpd with these field numbers on every model.
        fields = {'tCurTemp.txt': 15, 'tStatus.txt': 17, 'bt0.txt': 21, 'bt1.txt': 25, 'bt7.txt': 49,
                  'tCurTempLbl.txt': 53, 'tStateLbl.txt': 54, 'tCF.txt': 56}
        for model, settings in gen.MODELS.items():
            script = (settings['hmi'].parent / 'n2t-out/cardThermo.txt').read_text(errors='replace')
            with self.subTest(model=model):
                for target, field in fields.items():
                    self.assertIn(f'spstr strCommand.txt,{target},"~",{field}', script)
                self.assertIn('covx tTmp.txt,xTempDest1.val,0,0', script.split('"~",16', 1)[1][:200])
                self.assertIn('covx tTmp.txt,xTempDest2.val,0,0', script.split('"~",57', 1)[1][:200])


if __name__ == '__main__':
    unittest.main()


FRONTEND = ROOT / 'nspanel-lovelace-ui/rootfs/usr/bin/mqtt-manager/frontend'


class PreviewTabStaticTests(unittest.TestCase):
    def test_index_has_tab_and_view_without_inline_code(self):
        html = (FRONTEND / 'index.html').read_text()
        self.assertNotIn('id="preview-tab"', html)
        self.assertIn('id="preview-pane"', html)
        self.assertIn('src="preview.js"', html)
        self.assertNotRegex(html, r'<script(?![^>]*\bsrc=)')
        self.assertNotIn('<style', html)
        self.assertNotIn(' style=', html)
        self.assertNotRegex(html, r'https?://')

    def test_font_and_license_are_bundled_and_referenced_locally(self):
        self.assertTrue((FRONTEND / 'fonts/materialdesignicons-webfont.woff2').is_file())
        self.assertIn('Apache', (FRONTEND / 'fonts/LICENSE-mdi.txt').read_text())
        css = (FRONTEND / 'mdi.css').read_text()
        self.assertIn('url("fonts/materialdesignicons-webfont.woff2")', css)
        self.assertNotRegex(css, r'url\("?https?://')

    def test_roboto_is_bundled_with_its_license(self):
        for weight in ('400', '500'):
            self.assertTrue((FRONTEND / f'fonts/roboto-{weight}.woff2').is_file())
            self.assertIn(f'"/fonts/roboto-{weight}.woff2"', (FRONTEND.parent / 'web.py').read_text())
            self.assertIn(f'url("fonts/roboto-{weight}.woff2")', (FRONTEND / 'style.css').read_text())
        self.assertIn('Open Font License', (FRONTEND / 'fonts/LICENSE-roboto.txt').read_text())
        self.assertNotRegex((FRONTEND / 'style.css').read_text(), r'https?://')

    def test_web_server_serves_every_new_asset(self):
        source = (FRONTEND.parent / 'web.py').read_text()
        for path in ('/preview.js', '/mdi.css', '/layouts/eu.json', '/layouts/us-l.json', '/layouts/us-p.json', '/fonts/materialdesignicons-webfont.woff2',
                     '/editor-model.js', '/card-info.js', '/entity-picker.js', '/card-gallery.js', '/icon-picker.js', '/data-editor.js'):
            self.assertIn(f'"{path}"', source)


class EditorModelTests(unittest.TestCase):
    def test_pure_editor_logic_passes_under_node(self):
        import shutil
        import subprocess
        node = shutil.which('node')
        if not node:
            self.skipTest('node is not installed')
        run = subprocess.run([node, str(ROOT / 'tests/test_editor_model.cjs')], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

    def test_card_info_covers_every_card_type(self):
        import re
        source = (ROOT / 'nspanel-lovelace-ui/rootfs/usr/bin/mqtt-manager/config_manager.py').read_text()
        types = re.search(r'CARD_TYPES = \[(.*?)\]', source, re.S).group(1)
        info = (FRONTEND / 'card-info.js').read_text()
        for name in re.findall(r'"(card\w+)"', types):
            self.assertIn(f'{name}:', info)
