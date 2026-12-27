// multi-bus-gateway-esphome — hash routes: every view has an address, so a
// node can be linked to and a reload comes back to it.
// Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
//   #/                    the fleet           #/node/<mac>[/<tab>]   one node
//   #/configs             configurations      #/config/<name> | #/config/new?mac=&board=
//   #/boards[/<id>]       board profiles      #/add                  add a node
const routes = [];
let current = null;
let guard = null;                  // a view's unsaved work: {dirty: () => bool, ask: () => Promise<bool>}

import { setHelp } from '/nodes/static/ui.js';

// a view with unsaved work asks before the page leaves it: another view,
// a reload, closing the tab. Opening the help is not leaving.
export function guardLeaving(dirty, ask) { guard = { dirty, ask }; }
window.addEventListener('beforeunload', e => {
  if (guard && guard.dirty()) { e.preventDefault(); e.returnValue = ''; }
});

export function route(pattern, view, tab, help = 'getting-started.md') {
  // "/node/:mac/:tab?" → a regexp with named groups
  const re = new RegExp('^' + pattern.replace(/\/:(\w+)\?/g, '(?:/(?<$1>[^/?]+))?').replace(/:(\w+)/g, '(?<$1>[^/?]+)') + '$');
  routes.push({ re, view, tab, help });
}

export function go(hash) { if (location.hash !== hash) location.hash = hash; else render(); }

export async function render(e) {
  if (e && guard && guard.dirty()) {
    const want = location.hash;
    history.replaceState(null, '', (e.oldURL && new URL(e.oldURL).hash) || '#/');   // stay until the view says it may go
    if (!await guard.ask()) return;
    history.replaceState(null, '', want);
  }
  guard = null;
  const raw = location.hash.replace(/^#/, '') || '/';
  const [path, query] = raw.split('?');
  const params = Object.fromEntries(new URLSearchParams(query || ''));
  const r = routes.find(x => x.re.test(path)) || routes[0];
  const m = path.match(r.re);
  if (current && current.cleanup) current.cleanup();
  document.querySelectorAll('nav.tabs a').forEach(a => {
    a.classList.toggle('on', a.dataset.tab === r.tab);
    if (a.dataset.tab === r.tab) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  });
  setHelp(r.help);                       // a view may point it further (setHelp) once it knows more
  // a fresh element per view: listeners a view puts on it go with it (on the
  // shared #view they outlived the view, and a click in one view reached
  // another's handler — 2026-10-11)
  const el = document.createElement('div');
  document.getElementById('view').replaceChildren(el);
  window.scrollTo(0, 0);
  current = { cleanup: null };
  try {
    // the path's own parts win over the query: ?mac=… must never replace the node in #/node/<mac>
    current.cleanup = await r.view(el, { ...params, ...(m && m.groups || {}) });
  } catch (err) {
    console.error(err);
    el.innerHTML = `<div class="banner warn">${String(err.message || err).replace(/</g, '&lt;')}</div>`;
  }
  // a new view (not the first): the keyboard and a screen reader start at it
  if (e) {
    const head = el.querySelector('h2, h1') || el;
    head.tabIndex = -1;
    head.focus({ preventScroll: true });
  }
}

window.addEventListener('hashchange', render);
