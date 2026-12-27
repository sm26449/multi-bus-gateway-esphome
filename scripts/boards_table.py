#!/usr/bin/env python3
"""The built-in boards as a Markdown table, for boards/README.md (between the
<!-- boards --> markers): python3 scripts/boards_table.py --write"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "boards" / "README.md"
START, END = "<!-- boards:start -->", "<!-- boards:end -->"


def table() -> str:
    rows = ["| Profile | Board | Chip | Network | Buses | Fixed IO | To check |", "|---|---|---|---|---|---|---|"]
    for f in sorted((ROOT / "boards").glob("*.json")):
        if f.name == "schema.json":
            continue
        p = json.loads(f.read_text())
        buses = ", ".join(b.get("label") or b["id"] for b in p.get("buses") or [] if b["type"] in ("uart", "can"))
        kinds = {}
        for x in p.get("fixed") or []:
            kinds[x["kind"]] = kinds.get(x["kind"], 0) + 1
        fixed = ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in kinds.items())
        disputed = sum(1 for x in p.get("fixed") or [] if x.get("disputed"))
        rows.append(f"| `{p['id']}` | {p['name']} | {p['family']}{' · ' + p['module'].split(' (')[0] if p.get('module') else ''} "
                    f"| {p.get('network', 'wifi')} | {buses or '—'} | {fixed or '—'} | {disputed or '—'} |")
    return "\n".join(rows)


if __name__ == "__main__":
    t = table()
    if "--write" in sys.argv:
        s = README.read_text()
        a, b = s.index(START) + len(START), s.index(END)
        README.write_text(s[:a] + "\n" + t + "\n" + s[b:])
    else:
        print(t)
