# Languages

The page speaks **Romanian** or **English**.

## Which one

- **The gateway's own setting.** MBG keeps the chosen language in this browser (`mbg-lang`), and this page is served
  from the same address (`/nodes`), so a choice made in either applies to both.
- **The choice beside the ?** at the top right sets it, and the page reloads in that language.
- **Before any choice,** the browser's language decides (Romanian for `ro`, English otherwise).

## What is translated

**Everything the page itself says:** menus, buttons, dialogs, hints, errors with their next step, the history's
descriptions, and the first-steps guide and glossary (`docs/*.ro.md`). The help panel opens a doc in the page's
language when there is one, and in English otherwise.

**What stays as it is:**
- **data:** a board profile's names, notes and sources; the chips' pin facts; your own names;
- **the server's messages:** the configuration checks' errors and warnings, refusals from the API;
- **the other docs,** which are in English.

What stays English is **marked so** (`lang="en"`), so a screen reader reads it as English: the profiles' texts, the
chips' notes, the server's messages, a doc with no translation in the help panel.

**New IO in the wizard** gets its default name in the page's language ("Releu 3"): it is your name, not an id.

## How it works

`static/i18n.js`. The English text is the key:
- `t('Update the node')` is that text in English, and `static/lang/ro.json["Update the node"]` in Romanian;
- variables are written `{name}`: `t('Update {n} node(s)', {n: 3})`;
- the fixed HTML carries `data-i18n="English text"` (and `data-i18n-title`, `data-i18n-aria-label`);
- words the server sends in English (a file's state, a build's outcome) are mapped through `t()` where shown;
- a text with no translation shows in English.

**`tests/test_i18n.py`** keeps it whole. It finds every `t('…')` literal in `static/` and every `data-i18n` in the page,
and checks that:
- each has its Romanian;
- the `{variables}` are the same in both languages;
- no translation is left that the page no longer says;
- no `t(`…${x}…`)` hides a text from it.

The unit test cannot see text that never passes through `t()`. **`tests/e2e/i18n_e2e.mjs`** closes that: it walks
every view in Romanian (a real node's tabs with `REAL_MAC`), the wizard and a dialog, and **fails** on English left in
the text, the controls' names (`aria-label`) or the dialog, outside what is marked `lang="en"`.

## Adding a language

1. Copy `static/lang/ro.json` to `static/lang/<code>.json` and translate the values.
2. Add the code to `LANGS` in `static/i18n.js`.
3. Optionally, `docs/getting-started.<code>.md` and `docs/glossary.<code>.md`, keeping the numbered sections.
4. Extend `tests/test_i18n.py` to the new file.

MBG must offer the same code for the setting to be shared (its `ui/languages/<code>.json`).
