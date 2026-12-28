"""ogui.simulator: the Status line, the hub address, and the scripts run against stand-ins for x86sim and ship.sh."""
import os
import re
import shutil
import subprocess
import sys

import pytest

from ogui import simulator as sim

READY = {"sim": "1", "sim_ios": "1", "sim_state": "running", "sim_home": "1"}
needs_bash = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="needs a Linux bash")


@pytest.mark.parametrize("st, ok, text", [
    ({}, None, "not set up"),
    ({"sim": "1"}, None, "iOS is not downloaded"),
    ({"sim": "1", "sim_ios": "1"}, None, "no device"),
    (READY, True, "running"),
    ({**READY, "sim_home": ""}, None, "starting"),
    ({**READY, "sim_state": "off", "sim_home": ""}, True, "off"),
    ({**READY, "sim_state": "unresponsive"}, None, "unresponsive"),
])
def test_sim_status(st, ok, text):
    got = sim.sim_status(st)
    assert got[0] is ok and text in got[1]


@pytest.mark.parametrize("lines, url", [
    (["x", "hub: http://127.0.0.1:7381"], "http://127.0.0.1:7381"),
    (["hub: http://evil.example:7380"], None),
    (["hub: http://127.0.0.1:7380/?t=secret"], None),
    ([], None),
])
def test_hub_url(lines, url):
    assert sim.hub_url(lines) == url


STATUS = """x86sim serve: pid 5, listening on 127.0.0.1:7380
control (watch and drive):
  local        http://127.0.0.1:7380/?t=CONTROL-1_a
view only:
  local        http://127.0.0.1:7380/?t=VIEW
"""


@pytest.mark.parametrize("status, link", [
    (STATUS, "http://127.0.0.1:7380/?t=CONTROL-1_a"),
    (STATUS.replace("127.0.0.1:7380/?t=C", "evil.example/?t=C"), None),
    ("x86sim serve: not running", None)])
def test_control_link(status, link):
    assert sim.control_link(status) == link


def test_the_browser_gets_the_token_and_the_log_does_not(monkeypatch):
    opened, log = [], []

    class Now:  # a thread that runs at once
        def __init__(self, target, daemon):
            self.start = target
    monkeypatch.setattr(sim.threading, "Thread", Now)
    monkeypatch.setattr(sim.webbrowser, "open", opened.append)
    w = Window()
    w.logln, w.refresh_status = lambda text, tag=None: log.append(text), lambda: None
    w.wsl_quiet, w.post = lambda script, timeout: (0, STATUS), lambda kind, f, *a: f(*a)
    w._simulator_done(0, ["hub: http://127.0.0.1:7380"])
    assert opened == ["http://127.0.0.1:7380/?t=CONTROL-1_a"] and "CONTROL" not in "".join(log)


def test_release_is_pinned():
    assert re.fullmatch(r"[0-9a-f]{64}", sim.X86SIM_SHA256)
    assert sim.X86SIM_TAG[1:] in sim.X86SIM_FILE


def test_the_shared_sdk_is_left_alone():
    """x86sim dev setup / repair would work on omarchy-apple-dev's SDK bundle in ~/.swiftpm."""
    assert not re.search(r"x86sim dev\b", sim.SIM_SETUP_SCRIPT + sim.run_script("/p"))


class Window(sim.SimulatorMixin):
    def __init__(self, kind="swift", status=None):
        self.p, self.status = {"name": "App", "path": "/p", "kind": kind}, status or {}
        self.cfg, self.jobs = {"distro": "archlinux"}, []

    def _project_prep(self):
        return self.p

    def run_job(self, title, script, **kw):
        self.jobs.append(title)


@pytest.fixture
def dialogs(monkeypatch):
    seen = []
    for name in ("showinfo", "showerror", "askyesno"):
        monkeypatch.setattr(sim.messagebox, name, lambda title, text, _n=name, **kw: seen.append((_n, text)) or True)
    return seen


@pytest.mark.parametrize("kind, status, started", [
    ("swift", READY, True), ("swift", {}, False), ("flutter", READY, False)])
def test_run_needs_a_swift_project_and_the_setup(dialogs, kind, status, started):
    w = Window(kind, status)
    sim.SimulatorMixin.run_on_simulator.__wrapped__(w)
    assert bool(w.jobs) is started and bool(dialogs) is not started


@pytest.mark.parametrize("disk, status, started", [
    (("C:", 34), {}, False), (("C:", 80), {}, True), (None, {}, True),
    (("C:", 34), {"sim_ios": "1"}, True)])  # iOS is already unpacked: no big download left
def test_setup_checks_the_drive_that_holds_wsl(dialogs, monkeypatch, disk, status, started):
    monkeypatch.setattr(sim, "distro_disk", lambda distro: disk)
    w = Window(status=status)
    sim.SimulatorMixin.simulator_setup.__wrapped__(w)
    assert bool(w.jobs) is started
    if started:
        assert "outside Apple's terms" in dialogs[0][1]


