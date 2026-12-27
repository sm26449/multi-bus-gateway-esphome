// multi-bus-gateway-esphome — the fleet: every node, live, searchable,
// filterable, with bulk update/restart.
// Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
import { api, esc, keepFocus } from '/nodes/static/common.js';
import { store, subscribe, can, displayName, fmtMac, ago, FIRMWARE } from '/nodes/static/store.js';
import { go } from '/nodes/static/router.js';
import { confirmDlg, fail, tell } from '/nodes/static/ui.js';
import { t } from '/nodes/static/i18n.js';

// the labels are functions: translated once the language is loaded
const FILTERS = [
  ['all', () => t('All'), () => true],
  ['online', () => t('Online'), n => n.online],
  ['offline', () => t('Offline'), n => !n.online],
  ['update', () => t('Update available'), n => n.firmware_state && n.firmware_state.state === 'update_available'],
  ['basic', () => t('Basic image'), n => n.firmware === 'bootstrap'],
  ['configured', () => t('Configured'), n => n.firmware === 'configured'],
];
// the firmware states store.js names, in this page's language
const fwLabel = txt => ({ 'up to date': t('up to date'), 'update available': t('update available'),
                          'build needed': t('build needed') }[txt] || txt);
const ui = { q: '', filter: 'all', sort: 'status', site: '', tag: '', selected: new Set() };
try { Object.assign(ui, JSON.parse(localStorage.getItem('nodes.ui') || '{}'), { selected: new Set() }); } catch { /* fine */ }
const remember = () => { try { localStorage.setItem('nodes.ui', JSON.stringify({ q: ui.q, filter: ui.filter, sort: ui.sort, site: ui.site, tag: ui.tag })); } catch { /* fine */ } };

function matches(n) {
  const f = FILTERS.find(x => x[0] === ui.filter) || FILTERS[0];
  if (!f[2](n)) return false;
  if (ui.site && (n.site || '') !== ui.site) return false;
  if (ui.tag && !(n.tags || []).includes(ui.tag)) return false;
  if (!ui.q) return true;
  const hay = [displayName(n), n.name, n.mac, fmtMac(n.mac), n.ip, n.chip, n.image, n.config && n.config.board, n.site, ...(n.tags || [])]
    .join(' ').toLowerCase();
  return ui.q.toLowerCase().split(/\s+/).every(w => hay.includes(w));
}
function sorted(list) {
  const by = {
    status: (a, b) => (b.online - a.online) || displayName(a).localeCompare(displayName(b)),
    name: (a, b) => displayName(a).localeCompare(displayName(b)),
    seen: (a, b) => (b.last_seen || 0) - (a.last_seen || 0),
    signal: (a, b) => (b.rssi ?? -999) - (a.rssi ?? -999),
  }[ui.sort];
  return list.sort(by);
}

