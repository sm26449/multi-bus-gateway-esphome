// multi-bus-gateway-esphome — one node: overview, live entities, its
// configuration, firmware, history, and the actions that change it.
// Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
import { api, esc, followBuild, keepFocus } from '/nodes/static/common.js';
import { store, subscribe, can, seedStates, displayName, fmtMac, ago, FIRMWARE } from '/nodes/static/store.js';
import { go } from '/nodes/static/router.js';
import { describe, blobButtons, openBlob, when } from '/nodes/static/history.js';
import { ask, confirmDlg, fail, setHelp } from '/nodes/static/ui.js';
import { t } from '/nodes/static/i18n.js';

// labels as functions: translated once the language is loaded
const TABS = () => [['overview', t('Overview')], ['entities', t('Entities')], ['config', t('Configuration')],
                    ['firmware', t('Firmware')], ['log', t('Log')], ['mbg', t('In MBG')], ['history', t('History')], ['actions', t('Actions')]];
// the firmware states store.js names, in this page's language
const fwLabel = txt => ({ 'up to date': t('up to date'), 'update available': t('update available'),
                          'build needed': t('build needed') }[txt] || txt);

// a day of samples as a small line (inline SVG): no library for two lines
function spark(points, { unit = '', fmt = v => v } = {}) {
  const pts = points.filter(([, v]) => v != null);
  if (pts.length < 2) return `<span class="hint">${esc(t('not enough samples yet'))}</span>`;
  const t0 = pts[0][0], t1 = pts[pts.length - 1][0], vs = pts.map(p => p[1]);
  const lo = Math.min(...vs), hi = Math.max(...vs), W = 220, H = 36;
  const xy = pts.map(([ts, v]) => `${((ts - t0) / Math.max(1, t1 - t0) * W).toFixed(1)},${(H - 3 - (v - lo) / Math.max(1e-9, hi - lo) * (H - 6)).toFixed(1)}`);
  return `<svg class="spark" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${esc(t('from {lo} to {hi} {unit}', { lo: fmt(lo), hi: fmt(hi), unit }))}">
    <polyline points="${xy.join(' ')}" fill="none" stroke="currentColor" stroke-width="1.5"/></svg>
    <span class="hint">${esc(t('{v} {unit} now · {lo}–{hi} over {h} h', { v: fmt(vs[vs.length - 1]), unit, lo: fmt(lo), hi: fmt(hi), h: Math.round((t1 - t0) / 3600) || '<1' }))}</span>`;
}
const kb = v => v == null ? '—' : Math.round(v / 1024);
const REASONS = () => ({ power_on: t('power on'), external: t('reset pin'), software: t('restart or update'), panic: t('a crash'),
                         watchdog: t('it hung (watchdog)'), brownout: t('its supply dipped (brownout)'), deep_sleep: t('deep sleep'),
                         unknown: t('unknown') });
// the words the server sends, in this page's language
const fileWord = st => ({ edited: t('edited'), advanced: t('advanced') }[st] || st);
const humanize = id => id.replace(/_/g, ' ').replace(/^./, c => c.toUpperCase());
// an entity group's heading: the kinds a node publishes, in this page's language
const compLabel = c => ({ switch: t('Switches'), binary_sensor: t('Inputs'), sensor: t('Sensors'), number: t('Levels'),
                          select: t('Choices'), button: t('Buttons') }[c] || humanize(c));

