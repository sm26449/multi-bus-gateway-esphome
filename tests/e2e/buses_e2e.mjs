// Buses in the wizard, in a real browser: the T-CAN485 example imported as a
// profile, an RS485 bridge with MQTT and a CAN bus with sending and a decoded
// signal, checked in the YAML preview (nothing is saved). Against a running
// copy with AUTH_MODE=none:
//   NODES_URL=http://127.0.0.1:8098 CHROMIUM_PATH=<chrome> [BOARD=<path>] node tests/e2e/buses_e2e.mjs
// It deletes the imported profile at the end.
import { chromium } from 'playwright';
import { readFileSync } from 'node:fs';
const BASE = (process.env.NODES_URL || 'http://127.0.0.1:8098') + '/nodes/';
const BOARD = JSON.parse(readFileSync(process.env.BOARD || new URL('../../boards/lilygo_t_can485.json', import.meta.url)));
const b = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
const p = await b.newPage({ viewport: { width: 1400, height: 1000 } });
const errs = [];
p.on('pageerror', e => errs.push('pageerror: ' + e.message));
p.on('console', m => { if (m.type() === 'error') errs.push('console: ' + m.text()); });
p.on('dialog', d => d.accept());
let ok = 0, bad = 0;
const check = (c, what) => { if (c) ok++; else { bad++; console.log('FAIL', what); } };
const yaml = () => p.locator('#wz-yaml').textContent();
const until = re => p.waitForFunction(r => new RegExp(r).test(document.querySelector('#wz-yaml').textContent), re.source);
const ready = () => p.waitForFunction(() => /ready/.test(document.querySelector('#wz-verdict').textContent));

await p.goto(BASE);
const st = await p.evaluate(async prof => (await fetch('/nodes/api/boards/import', {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...prof, id: 'e2e_can485' }) })).status, BOARD);
check(st === 200, 'the T-CAN485 example imported as a profile');
await p.goto(BASE + '#/config/new?mac=aabbccddeef4&family=esp32&board=e2e_can485');
await p.waitForSelector('#wz-display');
await p.fill('#wz-display', 'E2E buses');
await p.click('#wz-start');
await p.waitForSelector('#wz-editor:not([hidden])');

// RS485 with MQTT reads and writes
await p.selectOption('#wz-add-kind', 'serial_bridge');
await p.click('#wz-add');
const rs = p.locator('#wz-io .io').last();
check(await rs.locator('select[data-k="bus"]').inputValue() === 'rs485', 'the bridge takes the board\'s RS485');
await rs.locator('select[data-k="mqtt"]').selectOption('read_write');
await until(/transactions: READ_WRITE/);
check(/serial\/rs485\/command/.test(await yaml()), 'its MQTT command topic is in the YAML');
check(/MQTT may write to the bus/.test(await p.locator('#wz-io').textContent()), 'and the write warning is shown');
await rs.locator('input[data-k="answer_ms"]').fill('1500');
await until(/client_timeout: 1500ms/);
check(true, 'Answer within ms reaches the bridge as its client_timeout');

// CAN: listen-only first
await p.selectOption('#wz-add-kind', 'can');
await p.click('#wz-add');
let can = p.locator('#wz-io .io').last();
check(await can.locator('select[data-k="bus"]').inputValue() === 'can', 'the CAN row takes the board\'s CAN bus');
await until(/mode: LISTENONLY/);
check(true, 'a new CAN bus is listen-only');
await can.locator('input[data-k="allow_tx"]').check();
can = p.locator('#wz-io .io').last();
await can.locator('input[data-k="tx_ids"]').fill('0x351, 0x35E');
await can.locator('input[data-k="mqtt_send"]').check();
await until(/tx_ids: \[0x351, 0x35E\]/);
const y1 = await yaml();
check(/mode: NORMAL/.test(y1) && /can\/can\/command/.test(y1), 'sending: NORMAL mode, the allow-list, the MQTT command topic');

// a decoded signal
can = p.locator('#wz-io .io').last();
await can.locator('button[data-act="add-signal"]').click();
can = p.locator('#wz-io .io').last();
const row = can.locator('.signals tbody tr').last();
await row.locator('input[data-k="name"]').fill('Battery voltage');
await row.locator('input[data-k="can_id"]').fill('0x356');
await row.locator('input[data-k="scale"]').fill('0.01');
await row.locator('input[data-k="unit"]').fill('V');
await until(/id\(can_battery_voltage\)\.publish_state\(\(double\) r \* 0\.01\)/);
check(/- can_id: 0x356/.test(await yaml()), 'the signal decodes frame 0x356 into its entity');
check((await row.locator('code').textContent()).trim() === 'can_battery_voltage', 'its id follows its name');
await ready();
check(true, 'the configuration is ready');
await p.screenshot({ path: `${process.env.SHOTS || '.'}/e2e-buses.png`, fullPage: true });

const del = await p.evaluate(async () => (await fetch('/nodes/api/boards/e2e_can485', { method: 'DELETE' })).status);
check(del === 200, 'the imported profile deleted');
console.log(errs.length ? errs : 'no js errors');
check(errs.length === 0, 'no js errors');
console.log(`${ok} passed, ${bad} failed`);
await b.close();
process.exit(bad ? 1 : 0);
