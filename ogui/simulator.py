"""Run on Simulator: Apple's iOS Simulator in WSL through x86Sim (https://github.com/x86sim/x86sim), optional.

x86Sim is a separate program. The app downloads its release into WSL, has it fetch iOS from Apple, creates one device
and drives it with the `x86sim` command; the device's screen is x86Sim's own page, opened in the Windows browser.
Swift projects are built by omarchy-apple-dev (ship.sh --simulator), Flutter ones, which it cannot build for the
simulator, by `x86sim dev flutter build --simulator`. `x86sim dev setup` / `repair` are never run: they work on
the same iOS SDK bundle in ~/.swiftpm that omarchy-apple-dev registers."""
import re
import shlex
import shutil
import threading
import webbrowser
from tkinter import messagebox

from ogui.config import APP_TITLE
from ogui.jobs import heavy
from ogui.scripts import FLUTTER_WRAP, XIB_SKIP

# The release that is installed, pinned with its SHA-256 (from the release's SHA256SUMS).
X86SIM_TAG = "v0.22.1"
X86SIM_FILE = "x86sim-0.22.1-x86_64.AppImage"
X86SIM_SHA256 = "6e6eb92a85d4b0f0df638af11d499088ea8101f70bdb8681701efa59c372f85a"
X86SIM_URL = "https://github.com/x86sim/x86sim"
# Optional, for smoothness. Mesa: the x86sim branch of its fork, the only Vulkan driver for a GPU in WSL. FFmpeg: a
# month's last build, which BtbN keeps for two years (the daily ones go after two weeks); LGPL is enough for NVENC.
MESA_COMMIT = "5f1007d2965533ae0c10c0521ef99a8c67848e0a"
LIBDRM_TAG = "libdrm-2.4.134"
FFMPEG_TAG = "autobuild-2026-11-30-12-45"
FFMPEG_FILE = "ffmpeg-n8.1.3-1018-g945159fc5b-linux64-lgpl-shared-8.1.tar.xz"
FFMPEG_SHA256 = "179ac9ed630bb93420b17fd21a4c790cf32e10e6a171ea40decff096d103f727"
SIM_RUNTIME = "24B8117"  # iOS 27.2, x86Sim's default
SIM_MODEL = "iPhone 17 Pro"
SIM_DEVICE = "omarchy-gui"
SIM_NEED_GB = 45  # free while iOS downloads and unpacks (x86Sim's requirements)

# Appended to the status script. Lines: sim (installed), sim_ios (the runtime is unpacked), sim_state (the device:
# off, starting, running, stopping, unresponsive; empty: no device), sim_home (1: at its home screen).
SIM_STATUS_SCRIPT = r'''
if command -v x86sim >/dev/null; then
  echo sim=1
  for d in "${X86SIM_DATA:-$HOME/.local/share/x86sim}"/runtimes/*-''' + SIM_RUNTIME + r'''-arm64/RuntimeRoot; do
    [ -d "$d" ] && echo sim_ios=1
  done
  timeout 20 x86sim device list --json 2>/dev/null | python3 -c '
import json, sys
try:
    phones = json.load(sys.stdin)["phones"]
except Exception:
    phones = []
for p in phones:
    if p.get("name") == "''' + SIM_DEVICE + r'''":
        print("sim_state=" + str(p.get("state", "")))
        print("sim_home=" + ("1" if p.get("home") else ""))
'
fi
'''

