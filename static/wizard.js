// multi-bus-gateway-esphome — the node wizard: a board and a list of IO,
// checked live, saved as an ESPHome configuration, built, installed.
// Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
//
// The server is the authority (POST /specs/preview): this page only offers the
// pins that can do the job and shows what the server says. docs/node-spec.md.
import { $, api, esc, followBuild } from '/nodes/static/common.js';
import { store, subscribe } from '/nodes/static/store.js';
import { when, blobButtons, openBlob, showText } from '/nodes/static/history.js';
import { ask, confirmDlg, fail, promptDlg, toast } from '/nodes/static/ui.js';
import { t } from '/nodes/static/i18n.js';
import { guardLeaving } from '/nodes/static/router.js';

const KINDS = {
  relay: 'Relay', output: 'Output (switch)', input: 'Input', onewire: '1-Wire bus (DS18B20)',
  adc: 'Analog (ADC)', pulse: 'Pulse counter', pwm: 'PWM output', dac: 'Analog out (DAC)', serial_bridge: 'Serial bridge (for MBG)', can: 'CAN bus', status_led: 'Status LED', buzzer: 'Buzzer',
};
// a kind as a person reads it (translated when shown, after the language has loaded)
const kindLabel = k => ({
  relay: t('Relay'), output: t('Output (switch)'), input: t('Input'), onewire: t('1-Wire bus (DS18B20)'),
  adc: t('Analog (ADC)'), pulse: t('Pulse counter'), pwm: t('PWM output'), dac: t('Analog out (DAC)'),
  serial_bridge: t('Serial bridge (for MBG)'), can: t('CAN bus'), status_led: t('Status LED'), buzzer: t('Buzzer'),
}[k] || k);
// what a kind needs from its pin — the same rule as app/nodespec.py _NEEDS
const NEEDS = {
  relay: ['output'], output: ['output'], status_led: ['output'], pwm: ['output', 'pwm'],
  input: ['input'], onewire: ['output'], adc: ['adc'], pulse: ['input', 'interrupt'], dac: ['dac'],
  buzzer: ['output'],
};
const DEFAULTS = {
  relay: {}, output: { restore_mode: 'ALWAYS_OFF' }, status_led: {},
  input: { pull: 'none', inverted: false, debounce_ms: 50 },
  onewire: { update_s: 30, sensors: [] },
  adc: { attenuation: '12db', update_s: 10 },
  pulse: { update_s: 60 },
  pwm: { frequency_hz: 1000 },
  dac: {},
  serial_bridge: { baud: 9600, parity: 'NONE', data_bits: 8, stop_bits: 1, mqtt: 'none' },
  can: { bit_rate: '500KBPS', allow_tx: false, mqtt_send: false, signals: [] },
  buzzer: {},
};
const CAN_RATES = ['10KBPS', '20KBPS', '50KBPS', '100KBPS', '125KBPS', '250KBPS', '500KBPS', '800KBPS', '1000KBPS'];
const CAN_PORT = 4296;
const BUS_KINDS = ['serial_bridge', 'can'];
const canBuses = () => (w.board.buses || []).filter(b => b.type === 'can');
const topic = (io, kind) => `mbg/nodes/${w.spec.mac}/${kind}/${io.id}`;
// a TCP port and the switch for it (on unless tcp: false)
const tcpFields = (i, io, dflt) =>
  `<label class="check"><input type="checkbox" data-i="${i}" data-k="tcp" ${io.tcp === false ? '' : 'checked'}> ${esc(t('TCP port'))}</label>` +
  (io.tcp === false ? '' : field(i, 'port', t('Port'), 'number', `min="1024" max="65535" placeholder="${dflt}"`));
const BAUDS = [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200];
const BRIDGE_PORT = 4196;     // a transparent converter's usual port: MBG's "Find on the LAN" probes it
const uartBuses = () => (w.board.buses || []).filter(b => b.type === 'uart');

const w = { spec: null, board: null, pins: [], xpins: [], profiles: [], reserved: new Set(), ownership: null, opts: {}, timer: null, saved: false,
            savedNames: new Set(), nameTouched: false, savedIds: new Set(), seq: 0, clean: '' };
// changes not saved yet: the page asks before it leaves them
const dirty = () => !!w.spec && w.opts.admin && w.ownership !== 'advanced' && JSON.stringify(w.spec) !== w.clean;
// the ids a saved configuration has: kept when their IO is renamed, so MBG keeps
// each register's address and settings; a new IO's id follows its name
const idsOf = spec => new Set((spec.io || []).flatMap(x => [x.id, ...(x.sensors || []).map(s => s.id), ...(x.signals || []).map(g => g.id)]));

const slug = s => String(s || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '')
  .replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').replace(/^(\d)/, 'io_$1').slice(0, 32) || 'io';
const nodeName = s => String(s || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '')
  .replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 24);

function pinFits(pin, kind) {
  if (!pin) return false;
  return NEEDS[kind].every(n => n === 'adc' || n === 'dac' ? !!pin[n] : pin[n] !== false);
}
function pinLabel(p) {
  const tags = [p.adc, p.touch, p.dac].filter(Boolean).join(' ');
  const flag = p.warnings && p.warnings.length ? ' ⚠' : '';
  return `GPIO${p.gpio}${tags ? ' · ' + tags : ''}${p.output === false ? ' · ' + t('input only') : ''}${flag}`;
}
// where an IO sits, as one value: "17" (a GPIO) or "pcf_out:3" (an expander's pin)
const pinKey = io => io.expander ? `${io.expander}:${io.pin}` : String(io.gpio);
// every pin the spec's IO takes but `except`'s: a bus's own TX/RX/DE too, not only
// an IO's one pin — one list for every allocator, as the server checks
const usedPins = (except = null) => new Set(w.spec.io.filter(x => x !== except).flatMap(x => BUS_KINDS.includes(x.kind)
  ? ['tx', 'rx', 'flow_control'].filter(r => r in x).map(r => String(x[r])) : [pinKey(x)]));
const xpinKey = x => `${x.expander}:${x.pin}`;
const xpinLabel = x => `${x.expander} P${x.pin} · ${x.chip}${x.address ? ' ' + x.address : ''}`;

// ── the view: #/config/new?mac=&family=&board=  or  #/config/<name> ─────────
// a function: the texts are translated when the view opens, after the language has loaded
const template = () => `
  <div class="crumbs"><a href="#/configs">${esc(t('Configurations'))}</a> ›</div>
  <section class="card" id="step-wizard">
    <div id="wz-startbox">
      <h2>${esc(t('New node configuration'))}</h2>
      <p class="hint">${esc(t('A board and its IO become a standard ESPHome configuration. It includes the node core: the node stays in the list, takes commands and updates.'))}</p>
      <div class="row grid">
        <label>${esc(t('Display name'))}<input id="wz-display" placeholder="${esc(t('Boiler room'))}" size="20"></label>
        <label>${esc(t('Network name'))}<input id="wz-name" placeholder="boiler-room" size="18" spellcheck="false">
          <span class="hint">${esc(t('from the display name; a–z 0–9 -. Its hostname and file'))}</span></label>
        <label>${esc(t('Node MAC'))}<input id="wz-mac" placeholder="aabbccddee01" size="14" spellcheck="false"></label>
        <label>${esc(t('Board'))}<select id="wz-board"></select></label>
      </div>
      <div class="row"><button id="wz-start" class="primary">${esc(t('Start'))}</button></div>
    </div>
    <div id="wz-editor" hidden>
      <h2 id="wz-title"></h2>
      <div id="wz-owner"></div>
      <ul class="hint" id="wz-board-notes" lang="en"></ul>
      <div class="row grid">
        <label>${esc(t('Display name'))}<input id="wz-friendly" size="24"></label>
        <label>${esc(t('Fail-safe: outputs OFF after MQTT is lost for (s)'))}
          <input id="wz-failsafe" type="number" min="0" max="3600">
          <span class="hint">${esc(t('0 = off. A node that cannot be told must not keep a pump on.'))}</span></label>
      </div>
      <div id="wz-io"></div>
      <div class="row"><select id="wz-add-kind"></select><button id="wz-add">${esc(t('+ Add'))}</button>
        <select id="wz-preset" aria-label="${esc(t('add from a preset'))}"><option value="">${esc(t('+ From a preset…'))}</option></select>
        <button class="small" id="wz-save-preset" title="${esc(t('keep some of this IO as a preset, to add to other nodes'))}">${esc(t('Save as preset…'))}</button>
        <a href="#" class="small" data-doc="presets.md">${esc(t('presets?'))}</a></div>
      <div class="verdict">
        <span id="wz-verdict" class="pill"></span>
        <!-- the server's own words: English -->
        <ul class="errs" id="wz-errors" lang="en"></ul>
        <ul class="warns" id="wz-warnings" lang="en"></ul>
      </div>
      <details><summary>${esc(t('The configuration (YAML)'))}</summary><pre class="log" id="wz-yaml"></pre></details>
      <div class="row">
        <button id="wz-save">${esc(t('Save'))}</button>
        <button id="wz-build" class="primary">${esc(t('Save & build'))}</button>
        <a id="wz-builder" class="button" target="_blank" rel="noopener" hidden>${esc(t('Edit in ESPHome Builder ↗'))}</a>
        <a id="wz-node" class="button" hidden>${esc(t('The node ›'))}</a>
        <span class="hint" id="wz-state"></span>
      </div>
      <pre class="log" id="wz-log" hidden></pre>
      <div id="wz-versions"></div>
      <div id="wz-install" hidden>
        <div class="row">
          <button id="wz-update" class="primary">${esc(t('Update the node over the network'))}</button>
          <span id="wz-usb"></span>
        </div>
        <p class="hint">${esc(t('Over the network: the node downloads the firmware itself and keeps its Wi-Fi. Over USB: the first time, or a node that cannot be reached.'))}</p>
      </div>
    </div>
  </section>`;

