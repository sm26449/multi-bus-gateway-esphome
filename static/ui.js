// multi-bus-gateway-esphome — the page's dialogs, notices and help panel.
// Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
//
// No alert(), confirm() or prompt(): they block the page, cannot say which
// button is the dangerous one, and lose the text a user needs to copy. A real
// <dialog> instead (Escape cancels, the safe button has the focus), short
// notices for what needs no answer, and a side panel that opens the docs
// where the user is (docs served under /nodes/docs/).
import { esc } from '/nodes/static/common.js';
import { current, t } from '/nodes/static/i18n.js';

// ── dialogs ──────────────────────────────────────────────────────────────────
// ask({title, text, ok, cancel, danger, input: {label, value}, fields, copy, html})
//   → true / false; the input's text / null; with fields [{id, label, value,
//   placeholder, hint, list: [suggestions]}], {id: text} / null
export function ask({ title = '', text = '', ok = t('OK'), cancel = t('Cancel'), danger = false, input = null,
                      fields = null, copy = null, html = '', collect = null } = {}) {
  return new Promise(resolve => {
    // what had the focus gets it back when the dialog closes; if a live update
    // removed it meanwhile, the view's heading does
    const opener = document.activeElement;
    const d = document.createElement('dialog');
    d.className = 'dlg';
    const uid = `dlg-${++dialogs}`;
    if (title) d.setAttribute('aria-labelledby', `${uid}-title`);
    if (text) d.setAttribute('aria-describedby', `${uid}-text`);
    d.innerHTML = `<form method="dialog">
      ${title ? `<h2 id="${uid}-title">${esc(title)}</h2>` : ''}
      ${text ? `<div class="dlg-text" id="${uid}-text">${esc(text).replace(/\n/g, '<br>')}</div>` : ''}${html}
      ${input ? `<label>${esc(input.label || '')}<input id="dlg-input" value="${esc(input.value ?? '')}" autocomplete="off"></label>` : ''}
      ${(fields || []).map((f, i) => `<label>${esc(f.label || '')}<input data-field="${esc(f.id)}" value="${esc(f.value ?? '')}"
          placeholder="${esc(f.placeholder || '')}" autocomplete="off" ${f.list ? `list="dlg-list-${i}"` : ''}>
          ${f.hint ? `<span class="hint">${esc(f.hint)}</span>` : ''}</label>
          ${f.list ? `<datalist id="dlg-list-${i}">${f.list.map(v => `<option value="${esc(v)}">`).join('')}</datalist>` : ''}`).join('')}
      ${copy != null ? `<div class="dlg-copy"><input id="dlg-copy" readonly value="${esc(copy)}"><button type="button" id="dlg-copybtn">${esc(t('Copy'))}</button></div>` : ''}
      <div class="dlg-buttons">
        ${cancel ? `<button value="cancel" id="dlg-cancel">${esc(cancel)}</button>` : ''}
        <button value="ok" id="dlg-ok" class="${danger ? 'danger-fill' : 'primary'}">${esc(ok)}</button>
      </div></form>`;
    document.body.appendChild(d);
    const cp = d.querySelector('#dlg-copybtn');
    if (cp) cp.addEventListener('click', async () => {
      const f = d.querySelector('#dlg-copy');
      f.select();
      try { await navigator.clipboard.writeText(f.value); cp.textContent = t('Copied'); } catch { document.execCommand('copy'); }
    });
    d.addEventListener('close', () => {
      const yes = d.returnValue === 'ok';
      // collect(dialog): more values the caller reads itself (checkboxes in its html)
      const v = fields ? (yes ? { ...Object.fromEntries([...d.querySelectorAll('[data-field]')].map(x => [x.dataset.field, x.value])),
                                  ...(collect ? collect(d) : {}) } : null)
        : input ? (yes ? d.querySelector('#dlg-input').value : null) : yes;
      d.remove();
      giveFocusBack(opener);
      resolve(v);
    });
    d.showModal();
    // the safe choice has the focus: Enter never confirms something dangerous by accident
    (input ? d.querySelector('#dlg-input') : fields ? d.querySelector('[data-field]')
      : d.querySelector(danger && cancel ? '#dlg-cancel' : '#dlg-ok')).focus();
  });
}

let dialogs = 0;

// the focus back where it was, or on something that still exists
export function giveFocusBack(el) {
  const target = el && el.isConnected && el !== document.body ? el
    : document.querySelector('#view h2, #view h1, #view [tabindex="-1"]') || document.getElementById('view');
  if (!target) return;
  if (!target.matches('a, button, input, select, textarea, [tabindex]')) target.tabIndex = -1;
  target.focus({ preventScroll: true });
}

export const confirmDlg = (title, text, opts = {}) => ask({ title, text, ok: opts.ok || t('OK'), danger: !!opts.danger, ...opts });
export const promptDlg = (title, label, value = '', opts = {}) => ask({ title, input: { label, value }, ok: opts.ok || t('Save'), ...opts });
export const tell = (title, text, opts = {}) => ask({ title, text, cancel: '', ...opts });