# bash: boots the device if it is off and waits for its home screen, then prints the hub's address as “hub: URL”.
# `x86sim serve` prints links that carry control tokens: its output stays out of the task log.
# Metal in the simulator needs the Vulkan loader; without it x86Sim boots with no Metal at all and says so only in its own
# log: Swift apps still draw, Flutter apps stay black. Where the system has none, x86Sim gets the copy it ships, through
# a folder that holds nothing else. The hub starts with it too: its page can start the device.
# sim_gpu: two optional folders make it smoother, used when they are there: mesa/ (x86Sim's build of Mesa's Dozen, the
# only GPU driver for Vulkan in WSL; without it the CPU draws) and ffmpeg/ (its libraries let the hub encode on NVIDIA).
SIM_BOOT = r'''sim_gpu() {
  o=$HOME/.local/share/omarchy-gui; wsl=/usr/lib/wsl/lib; icd=$o/mesa/install/share/vulkan/icd.d/dzn_icd.x86_64.json
  [ -d "${WSL_LIB:=$wsl}" ] || return 0
  if [ -f "$icd" ]; then
    export VK_ADD_DRIVER_FILES=$icd dzn_enable_8bit_loads_stores=true
    LD_LIBRARY_PATH="$WSL_LIB:$o/mesa/dep/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
  fi
  [ -d "$o/ffmpeg/lib" ] && LD_LIBRARY_PATH="$o/ffmpeg/lib:$WSL_LIB${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
  export LD_LIBRARY_PATH
}
sim_vulkan() {
  ldconfig -p | grep -q 'libvulkan\.so\.1' && return 0
  vk=$(ls -t "$HOME"/.local/share/x86sim/app/*/linux/mtlvk/target/lavapipe/libvulkan.so.1 2>/dev/null | head -1)
  [ -n "$vk" ] || { echo "warning: no Vulkan loader (libvulkan.so.1) in WSL: Flutter apps will show a black screen"; return 0; }
  mkdir -p "$HOME/.local/share/omarchy-gui/vulkan" && ln -sfn "$vk" "$HOME/.local/share/omarchy-gui/vulkan/libvulkan.so.1"
  export LD_LIBRARY_PATH="$HOME/.local/share/omarchy-gui/vulkan${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
}
sim_boot() {
  sim_vulkan
  sim_gpu
  st=$(x86sim device list --json | python3 -c 'import json,sys; print(next((p["state"] + (" booted" if p.get("home") else "") for p in json.load(sys.stdin)["phones"] if p["name"] == sys.argv[1]), ""))' "$SIM_DEV")
  case "$st" in
    "") echo "FAIL: no simulator device $SIM_DEV: Maintenance → Set up Simulator"; return 1 ;;
    off*) x86sim start "$SIM_DEV" --wait 120 || return 1 ;;
    *) echo "Simulator: $st"
       pgrep -x mtlvk >/dev/null || echo "warning: the simulator runs without Metal, Flutter apps stay black: stop it on its page and run again" ;;
  esac
  x86sim serve --bg >/dev/null || { echo "FAIL: x86Sim's hub did not start"; return 1; }
  hub=$(x86sim serve status | sed -n 's/.*listening on \([^ ]*\).*/\1/p' | head -1)
  echo "hub: http://${hub:-127.0.0.1:7380}"
  # `wait home` looks for the home screen in the picture: with an app open on a phone that is up it would never end
  [ "$st" = "running booted" ] || x86sim --phone "$SIM_DEV" wait home 900 || { echo "FAIL: the simulator did not reach its home screen in 15 minutes"; return 1; }
}
'''

