// The redesigned page in a real browser: every view, against a running service
// with AUTH_MODE=none (and a node account of its own — saving writes the
// dashboard's secrets.yaml):
//   NODES_URL=http://127.0.0.1:8098 CHROMIUM_PATH=<chrome> [REAL_MAC=aabbccddee01] node tests/e2e/app_e2e.mjs
// It saves e2e-app.yaml (for a made-up MAC) and retires it at the end (to the
// dashboard's archive). It never switches an entity.
import { chromium } from 'playwright';
const BASE = (process.env.NODES_URL || 'http://127.0.0.1:8098') + '/nodes/';
const REAL = process.env.REAL_MAC || '';
const b = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
const p = await b.newPage({ viewport: { width: 1280, height: 900 } });
const errs = [];
p.on('pageerror', e => errs.push('pageerror: ' + e.message));
p.on('console', m => { if (m.type() === 'error' && !/status of 409/.test(m.text())) errs.push('console: ' + m.text()); });
// the page has its own dialogs (static/ui.js): a native one is a regression
let natives = 0;
p.on('dialog', d => { natives++; d.accept(); });
// every DELETE must go to the resource of the view it was clicked in (a listener
// left on a shared container once sent a click in one view to another's handler)
const deletes = [];
p.on('request', r => { if (r.method() === 'DELETE') deletes.push(new URL(r.url()).pathname); });
p.on('response', r => { if (r.status() >= 400 && r.status() !== 409) console.log('HTTP', r.status(), r.request().method(), r.url()); });
let ok = 0, bad = 0;
const check = (c, what) => { if (c) ok++; else { bad++; console.log('FAIL', what); } };
const shot = name => p.screenshot({ path: `${process.env.SHOTS || '.'}/${name}.png`, fullPage: true });

