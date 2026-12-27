"""The page in Romanian (static/i18n.js): every text the page passes to t()
has its translation, with the same {variables}; nothing is translated that
the page no longer says."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
CALL = re.compile(r"""(?<![\w.$])t\(\s*(['"`])((?:\\.|(?!\1).)*?)\1""", re.S)


def _unescape(s: str) -> str:
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), s)


def page_texts():
    """Every literal text the page translates, with where it is."""
    out = {}
    for f in sorted(STATIC.rglob("*.js")):
        if "vendor" in f.parts:
            continue
        # comment lines are notes, not the page's words
        src = "\n".join(line for line in f.read_text().splitlines() if not line.lstrip().startswith("//"))
        for m in CALL.finditer(src):
            q, raw = m.group(1), m.group(2)
            assert not (q == "`" and "${" in raw), f"{f.name}: t(`…${{…}}…`): use {{name}} and t(text, {{name: …}})"
            out.setdefault(_unescape(raw), f"{f.relative_to(ROOT)}")
    html = (STATIC / "index.html").read_text()
    for m in re.finditer(r'data-i18n(?:-title|-aria-label)?="([^"]+)"', html):
        out.setdefault(m.group(1), "static/index.html")
    return out


def _vars(s):
    return sorted(set(re.findall(r"\{(\w+)\}", s)))


def test_the_page_says_something_through_t():
    assert len(page_texts()) > 200


def test_every_text_has_its_romanian():
    ro = json.loads((STATIC / "lang/ro.json").read_text())
    missing = {k: w for k, w in page_texts().items() if k not in ro}
    assert not missing, f"{len(missing)} without a translation, e.g. {list(missing.items())[:5]}"


def test_a_translation_keeps_its_variables():
    ro = json.loads((STATIC / "lang/ro.json").read_text())
    bad = {k: v for k, v in ro.items() if _vars(k) != _vars(v)}
    assert not bad, f"variables differ: {list(bad.items())[:5]}"


def test_nothing_translated_that_the_page_no_longer_says():
    ro = json.loads((STATIC / "lang/ro.json").read_text())
    stale = sorted(set(ro) - set(page_texts()))
    assert not stale, f"{len(stale)} not used any more, e.g. {stale[:5]}"