export default async function nodeView(el, { mac, tab = 'overview' }) {
  mac = String(mac || '').toLowerCase();
  // a node is its MAC, 12 hex digits: anything else is no node (and never reaches the HTML)
  if (!/^[0-9a-f]{12}$/.test(mac)) {
    el.innerHTML = `<div class="banner warn">${esc(t('There is no such node.'))} <a href="#/">${esc(t('Back to the nodes'))}</a></div>`;
    return () => {};
  }
  setHelp({ mbg: 'mbg-integration.md', history: 'history.md', firmware: 'getting-started.md#5-updates-and-rollback',
            log: 'health-and-alerts.md#4-the-nodes-log', overview: 'health-and-alerts.md' }[tab]
          || 'getting-started.md#4-the-node-page');
  let detail = await api(`/nodes/${mac}`);          // history + states (the stream carries the rest)
  seedStates(mac, detail.states);
  let spec = null, ownership = null, builds = [];
  if (detail.config) {
    try { const r = await api(`/specs/${encodeURIComponent(detail.config.name)}`); spec = r.spec; ownership = r.state; } catch { /* shown as unknown */ }
    try { builds = (await api(`/specs/${encodeURIComponent(detail.config.name)}/versions`)).builds; } catch { /* none */ }
  }
  const node = () => store.nodes.get(mac) || detail;
  let gw = null;                                     // the node in MBG, read when its tab opens
  let hl = null;                                     // its health (Overview), read when it opens
  let logs = null;                                   // its log lines (Log), read when it opens
  // an entity's display name: the server's map from its configuration (one
  // object-id algorithm, ESPHome's), else from its id
  const names = new Map((detail.entities || []).map(e => [e.key, e.name]));
  // a select's options (a buzzer's pattern), and the buttons, which publish no state
  const options = new Map((detail.entities || []).filter(e => e.options).map(e => [e.key, e.options]));
  const presses = (detail.entities || []).filter(e => e.press);
  let building = false;                              // a build is followed in the Firmware tab: not redrawn
  let fwLog = null, fwState = '';                    // the last build's log and outcome, kept across redraws

  el.innerHTML = `
    <div class="crumbs"><a href="#/">${esc(t('Nodes'))}</a> ›</div>
    <div class="node-head">
      <h2 id="nh-name"></h2><span id="nh-status"></span>
      <div class="hint" id="nh-sub"></div>
    </div>
    <nav class="subtabs">${TABS().map(([id, label]) =>
      `<a href="#/node/${mac}/${id}" class="${id === tab ? 'on' : ''}">${esc(label)}</a>`).join('')}</nav>
    <section class="card" id="pane"></section>`;

  // its controls act only on what is known now: not while the live connection is gone
  const live = () => node().online && store.connected;
  function head() {
    const n = node();
    el.querySelector('#nh-name').textContent = displayName(n);
    el.querySelector('#nh-status').innerHTML = `<span class="pill ${n.online ? 'ok' : 'bad'}">${esc(n.online ? t('online') : t('offline'))}</span>
      ${n.pending && !n.pending.expired ? `<span class="pill">${esc(n.pending.action)}…</span>` : ''}
      ${store.connected ? '' : `<span class="pill warn">${esc(t('not live: reconnecting…'))}</span>`}`;
    el.querySelector('#nh-sub').innerHTML = esc([n.site, n.name, fmtMac(mac), n.ip].filter(Boolean).join(' · '))
      + (n.tags || []).map(tg => ` <span class="pill tag">${esc(tg)}</span>`).join('');
  }

  const panes = {
    overview() {
      const n = node(), fw = n.firmware_state || {};
      const [cls, txt] = FIRMWARE[fw.state] || FIRMWARE.unknown;
      const ev = n.last_event;
      return `<dl class="facts">
        <dt>${esc(t('Status'))}</dt><dd>${esc(n.online ? t('online') : t('offline'))} · ${esc(t('seen {when}', { when: ago(n.last_seen) }))}${n.uptime != null ? ` · ${esc(t('up {m} min', { m: Math.round(n.uptime / 60) }))}` : ''}</dd>
        <dt>${esc(t('Board'))}</dt><dd>${esc(n.config ? n.config.board : '—')} · ${esc(n.chip || '')}</dd>
        <dt>${esc(t('Address'))}</dt><dd>${n.ip ? `<a href="http://${esc(n.ip)}/" target="_blank" rel="noopener">${esc(n.ip)} ↗</a> <span class="hint">${esc(t('its own page (login: Node page login)'))}</span>` : '—'}</dd>
        <dt>${esc(t('Signal'))}</dt><dd>${n.rssi != null ? esc(n.rssi) + ' dBm' : '—'}</dd>
        <dt>${esc(t('Firmware'))}</dt><dd>${esc(n.firmware || '')} · ${esc(n.image || '')} · <span class="pill ${cls}">${esc(fwLabel(txt))}</span></dd>
        <dt>${esc(t('Built'))}</dt><dd>${esc(n.build || '—')} · ESPHome ${esc(n.esphome || '?')}</dd>
        <dt>${esc(t('Last answer'))}</dt><dd>${ev ? `${esc(ev.action)}: ${esc(ev.status)} ${esc(ev.detail)} <span class="hint">${esc(ago(ev.at))}</span>` : '—'}</dd>
        <dt>${esc(t('First seen'))}</dt><dd>${esc(when(n.first_seen))}</dd>
        <dt>${esc(t('Memory'))}</dt><dd>${n.heap != null ? esc(t('{kb} kB free', { kb: kb(n.heap) })) + (n.heap_min != null ? ' · ' + esc(t('lowest {kb} kB since it started', { kb: kb(n.heap_min) })) : '') : `<span class="hint">${esc(t('reported by cores from 2026-10-11: build and update it'))}</span>`}</dd>
        <dt>${esc(t('Started'))}</dt><dd>${n.boots != null ? esc(t('{n} times · last: {why}', { n: n.boots, why: REASONS()[n.reset] || n.reset || '?' })) : '—'}</dd>
      </dl>
      <h3>${esc(t('The last day'))}</h3>
      ${!hl ? '<p class="hint">…</p>' : `<dl class="facts health">
        <dt>${esc(t('Signal'))}</dt><dd>${spark(hl.samples.map(s => [s[0], s[1]]), { unit: 'dBm' })}</dd>
        <dt>${esc(t('Free memory'))}</dt><dd>${spark(hl.samples.map(s => [s[0], s[2]]), { unit: 'kB', fmt: kb })}</dd>
        <dt>${esc(t('Restarts'))}</dt><dd>${hl.restarts.length ? hl.restarts.slice(-5).reverse().map(([ts, r]) =>
            `${esc(when(ts))}: <span class="${['panic', 'watchdog', 'brownout'].includes(r) ? 'bad-text' : ''}">${esc(REASONS()[r] || r)}</span>`).join('<br>') : esc(t('none'))}</dd>
        <dt>${esc(t('Offline'))}</dt><dd>${hl.offline.length ? esc(t('{n} time(s), last {when}', { n: hl.offline.length, when: when(hl.offline[hl.offline.length - 1]) })) : esc(t('never'))}${hl.down_alert ? ` · <span class="pill bad">${esc(t('alert sent'))}</span>` : ''}</dd>
        <dt>${esc(t('Alerts'))}</dt><dd>${hl.alerts_configured ? esc(t('sent to alertd')) : `<span class="hint">${esc(t('alertd is not set up: shown here only'))}</span>`} <a href="#" data-doc="health-and-alerts.md">${esc(t('how'))}</a></dd>
      </dl>`}`;
    },
    log() {
      const n = node();
      if (n.firmware !== 'configured') return `<p class="hint">${esc(t('The basic image has no log here: configure the node first.'))} ${esc(t('The basic image does not know its MAC when it is built, so it has no log topic.'))}</p>`;
      const lines = logs || [];
      const cmds = String(n.commands || '');
      return `<div class="row">
          ${can('operator') && cmds.includes('log_level') ? `<span>${esc(t('More for 10 minutes:'))}</span>
            <button class="small" data-loglevel="info">${esc(t('Info'))}</button><button class="small" data-loglevel="debug">${esc(t('Debug'))}</button>
            <button class="small" data-loglevel="warn">${esc(t('Back to warnings'))}</button>` : ''}
          ${!cmds.includes('log_level') ? `<span class="hint">${esc(t('This core logs nothing here: build and update the node once.'))}</span>` : ''}
          <span class="hint" id="log-state" role="status"></span></div>
        <pre class="log nodelog" id="nodelog" tabindex="0" aria-label="${esc(t('the node\'s log'))}">${lines.length ? lines.map(l => `<span class="lv-${esc(l.level)}">${esc(new Date(l.at * 1000).toLocaleTimeString())} ${esc(l.line)}</span>`).join('\n')
          : esc(t('Nothing yet: a healthy node only logs warnings and errors.'))}</pre>
        <p class="hint">${esc(t('The last 300 lines, kept while the service runs.'))} <a href="#" data-doc="health-and-alerts.md#4-the-nodes-log">${esc(t('More'))}</a></p>`;
    },
    entities() {
      const all = store.states.get(mac) || new Map();
      // a 1-Wire bus's report is not an entity: it gets its own section
      const st = new Map([...all].filter(([k]) => !k.startsWith('onewire/')));
      const buses = [...all].filter(([k]) => k.startsWith('onewire/'));
      if (!st.size && !buses.length) {
        return `<p class="hint">${esc(node().firmware === 'bootstrap'
          ? t('The basic image has no entities. Configure the node to give it IO.')
          : t('No entity has reported yet (they publish when the node connects).'))}</p>`;
      }
      const groups = {};
      for (const [key, v] of [...st.entries()].sort()) {
        const [comp, oid] = key.split('/');
        (groups[comp] = groups[comp] || []).push({ key, oid, ...v });
      }
      const canSet = can('operator') && live();
      return onewire(buses) + Object.entries(groups).map(([comp, list]) => `<h3>${esc(compLabel(comp))}</h3>
        <div class="entities">${list.map(x => {
          const plain = names.get(x.key) || humanize(x.oid), name = esc(plain);
          if (comp === 'switch') {
            const on = x.value === 'ON';
            const verb = on ? t('Turn off') : t('Turn on');
            return `<div class="entity"><span>${name}</span><b class="${on ? 'on' : ''}">${esc(x.value)}</b>
              ${canSet ? `<button class="small ${on ? '' : 'primary'}" data-ent="${esc(x.key)}" data-cmd="${on ? 'OFF' : 'ON'}" aria-label="${esc(`${verb}: ${plain}`)}">${esc(verb)}</button>` : ''}</div>`;
          }
          if (comp === 'select') {
            return `<div class="entity"><span>${name}</span><b>${esc(x.value)}</b>
              ${canSet ? (options.get(x.key) || []).filter(o => o !== x.value).map(o => `<button class="small" data-ent="${esc(x.key)}" data-cmd="${esc(o)}" aria-label="${esc(`${o}: ${plain}`)}">${esc(o)}</button>`).join('') : ''}</div>`;
          }
          if (comp === 'number') {
            return `<div class="entity"><span>${name}</span><b>${esc(x.value)}</b>
              ${canSet ? `<input type="number" value="${esc(x.value)}" data-num="${esc(x.key)}" size="5" aria-label="${esc(plain)}"><button class="small" data-setnum="${esc(x.key)}" aria-label="${esc(`${t('Set')}: ${plain}`)}">${esc(t('Set'))}</button>` : ''}</div>`;
          }
          return `<div class="entity"><span>${name}</span><b>${esc(x.value)}</b><span class="hint">${esc(ago(x.at))}</span></div>`;
        }).join('')}</div>`).join('') +
        (presses.length ? `<h3>${esc(compLabel('button'))}</h3><div class="entities">${presses.map(b => `<div class="entity"><span>${esc(b.name)}</span>
          ${canSet ? `<button class="small" data-ent="${esc(b.key)}" data-cmd="PRESS" aria-label="${esc(`${t('Press')}: ${b.name}`)}">${esc(t('Press'))}</button>` : ''}</div>`).join('')}</div>` : '') +
        (can('operator') ? '' : `<p class="hint">${esc(t('Switching needs the operator role.'))}</p>`);
    },
    config() {
      const n = node();
      if (!n.config) {
        return `<p>${esc(n.firmware === 'bootstrap' ? t('This node has no configuration from the wizard: it runs the basic image.') : t('This node has no configuration from the wizard.'))}</p>
          ${can('admin') ? `<a class="button primary" href="#/config/new?mac=${mac}&family=${esc(n.chip || '')}">${esc(t('Configure it'))}</a>` : ''}`;
      }
      const io = spec ? spec.io.filter(x => x.enabled !== false) : [];
      const own = { managed: ['ok', t('made by the wizard')], edited: ['warn', t('edited in ESPHome Builder')],
                    advanced: ['', t('advanced: kept as edited in ESPHome Builder')],
                    foreign: ['warn', t('not made by the wizard')], missing: ['bad', t('the file is missing')],
                    unknown: ['warn', t('the compiler cannot be reached: the file is not known now')] }[ownership] || ['', ownership || '?'];
      const builder = store.status && store.status.builder_url;
      return `<dl class="facts">
          <dt>${esc(t('Configuration'))}</dt><dd><code>${esc(n.config.name)}.yaml</code> <span class="pill ${own[0]}">${esc(own[1])}</span></dd>
          <dt>${esc(t('Board'))}</dt><dd>${esc(n.config.board)}</dd>
          <dt>IO</dt><dd>${io.length ? io.map(x => esc(x.name || x.id)).join(', ') : '—'}</dd>
          <dt>${esc(t('Fail-safe'))}</dt><dd>${esc(spec && spec.failsafe_s ? t('outputs OFF after {s} s without MQTT', { s: spec.failsafe_s }) : t('off'))}</dd>
        </dl>
        <div class="row">
          ${can('admin') ? `<a class="button primary" href="#/config/${encodeURIComponent(n.config.name)}">${esc(t('Edit in the wizard'))}</a>` : ''}
          ${can('admin') && builder ? `<a class="button" href="${esc(builder)}" target="_blank" rel="noopener">ESPHome Builder ↗</a>` : ''}
        </div>`;
    },
    firmware() {
      const n = node(), fw = n.firmware_state || {};
      const [cls, txt] = FIRMWARE[fw.state] || FIRMWARE.unknown;
      const cfg = n.image ? `${n.image}.yaml` : '';
      return `<dl class="facts">
          <dt>${esc(t('Runs'))}</dt><dd><code>${esc(cfg || '?')}</code> · ${esc(t('built {when}', { when: n.build || '?' }))} · ESPHome ${esc(n.esphome || '?')}</dd>
          <dt>${esc(t('State'))}</dt><dd><span class="pill ${cls}">${esc(fwLabel(txt))}</span> <span class="hint">${esc(fw.detail || '')}</span></dd>
        </dl>
        ${can('admin') ? `<div class="row">
          <button id="fw-build" ${cfg ? '' : 'disabled'}>${esc(t('Build {file}', { file: cfg }))}</button>
          <button id="fw-update" class="primary" ${live() && String(n.commands || '').includes('update') ? '' : 'disabled'}>${esc(t('Update the node'))}</button>
          <span class="hint" id="fw-state" role="status">${esc(fwState)}</span></div>
          <pre class="log" id="fw-log" ${fwLog == null ? 'hidden' : ''} tabindex="0" aria-label="${esc(t('the build\'s log'))}">${esc(fwLog || '')}</pre>
          <p class="hint">${esc(t('Update: the node downloads the last good build of {file} itself and restarts, keeping its Wi-Fi.', { file: cfg }))}</p>` : ''}
        ${builds.length ? `<h3>${esc(t('Builds of {file}', { file: cfg }))}</h3><div class="table-wrap"><table class="fleet"><tbody>${builds.map(b => `<tr>
            <td class="hint">${esc(when(b.ended || b.at))}</td><td>${esc(b.by || '')}</td>
            <td><span class="pill ${b.status === 'success' ? 'ok' : 'bad'}">${esc(b.status === 'success' ? t('built') : t('failed'))}</span></td>
            <td><code>${esc(String(b.identity || '').slice(0, 12))}</code> <span class="hint">ESPHome ${esc(b.esphome || '?')}</span></td>
            <td>${blobButtons(b)}</td>
            <td>${can('admin') && b.firmware_kept && live() ? `<button class="small" data-rollback="${esc(b.artifact || b.identity)}" aria-label="${esc(`${t('Install this build')}: ${when(b.ended || b.at)}`)}">${esc(t('Install this build'))}</button>` : ''}</td></tr>`).join('')}
          </tbody></table></div><p class="hint">${t('The last five good builds per configuration are kept: <b>Install this build</b> rolls the node back (or forward) to one of them.')}</p>` : ''}`;
    },
    history() {
      const h = (detail.history || []);
      return h.length ? `<table class="history"><tbody>${h.map(x => `<tr><td class="hint">${esc(when(x.at))}</td>
          <td>${esc(x.by || '')}</td><td><code>${esc(x.kind)}</code></td><td>${esc(describe(x))}</td><td>${blobButtons(x)}</td></tr>`).join('')}</tbody></table>
          <p class="hint"><a href="#/activity?subject=${mac}">${esc(t('All of it in Activity ›'))}</a></p>`
        : `<p class="hint">${esc(t('Nothing yet: the history starts with what happens from now on.'))}</p>`;
    },
    mbg() {
      const n = node();
      if (!n.config) return `<p class="hint">${esc(t('A node is sent to MBG from its configuration: configure it first.'))}</p>`;
      if (!gw) return `<p class="hint">${esc(t('Asking MBG…'))}</p>`;
      if (gw.error) return `<ul class="errs"><li>${esc(gw.error)}</li></ul>`;
      const tpl = { none: ['', t('not in MBG')], managed: ['ok', t('made here')], edited: ['warn', t('edited in MBG')],
                    foreign: ['warn', t('not made here')], missing: ['bad', t('gone from MBG')] }[gw.template] || ['', gw.template];
      const d = gw.device;
      // the template comes from the wizard's spec: not sent on its own when the file is not the spec's,
      // nor onto a device sent from another (retired) configuration
      const fileState = gw.config_state === 'edited' || gw.config_state === 'advanced';
      const fromOther = gw.sent && gw.sent.spec && (gw.sent.retired || gw.sent.spec !== n.config.name);
      const sendable = (gw.template === 'none' || gw.template === 'managed' || gw.template === 'missing') && !fileState && !fromOther;
      const label = gw.template === 'none' ? t('Send to MBG') : t('Update in MBG');
      return `<dl class="facts">
          <dt>${esc(t('Template'))}</dt><dd><code>${esc(gw.template_id)}</code> <span class="pill ${tpl[0]}">${esc(tpl[1])}</span>
            ${gw.outdated ? `<span class="pill warn">${esc(t('the node changed since it was sent'))}</span>` : ''}
            ${fileState ? `<span class="pill warn">${esc(t("made from the wizard's spec: the file is {state}", { state: fileWord(gw.config_state) }))}</span>` : ''}
            ${fromOther ? `<span class="pill warn">${esc(gw.sent.retired ? t('sent from {name}, retired', { name: gw.sent.spec }) : t('sent from {name}', { name: gw.sent.spec }))}</span>` : ''}</dd>
          <dt>${esc(t('Device'))}</dt><dd>${d ? `<code>${esc(d.id)}</code> · ${d.enabled ? `<span class="pill ok">${esc(t('on'))}</span>` : `<span class="pill">${esc(t('off: turn it on in MBG'))}</span>`}
            · ${esc(t('reading:'))} <span class="pill ${d.health === 'ok' ? 'ok' : d.health === 'down' ? 'bad' : ''}">${esc(d.health || '—')}</span>`
            : (gw.sent ? `<span class="pill bad">${esc(t('gone from MBG'))}</span>` : '—')}</dd>
          <dt>${esc(t('Sent'))}</dt><dd>${gw.sent ? esc(t('version {v} · {when} · {who}', { v: gw.sent.version, when: when(gw.sent.sent_at), who: gw.sent.by || '' })) : esc(t('never'))}</dd>
        </dl>
        ${can('admin') ? `<div class="row">
          ${sendable ? `<button class="primary" id="gw-send">${esc(label)}</button>`
            : `<button class="danger" id="gw-force">${esc(fileState || fromOther ? t('Send anyway…') : t("Replace MBG's template…"))}</button>`}
          <a class="button" href="/" target="_blank" rel="noopener">${esc(t('Open MBG ↗'))}</a>
          <span class="hint" id="gw-state" role="status"></span></div>` : ''}
        <p class="hint">${t("MBG reads the node over MQTT: each relay, input and sensor becomes a register, named by its <b>meaning</b> when the configuration gives it one. The node's own online/offline decides whether MBG trusts its values. The device is made <b>off</b>: turn it on in MBG → Devices. Switching from MBG comes later.")}</p>`;
    },
    actions() {
      if (!can('admin')) return `<p class="hint">${esc(t('These need the admin role.'))}</p>`;
      const n = node(), cmds = String(n.commands || '');
      const dis = a => (cmds.includes(a) && live()) ? '' : 'disabled';
      return `<div class="actions-list">
        <div><button data-act="restart" ${dis('restart')}>${esc(t('Restart'))}</button><span class="hint">${esc(t('reboots; everything stays as it is'))}</span></div>
        <div><button data-act="rename">${esc(t('Name, site and tags…'))}</button><span class="hint">${esc(t('where it is, and tags to find and update several at once'))}</span></div>
        <div><button class="danger" data-act="factory_reset" ${dis('factory_reset')}>${esc(t('Factory reset…'))}</button><span class="hint">${esc(t('erases its settings, Wi-Fi included: it must be set up again where it is'))}</span></div>
        <div><button class="danger" data-act="forget">${esc(t('Forget…'))}</button><span class="hint">${esc(t('only the list entry; a running node reappears within a minute'))}</span></div>
      </div>`;
    },
  };

  // what each bus found, against what the configuration names
  function onewire(buses) {
    if (!buses.length) return '';
    const configured = new Map();
    (spec && spec.io || []).filter(x => x.kind === 'onewire').forEach(b => (b.sensors || []).forEach(s =>
      configured.set(String(s.address).toLowerCase(), s.name)));
    return buses.map(([key, v]) => {
      let found = [];
      try { found = JSON.parse(v.value).found || []; } catch { /* shown empty */ }
      const busId = key.split('/')[1];
      const missing = (spec && spec.io || []).filter(x => x.kind === 'onewire' && x.id === busId)
        .flatMap(b => b.sensors || []).filter(s => !found.some(d => String(d.address).toLowerCase() === String(s.address).toLowerCase()));
      const rows = found.map(d => {
        const name = configured.get(String(d.address).toLowerCase());
        return `<tr><td>${name ? esc(name) : `<i class="hint">${esc(t('not named yet'))}</i>`}</td><td><code>${esc(d.address)}</code></td>
          <td class="hint">${esc(d.family)}</td><td><span class="pill ok">${esc(t('on the bus'))}</span></td></tr>`;
      }).concat(missing.map(x => `<tr><td>${esc(x.name)}</td><td><code>${esc(x.address)}</code></td><td></td>
          <td><span class="pill bad" title="${esc(t('configured, but the node does not see it: unplugged, a broken wire, or a wrong address'))}">${esc(t('not found'))}</span></td></tr>`));
      return `<h3>1-Wire · ${esc(humanize(busId))}</h3>
        <div class="table-wrap"><table class="fleet"><thead><tr><th>${esc(t('Sensor'))}</th><th>${esc(t('Address'))}</th><th>${esc(t('Type'))}</th><th></th></tr></thead>
        <tbody>${rows.join('') || `<tr><td colspan="4" class="hint">${esc(t('nothing found on this bus'))}</td></tr>`}</tbody></table></div>
        <div class="row">${can('admin') && live() ? `<button class="small" data-scan="1">${esc(t('Rescan the buses'))}</button>` : ''}
          ${can('admin') && spec && found.some(d => !configured.has(String(d.address).toLowerCase()))
            ? `<a class="button" href="#/config/${encodeURIComponent((node().config || detail.config).name)}">${esc(t('Name the new ones in the configuration ›'))}</a>` : ''}
          <span class="hint">${esc(t('reported {when}', { when: ago(v.at) }))}</span></div>`;
    }).join('');
  }

  const pane = el.querySelector('#pane');
  function draw() {
    head();
    if (building && tab === 'firmware') return;      // the build's log and button stay as they are
    keepFocus(pane, () => { pane.innerHTML = (panes[tab] || panes.overview)(); });
  }
  async function loadGw() {
    try { gw = await api(`/nodes/${mac}/mbg`); } catch (err) { gw = { error: err.message }; }
    if (tab === 'mbg') draw();
  }
  draw();
  if (tab === 'mbg' && node().config) loadGw();
  if (tab === 'overview') api(`/nodes/${mac}/health`).then(h => { hl = h; if (tab === 'overview') draw(); }).catch(() => {});
  if (tab === 'log') api(`/nodes/${mac}/log`).then(r => { logs = r.lines; draw(); scrollLog(); }).catch(() => {});
  function scrollLog() { const pre = pane.querySelector('#nodelog'); if (pre) pre.scrollTop = pre.scrollHeight; }
  // a new line, as the node writes it: its own stream, open while the Log tab is
  let logStream = null;
  if (tab === 'log') {
    logStream = new EventSource(`/nodes/api/nodes/${mac}/log/stream`);
    logStream.addEventListener('log', e => addLine(JSON.parse(e.data)));
    logStream.addEventListener('resync', () => api(`/nodes/${mac}/log`).then(r => { logs = r.lines; draw(); scrollLog(); }).catch(() => {}));
  }
  function addLine(data) {
    if (!logs) return;
    logs.push(data);
    if (logs.length > 300) logs.shift();
    const pre = pane.querySelector('#nodelog');
    if (!pre) return;
    const atEnd = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 20;
    if (logs.length === 1) pre.textContent = '';
    const span = document.createElement('span');
    span.className = `lv-${data.level}`;
    span.textContent = `${new Date(data.at * 1000).toLocaleTimeString()} ${data.line}`;
    pre.append(...(pre.childNodes.length ? ['\n'] : []), span);
    // the page shows what the model keeps: the last 300 lines
    while (pre.querySelectorAll('span').length > 300) {
      const old = pre.firstElementChild;
      if (old.nextSibling && old.nextSibling.nodeType === Node.TEXT_NODE) old.nextSibling.remove();
      old.remove();
    }
    if (atEnd) scrollLog();
  }

  pane.addEventListener('click', async e => {
    const tgt = e.target;
    try {
      if (tgt.dataset.blob) {
        await openBlob(tgt);
      } else if (tgt.dataset.rollback) {
        if (!await confirmDlg(t('Install this build'), t('Install the build {id} of {file} on {node}?\n\nThe node downloads it and restarts, keeping its Wi-Fi.', { id: tgt.dataset.rollback.slice(0, 12), file: `${node().image}.yaml`, node: displayName(node()) }), { ok: t('Install') })) return;
        await api(`/nodes/${mac}/commands`, { method: 'POST', body: JSON.stringify({ action: 'update', build: tgt.dataset.rollback }) });
        go(`#/node/${mac}/history`);
      } else if (tgt.dataset.scan) {
        tgt.disabled = true;
        await api(`/nodes/${mac}/commands`, { method: 'POST', body: JSON.stringify({ action: 'onewire_scan' }) });
      } else if (tgt.dataset.ent) {
        tgt.disabled = true;
        await api(`/nodes/${mac}/entities/${tgt.dataset.ent}`, { method: 'POST', body: JSON.stringify({ command: tgt.dataset.cmd }) });
      } else if (tgt.dataset.setnum) {
        const v = pane.querySelector(`input[data-num="${tgt.dataset.setnum}"]`).value;
        await api(`/nodes/${mac}/entities/${tgt.dataset.setnum}`, { method: 'POST', body: JSON.stringify({ command: v }) });
      } else if (tgt.id === 'fw-update') {
        if (!await confirmDlg(t('Update the node'), t('Update {node} to the last good build of {file}?\n\nIt downloads the build itself and restarts, keeping its Wi-Fi.', { node: displayName(node()), file: `${node().image}.yaml` }), { ok: t('Update') })) return;
        await api(`/nodes/${mac}/commands`, { method: 'POST', body: JSON.stringify({ action: 'update' }) });
        pane.querySelector('#fw-state').textContent = t('sent — the node downloads it and restarts');
      } else if (tgt.id === 'fw-build') {
        const log = pane.querySelector('#fw-log'), state = pane.querySelector('#fw-state');
        log.hidden = false; log.textContent = ''; tgt.disabled = true;
        building = true;
        try {
          const started = await api('/builds', { method: 'POST', body: JSON.stringify({ configuration: `${node().image}.yaml` }) });
          const job = await followBuild(started.id, log, j => { state.textContent = `${j.step || t('building')}…`; });
          state.textContent = job.status === 'success' ? t('built — Update the node to install it') : t('failed') + (job.error ? ': ' + job.error : '');
        } finally {
          building = false; tgt.disabled = false;
          fwLog = log.textContent; fwState = state.textContent;
        }
      } else if (tgt.dataset.loglevel) {
        const r = await api(`/nodes/${mac}/log-level`, { method: 'POST', body: JSON.stringify({ level: tgt.dataset.loglevel, minutes: 10 }) });
        pane.querySelector('#log-state').textContent = r.level === 'warn' ? t('warnings only') : t('{level} for {m} min', { level: r.level, m: r.minutes });
      } else if (tgt.id === 'gw-send' || tgt.id === 'gw-force') {
        const force = tgt.id === 'gw-force';
        const n = node();
        const fileState = gw.config_state === 'edited' || gw.config_state === 'advanced';
        const fromOther = gw.sent && gw.sent.spec && (gw.sent.retired || gw.sent.spec !== (n.config || {}).name);
        const why = fromOther
          ? t('MBG reads this node as device {id}, sent from the configuration {name}.\n\nTake that device over with this configuration?', { id: gw.sent.device_id, name: gw.sent.spec })
          : fileState
            ? t("{file} was changed outside the wizard ({state}). MBG's template is made from the wizard's spec: entities renamed or removed in the file stay in MBG and read nothing.\n\nSend the spec anyway?", { file: `${n.config.name}.yaml`, state: fileWord(gw.config_state) })
            : gw.template === 'edited'
              ? t("MBG's template {id} was edited in MBG.\n\nReplace it with the one made from this node's configuration? Those edits are lost.", { id: gw.template_id })
              : t("MBG's template {id} was not made here.\n\nReplace it with the one made from this node's configuration? Those edits are lost.", { id: gw.template_id });
        if (force && !await confirmDlg(fromOther || fileState ? t('Send anyway') : t("Replace MBG's template"), why,
          { ok: fromOther || fileState ? t('Send') : t('Replace'), danger: true })) return;
        tgt.disabled = true;
        const r = await api(`/nodes/${mac}/mbg`, { method: 'POST', body: JSON.stringify({ force }) });
        gw = null; draw();
        await loadGw();
        const st = pane.querySelector('#gw-state');
        if (st) st.textContent = r.status === 'created' ? t('device {id} made (off)', { id: r.device_id }) : t('updated');
      } else if (tgt.dataset.act) {
        await action(tgt.dataset.act);
      }
    } catch (err) { fail(err); tgt.disabled = false; }
  });

  async function action(act) {
    const n = node(), name = displayName(n);
    if (act === 'rename') {
      const all = [...store.nodes.values()];
      const v = await ask({ title: t('Name, site and tags'), ok: t('Save'), fields: [
        { id: 'label', label: t('Name in the list'), value: n.label || '', hint: t('for a node without a configuration (a configured node shows its display name)') },
        { id: 'site', label: t('Site'), value: n.site || '', placeholder: t('boiler room'), list: [...new Set(all.map(x => x.site).filter(Boolean))] },
        { id: 'tags', label: t('Tags'), value: (n.tags || []).join(', '), placeholder: t('heating, pumps'), hint: t('comma-separated: to find and update several at once') },
      ] });
      if (v) await api(`/nodes/${mac}`, { method: 'PATCH', body: JSON.stringify(v) });
      return;
    }
    const text = {
      restart: t('Restart {name}?', { name }),
      factory_reset: t('Erase every setting on {name}, the Wi-Fi included?\n\nIt restarts as the hotspot "MBG node setup" and must be set up again where it is.', { name }),
      forget: t('Forget {name}?\n\nOnly the list entry goes; a node that is still running reappears within a minute.', { name }),
    }[act];
    if (!await confirmDlg({ restart: t('Restart'), factory_reset: t('Factory reset'), forget: t('Forget') }[act], text,
                          { ok: { restart: t('Restart'), factory_reset: t('Erase everything'), forget: t('Forget') }[act],
                            danger: act !== 'restart' })) return;
    if (act === 'forget') { await api(`/nodes/${mac}`, { method: 'DELETE' }); go('#/'); return; }
    await api(`/nodes/${mac}/commands`, { method: 'POST', body: JSON.stringify({ action: act }) });
  }

  const off = subscribe(async (what, m) => {
    if (m && m !== mac) return;
    if (what === 'gone') { pane.innerHTML = `<p class="hint">${esc(t('This node was forgotten.'))}</p>`; return; }
    if (what === 'state' && tab !== 'entities') return;
    if (what === 'node' && tab === 'history') { try { detail = await api(`/nodes/${mac}`); } catch { /* keep */ } }
    // don't redraw a pane someone is typing in
    if (pane.contains(document.activeElement) && document.activeElement.tagName === 'INPUT') { head(); return; }
    draw();
  });
  return () => { off(); if (logStream) logStream.close(); };
}