function rowHtml(n) {
  const fw = n.firmware_state || {};
  const [cls, txt] = FIRMWARE[fw.state] || FIRMWARE.unknown;
  const pend = n.pending && !n.pending.expired ? `<span class="pill">${esc(n.pending.action)}…</span>` : '';
  const basic = n.firmware === 'bootstrap';
  return `
    <td class="sel">${can('admin') ? `<input type="checkbox" data-sel="${n.mac}" ${ui.selected.has(n.mac) ? 'checked' : ''} aria-label="${esc(t('select'))}">` : ''}</td>
    <td><span class="dot ${n.online ? 'on' : 'off'}" title="${n.online ? esc(t('online')) : esc(t('offline'))}"><span class="sr-only">${n.online ? esc(t('online')) : esc(t('offline'))}</span></span></td>
    <td class="name"><a href="#/node/${n.mac}"><b>${esc(displayName(n))}</b></a>
      <div class="hint">${esc([n.site, n.name, fmtMac(n.mac)].filter(Boolean).join(' · '))}${(n.tags || []).map(tg => ` <span class="pill tag">${esc(tg)}</span>`).join('')}</div></td>
    <td data-label="${esc(t('Board'))}">${esc(boardName(n))}<div class="hint">${esc(n.chip || '')}</div></td>
    <td data-label="IP">${n.ip ? `<a href="http://${esc(n.ip)}/" target="_blank" rel="noopener" title="${esc(t("the node's own page"))}"><code>${esc(n.ip)}</code></a>` : '—'}</td>
    <td data-label="${esc(t('Firmware'))}">${basic ? `<span class="pill">${esc(t('basic image'))}</span>${can('admin') ? ` <a href="#/config/new?mac=${n.mac}&family=${esc(n.chip || '')}">${esc(t('Configure'))}</a>` : ''}`
               : `<span class="pill ${cls}" title="${esc(fw.detail || '')}">${esc(fwLabel(txt))}</span>`} ${pend}</td>
    <td data-label="${esc(t('Signal'))}">${n.rssi != null ? `${esc(n.rssi)} dBm` : '—'}</td>
    <td class="hint" data-label="${esc(t('Seen'))}">${n.online ? esc(ago(n.last_seen)) : esc(t('offline')) + ' · ' + esc(ago(n.last_seen))}</td>`;
}

// what a new user sees before the first node
const FIRST_STEPS = () => `<div class="card"><h2>${esc(t('Your first node, in three steps'))}</h2>
  <div class="steps">
    <div class="step"><h3><span class="n">1</span> ${esc(t('Add a node'))}</h3>
      <p>${t("Plug an ESP board into this computer's USB and open <b>+ Add a node</b> (Chrome or Edge). It gets the basic image and your Wi-Fi, and appears in this list by itself.")}</p></div>
    <div class="step"><h3><span class="n">2</span> ${esc(t('Configure it'))}</h3>
      <p>${esc(t('Pick its board and say what is wired: relays, inputs, sensors. The configuration is built and sent to the node over the network; no cable any more.'))}</p></div>
    <div class="step"><h3><span class="n">3</span> ${esc(t('Use it in the gateway'))}</h3>
      <p>${t("On the node's page, <b>In MBG → Send to MBG</b>: its readings appear in the gateway, named the way you choose.")}</p></div>
  </div>
  <p class="hint">${esc(t('Words you do not know:'))} <a href="#" data-doc="glossary.md">${esc(t('the glossary'))}</a>. ${esc(t('The whole path:'))}
    <a href="#" data-doc="getting-started.md">${esc(t('first steps'))}</a>.</p></div>`;

const boards = new Map();
function boardName(n) {
  const id = n.config && n.config.board;
  return id ? (boards.get(id) || id) : (n.firmware === 'bootstrap' ? '—' : '');
}

export default async function nodesView(el) {
  if (!boards.size) {
    try { (await api('/boards')).boards.forEach(b => boards.set(b.id, b.name)); } catch { /* names fall back to ids */ }
  }
  el.innerHTML = `
    <div class="toolbar">
      <input id="q" type="search" placeholder="${esc(t('Search name, MAC, IP, board…'))}" value="${esc(ui.q)}" aria-label="${esc(t('search'))}">
      <div class="chips" id="chips"></div>
      <label class="hint" id="site-wrap" hidden>${esc(t('Site'))} <select id="site"></select></label>
      <label class="hint">${esc(t('Sort'))} <select id="sort">
        <option value="status">${esc(t('status'))}</option><option value="name">${esc(t('name'))}</option>
        <option value="seen">${esc(t('last seen'))}</option><option value="signal">${esc(t('signal'))}</option></select></label>
    </div>
    <div class="chips" id="tagchips" hidden></div>
    <div class="bulk" id="bulk" hidden>
      <span id="bulk-n"></span>
      <button class="small" data-bulk="update">${esc(t('Update'))}</button>
      <button class="small" data-bulk="restart">${esc(t('Restart'))}</button>
      <button class="small" data-bulk="clear">${esc(t('Clear'))}</button>
    </div>
    <div id="rollout" hidden></div>
    <p class="sr-only" role="status" id="roll-say"></p>
    <div id="first" hidden></div>
    <div class="table-wrap"><table class="fleet cards">
      <thead><tr><th class="sel">${can('admin') ? `<input type="checkbox" id="sel-all" aria-label="${esc(t('select all shown'))}">` : ''}</th>
        <th></th><th>${esc(t('Node'))}</th><th>${esc(t('Board'))}</th><th>IP</th><th>${esc(t('Firmware'))}</th><th>${esc(t('Signal'))}</th><th>${esc(t('Seen'))}</th></tr></thead>
      <tbody id="rows"></tbody>
    </table></div>
    <p class="hint" id="empty" hidden></p>`;
  el.querySelector('#sort').value = ui.sort;
  const rows = el.querySelector('#rows');

  function chips() {
    const all = [...store.nodes.values()];
    // sites and tags, as the nodes carry them (Name, site and tags… on a node)
    const sites = [...new Set(all.map(n => n.site).filter(Boolean))].sort();
    if (ui.site && !sites.includes(ui.site)) ui.site = '';
    el.querySelector('#site-wrap').hidden = !sites.length;
    el.querySelector('#site').innerHTML = `<option value="">${esc(t('all'))}</option>` + sites.map(x =>
      `<option ${x === ui.site ? 'selected' : ''}>${esc(x)}</option>`).join('');
    const tags = {};
    all.forEach(n => (n.tags || []).forEach(tg => { tags[tg] = (tags[tg] || 0) + 1; }));
    if (ui.tag && !tags[ui.tag]) ui.tag = '';
    const tc = el.querySelector('#tagchips');
    tc.hidden = !Object.keys(tags).length;
    tc.innerHTML = `<span class="hint">${esc(t('Tags'))}</span> ` + Object.entries(tags).sort().map(([tg, k]) =>
      `<button class="chip ${ui.tag === tg ? 'on' : ''}" data-tag="${esc(tg)}">${esc(tg)} <b>${k}</b></button>`).join('');
    el.querySelector('#chips').innerHTML = FILTERS.map(([id, label, fn]) =>
      `<button class="chip ${ui.filter === id ? 'on' : ''}" data-f="${id}">${esc(label())} <b>${all.filter(fn).length}</b></button>`).join('');
  }
  function full() {
    const list = sorted([...store.nodes.values()].filter(matches));
    keepFocus(rows, () => { rows.innerHTML = list.map(n => `<tr data-mac="${n.mac}">${rowHtml(n)}</tr>`).join(''); });
    const empty = el.querySelector('#empty');
    empty.hidden = list.length > 0;
    empty.textContent = store.nodes.size ? t('No node matches.') : (store.connected ? '' : t('Connecting…'));
    // nothing yet: the three steps, instead of an empty table
    const first = el.querySelector('#first');
    first.hidden = store.nodes.size > 0 || !store.connected;
    el.querySelector('.table-wrap').hidden = !first.hidden;
    if (!first.hidden) first.innerHTML = FIRST_STEPS();
    chips();
    bulkBar();
  }
  function one(mac) {
    const n = store.nodes.get(mac);
    const tr = rows.querySelector(`tr[data-mac="${mac}"]`);
    if (!n || !matches(n)) { if (tr) tr.remove(); chips(); return; }
    if (!tr) { keepFocus(rows, full); return; }         // a new row: its place depends on the sort
    keepFocus(tr, () => { tr.innerHTML = rowHtml(n); }); // in place: no redraw under the cursor
    // the row moves where the sort now puts it (online, name, signal, seen)
    const order = sorted([...store.nodes.values()].filter(matches)).map(x => x.mac);
    const at = order.indexOf(mac), next = order[at + 1];
    const want = next ? rows.querySelector(`tr[data-mac="${next}"]`) : null;
    if (tr.nextElementSibling !== want) keepFocus(rows, () => rows.insertBefore(tr, want));
    chips();
  }
  function bulkBar() {
    ui.selected.forEach(m => { if (!store.nodes.has(m)) ui.selected.delete(m); });
    el.querySelector('#bulk').hidden = !ui.selected.size;
    el.querySelector('#bulk-n').textContent = t('{n} selected', { n: ui.selected.size });
  }

  el.querySelector('#q').addEventListener('input', e => { ui.q = e.target.value.trim(); remember(); full(); });
  el.querySelector('#sort').addEventListener('change', e => { ui.sort = e.target.value; remember(); full(); });
  el.querySelector('#site').addEventListener('change', e => { ui.site = e.target.value; remember(); full(); });
  el.querySelector('#tagchips').addEventListener('click', e => {
    const b = e.target.closest('[data-tag]');
    if (b) { ui.tag = ui.tag === b.dataset.tag ? '' : b.dataset.tag; remember(); full(); }
  });
  el.querySelector('#chips').addEventListener('click', e => {
    const b = e.target.closest('[data-f]');
    if (b) { ui.filter = b.dataset.f; remember(); full(); }
  });
  rows.addEventListener('change', e => {
    const m = e.target.dataset.sel;
    if (m) { e.target.checked ? ui.selected.add(m) : ui.selected.delete(m); bulkBar(); }
  });
  rows.addEventListener('click', e => {
    if (e.target.closest('a, input, button')) return;
    const tr = e.target.closest('tr[data-mac]');
    if (tr) go(`#/node/${tr.dataset.mac}`);
  });
  const all = el.querySelector('#sel-all');
  if (all) all.addEventListener('change', () => {
    rows.querySelectorAll('input[data-sel]').forEach(cb => {
      cb.checked = all.checked;
      all.checked ? ui.selected.add(cb.dataset.sel) : ui.selected.delete(cb.dataset.sel);
    });
    bulkBar();
  });
  el.querySelector('#bulk').addEventListener('click', async e => {
    const act = e.target.dataset.bulk;
    if (!act) return;
    if (act === 'clear') { ui.selected.clear(); full(); return; }
    const macs = [...ui.selected];
    const names = macs.map(m => displayName(store.nodes.get(m) || { mac: m })).join(', ');
    const what = act === 'update'
      ? t('Update {n} node(s) to the latest build of their configuration?\n\n{names}\n\nOne at a time: each must come back on its new build before the next starts, and the first that fails or does not come back stops the rest. Each keeps its Wi-Fi.', { n: macs.length, names })
      : t('Restart {n} node(s)?\n\n{names}', { n: macs.length, names });
    if (!await confirmDlg(act === 'update' ? t('Update nodes') : t('Restart nodes'), what,
                          { ok: act === 'update' ? t('Update {n}', { n: macs.length }) : t('Restart {n}', { n: macs.length }) })) return;
    try {
      const r = await api('/nodes/commands', { method: 'POST', body: JSON.stringify({ action: act, macs }) });
      const refused = Object.entries(r.nodes).filter(([, v]) => v !== 'queued');
      if (refused.length) await tell(t('Some nodes were not sent the command'), refused.map(([m, v]) => `${fmtMac(m)}: ${v}`).join('\n'));
      ui.selected.clear();
      full();
      if (r.rollout) watchRollout();
    } catch (err) { fail(err); }
  });

  // a staged update: its progress, node by node, while it runs (and a while after)
  let rollTimer = null;
  const ROLL = () => ({ waiting: ['', t('waiting')], updating: ['warn', t('updating…')], done: ['ok', t('done')], failed: ['bad', t('failed')],
                       skipped: ['', t('skipped')], 'not started': ['', t('not started')] });
  async function watchRollout() {
    clearTimeout(rollTimer);
    let r = null;
    try { r = await api('/rollouts/current'); } catch { return; }
    const box = el.querySelector('#rollout');
    if (!box) return;
    const recent = r && (r.status === 'running' || Date.now() / 1000 - (r.ended || 0) < 900);
    box.hidden = !recent;
    if (!recent) return;
    const head = { running: t('Updating nodes one at a time'), done: t('Update finished'), stopped: t('Update stopped'), cancelled: t('Update cancelled') }[r.status];
    // said once per change, not at every refresh
    const doneN = r.nodes.filter(n => n.status === 'done').length;
    const say = `${head}: ${t('{n} of {all} done', { n: doneN, all: r.nodes.length })}${r.reason ? '. ' + r.reason : ''}`;
    const sayEl = el.querySelector('#roll-say');
    if (sayEl && sayEl.textContent !== say) sayEl.textContent = say;
    box.innerHTML = `<div class="card"><h2>${esc(head)} <span class="hint">${esc(t('by {who}', { who: r.by }))}</span></h2>
      ${r.reason ? `<p class="${r.status === 'stopped' ? 'bad-text' : 'hint'}">${esc(r.reason)}</p>` : ''}
      <div class="table-wrap"><table><tbody>${r.nodes.map(n => {
        const st = ROLL()[n.status] || ['', n.status];
        const nn = store.nodes.get(n.mac);
        return `<tr><td>${esc(nn ? displayName(nn) : fmtMac(n.mac))}</td><td><span class="pill ${st[0]}">${esc(st[1])}</span></td><td class="hint">${esc(n.detail || '')}</td></tr>`;
      }).join('')}</tbody></table></div>
      ${r.status === 'running' && can('admin') ? `<button class="small danger" id="roll-cancel">${esc(t('Stop after the current node'))}</button>` : ''}
      <p class="hint">${esc(t('Each node must come back on its new build before the next one starts.'))} <a href="#" data-doc="health-and-alerts.md#6-staged-updates">${esc(t('How'))}</a></p></div>`;
    if (r.status === 'running') rollTimer = setTimeout(watchRollout, 3000);
  }
  el.addEventListener('click', async e => {
    if (e.target.id !== 'roll-cancel') return;
    try { await api('/rollouts/current/cancel', { method: 'POST' }); watchRollout(); } catch (err) { fail(err); }
  });
  watchRollout();

  full();
  const tick = setInterval(() => rows.querySelectorAll('tr[data-mac]').forEach(tr => {
    const n = store.nodes.get(tr.dataset.mac);
    const cell = tr.lastElementChild;
    if (n && cell) cell.textContent = n.online ? ago(n.last_seen) : t('offline') + ' · ' + ago(n.last_seen);
  }), 10000);
  const off = subscribe((what, mac) => {
    if (what === 'node' || what === 'gone') one(mac);
    else if (what === 'all' || what === 'connection') full();
  });
  return () => { off(); clearInterval(tick); clearTimeout(rollTimer); };
}
