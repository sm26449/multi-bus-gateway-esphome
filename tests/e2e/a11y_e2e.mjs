// The interface in a real browser: dialogs and the help named and
// giving the focus back, the current tab, a new view taking the focus, unsaved
// work asked about, the board editor's JSON, contrast, the lost live
// connection, a node's own log stream, and (VIEWER_URL: a copy with
// AUTH_MODE=forward) the wizard read-only for a viewer.
//   NODES_URL=http://127.0.0.1:8098 CHROMIUM_PATH=<chrome> [REAL_MAC=<mac>] [VIEWER_URL=http://127.0.0.1:8097] node tests/e2e/a11y_e2e.mjs
// Nothing is saved; no command reaches a node.
import { chromium } from 'playwright';
const BASE = (process.env.NODES_URL || 'http://127.0.0.1:8098') + '/nodes/';
const REAL = process.env.REAL_MAC || '';
const b = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
const p = await b.newPage({ viewport: { width: 1280, height: 900 }, colorScheme: 'light' });
const errs = [];
p.on('pageerror', e => errs.push(e.message));
let ok = 0, bad = 0;
const check = (c, what) => { if (c) ok++; else { bad++; console.log('FAIL', what); } };
const focused = () => p.evaluate(() => { const a = document.activeElement; return a ? (a.id || a.tagName + (a.dataset.tab ? ':' + a.dataset.tab : '')) : ''; });

await p.goto(BASE);
await p.waitForSelector('nav.tabs a.on');

// ── the current tab, and a new view takes the focus ──
check(await p.getAttribute('nav.tabs a[data-tab="nodes"]', 'aria-current') === 'page', 'the current tab says so');
await p.click('nav.tabs a[data-tab="configs"]');
await p.waitForSelector('#view h2');
check(await p.getAttribute('nav.tabs a[data-tab="configs"]', 'aria-current') === 'page'
      && await p.getAttribute('nav.tabs a[data-tab="nodes"]', 'aria-current') === null, 'aria-current moves with the view');
check(await p.evaluate(() => document.activeElement && document.activeElement.closest('#view') !== null), 'the new view has the focus');

// ── a dialog: named by its heading, the focus back where it was ──
await p.goto(BASE + '#/config/new?mac=aabbccddeef7&family=esp32&board=lilygo_t_relay_esp32');
await p.waitForSelector('#wz-display');
await p.fill('#wz-display', 'a11y test'); await p.click('#wz-start');
await p.waitForSelector('#wz-editor:not([hidden])');
await p.focus('#wz-save-preset');
await p.keyboard.press('Enter');
await p.waitForSelector('dialog[open]');
check(await p.evaluate(() => { const d = document.querySelector('dialog[open]');
  const h = d && document.getElementById(d.getAttribute('aria-labelledby') || ''); return !!h && h.tagName === 'H2'; }), 'the dialog is named by its heading');
await p.keyboard.press('Escape');
await p.waitForSelector('dialog[open]', { state: 'detached' });
check(await focused() === 'wz-save-preset', 'Escape gives the focus back to the button that opened it');

