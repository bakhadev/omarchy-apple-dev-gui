"""ogui.scripts.PROJECT_SCAN: finding projects in the projects folder and in folders opened with “Open project…”."""
import os
import shutil
import subprocess

import pytest

from ogui.scripts import PROJECT_SCAN, parse_project_scan


def test_parse_scan_output():
    out = ("P|root|swift|/home/me/A|com.a.a\r\n"
           "P|extra|swift|/home/me/A|com.a.a\n"          # the same project found twice: the first one wins
           "P|extra|flutter|/mnt/d/b|\n"                 # no bundle id read
           "M|extra|/mnt/e/gone\n"
           "N|extra|/home/me/empty\n"
           "N|root|~\n"
           "some noise\n")
    projects, missing, empty = parse_project_scan(out)
    assert projects == [("root", "swift", "/home/me/A", "com.a.a"), ("extra", "flutter", "/mnt/d/b", "")]
    assert missing == [("extra", "/mnt/e/gone")]
    assert empty == [("extra", "/home/me/empty"), ("root", "~")]


def test_parse_scan_output_empty():
    assert parse_project_scan("") == ([], [], [])


needs_bash = pytest.mark.skipif(os.name == "nt" or not shutil.which("bash"),
                                reason="needs a Linux bash (on Windows `bash` is the WSL launcher): run these in WSL")


def scan(home, calls):
    script = f"HOME={home}; REPO=$HOME/omarchy-apple-dev\n" + PROJECT_SCAN + calls
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
    return parse_project_scan(r.stdout)


def make(path, files):
    for name, text in files.items():
        f = path / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")


@needs_bash
def test_scan_finds_projects_and_skips_the_rest(tmp_path):
    make(tmp_path, {
        "Swift App/xtool.yml": "name: A\nbundleID: com.a.app\n",
        "flut/pubspec.yaml": "name: flut\n", "flut/ios/Runner.xcodeproj/x": "",
        "noios/pubspec.yaml": "name: noios\n",                       # Flutter without ios/: not buildable here
        ".hidden/H/xtool.yml": "bundleID: com.h\n",
        "omarchy-apple-dev/X/xtool.yml": "bundleID: com.x\n",
        "flutter/packages/p/pubspec.yaml": "", "flutter/packages/p/ios/Runner.xcodeproj/x": "",
        "Swift App/xtool/Out/xtool.yml": "bundleID: com.build\n",
        "a/b/c/deep/xtool.yml": "bundleID: com.deep\n",              # 4 levels down: beyond the projects folder scan
    })
    projects, missing, empty = scan(tmp_path, 'omarchy_projects "$HOME" 3 root\n')
    assert sorted((k, p, b) for _, k, p, b in projects) == [
        ("flutter", f"{tmp_path}/flut", ""), ("swift", f"{tmp_path}/Swift App", "com.a.app")]
    assert (missing, empty) == ([], [])


@needs_bash
def test_scan_opened_folders(tmp_path):
    make(tmp_path, {".work/Deep App/xtool.yml": "bundleID: com.d\n", "empty/readme": ""})
    projects, missing, empty = scan(tmp_path, (
        f"omarchy_projects '{tmp_path}/.work/Deep App/' 1 extra\n"   # inside a hidden folder, with a trailing /
        f"omarchy_projects '{tmp_path}/gone' 1 extra\n"
        f"omarchy_projects '{tmp_path}/empty' 1 extra\n"))
    assert projects == [("extra", "swift", f"{tmp_path}/.work/Deep App", "com.d")]
    assert missing == [("extra", f"{tmp_path}/gone")]
    assert empty == [("extra", f"{tmp_path}/empty")]