export default async function configView(el, params, opts) {
  el.innerHTML = template();
  w.opts = opts;
  guardLeaving(dirty, () => confirmDlg(t('Unsaved changes'), t('The changes to {name} are not saved. Leave without saving them?', { name: (w.spec && w.spec.name) || '' }),
    { ok: t('Leave them'), danger: true }));
  if (!opts.admin) {
    // a viewer or an operator sees the configuration, read-only
    $('wz-start').disabled = true;
    el.querySelector('.crumbs').insertAdjacentHTML('afterend', `<div class="banner">${esc(t('Read-only: changing a configuration needs the admin role.'))}</div>`);
  }
  w.spec = null;
  w.nameTouched = false;
  const { boards } = await api('/boards');
  w.profiles = boards;
  $('wz-start').addEventListener('click', start);
  // the network name follows the display name until someone edits it by hand
  $('wz-display').addEventListener('input', () => { if (!w.nameTouched) $('wz-name').value = nodeName($('wz-display').value); });
  $('wz-name').addEventListener('input', () => { w.nameTouched = true; });
  $('wz-add').addEventListener('click', () => addIo($('wz-add-kind').value));
  $('wz-preset').addEventListener('change', () => { const id = $('wz-preset').value; $('wz-preset').value = ''; if (id) applyPreset(id); });
  $('wz-save-preset').addEventListener('click', savePreset);
  loadPresets();
  $('wz-save').addEventListener('click', () => save(false));
  $('wz-owner').addEventListener('click', onRoundTrip);
  $('wz-build').addEventListener('click', build);
  $('wz-update').addEventListener('click', updateOverNetwork);
  $('wz-failsafe').addEventListener('input', () => { w.spec.failsafe_s = Number($('wz-failsafe').value); changed(); });
  $('wz-friendly').addEventListener('input', () => { w.spec.friendly_name = $('wz-friendly').value; changed(); });
  $('wz-add-kind').innerHTML = Object.entries(KINDS).filter(([k]) => k !== 'status_led')
    .map(([k]) => `<option value="${k}">${esc(kindLabel(k))}</option>`).join('');
  $('wz-io').addEventListener('input', onIoInput);
  $('wz-io').addEventListener('change', onIoInput);
  $('wz-io').addEventListener('click', onIoClick);
  $('wz-versions').addEventListener('click', onVersionsClick);
  try { w.savedNames = new Set((await api('/specs')).specs.map(s => s.name)); } catch { w.savedNames = new Set(); }

  // a 1-Wire bus's report arrives as the node's state: redraw its row then
  const off = subscribe((what, mac) => {
    if (what === 'state' && w.spec && mac === w.spec.mac && w.spec.io.some(x => x.kind === 'onewire')
        && !$('wz-io').contains(document.activeElement)) renderIo();
  });
  const done = () => { off(); clearTimeout(w.timer); };
  if (params.name && params.name !== 'new') {
    $('wz-startbox').hidden = true;
    await openByName(params.name);
    await seed();
    await versions();
    return done;
  }
  // new: from a node (its MAC, chip family, name in the list) or from the board just identified
  const node = params.mac ? opts.node(params.mac) : null;
  if (params.from) {                               // a clone: another configuration's board and IO
    $('wz-startbox').hidden = true;
    try {
      const src = (await api(`/specs/${encodeURIComponent(params.from)}`)).spec;
      const spec = structuredClone(src);
      spec.friendly_name = params.display || '';
      spec.name = nodeName(params.display || '');
      spec.mac = params.mac || '';
      // a 1-Wire sensor is a physical one, on the other node's wire
      spec.io.forEach(x => { if (x.kind === 'onewire') x.sensors = []; });
      await load(spec, null);
      $('wz-state').textContent = t('a copy of {name}: check it, then save', { name: params.from });
    } catch (e) { fail(e, t('Cannot clone it')); }
    return done;
  }
  if (node && node.config) {                        // it has one already: edit that (one per MAC)
    location.hash = `#/config/${encodeURIComponent(node.config.name)}`;
    return () => {};
  }
  $('wz-mac').value = params.mac || '';
  fillBoards(params.family || (node && node.chip) || '', params.board);
  // the basic image's name (mbg-esp32-1a2b3c) is no name for a configured node
  $('wz-display').value = (node && node.label) || '';
  $('wz-name').value = nodeName((node && node.label) || '');
  $('wz-display').focus();
  return done;
}

// the node's current states (a bus report may predate this page)
async function seed() {
  if (!w.spec || !w.opts.node(w.spec.mac)) return;
  try {
    const n = await api(`/nodes/${w.spec.mac}`);
    const m = store.states.get(w.spec.mac) || new Map();
    for (const [k, v] of Object.entries(n.states || {})) if (!m.has(k)) m.set(k, v);
    store.states.set(w.spec.mac, m);
    renderIo();
  } catch { /* no node yet */ }
}

function fillBoards(family, preferred) {
  const list = w.profiles.filter(b => !family || b.family === family);
  $('wz-board').innerHTML = list.map(b =>
    `<option value="${esc(b.id)}">${esc(b.name)}${b.generic ? '' : ' — ' + esc(b.family)}</option>`).join('');
  const real = (preferred && list.find(b => b.id === preferred)) || list.find(b => !b.generic);
  if (real) $('wz-board').value = real.id;
}

async function start() {
  const display = $('wz-display').value.trim();
  const name = nodeName($('wz-name').value || display);
  $('wz-name').value = name;
  if (!name) { toast(t('Give the node a display name (its network name is made from it).'), 'error'); return; }
  if (w.savedNames.has(name) && !await confirmDlg(t('A configuration with this name exists'), t('There is already a configuration "{name}".\n\nStart replaces it with the board\'s defaults when you save (its IO is lost). Cancel, and open it from Configurations to edit it.', { name }),
      { ok: t('Start anyway'), danger: true })) return;
  try {
    const { spec } = await api('/specs/new', { method: 'POST', body: JSON.stringify(
      { board: $('wz-board').value, name, mac: $('wz-mac').value.trim() }) });
    spec.friendly_name = display || name;
    await load(spec, null);
    if (w.savedNames.has(name)) w.isNew = false;      // replacing it was confirmed above
  } catch (e) { fail(e); }
}

async function openByName(name) {
  try {
    const r = await api(`/specs/${encodeURIComponent(name)}`);
    if (!r.spec) { toast(t('{name}.yaml was not made by the wizard: edit it in ESPHome Builder.', { name }), 'error'); return; }
    await load(r.spec, r.state);
  } catch (e) { fail(e); }
}

async function load(spec, ownership) {
  if (!w.reserved.size) {
    try { w.reserved = new Set((await api('/esphome/names')).names); } catch (e) { /* the server still checks */ }
  }
  if (!w.fields) {
    // what a reading may mean: MBG's canonical and user fields (never a list of our own)
    // only when this service is connected to MBG (no refused request otherwise)
    try { w.fields = (await api('/mbg')).configured ? (await api('/mbg/fields')).fields : {}; } catch (e) { w.fields = {}; }
    let dl = document.getElementById('wz-meanings');
    if (!dl) { dl = document.createElement('datalist'); dl.id = 'wz-meanings'; document.body.appendChild(dl); }
    dl.innerHTML = Object.entries(w.fields).sort(([a], [b]) => a.localeCompare(b)).map(([n, f]) =>
      `<option value="${esc(n)}">${esc([f.description, f.unit].filter(Boolean).join(' · '))}${f.user ? ' ' + esc(t('(yours)')) : ''}</option>`).join('');
  }
  const r = await api(`/boards/${encodeURIComponent(spec.board)}`);
  w.board = r.board;
  w.pins = r.pins;
  w.xpins = r.expander_pins || [];
  w.spec = spec;
  w.ownership = ownership;
  w.saved = ownership === 'managed';
  // not saved yet (Start, a clone): its first save must not replace another by the same name
  w.isNew = ownership == null;
  w.savedIds = w.isNew ? new Set() : idsOf(spec);
  w.clean = JSON.stringify(spec);
  $('wz-editor').hidden = false;
  $('wz-title').textContent = `${spec.name} · ${w.board.name} · ${spec.mac}`;
  $('wz-friendly').value = spec.friendly_name || spec.name;
  $('wz-failsafe').value = spec.failsafe_s ?? 60;
  $('wz-board-notes').innerHTML = (w.board.notes || []).map(n => `<li>${esc(n)}</li>`).join('');
  const builder = w.opts.builderUrl;
  $('wz-builder').hidden = !builder;
  if (builder) $('wz-builder').href = builder;
  $('wz-startbox').hidden = true;
  $('wz-node').hidden = !w.opts.node(spec.mac);
  $('wz-node').href = `#/node/${spec.mac}/config`;
  roundTrip(ownership);
  renderIo();
  lockEditor();
  changed(true);
}

