// DS18B20 discovery in a real browser, without hardware. Before running,
// publish (retained, as the service's broker account) a made-up configured
// node and its bus report:
//   mbg/nodes/aabbccddeef1/announce  {"chip":"esp32","image":"ow-e2e","firmware":"configured","commands":"restart,update,factory_reset,onewire_scan"}
//   mbg/nodes/aabbccddeef1/onewire/bus_1/state  {"found":[{"address":"0x1100000000000128","family":"DS18B20"},{"address":"0x4400000000000428","family":"DS18B20"}]}
// and clear both (empty retained) afterwards; the test retires ow-e2e.yaml itself.
//   NODES_URL=http://127.0.0.1:8098 CHROMIUM_PATH=<chrome> node tests/e2e/onewire_e2e.mjs
import { chromium } from 'playwright';
const BASE = (process.env.NODES_URL || 'http://127.0.0.1:8098') + '/nodes/';
const MAC = 'aabbccddeef1';
const b = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
const p = await b.newPage({ viewport: { width: 1280, height: 1000 } });
const errs = [];
p.on('pageerror', e => errs.push(e.message));
p.on('console', m => { if (m.type() === 'error') errs.push(m.text()); });
p.on('dialog', d => d.accept());
p.on('response', r => { if (r.status() >= 400) console.log('HTTP', r.status(), r.request().method(), r.url()); });
let ok = 0, bad = 0;
const check = (c, what) => { if (c) ok++; else { bad++; console.log('FAIL', what); } };

await p.goto(BASE + `#/config/new?mac=${MAC}&family=esp32&board=lilygo_t_relay_esp32`);
await p.waitForSelector('#wz-display');
await p.fill('#wz-display', 'OW E2E');
await p.click('#wz-start');
await p.waitForSelector('#wz-editor:not([hidden])');
await p.selectOption('#wz-add-kind', 'onewire');
await p.click('#wz-add');
const bus = p.locator('#wz-io .io').last();
check(await bus.locator('code.hint').textContent() === 'bus_1', 'a new bus is bus_1');
await bus.locator('.found').waitFor({ timeout: 10000 });
check(await bus.locator('.found button[data-act="add-found"]').count() === 2, 'both sensors the node found are offered');
await bus.locator('.found button[data-act="add-found"]').first().click();
const bus2 = p.locator('#wz-io .io').last();
check(await bus2.locator('input[data-k="address"]').first().inputValue() === '0x1100000000000128', 'Add fills the address');
check(await bus2.locator('.pill.ok:has-text("on the bus")').count() === 1, 'the added sensor is marked on the bus');
check(await bus2.locator('.found button[data-act="add-found"]').count() === 1, 'the other is still offered');
check(await bus2.locator('button[data-act="rescan"]').count() === 1, 'Rescan is there');
// a sensor configured but not on the bus
await bus2.locator('button[data-act="add-sensor"]').click();
await p.locator('#wz-io .io').last().locator('input[data-k="address"]').last().fill('0x99000000000000aa');
await p.waitForTimeout(300);
await p.locator('#wz-io .io').last().locator('input[data-k="address"]').last().dispatchEvent('change');
await p.waitForTimeout(600);
await p.waitForFunction(() => /ready/.test(document.querySelector('#wz-verdict').textContent));
check(/platform: dallas_temp/.test(await p.locator('#wz-yaml').textContent()), 'the YAML has the sensors');
await p.click('#wz-save');
await p.waitForFunction(() => /saved as/.test(document.querySelector('#wz-state').textContent));
// the node page: what the bus found, against the configuration
await p.goto(BASE + `#/node/${MAC}/entities`);
await p.waitForSelector('h3:has-text("1-Wire")');
const text = await p.locator('#pane').textContent();
check(/OW E2E 1|Bus 1 1/.test(text) && /not named yet/.test(text), 'one named, one not named yet');
check(/not found/.test(text), 'the configured sensor that is not on the bus is flagged');
await p.screenshot({ path: process.env.SHOT || 'onewire.png', fullPage: true });
// clean up the configuration
await p.goto(BASE + '#/configs');
await p.waitForSelector('button[data-del="ow-e2e"]');
await p.click('button[data-del="ow-e2e"]');
await p.click('dialog.dlg #dlg-ok');           // the page's own dialog (static/ui.js)
await p.waitForFunction(() => !document.querySelector('button[data-del="ow-e2e"]'));
console.log(errs.length ? errs : 'no js errors');
check(!errs.length, 'no js errors');
console.log(`${ok} passed, ${bad} failed`);
await b.close();
process.exit(bad ? 1 : 0);
