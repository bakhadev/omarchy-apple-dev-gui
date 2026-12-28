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
    scripts = sim.SIM_SETUP_SCRIPT + sim.run_script("/p") + sim.run_script("/p", {})
    assert set(re.findall(r"x86sim dev\b *(\w+ \w+)", scripts)) == {"flutter build"}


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
    ("swift", READY, True), ("swift", {}, False), ("flutter", READY, True), ("flutter", {}, False)])
def test_run_needs_the_setup(dialogs, kind, status, started):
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
  "dev flutter build"*) swift build -Xswiftc -D -Xswiftc COCOAPODS -Xswiftc -DCOCOAPODS -Xswiftc -D -Xswiftc "A B" --product Runner
    [ "$SHIP_FAILS" = 1 ] && exit 1
    echo "flavor=$FLAVOR weak=${WEAK_FRAMEWORKS-unset} clang=$(command -v clang)" >> "$CALLS"; mkdir -p build/ios-linux-sim/Runner.app
    "$PY" -c 'import plistlib; plistlib.dump({"CFBundleIdentifier": "com.f.l"}, open("build/ios-linux-sim/Runner.app/Info.plist", "wb"))' ;;
  "device list --json") echo '{"phones": [{"name": "other", "state": "running", "home": true}, {"name": "omarchy-gui", "state": "'"$STATE"'", "home": '"${HOME_SEEN:-false}"'}]}' ;;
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
            "REPO": str(tmp_path / "repo"), "CALLS": str(tmp_path / "calls"), "STATE": "off",
            "DXG": "/no/gpu", "NVENC": "/no/nvidia", **env})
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
@pytest.mark.parametrize("system_has_it, shipped, path", [
    (False, True, "omarchy-gui/vulkan"), (True, True, ""), (False, False, "")])
def test_the_simulator_gets_a_vulkan_loader(world, system_has_it, shipped, path):
    ldconfig = world.tmp / "bin" / "ldconfig"
    ldconfig.write_text(f"#!/bin/sh\necho {'libvulkan.so.1' if system_has_it else 'libc.so.6'}\n", newline="\n")
    ldconfig.chmod(0o755)
    if shipped:
        lib = world.tmp / ".local/share/x86sim/app/0.22.1/linux/mtlvk/target/lavapipe/libvulkan.so.1"
        lib.parent.mkdir(parents=True)
        lib.write_text("")
    r, _ = world(sim.SIM_BOOT + 'sim_vulkan; echo "path=$LD_LIBRARY_PATH"; ls "${LD_LIBRARY_PATH:-/nowhere}"', LD_LIBRARY_PATH="")
    got = r.stdout.splitlines()
    assert next(x for x in got if x.startswith("path=")).endswith(path) and (("libvulkan.so.1" in got) is bool(path))
    assert ("warning" in r.stdout) is not (system_has_it or shipped)


@needs_bash
@pytest.mark.parametrize("have", [(), ("mesa",), ("mesa", "ffmpeg")])
def test_the_gpu_folders_are_used_only_when_there(world, have):
    base, wsl = world.tmp / ".local/share/omarchy-gui", world.tmp / "wsl"
    wsl.mkdir()
    if "mesa" in have:
        icd = base / "mesa/install/share/vulkan/icd.d/dzn_icd.x86_64.json"
        icd.parent.mkdir(parents=True)
        icd.write_text("{}")
    if "ffmpeg" in have:
        (base / "ffmpeg" / "lib").mkdir(parents=True)
    r, _ = world(sim.SIM_BOOT + 'sim_gpu; echo "$VK_ADD_DRIVER_FILES|$LD_LIBRARY_PATH"', WSL_LIB=str(wsl), LD_LIBRARY_PATH="/own",
                 VK_ADD_DRIVER_FILES="")
    driver, path = r.stdout.strip().split("|")
    assert bool(driver) is ("mesa" in have) and ("ffmpeg/lib" in path) is ("ffmpeg" in have) and path.endswith("/own")


@needs_bash
def test_a_running_device_is_not_started_again(world):
    r, calls = world(sim.run_script(str(world.project)), STATE="running")
    assert r.returncode == 0 and not [c for c in calls if c.startswith("x86sim start")]
    assert "x86sim --phone omarchy-gui wait home 900" in calls  # still booting


@needs_bash
def test_a_booted_phone_with_an_app_open_is_not_waited_for(world):
    r, calls = world(sim.run_script(str(world.project)), STATE="running", HOME_SEEN="true")
    assert r.returncode == 0 and calls[-1] == "x86sim launch omarchy-gui com.a.b"
    assert not [c for c in calls if "wait home" in c or c.startswith("x86sim start")]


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


@pytest.fixture
def flutter(world):
    """`world` with a stand-in Swift toolchain (bin/swift links to it, as in WSL) and a Flutter that does nothing"""
    toolchain, sdk = world.tmp / "toolchain", world.tmp / "flutter"
    toolchain.mkdir()
    (sdk / "bin").mkdir(parents=True)
    (sdk / ".git" / "info").mkdir(parents=True)
    for f, text in ((toolchain / "swift-driver", '[ "${0##*/}" = swift ] || exit 1; printf "[%s]" swift "$@" >> "$CALLS"; echo >> "$CALLS"'), (toolchain / "clang", ":"),
                    (sdk / "bin" / "flutter", ":")):
        f.write_text(f"#!/bin/bash\n{text}\n", newline="\n")
        f.chmod(0o755)
    (toolchain / "swift").symlink_to("swift-driver")
    (world.tmp / "bin" / "swift").symlink_to(toolchain / "swift")
    (world.project / "pubspec.yaml").write_text("name: app\n")
    return world


