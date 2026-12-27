// IO on a board's expanders, in a real browser: the KC868-A6 test fixture imported
// as a profile, a new configuration started from it (only previewed: nothing is
// saved). Against a running copy with AUTH_MODE=none:
//   NODES_URL=http://127.0.0.1:8098 CHROMIUM_PATH=<chrome> node tests/e2e/expander_e2e.mjs
// It deletes the imported profile at the end.
import { chromium } from 'playwright';
import { readFileSync } from 'node:fs';
const BASE = (process.env.NODES_URL || 'http://127.0.0.1:8098') + '/nodes/';
// A6=<path> when the script runs from a copy next to playwright
const A6 = JSON.parse(readFileSync(process.env.A6 || new URL('../fixtures/kc868_a6_example.json', import.meta.url)));
const b = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
const p = await b.newPage({ viewport: { width: 1280, height: 1000 } });
const errs = [];
p.on('pageerror', e => errs.push('pageerror: ' + e.message));
p.on('console', m => { if (m.type() === 'error') errs.push('console: ' + m.text()); });
p.on('dialog', d => d.accept());
let ok = 0, bad = 0;
const check = (c, what) => { if (c) ok++; else { bad++; console.log('FAIL', what); } };
const shot = name => p.screenshot({ path: `${process.env.SHOTS || '.'}/${name}.png`, fullPage: true });
const yaml = () => p.locator('#wz-yaml').textContent();
const ready = () => p.waitForFunction(() => /ready/.test(document.querySelector('#wz-verdict').textContent));

await p.goto(BASE);
const st = await p.evaluate(async prof => (await fetch('/nodes/api/boards/import', {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...prof, id: 'e2e_a6' }) })).status, A6);
check(st === 200, 'the A6 example imported as a profile');

// the board page names the expander pins
await p.goto(BASE + '#/boards/e2e_a6');
await p.waitForSelector('table.pins');
check(/pcf_out P0/.test(await p.locator('body').textContent()), 'the board page shows Relay 1 on pcf_out P0');