// ── the ESPHome Builder round trip (docs/node-spec.md#esphome-builder-round-trip) ──
// a file edited outside the wizard: see how, then keep it (advanced) or take the wizard's back
function roundTrip(ownership) {
  const name = w.spec.name, builder = w.opts.builderUrl;
  const box = $('wz-owner');
  const link = builder ? ` <a class="button small" href="${esc(builder)}" target="_blank" rel="noopener">ESPHome Builder ↗</a>` : '';
  if (ownership === 'edited') {
    box.innerHTML = `<div class="banner warn"><b>${esc(t('{name}.yaml was edited outside the wizard', { name }))}</b> ${esc(t('(ESPHome Builder, or by hand).'))}
      <span id="wz-edit-stats"></span>
      <div class="row"><button class="small" data-rt="diff">${esc(t('See the changes'))}</button>
        <button class="small primary" data-rt="keep">${esc(t('Keep the edits…'))}</button>
        <button class="small danger" data-rt="back">${esc(t("Take the wizard's back…"))}</button>${link}</div></div>`;
  } else if (ownership === 'advanced') {
    box.innerHTML = `<div class="banner"><b>${esc(t('Advanced:'))}</b> ${esc(t('{name}.yaml is kept as edited in ESPHome Builder. It is built as it is; the wizard shows its spec read-only and never changes the file.', { name }))}
      <div class="row"><button class="small" data-rt="diff">${esc(t('See how it differs'))}</button>
        <button class="small danger" data-rt="back">${esc(t("Take the wizard's back…"))}</button>${link}</div></div>`;
  } else {
    box.innerHTML = ownership === 'foreign' ? `<div class="banner warn">${esc(t('{name}.yaml exists and was not made by the wizard.', { name }))}</div>` : '';
    return;
  }
  api(`/specs/${encodeURIComponent(name)}/edits`).then(e => {
    const st = $('wz-edit-stats');
    if (st) st.textContent = t('+{added} −{removed} lines since the wizard wrote it', { added: e.added, removed: e.removed })
      + (e.wizard_at ? ` (${when(e.wizard_at)})` : '') + '.';
  }).catch(() => {});
}

// an advanced configuration's spec is shown, not edited (it no longer makes the file)
function lockEditor() {
  const on = w.ownership === 'advanced' || !w.opts.admin;
  ['wz-save', 'wz-build', 'wz-save-preset'].forEach(id => { const b = $(id); if (b) b.hidden = !w.opts.admin; });
  ['wz-io', 'wz-add-kind', 'wz-add', 'wz-preset', 'wz-friendly', 'wz-failsafe', ...(w.opts.admin ? [] : ['wz-owner'])].forEach(id => {
    const el = $(id);
    if (!el) return;
    (el.matches('input, select, button') ? [el] : el.querySelectorAll('input, select, button'))
      .forEach(x => { x.disabled = on; });
  });
}

async function onRoundTrip(e) {
  const act = e.target.dataset.rt;
  if (!act) return;
  const name = w.spec.name;
  try {
    if (act === 'diff') {
      const ed = await api(`/specs/${encodeURIComponent(name)}/edits`);
      showText(t("{name}.yaml: the wizard's → the file now", { name }), ed.diff.trim() || t('(no difference)'));
    } else if (act === 'keep') {
      if (!await confirmDlg(t('Keep the edits'), t('Keep {name}.yaml as it is now?\n\nIt becomes advanced: built as it is, edited in ESPHome Builder from now on. The wizard shows it read-only and never changes it, until you take it back.', { name }),
        { ok: t('Keep the edits') })) return;
      await api(`/specs/${encodeURIComponent(name)}/keep`, { method: 'POST' });
      w.ownership = 'advanced';
      roundTrip('advanced');
      lockEditor();
      preview();                          // Save goes off; the file is saved as it is
    } else if (act === 'back') {
      if (!await confirmDlg(t("Take the wizard's back"), t('Write {name}.yaml again from the wizard?\n\nThe edits made outside it are lost (the history keeps the file as it was).', { name }),
        { ok: t('Take it back'), danger: true })) return;
      if (await save(true)) { w.ownership = 'managed'; lockEditor(); preview(); }
    }
  } catch (err) { fail(err); }
}

// ── the IO table ────────────────────────────────────────────────────────────
// the board's own terminal under an IO (on a GPIO or an expander pin), if any
function fixedAt(io) {
  return (w.board.fixed || []).find(f => io.expander ? f.expander === io.expander && f.pin === io.pin
                                                     : f.gpio !== undefined && f.gpio === io.gpio);
}

function pinOptions(io) {
  if (io.kind === 'adc' && w.board.family === 'esp8266') return '<option value="A0">A0</option>';
  const used = usedPins(io);
  const mine = pinKey(io);
  const gpios = w.pins.filter(p => String(p.gpio) === mine || (p.state === 'free' && !used.has(String(p.gpio)) && pinFits(p, io.kind)))
    .map(p => `<option value="${p.gpio}" ${String(p.gpio) === mine ? 'selected' : ''}
      title="${esc((p.warnings || []).join('\n'))}">${esc(pinLabel(p))}${p.state === 'fixed' ? ' · ' + esc(p.why) : ''}</option>`);
  // the board's expander pins that can carry this kind (the server says which)
  const xpins = w.xpins.filter(x => xpinKey(x) === mine || (x.state === 'free' && !used.has(xpinKey(x)) && x.kinds.includes(io.kind)))
    .map(x => `<option value="${esc(xpinKey(x))}" ${xpinKey(x) === mine ? 'selected' : ''}>${esc(xpinLabel(x))}${x.state === 'fixed' ? ' · ' + esc(x.why) : ''}</option>`);
  return (gpios.join('') + (xpins.length ? `<optgroup label="${esc(t('Expander pins'))}">${xpins.join('')}</optgroup>` : ''))
    || `<option value="">${esc(t('no free pin can do this'))}</option>`;
}

// the frame signals a CAN bus decodes on the node, each an entity
function signalsTable(i, io) {
  const heads = [t('Signal'), t('CAN id'), t('ext'), t('byte'), t('len'), t('bit'), t('order'), t('signed'), t('× scale'),
                 t('+ offset'), t('unit'), t('meaning')];
  // every control named by its column and its signal: a table cell alone names nothing
  const named = (g, j) => html => html.replace(/data-k="(\w+)"/g, (m, k) => {
    const col = { name: 0, can_id: 1, ext: 2, byte: 3, length: 4, bit: 5, order: 6, signed: 7, scale: 8, offset: 9, unit: 10, meaning: 11 }[k];
    return col === undefined ? m : `${m} aria-label="${esc(`${heads[col]}: ${g.name || t('signal {n}', { n: j + 1 })}`)}"`;
  });
  const row = (g, j) => named(g, j)(`<tr>
    <td><input data-i="${i}" data-g="${j}" data-k="name" value="${esc(g.name)}" placeholder="${esc(t('name'))}" size="14"></td>
    <td><input data-i="${i}" data-g="${j}" data-k="can_id" value="${esc(g.can_id ?? '')}" placeholder="0x356" size="9" spellcheck="false"></td>
    <td><input type="checkbox" data-i="${i}" data-g="${j}" data-k="ext" ${g.ext ? 'checked' : ''} title="${esc(t('29-bit id'))}"></td>
    <td><input type="number" data-i="${i}" data-g="${j}" data-k="byte" value="${esc(g.byte ?? 0)}" min="0" max="7" style="width:3.5em"></td>
    <td><input type="number" data-i="${i}" data-g="${j}" data-k="length" value="${esc(g.length ?? 2)}" min="1" max="8" style="width:3.5em" ${'bit' in g ? 'disabled' : ''}></td>
    <td><input type="number" data-i="${i}" data-g="${j}" data-k="bit" value="${esc(g.bit ?? '')}" min="0" max="7" placeholder="—" style="width:3.5em" title="${esc(t('one bit of the byte: an on/off entity'))}"></td>
    <td><select data-i="${i}" data-g="${j}" data-k="order"><option value="little" ${g.order !== 'big' ? 'selected' : ''}>${esc(t('little'))}</option>
        <option value="big" ${g.order === 'big' ? 'selected' : ''}>${esc(t('big'))}</option></select></td>
    <td><input type="checkbox" data-i="${i}" data-g="${j}" data-k="signed" ${g.signed ? 'checked' : ''}></td>
    <td><input type="number" step="any" data-i="${i}" data-g="${j}" data-k="scale" value="${esc(g.scale ?? 1)}" style="width:5em"></td>
    <td><input type="number" step="any" data-i="${i}" data-g="${j}" data-k="offset" value="${esc(g.offset ?? 0)}" style="width:4em"></td>
    <td><input data-i="${i}" data-g="${j}" data-k="unit" value="${esc(g.unit ?? '')}" size="4"></td>
    <td>${meaningInput(`data-i="${i}" data-g="${j}"`, g.meaning).replace('size="14"', 'size="10"')}</td>
    <td><code class="hint">${esc(g.id)}</code> <button class="small danger" data-act="del-signal" data-i="${i}" data-g="${j}" aria-label="${esc(t('Remove {name}', { name: g.name || g.id }))}">×</button></td></tr>`);
  return `<div class="signals"><table class="fleet"><thead><tr>${heads.map(h => `<th>${esc(h)}</th>`).join('')}<th></th></tr></thead>
      <tbody>${(io.signals || []).map(row).join('')}</tbody></table>
    <button class="small" data-act="add-signal" data-i="${i}">${esc(t('+ signal'))}</button>
    <span class="hint">${esc(t('Decoded on the node, published as entities (at most once a second each).'))} docs/can-bus.md</span></div>`;
}

