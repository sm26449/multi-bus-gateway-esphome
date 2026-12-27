// multi-bus-gateway-esphome — the board profiles: what each board wires, which
// pins it brings out, and what every pin can do (a reference, read-only).
// Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
import { api, esc } from '/nodes/static/common.js';
import { can } from '/nodes/static/store.js';
import { confirmDlg, fail, toast } from '/nodes/static/ui.js';
import { t } from '/nodes/static/i18n.js';

const STATE = { free: 'ok', fixed: '', reserved: 'warn', unusable: 'bad' };

export default async function boardsView(el, { id }) {
  if (!id) {
    const draw = async () => {
      const { boards, errors } = await api('/boards');
      const src = b => b.generic ? `<span class="pill">${esc(t('generic'))}</span>`
        : b.source === 'custom' ? `<span class="pill warn">${esc(b.overrides ? t('custom · overrides the built-in') : t('custom'))}</span>`
          : `<span class="pill">${esc(t('built-in'))}</span>`;
      el.innerHTML = `<div class="toolbar"><h2>${esc(t('Boards'))}</h2>
          ${can('admin') ? `<a class="button primary" href="#/boards/new">${esc(t('New profile'))}</a>
            <label class="button">${esc(t('Import a profile…'))}<input type="file" id="imp" accept=".json,application/json" hidden></label>` : ''}</div>
        <p class="hint">${t("A profile pre-fills the IO a board wires itself and offers only the pins it brings out. Pin capabilities come from Espressif's own tables. Your own profiles are kept on the service's volume: they survive updates, and one with a built-in's id overrides it until you delete it. How to write one: <code>boards/README.md</code>.")}</p>
        ${Object.keys(errors || {}).length ? `<div class="banner warn">${esc(t('Profiles of yours that could not be loaded:'))}<ul>${Object.entries(errors).map(([f, e]) =>
          `<li><code>${esc(f)}</code>: ${e.map(esc).join('; ')}</li>`).join('')}</ul></div>` : ''}
        <div class="table-wrap"><table class="fleet"><thead><tr><th>${esc(t('Board'))}</th><th>${esc(t('Chip'))}</th><th>${esc(t('Network · buses'))}</th><th>${esc(t('Fixed IO'))}</th><th>${esc(t('Source'))}</th><th></th></tr></thead>
        <tbody>${boards.map(b => `<tr><td><a href="#/boards/${esc(b.id)}"><b lang="en">${esc(b.name)}</b></a>
            ${b.module ? `<div class="hint" lang="en">${esc(b.module)}${b.version ? ' · v' + esc(b.version) : ''}</div>` : ''}</td>
          <td>${esc(b.family)}<div class="hint"><code>${esc(b.board)}</code></div></td>
          <td>${esc(b.network || 'wifi')}${(b.buses || []).length ? ' · ' + b.buses.map(esc).join(', ') : ''}</td>
          <td>${b.fixed || '—'}${b.disputed ? ` <span class="pill warn" title="${esc(t('facts the sources disagree on: check them on the hardware (the wizard repeats them)'))}">${esc(t('{n} to check', { n: b.disputed }))}</span>` : ''}</td><td>${src(b)}</td>
          <td>${can('admin') ? `<a class="small" href="#/boards/new?from=${esc(b.id)}">${esc(t('Duplicate'))}</a> ` : ''}${can('admin') && b.source === 'custom' ? `<a class="small" href="#/boards/${esc(b.id)}/edit">${esc(t('Edit'))}</a> ` : ''}${b.generic ? '' : `<a class="small" href="/nodes/api/boards/${esc(b.id)}/export" download>${esc(t('Export'))}</a>`}
            ${can('admin') && b.source === 'custom' ? ` <button class="small danger" data-del="${esc(b.id)}">${esc(t('Delete…'))}</button>` : ''}</td></tr>`).join('')}</tbody></table></div>`;
    };
    await draw();
    el.addEventListener('change', async e => {
      if (e.target.id !== 'imp' || !e.target.files[0]) return;
      try {
        const profile = JSON.parse(await e.target.files[0].text());
        const r = await api('/boards/import', { method: 'POST', body: JSON.stringify(profile) });
        toast(r.overrides ? t('Imported {name} (it overrides the built-in profile).', { name: r.name }) : t('Imported {name}.', { name: r.name }), 'ok');
        await draw();
      } catch (err) {
        fail(err, err.detail && err.detail.errors ? t('The profile is not valid') : t('Not imported'));
      }
    });
    el.addEventListener('click', async e => {
      const bid = e.target.dataset.del;
      if (!bid || !await confirmDlg(t('Delete a profile'), t('Delete your profile {id}?\n\nConfigurations made with it keep their YAML; a built-in profile it overrode comes back.', { id: bid }), { ok: t('Delete'), danger: true })) return;
      try { await api(`/boards/${encodeURIComponent(bid)}`, { method: 'DELETE' }); await draw(); } catch (err) { fail(err); }
    });
    return () => {};
  }
  const { board, pins } = await api(`/boards/${encodeURIComponent(id)}`);
  const STATES = { free: t('free'), fixed: t('fixed'), reserved: t('reserved'), unusable: t('unusable') };
  el.innerHTML = `<div class="crumbs"><a href="#/boards">${esc(t('Boards'))}</a> ›</div>
    <div class="toolbar"><h2>${esc(board.name)}</h2>
      ${can('admin') ? `<a class="button" href="#/boards/new?from=${esc(board.id)}">${esc(t('Duplicate'))}</a>` : ''}
      ${can('admin') && board.source === 'custom' ? `<a class="button primary" href="#/boards/${esc(board.id)}/edit">${esc(t('Edit'))}</a>` : ''}</div>
    <dl class="facts">
      <dt>${esc(t('Chip / board'))}</dt><dd>${esc(board.family)} · <code>${esc(board.board)}</code>${board.module ? ' · ' + esc(board.module) : ''}</dd>
      ${board.programming ? `<dt>${esc(t('First flash'))}</dt><dd lang="en">${esc(board.programming)}</dd>` : ''}
      ${board.power ? `<dt>${esc(t('Power'))}</dt><dd lang="en">${esc(board.power)}</dd>` : ''}
    </dl>
    ${(board.notes || []).length ? `<ul class="notes" lang="en">${board.notes.map(n => `<li>${esc(n)}</li>`).join('')}</ul>` : ''}
    ${(board.fixed || []).length ? `<h3>${esc(t('What the board wires'))}</h3><div class="table-wrap"><table class="fleet"><tbody>${board.fixed.map(f =>
      `<tr><td><b>${esc(f.name)}</b></td><td>${f.expander ? `${esc(f.expander)} P${f.pin}` : `GPIO${f.gpio}`}</td><td>${esc(f.kind)}${f.inverted ? ' · ' + esc(t('active-low')) : ''}</td>
       <td class="hint" lang="en">${esc(f.note || '')}</td></tr>`).join('')}</tbody></table></div>` : ''}
    <h3>${esc(t('Pins'))}</h3>
    <div class="table-wrap"><table class="fleet pins"><thead><tr><th>GPIO</th><th>${esc(t('State'))}</th><th>${esc(t('Can'))}</th><th>${esc(t('Notes'))}</th></tr></thead>
      <tbody>${pins.map(p => `<tr class="${p.state}">
        <td><b>GPIO${p.gpio}</b>${p.header ? `<div class="hint">${esc(p.header)}</div>` : ''}</td>
        <td><span class="pill ${STATE[p.state] || ''}">${esc(STATES[p.state] || p.state)}</span>${p.why ? `<div class="hint" lang="en">${esc(p.why)}</div>` : ''}</td>
        <td>${[p.input && 'in', p.output && 'out', p.pull && 'pull', p.pwm && 'pwm', p.adc, p.touch, p.dac].filter(Boolean).map(esc).join(' · ')}</td>
        <td class="hint" lang="en">${(p.warnings || []).map(esc).join('<br>')}</td></tr>`).join('')}</tbody></table></div>
    <h3>${esc(t('Sources'))}</h3><ul class="hint" lang="en">${(board.sources || []).map(s =>
      `<li>${esc(s.what)}: ${/^https?:/.test(s.url) ? `<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.url)}</a>` : esc(s.url)}${s.checked ? ' ' + esc(t('(checked {date})', { date: s.checked })) : ''}</li>`).join('')}</ul>`;
  return () => {};
}
