#!/usr/bin/env python3
"""Generate the editor preview's layout JSON from the HMI project text exports.

Reads each panel model's Nextion editor exports (n2t-out-visual/*.txt for the
geometry, n2t-out/*.txt for the event code) and writes the add-on's
frontend/layouts/<model>.json:

  eu    HMI/n2t-out-visual             480x320 landscape (EU NSPanel)
  us-l  HMI/US/landscape/n2t-out-visual 480x320 landscape (US NSPanel, landscape)
  us-p  HMI/US/portrait/n2t-out-visual  320x480 portrait  (US NSPanel, portrait)

Run it again whenever the HMI sources change; tests/test_preview_layout.py
fails if a committed JSON drifts from its sources.
"""
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = ROOT / 'nspanel-lovelace-ui/rootfs/usr/bin/mqtt-manager/frontend/layouts'
PAGES = ['cardEntities', 'cardGrid', 'cardGrid2', 'cardThermo', 'screensaver', 'screensaver2', 'screensaver3']
# The page exports give the width but not the height, so each model's screen size is fixed here.
MODELS = {
    'eu': {'hmi': ROOT / 'HMI/n2t-out-visual', 'width': 480, 'height': 320},
    'us-l': {'hmi': ROOT / 'HMI/US/landscape/n2t-out-visual', 'width': 480, 'height': 320},
    'us-p': {'hmi': ROOT / 'HMI/US/portrait/n2t-out-visual', 'width': 320, 'height': 480},
}
SCREEN = {'width': MODELS['us-p']['width'], 'height': MODELS['us-p']['height']}

VISUAL = {'Text', 'Button', 'Picture', 'Number', 'Slider', 'Hotspot', 'Crop', 'Gauge',
          'Progress', 'Dual-state', 'Scrolling', 'Waveform', 'QR', 'Xfloat', 'XFloat', 'Checkbox', 'Radio'}
KEYS = {'x coordinate': ('x', int), 'y coordinate': ('y', int), 'Width': ('w', int),
        'Height': ('h', int), 'Font ID': ('font', int), 'Font Color': ('pco', int),
        'Back. Color': ('bco', int), 'Horizontal Alignment': ('xcen', str),
        'Vertical Alignment': ('ycen', str), 'Fill': ('fill', str),
        'Word wrap': ('wrap', lambda value: value == 'enabled'),
        # Dual-state buttons (the thermostat's up/down and mode buttons) and float numbers (its set point).
        'Font Color (Unpressed)': ('pco', int), 'Font Color (Pressed)': ('pco2', int),
        'Back. Color (Unpressed)': ('bco', int), 'Significant digits right': ('decimals', int)}
# Fixed text drawn by the HMI itself (icons on buttons, labels) is kept for these pages only.
STATIC_TEXT_PAGES = {'cardThermo'}


def fix_text(value):
    """The exports hold UTF-8 text that was decoded as Latin-1 once: undo that (icons are U+E000+)."""
    try:
        return value.encode('latin-1').decode('utf-8')
    except (UnicodeEncodeError, UnicodeDecodeError):
        return value


def parse_page(text, screen=SCREEN):
    """Parse one exported page into {name, width, height, bco, components}."""
    page = {'name': None, 'width': screen['width'], 'height': screen['height'], 'components': []}
    current = None
    in_attributes = False
    # Split on newlines only: the garbled icon text contains U+0085, which splitlines() treats as a line end.
    for line in text.split('\n'):
        line = line.rstrip('\r')
        header = re.match(r'^(\S[^\n]*?)\s+(\S+)\s*$', line) if line and not line[0].isspace() else None
        if header:
            kind_part = header.group(1)
            kind = kind_part.split(' ')[0]
            name = header.group(2)
            in_attributes = False
            if kind == 'Page':
                page['name'] = name
                current = page
            elif kind in VISUAL:
                current = {'name': name, 'type': kind}
                page['components'].append(current)
            else:
                current = None  # variables, timers, ... have no pixels
            continue
        stripped = line.strip()
        if stripped == 'Attributes':
            in_attributes = True
            continue
        if stripped in ('Events',):
            in_attributes = False
            continue
        if not in_attributes or current is None or ':' not in line:
            continue
        key, _, raw = line.partition(':')
        key, value = key.strip(), raw.strip()
        if key == 'Width' and current is page:
            page['width'] = int(value)
        elif key == 'Back. Color' and current is page:
            page['bco'] = int(value)
        elif current is not page and key == 'Text' and value and page['name'] in STATIC_TEXT_PAGES:
            current['txt'] = fix_text(raw.strip(' \t'))  # strip() would eat a garbled U+0085
        elif current is not page and key in KEYS:
            field, cast = KEYS[key]
            current[field] = cast(value)
    return page


def parse_bindings(script, instruction):
    """Which command field feeds which component, read from the page's message handler.

    ``script`` is the page text from HMI/.../n2t-out (it contains the Nextion event code).
    Returns [{"comp", "attr": "txt" | "pco", "field"}] for the ``if(tInstruction.txt=="<instruction>"``
    block: ``spstr strCommand.txt,<comp>.txt,"~",N`` copies field N into the text and
    ``covx tTmp.txt,<comp>.pco`` after ``spstr ...tTmp.txt,"~",N`` copies field N into the colour.
    """
    lines = script.splitlines()
    start = next((i for i, line in enumerate(lines)
                  if re.search(rf'tInstruction\.txt=="{re.escape(instruction)}"', line)), None)
    if start is None:
        return []
    depth, seen_open, bindings, tmp_field = 0, False, [], None
    for line in lines[start:]:
        depth += line.count('{') - line.count('}')
        seen_open = seen_open or '{' in line
        found = re.search(r'spstr strCommand\.txt,(\w+)\.txt,"~",(\d+)', line)
        if found and found.group(1) == 'tTmp':
            tmp_field = int(found.group(2))
        elif found:
            bindings.append({'comp': found.group(1), 'attr': 'txt', 'field': int(found.group(2))})
        color = re.search(r'covx tTmp\.txt,(\w+)\.pco,0,0', line)
        if color and tmp_field is not None:
            bindings.append({'comp': color.group(1), 'attr': 'pco', 'field': tmp_field})
        if seen_open and depth <= 0:
            break
    return bindings


def output_path(model):
    return OUTPUT_DIR / f'{model}.json'


def build_layout(hmi_dir=None, model='us-p'):
    """Return {model: {page name: page}} for one panel model."""
    screen = MODELS[model]
    hmi_dir = Path(hmi_dir) if hmi_dir else screen['hmi']
    scripts = hmi_dir.parent / 'n2t-out'
    pages = {}
    for name in PAGES:
        source = hmi_dir / f'{name}.txt'
        if source.is_file():
            pages[name] = parse_page(source.read_text(encoding='utf-8', errors='replace'), screen)
            script = scripts / f'{name}.txt'
            if name.startswith('screensaver') and script.is_file():
                text = script.read_text(encoding='utf-8', errors='replace')
                pages[name]['bindings'] = {kind: parse_bindings(text, kind)
                                           for kind in ('weatherUpdate', 'statusUpdate')}
    return {model: pages}


if __name__ == '__main__':
    # Usage: gen_preview_layout.py [model [hmi_dir]]; with no arguments every model is written.
    models = [sys.argv[1]] if len(sys.argv) > 1 else list(MODELS)
    for model in models:
        layout = build_layout(sys.argv[2] if len(sys.argv) > 2 else None, model)
        output = output_path(model)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(layout, indent=1, sort_keys=True) + '\n')
        print(f'wrote {output}')