// a bridge's own TX/RX/DE on a board without a UART bus: free pins that can do it
function bridgePinOptions(io, role) {
  const used = usedPins(io);
  ['tx', 'rx', 'flow_control'].filter(r => r !== role && r in io).forEach(r => used.add(String(io[r])));
  const need = role === 'rx' ? 'input' : 'output';
  const opts = w.pins.filter(p => p.gpio === io[role] || (p.state === 'free' && !used.has(String(p.gpio)) && p[need] !== false))
    .map(p => `<option value="${p.gpio}" ${p.gpio === io[role] ? 'selected' : ''}>${esc(pinLabel(p))}</option>`).join('');
  return (role === 'flow_control' ? `<option value="" ${io.flow_control === undefined ? 'selected' : ''}>${esc(t('none (auto-direction)'))}</option>` : '') + opts;
}

function addBridge() {
  const mine = w.spec.io.filter(x => x.kind === 'serial_bridge');
  const taken = new Set(mine.map(x => x.bus));
  const ports = new Set(mine.map(x => x.port || BRIDGE_PORT));
  const port = freePort(BRIDGE_PORT);
  const buses = uartBuses();
  const bus = buses.find(b => !taken.has(b.id) && /485/.test(b.label || b.id)) || buses.find(b => !taken.has(b.id));
  if (buses.length && !bus) { toast(t('Every UART bus of this board already has a bridge.'), 'error'); return; }
  const io = { kind: 'serial_bridge', name: bus ? (bus.label || bus.id).toUpperCase() : `RS485 ${mine.length + 1}`,
               ...structuredClone(DEFAULTS.serial_bridge) };
  if (port !== BRIDGE_PORT) io.port = port;
  if (bus) io.bus = bus.id;
  else {
    // a generic board: two free pins that can be TX (output) and RX (input), no DE
    const used = usedPins();
    const free = w.pins.filter(p => p.state === 'free' && !used.has(String(p.gpio)) && !(p.warnings || []).length);
    const tx = free.find(p => p.output !== false);
    const rx = free.find(p => p !== tx && p.input !== false);
    if (!tx || !rx) { toast(t('No two free pins for TX and RX on this board.'), 'error'); return; }
    io.tx = tx.gpio; io.rx = rx.gpio;
  }
  io.id = uniqueId(io.name);
  w.spec.io.push(io);
  renderIo();
  changed();
}

function field(i, key, label, type = 'text', extra = '') {
  const io = w.spec.io[i];
  const v = io[key] ?? '';
  if (type === 'check') {
    return `<label class="check"><input type="checkbox" data-i="${i}" data-k="${key}" ${v ? 'checked' : ''} ${extra}> ${label}</label>`;
  }
  return `<label>${label}<input data-i="${i}" data-k="${key}" type="${type}" value="${esc(v)}" ${extra}></label>`;
}
function select(i, key, label, options) {
  const v = w.spec.io[i][key];
  return `<label>${label}<select data-i="${i}" data-k="${key}">${options.map(([val, txt]) =>
    `<option value="${val}" ${String(v) === String(val) ? 'selected' : ''}>${esc(txt)}</option>`).join('')}</select></label>`;
}

// what the reading means in MBG: one of its canonical or user fields (the
// template names the register by it, once per node). docs/mbg-integration.md
const MEANING_KINDS = ['relay', 'output', 'input', 'adc', 'pulse', 'pwm', 'dac'];
function meaningInput(attrs, value) {
  return `<input ${attrs} data-k="meaning" list="wz-meanings" value="${esc(value ?? '')}" placeholder="—" size="14" spellcheck="false"
    title="${esc(t('What it means in MBG: a canonical or user field (e.g. supply_temp). MBG names the reading by it.'))}">`;
}
function meaningField(i) {
  const io = w.spec.io[i];
  return MEANING_KINDS.includes(io.kind) ? `<label>${esc(t('Meaning in MBG'))} ${meaningInput(`data-i="${i}"`, io.meaning)}</label>` : '';
}

// a local frost guard (docs/adr/0011): only while the fail-safe holds, the
// relay follows a 1-Wire sensor of this node; a sensor missing means ON
function guardFields(i, io) {
  const sensors = w.spec.io.filter(x => x.kind === 'onewire').flatMap(x => x.sensors || []);
  const g = io.guard && typeof io.guard === 'object' ? io.guard : null;
  const num = (k, label) => `<label>${label}<input data-i="${i}" data-guard="${k}" type="number" step="0.5" value="${esc(g[k] ?? '')}" size="4"></label>`;
  return `<label title="${esc(t('Only while MQTT is lost: ON below, OFF above, from this sensor; a sensor missing means ON'))}">${esc(t('Frost guard'))}
      <select data-i="${i}" data-guard="sensor"><option value="">${esc(t('none'))}</option>
      ${sensors.map(s => `<option value="${esc(s.id)}" ${g && g.sensor === s.id ? 'selected' : ''}>${esc(s.name || s.id)}${s.address ? '' : ' ' + esc(t('(no address yet)'))}</option>`).join('')}</select></label>` +
    (g ? num('on_below', esc(t('ON below °C'))) + num('off_above', esc(t('OFF above °C'))) : '');
}