@needs_bash
def test_flutter_builds_without_the_cocoapods_define(flutter):
    script = sim.run_script(str(flutter.project), {"flavor": "dev", "defines_dev": "A=1 URL=http://x/?a&b", "defines_store": "S=1"})
    for _ in range(2):  # the second run replaces the links of the first
        r, calls = flutter(script)
        assert r.returncode == 0, r.stdout + r.stderr
        assert calls[0] == "x86sim dev flutter build --simulator . A=1 URL=http://x/?a&b"
        assert calls[1] == "[swift][build][-Xswiftc][-D][-Xswiftc][A B][--product][Runner]"
        assert calls[2] == f"flavor=dev weak= clang={flutter.tmp}/.local/share/omarchy-gui/sim-swift/clang"
        app = flutter.project / "build" / "ios-linux-sim" / "Runner.app"
        assert calls[-2:] == [f"x86sim install omarchy-gui {app}", "x86sim launch omarchy-gui com.f.l"]
    assert "ship.sh --simulator" not in calls


@needs_bash
def test_a_failed_flutter_build_installs_nothing(flutter):
    r, calls = flutter(sim.run_script(str(flutter.project), {}), SHIP_FAILS="1")
    assert r.returncode == 1 and not [c for c in calls if "install" in c or "start" in c]


@needs_bash
@pytest.mark.parametrize("dxg, nvidia, builds, said, restart", [
    (False, True, True, ["No GPU in this WSL"], False),
    (True, False, True, ["GPU driver: ready"], True),
    (True, True, True, ["GPU driver: ready", "Video on NVIDIA: ready"], True),
    (True, True, False, ["note: no GPU driver", "note: no FFmpeg"], False)])
def test_setup_never_fails_on_the_gpu_part(world, dxg, nvidia, builds, said, restart):
    for name, there in (("dxg", dxg), ("nvenc", nvidia)):
        if there:
            (world.tmp / name).write_text("")
    stubs = "".join(f"{f}() {{ {'true' if builds else 'false'}; }}\n" for f in ("gpu_driver", "gpu_video"))
    script = sim.SIM_SETUP_SCRIPT.replace("sim_gpu_setup() {", stubs + "sim_gpu_setup() {")
    (world.tmp / "bin" / "ldconfig").write_text("#!/bin/sh\necho libXrandr.so.2\n", newline="\n")
    (world.tmp / "bin" / "ldconfig").chmod(0o755)
    r, calls = world(script, DXG=str(world.tmp / "dxg"), NVENC=str(world.tmp / "nvenc"))
    assert r.returncode == 0 and all(x in r.stdout for x in said), r.stdout + r.stderr
    assert ("x86sim stop omarchy-gui" in calls) is restart


@needs_bash
def test_the_gpu_part_keeps_what_is_there(world):
    for folder, version in (("mesa", sim.MESA_COMMIT), ("ffmpeg", sim.FFMPEG_TAG)):
        (world.tmp / ".local/share/omarchy-gui" / folder).mkdir(parents=True)
        (world.tmp / ".local/share/omarchy-gui" / folder / ".version").write_text(version + "\n")
    r, _ = world(sim.SIM_GPU_SETUP + 'sim_gpu_setup; echo "new=$gpu_new"', DXG="/", NVENC="/")
    assert r.stdout.split("\n")[:3] == ["GPU driver: already here", "Video on NVIDIA: already here", "new="]


@needs_bash
@pytest.mark.parametrize("builds", [True, False])
def test_a_failed_driver_build_keeps_the_old_driver(world, builds):
    base = world.tmp / ".local/share/omarchy-gui"
    (base / "mesa").mkdir(parents=True)
    (base / "mesa" / ".version").write_text("old\n")
    icd = "install/share/vulkan/icd.d/dzn_icd.x86_64.json"
    ninja = (f'case "$*" in *src/build*) [ {int(builds)} = 1 ] || exit 1; d="$DESTDIR$HOME/.local/share/omarchy-gui/mesa/{icd}"; '
             'mkdir -p "${d%/*}"; echo {} > "$d" ;; *) mkdir -p dep/lib ;; esac')
    tool = 'printf "#!/bin/bash\\n%s\\n" "$2" > "venv/bin/$1"; chmod +x "venv/bin/$1"'
    fakes = {"python3": f"mkdir -p venv/bin; t() {{ {tool}; }}; t pip :; t meson :; t ninja '{ninja}'", "git": ":"}
    fakes.update({t: ":" for t in ("gcc", "g++", "flex", "bison", "pkg-config")})
    for name, text in fakes.items():
        (world.tmp / "bin" / name).write_text(f"#!/bin/bash\n{text}\n", newline="\n")
        (world.tmp / "bin" / name).chmod(0o755)
    r, _ = world(sim.SIM_GPU_SETUP + 'gpu_driver; echo "rc=$?"')
    assert f"rc={int(not builds)}" in r.stdout, r.stdout + r.stderr
    assert (base / "mesa" / ".version").read_text().strip() == (sim.MESA_COMMIT if builds else "old")
    assert (base / "mesa" / icd).exists() is builds and not (base / "mesa-build").exists()
