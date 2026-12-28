"""ogui.compat: the omarchy-apple-dev files the app relies on are all listed, and the Status lines made from the
check's output."""
import re
from pathlib import Path

import pytest

from ogui.compat import (ASC_CHECK_PY, COMPAT_SCRIPT, OPTIONAL_FLAGS, UPSTREAM_FILES, UPSTREAM_FLAGS, UPSTREAM_TESTED,
                         compat_status, repo_status)

ROOT = Path(__file__).resolve().parent.parent
SOURCES = [ROOT / "app.py", *sorted((ROOT / "ogui").glob("*.py"))]
SOURCE_TEXT = "\n".join(p.read_text(encoding="utf-8") for p in SOURCES if p.name != "compat.py")


def test_every_repo_file_the_code_runs_is_listed():
    """A new "$REPO/x.sh" in the code must be added to UPSTREAM_FILES, or the Status check would not cover it."""
    used = set(re.findall(r"\$REPO/([\w./-]+\.(?:sh|py))", SOURCE_TEXT))
    assert used, "no $REPO references found: the regex or the sources moved"
    assert used <= set(UPSTREAM_FILES), f"not in UPSTREAM_FILES: {sorted(used - set(UPSTREAM_FILES))}"


def test_every_listed_file_is_used_somewhere():
    for f in UPSTREAM_FILES:
        assert Path(f).name in SOURCE_TEXT, f"{f} is listed but no code names it"


def test_every_listed_flag_is_passed_somewhere():
    for f, flag in UPSTREAM_FLAGS:
        assert f in UPSTREAM_FILES
        assert flag in SOURCE_TEXT, f"{flag} is listed for {f} but no code passes it"


def test_tested_commit_is_a_full_sha():
    assert re.fullmatch(r"[0-9a-f]{40}", UPSTREAM_TESTED["commit"])
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", UPSTREAM_TESTED["date"])
    assert UPSTREAM_TESTED["commit"] in COMPAT_SCRIPT


def test_script_names_every_file_and_flag():
    for f in UPSTREAM_FILES:
        assert f in COMPAT_SCRIPT
    for f, flag in UPSTREAM_FLAGS:
        assert f"{f}:{flag}" in COMPAT_SCRIPT
    assert ASC_CHECK_PY in COMPAT_SCRIPT
    assert "'ASCCHECK'" in COMPAT_SCRIPT and COMPAT_SCRIPT.count("ASCCHECK") == 2  # heredoc opened and closed


def test_asc_check_is_valid_python():
    compile(ASC_CHECK_PY, "ASC_CHECK_PY", "exec")


OK = {"repo_ok": "1", "compat_missing": "", "compat_flags": "", "compat_asc": "ok"}


@pytest.mark.parametrize("st, ok, text", [
    (OK, True, "scripts, flags and asc.py as expected"),
    ({}, None, "—"),                                                            # no repository: its own line says so
    ({**OK, "compat_missing": "ship.sh tools/asc.py"}, False, "missing: ship.sh, tools/asc.py"),
    ({**OK, "compat_flags": "flutter/build.sh:--install"}, False, "flag gone: flutter/build.sh:--install"),
    ({**OK, "compat_asc": "fail: asc.call(method, path) changed"}, False, "asc.call(method, path) changed"),
    ({**OK, "compat_asc": "warn: asc.upload no longer uses urllib"}, None, "asc.upload no longer uses urllib"),
    ({**OK, "compat_asc": ""}, None, "asc.py check gave no answer"),
    ({**OK, "compat_asc": "Traceback (most recent call last)"}, None, "Traceback (most recent call last)"),
    ({**OK, "compat_missing": "ship.sh", "compat_asc": "fail: x"}, False, "missing: ship.sh"),  # files first
])
def test_compat_status(st, ok, text):
    assert compat_status(st) == (ok, text)


TESTED = {"commit": "abcdef0123456789abcdef0123456789abcdef01", "date": "2026-01-01", "version": "v1"}
REPO = {"repo_ok": "1", "repo": "acc1ece 2026-12-08", "behind": "0", "repo_rel": "same", "repo_dirty": "0"}


@pytest.mark.parametrize("st, ok, text", [
    (REPO, True, "acc1ece 2026-12-08 · up to date"),
    ({}, False, None),
    ({"repo_ok": "1", "repo": ""}, None, "found (not a git repository)"),
    ({**REPO, "behind": "44"}, None, "acc1ece 2026-12-08 · 44 new commits"),
    ({**REPO, "repo_rel": "newer"}, None, "acc1ece 2026-12-08 · newer than checked (abcdef0)"),
    ({**REPO, "repo_rel": "older", "behind": "2"}, None, "acc1ece 2026-12-08 · 2 new commits, older than checked (abcdef0)"),
    ({**REPO, "repo_rel": "unknown"}, None, "acc1ece 2026-12-08 · not on the checked line (abcdef0)"),
    ({**REPO, "repo_dirty": "3"}, None, "acc1ece 2026-12-08 · 3 locally changed files"),
    ({**REPO, "repo_rel": ""}, True, "acc1ece 2026-12-08 · up to date"),  # an older status script: no relation
])
def test_repo_status(st, ok, text):
    assert repo_status(st, TESTED) == (ok, text)


def test_a_flag_only_the_simulator_needs_is_a_note():
    st = {"repo_ok": "1", "compat_flags": "ship.sh:--simulator", "compat_asc": "ok"}
    ok, text = compat_status(st)
    assert ok is None and "Simulator" in text
    ok, text = compat_status({**st, "compat_flags": "ship.sh:--simulator ship.sh:--device"})
    assert ok is False and text == "flag gone: ship.sh:--device"
    assert compat_status({**st, "compat_asc": "fail: asc.call is gone"})[0] is False
    assert set(OPTIONAL_FLAGS) <= {f"{f}:{flag}" for f, flag in UPSTREAM_FLAGS}