# Each part ends in a note, never in a failed setup: without them the CPU draws and encodes. Built and unpacked aside,
# so a folder that sim_gpu finds is complete; `.version` tells a later release of this app to replace it.
SIM_GPU_SETUP = (f"MESA={MESA_COMMIT} DRM={LIBDRM_TAG} FF_TAG={FFMPEG_TAG} FF_FILE={FFMPEG_FILE} FF_SHA={FFMPEG_SHA256}\n" + r'''
gpu_new=
gpu_driver() (
  o=$HOME/.local/share/omarchy-gui; b=$o/mesa-build
  for t in gcc g++ git flex bison pkg-config python3; do
    command -v "$t" >/dev/null || { echo "$t is not installed"; exit 1; }
  done
  rm -rf "$b" && mkdir -p "$b" && cd "$b" || exit 1
  trap 'rm -rf "$b"' EXIT
  {
    python3 -m venv venv && venv/bin/pip -q install meson ninja mako pyyaml packaging &&
    git clone -q --depth 1 -b "$DRM" https://gitlab.freedesktop.org/mesa/libdrm.git drm &&
    git init -q src && git -C src fetch -q --depth 1 https://github.com/x86sim/mesa.git "$MESA" && git -C src checkout -q FETCH_HEAD
  } >log 2>&1 || { tail -5 log; exit 1; }
  export PATH="$b/venv/bin:$PATH" PKG_CONFIG_PATH="$b/dep/lib/pkgconfig" LD_LIBRARY_PATH="$b/dep/lib"
  new=$b/stage$o/mesa   # the driver's manifest names its final folder; the files get there only when all is built
  jobs=$(( ($(nproc) + 1) / 2 ))
  {
    meson setup drm/build drm --prefix="$b/dep" --libdir=lib --buildtype=release --auto-features=disabled -Dtests=false &&
    ninja -C drm/build install &&
    meson setup src/build src --prefix="$o/mesa/install" --libdir=lib --buildtype=release -Dvulkan-drivers=microsoft-experimental \
      -Dgallium-drivers= -Dplatforms= -Dopengl=false -Dgles1=disabled -Dgles2=disabled -Dglx=disabled -Degl=disabled \
      -Dgbm=disabled -Dllvm=disabled -Dmicrosoft-clc=disabled -Dvalgrind=disabled -Dlibunwind=disabled \
      -Dvulkan-layers= -Dtools= -Dbuild-tests=false &&
    DESTDIR="$b/stage" nice -n 10 ninja -C src/build -j "$jobs" install &&
    [ -f "$new/install/share/vulkan/icd.d/dzn_icd.x86_64.json" ] && cp -a dep "$new/dep"
  } >log 2>&1 || { tail -15 log; exit 1; }
  rm -rf "$new/install/include" && echo "$MESA" > "$new/.version" && rm -rf "$o/mesa" && mv "$new" "$o/mesa"
)
gpu_video() (
  o=$HOME/.local/share/omarchy-gui; b=$o/ffmpeg-new
  rm -rf "$b" && mkdir -p "$b" && cd "$b" || exit 1
  trap 'rm -rf "$b"' EXIT
  for try in 1 2 3 4 5 6; do
    curl -fL -sS --speed-limit 1000 --speed-time 30 -C - -o ff.tar.xz \
      "https://github.com/BtbN/FFmpeg-Builds/releases/download/$FF_TAG/$FF_FILE" && break
    [ "$try" = 6 ] && exit 1
    sleep 3
  done
  echo "$FF_SHA  ff.tar.xz" | sha256sum -c --status || { echo "$FF_FILE: wrong SHA-256, deleted"; exit 1; }
  mkdir out && tar xf ff.tar.xz -C out --strip-components=1 --no-same-owner --wildcards '*/lib/*.so*' '*/LICENSE.txt' || exit 1
  echo "$FF_TAG" > out/.version && rm -rf "$o/ffmpeg" && mv out "$o/ffmpeg"
)
sim_gpu_setup() {
  o=$HOME/.local/share/omarchy-gui
  if [ ! -e "${DXG:=/dev/dxg}" ]; then echo "No GPU in this WSL: the simulator draws on the CPU"; return 0; fi
  if [ "$(cat "$o/mesa/.version" 2>/dev/null)" = "$MESA" ]; then echo "GPU driver: already here"
  elif echo "GPU driver: building Mesa's Dozen, a few minutes" && gpu_driver; then echo "GPU driver: ready"; gpu_new=1
  else echo "note: no GPU driver (see above); the simulator works, less smoothly"; fi
  [ -e "${NVENC:=/usr/lib/wsl/lib/libnvidia-encode.so.1}" ] || return 0
  if [ "$(cat "$o/ffmpeg/.version" 2>/dev/null)" = "$FF_TAG" ]; then echo "Video on NVIDIA: already here"
  elif gpu_video; then echo "Video on NVIDIA: ready"; gpu_new=1
  else echo "note: no FFmpeg (see above); the CPU encodes the picture for the browser"; fi
  return 0
}
''')