// ── errors: what went wrong, and what to do next ────────────────────────────
const NEXT = {
  0: () => t('The service cannot be reached: check the connection and reload the page.'),
  401: () => t('Your session ended: reload the page to sign in again.'),
  403: () => t('Your role does not allow this: ask an admin.'),
  404: () => t('It is gone: reload the page.'),
  409: () => '',
  502: () => t('A service this one depends on did not answer as expected: try again in a minute; the message says which.'),
  503: () => t('This part is not set up yet: the message says what is missing.'),
};
export function fail(err, title = t('That did not work')) {
  const detail = err && err.detail;
  const lines = detail && detail.errors ? detail.errors : [String((err && err.message) || err)];
  const next = (NEXT[err && err.status != null ? err.status : 0] || (() => ''))();
  return ask({ title, cancel: '', html: `<ul class="errs">${lines.map(l => `<li>${esc(l)}</li>`).join('')}</ul>`
    + (next ? `<p class="hint">${esc(next)}</p>` : '') });
}

// ── notices: no answer needed ───────────────────────────────────────────────
export function toast(text, kind = 'info', ms = 5000) {
  let box = document.getElementById('toasts');
  if (!box) { box = document.createElement('div'); box.id = 'toasts'; box.setAttribute('role', 'status'); document.body.appendChild(box); }
  const el = document.createElement('div');
  el.className = `toast ${kind}`;
  el.textContent = text;
  box.appendChild(el);
  setTimeout(() => el.remove(), kind === 'error' ? Math.max(ms, 8000) : ms);
}

// ── help: the docs, in a side panel ─────────────────────────────────────────
let helpFor = 'getting-started.md';
export function setHelp(doc) { helpFor = doc; }

let helpOpener = null;
function closeHelp(panel) {
  if (panel.hidden) return;
  panel.hidden = true;
  giveFocusBack(helpOpener);                  // where the user was before the help
  helpOpener = null;
}

export async function openHelp(target = helpFor) {
  let panel = document.getElementById('help');
  if (!panel) {
    panel = document.createElement('aside');
    panel.id = 'help';
    panel.hidden = true;
    panel.setAttribute('aria-labelledby', 'help-title');
    panel.innerHTML = `<div class="help-head"><b id="help-title" tabindex="-1">${esc(t('Help'))}</b>
        <a href="#" data-doc="getting-started.md">${esc(t('First steps'))}</a><a href="#" data-doc="glossary.md">${esc(t('Glossary'))}</a>
        <button class="small" id="help-close" aria-label="${esc(t('Close the help'))}">×</button></div><div id="help-body"></div>`;
    document.body.appendChild(panel);
    panel.addEventListener('click', e => {
      if (e.target.id === 'help-close') { closeHelp(panel); return; }
      const a = e.target.closest('a[data-doc]');
      if (a) { e.preventDefault(); openHelp(a.dataset.doc); }
    });
    document.addEventListener('keydown', e => { if (e.key === 'Escape' && !document.querySelector('dialog[open]')) closeHelp(panel); });
  }
  if (panel.hidden) {
    helpOpener = document.activeElement;
    panel.hidden = false;
    panel.querySelector('#help-title').focus();            // the keyboard follows the help it opened
  }
  const [file, anchor] = target.split('#');
  const body = panel.querySelector('#help-body');
  body.innerHTML = `<p class="hint">${esc(t('Loading…'))}</p>`;
  try {
    // the doc in the page's language when there is one (getting-started.ro.md), else English
    let r = null;
    if (current() !== 'en') {
      r = await fetch('/nodes/docs/' + file.replace(/\.md$/, `.${current()}.md`));
      if (!r.ok) r = null;
    }
    // English on a page in another language says so: a screen reader reads it as English
    if (!r && current() !== 'en') body.lang = 'en'; else body.removeAttribute('lang');
    r = r || await fetch('/nodes/docs/' + file);
    if (!r.ok) throw new Error(`${file}: ${r.status}`);
    body.innerHTML = markdown(await r.text(), file);
    // a translated doc's headings differ: its numbered section is the same one
    const num = anchor && (anchor.match(/^(\d+)-/) || [])[1];
    const at = anchor && (body.querySelector(`[id="${CSS.escape(anchor)}"]`)
      || (num && [...body.querySelectorAll('[id]')].find(h => h.id.startsWith(num + '-'))));
    if (at) at.scrollIntoView(); else body.scrollTop = 0;
  } catch (e) {
    body.innerHTML = `<p class="hint">${esc(e.message)}</p>`;
  }
}

