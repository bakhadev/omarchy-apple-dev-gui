"""ogui.scripts.XCSPEC_PY: the Swift Build CopyStrings defaults, checked for Status and set by Repair.
Run on a copy of the three xcspecs with stock values, in a fake toolchain found through `swift` on PATH."""
import os
import subprocess
import sys

import pytest

from ogui.scripts import XCSPEC_PY

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the toolchain lookup is for Linux paths")

SPEC = """(
    {{   Identifier = x;
        Options = (
            {{   Name = {name};
                Type = String;
                DefaultValue = "{value}";
            }},
        );
    }},
)
"""
FILES = {
    "usr/share/pm/SwiftBuild_SWBUniversalPlatform.bundle/CopyStringsFile.xcspec":
        [("STRINGS_FILE_INPUT_ENCODING", "$(InputFileTextEncoding)")],
    "usr/share/pm/SwiftBuild_SWBCore.bundle/CoreBuildSystem.xcspec":   # this one sets it in two specs
        [("STRINGS_FILE_OUTPUT_ENCODING", "UTF-16"), ('"STRINGS_FILE_OUTPUT_ENCODING"', "UTF-16")],
    "usr/share/pm/SwiftBuild_SWBCore.bundle/NativeBuildSystem.xcspec":
        [("STRINGS_FILE_OUTPUT_ENCODING", "UTF-16")],
}


@pytest.fixture
def toolchain(tmp_path):
    root = tmp_path / "swift"
    (root / "usr/bin").mkdir(parents=True)
    driver = root / "usr/bin/swift-driver"
    driver.write_text("#!/bin/sh\n")
    driver.chmod(0o755)
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/swift").symlink_to(driver)  # like /usr/bin/swift -> /usr/lib/swift/usr/bin/swift-driver
    for rel, specs in FILES.items():
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("".join(SPEC.format(name=n, value=v) for n, v in specs))
    return tmp_path


def run(toolchain, mode):
    env = dict(os.environ, PATH=f"{toolchain / 'bin'}{os.pathsep}{os.environ['PATH']}")
    return subprocess.run([sys.executable, "-", mode], input=XCSPEC_PY, capture_output=True, text=True, env=env)


def test_stock_reads_as_none_in_place(toolchain):
    r = run(toolchain, "check")
    assert (r.returncode, r.stdout.strip()) == (1, "0 3")


def test_apply_then_check(toolchain):
    r = run(toolchain, "apply")
    assert r.returncode == 0, r.stderr
    assert "CoreBuildSystem.xcspec: STRINGS_FILE_OUTPUT_ENCODING = binary (2 of 2)" in r.stdout
    assert r.stdout.strip().endswith("3 of 3 in place")
    core = (toolchain / "swift/usr/share/pm/SwiftBuild_SWBCore.bundle/CoreBuildSystem.xcspec").read_text()
    assert core.count('DefaultValue = "binary";') == 2 and "UTF-16" not in core
    assert 'DefaultValue = "utf-8";' in (toolchain / "swift" / next(iter(FILES))).read_text()
    assert run(toolchain, "check").stdout.strip() == "3 3"
    again = run(toolchain, "apply")
    assert again.returncode == 0 and "patched" not in again.stdout  # nothing left to do


def test_half_patched_file_is_not_in_place(toolchain):
    run(toolchain, "apply")
    f = toolchain / "swift/usr/share/pm/SwiftBuild_SWBCore.bundle/CoreBuildSystem.xcspec"
    t = f.read_text()
    i = t.rindex('"binary"')
    f.write_text(t[:i] + '"UTF-16"' + t[i + len('"binary"'):])  # one of its two specs back to stock
    assert run(toolchain, "check").stdout.strip() == "2 3"


def test_no_swift(tmp_path):
    env = dict(os.environ, PATH=str(tmp_path))
    r = subprocess.run([sys.executable, "-", "check"], input=XCSPEC_PY, capture_output=True, text=True, env=env)
    assert r.stdout.strip() == "0 0"
