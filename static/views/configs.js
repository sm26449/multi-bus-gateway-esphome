// multi-bus-gateway-esphome — the node configurations: the wizard's, and the
// others on the dashboard (written by hand, in ESPHome Builder).
// Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
import { api, esc } from '/nodes/static/common.js';
import { store, subscribe, can, displayName, fmtMac, ago } from '/nodes/static/store.js';
import { ask, confirmDlg, fail } from '/nodes/static/ui.js';
import { t } from '/nodes/static/i18n.js';

// a function: the texts are translated once the language is loaded
const OWN = () => ({ managed: ['ok', t('wizard')], edited: ['warn', t('edited in ESPHome Builder')],
                     advanced: ['', t('advanced (ESPHome Builder)')], foreign: ['warn', t('not the wizard\'s')],
                     missing: ['bad', t('file missing')], unknown: ['warn', t('compiler unreachable')] });

export default async function configsView(el) {
  const [{ specs }, dash] = await Promise.all([api('/specs'), api('/configs').catch(() => ({ configs: [] }))]);
  const mine = new Set(specs.map(s => `${s.name}.yaml`));
  const others = dash.configs.filter(c => !mine.has(c.configuration));
  const builder = store.status && store.status.builder_url;

  function nodeCell(mac) {
    const n = mac && store.nodes.get(mac);
    if (!n) return `<span class="hint">${esc(fmtMac(mac) || '—')} · ${esc(t('not seen'))}</span>`;
    const st = n.online ? t('online') : t('offline');
    return `<span class="dot ${n.online ? 'on' : 'off'}" title="${esc(st)}"><span class="sr-only">${esc(st)}</span></span> <a href="#/node/${mac}">${esc(displayName(n))}</a>`;
  }
  function draw() {
    el.innerHTML = `
      <div class="toolbar"><h2>${esc(t('Configurations'))}</h2>
        ${can('admin') ? `<a class="button primary" href="#/config/new">${esc(t('New configuration'))}</a>` : ''}</div>
      <div class="table-wrap"><table class="fleet">
        <thead><tr><th>${esc(t('Configuration'))}</th><th>${esc(t('Board'))}</th><th>${esc(t('Node'))}</th><th>IO</th><th>${esc(t('Owner'))}</th><th>${esc(t('Saved'))}</th><th></th></tr></thead>
        <tbody>${specs.map(s => {
          const [cls, txt] = OWN()[s.state] || ['', s.state];
          return `<tr>
            <td><a href="#/config/${encodeURIComponent(s.name)}"><b>${esc(s.name)}</b></a><div class="hint">${esc(s.name)}.yaml</div></td>
            <td>${esc(s.board)}</td><td>${nodeCell(s.mac)}</td><td>${s.io}</td>
            <td><span class="pill ${cls}">${esc(txt)}</span></td>
            <td class="hint">${esc(ago(s.saved_at))}${s.by ? ' · ' + esc(s.by) : ''}</td>
            <td>${can('admin') ? `<button class="small" data-clone="${esc(s.name)}" title="${esc(t('the same IO for another node'))}">${esc(t('Clone…'))}</button>
              <button class="small danger" data-del="${esc(s.name)}">${esc(t('Retire…'))}</button>` : ''}</td></tr>`;
        }).join('') || `<tr><td colspan="7" class="hint">${esc(t('None yet: New configuration, or Configure on a node.'))}</td></tr>`}</tbody>
      </table></div>
      ${others.length ? `<h3>${esc(t('Other configurations on the ESPHome dashboard'))}</h3>
        <p class="hint">${t('Written by hand or in ESPHome Builder. If one includes <code>.mbg-core.yaml</code>, its node appears in the list and takes commands like any other.')}</p>
        <div class="table-wrap"><table class="fleet"><tbody>${others.map(c => `<tr>
          <td><code>${esc(c.configuration)}</code></td><td>${esc(c.name || '')}</td><td>${esc(c.chip || '')}</td>
          <td>${builder ? `<a href="${esc(builder)}" target="_blank" rel="noopener">ESPHome Builder ↗</a>` : ''}</td></tr>`).join('')}
        </tbody></table></div>` : ''}`;
  }
  draw();
  el.addEventListener('click', async e => {
    if (e.target.dataset.clone) { await clone(e.target.dataset.clone); return; }
    const name = e.target.dataset.del;
    if (!name) return;
    if (!await confirmDlg(t('Retire a configuration'), t('Retire the configuration {name}?\n\nIts YAML goes to the ESPHome dashboard\'s archive (kept, restorable there) and the wizard forgets it. The node is not touched: it keeps running what it has.', { name }), { ok: t('Retire'), danger: true })) return;
    try {
      await api(`/specs/${encodeURIComponent(name)}`, { method: 'DELETE' });
      specs.splice(specs.findIndex(s => s.name === name), 1);
      draw();
    } catch (err) { fail(err); }
  });
  return subscribe(what => { if (what !== 'state') draw(); });
}

// the same board and IO for another node: opened in the wizard, saved from there
async function clone(from) {
  const free = [...store.nodes.values()].filter(n => !n.config);
  let v = { display: '', mac: '' };
  for (;;) {
    v = await ask({ title: t('Clone {name}', { name: from }), ok: t('Open in the wizard'),
      text: t("Its board and IO, for another node. 1-Wire sensors are left out: they are the other node's own. Nothing is saved until you save it."),
      fields: [{ id: 'display', label: t('Display name'), value: v.display, placeholder: t('Boiler room 2') },
               { id: 'mac', label: t("The node's MAC"), value: v.mac, placeholder: 'aa:bb:cc:dd:ee:01',
                 hint: free.length ? t('a node without a configuration, from the list, or typed') : t('typed (12 hex digits)'),
                 list: free.map(n => fmtMac(n.mac)) }] });
    if (!v) return;
    const mac = v.mac.toLowerCase().replace(/[^0-9a-f]/g, '');
    if (v.display.trim() && mac.length === 12) {
      location.hash = `#/config/new?from=${encodeURIComponent(from)}&mac=${mac}&display=${encodeURIComponent(v.display.trim())}`;
      return;
    }
    await ask({ title: t('Not yet'), text: t('A display name and the node\'s MAC (12 hex digits) are both needed.'), cancel: '' });
  }
}
