// multi-bus-gateway-esphome — the live state of the fleet, fed by the
// service's Server-Sent Events (GET /nodes/api/stream). Views subscribe to it;
// nothing polls.
// Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
//
// Events: hello {nodes} (everything, on every (re)connect), node {…} (one node's
// whole view), state {mac, key, value, at}, gone {mac}, resync. A node's log lines
// have their own stream, opened by its Log tab (views/node.js).
import { t } from '/nodes/static/i18n.js';

export const store = {
  nodes: new Map(),          // mac → node view (as GET /nodes/api/nodes gives it)
  states: new Map(),         // mac → Map(key → {value, at})
  connected: false,
  me: { user: '', role: 'viewer' },
  status: null,              // GET /nodes/api/status
};
const listeners = new Set();
export function subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn); }
function tell(what, mac, data) { for (const fn of listeners) { try { fn(what, mac, data); } catch (e) { console.error(e); } } }

export const can = role => ({ viewer: 0, operator: 1, admin: 2 }[store.me.role] ?? 0) >= ({ viewer: 0, operator: 1, admin: 2 }[role]);

let es = null, retry = 1000;
export function connect() {
  if (es) es.close();
  es = new EventSource('/nodes/api/stream');
  es.addEventListener('hello', e => {
    const { nodes, states } = JSON.parse(e.data);
    store.nodes = new Map(nodes.map(n => [n.mac, n]));
    store.states = new Map(Object.entries(states || {}).map(([mac, st]) => [mac, new Map(Object.entries(st))]));
    store.connected = true;
    retry = 1000;
    tell('all');
  });
  es.addEventListener('node', e => { const n = JSON.parse(e.data); store.nodes.set(n.mac, n); tell('node', n.mac); });
  es.addEventListener('gone', e => { const { mac } = JSON.parse(e.data); store.nodes.delete(mac); store.states.delete(mac); tell('gone', mac); });
  es.addEventListener('state', e => {
    const s = JSON.parse(e.data);
    if (!store.states.has(s.mac)) store.states.set(s.mac, new Map());
    store.states.get(s.mac).set(s.key, { value: s.value, at: s.at });
    tell('state', s.mac);
  });
  es.addEventListener('resync', () => connect());
  es.onerror = () => {
    // the browser retries by itself; after a login expiry it cannot — reload then
    store.connected = false;
    tell('connection');
    if (es.readyState === EventSource.CLOSED) { setTimeout(connect, retry); retry = Math.min(retry * 2, 30000); }
  };
}

// one node's live states as the node view first loads them (GET /nodes/{mac})
export function seedStates(mac, states) {
  const m = store.states.get(mac) || new Map();
  for (const [k, v] of Object.entries(states || {})) if (!m.has(k)) m.set(k, v);
  store.states.set(mac, m);
}

export function displayName(n) {
  return (n.config && n.config.friendly_name) || n.label || n.name || n.mac;
}
export const fmtMac = mac => String(mac || '').replace(/(..)(?!$)/g, '$1:');
export function ago(ts) {
  if (!ts) return '—';
  const s = Math.max(0, Math.round(Date.now() / 1000 - ts));
  return s < 90 ? t('{n} s ago', { n: s }) : s < 5400 ? t('{n} min ago', { n: Math.round(s / 60) })
    : s < 172800 ? t('{n} h ago', { n: Math.round(s / 3600) }) : t('{n} d ago', { n: Math.round(s / 86400) });
}
// the labels stay English here: the views show them through t()
export const FIRMWARE = {
  up_to_date: ['ok', 'up to date'], update_available: ['warn', 'update available'],
  build_needed: ['warn', 'build needed'], unknown: ['', '—'],
};
