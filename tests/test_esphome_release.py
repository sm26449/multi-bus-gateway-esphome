"""The weekly check for a newer ESPHome: one issue per version, never a second,
and nothing at all outside the public repository."""
import importlib.util
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("check_esphome_release", ROOT / "scripts/check_esphome_release.py")
chk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(chk)

DOCKERFILE = "FROM ghcr.io/esphome/esphome:2026.12.2@sha256:00\nRUN true\n"


def rel(tag, **kw):
    return {"tag_name": tag, "prerelease": False, "draft": False, **kw}


class GitHub:
    def __init__(self, releases, issues=()):
        self.releases, self.issues, self.posted = releases, list(issues), []

    def __call__(self, method, path, body=None):
        if method == "POST":
            self.posted.append((path, body))
            self.issues.insert(0, {"title": body["title"]})
            return {}
        if "/releases" in path:
            return self.releases
        page = int(re.search(r"[?&]page=(\d+)", path)[1])
        return self.issues[(page - 1) * 100:page * 100]


def test_a_newer_stable_release_opens_one_issue_and_never_a_second():
    gh = GitHub([rel("2027.1.0"), rel("2026.12.3")])
    assert chk.run("o/r", DOCKERFILE, gh) == "opened: ESPHome 2027.1.0 is out"
    assert chk.run("o/r", DOCKERFILE, gh) == "already said: ESPHome 2027.1.0 is out"
    [(path, issue)] = gh.posted
    assert path == "/repos/o/r/issues" and "2026.12.2" in issue["body"] and "changelog/2027.1.0/" in issue["body"]
    assert "@" not in issue["body"]                    # nobody is notified by name


def test_the_issue_is_found_on_a_later_page_and_when_closed():
    old = [{"title": f"issue {i}", "state": "open"} for i in range(150)] + [{"title": "ESPHome 2027.1.0 is out", "state": "closed"}]
    gh = GitHub([rel("2027.1.0")], old)
    assert chk.run("o/r", DOCKERFILE, gh).startswith("already said") and not gh.posted


def test_a_pull_request_of_that_title_is_not_the_issue():
    gh = GitHub([rel("2027.1.0")], [{"title": "ESPHome 2027.1.0 is out", "pull_request": {}}])
    chk.run("o/r", DOCKERFILE, gh)
    assert len(gh.posted) == 1


@pytest.mark.parametrize("releases", [
    [rel("2026.12.2")],
    [rel("2026.11.9"), rel("2026.12.2")],               # a fix of an older line, published later
    [rel("2027.1.0b1", prerelease=True), rel("2026.12.2")],
    [rel("2027.1.0b1"), rel("2026.12.2")],              # a beta somebody did not mark
    [rel("2027.1.0", draft=True), rel("2026.12.2")],
])
def test_nothing_newer_and_stable_opens_nothing(releases):
    gh = GitHub(releases)
    assert "newest stable" in chk.run("o/r", DOCKERFILE, gh) and not gh.posted


def test_versions_compare_as_numbers():
    assert chk.newest([rel("2026.9.10"), rel("2026.10.0"), rel("2026.9.9")]) == (2026, 10, 0)


@pytest.mark.parametrize("tag", ["2027.1.0\n@everyone", "v2027.1.0", "2027.1", "2027.1.0-dev", "٢٠٢٧.1.0", None])
def test_only_three_numbers_are_a_version(tag):
    assert chk.parse(tag) is None


def test_an_answer_without_a_release_fails_loudly():
    with pytest.raises(SystemExit):
        chk.run("o/r", DOCKERFILE, GitHub([]))


def test_it_reads_the_version_our_dockerfile_has():
    assert chk.pinned((ROOT / "compiler/Dockerfile").read_text()) >= (2026, 9, 1)


def test_the_workflow_is_weekly_least_privilege_and_only_in_the_public_repository():
    raw = (ROOT / ".github/workflows/esphome-release.yml").read_text()
    wf = yaml.safe_load(raw)
    assert wf["permissions"] == {} and list(wf["jobs"]) == ["check"]
    job, on = wf["jobs"]["check"], wf[True]             # YAML 1.1 reads the key "on" as true
    assert job["permissions"] == {"contents": "read", "issues": "write"}
    assert job["if"] == "github.repository == 'sm26449/multi-bus-gateway-esphome'"
    assert set(on) == {"schedule", "workflow_dispatch"} and re.fullmatch(r"\d+ \d+ \* \* \d", on["schedule"][0]["cron"])


def test_every_action_is_pinned_by_commit():
    for f in (ROOT / ".github/workflows").glob("*.yml"):
        uses = re.findall(r"uses:\s*(\S+)", f.read_text())
        assert uses and all(re.search(r"@[0-9a-f]{40}$", u) for u in uses), f.name
