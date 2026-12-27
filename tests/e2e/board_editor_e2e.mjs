// The board profile editor in a real browser, against a running service with
// AUTH_MODE=none, a node account and the compiler (ESPHOME_URL +
// COMPILER_TOKEN): "Try it" runs ESPHome's validation for real.
//   NODES_URL=http://127.0.0.1:8098 CHROMIUM_PATH=<chrome> node tests/e2e/board_editor_e2e.mjs
// It saves the profile e2e_relay_board (on the test copy's volume) and deletes it.
import { chromium } from 'playwright';
const BASE = (process.env.NODES_URL || 'http://127.0.0.1:8098') + '/nodes/';
const b = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
const p = await b.newPage({ viewport: { width: 1400, height: 1000 } });
const errs = [];
p.on('pageerror', e => errs.push(e.message));
p.on('console', m => { if (m.type() === 'error') errs.push(m.text()); });
p.on('dialog', d => d.accept());
let ok = 0, bad = 0;
const check = (c, what) => { if (c) ok++; else { bad++; console.log('FAIL', what); } };
const verdict = () => p.locator('#verdict').textContent();

await p.goto(BASE + '#/boards');
await p.waitForSelector('a[href="#/boards/new?from=lilygo_t_relay_esp32"]');
await p.click('a[href="#/boards/new?from=lilygo_t_relay_esp32"]');
await p.waitForSelector('#form input[data-p="id"]');
check(await p.inputValue('#form input[data-p="id"]') === 'lilygo_t_relay_esp32_copy', 'a duplicate gets a copy id');
await p.waitForFunction(() => /valid/.test(document.querySelector('#verdict').textContent));
// the map's own pins, not the legend under it
await p.waitForFunction(() => document.querySelectorAll('#pinmap > .pin.fixed').length === 5);
check(true, 'the pin map shows the 5 fixed pins');
await p.fill('#form input[data-p="id"]', 'e2e_relay_board');
await p.fill('#form input[data-p="name"]', 'E2E relay board');
// a bus and an expander
await p.click('#form button[data-add="buses"]');
await p.fill('#form input[data-p="buses.0.sda"]', '13');
await p.fill('#form input[data-p="buses.0.scl"]', '14');
await p.click('#form button[data-add="expanders"]');
await p.fill('#form input[data-p="expanders.0.bus"]', 'bus_1');
await p.waitForFunction(() => /valid/.test(document.querySelector('#verdict').textContent) && !/to fix/.test(document.querySelector('#verdict').textContent));
await p.waitForFunction(() => [...document.querySelectorAll('#pinmap > .pin.reserved')].some(x => x.textContent === '13'));
check(true, 'the bus pin is reserved in the map');
await p.waitForFunction(() => document.querySelectorAll('#exp .pin').length === 8);
check(true, 'the expander shows its 8 pins');
// a mistake, named
await p.fill('#form input[data-p="fixed.0.gpio"]', '13');
await p.waitForFunction(() => /to fix/.test(document.querySelector('#verdict').textContent));
check(/GPIO13 is already I2C bus bus_1 \(SDA\)/.test(await p.locator('#errs').textContent()), 'a relay on the SDA pin is named');
check(await p.locator('#save').isDisabled(), 'save is off while it is wrong');
await p.fill('#form input[data-p="fixed.0.gpio"]', '21');
await p.waitForFunction(() => !/to fix/.test(document.querySelector('#verdict').textContent));
// save, try
await p.click('#save');
await p.waitForFunction(() => /saved as e2e_relay_board/.test(document.querySelector('#state').textContent));
check(await p.evaluate(() => location.hash) === '#/boards/e2e_relay_board/edit', 'saved: it has its edit address');
await p.click('#try');
await p.waitForFunction(() => /ESPHome (accepts|refused)/.test(document.querySelector('#state').textContent), null, { timeout: 120000 });
check(/accepts/.test(await p.locator('#state').textContent()), 'ESPHome accepts a configuration on it');
await p.screenshot({ path: process.env.SHOT || 'board-editor.png', fullPage: true });
// listed as custom, then deleted
await p.goto(BASE + '#/boards');
await p.waitForSelector('button[data-del="e2e_relay_board"]');
check(/custom/.test(await p.locator('tr:has-text("E2E relay board")').textContent()), 'listed as custom');
await p.click('button[data-del="e2e_relay_board"]');
await p.click('dialog.dlg #dlg-ok');           // the page's own dialog (static/ui.js)
await p.waitForFunction(() => !document.querySelector('button[data-del="e2e_relay_board"]'));
// a built-in opens as "duplicate it"
await p.goto(BASE + '#/boards/lilygo_t_relay_esp32/edit');
await p.waitForSelector('#view .banner');
check(/duplicate it/.test(await p.locator('#view .banner').textContent()), 'a built-in profile is duplicated, not edited');
console.log(errs.length ? errs : 'no js errors');
check(!errs.length, 'no js errors');
console.log(`${ok} passed, ${bad} failed`);
await b.close();
process.exit(bad ? 1 : 0);