SIM_SETUP_SCRIPT = (f"SIM_DEV={SIM_DEVICE} TAG={X86SIM_TAG} FILE={X86SIM_FILE} SHA={X86SIM_SHA256}\n"
                    f"RUNTIME={SIM_RUNTIME} MODEL={shlex.quote(SIM_MODEL)}\n" + SIM_BOOT + SIM_GPU_SETUP + r'''
echo "== x86Sim =="
have=$(command -v x86sim)
if [ -n "$have" ] && ! grep -q '^# omarchy-gui' "$have"; then
  echo "Using the x86Sim that is already installed: $have"
else
  dir="$HOME/.local/share/omarchy-gui/x86sim/$TAG"
  if [ ! -x "$dir/app/AppRun" ]; then
    mkdir -p "$dir" && cd "$dir" || exit 1
    if ! echo "$SHA  $FILE" | sha256sum -c --status 2>/dev/null; then
      for try in 1 2 3 4 5 6; do  # a connection that stalls for 30 s is dropped, the next one resumes the file
        curl -fL -sS --speed-limit 1000 --speed-time 30 -C - -o "$FILE.part" \
          "https://github.com/x86sim/x86sim/releases/download/$TAG/$FILE" && break
        [ "$try" = 6 ] && exit 1
        echo "Download interrupted, resuming"; sleep 3
      done
      echo "$SHA  $FILE.part" | sha256sum -c --status || { rm -f "$FILE.part"; echo "FAIL: $FILE: wrong SHA-256, deleted"; exit 1; }
      mv "$FILE.part" "$FILE"
    fi
    # unpacked once: WSL's Arch has no FUSE to mount an AppImage with
    chmod +x "$FILE" && rm -rf squashfs-root app && "./$FILE" --appimage-extract >/dev/null && mv squashfs-root app || exit 1
    rm -f "$FILE"
  fi
  mkdir -p "$HOME/.local/bin"
  printf '#!/bin/sh\n# omarchy-gui: x86Sim %s (https://github.com/x86sim/x86sim)\nexec "%s/app/AppRun" x86sim "$@"\n' "$TAG" "$dir" > "$HOME/.local/bin/x86sim"
  chmod +x "$HOME/.local/bin/x86sim"
  hash -r
fi
cd "$HOME"
# the one library x86Sim takes from the system that a WSL Arch does not have (for its iokitd)
libs=$(ldconfig -p 2>/dev/null)
if ! grep -q 'libXrandr\.so\.2' <<<"$libs"; then
  command -v pacman >/dev/null || { echo "FAIL: install libXrandr.so.2 with your package manager, then try again"; exit 1; }
  sudo -n pacman -S --needed --noconfirm libxrandr || {
    echo "FAIL: could not install libxrandr. A 404 above means pacman's package list is old: update the distro (sudo pacman -Syu) when it suits you, then try again"; exit 1; }
fi
x86sim check --no-aot || echo "(x86Sim's check has remarks, see above; going on)"
echo "== iOS Simulator from Apple =="
ios=$(ls -d "${X86SIM_DATA:-$HOME/.local/share/x86sim}"/runtimes/*-"$RUNTIME"-arm64/RuntimeRoot 2>/dev/null | head -1)
if [ -n "$ios" ]; then echo "Already here: $ios"; else x86sim runtime fetch "$RUNTIME" || exit 1; fi
echo "== Translate iOS for this PC =="
x86sim aot update || exit 1
echo "== Device =="
if ! x86sim device path "$SIM_DEV" >/dev/null 2>&1; then
  x86sim device create --model "$MODEL" "$SIM_DEV" && x86sim fidelity "$SIM_DEV" fast || exit 1
fi
echo "== Graphics card (optional) =="
sim_gpu_setup
if [ -n "$gpu_new" ]; then  # a phone and a hub that are up keep the drivers they started with
  x86sim serve stop >/dev/null 2>&1; x86sim stop "$SIM_DEV" >/dev/null 2>&1
fi
echo "== Start =="
sim_boot
''')

# In the project folder. ship.sh takes the first xtool/*.app, and Crash reports, App log and “last built” read the
# same place: the iPhone build there is put aside and brought back, the simulator's goes to xtool/simulator/.
SIM_BUILD_SWIFT = r'''keep=xtool/.device-build
restore() {
  for a in "$keep"/*.app; do
    [ -d "$a" ] || continue
    rm -rf "xtool/$(basename "$a")"; mv "$a" xtool/
  done
  rmdir "$keep" 2>/dev/null
  return 0
}
restore   # left by a run that was killed
mkdir -p "$keep" || exit 1
trap restore EXIT
trap 'exit 143' TERM INT
for a in xtool/*.app; do [ -d "$a" ] && mv "$a" "$keep/"; done
"$REPO/ship.sh" --simulator || exit 1
app=$(ls -d xtool/*.app 2>/dev/null | head -1)
[ -n "$app" ] || { echo "FAIL: no .app in xtool/ after the build"; exit 1; }
rm -rf xtool/simulator && mkdir -p xtool/simulator && mv "$app" xtool/simulator/ || exit 1
APP="$PWD/xtool/simulator/$(basename "$app")"
restore
'''

