const {chromium} = require('playwright');
const {spawn} = require('node:child_process');
const fs = require('node:fs');
const assert = require('node:assert/strict');
const root = require('node:path').resolve(__dirname, '..');
const backend = root + '/nspanel-lovelace-ui/rootfs/usr/bin/mqtt-manager';
const dir = fs.mkdtempSync('/tmp/nspanel-browser-');
// A comment and odd spacing: saving an unchanged draft must write the file back exactly as it was.
const original = '# Kept by the editor when nothing changes\n' + fs.readFileSync(backend + '/panels.yaml.example', 'utf8');
fs.writeFileSync(dir + '/panels.yaml', original);
const server = spawn(process.env.PYTHON || 'python3', ['-u', '-c', `import sys\nsys.path.insert(0, ${JSON.stringify(backend)})\nfrom web import *\ns=ThreadingHTTPServer(('127.0.0.1',0), handler_for(ConfigStore(${JSON.stringify(dir + '/panels.yaml')}), '127.0.0.1'))\nprint(s.server_port, flush=True)\ns.serve_forever()`]);
(async () => {
  let browser;
  try {
    const port = await new Promise((resolve, reject) => {server.stdout.once('data', d => resolve(Number(d.toString().trim())));server.once('error', reject);server.stderr.on('data', d => process.stderr.write(d));});
    browser = await chromium.launch({headless:true, executablePath: process.env.CHROME || undefined});
    const page = await browser.newPage({viewport:{width:1360,height:1000}});
    const errors=[];page.on('pageerror', e=>errors.push(e.message));
    let entityReply = {status: 200, body: {entities: [
      {entity_id: 'light.desk_lamp', name: 'Desk Lamp', domain: 'light', state: 'on', unit: '', icon: ''},
      {entity_id: 'light.ceiling', name: 'Ceiling', domain: 'light'},
      {entity_id: 'climate.hall', name: 'Hall thermostat', domain: 'climate'}]}};
    const goodEntities = entityReply;
    const entityCommand = ['entityUpd', 'Lights', ...Array(12).fill(''), 'light', 'i1', '', '65535', 'Ceiling', '1'].join('~');
    let thumbDelay = 0;
    await page.route('**/api/thumbnails', async route => { if (thumbDelay) await new Promise(r => setTimeout(r, thumbDelay)); await route.fulfill({contentType: 'application/json', body: JSON.stringify({thumbnails: {
      cardEntities: {type: 'cardEntities', commands: [entityCommand], icons: {}, errors: []},
      cardGrid: {type: 'cardGrid', commands: [], icons: {}, errors: ['broken']}}})}); });
    let previewReply = {status: 200, body: {panels: ['x'], panel: 'x', model: 'us-p', time: '12:00', date: 'Monday', icons: {}, errors: [],
      cards: [{iid: 'i', type: 'cardEntities', title: 'Lights', hidden: false, index: 0, commands: [entityCommand]}],
      screensaver: {type: 'screensaver', commands: []}}};
    await page.route('**/api/preview', route => route.fulfill({status: previewReply.status, contentType: 'application/json', body: JSON.stringify(previewReply.body)}));
    await page.route('**/api/entities*', route => route.fulfill({status: entityReply.status, contentType: 'application/json', body: JSON.stringify(entityReply.body)}));
    let statusReply = {panels: {name_of_your_panel: {heardSecondsAgo: 30, device: null}}};
    await page.route('**/api/status', route => route.fulfill({contentType: 'application/json', body: JSON.stringify(statusReply)}));
    const loaded = () => page.locator('#status', {hasText: 'All changes applied'}).waitFor();
    const menu = async item => { await page.getByRole('button', {name: 'More actions'}).click(); await page.getByRole('menuitem', {name: item}).click(); };
    const settings = () => page.getByRole('button', {name: 'Screen settings', exact: true}).click();
    const closeSettings = () => page.getByRole('button', {name: 'Close screen settings'}).click();
    const saveButton = page.getByRole('button', {name: 'Save and apply', exact: true});
    await page.goto(`http://127.0.0.1:${port}/`);
    await loaded();
    // Opens on the first screen's first page (not the screensaver), with the screen tabs in the toolbar.
    await page.getByRole('tab', {name: 'name_of_your_panel'}).and(page.locator('[aria-selected=true]')).waitFor();
    await page.locator('#film').getByRole('option', {name: 'Test Entities Card', exact: true}).and(page.locator('[aria-selected=true]')).waitFor();
    assert.equal(await page.locator('.tab .off').count(), 0, 'heard from: no offline dot');
    // Nothing edited: no Save button. Visiting every page and the settings must not change the draft.
    assert.equal(await saveButton.isVisible(), false);
    for (const name of ['Hidden Entities Card', 'When idle', 'Test Entities Card']) {
      const pageTab = page.locator('#film').getByRole('option', {name, exact: true});
      if (await pageTab.count()) await pageTab.first().click();
    }
    await settings(); await page.getByText('Physical buttons', {exact: true}).click(); await closeSettings();
    await page.locator('#status', {hasText: 'All changes applied'}).waitFor();
    assert.equal(await saveButton.isVisible(), false);
    // Saving an unchanged draft writes the file back byte for byte (comments and formatting kept).
    await page.evaluate(() => save());
    await page.getByText('Saved. The panel backend', {exact:false}).waitFor();
    assert.equal(fs.readFileSync(dir + '/panels.yaml', 'utf8'), original, 'unchanged save keeps the file');
    // An edit shows the Save button, the status and a dot on the screen's tab; undoing it by hand clears them.
    await settings();
    const locale = page.getByLabel('Locale', {exact:true}), firstLocale = await locale.inputValue();
    await locale.fill('fr_FR'); await locale.press('Tab');
    await closeSettings();
    await page.locator('#status', {hasText: 'Unsaved changes'}).waitFor();
    assert(await saveButton.isVisible());
    assert(await page.locator('.tab[aria-selected=true] .edited').isVisible(), 'edited dot on the tab');
    await settings(); await locale.fill(firstLocale); await locale.press('Tab'); await closeSettings();
    await page.locator('#status', {hasText: 'All changes applied'}).waitFor();
    await saveButton.waitFor({state: 'hidden'});
    // A failed save keeps the draft and says why; Ctrl+S saves.
    await settings(); await locale.fill('en_US'); await locale.press('Tab'); await closeSettings();
    await page.route('**/api/config', route => route.request().method() === 'POST'
      ? route.fulfill({status: 409, contentType: 'application/json', body: JSON.stringify({error: 'The file changed on disk.'})}) : route.continue(), {times: 1});
    await saveButton.click();
    await page.locator('#toast.error', {hasText: 'Not saved: The file changed on disk.'}).waitFor();
    await page.locator('#status', {hasText: 'Not saved'}).waitFor();
    assert(await saveButton.isVisible(), 'Save stays available after a failure');
    await page.getByRole('button', {name: 'Dismiss'}).click();
    await page.keyboard.press('Control+s');
    await page.getByText('Saved. The panel backend', {exact:false}).waitFor();
    await saveButton.waitFor({state: 'hidden'});
    assert(fs.existsSync(dir+'/panels.yaml.bak'));
    assert.match(fs.readFileSync(dir + '/panels.yaml', 'utf8'), /locale: en_US/);
    await menu('Import YAML');
    await page.getByLabel('Configuration YAML').fill('imported:\n  module: nspanel-lovelace-ui\n  class: NsPanelLovelaceUIManager\n  config:\n    panelRecvTopic: tele/imported/RESULT\n    panelSendTopic: cmnd/imported/CustomSend\n    cards:\n      - type: cardEntities\n        title: Imported room\n        entities:\n          - entity: light.kitchen\n');
    await page.getByRole('button',{name:'Preview import',exact:true}).click();
    await page.getByRole('button',{name:'Add to draft',exact:true}).click();
    await page.getByRole('button',{name:'Visual editor',exact:true}).click();
    await page.locator('#visual-wrap').waitFor();
    // Switching screens opens the new screen's first page; arrow keys move between the tabs.
    await page.getByRole('tab', {name: 'name_of_your_panel'}).focus();
    await page.keyboard.press('ArrowRight');
    await page.getByRole('tab', {name: 'imported'}).and(page.locator('[aria-selected=true]')).waitFor();
    assert.equal(await page.evaluate(() => document.activeElement.dataset.panel), 'imported');
    await page.locator('#film').getByRole('option',{name:'Imported room',exact:true}).and(page.locator('[aria-selected=true]')).waitFor();
    await page.getByRole('button',{name:'Page title: Imported room. Rename',exact:true}).waitFor();
    // Card type gallery: real thumbnail for Entities, sketch for the rest and for a failed thumbnail.
    await page.getByRole('button',{name:/^Page type:/}).click();
    await page.locator('.gallery-tile').first().waitFor();
    assert.equal(await page.locator('.gallery-tile').count(), 8);
    assert.equal(await page.locator('.gallery-tile', {hasText: 'Data'}).count(), 0, 'Data cards need model custom');
    assert.match(await page.locator('.gallery-tile', {hasText: 'Entities'}).first().innerText(), /Ceiling/);
    assert.equal(await page.locator('.gallery-tile .sk-screen').count(), 7);
    assert.equal(await page.locator('.gallery-tile[aria-pressed=true]').count(), 1);
    await page.screenshot({path: dir + '/gallery.png'});
    await page.keyboard.press('Escape');
    assert.equal(await page.evaluate(() => config.nspanels.imported.cards[0].type), 'cardEntities');
    await page.getByRole('button',{name:/^Page type:/}).click();
    await page.locator('.gallery-tile', {hasText: 'Thermostat'}).click();
    assert.deepEqual(await page.evaluate(() => { const c = config.nspanels.imported.cards[0]; return [c.type, c.entities.length, c.title]; }), ['cardThermo', 1, 'Imported room']);
    // Thermostat shows its own options only; the entities stay in the YAML (JSON box) but not as a list.
    assert.equal(await page.getByText('Modes to show').count(), 1);
    assert.equal(await page.getByRole('heading', {name: 'Entities', exact: true}).count(), 0);
    assert.equal(await page.getByText('Main entity', {exact: false}).count(), 0);
    await page.getByLabel('heat', {exact: true}).check();
    assert.deepEqual(await page.evaluate(() => config.nspanels.imported.cards[0].supported_modes), ['heat']);
    await page.getByLabel('heat', {exact: true}).uncheck();
    assert.equal(await page.evaluate(() => 'supported_modes' in config.nspanels.imported.cards[0]), false);
    await page.getByText('Advanced (all card options as JSON)').click();
    // The JSON box is filled just after it opens: poll briefly instead of reading it once.
    const advanced = page.getByLabel('Advanced (all card options as JSON)');
    for (let tries = 0; tries < 40 && !/light\.kitchen/.test(await advanced.inputValue()); tries += 1) await page.waitForTimeout(50);
    assert.match(await advanced.inputValue(), /light\.kitchen/);
    await page.getByRole('button',{name:/^Page type:/}).click();
    await page.locator('.gallery-tile', {hasText: 'Entities'}).click();
    await page.getByRole('heading', {name: 'Entities', exact: true}).waitFor();
    // Rename the panel: key and default topics follow, position and other settings stay.
    await settings();
    await page.getByLabel('Screen name', {exact:true}).fill('lounge');
    await page.getByLabel('Screen name', {exact:true}).press('Tab');
    await page.getByRole('heading',{name:'lounge settings',exact:true}).waitFor();
    await closeSettings();
    await page.getByRole('tab',{name:'lounge'}).waitFor();
    await menu('Edit all as YAML');
    await page.waitForFunction(() => document.getElementById('yaml').value.includes('lounge'));
    const renamed = await page.locator('#yaml').inputValue();
    assert(/lounge:/.test(renamed) && /tele\/lounge\/RESULT/.test(renamed) && !/imported:/.test(renamed), 'rename rewrote key and topics');
    await page.getByRole('button',{name:'Visual editor',exact:true}).click();
    // Add a card, hide it, then remove an entity with its icon button.
    await page.getByRole('tab', {name: 'lounge'}).click();
    await page.getByRole('button',{name:'Add page',exact:true}).click();
    await page.locator('.gallery-tile', {hasText: 'QR code'}).click();
    await page.getByRole('button',{name:'Page title: QR code. Rename',exact:true}).waitFor();
    await page.getByLabel('QR code text or link').fill('https://example.com'); await page.getByLabel('QR code text or link').press('Tab');
    assert.equal(await page.evaluate(() => config.nspanels.lounge.cards.at(-1).qrCode), 'https://example.com');
    assert.equal(await page.getByText('Main entity', {exact: false}).count(), 0);
    await page.getByRole('button',{name:'Page actions'}).click();
    await page.getByRole('menuitemcheckbox',{name:'Only open by a link'}).click();
    await page.locator('.frame[data-key=hiddenCards]', {hasText: 'QR code'}).waitFor();
    await page.getByText('Only opened by a link from another page').waitFor();
    await page.locator('#film').getByRole('option',{name:'Imported room',exact:true}).click();
    // Entity rows: closed, a row shows the name, the entity id and a missing-entity error; it opens in place.
    const row = page.locator('.erow').first();
    assert.match(await row.innerText(), /light\.kitchen/);
    await row.locator('.row-err', {hasText: 'light.kitchen is not in Home Assistant'}).waitFor();
    assert.equal(await row.locator('.badge.bad').count(), 1);
    assert.equal(await page.getByRole('button',{name:'Remove entity',exact:true}).count(), 0, 'actions only in an open row');
    await row.locator('.eline').click();
    assert.equal(await row.locator('.eline').getAttribute('aria-expanded'), 'true');
    await page.getByRole('button',{name:'Remove entity',exact:true}).click();
    await page.getByRole('button', {name: 'Undo'}).click();
    assert.equal(await page.evaluate(() => config.nspanels.lounge.cards[0].entities.length), 1, 'Undo brings the entity back');
    await page.locator('.erow .eline').first().click();
    await page.getByRole('button',{name:'Remove entity',exact:true}).click();
    assert.equal(await page.getByRole('button',{name:'Remove entity',exact:true}).count(), 0);
    // Add with the inline search: type, Enter adds the highlighted entity and the search stays open for the next.
    await page.getByRole('button',{name:'Add entity',exact:true}).click();
    const search = page.getByRole('combobox', {name: 'Search entities to add'});
    await search.fill('lamp'); await page.locator('.adder .picker-option', {hasText: 'Desk Lamp'}).waitFor();
    await search.press('Enter');
    assert.deepEqual(await page.evaluate(() => config.nspanels.lounge.cards[0].entities), [{entity: 'light.desk_lamp'}]);
    await page.getByRole('combobox', {name: 'Search entities to add'}).and(page.locator(':focus')).waitFor();
    await page.locator('.erow', {hasText: 'Desk Lamp'}).locator('.estate', {hasText: 'on'}).waitFor();
    assert.equal(await page.locator('.erow .badge.on').count(), 1, 'an on state lights the badge');
    await page.keyboard.press('Escape');
    await page.getByRole('button',{name:'Add entity',exact:true}).waitFor();
    // Icon chooser: search the panel's icon set, pick one, keep it as mdi:<name>, remove it again.
    await page.locator('.erow .eline').first().click();
    await page.getByRole('button',{name:/Choose icon/}).first().click();
    await page.locator('#icon-dialog').waitFor();
    await page.locator('.icon-cell').first().waitFor();
    await page.getByLabel('Search icons').fill('floor lamp');
    await page.locator('.icon-cell[title="floor-lamp"]').waitFor();
    assert((await page.locator('.icon-cell').count()) < 40);
    await page.keyboard.press('Escape');
    await page.locator('#icon-dialog').waitFor({state:'hidden'});
    assert.equal(await page.evaluate(() => 'icon' in config.nspanels.lounge.cards[0].entities[0]), false);
    await page.getByRole('button',{name:/Choose icon/}).first().click();
    await page.getByLabel('Search icons').fill('floor-lamp');
    await page.getByLabel('Search icons').press('Enter');
    await page.locator('#icon-dialog').waitFor({state:'hidden'});
    assert.equal(await page.evaluate(() => config.nspanels.lounge.cards[0].entities[0].icon), 'mdi:floor-lamp');
    await page.locator('.icon-choose .mdi-floor-lamp').waitFor();
    await page.getByRole('button',{name:'Use the default icon',exact:true}).click();
    assert.equal(await page.evaluate(() => 'icon' in config.nspanels.lounge.cards[0].entities[0]), false);
    // Colour: the picker stores [r, g, b]; the reset removes it; templates are shown and kept.
    await page.getByLabel('Color: Default. Choose color').first().fill('#ffcc00');
    assert.deepEqual(await page.evaluate(() => config.nspanels.lounge.cards[0].entities[0].color), [255, 204, 0]);
    await page.getByLabel('Color: #ffcc00. Choose color').waitFor();
    await page.getByRole('button',{name:'Use the default color',exact:true}).click();
    assert.equal(await page.evaluate(() => 'color' in config.nspanels.lounge.cards[0].entities[0]), false);
    await page.evaluate(() => { config.nspanels.lounge.cards[0].entities[0].color = 'ha:{{ x }}'; render(); });
    await page.getByLabel('Color: Template. Choose color').waitFor();
    await page.evaluate(() => { delete config.nspanels.lounge.cards[0].entities[0].color; render(); });
    // Reordering entities: drag by the handle, or use the arrow buttons.
    await page.evaluate(() => { config.nspanels.lounge.cards[0].entities = ['light.a', 'light.b', 'light.c'].map(entity => ({entity})); render(); });
    for (let i = 0; i < 3; i += 1) await page.locator('.erow:not(.open) .eline').first().click();
    const entityOrder = () => page.evaluate(() => config.nspanels.lounge.cards[0].entities.map(e => e.entity.slice(-1)).join(''));
    assert.equal(await entityOrder(), 'abc');
    assert.equal(await page.getByRole('button', {name: 'Move entity up'}).first().isDisabled(), true);
    await page.getByRole('button', {name: 'Move entity down'}).first().click();
    assert.equal(await entityOrder(), 'bac');
    const handles = page.locator('.entity-row .drag-handle');
    assert.equal(await handles.count(), 3);
    // Real mouse drag with all three rows on screen, so nothing scrolls during the drag.
    await page.setViewportSize({width:1360,height:2400});
    await page.locator('.entity-row').first().scrollIntoViewIfNeeded();
    const drag = async (fromIndex, toIndex, fraction) => {
      const from = await handles.nth(fromIndex).boundingBox(), over = await page.locator('.entity-row').nth(toIndex).boundingBox();
      await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2); await page.mouse.down();
      await page.mouse.move(over.x + 80, over.y + over.height * fraction, {steps: 8}); await page.mouse.up();
    };
    await drag(0, 2, 0.9);
    assert.equal(await entityOrder(), 'acb');
    await drag(2, 0, 0.1);
    assert.equal(await entityOrder(), 'bac');
    assert.equal(await page.locator('.entity-row.dragging').count(), 0);
    await page.setViewportSize({width:1360,height:1000});
    // Places: a US portrait entities page shows 6; more are flagged.
    await page.evaluate(() => { config.nspanels.lounge.model = 'us-p'; config.nspanels.lounge.cards[0].entities = Array.from({length: 7}, (_, i) => ({entity: `light.l${i}`})); render(); });
    await page.getByText('7 of 6 places').waitFor();
    await page.getByText('the last 1 are not shown', {exact: false}).waitFor();
    await page.evaluate(() => { config.nspanels.lounge.cards[0].entities = [{entity: ''}]; render(); });
    await page.getByText('1 of 6 places').waitFor();
    assert.equal(await page.locator('.inline-warn').isVisible(), false);
    // A link to another page: pick the link-only QR page; it gets a navigation key and the row gets its name.
    await page.getByRole('button',{name:'Add entity',exact:true}).click();
    await page.getByRole('button',{name:'Add a link to another page instead',exact:true}).click();
    await page.getByLabel('Opens page', {exact:true}).selectOption({label: 'QR code (hidden card)'});
    assert.deepEqual(await page.evaluate(() => { const l = config.nspanels.lounge; return [l.cards[0].entities[1].entity, l.hiddenCards[0].key, l.cards[0].entities[1].name]; }),
      ['navigate.qr-code', 'qr-code', 'QR code']);
    assert.equal(await page.getByLabel('Opens page', {exact:true}).inputValue(), '0');
    await page.locator('.erow', {hasText: 'Opens QR code'}).waitFor();
    await page.getByRole('button',{name:'Remove entity',exact:true}).click();
    await page.locator('.erow .eline').first().click();
    await page.getByRole('button',{name:'Remove entity',exact:true}).click();
    assert.deepEqual(await page.evaluate(() => config.nspanels.lounge.cards[0].entities), []);
    // When idle: three choices (Screensaver, Home page dimmed, Always on) over screensaver.disable and sleepTimeout.
    // A selection change schedules its own preview request: let it land before the next refresh.
    await Promise.all([page.waitForResponse('**/api/preview'), page.locator('#film').getByRole('option',{name:'When idle',exact:true}).click()]);
    const idle = () => page.evaluate(() => { const l = config.nspanels.lounge; return [l.screensaver?.disable, l.sleepTimeout, l.defaultCard]; });
    assert.equal(await page.getByRole('radio', {name: /^Screensaver/}).isChecked(), true);
    await page.getByRole('radio', {name: /^Home page, dimmed/}).check();
    await page.getByLabel('Home page', {exact:true}).selectOption({label: 'QR code (hidden card)'});
    await page.getByLabel('After', {exact:true}).selectOption({label: '45 seconds'});
    assert.deepEqual(await idle(), [true, 45, 'navigate.qr-code']);
    await page.locator('#visual .hint', {hasText: 'goes back to the home page'}).waitFor();
    assert.equal(await page.getByLabel('Screensaver style').count(), 0, 'no screensaver style while the screensaver is off');
    await page.getByRole('radio', {name: /^Always on/}).check();
    assert.deepEqual(await idle(), [true, 0, 'navigate.qr-code']);
    assert.equal(await page.getByLabel('After', {exact:true}).count(), 0, 'Always on has no idle time');
    await page.getByRole('radio', {name: /^Screensaver/}).check();
    assert.deepEqual(await idle(), [undefined, 45, 'navigate.qr-code'], 'leaving Always on restores the idle time');
    await page.getByLabel('Home page', {exact:true}).selectOption({index: 0});
    await page.keyboard.press('Control+z');
    assert.equal(await page.evaluate(() => config.nspanels.lounge.defaultCard), 'navigate.qr-code', 'undo');
    await page.keyboard.press('Control+Shift+z');
    await page.evaluate(() => { delete config.nspanels.lounge.sleepTimeout; delete config.nspanels.lounge.defaultCard; render(); });
    // Physical buttons: left defaults to its relay; the right one can run Home Assistant services per gesture.
    await settings();
    // Screen settings: the whole screen as YAML, applied as one edit.
    await page.getByRole('button', {name: 'Edit screen as YAML'}).click();
    await page.waitForFunction(() => /panelRecvTopic: tele\/lounge\/RESULT/.test(document.getElementById('page-yaml').value));
    await page.getByRole('button', {name: 'Cancel'}).and(page.locator('#page-yaml-cancel')).click();
    await page.getByText('Physical buttons', {exact:true}).click();
    assert.equal(await page.getByLabel('Left button mode').inputValue(), 'relay');
    assert.equal(await page.getByLabel('Right button mode').inputValue(), 'off');
    await page.getByLabel('Right button mode').selectOption('actions');
    const buttonEntity = page.getByRole('combobox', {name: 'Right button Single press entity'});
    await buttonEntity.fill('lamp'); await buttonEntity.press('Enter');
    assert.deepEqual(await page.evaluate(() => config.nspanels.lounge.buttons), {right: {mode: 'actions', single: {service: 'light.toggle', entity: 'light.desk_lamp'}}});
    await page.locator('input[list="services-right-single"]').fill('light.turn_on'); await page.locator('input[list="services-right-single"]').press('Tab');
    await page.locator('.gesture-row').first().getByLabel('Extra data', {exact:false}).fill('{"brightness": 80}'); await page.locator('.gesture-row').first().getByLabel('Extra data', {exact:false}).press('Tab');
    assert.deepEqual(await page.evaluate(() => config.nspanels.lounge.buttons.right.single), {service: 'light.turn_on', entity: 'light.desk_lamp', data: {brightness: 80}});
    await page.getByLabel('Right button mode').selectOption('off');
    assert.equal(await page.evaluate(() => config.nspanels.lounge.buttons.right.mode), 'off');
    await closeSettings();
    // A new screen needs a valid, unique name; it opens on its (empty) page list.
    await page.getByRole('button',{name:'Add a screen',exact:true}).click();
    await page.getByLabel('New screen name').fill('lounge');
    await page.getByRole('button',{name:'Create screen',exact:true}).click();
    await page.getByText('already exists').waitFor();
    await page.getByLabel('New screen name').fill('study');
    await page.locator('#new-panel-dialog').getByLabel('Panel model').selectOption('custom');
    await page.getByRole('button',{name:'Create screen',exact:true}).click();
    await page.getByRole('tab',{name:'study'}).and(page.locator('[aria-selected=true]')).waitFor();
    await page.getByText('No pages yet').waitFor();
    assert.equal(await page.evaluate(() => config.nspanels.study.model), 'custom');
    await saveButton.click();
    await page.locator('#toast.error', {hasText: 'Not saved'}).waitFor();
    // Saving needs at least one card per panel, so remove the empty new screen again.
    page.once('dialog', dialog => dialog.accept());
    await settings();
    await page.getByRole('button',{name:'Remove screen',exact:true}).click();
    await page.getByRole('tab',{name:'study'}).waitFor({state:'detached'});
    await saveButton.click();
    await page.getByText('Saved. The panel backend', {exact:false}).waitFor();
    await page.screenshot({path:dir+'/editor-desktop.png',fullPage:true});
    await page.setViewportSize({width:390,height:844});
    await page.screenshot({path:dir+'/editor-mobile.png',fullPage:true});
    assert(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth));
    // Filmstrip: thumbnails, keyboard, page menu, drag, compact row, undo.
    const plainPreview = previewReply;
    previewReply = {status: 200, body: {...previewReply.body, panel: 'lounge'}};  // previews are per screen
    await page.setViewportSize({width:1360,height:1000});
    await page.getByRole('tab', {name: 'lounge'}).click();
    const frames = () => page.locator('#film .frame').evaluateAll(f => f.map(x => x.getAttribute('aria-label')));
    const selectedFrame = () => page.locator('#film .frame[aria-selected=true]').getAttribute('aria-label');
    assert.deepEqual(await frames(), ['When idle', 'Imported room', 'QR code']);
    assert.equal(await page.locator('#film').getAttribute('role'), 'listbox');
    await page.locator('#film .frame[aria-selected=true] .fthumb .pv-screen', {hasText: 'Ceiling'}).waitFor();  // drawn from the preview
    await page.locator('#film .frame[aria-selected=true]').focus();
    await page.keyboard.press('ArrowLeft'); assert.equal(await selectedFrame(), 'When idle');
    await page.keyboard.press('ArrowRight'); assert.equal(await selectedFrame(), 'Imported room');
    await page.keyboard.press('Control+d');
    assert.deepEqual(await frames(), ['When idle', 'Imported room', 'Imported room copy', 'QR code']);
    assert.equal(await selectedFrame(), 'Imported room copy');
    assert.equal(await page.evaluate(() => document.activeElement.getAttribute('aria-label')), 'Imported room copy', 'focus follows');
    await page.keyboard.press('Alt+ArrowLeft');
    assert.deepEqual(await frames(), ['When idle', 'Imported room copy', 'Imported room', 'QR code']);
    await page.keyboard.press('Delete');
    assert.deepEqual(await frames(), ['When idle', 'Imported room', 'QR code']);
    await page.getByRole('button', {name: 'Undo'}).click();
    assert.deepEqual(await frames(), ['When idle', 'Imported room copy', 'Imported room', 'QR code']);
    assert.equal(await selectedFrame(), 'Imported room copy', 'undo restores the selection');
    await page.locator('#film .frame[aria-selected=true]').focus();
    await page.keyboard.press('Control+z');
    assert.deepEqual(await frames(), ['When idle', 'Imported room', 'Imported room copy', 'QR code'], 'Ctrl+Z undoes the move');
    await page.keyboard.press('Control+Shift+z');
    assert.deepEqual(await frames(), ['When idle', 'Imported room copy', 'Imported room', 'QR code'], 'Ctrl+Shift+Z redoes it');
    // Rename by clicking the title; the page menu moves it and makes it link-only.
    await page.getByRole('button', {name: 'Page title: Imported room copy. Rename'}).click();
    await page.getByLabel('Page title').fill('Den'); await page.getByLabel('Page title').press('Enter');
    await page.locator('#film').getByRole('option', {name: 'Den', exact: true}).waitFor();
    await page.getByRole('button', {name: 'Page actions'}).click();
    assert.equal(await page.getByRole('menuitem', {name: /Move earlier/}).isDisabled(), true);
    await page.getByRole('menuitem', {name: /Move later/}).click();
    assert.deepEqual(await frames(), ['When idle', 'Imported room', 'Den', 'QR code']);
    await page.getByRole('button', {name: 'Page actions'}).click();
    await page.keyboard.press('Escape');
    await page.locator('#popup').waitFor({state: 'detached'});
    // Edit as YAML: every option of the page, applied as one edit.
    await page.getByRole('button', {name: 'Page actions'}).click();
    await page.getByRole('menuitem', {name: 'Edit as YAML'}).click();
    await page.waitForFunction(() => document.getElementById('page-yaml').value.includes('title: Den'));
    await page.locator('#page-yaml').fill('type: cardQR\ntitle: Den\nqrCode: hello\n');
    await page.getByRole('button', {name: 'Apply to draft'}).click();
    await page.locator('#page-yaml-dialog').waitFor({state: 'hidden'});
    assert.deepEqual(await page.evaluate(() => config.nspanels.lounge.cards[1]), {type: 'cardQR', title: 'Den', qrCode: 'hello'});
    await page.getByRole('button', {name: 'Page actions'}).click();
    await page.getByRole('menuitem', {name: 'Edit as YAML'}).click();
    await page.locator('#page-yaml').fill('title: no type\n');
    await page.getByRole('button', {name: 'Apply to draft'}).click();
    await page.getByText('A page needs a type').waitFor();
    await page.getByRole('button', {name: 'Cancel'}).and(page.locator('#page-yaml-cancel')).click();
    // Drag a page into the link-only group and back.
    const dragTo = async (from, to, after) => {
      const a = await page.locator('#film').getByRole('option', {name: from, exact: true}).boundingBox(), b = await page.locator('#film').getByRole('option', {name: to, exact: true}).boundingBox();
      await page.mouse.move(a.x + a.width / 2, a.y + a.height / 2); await page.mouse.down();
      await page.mouse.move(b.x + b.width * (after ? 0.85 : 0.15), b.y + b.height / 2, {steps: 8}); await page.mouse.up();
    };
    await dragTo('Den', 'QR code', true);
    assert.deepEqual(await page.evaluate(() => config.nspanels.lounge.hiddenCards.map(c => c.title)), ['QR code', 'Den']);
    await dragTo('Den', 'Imported room', false);
    assert.deepEqual(await frames(), ['When idle', 'Den', 'Imported room', 'QR code']);
    // Scrolling folds the strip into one row; undo everything back to the saved file.
    await page.setViewportSize({width:1360,height:600});
    await page.evaluate(() => { document.body.style.minHeight = '3000px'; scrollTo(0, 400); });
    await page.locator('#filmstrip.compact').waitFor();
    assert((await page.locator('#filmstrip').boundingBox()).height <= 60, 'compact strip is one row');
    await page.screenshot({path: dir + '/filmstrip-compact.png'});
    await page.evaluate(() => { scrollTo(0, 0); document.body.style.minHeight = ''; });
    await page.setViewportSize({width:1360,height:1000});
    await page.evaluate(() => { while (dirty) { const before = draftJson(); undo(); if (draftJson() === before) break; } });
    await page.locator('#status', {hasText: 'All changes applied'}).waitFor();
    previewReply = plainPreview;
    // Entity picker: search by name, keyboard select, domain filter and plain-text fallback.
    await page.setViewportSize({width:1360,height:1000});
    await page.evaluate(() => { window.pickedValue = null; document.body.append(EntityPicker.create({value: '', domains: ['light'], label: 'Test entity', onChange: v => { window.pickedValue = v; }})); });
    const picker = page.getByRole('combobox', {name: 'Test entity'});
    await picker.fill('lamp');
    await page.locator('.picker-option', {hasText: /Desk Lamp/}).waitFor();
    assert.equal(await page.locator('.picker-option').count(), 1);
    await picker.press('Enter');
    assert.equal(await page.evaluate(() => window.pickedValue), 'light.desk_lamp');
    assert.equal(await picker.inputValue(), 'light.desk_lamp');
    await picker.fill('hall');
    assert.equal(await page.locator('.picker-option').count(), 0);
    await page.getByLabel('Show all entities').check();
    await page.locator('.picker-option', {hasText: /Hall thermostat/}).waitFor();
    entityReply = {status: 503, body: {error: 'down'}};
    // A screen not heard from since the add-on started gets a grey dot on its tab.
    statusReply = {panels: {}};
    await page.reload(); await loaded();
    await page.locator('.tab[data-panel=name_of_your_panel] .off').waitFor();
    await page.getByText('Not heard from since the add-on started').waitFor();
    await page.evaluate(() => { window.pickedValue = null; document.body.append(EntityPicker.create({value: '', onChange: v => { window.pickedValue = v; }, label: 'Fallback entity'})); });
    const plain = page.getByRole('combobox', {name: 'Fallback entity'});
    await plain.fill('sensor.typed_by_hand'); await plain.press('Tab');
    assert.equal(await page.locator('.picker-option').count(), 0);
    assert.equal(await page.evaluate(() => window.pickedValue), 'sensor.typed_by_hand');
    // Closing the gallery while it is still loading must not leave the + button stuck.
    thumbDelay = 1500;
    statusReply = {panels: {name_of_your_panel: {heardSecondsAgo: 5, device: {device: 'nightstand-screen', firmware: 'v1', screen: '800x480', board: '', caps: ['cardData', 'touch']}}}};
    await page.reload(); await loaded();
    // The settings sheet lists what the device announced, including its capabilities.
    await settings();
    assert.deepEqual(await page.locator('#settings-sheet .caps .pill').allInnerTexts(), ['cardData', 'touch']);
    await page.locator('#settings-sheet dd', {hasText: 'nightstand-screen v1'}).waitFor();
    await closeSettings();
    await page.getByRole('button',{name:'Add page',exact:true}).click();
    await page.locator('#card-gallery').waitFor();
    await page.keyboard.press('Escape');
    await page.locator('#card-gallery').waitFor({state:'hidden'});
    await page.getByRole('button',{name:'Add page',exact:true}).and(page.locator(':enabled')).waitFor({timeout: 1000});
    thumbDelay = 0;
    // Live preview pane: beside the editor on wide screens, below it on narrow ones, tracks the selected card.
    await page.setViewportSize({width:1360,height:1000});
    await page.locator('#preview-pane .pv-screen').waitFor();
    await page.locator('#film').getByRole('option',{name:'Test Entities Card',exact:true}).click();
    await page.locator('#preview-pane .pv-screen', {hasText: 'Ceiling'}).waitFor();
    const editorBox = await page.locator('#visual').boundingBox(), paneBox = await page.locator('#preview-pane').boundingBox();
    assert(paneBox.x >= editorBox.x + editorBox.width - 1, 'pane is to the right of the editor');
    await page.screenshot({path: dir + '/final-desktop.png'});
    // Each panel model is drawn with its own layout: screen size, rows and grid cells come from that model's HMI pages.
    const nav = ['button', 'nav.prev', '', '65535', '', '', 'button', 'nav.next', '', '65535', '', ''];
    const names = ['Ceiling', 'Lamp', 'Fan', 'Porch', 'Desk', 'Hall', 'Garage', 'Patio', 'Attic'];
    const rows = n => names.slice(0, n).flatMap((name, i) => ['light', `light.l${i}`, i % 2 ? '' : '', i % 2 ? '17299' : '65222', name, i % 2 ? '0' : '1']);
    const modelIcons = {'': 'lightbulb', '': 'lightbulb-outline', '': 'arrow-left-bold', '': 'arrow-right-bold'};
    const showModel = async (model, type, count) => {
      previewReply = {status: 200, body: {...previewReply.body, model, icons: modelIcons,
        cards: [{iid: 'i', type, title: 'Lights', hidden: false, index: 0, commands: [['entityUpd', `Rooms ${model} ${type}`, ...nav, ...rows(count)].join('~')]}]}};
      await page.getByRole('button',{name:'Refresh preview',exact:true}).click();
      await page.locator(`#preview-pane .pv-stage[data-model="${['xx', 'custom'].includes(model) ? 'eu' : model}"]`).waitFor();
      await page.locator('#preview-pane .pv-screen', {hasText: `Rooms ${model} ${type}`}).waitFor();
      return page.evaluate(() => {
        const screen = document.querySelector('#preview-pane .pv-screen'), box = screen.getBoundingClientRect();
        const notes = [...document.querySelectorAll('#preview-pane .pv-note')].map(n => n.textContent);
        return {width: screen.style.width, height: screen.style.height, shownWidth: box.width,
          rows: screen.querySelectorAll('[data-name^="tEntity"]').length, cells: screen.querySelectorAll('[data-name^="bEntity"]').length,
          overflow: !!document.querySelector('#preview-pane .pv-overflow'), notes};
      });
    };
    const expected = {
      'eu': {size: ['480px', '320px'], rows: 4, grid: 6, grid2: 8},
      'us-l': {size: ['480px', '320px'], rows: 4, grid: 6, grid2: 8},
      'us-p': {size: ['320px', '480px'], rows: 6, grid: 6, grid2: 9},
    };
    for (const [model, want] of Object.entries(expected)) {
      let shown = await showModel(model, 'cardEntities', 6);
      assert.deepEqual([shown.width, shown.height], want.size, model);
      assert.equal(shown.rows, want.rows, `${model} entity rows`);
      assert.equal(shown.overflow, want.rows < 6, `${model} overflow note`);
      assert(shown.shownWidth <= 360 + 0.5, `${model} screen fits the side pane (${shown.shownWidth}px)`);
      assert(shown.notes.some(n => n.includes(`(${model})`)), `${model} named in the note`);
      await page.locator('#preview-pane').screenshot({path: `${dir}/preview-${model}-entities.png`});
      shown = await showModel(model, 'cardGrid', 6);
      assert.equal(shown.cells, want.grid, `${model} grid cells`);
      await page.locator('#preview-pane').screenshot({path: `${dir}/preview-${model}-grid.png`});
      shown = await showModel(model, 'cardGrid2', 9);
      assert.equal(shown.cells, want.grid2, `${model} grid2 cells`);
      assert.equal(shown.overflow, want.grid2 < 9, `${model} grid2 overflow note`);
      await page.locator('#preview-pane').screenshot({path: `${dir}/preview-${model}-grid2.png`});
    }
    // Thermostat (cardThermo) on each model, with one set point and with a high/low pair. Fields as the add-on sends them.
    const modes = [['', '11487', '1', 'cool'], ['', '64512', '0', 'heat'], ['', '35921', '0', 'off']];
    const thermo = (title, second) => ['entityUpd', title, ...nav, 'iid.t', '71 °F', '680', 'Cooling\r\n(Cool)', '600', '860', '10',
      ...[...modes, ...Array(5).fill(['', '', '', ''])].flat(), 'Currently', 'State', 'Operation', '', second, ''].join('~');
    for (const model of Object.keys(expected)) {
      for (const second of ['', '640']) {
        const title = `Climate ${model}${second ? ' high/low' : ''}`;
        previewReply = {status: 200, body: {...previewReply.body, model, icons: {'': 'snowflake', '': 'fire', '': 'power'},
          cards: [{iid: 'i', type: 'cardThermo', title, hidden: false, index: 0, commands: [thermo(title, second)]}]}};
        await page.getByRole('button',{name:'Refresh preview',exact:true}).click();
        await page.locator('#preview-pane .pv-screen', {hasText: title}).waitFor();
        const shown = await page.evaluate(() => {
          const s = document.querySelector('#preview-pane .pv-screen'), text = name => s.querySelector(`[data-name="${name}"]`)?.textContent ?? null;
          return {size: [s.style.width, s.style.height], current: text('tCurTemp'), label: text('tCurTempLbl'), status: text('tStatus'),
            target: text('xTempDest'), high: text('xTempDest1'), low: text('xTempDest2'),
            up: [...(text('btUp') ?? text('btUp1') ?? '')].map(c => c.codePointAt(0).toString(16)),
            modes: [...s.querySelectorAll('[data-name^="bt"].pv-active')].map(n => n.dataset.name),
            modeCount: s.querySelectorAll('[data-name^="bt"].mdi').length, detail: !!s.querySelector('[data-name="btDetail"]'),
            notDrawn: document.querySelector('#preview-pane').textContent.includes('not drawn')};
        });
        assert.deepEqual(shown.size, expected[model].size, `${model} thermostat size`);
        assert.deepEqual([shown.current, shown.label, shown.status], ['71 °F', 'Currently', 'Cooling\n(Cool)'], model);
        if (second) assert.deepEqual([shown.target, shown.high, shown.low], [null, '68.0', '64.0'], `${model} high/low`);
        else assert.deepEqual([shown.target, shown.high, shown.low], ['68.0', null, null], `${model} one set point`);
        assert.deepEqual(shown.up, ['f0143'], `${model} up button is mdi chevron-up`);
        assert.deepEqual([shown.modes, shown.modeCount, shown.detail, shown.notDrawn], [['bt0'], 3, true, false], model);
        await page.locator('#preview-pane').screenshot({path: `${dir}/preview-${model}-thermo${second ? '-highlow' : ''}.png`});
      }
    }
    // Screensaver on each model: clock, date and weather placed by that model's screensaver page.
    // A selection change schedules its own preview request: let it land before the next refresh.
    await Promise.all([page.waitForResponse('**/api/preview'), page.locator('#film').getByRole('option',{name:'When idle',exact:true}).click()]);
    for (const [model, want] of Object.entries(expected)) {
      previewReply = {status: 200, body: {...previewReply.body, model, time: '06:11', date: `Thursday ${model}`, icons: {'': 'weather-rainy'},
        screensaver: {type: 'screensaver', commands: ['weatherUpdate~text~iid.w~~25375~Home~54°F', 'statusUpdate~~~~~~']}}};
      await page.getByRole('button',{name:'Refresh preview',exact:true}).click();
      await page.locator('#preview-pane .pv-screen', {hasText: `Thursday ${model}`}).waitFor();
      const saver = await page.evaluate(() => { const s = document.querySelector('#preview-pane .pv-screen');
        return {size: [s.style.width, s.style.height], time: s.querySelector('[data-name="tTime"]')?.textContent,
          weather: s.querySelector('[data-name="tMainText"]')?.textContent}; });
      assert.deepEqual(saver, {size: want.size, time: '06:11', weather: '54°F'}, model);
      await page.locator('#preview-pane').screenshot({path: `${dir}/preview-${model}-screensaver.png`});
    }
    await Promise.all([page.waitForResponse('**/api/preview'), page.locator('#film').getByRole('option',{name:'Test Entities Card',exact:true}).click()]);
    const unknown = await showModel('xx', 'cardEntities', 4);
    assert.deepEqual([unknown.width, unknown.height], ['480px', '320px']);
    assert(unknown.notes.some(n => n.includes('Unknown panel model "xx"') && n.includes('EU')), unknown.notes.join(' | '));
    await page.locator('#preview-pane').screenshot({path: `${dir}/preview-unknown-model.png`});
    // model custom (own firmware): the firmware's own UI code draws the page (frontend/nightstand, WebAssembly),
    // at the board's real size, from the same commands; the device's announce picks the board.
    const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==', 'base64');
    let shots = 0;
    await page.route('**/api/screenshot*', route => { shots += 1; return route.fulfill({contentType: 'image/png', body: PNG}); });
    const customCard = ['entityUpd', 'Custom grid', ...nav, ...rows(4)].join('~');
    const showCustom = async (device, access, width) => {
      previewReply = {status: 200, body: {...previewReply.body, model: 'custom', device, access,
        setup: ['dimmode~10~100~6371~~0', 'time~9:41 PM~', 'date~Monday'],
        cards: [{iid: 'i', type: 'cardGrid', title: 'Custom grid', hidden: false, index: 0, commands: [customCard]}]}};
      await page.locator('#preview-pane .pv-bar').evaluate(bar => { bar.dataset.old = '1'; });
      await page.getByRole('button',{name:'Refresh preview',exact:true}).click();
      await page.waitForFunction(w => { const c = document.querySelector('#preview-pane nspanel-screen-preview canvas');
        return !document.querySelector('#preview-pane .pv-bar[data-old]') && document.querySelector('#preview-pane .pv-board') &&
          c && c.width === w && document.querySelector('#preview-pane .nsp-caption')?.textContent.includes(`${w}\u00d7`); }, width);
      return page.evaluate(() => {
        const view = document.querySelector('#preview-pane nspanel-screen-preview'), canvas = view.querySelector('canvas');
        const px = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
        const colours = new Set(); for (let i = 0; i < px.length; i += 4 * 97) colours.add(px[i] << 16 | px[i + 1] << 8 | px[i + 2]);
        return {size: [canvas.width, canvas.height], board: document.querySelector('#preview-pane .pv-board select').value,
          colours: colours.size, shownWidth: canvas.getBoundingClientRect().width, lint: view.lint,
          compare: !!view.querySelector('.nsp-compare'), notes: [...document.querySelectorAll('#preview-pane .pv-note')].map(n => n.textContent)};
      });
    };
    let custom = await showCustom({device: 'nightstand-screen', firmware: 'v1', screen: '1024x600', board: '', caps: ['cardData']},
      {board: null, screenshot: true}, 1024);
    assert.deepEqual([custom.size, custom.board], [[1024, 600], 'waveshare-7b'], JSON.stringify(custom));
    assert(custom.colours > 4, 'the page is drawn, not a blank canvas');
    assert(custom.shownWidth <= 400, `scaled into the pane (${custom.shownWidth}px)`);
    assert.deepEqual(custom.lint, []);
    assert(custom.notes.some(n => n.includes('only board with the device') && n.includes('nightstand-screen v1 1024x600')), custom.notes.join(' | '));
    await page.locator('#preview-pane').screenshot({path: `${dir}/preview-custom-7b.png`});
    await page.getByRole('button',{name:'Compare with live screen',exact:true}).click();
    await page.locator('#preview-pane .nsp-live img[src^="blob:"]').waitFor();
    assert.equal(shots, 1);
    assert.match(await page.locator('#preview-pane .nsp-live figcaption').innerText(), /^Live screen, /);
    // A tap on the drawing is a tap on the panel: the element reports what the panel would send.
    const sent = page.evaluate(() => new Promise(resolve => document.querySelector('#preview-pane nspanel-screen-preview')
      .addEventListener('panel-event', e => resolve(e.detail.events), {once: true})));
    const canvasBox = await page.locator('#preview-pane nspanel-screen-preview canvas').boundingBox();
    await page.mouse.click(canvasBox.x + canvasBox.width * 0.05, canvasBox.y + canvasBox.height * 0.07);  // top-left nav tile
    assert.deepEqual(await sent, ['event,buttonPress2,nav.prev,button']);
    // 800x480 is two boards: a guess until picked; the pick is kept; panel_devices.yaml and the device's board= win.
    custom = await showCustom({device: 'nightstand-screen', firmware: 'v1', screen: '800x480', board: '', caps: []}, {board: null, screenshot: false}, 800);
    assert.deepEqual([custom.size, custom.board, custom.compare], [[800, 480], 'sunton-4.3', false]);
    assert(custom.notes.some(n => n.includes('a guess for a 800x480 screen')), custom.notes.join(' | '));
    assert(custom.notes.some(n => n.includes('panel_devices.yaml')), 'says how to set up the comparison');
    await page.locator('#preview-pane .pv-board select').selectOption('crowpanel-7');
    await page.waitForFunction(() => document.querySelector('#preview-pane .pv-note')?.textContent.includes('picked here'));
    custom = await showCustom({device: 'nightstand-screen', screen: '800x480', board: '', caps: []}, {board: null, screenshot: false}, 800);
    assert.equal(custom.board, 'crowpanel-7');
    custom = await showCustom({device: 'nightstand-screen', screen: '800x480', board: '', caps: []}, {board: 'sunton-4.3', screenshot: false}, 800);
    assert.equal(custom.board, 'sunton-4.3');
    custom = await showCustom({device: 'nightstand-screen', screen: '1024x600', board: 'waveshare-7b', caps: []}, {board: 'sunton-4.3', screenshot: false}, 1024);
    assert.deepEqual([custom.size, custom.board], [[1024, 600], 'waveshare-7b']);
    custom = await showCustom(null, {board: null, screenshot: false}, 800);
    assert(custom.notes.some(n => n.includes('has not announced itself')), custom.notes.join(' | '));
    await page.locator('#preview-pane').screenshot({path: `${dir}/preview-custom-crowpanel.png`});
    // Pages the screen can't draw, asked of the firmware's own UI code and the device's capabilities (no list of
    // page types in the editor): the preview, the strip and the editor say so instead of showing another page.
    const support = (result, selection) => page.evaluate(([r, s]) => NSPreview.support(r, s).then(p => p && p.state), [result, selection]);
    const shownPanel = await page.evaluate(() => selected);
    const customResult = (cards, screensaver, caps = ['cardData', 'touch']) => ({model: 'custom', panel: shownPanel, device: {device: 'nightstand-screen', firmware: 'v1', screen: '800x480', board: 'sunton-4.3', caps},
      access: {}, setup: ['dimmode~10~100~6371~~0', 'time~9:41~', 'date~Monday'], cards, screensaver});
    const card = (type, commands) => ({iid: 'i', type, title: type, hidden: false, index: 0, commands});
    const first = {key: 'cards', index: 0};
    assert.equal(await support(customResult([card('cardGrid', [customCard])], {}), first), null, 'a grid is drawn');
    assert.equal(await support(customResult([card('cardMedia', [customCard])], {}), first), 'unsupported', 'media: the firmware says not supported');
    assert.equal(await support(customResult([], {type: 'screensaver', commands: ['weatherUpdate~~~~~~']}), 'saver'), null);
    assert.equal(await support(customResult([], {type: 'screensaver2', commands: ['weatherUpdate~~~~~~']}), 'saver'), 'stale', 'screensaver2 keeps the old page');
    assert.equal(await support(customResult([card('cardData', [])], {}, ['touch']), first), 'nocap', 'no cardData capability announced');
    assert.equal(await support({...customResult([card('cardData', [])], {}), model: 'eu', device: null}, first), 'nocap', 'NSPanels have no data page');
    await page.evaluate(() => { (config.nspanels[selected].screensaver ||= {}).type = 'screensaver2'; changed(); render(); });
    previewReply = {status: 200, body: {...previewReply.body, ...customResult([{...card('cardGrid', [customCard]), title: 'Custom grid'}], {type: 'screensaver2', commands: ['weatherUpdate~~~~~~']})}};
    await Promise.all([page.waitForResponse('**/api/preview'), page.locator('#film').getByRole('option',{name:'When idle',exact:true}).click()]);
    await page.locator('#preview-pane .pv-cant', {hasText: 'screensaver2'}).waitFor();
    assert.equal(await page.locator('#preview-pane nspanel-screen-preview').count(), 0, 'no stale page in the preview');
    await page.locator('#cant-draw', {hasText: /can't draw the .screensaver2. screensaver/}).waitFor();
    await page.locator('#film .frame.cant', {hasText: 'When idle'}).waitFor();
    await page.waitForFunction(() => [...document.querySelectorAll('#saver-style option')].some(o => o.textContent === 'screensaver2 (not on this screen)'));
    assert.equal(await page.locator('#saver-style option[value=screensaver]').evaluate(o => o.disabled), false, 'screensaver can be drawn');
    await page.locator('#preview-pane').screenshot({path: `${dir}/preview-cant-draw.png`});
    await page.getByRole('button', {name: 'Use \u201cscreensaver\u201d'}).click();
    assert.equal(await page.evaluate(() => config.nspanels[selected].screensaver.type), 'screensaver');
    await page.locator('#cant-draw .banner').waitFor({state: 'detached'});
    await page.keyboard.press('Control+z');
    assert.equal(await page.evaluate(() => config.nspanels[selected].screensaver.type), 'screensaver2', 'the fix is one undoable edit');
    await page.evaluate(() => { delete config.nspanels[selected].screensaver.type; render(); });
    // model custom (own firmware): no TFT updates or Tasmota buttons, and the gallery offers Data cards.
    await settings();
    const modelSelect = page.locator('#settings-sheet').getByLabel('Panel model'), firstModel = await modelSelect.inputValue();
    assert.deepEqual(await modelSelect.locator('option').evaluateAll(o => o.map(x => x.value)), ['eu', 'us-p', 'us-l', 'custom']);
    await modelSelect.selectOption('custom');
    await page.getByLabel('TFT firmware updates').waitFor({state: 'detached'});
    assert.equal(await page.locator('#settings-sheet details.panel-buttons').count(), 0, 'no buttons for custom');
    await closeSettings();
    await page.getByRole('button', {name: 'Add page'}).click();
    await page.locator('.gallery-tile', {hasText: 'Data (custom firmware)'}).waitFor();
    await page.locator('#gallery-cancel').click();
    await settings();
    await modelSelect.selectOption(firstModel);
    await page.getByLabel('TFT firmware updates').waitFor();
    assert(await page.locator('#settings-sheet details.panel-buttons').isVisible(), 'buttons back for an NSPanel model');
    await closeSettings();
    entityReply = goodEntities;
    await page.evaluate(async () => { await EntityPicker.loadEntities(true); await loadEntityInfo(); });
    // cardData, edited visually: layout pictures with numbered places, numbered section cards, item rows that open
    // in place (thresholds, sparkline), alert rules, and sections added, moved and removed (with Undo).
    await page.evaluate(() => {
      config.nspanels.labwall = {model: 'custom', cards: [{type: 'cardData', title: 'Servers', layout: 'top-bottom', sections: [
        {type: 'stats', columns: 4, entities: [{entity: 'light.desk_lamp', name: 'UPS load', thresholds: {warning: 60, critical: 85}}]},
        {type: 'status', title: 'Services', entities: [{entity: 'light.ceiling'}]},
        {type: 'alerts', title: 'Problems', rules: [{entity: 'light.desk_lamp', state: 'on', severity: 'serious', title: 'Nightly backup failed'}]}]}]};
      selected = 'labwall'; selectedCard = {key: 'cards', index: 0}; changed(); render();
    });
    const labwall = () => page.evaluate(() => JSON.parse(JSON.stringify(config.nspanels.labwall.cards[0])));
    const before = await labwall();
    await page.getByRole('radiogroup', {name: 'Layout'}).waitFor();
    assert.deepEqual(await labwall(), before, 'opening a data page changes nothing');
    assert.equal(await page.getByRole('radio', {name: /^Top and bottom/}).getAttribute('aria-checked'), 'true');
    assert.deepEqual(await page.locator('.dsec .num').allInnerTexts(), ['1', '2', '3']);
    assert.deepEqual(await page.locator('.dsec h4').allInnerTexts(), ['Stat tiles', 'Services', 'Problems']);
    await page.getByRole('radio', {name: /^Grid/}).click();
    assert.equal((await labwall()).layout, 'grid');
    assert.deepEqual(await page.locator('.layout-tile.on .lpic span:not(.vacant)').allInnerTexts(), ['1', '2', '3'], 'the grid picture numbers the three sections');
    assert.equal(await page.locator('.layout-tile.on .lpic span.vacant').count(), 1);
    // An item: its row, then its options in place.
    const statsRow = page.locator('.dsec').first().locator('.erow', {hasText: 'UPS load'});
    await statsRow.locator('.estate', {hasText: 'on'}).waitFor();
    await statsRow.locator('.eline').click();
    await page.locator('.dsec').first().getByLabel('Critical').fill('90'); await page.locator('.dsec').first().getByLabel('Critical').press('Tab');
    await page.locator('.dsec').first().getByLabel('Bad when low').check();
    await page.locator('.dsec').first().getByLabel('Sparkline').selectOption({label: 'Last 7 days'});
    let item = (await labwall()).sections[0].entities[0];
    assert.deepEqual([item.thresholds, item.trend], [{warning: 60, critical: 90, below: true}, '7d']);
    // Alert rules: the row says when it is active; a new rule comes from the inline search.
    const rules = page.locator('.dsec').nth(2);
    await rules.locator('.erow', {hasText: 'Nightly backup failed'}).locator('.estate', {hasText: 'Active now'}).waitFor();
    await rules.getByRole('button', {name: 'Add rule', exact: true}).click();
    const ruleSearch = rules.getByRole('combobox', {name: 'Search entities to add'});
    await ruleSearch.fill('ceiling'); await rules.locator('.picker-option', {hasText: 'Ceiling'}).waitFor(); await ruleSearch.press('Enter');
    assert.deepEqual((await labwall()).sections[2].rules[1], {entity: 'light.ceiling'});
    await page.keyboard.press('Escape');
    // Sections: move, add (up to four), remove with Undo.
    await page.getByRole('button', {name: 'Section 2 actions'}).click();
    await page.getByRole('menuitem', {name: 'Move earlier'}).click();
    assert.deepEqual((await labwall()).sections.map(x => x.type), ['status', 'stats', 'alerts']);
    await page.getByRole('button', {name: 'Add section'}).click();
    await page.getByRole('menuitem', {name: 'Trend'}).click();
    assert.deepEqual((await labwall()).sections[3], {type: 'trend', entity: ''});
    assert.equal(await page.getByRole('button', {name: 'Add section'}).isDisabled(), true, 'at most four sections');
    await page.getByRole('button', {name: 'Section 4 actions'}).click();
    await page.getByRole('menuitem', {name: 'Remove section'}).click();
    assert.equal((await labwall()).sections.length, 3);
    await page.locator('#toast').getByRole('button', {name: 'Undo'}).click();
    assert.equal((await labwall()).sections.length, 4, 'Undo brings the section back');
    await page.evaluate(() => { delete config.nspanels.labwall; selected = Object.keys(config.nspanels)[0]; selectedCard = 'saver'; changed(); render(); });
    // Narrow: no preview column; the Preview button opens it as a bottom sheet, Escape closes it.
    await page.setViewportSize({width:390,height:844});
    assert.equal(await page.locator('#preview-pane').isVisible(), false, 'no preview column when narrow');
    await page.getByRole('button', {name: 'Preview', exact: true}).click();
    await page.locator('#preview-pane.sheeted').waitFor();
    assert(await page.locator('#preview-pane').isVisible());
    await page.screenshot({path: dir + '/narrow-preview.png'});
    await page.keyboard.press('Escape');
    await page.locator('#preview-pane.sheeted').waitFor({state: 'detached'});
    assert(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth));
    await page.setViewportSize({width:1360,height:1000});
    previewReply = {status: 503, body: {error: 'service down'}};
    await page.getByRole('button',{name:'Refresh preview',exact:true}).click();
    await page.getByText('Preview unavailable: service down').waitFor();
    await page.getByLabel('Locale', {exact:false}).count();  // editing still works while the preview is down
    await menu('Edit all as YAML');
    await page.locator('#preview-pane').waitFor({state:'hidden'});
    assert.deepEqual(errors,[]);
    console.log('Screenshots: ' + dir);
    console.log('Browser smoke passed: entity rows (state, missing entity, open in place, inline search, places), screen YAML, load (first page), screen tabs, filmstrip (thumbnails, keys, page menu, drag, compact, undo/redo), save states, unchanged save keeps the file, save errors, Ctrl+S, edit, save, backup, AppDaemon import, merge, visual editor, screen settings sheet, per-model preview (eu, us-l, us-p, custom) incl. thermostat, notices for pages a screen cannot draw (stale, not supported, no capability) and the fix, When idle choices, visual cardData editor (layout pictures, sections, items, thresholds, rules), model custom settings, mobile layout; no page errors.');
  } finally {if(browser) await browser.close(); server.kill();}
})().catch(e=>{console.error(e);process.exitCode=1;});
