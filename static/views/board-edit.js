// multi-bus-gateway-esphome — the board profile editor: duplicate a board or
// start from a chip, fill in what the board wires, watch the pin map live,
// try it through ESPHome's validation, save it as yours.
// Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
//
// The form is generated from identity() / lists() below (one line per schema field):
// the server is the authority (POST /boards/preview), the page only edits.
import { api, esc } from '/nodes/static/common.js';
import { can } from '/nodes/static/store.js';
import { go, guardLeaving } from '/nodes/static/router.js';
import { showText } from '/nodes/static/history.js';
import { confirmDlg, fail } from '/nodes/static/ui.js';
import { t } from '/nodes/static/i18n.js';

const FAMILIES = ['esp32', 'esp32s2', 'esp32s3', 'esp32c3', 'esp32c6', 'esp8266'];
// [key, label, type, options/hint]; type: text | int | num | bool | select | lines
// (functions: built when the editor draws, once the page's language is known)
const identity = () => [
  ['id', t('Id (file name)'), 'text', 'a–z 0–9 _'], ['name', t('Name'), 'text'], ['vendor', t('Vendor'), 'text'],
  ['version', t('Profile version'), 'text', '1.0.0'], ['author', t('Author'), 'text'], ['licence', t('Licence'), 'text', 'CC-BY-4.0'],
  ['family', t('Chip family'), 'select', FAMILIES], ['board', t('ESPHome board'), 'text', 'esp32dev'],
  ['module', t('Module'), 'text', 'ESP32-WROVER-B'], ['flash', t('Flash'), 'text', '4MB'],
  ['flash_mode', t('Flash mode'), 'select', ['', 'qio', 'qout', 'dio', 'dout']], ['psram', t('PSRAM on the module'), 'bool'],
  ['usb', t('First flash over'), 'select', ['', 'native', 'ch340', 'cp210x', 'ch9102', 'ftdi', 'external']],
  ['network', t('Network'), 'select', ['wifi', 'ethernet', 'wifi+ethernet']],
  ['revision', t('Revision'), 'text', 'v1 (ESP32)'], ['identify', t('How to tell it apart'), 'text'],
  ['programming', t('Programming'), 'text'], ['power', t('Power'), 'text'],
];
const BUS_PINS = { i2c: ['sda', 'scl'], uart: ['tx', 'rx', 'flow_control'], spi: ['clk', 'mosi', 'miso', 'cs'], can: ['tx', 'rx', 'cs'] };
const BLANK = {
  buses: { id: 'bus_1', type: 'i2c' },
  expanders: { id: 'pcf_1', chip: 'pcf8574', address: '0x20' },
  fixed: { kind: 'relay', id: 'relay_1', name: 'Relay 1', gpio: 0 },
  init: { gpio: 0, level: 'high', why: '' },
  headers: { name: 'P1', gpios: [] },
  reserved: { gpio: 0, why: '' },
  onboard: { chip: '', bus: '', address: '0x68' },
  sources: { what: 'schematic', url: '', checked: new Date().toISOString().slice(0, 10) },
};
const lists = () => ({
  buses: { title: t('Buses'), hint: t('I2C to expanders and on-board chips; UARTs to RS485/RS232/GSM transceivers; SPI; CAN. Their pins are reserved.'),
    fields: b => [['id', t('Id'), 'text'], ['type', t('Type'), 'select', ['i2c', 'uart', 'spi', 'can']], ['label', t('Label'), 'text', 'RS485'],
      ...(BUS_PINS[b.type] || []).map(k => [k, k.toUpperCase(), 'int']),
      ...(b.type === 'i2c' ? [['frequency', t('Frequency'), 'text', '100kHz']] : []),
      ...(b.type === 'can' ? [['driver', t('Driver'), 'select', ['esp32_can', 'mcp2515']], ['spi_bus', t('SPI bus (MCP2515)'), 'text'], ['clock', t('Crystal (MCP2515)'), 'text', '16MHZ']] : []),
      ['transceiver', t('Transceiver'), 'text'], ['exclusive_group', t('Exclusive group'), 'text'], ['note', t('Note'), 'text']] },
  expanders: { title: t('I/O expanders'), hint: t("Chips whose pins carry the board's relays and inputs."),
    fields: e => [['id', t('Id'), 'text'], ['chip', t('Chip'), 'select', ['pcf8574', 'pcf8575', 'mcp23017', 'pca9685', 'gp8403', '74hc595']],
      ...(e.chip === '74hc595' ? [['data', 'DATA', 'int'], ['clock', 'CLOCK', 'int'], ['latch', 'LATCH', 'int'], ['oe', 'OE', 'int']]
                               : [['bus', t('I2C bus'), 'text'], ['address', t('Address'), 'text', '0x24']]), ['note', t('Note'), 'text']] },
  fixed: { title: t('What the board wires'), hint: t('Relays, LEDs, inputs, analog and DAC terminals, 1-Wire ports: on a GPIO, or on an expander pin.'),
    fields: f => [['kind', t('Kind'), 'select', ['relay', 'output', 'status_led', 'led', 'button', 'input', 'analog_in', 'dac', 'onewire_port', 'buzzer', 'ir_rx', 'ir_tx', 'rf_rx', 'rf_tx']],
      ['id', t('Id'), 'text'], ['name', t('Name'), 'text'], ['_where', t('On'), 'select', ['gpio', 'expander']],
      ...('expander' in f ? [['expander', t('Expander'), 'text'], ['pin', t('Pin'), 'int']] : [['gpio', 'GPIO', 'int']]),
      ['inverted', t('Active-low'), 'bool'], ['restore_mode', t('At boot'), 'select', ['', 'ALWAYS_OFF', 'ALWAYS_ON', 'RESTORE_DEFAULT_OFF']],
      ['electrical.range', t('Range'), 'select', ['', 'dry_contact', '0-3.3V', '0-5V', '0-10V', '4-20mA', '0-20mA', 'mosfet_12_24V', 'relay_250VAC_10A', 'relay_250VAC_5A', 'ssr', 'ntc', 'other']],
      ['electrical.optocoupled', t('Optocoupled'), 'bool'], ['electrical.scale.multiply', t('× scale'), 'num'],
      ['disputed', t('Disputed (what to check)'), 'text'], ['note', t('Note'), 'text']] },
  init: { title: t('At boot'), hint: t('Lines the board needs held at a level, or pulsed, whatever the IO (transceiver power, a reset).'),
    fields: () => [['gpio', 'GPIO', 'int'], ['level', t('Level'), 'select', ['high', 'low']], ['pulse_ms', t('Pulse ms'), 'int'], ['why', t('Why'), 'text']] },
  headers: { title: t('Headers'), hint: t('The GPIOs the board brings out, by connector. None listed: every usable pin is offered.'),
    fields: () => [['name', t('Connector'), 'text'], ['gpios', t('GPIOs (comma)'), 'ints']] },
  reserved: { title: t('Reserved'), hint: t('GPIOs the board uses or leaves unconnected, with why.'),
    fields: () => [['gpio', 'GPIO', 'int'], ['why', t('Why'), 'text']] },
  onboard: { title: t('On-board chips'), hint: t('An RTC, a display, an EEPROM on a bus: they reserve their addresses.'),
    fields: () => [['chip', t('Chip'), 'text'], ['bus', t('Bus'), 'text'], ['address', t('Address'), 'text'], ['note', t('Note'), 'text']] },
  sources: { title: t('Sources (required)'), hint: t('The schematic first. Say when you checked, and where sources disagree.'),
    fields: () => [['what', t('What'), 'text'], ['url', 'URL', 'text'], ['checked', t('Checked'), 'text'], ['conflict', t('Disagrees with'), 'text']] },
});

