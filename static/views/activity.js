// multi-bus-gateway-esphome — everything that happened: configurations,
// builds, deploys, node events, profiles, sensitive reads. Filterable, paged.
// Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
import { esc } from '/nodes/static/common.js';
import { can } from '/nodes/static/store.js';
import { when, subjectLink, describe, blobButtons, openBlob, loadEvents } from '/nodes/static/history.js';
import { t } from '/nodes/static/i18n.js';

const families = () => [['', t('Everything')], ['config.', t('Configurations')], ['build.', t('Builds')], ['deploy.', t('Deploys')],
                        ['node.', t('Nodes')], ['profile.', t('Board profiles')], ['auth.', t('Sensitive reads')]];

export default async function activityView(el, params) {
  const ui = { kind: params.kind || '', subject: params.subject || '', by: params.by || '', events: [] };
  el.innerHTML = `
    <div class="toolbar"><h2>${esc(t('Activity'))}</h2>
      ${can('admin') ? `<a class="button" href="/nodes/api/backup" download title="${esc(t('everything this service keeps, as one zip'))}">${esc(t('Download a backup'))}</a>` : ''}</div>
    <div class="toolbar">
      <div class="chips" id="fam">${families().map(([k, l]) => `<button class="chip ${ui.kind === k ? 'on' : ''}" data-k="${k}">${esc(l)}</button>`).join('')}</div>
      <input id="subj" type="search" placeholder="${esc(t("a node's MAC, a configuration, a profile…"))}" value="${esc(ui.subject)}">
      <input id="by" type="search" placeholder="${esc(t('who'))}" value="${esc(ui.by)}" size="10">
    </div>
    <div class="table-wrap"><table class="fleet"><thead><tr><th>${esc(t('When'))}</th><th>${esc(t('Who'))}</th><th>${esc(t('What'))}</th><th>${esc(t('Subject'))}</th><th>${esc(t('Detail'))}</th><th></th></tr></thead>
      <tbody id="ev"></tbody></table></div>
    <div class="row"><button id="more">${esc(t('Older'))}</button><span class="hint" id="count"></span></div>`;
  const tbody = el.querySelector('#ev');
  const row = ev => `<tr><td class="hint">${esc(when(ev.at))}</td><td>${esc(ev.by || '—')}${ev.role ? `<div class="hint">${esc(ev.role)}</div>` : ''}</td>
    <td><code>${esc(ev.kind)}</code></td><td>${subjectLink(ev)}</td><td>${esc(describe(ev))}</td>
    <td>${blobButtons(ev)}</td></tr>`;

  async function load(append) {
    const before = append && ui.events.length ? ui.events[ui.events.length - 1].at : undefined;
    const got = await loadEvents({ kind: ui.kind, subject: ui.subject.replace(/:/g, '').trim(), by: ui.by.trim(), before, limit: 100 });
    ui.events = append ? ui.events.concat(got) : got;
    tbody.innerHTML = ui.events.map(row).join('') || `<tr><td colspan="6" class="hint">${esc(t('Nothing recorded yet for this filter.'))}</td></tr>`;
    el.querySelector('#more').hidden = got.length < 100;
    el.querySelector('#count').textContent = t('{n} shown', { n: ui.events.length });
  }
  el.querySelector('#fam').addEventListener('click', e => {
    const b = e.target.closest('[data-k]');
    if (!b) return;
    ui.kind = b.dataset.k;
    el.querySelectorAll('#fam .chip').forEach(x => x.classList.toggle('on', x === b));
    load(false);
  });
  let timer;
  for (const id of ['subj', 'by']) el.querySelector('#' + id).addEventListener('input', e => {
    ui[id === 'subj' ? 'subject' : 'by'] = e.target.value;
    clearTimeout(timer); timer = setTimeout(() => load(false), 300);
  });
  el.querySelector('#more').addEventListener('click', () => load(true));
  tbody.addEventListener('click', e => { const b = e.target.closest('[data-blob]'); if (b) openBlob(b); });
  await load(false);
  return () => clearTimeout(timer);
}
