"""ogui.projects: xtool.yml edits, pubspec build numbers, the build-number bash for Validate/Export/Distribute."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from ogui.projects import ProjectsMixin


class Var:
    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value


class Projects(ProjectsMixin):
    """The mixin with only what the build-number code reads from the app."""

    def __init__(self, tmp, cfg=None, version=""):
        self.tmp = Path(tmp)
        self.cfg = cfg or {}
        self.v_version = Var(version)

    def unc(self, linux_path):
        return self.tmp


# ---------------------------------------------------------------- xtool.yml
def test_yml_get_set():
    text = "name: App\nbundleID: 'com.a.b'\nversion: 1\n"
    assert ProjectsMixin._yml_get(text, "bundleID") == "com.a.b"
    assert ProjectsMixin._yml_get(text, "infoPath") == ""
    text = ProjectsMixin._yml_set(text, "bundleID", "com.x.y")
    assert text == "name: App\nbundleID: com.x.y\nversion: 1\n"
    assert ProjectsMixin._yml_set("name: App", "infoPath", "Info.plist") == "name: App\ninfoPath: Info.plist\n"


def test_yml_set_only_top_level_key():
    text = "bundleIDPrefix: a\nbundleID: b\n"  # a longer key with the same start is not the key
    assert ProjectsMixin._yml_get(text, "bundleID") == "b"


# ---------------------------------------------------------------- build numbers
@pytest.mark.parametrize("number, nxt", [("1", "2"), ("9", "10"), ("1.0.3", "1.0.4"), ("", "1"), ("202611271113", "202611271114")])
def test_plus_one(number, nxt):
    assert ProjectsMixin._plus_one(number) == nxt


def test_build_mode_defaults(tmp_path):
    pr = Projects(tmp_path)
    assert pr._build_mode_of({"path": "/a", "kind": "flutter"}) == ("pubspec", "")
    assert pr._build_mode_of({"path": "/a", "kind": "swift"}) == ("date", "")
    pr.cfg = {"build_opts": {"/a": {"mode": "pubspec"}, "/m": {"mode": "manual", "value": "7"}}}
    assert pr._build_mode_of({"path": "/a", "kind": "swift"}) == ("date", "")  # pubspec means nothing for Swift
    assert pr._build_mode_of({"path": "/m", "kind": "swift"}) == ("manual", "7")


@pytest.mark.parametrize("line, build", [
    ("version: 1.0.0+7", "7"), ("version: 1.2.3+12 # comment", "12"), ("version:   2.0.0", ""),
    ("version: 1.0.0+1.2", "1.2"), ("  version: 1.0.0+5", ""),  # indented: not the top-level key
])
def test_pubspec_build(tmp_path, line, build):
    (tmp_path / "pubspec.yaml").write_text(f"name: app\n{line}\nenvironment:\n", encoding="utf-8")
    assert Projects(tmp_path)._pubspec_build({"path": "/p"}) == build


def test_set_pubspec_build_keeps_the_rest(tmp_path):
    pf = tmp_path / "pubspec.yaml"
    pf.write_text("name: app\nversion: 1.4.0+3 # keep\nflutter:\n  uses-material-design: true\n", encoding="utf-8")
    Projects(tmp_path)._set_pubspec_build({"path": "/p"}, "4")
    assert pf.read_text(encoding="utf-8") == "name: app\nversion: 1.4.0+4 # keep\nflutter:\n  uses-material-design: true\n"


def test_set_pubspec_build_without_version_line(tmp_path):
    (tmp_path / "pubspec.yaml").write_text("name: app\n", encoding="utf-8")
    with pytest.raises(OSError, match="version"):
        Projects(tmp_path)._set_pubspec_build({"path": "/p"}, "4")


def test_build_number_sh_date_mode(tmp_path):
    pr = Projects(tmp_path)
    p = {"path": "/home/me/app", "kind": "swift", "bundle": "com.a.b"}
    assert pr._build_number_sh(p, upload=False) == ""  # Validate keeps the project's own number
    s = pr._build_number_sh(p, upload=True)
    assert s.startswith("export BUILD_NUMBER=$(date -u +%Y%m%d%H%M)\n")
    assert "asc.call" not in s  # a date never repeats: no App Store Connect check


def test_build_number_sh_manual_upload_check_is_quoted(tmp_path):
    pr = Projects(tmp_path, {"build_opts": {"/a": {"mode": "manual", "value": "12"}}}, version="1.0 $(x)")
    s = pr._build_number_sh({"path": "/a", "kind": "swift", "bundle": "com.a.b"}, upload=True)
    assert "export BUILD_NUMBER=12\n" in s
    assert "\"$PY\" - com.a.b '1.0 $(x)' \"$BUILD_NUMBER\" <<'PYEOF'" in s
    # the placeholders inside the Python part are left alone
    assert 'bid, ver, num = sys.argv[1:4]' in s and "VERSION" not in s.split("PYEOF")[1].replace("version", "")


@pytest.mark.skipif(os.name == "nt" or not shutil.which("bash"),
                    reason="needs a Linux bash (on Windows `bash` is the WSL launcher): run these in WSL")
@pytest.mark.parametrize("line, out, rc", [
    ("version: 1.0.0+7", "Build number: 7 (pubspec)", 0),
    ("version: 2.1.0+1.0.3 # x", "Build number: 1.0.3 (pubspec)", 0),
    ("version: 1.0.0", "FAIL: pubspec.yaml has no build number", 1),
])
def test_build_number_sh_pubspec_in_bash(tmp_path, line, out, rc):
    """The sed in the bash reads the same +N as the Python side (_pubspec_build)."""
    (tmp_path / "pubspec.yaml").write_text(f"name: app\n{line}\n", encoding="utf-8")
    p = {"path": str(tmp_path), "kind": "flutter", "bundle": "com.a.b"}
    s = Projects(tmp_path)._build_number_sh(p, upload=False)
    r = subprocess.run(["bash", "-c", s], capture_output=True, text=True)
    assert r.returncode == rc and out in r.stdout
    if rc == 0:
        assert out.split(": ")[1].split(" ")[0] == Projects(tmp_path)._pubspec_build(p)