// a dotted path in an object: get / set (empty deletes, and empty parents go)
const getPath = (o, path) => path.split('.').reduce((x, k) => (x == null ? undefined : x[k]), o);
function setPath(o, path, v) {
  const keys = path.split('.');
  const stack = [o];
  let x = o;
  for (const k of keys.slice(0, -1)) { x[k] = x[k] && typeof x[k] === 'object' ? x[k] : {}; x = x[k]; stack.push(x); }
  const last = keys[keys.length - 1];
  if (v === undefined || v === '' || v === null || (Array.isArray(v) && !v.length && last !== 'gpios')) delete x[last]; else x[last] = v;
  for (let i = keys.length - 2; i >= 0; i--) {                  // drop parents left empty
    if (Object.keys(stack[i + 1]).length) break;
    delete stack[i][keys[i]];
  }
}

function input(path, label, type, opt, value) {
  const v = value ?? '';
  if (type === 'bool') return `<label class="check"><input type="checkbox" data-p="${path}" data-t="bool" ${v ? 'checked' : ''}> ${esc(label)}</label>`;
  if (type === 'select') return `<label>${esc(label)}<select data-p="${path}" data-t="text">${opt.map(o =>
    `<option value="${esc(o)}" ${String(v) === String(o) ? 'selected' : ''}>${esc(o || '—')}</option>`).join('')}</select></label>`;
  const shown = type === 'ints' ? (v || []).join(', ') : v;
  return `<label>${esc(label)}<input data-p="${path}" data-t="${type}" value="${esc(shown)}" placeholder="${esc(type === 'text' ? (opt || '') : '')}"
    ${type === 'int' || type === 'num' ? 'inputmode="decimal" size="6"' : ''}></label>`;
}