# x86Sim 0.22.1 hands the CocoaPods plugins' "-D COCOAPODS" to every Swift package of the app. Packages that serve both
# (Firebase, AppCheck) then import CocoaPods module names and fail: "unable to resolve module dependency:
# 'GoogleUtilities'". x86Sim runs the swift it finds on PATH, so it gets the toolchain through a folder of links whose
# `swift` drops that one define. The folder keeps its place: a new path would rebuild every plugin each time.
# WEAK_FRAMEWORKS= turns off the weak link of SwiftUICore: only iOS below 18 needs it, and it stops the build of an app
# whose Runner has classic bind opcodes.
SIM_BUILD_FLUTTER = r'''real=$(dirname "$(readlink -f "$(command -v swift)")")/swift   # not its target: swift-driver needs the name
[ -x "$real" ] || { echo "FAIL: swift is not installed in WSL"; exit 1; }
links=$HOME/.local/share/omarchy-gui/sim-swift
rm -rf "$links" && mkdir -p "$links" && ln -s "$(dirname "$real")"/* "$links/" && rm -f "$links/swift" || exit 1
cat > "$links/swift" <<'SH'
#!/bin/bash
args=("$@"); out=(); i=0
while [ $i -lt ${#args[@]} ]; do
  if [ "${args[i]}" = -Xswiftc ]; then
    if [[ "${args[i+1]}" =~ ^-DCOCOAPODS(=1)?$ ]]; then i=$((i+2)); continue; fi
    if [ "${args[i+1]}" = -D ] && [ "${args[i+2]}" = -Xswiftc ] && [[ "${args[i+3]}" =~ ^COCOAPODS(=1)?$ ]]; then
      i=$((i+4)); continue
    fi
  fi
  out+=("${args[i]}"); i=$((i+1))
done
exec "$OGUI_SWIFT" "${out[@]}"
SH
chmod +x "$links/swift" || exit 1
echo "== Build for the simulator (the first build of an app with many plugins takes long) =="
OGUI_SWIFT=$real WEAK_FRAMEWORKS= PATH="$links:$PATH" x86sim dev flutter build --simulator . "${DEFINES[@]}" || exit 1
APP="$PWD/build/ios-linux-sim/Runner.app"
[ -f "$APP/Info.plist" ] || { echo "FAIL: no Runner.app in build/ios-linux-sim/ after the build"; exit 1; }
'''

SIM_INSTALL = r'''BID=$("$PY" -c 'import plistlib,sys; print(plistlib.load(open(sys.argv[1],"rb"))["CFBundleIdentifier"])' "$APP/Info.plist") || exit 1
echo "== Start the simulator =="
sim_boot || exit 1
echo "== Install and launch =="
x86sim install "$SIM_DEV" "$APP" && x86sim launch "$SIM_DEV" "$BID"
'''


def run_script(path, flutter=None):
    """bash: build the project at `path` for the simulator, install and launch it. `flutter`: the project's flavor and
    dart-defines, None for a Swift project."""
    build = SIM_BUILD_SWIFT
    if flutter is not None:
        build = (FLUTTER_WRAP + XIB_SKIP + "omarchy_skip_xibs . || exit 1\n"
                 + (f"export FLAVOR={shlex.quote(flutter['flavor'])}\n" if flutter.get("flavor") else "")
                 + f"DEFINES=({' '.join(map(shlex.quote, flutter.get('defines_dev', '').split()))})\n" + SIM_BUILD_FLUTTER)
    return f"SIM_DEV={SIM_DEVICE}\n" + SIM_BOOT + f"cd {shlex.quote(path)} || exit 1\n" + build + SIM_INSTALL


def sim_status(st):
    """(ok, text) for the Simulator line. Optional, so never False; None: not usable yet."""
    if not st.get("sim"):
        return None, "not set up (optional)"
    if not st.get("sim_ios"):
        return None, "iOS is not downloaded: “Set up Simulator…”"
    state = st.get("sim_state", "")
    if not state:
        return None, "no device: “Set up Simulator…”"
    if state == "running":
        return (True, f"{SIM_MODEL} · running") if st.get("sim_home") else (None, f"{SIM_MODEL} · starting")
    if state == "off":
        return True, f"{SIM_MODEL} · off (starts with Run)"
    return None, f"{SIM_MODEL} · {state}"


def hub_url(lines):
    """The address of x86Sim's hub in a task's output, or None. Only this PC's own: it is opened in the browser."""
    for line in lines:
        m = re.fullmatch(r"hub: (http://(?:127\.0\.0\.1|localhost):\d+)", line.strip())
        if m:
            return m[1]
    return None


