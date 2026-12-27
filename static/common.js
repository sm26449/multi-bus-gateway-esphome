// multi-bus-gateway-esphome — helpers the page's modules share.
// Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
export const $ = id => document.getElementById(id);

export async function api(path, opts = {}) {
  const r = await fetch('/nodes/api' + path, { headers: { 'Content-Type': 'application/json' }, ...opts });
  let body = null;
  try { body = await r.json(); } catch { /* not json */ }
  if (!r.ok) {
    const d = body && body.detail;
    const err = new Error(typeof d === 'string' ? d : (d && d.errors ? d.errors.join('\n') : `${r.status} ${r.statusText}`));
    err.status = r.status;
    err.detail = d;
    throw err;
  }
  return body;
}

export const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

// follow a build to its end, appending its log to a <pre>
export async function followBuild(jobId, logEl, onState) {
  let since = 0, job;
  while (true) {
    job = await api(`/builds/${jobId}?since=${since}`);
    if (job.lines.length) {
      logEl.textContent += job.lines.join('\n') + '\n';
      logEl.scrollTop = logEl.scrollHeight;
    }
    since = job.next;
    if (onState) onState(job);
    if (job.status !== 'running') return job;
    await new Promise(r => setTimeout(r, 1500));
  }
}

// redraw a part of the page without losing the keyboard's place: the
// focused control is found again by its id or its first data- attribute
export function keepFocus(box, redraw) {
  const a = document.activeElement;
  let sel = null;
  if (a && a !== box && box.contains(a)) {
    if (a.id) sel = `#${CSS.escape(a.id)}`;
    else {
      const [k, v] = Object.entries(a.dataset)[0] || [];
      if (k) sel = `${a.tagName.toLowerCase()}[data-${k.replace(/[A-Z]/g, c => '-' + c.toLowerCase())}="${CSS.escape(v)}"]`;
    }
  }
  redraw();
  const again = sel && box.querySelector(sel);
  if (again) again.focus({ preventScroll: true });
}