export default async function boardEditView(el, params) {
  if (!can('admin')) { el.innerHTML = `<div class="banner">${esc(t('Editing board profiles needs the admin role.'))}</div>`; return () => {}; }
  // the draft: a profile of yours to edit, a board to duplicate, or a blank one
  let draft, editing = null;
  if (params.id && params.id !== 'new') {
    const r = await api(`/boards/${encodeURIComponent(params.id)}`);
    if (r.board.source !== 'custom') {
      el.innerHTML = `<div class="banner">${t('{name} is a built-in profile: <a href="{href}">duplicate it</a> to make it yours.', { name: esc(r.board.name), href: `#/boards/new?from=${encodeURIComponent(params.id)}` })}</div>`;
      return () => {};
    }
    draft = await (await fetch(`/nodes/api/boards/${encodeURIComponent(params.id)}/export`)).json();
    editing = params.id;
  } else if (params.from) {
    draft = await (await fetch(`/nodes/api/boards/${encodeURIComponent(params.from)}/export`)).json();
    draft.id = `${draft.id}_copy`.slice(0, 48);
    draft.name = t('{name} (copy)', { name: draft.name });
    draft.version = '1.0.0';
  } else {
    draft = { schema_version: 2, id: 'my_board', name: 'My board', version: '1.0.0', family: params.family || 'esp32',
              board: 'esp32dev', network: 'wifi', fixed: [], sources: [{ ...BLANK.sources }] };
  }
  draft.schema_version = 2;
  // a JSON field that does not parse: the profile is not what the page shows,
  // so neither Save nor Try until it does
  const badJson = new Set();
  let seq = 0, clean = JSON.stringify(draft);
  guardLeaving(() => JSON.stringify(draft) !== clean || badJson.size > 0,
    () => confirmDlg(t('Unsaved changes'), t('The changes to {name} are not saved. Leave without saving them?', { name: draft.id }),
      { ok: t('Leave them'), danger: true }));

  el.innerHTML = `
    <div class="crumbs"><a href="#/boards">${esc(t('Boards'))}</a> ›</div>
    <div class="toolbar"><h2>${editing ? esc(t('Edit {name}', { name: draft.name })) : esc(t('New board profile'))}</h2>
      <a class="button" href="docs/board-profiles.md" id="howto" title="${esc(t('how to write a profile, from a schematic'))}">${esc(t('How to ›'))}</a></div>
    <div class="editor-split">
      <div class="editor-form" id="form"></div>
      <aside class="editor-side">
        <div class="verdict"><span id="verdict" class="pill"></span><ul class="errs" id="errs"></ul></div>
        <div class="row"><button id="save" class="primary">${esc(t('Save as mine'))}</button><button id="try">${esc(t('Try it'))}</button>
          <button id="json">JSON</button></div>
        <p class="hint" id="state"></p>
        <h3>${esc(t('Pins'))}</h3><div class="pinmap" id="pinmap"></div>
        <div id="exp"></div><p class="hint" id="notyet"></p>
      </aside>
    </div>`;
  el.querySelector('#howto').addEventListener('click', e => { e.preventDefault(); openDoc(); });
  const form = el.querySelector('#form');

  function render() {
    const sec = (title, hint, body) => `<section class="card"><h3>${esc(title)}</h3>${hint ? `<p class="hint">${esc(hint)}</p>` : ''}${body}</section>`;
    let html = sec(t('The board'), '', `<div class="row grid">${identity().map(([k, l, ty, o]) => input(k, l, ty, o, draft[k])).join('')}</div>`);
    if ((draft.network || 'wifi') !== 'wifi') {
      html += sec('Ethernet', t("ESPHome's own `ethernet:` keys, as JSON: type (W5500 / LAN8720), its pins, clk and its mode, phy_addr. Its pins are reserved."),
        `<textarea data-p="ethernet" data-t="json" rows="5" spellcheck="false">${esc(JSON.stringify(draft.ethernet || { type: 'W5500' }, null, 1))}</textarea>`);
    }
    for (const [key, L] of Object.entries(lists())) {
      const rows = draft[key] || [];
      html += sec(L.title, L.hint, rows.map((row, i) => {
        const fields = L.fields(row).map(([k, l, ty, o]) => {
          const value = k === '_where' ? ('expander' in row ? 'expander' : 'gpio') : getPath(row, k);
          return input(`${key}.${i}.${k}`, l, ty, o, value);
        }).join('');
        return `<div class="io"><div class="row grid">${fields}
          <button class="small danger" data-del="${key}.${i}" title="${esc(t('remove'))}">×</button></div></div>`;
      }).join('') + `<button class="small" data-add="${key}">+ ${esc(L.title.toLowerCase().replace(/\s*\(.*/, ''))}</button>`);
    }
    html += sec(t('Notes'), t('What someone wiring this board must know: boot traps, power, contact ratings. One per line.'),
      `<textarea data-p="notes" data-t="lines" rows="4">${esc((draft.notes || []).join('\n'))}</textarea>`);
    form.innerHTML = html;
  }

  function onInput(e) {
    const tg = e.target;
    const path = tg.dataset.p;
    if (!path) return;
    const type = tg.dataset.t;
    let v = type === 'bool' ? (tg.checked || undefined) : tg.value;
    if (type === 'int' || type === 'num') v = v === '' ? undefined : Number(v);
    if (type === 'ints') v = String(v).split(/[\s,]+/).filter(Boolean).map(Number);
    if (type === 'lines') v = String(v).split('\n').map(x => x.trim()).filter(Boolean);
    if (type === 'json') {
      try { v = JSON.parse(v); tg.classList.remove('bad'); tg.removeAttribute('aria-invalid'); badJson.delete(path); } catch {
        tg.classList.add('bad'); tg.setAttribute('aria-invalid', 'true'); badJson.add(path);
        el.querySelector('#save').disabled = el.querySelector('#try').disabled = true;
        el.querySelector('#errs').innerHTML = `<li>${esc(t('{field}: not valid JSON — fix it to save', { field: path }))}</li>`;
        return;
      }
    }
    const m = path.match(/^(\w+)\.(\d+)\._where$/);           // a fixed IO moves between a GPIO and an expander pin
    if (m) {
      const row = draft[m[1]][Number(m[2])];
      if (v === 'expander') { delete row.gpio; row.expander = (draft.expanders || [{}])[0].id || 'pcf_1'; row.pin = 0; }
      else { delete row.expander; delete row.pin; row.gpio = 0; }
      render();
    } else {
      setPath(draft, path, v);
      // a field that changes which fields a row has: draw again
      if (/\.(type|chip)$/.test(path) || path === 'network') render();
    }
    changed();
  }
  form.addEventListener('change', onInput);
  form.addEventListener('input', e => { if (e.target.dataset.t !== 'bool' && e.target.tagName !== 'SELECT') onInput(e); });
  form.addEventListener('click', e => {
    const add = e.target.dataset.add, del = e.target.dataset.del;
    if (add) { (draft[add] = draft[add] || []).push(structuredClone(BLANK[add])); render(); changed(); }
    if (del) { const [k, i] = del.split('.'); draft[k].splice(Number(i), 1); if (!draft[k].length && k !== 'fixed' && k !== 'sources') delete draft[k]; render(); changed(); }
  });

  let timer;
  function changed() { el.querySelector('#state').textContent = t('not saved'); clearTimeout(timer); timer = setTimeout(preview, 350); }
  async function preview() {
    const mine = ++seq;                           // an older answer never overwrites a newer one
    try {
      const r = await api('/boards/preview', { method: 'POST', body: JSON.stringify(draft) });
      if (mine !== seq) return;
      el.querySelector('#verdict').textContent = r.errors.length ? t('{n} to fix', { n: r.errors.length }) : t('valid');
      el.querySelector('#verdict').className = 'pill ' + (r.errors.length ? 'bad' : 'ok');
      el.querySelector('#errs').innerHTML = [...[...badJson].map(f => t('{field}: not valid JSON — fix it to save', { field: f })), ...r.errors]
        .map(x => `<li>${esc(x)}</li>`).join('');
      el.querySelector('#save').disabled = el.querySelector('#try').disabled = !!r.errors.length || badJson.size > 0;
      el.querySelector('#pinmap').innerHTML = r.pins.map(p => `<span class="pin ${p.state}" title="${esc(
        [p.why, ...(p.warnings || [])].filter(Boolean).join('\n'))}">${p.gpio}</span>`).join('') +
        `<div class="hint">${[['free', t('free')], ['fixed', t('fixed')], ['reserved', t('reserved')], ['unusable', t('unusable')]].map(([s, l]) => `<span class="pin ${s}">${esc(l)}</span>`).join(' ')} — ${esc(t('hover a pin for its role'))}</div>`;
      el.querySelector('#exp').innerHTML = r.expander_pins.length ? `<h3>${esc(t('Expander pins'))}</h3><div class="pinmap">${r.expander_pins.map(p =>
        `<span class="pin ${p.state}" title="${esc(p.why || t('free'))}">${esc(p.expander)}.${p.pin}</span>`).join('')}</div>` : '';
      el.querySelector('#notyet').textContent = r.not_yet && r.not_yet.length
        ? t('The wizard cannot generate yet: {names} (buzzers, IR and RF come later).', { names: r.not_yet.map(x => x.name).join(', ') }) : '';
    } catch (err) { if (mine === seq) el.querySelector('#errs').innerHTML = `<li>${esc(err.message)}</li>`; }
  }

  el.querySelector('#save').addEventListener('click', async () => {
    try {
      const r = await api(`/boards/${encodeURIComponent(draft.id)}`, { method: 'PUT', body: JSON.stringify(draft) });
      el.querySelector('#state').textContent = r.overrides ? t('saved as {id} (it overrides the built-in profile)', { id: draft.id }) : t('saved as {id}', { id: draft.id });
      clean = JSON.stringify(draft);
      if (!editing) { editing = draft.id; history.replaceState(null, '', `#/boards/${encodeURIComponent(draft.id)}/edit`); }
    } catch (err) {
      fail(err, t('Not saved'));
    }
  });
  el.querySelector('#try').addEventListener('click', async () => {
    const b = el.querySelector('#try');
    b.disabled = true;
    el.querySelector('#state').textContent = t('ESPHome is validating a test configuration on this board…');
    try {
      const r = await api('/boards/try', { method: 'POST', body: JSON.stringify(draft) });
      el.querySelector('#state').textContent = r.ok ? t('ESPHome accepts a configuration on this board.') : t('ESPHome refused it: see why.');
      if (!r.ok) showText(t('ESPHome: what is wrong'), r.problems.join('\n'));
    } catch (err) {
      el.querySelector('#state').textContent = err.detail && err.detail.errors ? err.detail.errors.join('; ') : err.message;
    }
    b.disabled = false;
  });
  el.querySelector('#json').addEventListener('click', () => showText(`${draft.id}.json`, JSON.stringify(draft, null, 1)));

  render();
  preview();
  return () => clearTimeout(timer);
}

async function openDoc() {
  try {
    const r = await fetch('/nodes/docs/board-profiles.md');
    showText(t('How to write a board profile'), r.ok ? await r.text() : t('docs/board-profiles.md in the repository'));
  } catch { showText(t('How to write a board profile'), t('docs/board-profiles.md in the repository')); }
}
