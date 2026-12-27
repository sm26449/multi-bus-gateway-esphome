// multi-bus-gateway-esphome — how the history reads: one line per event, and a
// viewer for what an event keeps (a YAML, a build log, a profile).
// Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
import { api, esc } from '/nodes/static/common.js';
import { store, displayName, fmtMac } from '/nodes/static/store.js';
import { fail } from '/nodes/static/ui.js';
import { t } from '/nodes/static/i18n.js';

export const when = ts => ts ? new Date(ts * 1000).toLocaleString() : '—';
const short = s => String(s || '').slice(0, 12);

// what the event's subject is, as a link
export function subjectLink(ev) {
  const s = ev.subject || '';
  if (/^[0-9a-f]{12}$/.test(s)) {
    const n = store.nodes.get(s);
    return `<a href="#/node/${s}">${esc(n ? displayName(n) : fmtMac(s))}</a>`;
  }
  if (ev.kind.startsWith('config.')) return `<a href="#/config/${encodeURIComponent(s)}">${esc(s)}</a>`;
  if (ev.kind === 'build.finished') return `<a href="#/config/${encodeURIComponent(s.replace(/\.yaml$/, ''))}">${esc(s)}</a>`;
  if (ev.kind.startsWith('profile.')) return `<a href="#/boards/${encodeURIComponent(s)}">${esc(s)}</a>`;
  return esc(s);
}

// one line saying what happened
export function describe(ev) {
  switch (ev.kind) {
    case 'config.saved': {
      let out = ev.restored_from ? t('restored an earlier version')
        : ev.regenerated ? t('written again from its spec (the generator changed)')
        : ev.diff ? t('saved (+{added} −{removed} lines)', { added: ev.diff.added, removed: ev.diff.removed }) : t('saved');
      if (ev.replaced) out += ' — ' + (ev.replaced === 'edited' ? t('replaced a file edited in ESPHome Builder')
        : ev.replaced === 'advanced' ? t('took back an advanced file') : t('replaced a file not made by the wizard'));
      return out;
    }
    case 'config.advanced': return t('edits kept: advanced (ESPHome Builder)');
    case 'config.retired': return t('retired (archived on the dashboard)');
    case 'build.finished':
      return t('build {status}', { status: ev.status }) + (ev.error ? ': ' + ev.error : '') + ` · ESPHome ${ev.esphome || '?'}`
        + (ev.identity ? ` · ${short(ev.identity)}` : '') + (ev.firmware_kept ? ' · ' + t('firmware kept') : '');
    case 'deploy.sent':
      return (ev.rollback ? t('rollback sent: {configuration}', { configuration: ev.configuration || '?' })
        : t('update sent: {configuration}', { configuration: ev.configuration || '?' })) + (ev.identity ? ' · ' + short(ev.identity) : '');
    case 'deploy.result':
      return t('update {status}', { status: ev.status }) + (ev.build ? ' — ' + t('running the build of {build}', { build: ev.build }) : '')
        + (ev.detail ? ': ' + ev.detail : '');
    case 'node.command':
      if (ev.action === 'entity') return `${ev.entity} → ${ev.value}`;
      if (ev.answer) return t('answered {action}: {status}', { action: ev.action, status: ev.status }) + (ev.detail ? ' — ' + ev.detail : '');
      return `${ev.action}${ev.bulk ? ' (' + t('bulk') + ')' : ''}${ev.status ? ': ' + ev.status : ''}${ev.detail ? ' — ' + ev.detail : ''}`;
    case 'node.status': return ev.status === 'online' ? t('online') : ev.status === 'offline' ? t('offline') : ev.status;
    case 'node.announced':
      if (ev.first) return t('first seen: {chip} · {image} · {ip}', { chip: ev.chip || '?', image: ev.image || '?', ip: ev.ip || '?' });
      return Object.entries(ev.changed || {}).map(([k, [a, b]]) => `${k} ${a ?? '—'} → ${b ?? '—'}`).join('; ');
    case 'node.forgotten': return t('forgotten ({name} {ip})', { name: ev.name || '', ip: ev.ip || '' });
    case 'node.restarted': return t('started again: {reset}', { reset: ev.reset || '?' });
    case 'node.alert': return t('alert {alert}: {sent}', { alert: ev.alert, sent: ev.sent ? t('sent') : t('not sent') })
      + (ev.detail ? ` (${ev.detail})` : '');
    case 'node.log_level': return t('log level {level} for {minutes} min', { level: ev.level, minutes: ev.minutes });
    case 'mbg.sent': return t('sent to MBG: device {device} {status}, {registers} registers',
      { device: ev.device_id || '?', status: ev.status || '', registers: ev.registers ?? '?' }) + (ev.forced ? ' ' + t("(MBG's edits replaced)") : '');
    case 'rollout.finished': return t('staged update {status}', { status: ev.status }) + (ev.reason ? ': ' + ev.reason : '');
    case 'preset.saved': return t('preset saved: {name}', { name: ev.name || '' });
    case 'preset.deleted': return t('preset deleted');
    case 'node.label': {
      const bits = [];
      if ('label' in ev) bits.push(t('named "{label}"', { label: ev.label || '' }));
      if ('site' in ev) bits.push(t('site "{site}"', { site: ev.site || '' }));
      if ('tags' in ev) bits.push(t('tags: {tags}', { tags: (ev.tags || []).join(', ') || '—' }));
      return bits.join(' · ');
    }
    case 'profile.saved': return (ev.how ? ev.how : t('saved')) + (ev.overrides ? ' ' + t('(overrides the built-in)') : '');
    case 'profile.deleted': return t('deleted');
    case 'auth.sensitive': return ev.what || t('a sensitive read');
    default: return ev.kind;
  }
}

// the stored texts an event points at
export function blobButtons(ev) {
  const out = [];
  if (ev.yaml) out.push(['YAML', ev.yaml]);
  if (ev.spec) out.push(['spec', ev.spec]);
  if (ev.log) out.push(['log', ev.log]);
  if (ev.profile) out.push(['profile', ev.profile]);
  return out.map(([label, sha]) => `<button class="small" data-blob="${esc(sha)}" data-title="${esc(ev.subject)} · ${label}">${label}</button>`).join(' ');
}

// a text in a dialog (a YAML, a log, a diff)
export function showText(title, text) {
  let d = document.getElementById('text-dialog');
  if (!d) {
    d = document.createElement('dialog');
    d.id = 'text-dialog';
    d.innerHTML = `<div class="dialog-head"><b></b><span><button class="small" data-copy>${t('Copy')}</button>
      <button class="small" data-close>${t('Close')}</button></span></div><pre class="log"></pre>`;
    d.addEventListener('click', e => {
      if (e.target.dataset.close !== undefined || e.target === d) d.close();
      if (e.target.dataset.copy !== undefined) navigator.clipboard && navigator.clipboard.writeText(d.querySelector('pre').textContent);
    });
    document.body.appendChild(d);
  }
  d.querySelector('b').textContent = title;
  d.querySelector('pre').textContent = text;
  d.showModal();
}

// a click on any [data-blob] button opens it
export async function openBlob(btn) {
  try {
    const r = await fetch(`/nodes/api/history/blob/${btn.dataset.blob}`);
    if (!r.ok) throw new Error(r.status === 403 ? t('Reading what an event keeps needs the admin role.') : `${r.status}`);
    showText(btn.dataset.title, await r.text());
  } catch (e) { fail(e); }
}

export async function loadEvents(params) {
  const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null)).toString();
  return (await api(`/history?${q}`)).events;
}
