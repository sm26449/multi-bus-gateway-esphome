// The page in Romanian, in a real browser: every view and node tab with the
// gateway's language set to ro (mbg-lang, shared with MBG), no page errors,
// the Romanian help, no English words left in the views, their controls'
// names (aria-label) or a dialog — names, values and the server's own messages
// stay as they are, and are not scanned (pre, code, inputs).
//   NODES_URL=http://127.0.0.1:8098 CHROMIUM_PATH=<chrome> [REAL_MAC=<mac>] [SHOTS=<dir>] node tests/e2e/i18n_e2e.mjs
import { chromium } from 'playwright';
const BASE = (process.env.NODES_URL || 'http://127.0.0.1:8098') + '/nodes/';
const REAL = process.env.REAL_MAC || '';
const b = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
const ctx = await b.newContext({ viewport: { width: 1300, height: 900 } });
await ctx.addInitScript(() => localStorage.setItem('mbg-lang', 'ro'));
const p = await ctx.newPage();
const errs = [];
p.on('pageerror', e => errs.push(e.message));
let ok = 0, bad = 0;
const check = (c, what) => { if (c) ok++; else { bad++; console.log('FAIL', what); } };
// English words that mean the page was not translated (not names or values)
const EN = /\b(the|and|Save|Update|Delete|Cancel|Loading|configuration|Configure|node|nodes|board|Restart|Firmware state|not saved|Search)\b/;
const leftovers = new Set();
async function scan(where, root = '#view') {
  const [text, labels] = await p.evaluate(sel => {
    const el = document.querySelector(sel);
    if (!el) return ['', []];
    const labels = [...el.querySelectorAll('[aria-label]')].map(x => x.getAttribute('aria-label'));
    const v = el.cloneNode(true);
    // what is English by design says so (lang="en": the profiles, the chip data, the server's words)
    v.querySelectorAll('pre, code, input, select, textarea, .mono, [lang="en"]').forEach(x => x.remove());
    return [v.innerText, labels];
  }, root);
  text.split('\n').concat(labels).map(s => s.trim()).filter(s => s && EN.test(s)).forEach(s => leftovers.add(`${where}: ${s.slice(0, 120)}`));
}
const shot = name => process.env.SHOTS ? p.screenshot({ path: `${process.env.SHOTS}/ro-${name}.png` }) : null;

await p.goto(BASE);
await p.waitForSelector('nav.tabs a');
check(/Noduri/.test(await p.locator('nav.tabs').textContent()), 'the tabs are in Romanian');
check(await p.evaluate(() => document.documentElement.lang) === 'ro', 'the page says lang=ro');
await p.waitForTimeout(1500); await scan('nodes'); await shot('nodes');
for (const [hash, name] of [['#/configs', 'configs'], ['#/boards', 'boards'], ['#/boards/lilygo_t_relay_esp32', 'board'],
                             ['#/add', 'add'], ['#/activity', 'activity']]) {
  await p.goto(BASE + hash); await p.waitForTimeout(1500); await scan(name); await shot(name);
}
if (REAL) {
  for (const tab of ['overview', 'entities', 'config', 'firmware', 'log', 'mbg', 'history', 'actions']) {
    await p.goto(BASE + `#/node/${REAL}/${tab}`); await p.waitForTimeout(1500); await scan(`node/${tab}`);
  }
  await shot('node-actions');
}
await p.goto(BASE + '#/config/new?mac=aabbccddeef6&family=esp32&board=lilygo_t_relay_esp32');
await p.waitForSelector('#wz-display'); await p.fill('#wz-display', 'ro test'); await p.click('#wz-start');
await p.waitForSelector('#wz-editor:not([hidden])'); await p.waitForTimeout(1500); await scan('wizard'); await shot('wizard');
check(/Releu|Intrare|Adaugă/.test(await p.locator('#view').textContent()), 'the wizard is in Romanian');
// a dialog, as the user meets it
await p.click('#wz-save-preset'); await p.waitForSelector('dialog[open]'); await scan('dialog', 'dialog[open]');
check(await p.evaluate(() => { const d = document.querySelector('dialog[open]'); const h = d && document.getElementById(d.getAttribute('aria-labelledby')); return !!h && /Salvează/.test(h.textContent); }),
      'the dialog is named by its Romanian heading');
await p.keyboard.press('Escape');
await p.click('#btn-help');
await p.waitForFunction(() => /Ce îți trebuie|Primii pași/.test((document.querySelector('#help-body') || {}).textContent || ''), null, { timeout: 8000 })
  .then(() => check(true, ''), () => check(false, 'the help opens the Romanian first steps'));
await shot('help');
check(errs.length === 0, 'no page errors: ' + errs.join(' | '));
[...leftovers].slice(0, 60).forEach(s => console.log('  English: ' + s));
check(leftovers.size === 0, `no English left in the views, their control names and a dialog (${leftovers.size})`);
console.log(`i18n e2e: ${ok} ok, ${bad} failed`);
await b.close();
process.exit(bad ? 1 : 0);
