// multi-bus-gateway-esphome — the page: who is asking, the live connection,
// the views and their addresses. Each view lives in static/views/.
// Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
//
// The USB work happens in this browser (Web Serial: esptool-js identifies and
// writes files, esp-web-tools installs images and sets the Wi-Fi over Improv).
// The service prepares images, keeps the node list and talks to the nodes.
import { $, api, esc } from '/nodes/static/common.js';
import { store, subscribe, connect, can } from '/nodes/static/store.js';
import { route, render } from '/nodes/static/router.js';
import { ask, fail, openHelp } from '/nodes/static/ui.js';
import { initLang, setLang, current, LANGS, t } from '/nodes/static/i18n.js';
import nodesView from '/nodes/static/views/nodes.js';
import nodeView from '/nodes/static/views/node.js';
import configsView from '/nodes/static/views/configs.js';
import boardsView from '/nodes/static/views/boards.js';
import addView from '/nodes/static/views/add.js';
import configView from '/nodes/static/wizard.js';
import activityView from '/nodes/static/views/activity.js';
import boardEditView from '/nodes/static/views/board-edit.js';

async function loadStatus() {
  try {
    const s = await api('/status');
    store.status = s;
    store.me = s.user;
    const pill = (ok, text, title = '') => `<span class="pill ${ok ? 'ok' : 'bad'}" title="${esc(title)}">${esc(text)}</span>`;
    $('pills').innerHTML =
      pill(s.esphome.reachable, s.esphome.reachable ? `ESPHome ${s.esphome.version}` : t('ESPHome unreachable'), s.esphome.error || '') +
      pill(s.mqtt.connected && store.connected, s.mqtt.connected ? (store.connected ? t('live') : t('reconnecting…')) : t('MQTT down'),
           s.mqtt.error || t('nodes use {broker}', { broker: s.mqtt.node_broker })) +
      `<span class="pill" title="${esc(t('your role here'))}">${esc(s.user.user)} · ${esc(s.user.role)}</span>` +
      (can('admin') ? `<button class="pill" id="btn-node-login" title="${esc(t("the login of the nodes' own pages (http://<ip>/)"))}">${esc(t('Node page login'))}</button>` : '') +
      (can('admin') && s.builder_url ? `<a class="pill" href="${esc(s.builder_url)}" target="_blank" rel="noopener">ESPHome Builder ↗</a>` : '');
    $('problems').innerHTML = (s.problems || []).map(p => `<div class="banner warn">${esc(p)}</div>`).join('');
    document.querySelectorAll('[data-admin]').forEach(x => { x.hidden = !can('admin'); });
  } catch (e) {
    $('pills').innerHTML = `<span class="pill bad">${esc(e.message)}</span>`;
  }
}

function counts() {
  $('n-nodes').textContent = store.nodes.size || '';
  const off = [...store.nodes.values()].filter(n => !n.online).length;
  $('n-off').textContent = off ? t('{n} offline', { n: off }) : '';
}

document.addEventListener('click', async e => {
  // help: the "?" opens this page's doc; any data-doc link opens that doc
  if (e.target.id === 'btn-help') { openHelp(); return; }
  const doc = e.target.closest('a[data-doc]');
  if (doc && !doc.closest('#help')) { e.preventDefault(); openHelp(doc.dataset.doc); return; }
  if (e.target.id !== 'btn-node-login') return;
  try {
    const l = await api('/node-login');
    await ask({ title: t("The nodes' own pages"), text: t('Open http://<node ip>/ and sign in as {user} with this password.', { user: l.username }),
                copy: l.password, cancel: '', ok: t('Done'),
                html: l.ap_password ? `<p class="hint">${esc(t('The setup hotspot "{ssid}" (it comes up whenever a node cannot join its network) asks for:', { ssid: l.ap_ssid }))}</p>
                  <div class="dlg-copy"><input readonly value="${esc(l.ap_password)}" aria-label="${esc(t('hotspot password'))}"></div>` : '' });
  } catch (err) { fail(err); }
});

const opts = () => ({ admin: can('admin'), builderUrl: (store.status || {}).builder_url || '',
                      node: mac => store.nodes.get(mac) });
// each view with the doc its "?" opens
route('/', nodesView, 'nodes', 'getting-started.md');
route('/node/:mac/:tab?', nodeView, 'nodes', 'getting-started.md#4-the-node-page');
route('/configs', configsView, 'configs', 'node-spec.md');
route('/config/:name', (el, p) => configView(el, p, opts()), 'configs', 'getting-started.md#3-configure-it');
route('/boards/new', (el, p) => boardEditView(el, { ...p, id: 'new' }), 'boards', 'board-profiles.md');
route('/boards/:id/edit', boardEditView, 'boards', 'board-profiles.md');
route('/boards/:id?', boardsView, 'boards', 'board-profiles.md');
route('/add', addView, 'add', 'getting-started.md#2-add-a-node');
route('/activity', activityView, 'activity', 'history.md');

await initLang();
const langSel = document.getElementById('lang');
langSel.innerHTML = Object.entries(LANGS).map(([c, n]) => `<option value="${c}" ${c === current() ? 'selected' : ''}>${n}</option>`).join('');
langSel.addEventListener('change', () => setLang(langSel.value));
await loadStatus();
subscribe(what => { if (what === 'all' || what === 'node' || what === 'gone' || what === 'connection') counts(); });
subscribe(what => { if (what === 'all' || what === 'connection') loadStatus(); });
// the stream gone: cached states are not live states; shown after a few seconds, not for a blip
let notLive = null;
subscribe(what => {
  if (what !== 'all' && what !== 'connection') return;
  if (store.connected) { clearTimeout(notLive); notLive = null; $('not-live').hidden = true; }
  else if (!notLive) notLive = setTimeout(() => { notLive = null; $('not-live').hidden = store.connected; }, 4000);
});
connect();
// the first view waits for the fleet (up to 3 s): a link to a node or a
// "configure this node" address needs it
await new Promise(res => { const off = subscribe(w => { if (w === 'all') { off(); res(); } }); setTimeout(res, 3000); });
render();
setInterval(loadStatus, 60000);
