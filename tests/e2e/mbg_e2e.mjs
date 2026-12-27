// A node in MBG, in a real browser: the wizard's Meaning field (MBG's fields
// offered, no change to the YAML, once per node) and the node page's In MBG
// tab. Read-only towards MBG: nothing is saved or sent. Against a running copy
// with AUTH_MODE=none, MBG_TOKEN set, and a node already sent (MAC):
//   NODES_URL=http://127.0.0.1:8098 CHROMIUM_PATH=<chrome> MAC=<mac> node tests/e2e/mbg_e2e.mjs
import { chromium } from 'playwright';
const BASE = (process.env.NODES_URL || 'http://127.0.0.1:8098') + '/nodes/';
const MAC = process.env.MAC || 'aabbccddee01';
const b = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
const p = await b.newPage({ viewport: { width: 1400, height: 1000 } });
const errs = [];
p.on('pageerror', e => errs.push('pageerror: ' + e.message));
p.on('console', m => { if (m.type() === 'error') errs.push('console: ' + m.text()); });
let ok = 0, bad = 0;
const check = (c, what) => { if (c) ok++; else { bad++; console.log('FAIL', what); } };
const yaml = () => p.locator('#wz-yaml').textContent();

await p.goto(BASE + '#/config/new?mac=aabbccddeef5&family=esp32&board=lilygo_t_relay_esp32');
await p.waitForSelector('#wz-display');
await p.fill('#wz-display', 'E2E meaning');
await p.click('#wz-start');
await p.waitForSelector('#wz-editor:not([hidden])');
await p.waitForFunction(() => /mbg\/nodes\/aabbccddeef5/.test(document.querySelector('#wz-yaml').textContent));
const offered = await p.locator('#wz-meanings option').count();
check(offered > 50, `MBG's fields are offered (${offered})`);
const relays = p.locator('#wz-io .io input[data-k="meaning"]');
check(await relays.count() === 4, 'each relay has a Meaning field (the status LED none)');
await p.waitForFunction(() => /ready/.test(document.querySelector('#wz-verdict').textContent));
const before = await yaml();
await relays.nth(0).fill('pump_c1');
await p.waitForTimeout(1200);
await p.waitForFunction(() => /ready/.test(document.querySelector('#wz-verdict').textContent));
check(await yaml() === before, 'a meaning does not change the configuration (no build)');
await relays.nth(1).fill('pump_c1');
await p.waitForFunction(() => /once per node/.test(document.querySelector('#wz-editor').textContent), null, { timeout: 5000 })
  .then(() => check(true, ''), () => check(false, 'a meaning used twice is refused in words'));

await p.goto(BASE + `#/node/${MAC}/mbg`);
await p.waitForSelector('#pane');
await p.waitForFunction(() => !/Asking MBG/.test(document.querySelector('#pane').textContent));
const pane = await p.locator('#pane').textContent();
check(/esphome_node_/.test(pane) && /made here/.test(pane), 'In MBG: the template, made here');
check(/on/.test(pane) && /reading:\s*ok/.test(pane), 'In MBG: the device is on and reads ok');
check(await p.locator('#gw-send').count() === 1 && /Update in MBG/.test(await p.locator('#gw-send').textContent()),
  'In MBG: Update in MBG offered (not sent by this test)');
check(errs.length === 0, 'no page errors: ' + errs.join(' | '));
console.log(`mbg e2e: ${ok} ok, ${bad} failed`);
await b.close();
process.exit(bad ? 1 : 0);