// ── unsaved work is asked about ──
await p.fill('#wz-friendly', 'a11y test changed');
await p.click('nav.tabs a[data-tab="nodes"]');
await p.waitForSelector('dialog[open]');
check(/not saved/.test(await p.textContent('dialog[open]')), 'leaving unsaved changes asks first');
await p.click('dialog[open] #dlg-cancel');
await p.waitForTimeout(300);
check(/#\/config\//.test(p.url()) && await p.isVisible('#wz-editor'), 'Cancel stays with the changes');
await p.click('nav.tabs a[data-tab="nodes"]');
await p.waitForSelector('dialog[open]');
await p.click('dialog[open] #dlg-ok');
await p.waitForFunction(() => location.hash === '#/');
check(true, 'Leave goes');

// ── control names ──
await p.goto(BASE + '#/config/new?mac=aabbccddeef7&family=esp32&board=lilygo_t_relay_esp32');
await p.waitForSelector('#wz-display');
await p.fill('#wz-display', 'a11y test'); await p.click('#wz-start');
await p.waitForSelector('#wz-editor:not([hidden])');
const unnamed = await p.evaluate(() => [...document.querySelectorAll('#wz-io input, #wz-io select, #wz-io button')]
  .filter(x => !x.getAttribute('aria-label') && !x.closest('label') && !(x.textContent || '').trim() && !x.id).length);
check(unnamed === 0, `every wizard control has a name (${unnamed} without)`);

// ── the help: its heading takes the focus, Escape gives it back ──
await p.goto(BASE);
await p.waitForSelector('#btn-help');
await p.focus('#btn-help'); await p.keyboard.press('Enter');
await p.waitForSelector('#help:not([hidden])');
check(await focused() === 'help-title', 'the help takes the focus');
await p.keyboard.press('Escape');
check(await focused() === 'btn-help', 'closing the help gives the focus back');

// ── numbered lists keep their numbers ──
const ol = await p.evaluate(async () => (await import('/nodes/static/ui.js')).markdown('1. a\n2. b\n\nbetween\n\n3. c\n'));
check(/<ol start="3">/.test(ol), 'a numbered list after a paragraph starts at its number');

// ── the board editor: JSON that does not parse blocks Save ──
await p.goto(BASE + '#/boards/new');
await p.waitForSelector('select[data-p="network"]');
await p.selectOption('select[data-p="network"]', 'ethernet');
await p.waitForSelector('textarea[data-p="ethernet"]');
await p.waitForFunction(() => !document.querySelector('#save').disabled || document.querySelector('#errs').textContent, null, { timeout: 5000 }).catch(() => {});
await p.fill('textarea[data-p="ethernet"]', '{"type": "W5500",');
await p.waitForTimeout(500);
check(await p.isDisabled('#save') && await p.isDisabled('#try'), 'bad JSON: Save and Try are off');
check(/not valid JSON/.test(await p.textContent('#errs')), 'bad JSON: it says so');
check(await p.getAttribute('textarea[data-p="ethernet"]', 'aria-invalid') === 'true', 'bad JSON: the field is marked invalid');
// leaving the editor with it: asked, and left
await p.click('nav.tabs a[data-tab="nodes"]');
await p.waitForSelector('dialog[open]');
check(/not saved/.test(await p.textContent('dialog[open]')), 'leaving the board editor asks first');
await p.click('dialog[open] #dlg-ok');
await p.waitForFunction(() => location.hash === '#/');

// ── contrast, light mode ──
const ratios = await p.evaluate(() => {
  const rgb = c => c.match(/\d+/g).slice(0, 3).map(Number);
  const lum = c => { const [r, g, b] = rgb(c).map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const cr = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m); return (x + 0.05) / (y + 0.05); };
  const probe = (cls, tag = 'span') => { const e = document.createElement(tag); e.className = cls; e.textContent = 'x'; document.querySelector('main').append(e);
    const c = getComputedStyle(e).color; e.remove(); return c; };
  const bg = getComputedStyle(document.body).backgroundColor;
  const btn = document.createElement('button'); btn.className = 'primary'; document.querySelector('main').append(btn);
  const s = getComputedStyle(btn); const onFill = cr(s.color, s.backgroundColor); btn.remove();
  return { link: cr(probe('', 'a'), bg), ok: cr(probe('pill ok'), bg), bad: cr(probe('bad-text'), bg), button: onFill };
});
for (const [k, v] of Object.entries(ratios)) check(v >= 4.5, `contrast ${k} ${v.toFixed(2)}:1 ≥ 4.5`);

// ── the live connection lost: said, and the node's actions off ──
await p.route('**/nodes/api/stream', r => r.abort());
await p.evaluate(async () => (await import('/nodes/static/store.js')).connect());
await p.waitForSelector('#not-live:not([hidden])', { timeout: 15000 }).then(() => check(true, ''), () => check(false, 'the lost connection is said'));
if (REAL) {
  await p.goto(BASE + `#/node/${REAL}/actions`);
  await p.waitForSelector('[data-act="restart"]');
  check(await p.isDisabled('[data-act="restart"]'), 'not live: Restart is off');
}
await p.unroute('**/nodes/api/stream');
await p.evaluate(async () => (await import('/nodes/static/store.js')).connect());
await p.waitForSelector('#not-live', { state: 'hidden', timeout: 15000 }).then(() => check(true, ''), () => check(false, 'the banner goes when it is back'));

// ── a node's log: its own stream, only on its Log tab ──
if (REAL) {
  const streams = [];
  p.on('request', r => { if (/\/log\/stream$/.test(new URL(r.url()).pathname)) streams.push(r.url()); });
  await p.goto(BASE + `#/node/${REAL}/overview`); await p.waitForTimeout(800);
  check(streams.length === 0, 'no log stream outside the Log tab');
  await p.goto(BASE + `#/node/${REAL}/log`); await p.waitForTimeout(1500);
  check(streams.some(u => u.includes(`/nodes/${REAL}/log/stream`)), 'the Log tab opens its node\'s stream');
}

// ── a viewer: the wizard read-only ──
if (process.env.VIEWER_URL) {
  const v = await (await b.newContext({ extraHTTPHeaders: { 'X-Mbg-User': 'e2e-viewer', 'X-Mbg-Role': 'viewer' } })).newPage();
  v.on('pageerror', e => errs.push('viewer: ' + e.message));
  await v.goto(process.env.VIEWER_URL + '/nodes/#/config/new');
  await v.waitForSelector('#wz-start');
  check(await v.isDisabled('#wz-start'), 'a viewer cannot start a configuration');
  check(/admin role/.test(await v.textContent('#view')), 'a viewer is told why');
}

check(errs.length === 0, 'no page errors: ' + errs.join(' | '));
console.log(`a11y e2e: ${ok} ok, ${bad} failed`);
await b.close();
process.exit(bad ? 1 : 0);