// a new configuration: every terminal pre-filled, on its expander pin
await p.goto(BASE + '#/config/new?mac=aabbccddeef3&family=esp32&board=e2e_a6');
await p.waitForSelector('#wz-display');
await p.fill('#wz-display', 'E2E A6');
await p.click('#wz-start');
await p.waitForSelector('#wz-editor:not([hidden])');
const ioBefore = await p.locator('#wz-io .io').count();
// wiring help: each pre-filled terminal says what the board puts behind it, and How to wire opens its section
check(await p.locator('#wz-io .terminal').count() >= 6, 'the board\'s terminals say what they are (range, optocoupled…)');
await p.locator('#wz-io .io').first().locator('a.wire').click();
await p.waitForFunction(() => document.querySelector('#help:not([hidden]) #help-body h3#relay'));
check(true, 'How to wire opens the relay section of the wiring guide');
await p.click('#help-close');
// a preset: the shutter takes over two of the board's relays, interlocked
await p.waitForFunction(() => document.querySelectorAll('#wz-preset option').length > 3);
await p.selectOption('#wz-preset', 'shutter');
// where each goes, shown before anything changes
await p.waitForSelector('dialog.dlg[open]');
const plan = await p.textContent('dialog.dlg[open] .dlg-text');
check(/Shutter up → .+\(pcf_out:\d\)/.test(plan) && /Shutter down → .+\(pcf_out:\d\)/.test(plan), 'the preset says which of the board\'s relays it takes: ' + plan.replace(/\s+/g, ' '));
await p.click('dialog.dlg #dlg-ok');
await p.waitForFunction(() => /interlock: \[/.test(document.querySelector('#wz-yaml').textContent), null, { timeout: 8000 });
const names = await p.locator('#wz-io .io-name').evaluateAll(xs => xs.map(x => x.value));
check(names.includes('Shutter up') && names.includes('Shutter down'), 'the shutter preset renamed two of the board\'s relays');
check(await p.locator('#wz-io .io').count() === ioBefore, 'and added no relay of its own: ' + names.slice(0, 4).join(', '));
// your own preset from this configuration
await p.click('#wz-save-preset');
await p.waitForSelector('dialog.dlg[open]');
await p.fill('dialog.dlg [data-field="name"]', 'E2E shutter');
await p.locator('dialog.dlg [data-pick]').evaluateAll(cs => cs.forEach((c, i) => { c.checked = i < 2; }));
await p.click('dialog.dlg #dlg-ok');
await p.waitForFunction(() => [...document.querySelectorAll('#wz-preset option')].some(o => /E2E shutter/.test(o.textContent)));
check(true, 'Save as preset adds it to the list (yours)');
const mine = await p.evaluate(async () => (await (await fetch('/nodes/api/presets')).json()).presets.find(x => x.id === 'e2e_shutter'));
check(mine && mine.io.length === 2 && !('gpio' in mine.io[0]) && !('expander' in mine.io[0]), 'a preset keeps no pins');
check((await p.evaluate(async () => (await fetch('/nodes/api/presets/e2e_shutter', { method: 'DELETE' })).status)) === 200, 'and is deleted');
check(await p.locator('#wz-io .io').count() === 20, 'twenty terminals pre-filled (6 relays, 6 inputs, 4 analog, 2 DAC, 2 1-Wire)');
const first = p.locator('#wz-io .io').first();
check(/pcf_out P0/.test(await first.locator('select[data-k="gpio"] option:checked').textContent()), 'Relay 1 sits on pcf_out P0');
check(await first.locator('select[data-k="gpio"]').isDisabled(), 'a board terminal cannot be moved');
await ready();
check(true, 'the configuration is ready');
const y = await yaml();
check(/pcf8574:\n  - id: pcf_out/.test(y) && /ignore_strapping_warning: true/.test(y), 'the YAML has the expanders and the I2C bus');
check(/platform: esp32_dac/.test(y) && /max_value: 10\n/.test(y), 'the DACs are set in volts');
check(/disputed/.test(await p.locator('#wz-io').textContent()), 'the board\'s disputed facts are shown');

// a relay added by hand goes to a free GPIO; moved to a free expander pin
await p.selectOption('#wz-add-kind', 'relay');
await p.click('#wz-add');
const added = p.locator('#wz-io .io').last();
const opts = await added.locator('select[data-k="gpio"] option').allTextContents();
check(opts.some(o => /pcf_out P6/.test(o)) && !opts.some(o => /pcf_out P0|pcf_in P0/.test(o)),
      'free expander pins offered, never one the board wires');
await added.locator('select[data-k="gpio"]').selectOption('pcf_out:6');
await p.waitForFunction(() => /pcf_out\n\s+number: 6/.test(document.querySelector('#wz-yaml').textContent));
check(true, 'moved to pcf_out P6, in the YAML');
await ready();
check(true, 'still ready');
await shot('e2e-a6');

// an RS485 bridge: the board's RS485 bus first, then its RS232 on the next port
await p.selectOption('#wz-add-kind', 'serial_bridge');
await p.click('#wz-add');
const br = p.locator('#wz-io .io').last();
check(await br.locator('select[data-k="bus"]').inputValue() === 'rs485', 'a bridge takes the board\'s RS485 bus');
check(await br.locator('select[data-k="gpio"]').count() === 0, 'a bridge has no single-pin picker');
await br.locator('select[data-k="baud"]').selectOption('19200');
await br.locator('select[data-k="parity"]').selectOption('EVEN');
await p.waitForFunction(() => /baud_rate: 19200\n\s+parity: EVEN/.test(document.querySelector('#wz-yaml').textContent));
check(true, 'its line settings reach the YAML');
await p.selectOption('#wz-add-kind', 'serial_bridge');
await p.click('#wz-add');
const br2 = p.locator('#wz-io .io').last();
check(await br2.locator('select[data-k="bus"]').inputValue() === 'rs232', 'a second bridge takes the next bus');
check(await br2.locator('input[data-k="port"]').inputValue() === '4197', 'on the next port');
// the preview after the second bridge, not the one before it
await p.waitForFunction(() => /port: 4197/.test(document.querySelector('#wz-yaml').textContent));
await ready();
const yb = await yaml();
check(/components: \[mbg_serial_bridge\]/.test(yb) && /port: 4196/.test(yb) && /port: 4197/.test(yb),
      'the YAML loads the component, one port per bridge');
check(/RS232: the board says/.test(await p.locator('#wz-io').textContent()), 'the board\'s note on its RS232 pins is shown');
await shot('e2e-a6-bridge');

const del = await p.evaluate(async () => (await fetch('/nodes/api/boards/e2e_a6', { method: 'DELETE' })).status);
check(del === 200, 'the imported profile deleted');
console.log(errs.length ? errs : 'no js errors');
check(errs.length === 0, 'no js errors');
console.log(`${ok} passed, ${bad} failed`);
await b.close();
process.exit(bad ? 1 : 0);