function kindFields(i) {
  const io = w.spec.io[i];
  switch (io.kind) {
    case 'relay': case 'output':
      return field(i, 'interlock', t('Interlock group'), 'text', `placeholder="${esc(t('none'))}" size="10"`) + guardFields(i, io);
    case 'buzzer': {
      const inputs = w.spec.io.filter(x => x.kind === 'input' && x.enabled !== false);
      return `<label>${esc(t('Mute input'))}<select data-i="${i}" data-k="mute_input"><option value="">${esc(t('none'))}</option>
          ${inputs.map(x => `<option value="${esc(x.id)}" ${io.mute_input === x.id ? 'selected' : ''}>${esc(x.name || x.id)}</option>`).join('')}</select></label>` +
        field(i, 'comms_loss_s', t('Warn after MQTT lost, s'), 'number', `min="0" max="86400" placeholder="600" title="${esc(t('the node beeps once a minute when the gateway has been away this long (0: never)'))}"`) +
        field(i, 'tone_hz', t('Tone Hz'), 'number', `min="0" max="20000" placeholder="0" title="${esc(t('0 for an active buzzer; a passive one needs a tone (2000–4000)'))}"`) +
        `<span class="hint">${esc(t('MBG sets off, warning (a beep a minute) or critical (beep-beep-beep); mute silences it until the pattern changes.'))}</span>`;
    }
    case 'input':
      return select(i, 'pull', t('Pull'), [['none', t('none')], ['up', t('up')], ['down', t('down')]]) +
        field(i, 'debounce_ms', t('Debounce ms'), 'number', 'min="0" max="10000"') + field(i, 'inverted', t('Inverted'), 'check');
    case 'onewire': {
      const found = foundOn(io.id);
      const have = new Set((io.sensors || []).map(s => String(s.address).toLowerCase()));
      const seen = found ? new Set(found.map(d => d.address)) : null;
      return field(i, 'update_s', t('Every s'), 'number', 'min="1"') +
        `<div class="sensors">${(io.sensors || []).map((s, j) => `<div class="row">
          <input data-i="${i}" data-s="${j}" data-k="name" value="${esc(s.name)}" placeholder="${esc(t('name'))}" aria-label="${esc(t('Sensor {n}: name', { n: j + 1 }))}">
          <input data-i="${i}" data-s="${j}" data-k="address" value="${esc(s.address)}" placeholder="${esc(t('0x…(16 hex)'))}" size="20" spellcheck="false" aria-label="${esc(t('Sensor {n}: address', { n: j + 1 }))}">
          ${meaningInput(`data-i="${i}" data-s="${j}"`, s.meaning)}
          ${seen && s.address ? (seen.has(String(s.address).toLowerCase()) ? `<span class="pill ok" title="${esc(t('the node sees it on the bus'))}">${esc(t('on the bus'))}</span>`
                                                                            : `<span class="pill bad" title="${esc(t('the node does not see it: unplugged, a broken wire, or the wrong address'))}">${esc(t('not found'))}</span>`) : ''}
          <button class="small danger" data-act="del-sensor" data-i="${i}" data-s="${j}" aria-label="${esc(t('Remove {name}', { name: s.name || s.address || '' }))}">×</button></div>`).join('')}
          ${found === null
            ? `<p class="hint">${esc(t('Save & update the node with this bus: it reports the sensors it finds, and they appear here to add.'))}</p>`
            : `<div class="found">${found.filter(d => !have.has(d.address)).map(d => `<div class="row">
                 <code>${esc(d.address)}</code> <span class="hint">${esc(d.family)}</span>
                 <button class="small primary" data-act="add-found" data-i="${i}" data-addr="${esc(d.address)}">${esc(t('Add'))}</button></div>`).join('')
                || `<span class="hint">${esc(t('every sensor the node found is configured'))}</span>`}
               <span class="hint">${esc(t('found {n} on the bus', { n: found.length }))}</span></div>`}
          <div class="row"><button class="small" data-act="add-sensor" data-i="${i}">${esc(t('+ by address'))}</button>
            ${found !== null ? `<button class="small" data-act="rescan" data-i="${i}" title="${esc(t('the node searches its buses again (a sensor added since boot)'))}">${esc(t('Rescan'))}</button>` : ''}</div></div>`;
    }
    case 'adc': {
      const scale = ((fixedAt(io) || {}).electrical || {}).scale;
      return (scale ? `<span class="hint" title="${esc(t("the board's divider, applied before your multiply/offset"))}">${esc(t('board scale'))}${scale.unit ? ' → ' + esc(scale.unit) : ''}</span>` : '') +
        (w.board.family !== 'esp8266'
        ? select(i, 'attenuation', t('Range'), [['0db', '0–1.1 V'], ['2.5db', '0–1.5 V'], ['6db', '0–2.2 V'], ['12db', '0–3.1 V']]) : '') +
        field(i, 'multiply', t('× multiply'), 'number', 'step="any"') + field(i, 'offset', t('+ offset'), 'number', 'step="any"') +
        field(i, 'unit', t('Unit'), 'text', 'size="6"') + field(i, 'update_s', t('Every s'), 'number', 'min="1"');
    }
    case 'serial_bridge': {
      const buses = uartBuses();
      const where = buses.length
        ? `<label>${esc(t('Bus'))}<select data-i="${i}" data-k="bus">${buses.map(b => `<option value="${esc(b.id)}" ${io.bus === b.id ? 'selected' : ''}>
            ${esc(b.label || b.id)} · TX ${b.tx} RX ${b.rx}${b.flow_control !== undefined ? ' DE ' + b.flow_control : ''}</option>`).join('')}</select></label>`
        : ['tx', 'rx', 'flow_control'].map(r => `<label>${r === 'flow_control' ? esc(t('DE (optional)')) : r.toUpperCase()}
            <select data-i="${i}" data-k="${r}">${bridgePinOptions(io, r)}</select></label>`).join('');
      return where +
        select(i, 'baud', t('Baud'), BAUDS.map(b => [b, b])) +
        select(i, 'parity', t('Parity'), [['NONE', t('none')], ['EVEN', t('even')], ['ODD', t('odd')]]) +
        select(i, 'data_bits', t('Data'), [[8, 8], [7, 7]]) + select(i, 'stop_bits', t('Stop'), [[1, 1], [2, 2]]) +
        tcpFields(i, io, BRIDGE_PORT) +
        (io.tcp === false ? '' : field(i, 'answer_ms', t('Answer within ms'), 'number',
          `min="100" max="10000" placeholder="3000" title="${esc(t("How long MBG's request owns the line: at least MBG's timeout for these devices"))}"`)) +
        select(i, 'mqtt', t('MQTT'), [['none', t('off')], ['read', t('reads (Modbus 1–4)')], ['read_write', t('reads and writes')]]) +
        (io.tcp === false ? '' : `<span class="hint">${esc(t("In MBG: Devices → Add bridge → transparent, this node's IP, port {port}.", { port: io.port || BRIDGE_PORT }))}</span>`) +
        (io.mqtt && io.mqtt !== 'none' ? `<span class="hint">MQTT: <code>${esc(topic(io, 'serial'))}/command</code> → <code>…/state</code> (docs: rs485-bridge.md)</span>` : '');
    }
    case 'can': {
      const buses = canBuses();
      const where = buses.length
        ? `<label>${esc(t('Bus'))}<select data-i="${i}" data-k="bus">${buses.map(b => `<option value="${esc(b.id)}" ${io.bus === b.id ? 'selected' : ''}>
            ${esc(b.label || b.id)} · ${esc(b.driver || 'esp32_can')}</option>`).join('')}</select></label>`
        : ['tx', 'rx'].map(r => `<label>${r.toUpperCase()}<select data-i="${i}" data-k="${r}">${bridgePinOptions(io, r)}</select></label>`).join('');
      return where + select(i, 'bit_rate', t('Bit rate'), CAN_RATES.map(r => [r, r.replace('KBPS', ' kbit/s')])) +
        tcpFields(i, io, CAN_PORT) +
        field(i, 'allow_tx', t('Allow sending'), 'check') +
        (io.allow_tx ? field(i, 'tx_ids', t('Only these ids'), 'text', `placeholder="${esc(t('0x351, 0x35E (empty: any)'))}" size="22"`) +
                       field(i, 'mqtt_send', t('Send from MQTT'), 'check') : '') +
        `<span class="hint">${esc(io.allow_tx ? t('The node may transmit: a wrong frame can stop an inverter. List the ids.')
                                              : t('Listen-only: the controller cannot transmit at all.'))}
          ${io.tcp === false ? '' : ' ' + esc(t('SLCAN on port {port} (python-can, SavvyCAN, MBG).', { port: io.port || CAN_PORT }))}
          ${io.mqtt_send ? ` MQTT: <code>${esc(topic(io, 'can'))}/command</code> → <code>…/state</code>.` : ''}</span>` +
        signalsTable(i, io);
    }
    case 'dac': {
      const rng = ((fixedAt(io) || {}).electrical || {}).range;
      return `<span class="hint">${esc(/^0-[\d.]+V$/.test(rng || '') ? t('set in volts ({range}); 0 on the fail-safe', { range: rng }) : t('set in %; 0 on the fail-safe'))}</span>`;
    }
    case 'pulse':
      return field(i, 'multiply', t('× multiply'), 'number', 'step="any"') + field(i, 'unit', t('Unit'), 'text', 'size="6"') +
        field(i, 'update_s', t('Every s'), 'number', 'min="1"');
    case 'pwm':
      return field(i, 'frequency_hz', t('Hz'), 'number', 'min="1" max="40000"');
    default: return '';
  }
}

// each kind's section in docs/wiring.md (opened in the help panel)
const WIRING = { relay: 'relay', output: 'output', input: 'input', onewire: '1-wire-ds18b20', adc: 'analog-input',
                 pulse: 'pulse-counter', pwm: 'pwm-output', dac: 'dac-output-010-v', serial_bridge: 'rs485-bridge', can: 'can-bus',
                 buzzer: 'buzzer' };

// what the board puts between the pin and the terminal, from its profile
const rangeLabel = r => ({ dry_contact: t('dry contact'), relay_250VAC_10A: t('relay contact, 250 V AC 10 A'),
                           relay_250VAC_5A: t('relay contact, 250 V AC 5 A'), mosfet_12_24V: t('MOSFET output, 12–24 V'),
                           ssr: t('solid-state relay'), ntc: t('NTC thermistor') }[r] || r);
function terminal(fx) {
  const e = fx && fx.electrical;
  if (!e) return '';
  const sc = e.scale || {};
  const bits = [e.range && rangeLabel(e.range), e.optocoupled && t('optocoupled'), e.onboard_pullup && t('pull-up on the board'),
                (sc.multiply || sc.calibrate_linear) && (sc.unit ? t("scaled to {unit} by the board's divider", { unit: sc.unit }) : t("scaled by the board's divider"))].filter(Boolean);
  return bits.length ? `<div class="hint terminal">${esc(t('Terminal:'))} ${esc(bits.join(' · '))}${e.note ? ` — <span lang="en">${esc(e.note)}</span>` : ''}</div>` : '';
}