def control_link(status):
    """The hub's local control link, with its token, from `x86sim serve status`, or None. x86Sim lets a browser in
    without a token only when it runs in the same Linux; a Windows browser needs the link. Never log it."""
    section = status.partition("control (watch and drive):")[2].partition("view only:")[0]
    m = re.search(r"http://(?:127\.0\.0\.1|localhost):\d+/\?t=[\w.~-]+", section)
    return m[0] if m else None


def distro_disk(distro):
    """(drive, free GB) of the Windows drive that holds the distro's virtual disk, or None. `df` inside WSL shows the
    virtual disk's size (1 TB), not what the drive still has."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Lxss") as lxss:
            for i in range(winreg.QueryInfoKey(lxss)[0]):
                with winreg.OpenKey(lxss, winreg.EnumKey(lxss, i)) as k:
                    try:
                        if winreg.QueryValueEx(k, "DistributionName")[0].lower() != distro.lower():
                            continue
                        base = winreg.QueryValueEx(k, "BasePath")[0]
                    except FileNotFoundError:
                        continue
                    base = base.removeprefix("\\\\?\\")
                    return base[:2], shutil.disk_usage(base).free / 1e9
    except (ImportError, OSError):
        pass
    return None


class SimulatorMixin:
    # ------------------------------------------------------------ iOS Simulator (x86Sim)
    @heavy
    def simulator_setup(self):
        disk = distro_disk(self.cfg["distro"])
        if not self.status.get("sim_ios") and disk and disk[1] < SIM_NEED_GB:
            messagebox.showerror(APP_TITLE, (
                f"Not enough disk space: x86Sim needs {SIM_NEED_GB} GB free while iOS downloads and unpacks, and "
                f"{disk[0]}, where WSL keeps {self.cfg['distro']}, has {disk[1]:.0f} GB.\n\nFree some space, or move the "
                f"distro to another drive:\nwsl --shutdown\nwsl --manage {self.cfg['distro']} --move D:\\WSL\\"
                f"{self.cfg['distro']}"))
            return
        space = f"{disk[0]} has {disk[1]:.0f} GB free" if disk else "the free space could not be checked"
        if not messagebox.askyesno(APP_TITLE, (
                f"Set up the iOS Simulator with x86Sim ({X86SIM_URL}), a separate open-source program?\n\n"
                f"1. Download x86Sim {X86SIM_TAG} (260 MB) into your WSL home folder, and install the "
                "libxrandr package if it is missing.\n"
                f"2. It downloads iOS 27.2 from Apple (about 8 GB) and prepares it; {SIM_NEED_GB} GB must be free "
                f"meanwhile ({space}). This can take an hour or more.\n"
                f"3. Create a simulated {SIM_MODEL}.\n"
                "4. For a smoother picture, build Mesa's GPU driver for WSL and, with an NVIDIA card, download FFmpeg "
                "(50 MB). Optional: the setup goes on without them.\n\n"
                "Apple's license allows its simulators only on Apple-branded computers: running them on this PC is "
                "outside Apple's terms, and the decision is yours.\n\nContinue?"), icon="warning", default="no"):
            return
        self.run_job("Set up Simulator", SIM_SETUP_SCRIPT, on_done=self._simulator_done, collect=True,
                     retries=3, watchdog=True)

    @heavy
    def run_on_simulator(self):
        p = self._project_prep()
        if not p:
            return
        if not self.status.get("sim_ios") or not self.status.get("sim_state"):
            messagebox.showinfo(APP_TITLE, "The simulator is not set up: Maintenance → “Set up Simulator…”. "
                                           "If you just did that, press “Refresh”.")
            return
        flutter = self.cfg.get("flutter_opts", {}).get(p["path"], {}) if p.get("kind") == "flutter" else None
        self.run_job(f"Run {p['name']} on Simulator", run_script(p["path"], flutter), on_done=self._simulator_done, collect=True)

    def _simulator_done(self, rc, lines):
        url = hub_url(lines)
        if rc == 0 and url:
            self.logln(f"Simulator screen (x86Sim) opens in the browser: {url}", "ok")

            def work():
                self.post("call", webbrowser.open, control_link(self.wsl_quiet("x86sim serve status", 30)[1]) or url)
            threading.Thread(target=work, daemon=True).start()
        self.refresh_status()
