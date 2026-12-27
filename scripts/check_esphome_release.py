#!/usr/bin/env python3
"""Is there a newer stable ESPHome than the one in compiler/Dockerfile? If so,
open one issue that says so; never a second one for the same version.

    GITHUB_REPOSITORY=owner/name GH_TOKEN=... python3 scripts/check_esphome_release.py [--dry-run]

Run weekly by .github/workflows/esphome-release.yml. It changes no file: the
upgrade is a person's work (docs/operations.md, "Upgrading ESPHome"). What the
releases API answers is data: only a tag that is three numbers is used, and it
is the only part of the answer that reaches the issue.
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
from pathlib import Path
from typing import Callable, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
API = "https://api.github.com"
UPSTREAM = "esphome/esphome"
TITLE = "ESPHome {} is out"
Version = Tuple[int, int, int]


def parse(tag: object) -> Optional[Version]:
    """2026.12.2 -> (2026, 12, 2); a beta, a dev build or anything else -> None"""
    m = re.fullmatch(r"(20\d\d)\.(\d{1,2})\.(\d{1,3})", str(tag), re.ASCII)
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


def text(v: Version) -> str:
    return ".".join(map(str, v))


def pinned(dockerfile: str) -> Version:
    m = re.search(r"^FROM ghcr\.io/esphome/esphome:([^@\s]+)", dockerfile, re.M)
    v = parse(m[1]) if m else None
    if v is None:
        raise SystemExit("compiler/Dockerfile: no stable ESPHome version in its FROM line")
    return v


def newest(releases: List[dict]) -> Optional[Version]:
    """The highest stable version: by number, not by date (an older line may get a fix later)."""
    found = [parse(r.get("tag_name")) for r in releases if not r.get("prerelease") and not r.get("draft")]
    return max((v for v in found if v), default=None)


def request(method: str, path: str, body: Optional[dict] = None):
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
               "User-Agent": "esphome-release-check"}
    if os.environ.get("GH_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
    req = urllib.request.Request(API + path, method=method, headers=headers,
                                 data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def already_open(repo: str, title: str, call: Callable) -> bool:
    """An issue of this title exists, open or closed: closing it means "seen", not "tell me again".
    The list, not the search: the search index lags behind, and a second run would not see the first's."""
    for page in range(1, 51):
        issues = call("GET", f"/repos/{repo}/issues?state=all&per_page=100&page={page}")
        if any(i.get("title") == title and "pull_request" not in i for i in issues):
            return True
        if len(issues) < 100:
            return False
    raise SystemExit("too many issues to be sure there is none yet: nothing opened")


def body(have: Version, new: Version) -> str:
    return (f"The compiler is on ESPHome {text(have)} (`compiler/Dockerfile`). "
            f"The newest stable release is **{text(new)}**.\n\n"
            f"- Release: https://github.com/{UPSTREAM}/releases/tag/{text(new)}\n"
            f"- Breaking changes: https://esphome.io/changelog/{new[0]}.{new[1]}.0/\n"
            "- The steps: `docs/operations.md`, \"Upgrading ESPHome\"\n\n"
            "Nothing was changed. Close this issue to skip the version: the check does not open it again.\n")


def run(repo: str, dockerfile: str, call: Callable = request, dry_run: bool = False) -> str:
    have = pinned(dockerfile)
    new = newest(call("GET", f"/repos/{UPSTREAM}/releases?per_page=100"))
    if new is None:
        raise SystemExit("no stable release in the answer: the check could not be made")
    if new <= have:
        return f"ESPHome {text(have)} is the newest stable release"
    title = TITLE.format(text(new))
    if already_open(repo, title, call):
        return f"already said: {title}"
    if dry_run:
        return f"would open: {title}"
    call("POST", f"/repos/{repo}/issues", {"title": title, "body": body(have, new)})
    return f"opened: {title}"


if __name__ == "__main__":
    print(run(os.environ["GITHUB_REPOSITORY"], (ROOT / "compiler/Dockerfile").read_text(),
              dry_run="--dry-run" in sys.argv[1:]))