function renderIo() {
  $('wz-io').innerHTML = w.spec.io.map((io, i) => {
    const fx = fixedAt(io);
    return `<div class="io ${io.enabled === false ? 'off' : ''}" data-row="${i}">
      <div class="io-head">
        <span class="pill">${esc(kindLabel(io.kind))}</span>
        ${io.kind === 'status_led' ? `<b>${esc(t('Status LED'))}</b>` : `<input class="io-name" data-i="${i}" data-k="name" value="${esc(io.name)}" placeholder="${esc(t('name'))}"
            aria-label="${esc(t('Name of {kind} {id}', { kind: kindLabel(io.kind), id: io.id }))}" aria-describedby="wz-msg-${i}">`}
        ${BUS_KINDS.includes(io.kind) ? '' : `<select data-i="${i}" data-k="gpio" aria-label="${esc(t('Pin of {name}', { name: io.name || io.id }))}" ${fx ? `disabled title="${esc(t('wired by the board'))}"` : ''}>${pinOptions(io)}</select>`}
        ${fx ? `<label class="check"><input type="checkbox" data-i="${i}" data-k="enabled" ${io.enabled === false ? '' : 'checked'} aria-label="${esc(t('Use {name}', { name: io.name || io.id }))}"> ${esc(t('use'))}</label>`
             : `<button class="small danger" data-act="del" data-i="${i}" title="${esc(t('remove'))}" aria-label="${esc(t('Remove {name}', { name: io.name || io.id }))}">×</button>`}
        <code class="hint">${esc(io.id)}</code>
        ${WIRING[io.kind] ? `<a href="#" class="small wire" data-doc="wiring.md#${WIRING[io.kind]}" title="${esc(t('pull-ups, ratings, terminations: how to wire it'))}">${esc(t('How to wire'))}</a>` : ''}
      </div>
      ${terminal(fx)}
      <div class="io-opts row grid">${kindFields(i)}${meaningField(i)}</div>
      <ul class="io-msgs" id="wz-msg-${i}" lang="en"></ul>
    </div>`;
  }).join('') || `<p class="hint">${esc(t('No IO yet: + Add one.'))}</p>`;
  if (w.ownership === 'advanced' || !w.opts.admin) lockEditor();
}

// ── presets (docs/presets.md): a group of IO, added in one go ───────────────
async function loadPresets() {
  try { w.presets = (await api('/presets')).presets; } catch { w.presets = []; }
  const sel = $('wz-preset');
  if (sel) sel.innerHTML = `<option value="">${esc(t('+ From a preset…'))}</option>` + w.presets.map(p =>
    `<option value="${esc(p.id)}" title="${esc(p.description)}">${esc(p.name)}${p.source === 'custom' ? ' ' + esc(t('(yours)')) : ''}</option>`).join('');
}

function freeName(name) {
  const names = new Set(w.spec.io.map(x => String(x.name || '').toLowerCase()));
  let n = name, i = 2;
  while (names.has(n.toLowerCase())) n = `${name} ${i++}`;
  return n;
}

async function applyPreset(id) {
  const p = (w.presets || []).find(x => x.id === id);
  if (!p) return;
  // where each IO goes, shown before anything changes: a terminal of the
  // board left unused first, then one still as the board named and set it; never a
  // bare GPIO on a board whose terminals of that kind are all in use
  const taken = new Set(), plan = [];
  const where = x => x.expander ? `${x.expander}:${x.pin}` : x.gpio !== undefined ? `GPIO${x.gpio}` : kindLabel(x.kind);
  for (const item of p.io) {
    const ok = x => x.kind === item.kind && fixedAt(x) && !taken.has(x);
    const fixed = w.spec.io.find(x => ok(x) && x.enabled === false)
      || w.spec.io.find(x => ok(x) && x.name === fixedAt(x).name && !x.meaning && !x.interlock);
    if (fixed) taken.add(fixed);
    plan.push({ item, fixed, full: !fixed && w.spec.io.some(x => x.kind === item.kind && fixedAt(x)) });
  }
  const lines = plan.map(({ item, fixed, full }) => `${item.name} → ${fixed ? `${fixed.name} (${where(fixed)})`
    : full ? t('nothing: every {kind} terminal of this board is in use', { kind: kindLabel(item.kind) }) : t('a free pin')}`);
  if (!await confirmDlg(t('Add the preset {name}', { name: p.name }), lines.join('\n'), { ok: t('Add') })) return;
  const placed = [], missed = [];
  for (const { item, fixed, full } of plan) {
    const { kind, name, note, ...opts } = item;
    let io;
    if (full) { missed.push(name); continue; }
    if (fixed) {
      io = fixed;
      io.enabled = true;
    } else {
      const before = w.spec.io.length;
      addIo(kind, true);
      if (w.spec.io.length === before) { missed.push(name); continue; }
      io = w.spec.io[w.spec.io.length - 1];
    }
    io.name = freeName(name);
    if (!fixed) io.id = uniqueId(io.name, io);
    Object.assign(io, structuredClone(opts));
    placed.push(`${io.name} (${where(io)})`);
  }
  renderIo();
  changed();
  if (placed.length) toast(`${p.name}: ${placed.join(', ')}`, 'ok');
  if (missed.length) toast(t('{preset}: no free pin for {names}', { preset: p.name, names: missed.join(', ') }), 'error');
}