// ── Nodes ──
// a fresh copy sees the real node from the broker's retained announcement,
// which says who it is but not that it is alive: online only at its next
// announcement (every minute)
if (REAL) {
  for (let i = 0; i < 75; i++) {
    const r = await (await fetch(BASE + 'api/nodes')).json().catch(() => ({ nodes: [] }));
    if ((r.nodes || []).some(n => n.mac === REAL && n.online)) break;
    await new Promise(res => setTimeout(res, 1000));
  }
}
await p.goto(BASE);
await p.waitForSelector('.pills .pill');
await p.waitForFunction(() => /live/.test(document.querySelector('#pills').textContent), null, { timeout: 15000 });
check(true, 'the live stream is up');
check(await p.locator('nav.tabs a.on').textContent().then(t => /Nodes/.test(t)), 'Nodes is the current tab');
check(await p.locator('#chips .chip').count() === 6, 'six filters');
// help: the "?" opens this page's doc, a link in it opens another, Escape closes it
await p.click('#btn-help');
await p.waitForFunction(() => /What you need/.test((document.querySelector('#help-body') || {}).textContent || ''));
check(true, 'the ? opens the first steps');
await p.click('#help .help-head a[data-doc="glossary.md"]');
await p.waitForFunction(() => /Glossary/.test((document.querySelector('#help-body h2') || {}).textContent || ''));
check(await p.locator('#help-body table tr').count() > 20, 'the glossary renders, as a table');
await p.keyboard.press('Escape');
check(await p.locator('#help').isHidden(), 'Escape closes the help');
if (REAL) {
  await p.waitForSelector(`tr[data-mac="${REAL}"]`, { timeout: 15000 });
  check(true, 'the real node is in the list');
  await p.fill('#q', 'zzz-no-such-node');
  check(await p.locator('tr[data-mac]').count() === 0, 'search filters out');
  await p.fill('#q', REAL.slice(0, 6));
  check(await p.locator(`tr[data-mac="${REAL}"]`).count() === 1, 'search by MAC');
  await p.fill('#q', '');
  await p.click('.chip[data-f="offline"]');
  check(await p.locator(`tr[data-mac="${REAL}"]`).count() === 0, 'an online node is not under Offline');
  await p.click('.chip[data-f="all"]');
  await p.locator(`tr[data-mac="${REAL}"] input[data-sel]`).check();
  check(await p.locator('#bulk').isVisible(), 'selecting shows the bulk bar');
  // a staged update is explained before it starts; cancelled here: a test copy
  // may share the compiler with a real installation, so an update it sent would be real
  await p.click('#bulk [data-bulk="update"]');
  await p.waitForSelector('dialog.dlg[open]');
  check(/one at a time/i.test(await p.locator('dialog.dlg').textContent()), 'Update explains the staged update before it starts');
  await p.click('dialog.dlg #dlg-cancel');
  await p.click('#bulk [data-bulk="clear"]');
  await shot('01-nodes');
  // ── Node ──
  await p.locator(`tr[data-mac="${REAL}"] td.name`).click();
  await p.waitForSelector('#nh-name');
  check(location => true, '');
  check(await p.evaluate(() => location.hash).then(h => h.startsWith('#/node/')), 'a row opens the node at its own address');
  check(/online|offline/.test(await p.locator('#nh-status').textContent()), 'the node shows its status');
  await p.click('nav.subtabs a:has-text("Entities")');
  await p.waitForFunction(() => location.hash.endsWith('/entities'));
  const ent = await p.locator('.entity').count();
  console.log('entities:', ent);
  check(ent === 0 || await p.locator('.entity button[data-ent]').count() > 0, 'switches have their toggle (not pressed)');
  await shot('02-node-entities');
  // site and tags (this copy's own registry), then the list filters by them
  await p.click('nav.subtabs a:has-text("Actions")');
  await p.click('[data-act="rename"]');
  await p.waitForSelector('dialog.dlg[open]');
  await p.fill('dialog.dlg [data-field="site"]', 'E2E site');
  await p.fill('dialog.dlg [data-field="tags"]', 'e2e-tag, heating');
  await p.click('dialog.dlg #dlg-ok');
  await p.waitForFunction(() => /e2e-tag/.test(document.querySelector('#nh-sub').innerHTML));
  check(/E2E site/.test(await p.locator('#nh-sub').textContent()), 'the node shows its site and tags');
  for (const t of ['Configuration', 'Firmware', 'Log', 'In MBG', 'History', 'Actions', 'Overview']) {
    await p.click(`nav.subtabs a:has-text("${t}")`);
    await p.waitForTimeout(150);
    check((await p.locator('#pane').textContent()).trim().length > 0, `the ${t} tab shows something`);
  }
  // health on the overview: memory and the last day
  await p.waitForFunction(() => /The last day/.test(document.querySelector('#pane').textContent));
  check(/Memory/.test(await p.locator('#pane').textContent()), 'the overview shows the node\'s memory and its last day');
  await p.reload();
  await p.waitForSelector('#nh-name');
  check(true, 'a reload comes back to the same node');
  // the list filters by tag, then by site
  await p.goto(BASE);
  await p.waitForSelector('#tagchips [data-tag="e2e-tag"]');
  await p.click('#tagchips [data-tag="e2e-tag"]');
  check(await p.locator('tr[data-mac]').count() === 1 && await p.locator(`tr[data-mac="${REAL}"]`).count() === 1, 'a tag chip shows its nodes');
  await p.click('#tagchips [data-tag="e2e-tag"]');
  await p.selectOption('#site', 'E2E site');
  check(await p.locator(`tr[data-mac="${REAL}"]`).count() === 1, 'and the site choice');
  await p.selectOption('#site', '');
  await p.evaluate(m => fetch(`/nodes/api/nodes/${m}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' },
                                                         body: JSON.stringify({ site: '', tags: [] }) }), REAL);
}
// ── Boards ──
await p.goto(BASE + '#/boards');
await p.waitForSelector('a[href="#/boards/lilygo_t_relay_esp32"]');
check(await p.locator('tr:has-text("built-in"):not(:has-text("generic"))').count() >= 15, 'the built-in boards are listed');
check(/to check/.test(await p.locator('tr:has-text("KC868-A16v3")').textContent()), 'a board with disputed facts says how many to check');
check(/wifi\+ethernet/.test(await p.locator('tr:has-text("KC868-A16 (v1")').textContent()), 'and its network');
await p.click('a[href="#/boards/lilygo_t_relay_esp32"]');
await p.waitForSelector('table.pins');
check(await p.locator('table.pins tbody tr').count() === 35, 'the T-Relay shows every ESP32 pin');
check(/Relay 1/.test(await p.locator('body').textContent()), 'and what it wires');
await shot('03-board');
// ── Add a node ──
await p.goto(BASE + '#/add');
await p.waitForSelector('#flow li');
check(await p.locator('#flow li').count() === 5, 'the flow has five steps');
check(await p.locator('#family option').count() === 7, 'the chip families are offered');
await shot('04-add');
// ── a new configuration, saved, listed, retired ──
await p.goto(BASE + '#/config/new?mac=aabbccddeef0&family=esp32&board=lilygo_t_relay_esp32');
await p.waitForSelector('#wz-display');
await p.fill('#wz-display', 'E2E App');
check(await p.inputValue('#wz-name') === 'e2e-app', 'the network name follows the display name');
await p.click('#wz-start');
await p.waitForSelector('#wz-editor:not([hidden])');
check(await p.locator('#wz-io .io').count() === 5, 'the board\'s IO pre-filled');
await p.waitForFunction(() => /ready/.test(document.querySelector('#wz-verdict').textContent));
await p.click('#wz-save');
await p.waitForFunction(() => /saved as/.test(document.querySelector('#wz-state').textContent));
check(await p.evaluate(() => location.hash) === '#/config/e2e-app', 'saved: the configuration has its own address');
// a second version, then the versions list, a diff, the activity
await p.fill('#wz-friendly', 'E2E App v2');
await p.waitForFunction(() => /ready/.test(document.querySelector('#wz-verdict').textContent));
await p.click('#wz-save');
await p.waitForFunction(() => /saved as/.test(document.querySelector('#wz-state').textContent));
await p.waitForSelector('#wz-versions summary');
await p.click('#wz-versions summary');
check(await p.locator('#wz-versions button[data-diff]').count() === 1, 'two versions: one to diff with the current');
await p.click('#wz-versions button[data-diff]');
await p.waitForSelector('dialog#text-dialog[open]');
check(/E2E App v2/.test(await p.locator('dialog#text-dialog pre').textContent()), 'the diff shows the change');
await p.click('dialog#text-dialog [data-close]');
await shot('05-config');
await p.goto(BASE + '#/activity?kind=config.');
await p.waitForSelector('#ev tr');
check(await p.locator('#ev tr:has-text("e2e-app")').count() >= 2, 'Activity lists both saves');
await shot('07-activity');
// board profiles: export the T-Relay, import it under another id, delete it
const imported = await p.evaluate(async () => {
  const prof = await (await fetch('/nodes/api/boards/lilygo_t_relay_esp32/export')).json();
  prof.id = 'e2e_board'; prof.name = 'E2E board';
  const r = await fetch('/nodes/api/boards/import', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(prof) });
  return r.status;
});
check(imported === 200, 'a profile exported and imported under another id');
await p.goto(BASE + '#/boards');
await p.waitForSelector('button[data-del="e2e_board"]');
check(/custom/.test(await p.locator('tr:has-text("E2E board")').textContent()), 'listed as custom');
await p.click('button[data-del="e2e_board"]');
await p.click('dialog.dlg #dlg-ok');           // the page's own dialog (static/ui.js)
await p.waitForFunction(() => !document.querySelector('button[data-del="e2e_board"]'));
check(true, 'a custom profile deleted');
await p.goto(BASE + '#/configs');
await p.waitForSelector('a[href="#/config/e2e-app"]');
check(true, 'listed under Configurations');
// clone it for another node: opened in the wizard, not saved
await p.click('button[data-clone="e2e-app"]');
await p.waitForSelector('dialog.dlg[open]');
await p.fill('dialog.dlg [data-field="display"]', 'E2E clone');
await p.fill('dialog.dlg [data-field="mac"]', 'aa:bb:cc:dd:ee:f9');
await p.click('dialog.dlg #dlg-ok');
await p.waitForFunction(() => /a copy of e2e-app/.test((document.querySelector('#wz-state') || {}).textContent || ''));
const cloned = await p.waitForFunction(() => /mbg\/nodes\/aabbccddeef9/.test(document.querySelector('#wz-yaml').textContent), null, { timeout: 10000 })
  .then(() => true, () => false);
check(cloned && await p.locator('#wz-io .io').count() === 5, 'Clone opens the same IO for the other node');
await p.goto(BASE + '#/configs');
await p.waitForSelector('a[href="#/config/e2e-app"]');
check(await p.locator('a[href="#/config/e2e-clone"]').count() === 0, 'and saves nothing by itself');
await p.click('button[data-del="e2e-app"]');
await p.click('dialog.dlg #dlg-ok');           // the page's own dialog (static/ui.js)
await p.waitForFunction(() => !document.querySelector('a[href="#/config/e2e-app"]'));
check(true, 'retired (archived on the dashboard)');
await shot('06-configs');

// on a phone the fleet is cards: status and firmware in view without scrolling sideways
if (REAL) {
  const phone = await b.newPage({ viewport: { width: 390, height: 844 } });
  await phone.goto(BASE);
  await phone.waitForSelector(`tr[data-mac="${REAL}"]`, { timeout: 15000 });
  const card = await phone.evaluate(m => {
    const tr = document.querySelector(`tr[data-mac="${m}"]`);
    const fw = tr.querySelector('td[data-label="Firmware"]').getBoundingClientRect();
    return { display: getComputedStyle(tr).display, fwInView: fw.right <= window.innerWidth && fw.width > 0,
             wide: document.documentElement.scrollWidth > window.innerWidth + 1 };
  }, REAL);
  check(card.display === 'grid' && card.fwInView && !card.wide, 'a phone shows each node as a card: ' + JSON.stringify(card));
  await phone.close();
}
check(natives === 0, `no native alert/confirm/prompt (${natives})`);
check(JSON.stringify(deletes) === JSON.stringify(['/nodes/api/boards/e2e_board', '/nodes/api/specs/e2e-app']),
      'each delete went to its own resource: ' + deletes.join(', '));
console.log(errs.length ? errs : 'no js errors');
check(errs.length === 0, 'no js errors');
console.log(`${ok} passed, ${bad} failed`);
await b.close();
process.exit(bad ? 1 : 0);