# ---- the bash, with fake programs that write their calls to $CALLS
FAKE_X86SIM = r'''#!/bin/bash
echo "x86sim $*" >> "$CALLS"
case "$*" in
  "device list --json") echo '{"phones": [{"name": "other", "state": "running", "home": true}, {"name": "omarchy-gui", "state": "'"$STATE"'", "home": false}]}' ;;
  "serve --bg") echo "local http://127.0.0.1:7381/?t=SECRET" ;;
  "serve status") echo "x86sim serve: pid 5, listening on 127.0.0.1:7381"; echo "local http://127.0.0.1:7381/?t=SECRET" ;;
esac
'''
FAKE_SHIP = r'''#!/bin/bash
echo "ship.sh $*" >> "$CALLS"
[ -z "$(ls -d xtool/*.app 2>/dev/null)" ] || exit 9
mkdir -p xtool/App.app && echo simulator > xtool/App.app/kind
[ "$SHIP_FAILS" = 1 ] && exit 1
"$PY" -c 'import plistlib; plistlib.dump({"CFBundleIdentifier": "com.a.b"}, open("xtool/App.app/Info.plist", "wb"))'
'''


@pytest.fixture
def world(tmp_path):
    (tmp_path / "bin").mkdir()
    (tmp_path / "repo").mkdir()
    project = tmp_path / "my app"
    (project / "xtool" / "App.app").mkdir(parents=True)
    (project / "xtool" / "App.app" / "kind").write_text("device\n")
    for path, text in ((tmp_path / "bin" / "x86sim", FAKE_X86SIM), (tmp_path / "repo" / "ship.sh", FAKE_SHIP)):
        path.write_text(text, newline="\n")
        path.chmod(0o755)

    def run(script, **env):
        (tmp_path / "calls").write_text("")
        r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30, env={
            **os.environ, "HOME": str(tmp_path), "PATH": f"{tmp_path}/bin:{os.environ['PATH']}", "PY": sys.executable,
            "REPO": str(tmp_path / "repo"), "CALLS": str(tmp_path / "calls"), "STATE": "off", **env})
        return r, (tmp_path / "calls").read_text().splitlines()
    run.project, run.tmp = project, tmp_path
    return run


@needs_bash
def test_run_builds_boots_installs_and_launches(world):
    r, calls = world(sim.run_script(str(world.project)))
    assert r.returncode == 0, r.stdout + r.stderr
    app = world.project / "xtool" / "simulator" / "App.app"
    assert calls[0] == "ship.sh --simulator"
    assert "x86sim start omarchy-gui --wait 120" in calls
    assert calls[-2:] == [f"x86sim install omarchy-gui {app}", "x86sim launch omarchy-gui com.a.b"]
    assert sim.hub_url(r.stdout.splitlines()) == "http://127.0.0.1:7381"
    assert "SECRET" not in r.stdout + r.stderr  # the hub's control token must not reach the task log
    assert (app / "kind").read_text() == "simulator\n"
    assert (world.project / "xtool" / "App.app" / "kind").read_text() == "device\n"


@needs_bash
def test_a_running_device_is_not_started_again(world):
    r, calls = world(sim.run_script(str(world.project)), STATE="running")
    assert r.returncode == 0 and not [c for c in calls if c.startswith("x86sim start")]


@needs_bash
def test_a_failed_build_brings_the_iphone_build_back(world):
    r, calls = world(sim.run_script(str(world.project)), SHIP_FAILS="1")
    assert r.returncode == 1 and calls == ["ship.sh --simulator"]
    assert (world.project / "xtool" / "App.app" / "kind").read_text() == "device\n"
    assert not (world.project / "xtool" / ".device-build").exists()


@needs_bash
def test_status_script_reads_only_our_device(world):
    (world.tmp / ".local/share/x86sim/runtimes" / f"ios-27.2-{sim.SIM_RUNTIME}-arm64" / "RuntimeRoot").mkdir(parents=True)
    r, _ = world(sim.SIM_STATUS_SCRIPT)
    assert r.stdout.split() == ["sim=1", "sim_ios=1", "sim_state=off", "sim_home="], r.stderr


@needs_bash
def test_setup_uses_an_x86sim_that_is_already_there(world):
    ldconfig = world.tmp / "bin" / "ldconfig"
    ldconfig.write_text("#!/bin/sh\necho libXrandr.so.2\n", newline="\n")
    ldconfig.chmod(0o755)
    r, calls = world(sim.SIM_SETUP_SCRIPT)
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"x86sim runtime fetch {sim.SIM_RUNTIME}" in calls and "x86sim aot update" in calls
    assert not (world.tmp / ".local/share/omarchy-gui").exists()


@needs_bash
def test_setup_installs_the_missing_library(world):
    for name, text in (("ldconfig", "true"), ("pacman", "true"), ("sudo", 'echo "sudo $*" >> "$CALLS"')):
        f = world.tmp / "bin" / name
        f.write_text(f"#!/bin/sh\n{text}\n", newline="\n")
        f.chmod(0o755)
    r, calls = world(sim.SIM_SETUP_SCRIPT)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "sudo -n pacman -S --needed --noconfirm libxrandr" in calls
