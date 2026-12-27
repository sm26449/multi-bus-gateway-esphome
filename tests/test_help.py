"""The page's help: every doc and section it opens exists, and the docs' links
between each other resolve (static/ui.js renders them in the help panel)."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"


def slug(text: str) -> str:
    """static/ui.js slug(): GitHub's heading anchors."""
    text = re.sub(r"[`*]", "", text.lower())
    text = re.sub(r"[^\w\s-]", "", text).strip()
    return re.sub(r"\s", "-", text)


def anchors(doc: Path) -> set:
    return {slug(m.group(1)) for m in re.finditer(r"^#{1,4}\s+(.*)$", doc.read_text(), re.M)}


def page_targets():
    out = set()
    for f in list((ROOT / "static").glob("*.js")) + list((ROOT / "static/views").glob("*.js")):
        out |= set(re.findall(r"['\"`]((?:adr/)?[a-z0-9][a-z0-9_.-]*\.md(?:#[a-z0-9-]+)?)['\"`]", f.read_text()))
        out |= set(re.findall(r'data-doc="([^"$]+)"', f.read_text()))
    return sorted(out)


@pytest.mark.parametrize("target", page_targets())
def test_every_help_target_of_the_page_exists(target):
    file, _, anchor = target.partition("#")
    doc = DOCS / file
    assert doc.is_file(), target
    if anchor:
        assert anchor in anchors(doc), f"{target}: no such heading"


def test_the_page_opens_the_docs_it_should():
    t = page_targets()
    for must in ("getting-started.md", "glossary.md", "mbg-integration.md", "board-profiles.md", "history.md"):
        assert any(x.split("#")[0] == must for x in t), must


def _links():
    for doc in sorted(DOCS.glob("*.md")):
        for m in re.finditer(r"\]\(((?:adr/)?[a-z0-9][a-z0-9_.-]*\.md)?(#[^)]+)?\)", doc.read_text()):
            if m.group(1) or m.group(2):
                yield doc.name, m.group(1) or doc.name, (m.group(2) or "")[1:]


@pytest.mark.parametrize("src,file,anchor", list(_links()))
def test_links_between_docs_resolve(src, file, anchor):
    doc = DOCS / file
    assert doc.is_file(), f"{src} → {file}"
    if anchor:
        assert anchor in anchors(doc), f"{src} → {file}#{anchor}"


def test_every_io_kind_has_its_wiring_section():
    """The wizard's How to wire link: static/wizard.js WIRING, kind → section."""
    from app.nodespec import KINDS
    src = (ROOT / "static/wizard.js").read_text()
    table = re.search(r"const WIRING = \{(.*?)\};", src, re.S).group(1)
    wiring = dict(re.findall(r"(\w+): '([a-z0-9-]+)'", table))
    assert set(wiring) == set(KINDS) - {"status_led"}
    have = anchors(DOCS / "wiring.md")
    for kind, anchor in wiring.items():
        assert anchor in have, f"{kind}: wiring.md#{anchor}"