async function savePreset() {
  const rows = w.spec.io.filter(x => !['status_led', 'serial_bridge', 'can'].includes(x.kind) && x.enabled !== false);
  if (!rows.length) { toast(t('Nothing here to keep as a preset: add relays, inputs or sensors first.'), 'error'); return; }
  const v = await ask({ title: t('Save as preset'), ok: t('Save'), cancel: t('Cancel'), fields: [
      { id: 'name', label: t('Name'), placeholder: t('Pump circuit') },
      { id: 'description', label: t('What it is for'), placeholder: t('a pump on a relay and its supply/return temperatures') }],
    html: `<p class="hint">${esc(t('Which IO (their names, kinds and settings; never their pins, never 1-Wire addresses):'))}</p>
      <div class="dlg-checks">${rows.map((x, i) => `<label class="check"><input type="checkbox" data-pick="${i}" checked> ${esc(x.name)} <span class="hint">${esc(kindLabel(x.kind))}</span></label>`).join('')}</div>`,
    collect: d => ({ picks: [...d.querySelectorAll('[data-pick]')].filter(c => c.checked).map(c => Number(c.dataset.pick)) }) });
  if (!v) return;
  if (!v.name.trim() || !v.picks.length) { toast(t('A name and at least one IO are needed.'), 'error'); return; }
  const id = slug(v.name).slice(0, 48) || 'preset';
  const io = v.picks.map(i => rows[i]).map(x => {
    const { id: _id, gpio, expander, pin, enabled, sensors, ...rest } = structuredClone(x);
    return rest;
  });
  const existing = (w.presets || []).find(x => x.id === id);
  if (existing && !await confirmDlg(t('Replace the preset?'), t('There is already a preset "{name}" ({id}). Replace it with this one?', { name: existing.name, id }),
    { ok: t('Replace'), danger: true })) return;
  try {
    await api(`/presets/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify({ id, name: v.name.trim(), description: v.description.trim(), io }) });
    toast(t('Saved as the preset "{name}"', { name: v.name.trim() }), 'ok');
    loadPresets();
  } catch (e) { fail(e, t('Not saved')); }
}

function uniqueId(base, except) {
  // never an ESPHome integration's name (ESPHome refuses those ids): fan → fan_2
  const ids = new Set([...w.spec.io.filter(x => x !== except).map(x => x.id), ...w.reserved]);
  // mbg_… ids are the core's: "MBG pump" becomes io_mbg_pump (suffixing alone looped for ever)
  let stem = slug(base);
  if (stem.startsWith('mbg_')) stem = `io_${stem}`.slice(0, 32);
  let id = stem, n = 2;
  while (ids.has(id)) id = `${stem.slice(0, 28)}_${n++}`;
  return id;
}

function freePort(start) {
  const ports = new Set(w.spec.io.filter(x => BUS_KINDS.includes(x.kind) && x.tcp !== false)
    .map(x => x.port || (x.kind === 'can' ? CAN_PORT : BRIDGE_PORT)));
  let port = start;
  while (ports.has(port)) port++;
  return port;
}

function addCan() {
  const taken = new Set(w.spec.io.filter(x => x.kind === 'can').map(x => x.bus));
  const buses = canBuses();
  const bus = buses.find(b => !taken.has(b.id));
  if (buses.length && !bus) { toast(t('Every CAN bus of this board is already used.'), 'error'); return; }
  const io = { kind: 'can', name: bus ? (bus.label || bus.id).toUpperCase() : 'CAN', ...structuredClone(DEFAULTS.can) };
  const port = freePort(CAN_PORT);
  if (port !== CAN_PORT) io.port = port;
  if (bus) io.bus = bus.id;
  else {
    const used = usedPins();
    const free = w.pins.filter(p => p.state === 'free' && !used.has(String(p.gpio)) && !(p.warnings || []).length);
    const tx = free.find(p => p.output !== false);
    const rx = free.find(p => p !== tx && p.input !== false);
    if (!tx || !rx) { toast(t('No two free pins for the CAN transceiver.'), 'error'); return; }
    io.tx = tx.gpio; io.rx = rx.gpio;
  }
  io.id = uniqueId(io.name);
  w.spec.io.push(io);
  renderIo();
  changed();
}

function addIo(kind, quiet = false) {
  if (kind === 'serial_bridge') return addBridge();
  if (kind === 'can') return addCan();
  const used = usedPins();
  // a free GPIO without caveats, then any free GPIO, then a free expander pin that carries the kind
  const free = p => p.state === 'free' && !used.has(String(p.gpio)) && pinFits(p, kind);
  const pin = kind === 'adc' && w.board.family === 'esp8266' ? { gpio: 'A0' }
    : w.pins.find(p => free(p) && !(p.warnings || []).length) || w.pins.find(free);
  const xpin = !pin && w.xpins.find(x => x.state === 'free' && !used.has(xpinKey(x)) && x.kinds.includes(kind));
  if (!pin && !xpin) { if (!quiet) toast(t('No free pin on this board can be a {kind}.', { kind: kindLabel(kind).toLowerCase() }), 'error'); return; }
  const n = w.spec.io.filter(x => x.kind === kind).length + 1;
  // the new IO's name is the user's own: in their language
  const base = { onewire: t('Bus'), adc: t('Analog'), pulse: t('Counter'), pwm: 'PWM', dac: 'DAC' }[kind] || kindLabel(kind).replace(/ \(.*/, '');
  const where = pin ? { gpio: pin.gpio } : { expander: xpin.expander, pin: xpin.pin };
  const io = { kind, name: `${base} ${n}`, ...where, ...structuredClone(DEFAULTS[kind]) };
  io.id = uniqueId(io.name);
  w.spec.io.push(io);
  if (quiet) return;                      // a preset adds several, then draws once
  renderIo();
  changed();
}

function onIoInput(e) {
  const tg = e.target;
  const i = Number(tg.dataset.i);
  if (!Number.isNaN(i) && tg.dataset.guard) {
    const io = w.spec.io[i], k = tg.dataset.guard;
    if (k === 'sensor') {
      if (e.type !== 'change') return;
      if (!tg.value) delete io.guard;
      else io.guard = { on_below: 3, off_above: 6, ...(io.guard || {}), sensor: tg.value };
      renderIo();
    } else if (io.guard) {
      if (tg.value === '') delete io.guard[k]; else io.guard[k] = Number(tg.value);
    }
    changed();
    return;
  }
  if (Number.isNaN(i) || !tg.dataset.k) return;
  const io = w.spec.io[i];
  let v = tg.type === 'checkbox' ? tg.checked : tg.value;
  if (tg.dataset.s !== undefined) {
    const s = io.sensors[Number(tg.dataset.s)];
    if (tg.dataset.k === 'meaning' && !String(v).trim()) delete s.meaning;
    else s[tg.dataset.k] = tg.dataset.k === 'meaning' ? String(v).trim() : v;
    if (tg.dataset.k === 'name' && !w.savedIds.has(s.id)) s.id = uniqueSensorId(io, s, v);
    changed();
    return;
  }
  if (tg.dataset.g !== undefined) {
    // a CAN signal's field
    const g = io.signals[Number(tg.dataset.g)];
    const k = tg.dataset.k;
    if (tg.type === 'checkbox') { if (v) g[k] = true; else delete g[k]; }
    else if (k === 'can_id') g[k] = /^\d+$/.test(v) ? Number(v) : v.trim();
    else if (tg.type === 'number' || tg.tagName === 'SELECT' && k !== 'order') {
      if (v === '') delete g[k]; else g[k] = Number(v);
    } else if (v === '' && (k === 'unit' || k === 'meaning')) delete g[k];
    else g[k] = k === 'meaning' ? String(v).trim() : v;
    if (k === 'name' && !w.savedIds.has(g.id)) {
      g.id = uniqueSignalId(io, g, v);
      const code = tg.closest('tr') && tg.closest('tr').querySelector('code');
      if (code) code.textContent = g.id;
    }
    if (k === 'bit' && e.type === 'change') renderIo();
    changed();
    return;
  }
  const k = tg.dataset.k;
  if (k === 'tx_ids') {
    const ids = String(v).split(/[\s,;]+/).filter(Boolean);
    if (ids.length) io.tx_ids = ids; else delete io.tx_ids;
    changed();
    return;
  }
  if (['tcp', 'allow_tx', 'mqtt_send'].includes(k)) {
    if (e.type !== 'change') return;
    if (k === 'tcp') { if (v) delete io.tcp; else io.tcp = false; }
    else io[k] = v;
    if (k === 'allow_tx' && !v) { delete io.mqtt_send; delete io.tx_ids; }
    renderIo();
    changed();
    return;
  }
  if (k === 'gpio') {
    // a GPIO, A0, or an expander pin ("pcf_out:3"); once, on change (a select fires input too)
    if (e.type !== 'change') return;
    delete io.gpio; delete io.expander; delete io.pin;
    if (v.includes(':')) { const [x, n] = v.split(':'); io.expander = x; io.pin = Number(n); }
    else io.gpio = v === 'A0' ? 'A0' : Number(v);
    renderIo();
    changed();
    return;
  } else if (['tx', 'rx', 'flow_control'].includes(k)) {
    if (e.type !== 'change') return;
    if (v === '') delete io[k]; else io[k] = Number(v);
    renderIo();
    changed();
    return;
  } else if (['baud', 'data_bits', 'stop_bits'].includes(k)) v = Number(v);
  else if (tg.type === 'number') { if (v === '') { delete io[k]; changed(); return; } v = Number(v); }
  else if (k === 'interlock' || k === 'unit' || k === 'meaning' || k === 'mute_input') v = String(v).trim() || null;
  if (v === null) delete io[k]; else io[k] = v;
  if (k === 'name' && e.type === 'input' && !fixedAt(io) && !w.savedIds.has(io.id)) {
    io.id = uniqueId(v, io);
    const code = tg.closest('.io') && tg.closest('.io').querySelector('.io-head code');
    if (code) code.textContent = io.id;
  }
  changed();
}

function uniqueSignalId(io, g, name) {
  const taken = new Set([...w.reserved, ...w.spec.io.map(x => x.id), ...w.spec.io.flatMap(x => (x.signals || []).filter(y => y !== g).map(y => y.id))]);
  let id = slug(`${io.id}_${name}`), n = 2;
  while (taken.has(id)) id = `${slug(`${io.id}_${name}`).slice(0, 28)}_${n++}`;
  return id;
}

function uniqueSensorId(io, s, name) {
  const taken = new Set([...w.reserved, ...w.spec.io.map(x => x.id), ...(io.sensors || []).filter(x => x !== s).map(x => x.id)]);
  let id = slug(name), n = 2;
  while (taken.has(id)) id = `${slug(name).slice(0, 28)}_${n++}`;
  return id;
}

function onIoClick(e) {
  const b = e.target.closest('button[data-act]');
  if (!b) return;
  const i = Number(b.dataset.i);
  const io = w.spec.io[i];
  if (b.dataset.act === 'del') w.spec.io.splice(i, 1);
  if (b.dataset.act === 'add-sensor') {
    io.sensors = io.sensors || [];
    const s = { name: `${io.name} ${io.sensors.length + 1}`, address: '' };
    s.id = uniqueSensorId(io, s, s.name);
    io.sensors.push(s);
  }
  if (b.dataset.act === 'del-sensor') io.sensors.splice(Number(b.dataset.s), 1);
  if (b.dataset.act === 'add-signal') {
    io.signals = io.signals || [];
    const g = { name: `${t('Signal')} ${io.signals.length + 1}`, can_id: '0x100', byte: 0, length: 2 };
    g.id = uniqueSignalId(io, g, g.name);
    io.signals.push(g);
  }
  if (b.dataset.act === 'del-signal') io.signals.splice(Number(b.dataset.g), 1);
  if (b.dataset.act === 'add-found') {
    io.sensors = io.sensors || [];
    const s = { name: `${io.name} ${io.sensors.length + 1}`, address: b.dataset.addr };
    s.id = uniqueSensorId(io, s, s.name);
    io.sensors.push(s);
  }
  if (b.dataset.act === 'rescan') {
    api(`/nodes/${w.spec.mac}/commands`, { method: 'POST', body: JSON.stringify({ action: 'onewire_scan' }) })
      .then(() => { $('wz-state').textContent = t('the node is searching its buses…'); })
      .catch(e => fail(e));
    return;
  }
  renderIo();
  changed();
}

// ── versions and builds (the history) ──────────────────────────────────────
async function versions() {
  if (!w.spec) return;
  let r;
  try { r = await api(`/specs/${encodeURIComponent(w.spec.name)}/versions`); } catch { return; }
  const v = r.versions, b = r.builds;
  if (!v.length && !b.length) { $('wz-versions').innerHTML = ''; return; }
  $('wz-versions').innerHTML = `<details><summary>${esc(t('Versions ({v}) and builds ({b})', { v: v.length, b: b.length }))}</summary>
    <h3>${esc(t('Versions'))}</h3><div class="table-wrap"><table class="fleet"><tbody>${v.map((x, i) => `<tr>
      <td class="hint">${esc(when(x.at))}</td><td>${esc(x.by)}</td>
      <td>${x.restored_from ? esc(t('restored')) : x.diff ? `+${x.diff.added} −${x.diff.removed}` : ''}${i === 0 ? ` <span class="pill ok">${esc(t('current'))}</span>` : ''}</td>
      <td>${blobButtons(x)}</td>
      <td>${i ? `<button class="small" data-diff="${esc(x.id)}">${esc(t('Diff with current'))}</button>
                 <button class="small" data-restore="${esc(x.id)}">${esc(t('Restore'))}</button>` : ''}</td></tr>`).join('')}</tbody></table></div>
    <h3>${esc(t('Builds'))}</h3><div class="table-wrap"><table class="fleet"><tbody>${b.map(x => `<tr>
      <td class="hint">${esc(when(x.ended || x.at))}</td><td>${esc(x.by || '')}</td>
      <td><span class="pill ${x.status === 'success' ? 'ok' : 'bad'}">${esc(x.status)}</span></td>
      <td><code>${esc(String(x.identity || '').slice(0, 12))}</code>${x.firmware_kept ? ` <span class="hint">${esc(t('firmware kept'))}</span>` : ''}</td>
      <td>${blobButtons(x)}</td></tr>`).join('') || `<tr><td class="hint">${esc(t('none yet'))}</td></tr>`}</tbody></table></div>
    <p class="hint">${esc(t('Restore saves that version again as the current one (it is itself recorded). A node is rolled back from its page: Firmware → Install this build.'))}</p></details>`;
}

async function onVersionsClick(e) {
  const tg = e.target;
  try {
    if (tg.dataset.blob) return openBlob(tg);
    if (tg.dataset.diff) {
      const r = await fetch(`/nodes/api/specs/${encodeURIComponent(w.spec.name)}/diff?a=${tg.dataset.diff}`);
      if (!r.ok) throw new Error(r.status === 403 ? t('Diffs need the admin role.') : `${r.status}`);
      showText(t('{name}: that version → now', { name: w.spec.name }), (await r.text()).trim() || t('(no difference)'));
    }
    if (tg.dataset.restore) {
      if (!await confirmDlg(t('Restore a version'), t('Make that version the current one?\n\nIt is saved again as a new version; build and update the node afterwards to install it.'), { ok: t('Restore') })) return;
      try {
        await api(`/specs/${encodeURIComponent(w.spec.name)}/restore`, { method: 'POST', body: JSON.stringify({ version: tg.dataset.restore }) });
      } catch (err) {
        if (err.status === 409 && await confirmDlg(t('The file was edited'), `${err.message}\n\n${t('Replace it anyway?')}`, { ok: t('Replace'), danger: true })) {
          await api(`/specs/${encodeURIComponent(w.spec.name)}/restore`, { method: 'POST', body: JSON.stringify({ version: tg.dataset.restore, force: true }) });
        } else throw err;
      }
      await openByName(w.spec.name);
      await versions();
    }
  } catch (err) { fail(err); }
}

// what the node reported for a bus of this spec: [{address, family}] or null (no report yet)
function foundOn(busId) {
  const v = w.spec && store.states.get(w.spec.mac) && store.states.get(w.spec.mac).get(`onewire/${busId}`);
  if (!v) return null;
  try { return (JSON.parse(v.value).found || []).map(d => ({ ...d, address: String(d.address).toLowerCase() })); } catch { return null; }
}

// ── the server's verdict, live ──────────────────────────────────────────────
function changed(now = false) {
  w.saved = false;
  $('wz-state').textContent = t('not saved');
  clearTimeout(w.timer);
  w.timer = setTimeout(preview, now ? 0 : 400);
}

async function preview() {
  const mine = ++w.seq;                     // an older answer never overwrites a newer one
  try {
    const r = await api('/specs/preview', { method: 'POST', body: JSON.stringify({ spec: w.spec }) });
    if (mine !== w.seq) return;
    showVerdict(r.errors, r.warnings);
    $('wz-yaml').textContent = r.yaml || t('(fix the errors to see the configuration)');
    $('wz-save').disabled = !!r.errors.length || w.ownership === 'advanced';
  } catch (e) { if (mine === w.seq) $('wz-errors').innerHTML = `<li>${esc(e.message)}</li>`; }
}

function showVerdict(errors, warnings) {
  // a message names its IO ("Pump on GPIO21: …" / "Pump: …"): show it on that row too
  w.spec.io.forEach((io, i) => {
    const mine = m => m.startsWith(`${io.name}:`) || m.startsWith(`${io.name} on `) || m.startsWith(`${io.id}:`);
    const el = $(`wz-msg-${i}`);
    if (el) el.innerHTML = errors.filter(mine).map(m => `<li class="err">${esc(m)}</li>`).join('') +
      warnings.filter(mine).map(m => `<li class="warn">${esc(m)}</li>`).join('');
    // the row's name field says it has a problem, and which
    const nameEl = document.querySelector(`#wz-io input.io-name[data-i="${i}"]`);
    if (nameEl) { if (errors.some(mine)) nameEl.setAttribute('aria-invalid', 'true'); else nameEl.removeAttribute('aria-invalid'); }
  });
  $('wz-errors').innerHTML = errors.map(m => `<li>${esc(m)}</li>`).join('');
  $('wz-warnings').innerHTML = warnings.map(m => `<li>${esc(m)}</li>`).join('');
  $('wz-verdict').textContent = errors.length ? t('{n} to fix', { n: errors.length })
    : warnings.length ? t('ready · {n} to know', { n: warnings.length }) : t('ready');
  $('wz-verdict').className = 'pill ' + (errors.length ? 'bad' : 'ok');
}