// ── a small Markdown renderer for our own docs ──────────────────────────────
// Everything is escaped first; only the shapes the docs use are rendered:
// headings, paragraphs, lists (nested by indentation), tables, code blocks,
// quotes, inline code, bold, italics and links. A link to another doc opens in
// the panel; any other opens in a new tab.
export const slug = s => s.toLowerCase().replace(/[`*]/g, '')
  .replace(/[^\p{L}\p{N}\s_-]/gu, '').trim().replace(/\s/g, '-');

function inline(s, file) {
  const codes = [];
  s = esc(s).replace(/`([^`]+)`/g, (_, c) => { codes.push(c); return `\u0000${codes.length - 1}\u0000`; });
  s = s.replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>').replace(/(^|[\s(])\*([^*\s][^*]*)\*/g, '$1<i>$2</i>');
  s = s.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_, t, u) => {
    const url = u.replace(/&amp;/g, '&');
    const m = url.match(/^(?:\.\/)?((?:adr\/)?[a-z0-9][a-z0-9_.-]*\.md)?(#[^)]*)?$/i);
    if (m && (m[1] || m[2])) {
      const dir = file.includes('/') ? file.slice(0, file.lastIndexOf('/') + 1) : '';
      const doc = m[1] ? (m[1].startsWith('adr/') ? m[1] : dir + m[1]) : file;
      return `<a href="#" data-doc="${esc(doc + (m[2] || ''))}">${t}</a>`;
    }
    if (/^https?:\/\//.test(url)) return `<a href="${esc(url)}" target="_blank" rel="noopener">${t} ↗</a>`;
    return t;                                   // a path in the repository: text only
  });
  return s.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codes[i]}</code>`);
}

export function markdown(text, file = '') {
  const lines = text.replace(/\r/g, '').split('\n');
  const out = [];
  let i = 0;
  const isTable = l => /^\s*\|.*\|\s*$/.test(l);
  const isList = l => /^\s*([-*]|\d+\.)\s+/.test(l);
  while (i < lines.length) {
    const l = lines[i];
    if (/^\s*```/.test(l)) {
      const buf = [], pad = l.match(/^\s*/)[0].length;
      for (i++; i < lines.length && !/^\s*```/.test(lines[i]); i++) buf.push(lines[i].slice(pad));
      i++;
      out.push(`<pre class="log">${esc(buf.join('\n'))}</pre>`);
    } else if (/^#{1,4}\s/.test(l)) {
      const n = l.match(/^#+/)[0].length, t = l.slice(n).trim();
      out.push(`<h${n + 1} id="${esc(slug(t))}">${inline(t, file)}</h${n + 1}>`);
      i++;
    } else if (isTable(l)) {
      const rows = [];
      for (; i < lines.length && isTable(lines[i]); i++) rows.push(lines[i]);
      const cells = r => r.trim().replace(/^\||\|$/g, '').split(/(?<!\\)\|/).map(c => c.trim().replace(/\\\|/g, '|'));
      const body = rows.filter((r, k) => !(k === 1 && /^[\s|:-]+$/.test(r)));
      out.push(`<div class="table-wrap"><table><thead><tr>${cells(body[0]).map(c => `<th>${inline(c, file)}</th>`).join('')}</tr></thead><tbody>`
        + body.slice(1).map(r => `<tr>${cells(r).map(c => `<td>${inline(c, file)}</td>`).join('')}</tr>`).join('') + '</tbody></table></div>');
    } else if (isList(l)) {
      const stack = [];
      for (; i < lines.length && (isList(lines[i]) || (/^\s+\S/.test(lines[i]) && stack.length))
             && !/^\s*```/.test(lines[i]) && !isTable(lines[i]); i++) {
        const li = lines[i];
        const m = li.match(/^(\s*)([-*]|\d+\.)\s+(.*)$/);
        if (!m) { out.push(' ' + inline(li.trim(), file)); continue; }   // a wrapped line of the item
        const depth = m[1].length, tag = /\d/.test(m[2]) ? 'ol' : 'ul';
        while (stack.length && depth < stack[stack.length - 1].depth) out.push(`</li></${stack.pop().tag}>`);
        // a numbered list that goes on after a paragraph keeps its numbers (3. after 2.)
        const start = tag === 'ol' && parseInt(m[2], 10) > 1 ? ` start="${parseInt(m[2], 10)}"` : '';
        if (stack.length && depth === stack[stack.length - 1].depth && tag !== stack[stack.length - 1].tag) {
          out.push(`</li></${stack.pop().tag}>`);              // "- a" then "1. b" at one depth: two lists
        }
        if (!stack.length || depth > stack[stack.length - 1].depth) { out.push(`<${tag}${start}>`); stack.push({ depth, tag }); }
        else out.push('</li>');
        out.push(`<li>${inline(m[3], file)}`);
      }
      while (stack.length) out.push(`</li></${stack.pop().tag}>`);
    } else if (/^>\s?/.test(l)) {
      const buf = [];
      for (; i < lines.length && /^>\s?/.test(lines[i]); i++) buf.push(lines[i].replace(/^>\s?/, ''));
      out.push(`<blockquote>${inline(buf.join(' '), file)}</blockquote>`);
    } else if (!l.trim()) {
      i++;
    } else {
      const buf = [];
      for (; i < lines.length && lines[i].trim() && !/^(#{1,4}\s|\s*```|>)/.test(lines[i]) && !isTable(lines[i]) && !isList(lines[i]); i++) buf.push(lines[i].trim());
      out.push(`<p>${inline(buf.join(' '), file)}</p>`);
    }
  }
  return out.join('\n');
}
