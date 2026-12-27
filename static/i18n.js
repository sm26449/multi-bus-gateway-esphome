// multi-bus-gateway-esphome — the page in Romanian or English.
// Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
//
// The language is the gateway's own setting: MBG keeps it in this browser as
// `mbg-lang`, and this page is served from the same address (/nodes), so a
// choice made in either applies to both.
//
// The English text is the key: t('Update the node') is that text in English
// and its translation in static/lang/<code>.json otherwise. Variables are
// written {name}: t('Update {n} node(s)', {n: 3}). A text with no translation
// shows in English (tests/test_i18n.py keeps every text translated).
export const LANGS = { en: 'English', ro: 'Română' };
let lang = 'en';
let dict = {};

export function current() { return lang; }

export function t(text, vars) {
  let out = (lang !== 'en' && dict[text]) || text;
  if (vars) out = out.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m));
  return out;
}

export async function initLang() {
  let want = 'en';
  try { want = localStorage.getItem('mbg-lang') || ''; } catch { /* private mode */ }
  if (!want) want = (navigator.language || 'en').slice(0, 2);
  lang = LANGS[want] ? want : 'en';
  if (lang !== 'en') {
    try { dict = await (await fetch(`/nodes/static/lang/${lang}.json`)).json(); } catch { lang = 'en'; dict = {}; }
  }
  document.documentElement.lang = lang;
  translateStatic(document);
}

export function setLang(code) {
  try { localStorage.setItem('mbg-lang', code); } catch { /* private mode: this page only */ }
  location.reload();
}

// the page's fixed HTML: elements with data-i18n carry their English text
export function translateStatic(root) {
  root.querySelectorAll('[data-i18n]').forEach(el => { el.textContent = t(el.dataset.i18n || el.textContent.trim()); });
  root.querySelectorAll('[data-i18n-title]').forEach(el => { el.title = t(el.dataset.i18nTitle); });
  root.querySelectorAll('[data-i18n-aria-label]').forEach(el => { el.setAttribute('aria-label', t(el.dataset.i18nAriaLabel)); });
}