// ── save, build, install ────────────────────────────────────────────────────
async function save(force) {
  try {
    const r = await api(`/specs/${encodeURIComponent(w.spec.name)}`, {
      method: 'PUT', body: JSON.stringify({ spec: w.spec, force, create: w.isNew }) });
    w.saved = true;
    w.isNew = false;
    w.ownership = 'managed';
    w.savedIds = idsOf(w.spec);
    w.clean = JSON.stringify(w.spec);
    $('wz-owner').innerHTML = '';
    $('wz-state').textContent = t('saved as {file}', { file: r.configuration }) + (r.replaced ? ' ' + t('(replaced the edited file)') : '');
    w.savedNames.add(w.spec.name);
    // this configuration's own address from now on (no re-render: the editor keeps its state)
    history.replaceState(null, '', `#/config/${encodeURIComponent(w.spec.name)}`);
    versions();
    return true;
  } catch (e) {
    if (e.status === 409 && /exists already/.test(e.message)) {
      // a clone or a new one over an existing name: another network name, never a silent replace
      const other = await promptDlg(t('This name is taken'), t('There is already a configuration "{name}". Network name for this one:', { name: w.spec.name }),
        `${w.spec.name}-2`, { ok: t('Save') });
      if (!other || !nodeName(other)) return false;
      w.spec.name = nodeName(other);
      $('wz-title').textContent = `${w.spec.name} · ${w.board.name} · ${w.spec.mac}`;
      return save(force);
    }
    if (e.status === 409 && /outside the wizard/.test(e.message)) {
      if (await confirmDlg(t('The file was edited'), `${e.message}\n\n${t("Replace it with the wizard's version?")}`, { ok: t('Replace'), danger: true })) return save(true);
      return false;
    }
    fail(e, t('Not saved'));
    return false;
  }
}

async function build() {
  // an edited or advanced file is built as it is: the wizard's editor is read-only
  // there, and a save would ask to replace the file
  const asItIs = w.ownership === 'advanced' || w.ownership === 'edited';
  if (!asItIs && !w.saved && !(await save(false))) return;
  const log = $('wz-log'), cfg = `${w.spec.name}.yaml`;
  $('wz-build').disabled = true;
  log.hidden = false;
  log.textContent = '';
  try {
    const started = await api('/builds', { method: 'POST', body: JSON.stringify({ configuration: cfg }) });
    const job = await followBuild(started.id, log, j => { $('wz-state').textContent = `${j.step || t('building')}…`; });
    if (job.status === 'success') {
      $('wz-state').textContent = t('{file}: built — install it', { file: cfg });
      $('wz-install').hidden = false;
      // over USB: the same installer as for the basic image, made here for this build
      const usb = document.createElement('esp-web-install-button');
      usb.manifest = `/nodes/api/manifest/${encodeURIComponent(cfg)}`;
      usb.innerHTML = `<button slot="activate">${esc(t('Install over USB'))}</button><span slot="unsupported">${esc(t('USB needs Chrome or Edge over https.'))}</span>`;
      $('wz-usb').replaceChildren(usb);
      const node = w.opts.node(w.spec.mac);
      $('wz-update').disabled = !(node && node.online && String(node.commands || '').includes('update'));
      $('wz-update').title = node && node.online ? '' : t('the node is not online');
    } else {
      $('wz-state').textContent = job.error ? t('the build failed: {error} — see the log', { error: job.error }) : t('the build failed — see the log');
    }
  } catch (e) { $('wz-state').textContent = e.message; }
  $('wz-build').disabled = false;
}

async function updateOverNetwork() {
  const cfg = `${w.spec.name}.yaml`;
  if (!await confirmDlg(t('Update the node'), t('Update the node {mac} to {file} over the network?\n\nIt downloads the firmware itself and restarts. Its Wi-Fi is kept; its name becomes {name}.', { mac: w.spec.mac, file: cfg, name: w.spec.name }), { ok: t('Update') })) return;
  try {
    await api(`/nodes/${w.spec.mac}/commands`, { method: 'POST', body: JSON.stringify({ action: 'update', configuration: cfg }) });
    location.hash = `#/node/${w.spec.mac}/history`;      // follow it there
  } catch (e) { fail(e); }
}
