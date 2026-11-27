# Omarchy Apple Dev GUI — an unofficial Windows GUI for omarchy-apple-dev running in WSL.
# https://github.com/bakhadev/omarchy-apple-dev-gui  (MIT License)
# This file is loaded at runtime by OmarchyAppleDevGUI.exe (launcher.py) when it sits next to the exe:
# edit it or `git pull` and restart the exe; no rebuild needed. The exe also carries a bundled copy.
# All build/sign/upload logic stays in the omarchy-apple-dev scripts inside WSL.
import ctypes
import json
import os
import plistlib
import queue
import re
import shlex
import shutil
import struct
import subprocess
import sys
import threading
import time
import webbrowser
import zlib
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from tkinter.scrolledtext import ScrolledText

APP_TITLE = "Omarchy Apple Dev GUI"
APP_VERSION = "0.1.3"  # semver; bump together with CHANGELOG.md and a git tag vX.Y.Z (see README.md)
REPO_URL = "https://github.com/bakhadev/omarchy-apple-dev-gui"
NOWIN = 0x08000000  # CREATE_NO_WINDOW
CFG_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / "OmarchyAppleDevGUI"
OLD_CFG_FILE = CFG_DIR.parent / "OmarchyAppleDev" / "config.json"  # pre-0.1 location, migrated once
CFG_FILE = CFG_DIR / "config.json"
GUI_DIR = Path(__file__).resolve().parent
DEFAULTS = {
    "distro": "archlinux", "user": "", "repo": "~/omarchy-apple-dev", "projects_root": "~",
    "asc_key_id": "", "asc_issuer_id": "", "asc_key_path": "", "last_project": "",
}
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07")
APPLE_VID = "05ac"
ICONSET_REL = "Resources/Assets.xcassets/AppIcon.appiconset"
FL_ICONSET = "ios/Runner/Assets.xcassets/AppIcon.appiconset"
FL_INFO = "ios/Runner/Info.plist"
FL_PBX = "ios/Runner.xcodeproj/project.pbxproj"
ASC_URL = "https://appstoreconnect.apple.com/apps"
BUNDLE_RE = r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+"


# ---------------------------------------------------------------- helpers

def load_cfg():
    cfg = dict(DEFAULTS)
    src = CFG_FILE if CFG_FILE.exists() else OLD_CFG_FILE
    try:
        cfg.update(json.loads(src.read_text(encoding="utf-8")))
        if src is OLD_CFG_FILE:
            save_cfg(cfg)
    except Exception:
        pass
    return cfg


def save_cfg(cfg):
    CFG_DIR.mkdir(parents=True, exist_ok=True)
    CFG_FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


def dec(b):
    """wsl.exe prints its own messages in UTF-16LE, Linux programs in UTF-8."""
    if not b:
        return ""
    if len(b) > 3 and b.count(b"\x00") > len(b) // 4:
        return b.decode("utf-16-le", errors="replace").replace("\x00", "")
    return b.decode("utf-8", errors="replace")


def run_quiet(argv, timeout=60):
    try:
        p = subprocess.run(argv, capture_output=True, timeout=timeout, creationflags=NOWIN,
                           stdin=subprocess.DEVNULL)
        return p.returncode, dec(p.stdout) + dec(p.stderr)
    except FileNotFoundError:
        return 127, f"{argv[0]}: not found"
    except subprocess.TimeoutExpired:
        return 124, "timed out"


def shpath(p):
    """Quote a Linux path for bash, keeping a leading ~ expandable."""
    if p in ("~", ""):
        return '"$HOME"'
    if p.startswith("~/"):
        return '"$HOME"/' + shlex.quote(p[2:])
    return shlex.quote(p)


def win_to_linux(p, distro):
    """\\\\wsl.localhost\\<distro>\\home\\x -> /home/x ; D:\\x -> /mnt/d/x ; Linux paths unchanged."""
    p = p.strip()
    if p.startswith("/") and not p.startswith("//"):
        return p
    q = p.replace("/", "\\")
    m = re.match(r"^\\\\wsl(?:\.localhost|\$)\\([^\\]+)(\\.*)?$", q, re.I)
    if m:
        if m.group(1).lower() != distro.lower():
            raise ValueError(f"the folder is in another WSL distro ({m.group(1)})")
        return (m.group(2) or "\\").replace("\\", "/")
    m = re.match(r"^([A-Za-z]):\\?(.*)$", q)
    if m:
        rest = m.group(2).replace("\\", "/").rstrip("/")
        return f"/mnt/{m.group(1).lower()}" + ("/" + rest if rest else "")
    raise ValueError(f"unrecognized path {p}")


class Tooltip:
    def __init__(self, widget, text):
        self.widget, self.text, self.tip = widget, text, None
        widget.bind("<Enter>", self.show, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<ButtonPress>", self.hide, add="+")

    def show(self, _=None):
        if self.tip:
            return
        x = self.widget.winfo_rootx() + 12
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        self.tip = tw = tk.Toplevel(self.widget)
        tw.wm_overrideredirect(True)
        tw.wm_geometry(f"+{x}+{y}")
        tk.Label(tw, text=self.text, justify="left", background="#ffffe0", relief="solid", borderwidth=1,
                 wraplength=420, padx=6, pady=4).pack()

    def hide(self, _=None):
        if self.tip:
            self.tip.destroy()
            self.tip = None


class FLASHWINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("hwnd", ctypes.c_void_p), ("dwFlags", ctypes.c_uint),
                ("uCount", ctypes.c_uint), ("dwTimeout", ctypes.c_uint)]


def windows_notify(root, title, message):
    """Flash the taskbar button until the window is focused, and show a Windows notification."""
    try:
        hwnd = int(root.wm_frame(), 16)
        fi = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd, 0x3 | 0xC, 0, 0)  # FLASHW_ALL | FLASHW_TIMERNOFG
        ctypes.windll.user32.FlashWindowEx(ctypes.byref(fi))
    except Exception:
        pass
    ps = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
          "$n=New-Object System.Windows.Forms.NotifyIcon;$n.Icon=[System.Drawing.SystemIcons]::Information;"
          "$n.Visible=$true;$n.ShowBalloonTip(10000,$env:OG_T,$env:OG_M,'Info');Start-Sleep 11;$n.Dispose()")
    try:
        subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                         env=dict(os.environ, OG_T=title, OG_M=message), creationflags=NOWIN,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


# ---------------------------------------------------------------- PNG (app icon)

def png_header(data):
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise ValueError("not a PNG file")
    return struct.unpack(">IIBBBBB", data[16:29])  # w, h, depth, ctype, comp, filt, interlace


def _chunk(kind, body):
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)


def png_flatten(data):
    """Drop the alpha channel (App Store rejects icons with alpha, ITMS-90717), compositing on white."""
    w, h, depth, ctype, _, _, interlace = png_header(data)
    if ctype not in (4, 6):
        return data, False
    if depth != 8 or interlace:
        raise ValueError("16-bit or interlaced PNG with transparency: save it without an alpha channel")
    pos, idat = 8, []
    while pos < len(data):
        n = struct.unpack(">I", data[pos:pos + 4])[0]
        kind = data[pos + 4:pos + 8]
        if kind == b"IDAT":
            idat.append(data[pos + 8:pos + 8 + n])
        pos += 12 + n
    raw = zlib.decompress(b"".join(idat))
    bpp = 4 if ctype == 6 else 2
    stride = w * bpp
    prev = bytearray(stride)
    out = bytearray()
    p = 0
    for _ in range(h):
        f = raw[p]
        line = bytearray(raw[p + 1:p + 1 + stride])
        p += 1 + stride
        if f == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 255
        elif f == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif f == 3:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 255
        elif f == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        prev = line
        ch = bpp - 1
        alpha = line[ch::bpp]
        cols = [bytearray(line[k::bpp]) for k in range(ch)]
        if alpha != b"\xff" * w:
            for x in range(w):
                al = alpha[x]
                if al != 255:
                    for col in cols:
                        col[x] = (col[x] * al + 255 * (255 - al)) // 255
        o = bytearray(w * ch)
        for k in range(ch):
            o[k::ch] = cols[k]
        out += b"\x00" + o
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2 if ctype == 6 else 0, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(bytes(out), 9))
            + _chunk(b"IEND", b"")), True


def iconset_best_png(iconset_dir):
    """Largest PNG an .appiconset lists (path), or None."""
    try:
        images = json.loads((iconset_dir / "Contents.json").read_text(encoding="utf-8")).get("images", [])
    except Exception:
        return None, 0

    def px(i):
        try:
            return float(str(i.get("size", "0x0")).split("x")[0]) * float(str(i.get("scale", "1x")).rstrip("x"))
        except ValueError:
            return 0
    files = [i for i in images if i.get("filename") and (iconset_dir / i["filename"]).exists()]
    if not files:
        return None, len(images)
    return iconset_dir / max(files, key=px)["filename"], len(images)


# ---------------------------------------------------------------- WSL / usbipd

PRELUDE = r'''set -o pipefail
export PATH="$HOME/flutter/bin:$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"
export USBMUXD_SOCKET_ADDRESS=/var/run/usbmuxd
export LANG=C.UTF-8 PYTHONUNBUFFERED=1 TERM=dumb
PY="$HOME/pymobile3-venv/bin/python"
PMD3="$HOME/pymobile3-venv/bin/pymobiledevice3"
'''

# install-toolchain.sh asks pacman for stock usbmuxd, which conflicts with the patched usbmuxd-wsl
# needed for USB/IP. sudo resolves through PATH, so this shim drops that one package name.
SUDO_SHIM = r'''shim="$HOME/.local/share/omarchy-gui/shims"
mkdir -p "$shim"
cat > "$shim/sudo" <<'SH'
#!/bin/bash
# omarchy-gui: install-toolchain.sh asks pacman for stock usbmuxd; keep usbmuxd-wsl (patched for USB/IP) instead.
if [ "${1:-}" = pacman ] && pacman -Q usbmuxd-wsl >/dev/null 2>&1; then
  args=(); for a in "$@"; do [ "$a" = usbmuxd ] || args+=("$a"); done; set -- "${args[@]}"
fi
exec /usr/bin/sudo "$@"
SH
chmod +x "$shim/sudo"
export PATH="$shim:$PATH"
'''

# Detached job runner (one directory per job under JOBS_DIR). The job outlives the window: the GUI only
# writes the files, starts `setsid -w bash run.sh` from a wsl.exe it does not wait for, and tails `log`.
# Files: title, script.sh, retries, [watchdog], pgid, log, rc (exit code, written last), seen (shown to user).
JOBS_DIR = ".local/share/omarchy-gui/jobs"  # under $HOME
JOB_RUNNER = r'''#!/bin/bash
d="$(cd "$(dirname "$0")" && pwd)"
exec >>"$d/log" 2>&1 </dev/null
echo $$ > "$d/pgid"
retries=$(cat "$d/retries" 2>/dev/null || echo 1)
export GIT_HTTP_LOW_SPEED_LIMIT=1000 GIT_HTTP_LOW_SPEED_TIME=120
if [ -f "$d/watchdog" ]; then
  # A download whose I/O has not moved for 3 minutes sits on a dead connection: kill it, the retry
  # loop (or curl --retry / gclient) resumes it. Only processes of this job (its process group).
  ( declare -A last
    while [ ! -f "$d/rc" ]; do
      for pid in $(pgrep -g $$ -x curl; pgrep -g $$ -x git-remote-https; pgrep -g $$ -x git-remote-http; pgrep -g $$ -f 'dart.* pub '); do
        io=$(awk '/^(rchar|wchar)/{s+=$2} END{print s}' /proc/$pid/io 2>/dev/null)
        [ -n "$io" ] || continue
        if [ "${last[$pid]}" = "$io" ]; then
          echo "[watchdog] download stalled, restarting it: $(tr '\0' ' ' </proc/$pid/cmdline | cut -c1-100)"
          kill "$pid"; unset "last[$pid]"
        else last[$pid]=$io; fi
      done
      sleep 180
    done ) &
fi
rc=1
for i in $(seq 1 "$retries"); do
  [ "$i" -gt 1 ] && echo "=== Attempt $i of $retries ==="
  bash "$d/script.sh"; rc=$?
  [ "$rc" = 0 ] && break
  [ "$i" -lt "$retries" ] && { echo "=== Failed (exit $rc), retrying in 30 s ==="; sleep 30; }
done
echo "$rc" > "$d/rc.tmp" && mv "$d/rc.tmp" "$d/rc"
'''

JOBS_SCAN = r'''
J="$HOME/''' + JOBS_DIR + r'''"
mkdir -p "$J"
ls -1dt "$J"/*/ 2>/dev/null | tail -n +41 | xargs -r rm -rf
for d in "$J"/*/; do
  [ -d "$d" ] && [ ! -f "$d/seen" ] || continue
  n=$(basename "$d"); t=$(head -1 "$d/title" 2>/dev/null)
  if [ -f "$d/rc" ]; then echo "J|$n|done|$(cat "$d/rc")|$t"
  else p=$(cat "$d/pgid" 2>/dev/null)
    if [ -n "$p" ] && kill -0 -- -"$p" 2>/dev/null; then echo "J|$n|running||$t"; else echo "J|$n|dead||$t"; fi
  fi
done
'''

BUILDS_PY = r'''
import sys, asc
bid = sys.argv[1]
apps = asc.call("GET", f"/v1/apps?filter[bundleId]={bid}")["data"]
if not apps:
    print("NOAPP"); sys.exit(0)
r = asc.call("GET", f"/v1/builds?filter[app]={apps[0]['id']}&sort=-uploadedDate&limit=20"
                    "&include=preReleaseVersion,buildBetaDetail")
inc = {(i["type"], i["id"]): i.get("attributes", {}) for i in r.get("included", [])}
for b in r["data"]:
    a, rel = b["attributes"], b.get("relationships", {})
    pv = (rel.get("preReleaseVersion") or {}).get("data")
    bd = (rel.get("buildBetaDetail") or {}).get("data")
    ver = inc.get(("preReleaseVersions", pv["id"]), {}).get("version", "") if pv else ""
    beta = inc.get(("buildBetaDetails", bd["id"]), {}) if bd else {}
    print("B|" + "|".join([ver, str(a.get("version", "")), (a.get("uploadedDate") or "")[:16].replace("T", " "),
                           a.get("processingState", ""), beta.get("internalBuildState", "") or "",
                           "expired" if a.get("expired") else ""]))
'''

STATE_RU = {
    "PROCESSING": "processing", "VALID": "ready", "INVALID": "rejected", "FAILED": "failed",
    "IN_BETA_TESTING": "with testers", "READY_FOR_BETA_TESTING": "ready for testing",
    "MISSING_EXPORT_COMPLIANCE": "encryption question pending", "PROCESSING_EXCEPTION": "processing error",
    "IN_EXPORT_COMPLIANCE_REVIEW": "encryption review", "EXPIRED": "expired", "IN_BETA_REVIEW": "in beta review",
    "BETA_APPROVED": "beta approved", "BETA_REJECTED": "beta rejected",
}

STATUS_SCRIPT = r'''
echo "home=$HOME"
echo "user=$(id -un)"
v=$(swift --version 2>/dev/null | head -1); echo "swift=${v#*Swift version }"
echo "xtool=$(xtool --version 2>/dev/null | awk '{print substr($3,1,10)}')"
[ -d "$HOME/.swiftpm/swift-sdks/darwin.artifactbundle" ] && echo sdk=ok || echo sdk=
echo "usbmuxd=$(pacman -Q usbmuxd-wsl 2>/dev/null | awk '{print $2}')"
echo "patches=$(find /usr/lib/swift/usr/share/pm -name '*.orig' 2>/dev/null | wc -l)"
a=$(timeout 25 xtool auth status 2>/dev/null)
echo "auth=$(printf '%s\n' "$a" | head -1)"
echo "auth_key=$(printf '%s\n' "$a" | sed -n 's/.*ASC key ID: *//p')"
echo "auth_issuer=$(printf '%s\n' "$a" | sed -n 's/.*Issuer ID: *//p')"
if [ -x "$REPO/ship.sh" ] && [ -x "$REPO/install-toolchain.sh" ]; then echo repo_ok=1; fi
if [ -d "$REPO/.git" ]; then
  echo "repo=$(git -C "$REPO" log -1 --format='%h %cd' --date=short)"
  timeout 20 git -C "$REPO" -c http.version=HTTP/1.1 fetch -q 2>/dev/null
  echo "behind=$(git -C "$REPO" rev-list --count 'HEAD..@{u}' 2>/dev/null)"
else
  echo repo=
fi
if [ -x "$HOME/flutter/bin/flutter" ]; then
  fv=$(sed -n 's/.*"frameworkVersion": *"\([^"]*\)".*/\1/p' "$HOME/flutter/bin/cache/flutter.version.json" 2>/dev/null)
  echo "flutter=${fv:-initializing}"
  file -b "$HOME/flutter/bin/cache/artifacts/engine/ios-release/gen_snapshot_arm64" 2>/dev/null | grep -q ELF && echo flutter_ios=ok || echo flutter_ios=
else
  echo flutter=
fi
read -r -d '' PYSRC <<'PYEOF'
import json, sys
try:
    d = json.load(sys.stdin)
except Exception:
    d = []
print("; ".join("%s (iOS %s)" % (x.get("DeviceName", "iPhone"), x.get("ProductVersion", "?")) for x in d))
PYEOF
echo "device=$(timeout 10 "$PMD3" usbmux list 2>/dev/null | "$PY" -c "$PYSRC" 2>/dev/null)"
'''

# Long jobs that must not overlap with builds or each other, including ones started outside the GUI.
# pgrep -f also sees the bash running this script, whose text holds the patterns: drop our own PID ($$),
# and keep the messages free of the patterns (they once matched themselves and blocked every build).
BG_SCRIPT = r'''
bgp() { pgrep -f "$1" | grep -vx "$$" | grep -q .; }
t=install-toolchain; f=flutter/setup; g=gclient   # patterns assembled at run time: never literal in any cmdline
bgp "$t[.]sh" && echo "bg=toolchain update"
bgp "$f[.]sh" && echo "bg=Flutter setup"
bgp "$g sync" && echo "bg=Dart source download"
pgrep -x pacman >/dev/null && echo "bg=pacman (installing packages)"
true
'''

# flutter/build.sh reads .flutter-plugins-dependencies, which Flutter 3.47 does not write (and deletes in
# `pub get`) for an app without plugins. build.sh takes $FLUTTER and finds the SDK two levels up, so the
# wrapper lives in ~/flutter/bin (hidden from Flutter's git via .git/info/exclude, so upgrades still work).
FLUTTER_WRAP = r'''w="$HOME/flutter/bin/omarchy-flutter"
if [ ! -x "$w" ] || ! grep -q omarchy-gui-v1 "$w"; then
cat > "$w" <<'SH'
#!/bin/bash
# omarchy-gui-v1: run the real flutter, then supply an empty plugin list when the app has no plugins.
"$(dirname "$0")/flutter" "$@"; rc=$?
if [ "$rc" = 0 ] && [ -f pubspec.yaml ] && [ ! -f .flutter-plugins-dependencies ]; then
  echo '{"plugins":{"ios":[],"android":[],"macos":[],"linux":[],"windows":[],"web":[]},"dependencyGraph":[]}' > .flutter-plugins-dependencies
fi
exit $rc
SH
chmod +x "$w"
fi
grep -qx 'bin/omarchy-flutter' "$HOME/flutter/.git/info/exclude" 2>/dev/null || echo 'bin/omarchy-flutter' >> "$HOME/flutter/.git/info/exclude"
export FLUTTER="$w"
'''

# The Linux ibtool compiles only the xib subset it reproduces byte for byte; some plugins ship xibs outside it
# and fail CompileXIB. When the app does not use the feature those xibs serve, they are moved out of the plugin
# in the pub cache (backup in ~/.local/share/omarchy-gui/xib-backup) before build.sh copies the plugin.
# Usage: omarchy_skip_xibs <app dir>. Table: plugin -> (xib glob, Dart usage regex, feature name).
XIB_SKIP = r'''omarchy_skip_xibs() (
cd "$1" || exit 1
"$FLUTTER" pub get </dev/null >/dev/null || { echo "error: flutter pub get failed"; exit 1; }
[ -f .flutter-plugins-dependencies ] || exit 0
python3 - <<'PY'
import glob, json, os, re, shutil, sys
SKIP = {
    "google_mobile_ads": ("GADT*TemplateView.xib", r"\bNativeAd\b|NativeTemplateStyle|TemplateType\.",
                          "native ad templates (NativeAd with NativeTemplateStyle)"),
}
deps = json.load(open(".flutter-plugins-dependencies")).get("plugins", {}).get("ios", [])
dart = ""
for f in glob.glob("lib/**/*.dart", recursive=True):
    dart += open(f, encoding="utf-8", errors="replace").read()
backup_root = os.path.expanduser("~/.local/share/omarchy-gui/xib-backup")
for p in deps:
    if p.get("name") not in SKIP:
        continue
    pattern, usage, feature = SKIP[p["name"]]
    root = p["path"].rstrip("/")
    if re.search(usage, dart):
        sys.exit(f"error: lib/ uses {feature} of {p['name']}: their xibs cannot be compiled on Linux "
                 f"(restore them from {backup_root}/{os.path.basename(root)} and build on a Mac)")
    for x in glob.glob(os.path.join(root, "ios", "**", pattern), recursive=True):
        dest = os.path.join(backup_root, os.path.basename(root))
        os.makedirs(dest, exist_ok=True)
        shutil.move(x, os.path.join(dest, os.path.basename(x)))
        print(f"{p['name']}: {os.path.basename(x)} left out (Linux ibtool cannot compile it; "
              f"{feature} unused) -> {dest}")
PY
)
'''

DETECT_SCRIPT = r'''
if [ -f xtool.yml ]; then echo "Type: Swift (xtool)"
elif [ -f pubspec.yaml ] && [ -d ios/Runner.xcodeproj ]; then
  echo "Type: Flutter"; [ -x "$HOME/flutter/bin/flutter" ] && flutter pub get </dev/null
elif [ -f pubspec.yaml ]; then
  echo "FAIL: Flutter project without an ios folder. Add it from the project folder: flutter create --platforms ios ."
elif ls -d ./*.xcodeproj >/dev/null 2>&1; then
  echo "FAIL: this is an Xcode project. Convert it to xtool: python3 \"$REPO/tools/xcodeproj2xtool.py\" (see the omarchy-apple-dev README)"
else
  echo "FAIL: unknown project type (no xtool.yml or pubspec.yaml)"
fi
'''


def usbipd_iphones():
    rc, out = run_quiet(["usbipd", "list"], timeout=20)
    if rc == 127:
        return None
    res, section = [], None
    for line in out.splitlines():
        if line.startswith("Connected"):
            section = "c"
            continue
        if line.startswith("Persisted"):
            section = "p"
            continue
        m = re.match(r"^(\S+)\s+([0-9a-fA-F]{4}):([0-9a-fA-F]{4})\s+(.*?)\s{2,}(\S.*)$", line.rstrip())
        if section == "c" and m and m.group(2).lower() == APPLE_VID:
            res.append({"busid": m.group(1), "name": m.group(4).strip(), "state": m.group(5).strip()})
    return res


# ---------------------------------------------------------------- the app

class App:
    def __init__(self, root):
        self.root = root
        self.cfg = load_cfg()
        self.q = queue.Queue()
        self.job = None          # running Popen for the current WSL task
        self.job_pgid = None
        self.busy = False
        self.home = None
        self.keepalive = None
        self.attach_proc = None
        self.projects = {}       # tree iid -> dict(path, name, bundle, kind)
        self.status = {}
        self.icon_img = None

        rc, desc = run_quiet(["git", "-C", str(GUI_DIR), "describe", "--tags", "--always", "--dirty"], timeout=10)
        self.build_id = desc.strip() if rc == 0 else ""
        root.title(f"{APP_TITLE} {APP_VERSION}" + (f"  ({self.build_id})" if self.build_id and
                                                    self.build_id != f"v{APP_VERSION}" else ""))
        root.geometry("1150x880")
        root.minsize(950, 640)
        self._build_ui()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(100, self._pump)
        self.start_keepalive()
        self.refresh_status()

    # ------------------------------------------------------------ UI
    def btn(self, parent, text, cmd, tip, action=False, **pack):
        b = ttk.Button(parent, text=text, command=cmd)
        if pack:
            b.pack(**pack)
        Tooltip(b, tip)
        if action:
            self.action_buttons.append(b)
        return b

    def _build_ui(self):
        st = ttk.Style()
        try:
            st.theme_use("vista")
        except tk.TclError:
            pass
        st.configure("Ok.TLabel", foreground="#1a7f37")
        st.configure("Bad.TLabel", foreground="#cf222e")
        st.configure("Warn.TLabel", foreground="#9a6700")
        st.configure("Hint.TLabel", foreground="#666666")
        self.action_buttons = []

        top = ttk.LabelFrame(self.root, text="Status")
        top.pack(fill="x", padx=8, pady=(8, 4))
        self.st_labels = {}
        items = [("wsl", "WSL", "WSL distro and user that hold omarchy-apple-dev"),
                 ("swift", "Swift", "Swift compiler (swift-bin package)"),
                 ("xtool", "xtool", "xtool, the Xcode replacement: build, sign, install"),
                 ("sdk", "iOS SDK", "iOS SDK from Xcode, registered with Swift"),
                 ("usbmuxd", "usbmuxd-wsl", "Patched usbmuxd: without it, installing on an iPhone over usbipd fails with muxError"),
                 ("patches", "Swift patches", "xcspec encoding fixes. A swift-bin upgrade removes them: use Repair"),
                 ("auth", "Apple sign-in", "xtool auth: Apple Developer sign-in (needed to install on a phone)"),
                 ("repo", "omarchy-apple-dev", "Version of the scripts repository and how many commits came out since"),
                 ("iphone", "iPhone", "Whether WSL sees the phone"),
                 ("flutter", "Flutter for iOS", "Flutter in WSL (~/flutter) and whether its iOS compiler is built (setup.sh)"),
                 ("bg", "WSL background", "An update or install running in WSL right now (also ones not started "
                                     "from this app). While it runs, builds and maintenance are blocked.")]
        # Always visible: tools summary, iPhone, background jobs. The full list unfolds on demand
        # or by itself when something is red.
        self.st_state = {}
        summary = ttk.Frame(top)
        summary.pack(fill="x", padx=6, pady=(4, 2))
        always = {"iphone", "bg"}
        ttk.Label(summary, text="Tools:").pack(side="left")
        self.sum_label = ttk.Label(summary, text="checking…", width=34)
        self.sum_label.pack(side="left", padx=(4, 14))
        Tooltip(self.sum_label, "Summary of all checks. Details: “Details ▾”")
        for k, title, tip in items:
            if k in always:
                t = ttk.Label(summary, text=title + ":")
                t.pack(side="left")
                Tooltip(t, tip)
                lb = ttk.Label(summary, text="…", width=34 if k == "iphone" else 40)
                lb.pack(side="left", padx=(4, 14))
                self.st_labels[k] = lb
        self.details_btn = ttk.Button(summary, text="Details ▾", width=13, command=self.toggle_details)
        self.details_btn.pack(side="right")
        self.details = ttk.Frame(top)
        self.details_shown = False
        detail_items = [it for it in items if it[0] not in always]
        for i, (k, title, tip) in enumerate(detail_items):
            r, c = divmod(i, 3)
            t = ttk.Label(self.details, text=title + ":")
            t.grid(row=r, column=c * 2, sticky="w", padx=(0, 4))
            lb = ttk.Label(self.details, text="…", width=36)
            lb.grid(row=r, column=c * 2 + 1, sticky="w", padx=(0, 14))
            Tooltip(t, tip)
            self.st_labels[k] = lb
        bar = self.status_bar = ttk.Frame(top)
        bar.pack(fill="x", padx=6, pady=(2, 6), side="bottom")
        self.btn(bar, "Refresh", self.refresh_status, "Check WSL, the tools and the iPhone again", side="left", padx=(0, 6))
        self.btn(bar, "Connect iPhone", self.attach_iphone_btn,
                 "Pass the iPhone from Windows to WSL with usbipd. The first time asks for administrator rights.",
                 action=True, side="left", padx=(0, 6))
        self.btn(bar, "Maintenance…", lambda: self.nb.select(self.service_tab),
                 "Update, repair, Flutter setup, version history", side="left", padx=(0, 6))

        # Tabs and log share a draggable split: drag the divider to give the log more room.
        pw = self.pw = ttk.PanedWindow(self.root, orient="vertical")
        pw.pack(fill="both", expand=True, padx=8, pady=(4, 8))
        self.nb = nb = ttk.Notebook(pw)
        pw.add(nb, weight=3)
        self._build_projects(nb)
        self._build_asc(nb)
        self._build_service(nb)
        self._build_settings(nb)

        logf = ttk.LabelFrame(pw, text="Log")
        pw.add(logf, weight=2)
        lbar = ttk.Frame(logf)
        lbar.pack(fill="x", padx=6, pady=(4, 0))
        self.task_label = ttk.Label(lbar, text="Ready")
        self.task_label.pack(side="left")
        self.cancel_btn = ttk.Button(lbar, text="Stop", command=self.cancel_job, state="disabled")
        self.cancel_btn.pack(side="right")
        Tooltip(self.cancel_btn, "Stop the current task (all of its processes in WSL)")
        ttk.Button(lbar, text="Clear", command=lambda: self.log.delete("1.0", "end")).pack(side="right", padx=6)
        b = ttk.Button(lbar, text="Save…", command=self.save_log)
        b.pack(side="right")
        Tooltip(b, "Save the log to a text file (for example to send it to someone)")
        self.progress = ttk.Progressbar(lbar, mode="indeterminate", length=160)
        self.progress.pack(side="right", padx=6)
        self.log = ScrolledText(logf, height=8, font=("Consolas", 9), wrap="word")
        self.log.pack(fill="both", expand=True, padx=6, pady=6)
        self.log.tag_config("cmd", foreground="#0550ae")
        self.log.tag_config("err", foreground="#cf222e")
        self.log.tag_config("ok", foreground="#1a7f37")
        self.root.after(300, self._fit_split)

    def _fit_split(self):
        """Once at start: give the tabs the height the project settings column needs (its Distribute buttons
        are at the bottom), leaving the log at least 110 px; the split stays draggable."""
        self.root.update_idletasks()
        total = self.pw.winfo_height()
        if total <= 1:
            self.root.after(300, self._fit_split)
            return
        need = self.settings_col.winfo_reqheight() + 45  # tab headers and the column's padding
        self.pw.sashpos(0, max(200, min(need, total - 110)))

    def _build_projects(self, nb):
        f = ttk.Frame(nb)
        nb.add(f, text="Projects")
        left = ttk.Frame(f)
        left.pack(side="left", fill="both", expand=True, padx=6, pady=6)
        self.tree = ttk.Treeview(left, columns=("kind", "bundle", "path"), height=9, selectmode="browse")
        for col, text, w in (("#0", "Project", 140), ("kind", "Type", 60), ("bundle", "Bundle ID", 200), ("path", "Folder in WSL", 220)):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=w)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.load_project_form())
        lb = ttk.Frame(left)
        lb.pack(fill="x", pady=(6, 0))
        self.btn(lb, "Refresh list", self.refresh_projects, "Find the projects in the projects folder again", side="left")
        self.btn(lb, "New project…", self.new_project_dialog,
                 "Create a Flutter or Swift project, clone one from GitHub or copy one from a folder", action=True,
                 side="left", padx=6)
        self.btn(lb, "Git history", lambda: self.current() and self.show_git_history(self.current()["path"], self.current()["name"]),
                 "Recent commits of the selected project; click a commit to see its changes", side="left")
        self.btn(lb, "VS Code", self.open_vscode, "Open the project in VS Code through Remote-WSL", side="left", padx=6)
        self.btn(lb, "Project folder", self.open_explorer, "Open the project folder in Explorer", side="left")
        self.btn(lb, "Build folder", self.open_build_dir,
                 "Open the build output folder (.ipa, .app): Swift xtool/, Flutter build/ios-linux/",
                 side="left", padx=6)

        # The settings column scrolls when the tab is shorter than it (small screen, high DPI scaling, or the log
        # divider dragged up); otherwise the buttons at its bottom, Distribute among them, were cut off.
        holder = ttk.Frame(f)
        holder.pack(side="left", fill="y", padx=6, pady=6)
        canvas = tk.Canvas(holder, highlightthickness=0, borderwidth=0)
        sb = ttk.Scrollbar(holder, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side="left", fill="y")
        right = self.settings_col = ttk.LabelFrame(canvas, text="Project settings")
        canvas.create_window(0, 0, window=right, anchor="nw")

        def fit(_=None):
            w, h = right.winfo_reqwidth(), right.winfo_reqheight()
            canvas.configure(width=w, scrollregion=(0, 0, w, h))
            if h > canvas.winfo_height() > 1:
                if not sb.winfo_ismapped():
                    sb.pack(side="left", fill="y")
            elif sb.winfo_ismapped():
                sb.pack_forget()
                canvas.yview_moveto(0)

        def wheel(e):
            w = self.root.winfo_containing(e.x_root, e.y_root)
            if sb.winfo_ismapped() and w is not None and str(w).startswith(str(holder)):
                canvas.yview_scroll(int(-e.delta / 120) or (-1 if e.delta > 0 else 1), "units")

        right.bind("<Configure>", fit)
        canvas.bind("<Configure>", fit)
        self.root.bind_all("<MouseWheel>", wheel, add="+")
        self.v_bundle = tk.StringVar()
        self.v_version = tk.StringVar()
        self.v_display = tk.StringVar()
        self.v_icon = tk.StringVar(value="—")
        rows = [("Bundle ID", self.v_bundle, "App identifier, as in App Store Connect (com.company.app)"),
                ("Version (1.0)", self.v_version, "Marketing version: 1, 1.2 or 1.2.3"),
                ("Display name", self.v_display, "Name under the icon on the iPhone")]
        self.v_buildno = tk.StringVar(value="")
        for i, (t, v, tip) in zip((0, 1, 3), rows):
            lab = ttk.Label(right, text=t)
            lab.grid(row=i, column=0, sticky="w", padx=6, pady=3)
            if v is self.v_version:
                vf = ttk.Frame(right)
                vf.grid(row=i, column=1, sticky="we", padx=6, pady=3)
                e = ttk.Entry(vf, textvariable=v, width=8)
                e.pack(side="left")
                bl = ttk.Label(vf, textvariable=self.v_buildno, style="Hint.TLabel")
                bl.pack(side="left", padx=(8, 0))
                Tooltip(bl, "Build number (CFBundleVersion) of the newest build on disk; uploaded builds are on the "
                            "App Store Connect tab, “Builds”.")
            else:
                e = ttk.Entry(right, textvariable=v, width=30)
                e.grid(row=i, column=1, sticky="we", padx=6, pady=3)
            Tooltip(e, tip)

        # Build number (CFBundleVersion) used by Validate, Export and Distribute; Apple refuses a number already
        # uploaded for the same version. Modes: the UTC date-time (never repeats), the +N of pubspec.yaml (Flutter),
        # or a number typed here. Stored per project in the GUI config; "+1" raises it.
        ttk.Label(right, text="Build").grid(row=2, column=0, sticky="w", padx=6, pady=3)
        bnf = ttk.Frame(right)
        bnf.grid(row=2, column=1, sticky="we", padx=6, pady=3)
        self.v_build_mode = tk.StringVar()
        self.v_build_val = tk.StringVar()
        self.build_mode_cb = ttk.Combobox(bnf, textvariable=self.v_build_mode, state="readonly", width=12)
        self.build_mode_cb.pack(side="left")
        self.build_mode_cb.bind("<<ComboboxSelected>>", lambda e: self._build_mode_changed())
        Tooltip(self.build_mode_cb, "Build number for Validate, Export and Distribute:\n"
                                    "• date (auto): UTC date and time, for example 202611271113; never repeats.\n"
                                    "• pubspec: the +N of “version:” in pubspec.yaml (Flutter), for example 1.0.0+7 → 7.\n"
                                    "• manual: the number typed here.\n"
                                    "Before an upload the number is checked against App Store Connect; after a "
                                    "successful upload it is raised by 1 for the next one.")
        self.build_entry = ttk.Entry(bnf, textvariable=self.v_build_val, width=10)
        self.build_entry.pack(side="left", padx=(6, 0))
        Tooltip(self.build_entry, "1, 7 or 1.0.3: up to three numbers separated by dots")
        self.build_plus = ttk.Button(bnf, text="+1", width=3, command=self._build_plus)
        self.build_plus.pack(side="left", padx=(6, 0))
        Tooltip(self.build_plus, "Raise the build number by 1 (pubspec mode: writes pubspec.yaml)")

        ttk.Label(right, text="Icon").grid(row=4, column=0, sticky="nw", padx=6, pady=3)
        icf = ttk.Frame(right)
        icf.grid(row=4, column=1, sticky="w", padx=6, pady=3)
        # Fixed 64×64 px box: a Label without an image measures width/height in characters, not pixels.
        box = tk.Frame(icf, width=64, height=64, relief="groove", borderwidth=1, bg="#f3f3f3")
        box.pack(side="left")
        box.pack_propagate(False)
        self.icon_label = tk.Label(box, bg="#f3f3f3", borderwidth=0)
        self.icon_label.pack(fill="both", expand=True)
        ttk.Label(icf, textvariable=self.v_icon, wraplength=170, style="Hint.TLabel").pack(side="left", padx=6)
        b = ttk.Frame(right)
        b.grid(row=5, column=0, columnspan=2, sticky="we", padx=6, pady=(4, 8))
        self.btn(b, "Save", self.save_project_form, "Write the Bundle ID, version and name to the project files", side="left")
        self.btn(b, "Icon 1024×1024 PNG…", self.set_icon,
                 "Pick a 1024×1024 PNG. Transparency is removed (the App Store rejects it).", side="left", padx=6)

        self.v_noenc = tk.BooleanVar(value=False)
        cb = ttk.Checkbutton(right, text="No custom encryption (HTTPS only)", variable=self.v_noenc)
        cb.grid(row=7, column=0, columnspan=2, sticky="w", padx=6)

        # Flutter build options: stored per project in the GUI config, passed to flutter/build.sh.
        self.flf = ttk.LabelFrame(right, text="Flutter")
        self.flf.grid(row=6, column=0, columnspan=2, sticky="we", padx=6, pady=(2, 4))
        self.v_flavor = tk.StringVar()
        self.v_def_dev = tk.StringVar()
        self.v_def_store = tk.StringVar()
        self.fl_entries = []
        for i, (t, v, tip) in enumerate([
                ("Flavor", self.v_flavor, "flutter build --flavor: Xcode scheme and configuration (for example dev, prod). "
                                          "Empty: no flavor."),
                ("dart-define: iPhone", self.v_def_dev, "For “Run on iPhone”. Space-separated: KEY=VALUE KEY2=VALUE2, "
                                                        "for example API_URL=https://test.example.com. In code: "
                                                        "String.fromEnvironment('API_URL')"),
                ("dart-define: App Store", self.v_def_store, "For “Validate”, “Export” and “Distribute”, "
                                                             "for example API_URL=https://api.example.com")]):
            ttk.Label(self.flf, text=t).grid(row=i, column=0, sticky="w", padx=6, pady=2)
            e = ttk.Entry(self.flf, textvariable=v, width=34)
            e.grid(row=i, column=1, sticky="we", padx=6, pady=2)
            Tooltip(e, tip)
            self.fl_entries.append(e)
        Tooltip(cb, "Writes ITSAppUsesNonExemptEncryption=NO on “Save”. Without it, every TestFlight build "
                    "waits for an answer to the export compliance question. Leave it off if the app encrypts data "
                    "with non-standard algorithms itself.")

        act = ttk.Frame(right)
        act.grid(row=8, column=0, columnspan=2, sticky="we", padx=6, pady=4)
        runrow = ttk.Frame(act)
        runrow.pack(fill="x", pady=2)
        b = self.btn(runrow, "▶ Run on iPhone", self.run_on_device,
                     "Like Run in Xcode: build and install on the connected iPhone (connects it through usbipd)",
                     action=True)
        b.pack(side="left", fill="x", expand=True)
        self.v_runlog = tk.BooleanVar(value=False)
        cb = ttk.Checkbutton(runrow, text="then log", variable=self.v_runlog)
        cb.pack(side="left", padx=(6, 0))
        Tooltip(cb, "After installing, show the app's log from the iPhone right away (until “Stop”)")
        for text, cmd, tip in [
                ("✓ Validate (offline, nothing sent)", self.build_check,
                 "Like Validate App in Xcode, but offline: build the .ipa as for the store and check it against the "
                 "App Store rules with a test signature. Nothing is sent, no account needed."),
                ("Export .ipa…", self.export_dialog,
                 "Like Export in Xcode: a signed .ipa in a Windows folder, for App Store Connect (upload it "
                 "another way) or Development (install on registered iPhones)")]:
            self.btn(act, text, cmd, tip, action=True).pack(fill="x", pady=2)
        dist = ttk.Frame(act)
        dist.pack(fill="x", pady=2)
        self.btn(dist, "⬆ Distribute: TestFlight", self.upload,
                 "Like Distribute App → App Store Connect in Xcode: build, sign and upload. The build shows up "
                 "in TestFlight. Not submitted for review.", action=True).pack(side="left", fill="x", expand=True)
        self.btn(dist, "⬆ Distribute: App Store", self.distribute_appstore,
                 "Upload, wait for Apple's processing, create the App Store version, attach the build and fill in "
                 "“What's New”. Then press “Add for Review” on the website: the app never submits for review.",
                 action=True).pack(side="left", fill="x", expand=True, padx=(6, 0))
        dbg = ttk.Frame(act)
        dbg.pack(fill="x", pady=(6, 2))
        self.btn(dbg, "App log", self.app_log,
                 "The app's output from the iPhone in real time (print, NSLog, errors). Until “Stop”.",
                 action=True).pack(side="left", fill="x", expand=True)
        self.btn(dbg, "Crash reports", self.crash_reports,
                 "Pull this app's crash reports from the iPhone and symbolicate them (functions, lines)",
                 action=True).pack(side="left", fill="x", expand=True, padx=(6, 0))

    def _build_asc(self, nb):
        f = ttk.Frame(nb)
        nb.add(f, text="App Store Connect")
        self.v_key_id = tk.StringVar(value=self.cfg["asc_key_id"])
        self.v_issuer = tk.StringVar(value=self.cfg["asc_issuer_id"])
        self.v_key_path = tk.StringVar(value=self.cfg["asc_key_path"])
        keyf = ttk.LabelFrame(f, text="API key")
        keyf.pack(side="left", fill="y", padx=6, pady=6)
        rows = [("Key ID", self.v_key_id, 16), ("Issuer ID", self.v_issuer, 40), (".p8 in WSL", self.v_key_path, 40)]
        for i, (t, v, w) in enumerate(rows):
            ttk.Label(keyf, text=t).grid(row=i, column=0, sticky="w", padx=8, pady=3)
            ttk.Entry(keyf, textvariable=v, width=w).grid(row=i, column=1, sticky="w", padx=8, pady=3)
        b = ttk.Frame(keyf)
        b.grid(row=3, column=0, columnspan=2, sticky="w", padx=8, pady=6)
        self.btn(b, "Choose .p8…", self.pick_p8, "Copy the AuthKey_XXXX.p8 key into WSL (mode 600)", side="left")
        self.btn(b, "Save", self.save_asc, "Remember these values", side="left", padx=6)
        self.btn(b, "Test key", self.check_asc,
                 "Ask App Store Connect for your apps; check the record for the selected project",
                 action=True, side="left")
        ttk.Label(keyf, style="Hint.TLabel", justify="left", wraplength=380, text=(
            "Key: App Store Connect → Users and Access → Integrations → Team Keys, App Manager role. "
            "The .p8 file is copied to ~/.appstoreconnect/private_keys in WSL (mode 600). Key ID and Issuer ID "
            "are filled in from xtool auth.\nCreate the app record (Apps → + → New App) with the same Bundle ID "
            "once on the website: Apple's API cannot do it."
        )).grid(row=4, column=0, columnspan=2, sticky="w", padx=8, pady=4)

        bf = ttk.LabelFrame(f, text="Builds of the selected project")
        bf.pack(side="left", fill="both", expand=True, padx=6, pady=6)
        self.builds_label = ttk.Label(bf, text="Select a project and press “Refresh”.", style="Hint.TLabel")
        self.builds_label.pack(fill="x", padx=6, pady=(4, 2))
        self.builds = ttk.Treeview(bf, columns=("build", "date", "proc", "tf"), height=7)
        for col, text, w in (("#0", "Version", 70), ("build", "Build", 110), ("date", "Uploaded (UTC)", 120),
                             ("proc", "Apple processing", 120), ("tf", "TestFlight", 170)):
            self.builds.heading(col, text=text)
            self.builds.column(col, width=w, stretch=(col == "tf"))
        self.builds.pack(fill="both", expand=True, padx=6)
        bb = ttk.Frame(bf)
        bb.pack(fill="x", padx=6, pady=6)
        self.btn(bb, "Refresh", self.refresh_builds, "Ask App Store Connect for the list of builds", side="left")
        self.btn(bb, "Prepare for review…", self.publish_dialog,
                 "Create the App Store version, attach an uploaded build and fill in “What's New”. "
                 "Does not submit for review.", action=True, side="left", padx=6)
        self.btn(bb, "Open website", lambda: webbrowser.open(ASC_URL), "App Store Connect in the browser", side="left")

    def _build_service(self, nb):
        f = ttk.Frame(nb)
        nb.add(f, text="Maintenance")
        self.service_tab = f
        rows = [
            ("Update all…", self.update_all, (
                "Get the new omarchy-apple-dev version (git pull) and run install-toolchain.sh. May download "
                "a new Swift (~1 GB), xtool, SDK: minutes to hours. Builds are unavailable while it runs. "
                "Shows what will change before it starts.")),
            ("Repair (--repair)", self.repair, (
                "Restore the SDK and Swift patches when “Swift patches” or “iOS SDK” are red in Status "
                "(usually after a swift-bin upgrade). Downloads nothing, a few minutes.")),
            ("Set up Flutter…", self.flutter_setup, (
                "Once per Flutter version: build the Dart iOS compiler (flutter/setup.sh). Downloads ~7 GB "
                "of Dart sources, then builds for 5–15 minutes.")),
        ]
        for i, (text, cmd, desc) in enumerate(rows):
            b = ttk.Button(f, text=text, command=cmd, width=24)
            b.grid(row=i, column=0, sticky="nw", padx=8, pady=5)
            self.action_buttons.append(b)
            ttk.Label(f, text=desc, wraplength=760, justify="left", style="Hint.TLabel").grid(
                row=i, column=1, sticky="w", padx=8, pady=5)
        ttk.Separator(f).grid(row=len(rows), column=0, columnspan=2, sticky="we", padx=8, pady=6)
        h = ttk.Frame(f)
        h.grid(row=len(rows) + 1, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 8))
        self.btn(h, "Task logs", lambda: self.home and os.startfile(str(self.unc("~/" + JOBS_DIR))),
                 "Folder with the logs of all tasks (last 40)", side="left", padx=(0, 6))
        self.btn(h, "omarchy-apple-dev history", lambda: self.show_git_history(self.cfg["repo"], "omarchy-apple-dev"),
                 "Recent commits of the omarchy-apple-dev repository", side="left", padx=(0, 6))
        self.btn(h, "App history", lambda: self.show_git_history(str(GUI_DIR), APP_TITLE, local=True),
                 "Changes to this app (versions: CHANGELOG.md, button guide: README.md next to the exe)", side="left", padx=(0, 6))
        self.btn(h, "Project page", lambda: webbrowser.open(REPO_URL),
                 f"{APP_TITLE} on GitHub: README, releases, issues", side="left", padx=(0, 6))
        ttk.Label(h, text=f"{APP_TITLE} {APP_VERSION}", style="Hint.TLabel").pack(side="left", padx=(12, 0))

    def _build_settings(self, nb):
        f = ttk.Frame(nb)
        nb.add(f, text="Settings")
        self.v_distro = tk.StringVar(value=self.cfg["distro"])
        self.v_user = tk.StringVar(value=self.cfg["user"])
        self.v_repo = tk.StringVar(value=self.cfg["repo"])
        self.v_proot = tk.StringVar(value=self.cfg["projects_root"])
        rows = [("WSL distro", self.v_distro, None), ("User (empty = default)", self.v_user, None),
                ("omarchy-apple-dev folder", self.v_repo, self.v_repo), ("Projects folder", self.v_proot, self.v_proot)]
        for i, (t, v, browse) in enumerate(rows):
            ttk.Label(f, text=t).grid(row=i, column=0, sticky="w", padx=8, pady=4)
            ttk.Entry(f, textvariable=v, width=44).grid(row=i, column=1, sticky="w", padx=8, pady=4)
            if browse is not None:
                self.btn(f, "Browse…", lambda var=browse: self.browse_wsl_dir(var),
                         "Pick a folder inside WSL (\\\\wsl.localhost\\…)").grid(row=i, column=2, sticky="w")
        self.btn(f, "Save", self.save_settings, "Apply and check again").grid(
            row=4, column=1, sticky="w", padx=8, pady=6)
        ttk.Label(f, style="Hint.TLabel", text=(
            "Folders are paths inside WSL (~/omarchy-apple-dev, /home/user/…). If omarchy-apple-dev moved, "
            "set the new folder and press “Save”.\n"
            f"Interface: {GUI_DIR}\\app.py — changes apply on restart, no exe rebuild needed.")).grid(
            row=5, column=0, columnspan=3, sticky="w", padx=8)

    # ------------------------------------------------------------ plumbing
    def post(self, kind, *a):
        self.q.put((kind, a))

    def logln(self, text, tag=None):
        self.post("log", text, tag)

    def _pump(self):
        try:
            while True:
                kind, a = self.q.get_nowait()
                if kind == "log":
                    self.log.insert("end", a[0] + "\n", a[1] if a[1] else ())
                    self.log.see("end")
                elif kind == "call":
                    a[0](*a[1:])
        except queue.Empty:
            pass
        except tk.TclError:
            return
        self.root.after(80, self._pump)

    def wsl_base(self):
        argv = ["wsl.exe", "-d", self.cfg["distro"]]
        if self.cfg["user"]:
            argv += ["-u", self.cfg["user"]]
        return argv + ["--cd", "~", "--exec"]

    def wsl_script(self, script):
        return PRELUDE + f"REPO={shpath(self.cfg['repo'])}\n" + script

    def wsl_quiet(self, script, timeout=90):
        return run_quiet(self.wsl_base() + ["bash", "-c", self.wsl_script(script)], timeout=timeout)

    def unc(self, linux_path):
        if linux_path.startswith("~"):
            linux_path = (self.home or "/root") + linux_path[1:]
        return Path("\\\\wsl.localhost\\" + self.cfg["distro"] + linux_path.replace("/", "\\"))

    def start_keepalive(self):
        """Idle WSL detaches the iPhone and stops the VM: keep one sleeper while the window is open."""
        self.stop_keepalive()
        try:
            self.keepalive = subprocess.Popen(["wsl.exe", "-d", self.cfg["distro"], "--exec", "sleep", "infinity"],
                                              creationflags=NOWIN, stdin=subprocess.DEVNULL,
                                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except FileNotFoundError:
            self.keepalive = None

    def stop_keepalive(self):
        if self.keepalive and self.keepalive.poll() is None:
            self.keepalive.kill()
        self.keepalive = None

    def on_close(self):
        job = self.job
        if job and not job.get("done"):
            ans = messagebox.askyesnocancel(APP_TITLE, (
                f"Task “{job['title']}” is running.\n\n"
                "Yes: close the window, the task keeps running in WSL; the next start shows its "
                "progress or result.\nNo: stop the task and close.\nCancel: don't close."))
            if ans is None:
                return
            if ans is False:
                self.cancel_job(wait=True)
            else:
                job["detached"] = True  # keep usbipd attached for a device job that goes on
        if self.attach_proc and self.attach_proc.poll() is None and not (job and job.get("detached")):
            self.attach_proc.kill()
        self.stop_keepalive()
        self.root.destroy()

    def set_busy(self, busy, title=""):
        self.busy = busy
        for b in self.action_buttons:
            b.configure(state="disabled" if busy else "normal")
        self.cancel_btn.configure(state="normal" if busy else "disabled")
        self.task_label.configure(text=title if busy else "Ready")
        if busy:
            self.progress.start(12)
        else:
            self.progress.stop()

    def guard(self, heavy=False):
        """heavy: also refuse while install-toolchain/setup.sh run in WSL (they replace the toolchain)."""
        if self.busy:
            messagebox.showinfo(APP_TITLE, "Wait for the current task to finish, or stop it.")
            return False
        if heavy:
            rc, out = self.wsl_quiet(BG_SCRIPT, timeout=30)
            bg = [l.split("=", 1)[1] for l in out.splitlines() if l.startswith("bg=")]
            if bg:
                self._set("bg", "; ".join(bg), None)
                messagebox.showwarning(APP_TITLE, (
                    "Running in WSL now: " + "; ".join(bg) + ".\n\nIt changes the build tools, so builds "
                    "and maintenance are blocked until it finishes. Logs are in the WSL home folder "
                    "(install-toolchain.log, flutter-setup.log)."))
                return False
        return True

    # ------------------------------------------------------------ jobs (detached from the window)
    def run_job(self, title, script, on_done=None, collect=False, retries=1, watchdog=False):
        """Start a bash script as a detached WSL job and stream its log here. The job survives the window."""
        if not self.home:
            messagebox.showerror(APP_TITLE, "WSL has not answered yet: press “Refresh”.")
            return
        jid = time.strftime("%Y%m%d-%H%M%S") + "-" + (re.sub(r"[^A-Za-z0-9]+", "-", title).strip("-")[:30] or "job")
        jdir = self.unc(f"~/{JOBS_DIR}/{jid}")
        try:
            jdir.mkdir(parents=True, exist_ok=True)
            for name, text in (("title", title + "\n"), ("script.sh", self.wsl_script(script)),
                               ("run.sh", JOB_RUNNER), ("retries", f"{retries}\n")):
                (jdir / name).write_text(text, encoding="utf-8", newline="\n")
            if watchdog:
                (jdir / "watchdog").write_text("1\n", encoding="utf-8")
        except OSError as e:
            messagebox.showerror(APP_TITLE, f"Could not prepare the task in WSL: {e}")
            return
        argv = self.wsl_base() + ["setsid", "-w", "bash", f"{self.home}/{JOBS_DIR}/{jid}/run.sh"]
        flags = NOWIN | 0x00000200  # CREATE_NEW_PROCESS_GROUP: not killed with the window
        try:
            proc = subprocess.Popen(argv, creationflags=flags | 0x01000000,  # CREATE_BREAKAWAY_FROM_JOB
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            proc = subprocess.Popen(argv, creationflags=flags, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        job = {"title": title, "dir": jdir, "proc": proc, "on_done": on_done, "collect": collect,
               "lines": [], "start": time.time()}
        self._attach_job(job, from_start=True)

    def _attach_job(self, job, from_start=False):
        self.job = job
        self.set_busy(True, job["title"])
        self.logln(f"━━ {job['title']}" + ("" if from_start else " (still running in WSL)"), "cmd")
        threading.Thread(target=self._tail_job, args=(job,), daemon=True).start()

    def _tail_job(self, job):
        log, rcf = job["dir"] / "log", job["dir"] / "rc"
        off, buf, last_check, gone_since = 0, b"", time.time(), None
        if job.get("skip_to_tail"):  # reattached: show only the last part of a long log
            try:
                size = log.stat().st_size
                off = max(0, size - 6000)
            except OSError:
                pass
        while True:
            finished = rcf.exists()
            try:
                with open(log, "rb") as fh:
                    fh.seek(off)
                    data = fh.read()
            except OSError:
                data = b""
            if data:
                off += len(data)
                buf += data
                parts = re.split(rb"\r\n|\n|\r", buf)
                buf = parts.pop()
                for p in parts:
                    self._job_line(dec(p), job)
            if finished:
                if buf:
                    self._job_line(dec(buf), job)
                try:
                    rc = int(rcf.read_text().strip() or 1)
                except (OSError, ValueError):
                    rc = 1
                break
            if job.get("cancelled_rc") is not None:
                rc = job["cancelled_rc"]
                break
            # Started by this window: its wsl.exe ends when the job ends. Reattached: ask WSL now and then.
            now = time.time()
            dead = False
            if job.get("proc") is not None:
                dead = job["proc"].poll() is not None
            elif now - last_check > 20:
                last_check = now
                pg = (job["dir"] / "pgid").read_text().strip() if (job["dir"] / "pgid").exists() else ""
                dead = not pg or self.wsl_quiet(f"kill -0 -- -{pg} 2>/dev/null && echo alive", 20)[1].find("alive") < 0
            if dead:
                gone_since = gone_since or now
                if now - gone_since > 3 and not rcf.exists():
                    rc = -1
                    break
            time.sleep(0.5)
        self.post("call", self._job_done, job, rc)

    def _job_line(self, text, job):
        text = ANSI.sub("", text).rstrip()
        if job["collect"]:
            job["lines"].append(text)
        tag = "err" if re.search(r"\b(FAIL|error|Error|ERROR|fatal)\b", text) else None
        self.logln(text, tag)

    def _job_done(self, job, rc):
        job["done"] = True
        try:
            (job["dir"] / "seen").write_text("1\n", encoding="utf-8")
        except OSError:
            pass
        if self.job is job:
            self.job = None
            self.set_busy(False)
        if rc == 0:
            self.logln(f"✔ {job['title']}: done", "ok")
        elif rc == -1:
            self.logln(f"✘ {job['title']}: interrupted (did WSL stop?). Log: {job['dir']}\\log", "err")
        elif rc in (130, 143):
            self.logln(f"■ {job['title']}: stopped", "err")
        else:
            self.logln(f"✘ {job['title']}: failed, exit code {rc}", "err")
        if time.time() - job.get("start", time.time()) > 20 and rc not in (130, 143):
            windows_notify(self.root, APP_TITLE, f"{job['title']}: " + ("done ✔" if rc == 0 else "failed ✘"))
        if job.get("on_done"):
            job["on_done"](rc, job["lines"])

    def cancel_job(self, wait=False):
        job = self.job
        if not job or job.get("done"):
            return
        self.logln("Stopping…", "err")
        jdir = f"{self.home}/{JOBS_DIR}/{job['dir'].name}"

        def kill():
            self.wsl_quiet(f'd={shlex.quote(jdir)}; p=$(cat "$d/pgid" 2>/dev/null); [ -n "$p" ] && '
                           '{ kill -TERM -- -"$p" 2>/dev/null; sleep 2; kill -KILL -- -"$p" 2>/dev/null; }; '
                           '[ -f "$d/rc" ] || echo 130 > "$d/rc"; true', timeout=20)
            job["cancelled_rc"] = 130

        if wait:
            kill()
        else:
            threading.Thread(target=kill, daemon=True).start()

    def scan_jobs(self):
        """After a restart: report jobs that finished while the window was closed, reattach a running one."""
        def work():
            rc, out = self.wsl_quiet(JOBS_SCAN, timeout=30)
            self.post("call", self._scan_result, [l.split("|", 4) for l in out.splitlines() if l.startswith("J|")])
        threading.Thread(target=work, daemon=True).start()

    def _scan_result(self, items):
        running = None
        for _, name, state, rc, title in sorted(items, key=lambda x: x[1]):
            jdir = self.unc(f"~/{JOBS_DIR}/{name}")
            if state == "running":
                running = {"title": title, "dir": jdir, "proc": None, "on_done": None, "collect": False,
                           "lines": [], "start": time.time(), "skip_to_tail": True}
                continue
            if state == "done":
                ok = rc.strip() == "0"
                self.logln(f"While the window was closed: “{title}” — " + ("done ✔" if ok else f"failed ✘ (exit {rc})")
                           + f". Log: {jdir}\\log", "ok" if ok else "err")
            else:
                self.logln(f"While the window was closed: “{title}” was interrupted. Log: {jdir}\\log", "err")
            try:
                (jdir / "seen").write_text("1\n", encoding="utf-8")
            except OSError:
                pass
        if running and not self.job:
            self._attach_job(running)

    # ------------------------------------------------------------ status
    def refresh_status(self):
        for lb in self.st_labels.values():
            lb.configure(text="checking…", style="TLabel")

        def work():
            rc, out = self.wsl_quiet(STATUS_SCRIPT + BG_SCRIPT, timeout=120)
            st = {"bg": []}
            for line in out.splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    if k.strip() == "bg":
                        st["bg"].append(v.strip())
                    else:
                        st[k.strip()] = v.strip()
            st["_rc"] = rc
            st["_out"] = out
            st["_usb"] = usbipd_iphones()
            self.post("call", self._show_status, st)

        threading.Thread(target=work, daemon=True).start()

    def _set(self, key, text, ok):
        style = {True: "Ok.TLabel", False: "Bad.TLabel", None: "Warn.TLabel"}[ok]
        self.st_labels[key].configure(text=text, style=style)
        self.st_state[key] = ok

    TITLES = {"wsl": "WSL", "swift": "Swift", "xtool": "xtool", "sdk": "iOS SDK", "usbmuxd": "usbmuxd-wsl",
              "patches": "Swift patches", "auth": "Apple sign-in", "repo": "omarchy-apple-dev", "flutter": "Flutter"}

    def _summarize(self):
        bad = [self.TITLES[k] for k, v in self.st_state.items() if k in self.TITLES and v is False]
        warn = [self.TITLES[k] for k, v in self.st_state.items() if k in self.TITLES and v is None]
        if bad:
            self.sum_label.configure(text="⚠ problem: " + ", ".join(bad), style="Bad.TLabel")
            self.toggle_details(True)
        elif warn:
            self.sum_label.configure(text="✓ working; notes: " + ", ".join(warn), style="Warn.TLabel")
        else:
            self.sum_label.configure(text="✓ all good", style="Ok.TLabel")

    def toggle_details(self, show=None):
        show = (not self.details_shown) if show is None else show
        if show and not self.details_shown:
            self.details.pack(fill="x", padx=6, pady=2, before=self.status_bar)
        elif not show and self.details_shown:
            self.details.pack_forget()
        self.details_shown = show
        self.details_btn.configure(text="Hide ▴" if show else "Details ▾")

    def _show_status(self, st):
        self.status = st
        if "home" not in st:
            self._set("wsl", f"no answer from {self.cfg['distro']}", False)
            self.logln(st.get("_out", "").strip(), "err")
            for k in self.st_labels:
                if k != "wsl":
                    self._set(k, "—", None)
            self._summarize()
            return
        first = self.home is None
        self.home = st["home"]
        self._set("wsl", f"{self.cfg['distro']} / {st.get('user')}", True)
        self._set("swift", st.get("swift") or "not found", bool(st.get("swift")))
        self._set("xtool", st.get("xtool") or "not found", bool(st.get("xtool")))
        self._set("sdk", "installed" if st.get("sdk") else "missing: run install-toolchain", bool(st.get("sdk")))
        self._set("usbmuxd", st.get("usbmuxd") or "stock (USB installs may fail)", bool(st.get("usbmuxd")) or None)
        n = int(st.get("patches") or 0)
        self._set("patches", f"in place ({n})" if n else "missing: press “Repair”", n > 0)
        auth = st.get("auth", "")
        self._set("auth", auth or "not signed in (xtool auth)", auth.startswith("Logged in"))
        behind = st.get("behind", "")
        if not st.get("repo_ok"):
            self._set("repo", f"not found in {self.cfg['repo']}: Settings → Browse", False)
        elif not st.get("repo"):
            self._set("repo", "found (not a git repository)", None)
        elif behind and behind != "0":
            self._set("repo", f"{st['repo']} · {behind} new commits", None)
        else:
            self._set("repo", f"{st['repo']} · up to date", True)
        usb = st.get("_usb")
        dev = st.get("device")
        if dev:
            self._set("iphone", "in WSL: " + dev, True)
        elif usb is None:
            self._set("iphone", "usbipd is not installed", False)
        elif usb:
            self._set("iphone", f"{usb[0]['busid']}: {usb[0]['state']} — “Connect iPhone”", None)
        else:
            self._set("iphone", "not connected to the PC", None)
        fv = st.get("flutter")
        if not fv:
            self._set("flutter", "no ~/flutter in WSL", None)
        elif fv == "initializing":
            self._set("flutter", "~/flutter is initializing (first run)", None)
        elif st.get("flutter_ios"):
            self._set("flutter", f"{fv} · ready", True)
        else:
            self._set("flutter", f"{fv} · needs “Set up Flutter”", None)
        bg = st.get("bg") or []
        self._set("bg", "; ".join(bg) if bg else "none", None if bg else True)
        if not self.cfg["asc_key_id"] and st.get("auth_key"):
            self.v_key_id.set(st["auth_key"])
            self.v_issuer.set(st.get("auth_issuer", ""))
        self._summarize()
        if first:
            self.refresh_projects()
            self.scan_jobs()

    # ------------------------------------------------------------ iPhone over usbipd
    def ensure_iphone(self):
        """Worker thread: share + attach the iPhone to WSL, wait until usbmuxd sees it."""
        devs = usbipd_iphones()
        if devs is None:
            self.logln("usbipd-win is not installed: https://github.com/dorssel/usbipd-win/releases", "err")
            return False
        if not devs:
            self.logln("No iPhone on USB. Plug in the cable, unlock the phone and tap “Trust”.", "err")
            return False
        d = devs[0]
        busid = d["busid"]
        self.logln(f"iPhone on bus {busid}: {d['state']}")
        if d["state"].startswith("Not shared"):
            self.logln("usbipd bind needs administrator rights once…")
            r = ctypes.windll.shell32.ShellExecuteW(None, "runas", "usbipd", f"bind --force --busid {busid}", None, 0)
            if r <= 32:
                self.logln("Administrator rights were refused.", "err")
                return False
            for _ in range(60):
                time.sleep(1)
                devs = usbipd_iphones() or []
                if devs and not devs[0]["state"].startswith("Not shared"):
                    break
            else:
                self.logln("usbipd bind did not work.", "err")
                return False
        if not (devs and devs[0]["state"].startswith("Attached")):
            if not (self.attach_proc and self.attach_proc.poll() is None):
                self.logln(f"usbipd attach --wsl --busid {busid} --auto-attach", "cmd")
                self.attach_proc = subprocess.Popen(
                    ["usbipd", "attach", "--wsl", "--busid", busid, "--auto-attach"],
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=NOWIN)
                ap = self.attach_proc

                def drain():
                    for raw in ap.stdout:
                        t = dec(raw).strip()
                        if t and "edevmon" not in t:
                            self.logln("usbipd: " + t)
                threading.Thread(target=drain, daemon=True).start()
        for _ in range(40):
            rc, out = self.wsl_quiet('timeout 8 "$PMD3" usbmux list 2>/dev/null', timeout=20)
            if '"UniqueDeviceID"' in out or '"Identifier"' in out or "DeviceName" in out:
                self.logln("WSL sees the iPhone.", "ok")
                return True
            time.sleep(1.5)
        self.logln("The iPhone is attached to WSL, but usbmuxd does not see it. Unlock the phone and confirm “Trust”.", "err")
        return False

    def attach_iphone_btn(self):
        if not self.guard():
            return
        self.set_busy(True, "Connecting iPhone")

        def work():
            self.ensure_iphone()
            self.post("call", self.set_busy, False)
            self.post("call", self.refresh_status)
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------ update / repair
    def update_all(self):
        if not self.guard(heavy=True):
            return
        behind = self.status.get("behind") or "?"
        news = "no new commits: only the tools are checked" if behind == "0" else f"new commits: {behind}"
        if not messagebox.askyesno(APP_TITLE, (
                "What happens:\n\n"
                f"1. git pull omarchy-apple-dev ({news}). The commit list goes to the log.\n"
                "2. install-toolchain.sh: downloads and installs a new Swift (~1 GB), xtool, ipsw if needed, "
                "rebuilds the SDK. On a slow connection this can take hours.\n"
                "3. While it runs, builds, Run on iPhone and App Store uploads are unavailable.\n"
                "4. If Swift is upgraded, the patches are reapplied; if “Swift patches” turns red, press “Repair”.\n"
                "5. Your usbmuxd-wsl (needed for an iPhone over USB) is kept.\n\n"
                "You may close the app: the update keeps running in WSL.\n\nStart?"), icon="warning"):
            return
        if (GUI_DIR / ".git").exists() and run_quiet(["git", "-C", str(GUI_DIR), "remote"])[1].strip():
            rc, out = run_quiet(["git", "-C", str(GUI_DIR), "pull", "--ff-only"], timeout=120)
            self.logln("Interface (git pull): " + (out.strip() or "ok"), None if rc == 0 else "err")
            if rc == 0 and "Already up to date" not in out and "Уже актуально" not in out:
                self.logln("Interface updated: restart the app to apply it.", "ok")
        script = SUDO_SHIM + r'''
cd "$REPO" || { echo "FAIL: no repository at $REPO"; exit 1; }
git -c http.version=HTTP/1.1 fetch || exit 1
n=$(git rev-list --count 'HEAD..@{u}')
if [ "$n" = 0 ]; then echo "omarchy-apple-dev is up to date."; else
  echo "New commits: $n"; git log --oneline 'HEAD..@{u}' | head -60
  if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
    echo "FAIL: $REPO has local changes, git pull skipped:"; git status -s --untracked-files=no; exit 1
  fi
  git pull --ff-only || exit 1
fi
echo "== install-toolchain.sh (safe to rerun: finished steps are skipped)"
./install-toolchain.sh </dev/null
'''
        self.run_job("Update omarchy-apple-dev", script, on_done=lambda rc, l: self.refresh_status(),
                     retries=10, watchdog=True)

    def repair(self):
        if not self.guard(heavy=True):
            return
        if not messagebox.askyesno(APP_TITLE, "Run install-toolchain.sh --repair?\n\nRe-registers the iOS SDK "
                                              "and reapplies the Swift patches. A few minutes; builds are unavailable meanwhile."):
            return
        self.run_job("install-toolchain.sh --repair", SUDO_SHIM + 'cd "$REPO" && ./install-toolchain.sh --repair </dev/null',
                     on_done=lambda rc, l: self.refresh_status())

    def flutter_setup(self):
        if not self.guard(heavy=True):
            return
        if not self.status.get("flutter"):
            messagebox.showerror(APP_TITLE, "No ~/flutter in WSL. Clone Flutter: git clone -b <version> "
                                            "https://github.com/flutter/flutter.git ~/flutter")
            return
        if not messagebox.askyesno(APP_TITLE, (
                "flutter/setup.sh builds the Dart iOS compiler from source:\n"
                "~7 GB download, 5–15 minutes. Repeat when the Flutter version changes.\nRun it?")):
            return
        self.run_job("Flutter for iOS (setup.sh)", '"$REPO/flutter/setup.sh" </dev/null',
                     on_done=lambda rc, l: self.refresh_status(), retries=30, watchdog=True)

    # ------------------------------------------------------------ git history
    def show_git_history(self, path, title, local=False):
        """Commit history window. local=True: a Windows folder (this GUI), read with Windows git."""
        if not local and not self.home:
            return
        win = tk.Toplevel(self.root)
        win.title(f"Git history — {title}")
        win.geometry("900x600")
        info = ttk.Label(win, text="loading…")
        info.pack(fill="x", padx=8, pady=(8, 4))
        bar = ttk.Frame(win)
        bar.pack(fill="x", padx=8)
        pw = ttk.PanedWindow(win, orient="vertical")
        pw.pack(fill="both", expand=True, padx=8, pady=8)
        tree = ttk.Treeview(pw, columns=("date", "author", "subject"), height=12)
        for col, text, w in (("#0", "Commit", 80), ("date", "Date", 90), ("author", "Author", 140), ("subject", "Message", 520)):
            tree.heading(col, text=text)
            tree.column(col, width=w, stretch=(col == "subject"))
        pw.add(tree, weight=3)
        detail = ScrolledText(pw, height=10, font=("Consolas", 9))
        pw.add(detail, weight=2)
        q = shlex.quote(path) if not path.startswith("~") else shpath(path)
        state = {"remote": ""}

        def git(*args, timeout=60):
            if local:
                return run_quiet(["git", "-C", path, *args], timeout=timeout)
            return self.wsl_quiet(f"cd {q} && git " + " ".join(shlex.quote(a) for a in args), timeout=timeout)

        def load():
            if git("rev-parse", "--is-inside-work-tree")[0] != 0:
                self.post("call", fill, "NOGIT")
                return
            one = lambda *a: (lambda r: r[1].strip() if r[0] == 0 else "")(git(*a))  # noqa: E731
            dirty = len([l for l in one("status", "--porcelain").splitlines() if l.strip()])
            out = "B|" + "|".join([one("branch", "--show-current"), one("rev-list", "--count", "@{u}..HEAD"),
                                   one("rev-list", "--count", "HEAD..@{u}"), str(dirty),
                                   one("remote", "get-url", "origin")]) + "\n"
            out += git("log", "-150", "--date=short", "--format=C|%h|%ad|%an|%s")[1]
            self.post("call", fill, out)

        def fill(out):
            if not win.winfo_exists():
                return
            tree.delete(*tree.get_children())
            if "NOGIT" in out:
                info.configure(text="Not a git folder. Press “git init” to start a history.")
                return
            for line in out.splitlines():
                if line.startswith("B|"):
                    _, br, ahead, behind, dirty, remote = (line.split("|", 5) + [""] * 6)[:6]
                    state["remote"] = remote
                    parts = [f"Branch: {br or '(detached)'}"]
                    if remote:
                        parts.append(f"origin: {remote}")
                    if ahead and ahead != "0":
                        parts.append(f"unpushed commits: {ahead}")
                    if behind and behind != "0":
                        parts.append(f"new on the server: {behind}")
                    parts.append(f"changed files: {dirty}" if dirty.strip() != "0" else "no uncommitted changes")
                    info.configure(text="   ·   ".join(parts))
                elif line.startswith("C|"):
                    _, h, d, a, s = (line.split("|", 4) + [""] * 5)[:5]
                    tree.insert("", "end", iid=h, text=h, values=(d, a, s))

        def show_commit(_=None):
            sel = tree.selection()
            if not sel:
                return
            h = sel[0]

            def work():
                rc, out = git("show", "--stat", "--format=%H%n%an <%ae>  %ad%n%n%B", h)
                out = "\n".join(out.splitlines()[:300])
                self.post("call", lambda: win.winfo_exists() and (detail.delete("1.0", "end"), detail.insert("1.0", out)))
            threading.Thread(target=work, daemon=True).start()

        def pull():
            if local:
                rc, out = git("pull", "--ff-only", timeout=120)
                self.logln(f"git pull ({title}): {out.strip()}", None if rc == 0 else "err")
                threading.Thread(target=load, daemon=True).start()
                return
            if not self.guard():
                return
            self.run_job(f"git pull — {title}", f"cd {q} && git -c http.version=HTTP/1.1 pull --ff-only",
                         on_done=lambda rc, l: threading.Thread(target=load, daemon=True).start())

        def init():
            rc, out = git("init", "-q")
            self.logln(f"git init {path}: {'ok' if rc == 0 else out.strip()}")
            threading.Thread(target=load, daemon=True).start()

        def open_web():
            r = state["remote"]
            m = re.match(r"^(?:git@([^:]+):|https?://(?:[^@/]+@)?([^/]+)/)(.+?)(?:\.git)?$", r)
            if m:
                webbrowser.open(f"https://{m.group(1) or m.group(2)}/{m.group(3)}/commits")
            else:
                messagebox.showinfo(APP_TITLE, "The repository has no GitHub/GitLab origin.", parent=win)

        tree.bind("<<TreeviewSelect>>", show_commit)
        for text, cmd, tip in (("Refresh", lambda: threading.Thread(target=load, daemon=True).start(), "Reload the history"),
                               ("git pull", pull, "Fetch new commits from the server (fast-forward only)"),
                               ("git init", init, "Start a git history in this folder"),
                               ("Open in browser", open_web, "Commits page on GitHub/GitLab")):
            self.btn(bar, text, cmd, tip, side="left", padx=(0, 6))
        threading.Thread(target=load, daemon=True).start()
        win.tree, win.info = tree, info
        return win

    # ------------------------------------------------------------ projects
    def refresh_projects(self):
        root = shpath(self.cfg["projects_root"])
        script = f'''
find {root} -maxdepth 3 \\( -name xtool.yml -o -name pubspec.yaml \\) -not -path '*/.*' -not -path "$REPO/*" \\
  -not -path "$HOME/flutter/*" -not -path '*/build/*' -not -path '*/xtool/*' 2>/dev/null |
while read -r f; do d=$(dirname "$f")
  case "$f" in
    *xtool.yml) echo "P|swift|$d|$(sed -n 's/^bundleID: *//p' "$f" | head -1)" ;;
    *pubspec.yaml) [ -d "$d/ios/Runner.xcodeproj" ] &&
      echo "P|flutter|$d|$(python3 "$REPO/flutter/tools/xcode_settings.py" "$d/ios" Release PRODUCT_BUNDLE_IDENTIFIER 2>/dev/null | head -1)" ;;
  esac
done
'''

        def work():
            rc, out = self.wsl_quiet(script, timeout=60)
            items = [l.split("|", 3) for l in out.splitlines() if l.startswith("P|")]
            self.post("call", self._fill_projects, items)
        threading.Thread(target=work, daemon=True).start()

    def _fill_projects(self, items, select_path=None):
        self.tree.delete(*self.tree.get_children())
        self.projects.clear()
        sel = None
        want = select_path or self.cfg.get("last_project")
        for _, kind, path, bundle in sorted(items, key=lambda x: x[2].lower()):
            name = path.rstrip("/").rsplit("/", 1)[-1]
            iid = self.tree.insert("", "end", text=name, values=("Flutter" if kind == "flutter" else "Swift", bundle, path))
            self.projects[iid] = {"path": path, "name": name, "bundle": bundle, "kind": kind}
            if path == want:
                sel = iid
        if sel or self.projects:
            sel = sel or next(iter(self.projects))
            self.tree.selection_set(sel)
            self.tree.see(sel)

    def current(self, quiet=False):
        s = self.tree.selection()
        if not s or s[0] not in self.projects:
            if not quiet:
                messagebox.showinfo(APP_TITLE, "Select a project in the list.")
            return None
        return self.projects[s[0]]

    def _read_yml(self, p):
        try:
            return (self.unc(p["path"]) / "xtool.yml").read_text(encoding="utf-8")
        except OSError:
            return ""

    @staticmethod
    def _yml_get(text, key):
        m = re.search(rf"^{key}:\s*(.*?)\s*$", text, re.M)
        return m.group(1).strip("'\"") if m else ""

    @staticmethod
    def _yml_set(text, key, value):
        line = f"{key}: {value}"
        if re.search(rf"^{key}:", text, re.M):
            return re.sub(rf"^{key}:.*$", line, text, count=1, flags=re.M)
        return text.rstrip("\n") + "\n" + line + "\n"

    @staticmethod
    def _find_icon(base):
        for dirpath, dirnames, _ in os.walk(base):
            rel = Path(dirpath).relative_to(base)
            if len(rel.parts) >= 4:
                dirnames[:] = []
                continue
            dirnames[:] = [d for d in dirnames if d not in (".build", "xtool", ".git", ".swiftpm", "build")]
            for d in dirnames:
                if d.endswith(".appiconset") or d.endswith(".icon"):
                    return rel / d
        return None

    def _show_icon(self, p, iconset):
        """Main thread: preview the project's icon (iconset is a Path under the project, or None)."""
        if self.current(quiet=True) is not p:
            return
        self.icon_img = None
        self.icon_label.configure(image="", text="")
        if iconset is None:
            self.v_icon.set("no icon (required for the App Store)")
            return
        if iconset.suffix == ".icon":
            self.v_icon.set(f"{iconset.name} (Icon Composer)")
            return
        png, count = iconset_best_png(iconset)
        if not png:
            self.v_icon.set(f"{iconset.name}: no PNG files")
            return
        try:
            img = tk.PhotoImage(file=str(png))
            w, h = img.width(), img.height()
            k = max(1, -(-max(w, h) // 64))
            img = img.subsample(k, k)
            self.icon_img = img
            self.icon_label.configure(image=img)
            note = f"{w}×{h}"
            if count > 1:
                note += f", {count} sizes in the set: better replace them with one 1024"
            elif (w, h) != (1024, 1024):
                note += " — the App Store needs 1024×1024"
            self.v_icon.set(note)
        except tk.TclError as e:
            self.v_icon.set(f"{png.name}: cannot open it ({e})")

    def load_project_form(self):
        p = self.current(quiet=True)
        if not p or not self.home:
            return
        self.cfg["last_project"] = p["path"]
        save_cfg(self.cfg)
        self.builds.delete(*self.builds.get_children())
        self.builds_label.configure(text=f"{p['bundle']}: press “Refresh” to see the builds.", style="Hint.TLabel")
        self.v_buildno.set("")
        self._load_build_opts(p)

        def last_build():
            """CFBundleVersion of the newest built .app on disk (Swift: xtool/*.app, Flutter: Payload/Runner.app)."""
            base = self.unc(p["path"])
            cands = ([base / "build" / "ios-linux" / "Payload" / "Runner.app"] if p.get("kind") == "flutter"
                     else list((base / "xtool").glob("*.app")) if (base / "xtool").exists() else [])
            best = None
            for c in cands:
                try:
                    mt = (c / "Info.plist").stat().st_mtime
                    if best is None or mt > best[0]:
                        best = (mt, plistlib.loads((c / "Info.plist").read_bytes()).get("CFBundleVersion", ""))
                except (OSError, ValueError):
                    pass
            if best and best[1]:
                self.post("call", lambda: self.current(quiet=True) is p and
                          self.v_buildno.set(f"last built: {best[1]}"))
        threading.Thread(target=last_build, daemon=True).start()
        opts = self.cfg.get("flutter_opts", {}).get(p["path"], {})
        self.v_flavor.set(opts.get("flavor", ""))
        self.v_def_dev.set(opts.get("defines_dev", ""))
        self.v_def_store.set(opts.get("defines_store", ""))
        for e in self.fl_entries:
            e.configure(state="normal" if p.get("kind") == "flutter" else "disabled")
        self.flf.configure(text="Flutter" if p.get("kind") == "flutter" else "Flutter (Flutter projects only)")
        base = self.unc(p["path"])
        self.v_icon.set("loading…")
        self.icon_label.configure(image="")
        if p.get("kind") == "flutter":
            self._load_flutter_form(p, base)
            iconset = base / FL_ICONSET.replace("/", "\\")
            self._show_icon(p, iconset if iconset.exists() else None)
            return
        text = self._read_yml(p)
        self.v_bundle.set(self._yml_get(text, "bundleID"))
        info_rel = self._yml_get(text, "infoPath") or "Info.plist"
        info = {}
        try:
            info = plistlib.loads((base / info_rel).read_bytes())
        except Exception:
            pass
        self.v_version.set(info.get("CFBundleShortVersionString", ""))
        self.v_display.set(info.get("CFBundleDisplayName", ""))
        self.v_noenc.set(info.get("ITSAppUsesNonExemptEncryption") is False)

        def work():
            rel = self._find_icon(base)
            self.post("call", self._show_icon, p, base / rel if rel else None)
        threading.Thread(target=work, daemon=True).start()

    def save_project_form(self, quiet=False):
        p = self.current()
        if not p:
            return False
        bundle = self.v_bundle.get().strip()
        if not re.fullmatch(BUNDLE_RE, bundle):
            messagebox.showerror(APP_TITLE, "Bundle ID like com.company.App (Latin letters, digits, dots, hyphens).")
            return False
        version, display = self.v_version.get().strip(), self.v_display.get().strip()
        if version and not re.fullmatch(r"\d+(\.\d+){0,2}", version):
            messagebox.showerror(APP_TITLE, "Version: 1, 1.2 or 1.2.3.")
            return False
        if not self._save_build_opts(p):
            return False
        if p.get("kind") == "flutter":
            if not self._save_flutter_opts(p):
                return False
            return self._save_flutter_form(p, bundle, version, display, quiet)
        base = self.unc(p["path"])
        text = self._read_yml(p)
        text = self._yml_set(text, "bundleID", bundle)
        info_rel = self._yml_get(text, "infoPath") or "Info.plist"
        ip = base / info_rel
        if version or display or self.v_noenc.get() or ip.exists():
            text = self._yml_set(text, "infoPath", info_rel)
            try:
                info = plistlib.loads(ip.read_bytes()) if ip.exists() else {}
            except Exception:
                info = {}
            for k, v in (("CFBundleShortVersionString", version), ("CFBundleDisplayName", display)):
                if v:
                    info[k] = v
                else:
                    info.pop(k, None)
            if self.v_noenc.get():
                info["ITSAppUsesNonExemptEncryption"] = False
            else:
                info.pop("ITSAppUsesNonExemptEncryption", None)
            ip.write_bytes(plistlib.dumps(info))
        (base / "xtool.yml").write_text(text, encoding="utf-8", newline="\n")
        return self._saved(p, bundle, quiet)

    def _saved(self, p, bundle, quiet):
        p["bundle"] = bundle
        s = self.tree.selection()[0]
        self.tree.item(s, values=("Flutter" if p.get("kind") == "flutter" else "Swift", bundle, p["path"]))
        if not quiet:
            self.logln(f"Saved: {p['name']} ({bundle})", "ok")
        return True

    # ------------------------------------------------------------ build number
    BUILD_MODES = {"date": "date (auto)", "pubspec": "pubspec", "manual": "manual"}
    BUILD_RE = r"\d+(\.\d+){0,2}"
    PUBSPEC_VERSION_RE = r"^version:[ \t]*([^\s+#]+)(?:\+(\S+))?"

    def _build_mode_of(self, p):
        """(mode, manual value) of a project; Flutter defaults to pubspec, Swift to date."""
        o = self.cfg.get("build_opts", {}).get(p["path"], {})
        mode = o.get("mode") or ("pubspec" if p.get("kind") == "flutter" else "date")
        if mode == "pubspec" and p.get("kind") != "flutter":
            mode = "date"
        return mode, o.get("value", "")

    def _pubspec_build(self, p):
        """The +N of pubspec.yaml's version line ("" when absent or unreadable)."""
        try:
            m = re.search(self.PUBSPEC_VERSION_RE, (self.unc(p["path"]) / "pubspec.yaml").read_text(encoding="utf-8"), re.M)
        except OSError:
            return ""
        return (m.group(2) or "") if m else ""

    def _set_pubspec_build(self, p, number):
        pf = self.unc(p["path"]) / "pubspec.yaml"
        pub = pf.read_text(encoding="utf-8")
        m = re.search(self.PUBSPEC_VERSION_RE, pub, re.M)
        if not m:
            raise OSError("pubspec.yaml has no “version:” line")
        pf.write_text(pub[:m.start()] + f"version: {m.group(1)}+{number}" + pub[m.end():], encoding="utf-8", newline="\n")

    def _load_build_opts(self, p):
        modes = ["date", "pubspec", "manual"] if p.get("kind") == "flutter" else ["date", "manual"]
        self.build_mode_cb.configure(values=[self.BUILD_MODES[m] for m in modes])
        mode, value = self._build_mode_of(p)
        self.v_build_mode.set(self.BUILD_MODES[mode])
        self._build_mode_changed(value)

    def _build_mode_changed(self, value=None):
        p = self.current(quiet=True)
        if not p:
            return
        mode = next(k for k, v in self.BUILD_MODES.items() if v == self.v_build_mode.get())
        if mode == "date":
            self.v_build_val.set("set at upload")
            self.build_entry.configure(state="disabled")
            self.build_plus.configure(state="disabled")
        elif mode == "pubspec":
            self.v_build_val.set(self._pubspec_build(p) or "none")
            self.build_entry.configure(state="readonly")
            self.build_plus.configure(state="normal")
        else:
            if value is None:  # switched to manual: start from the current pubspec number or the stored one
                value = self._build_mode_of(p)[1] or self._pubspec_build(p) or "1"
            self.v_build_val.set(value)
            self.build_entry.configure(state="normal")
            self.build_plus.configure(state="normal")

    def _save_build_opts(self, p):
        mode = next(k for k, v in self.BUILD_MODES.items() if v == self.v_build_mode.get())
        value = self.v_build_val.get().strip()
        if mode == "manual" and not re.fullmatch(self.BUILD_RE, value):
            messagebox.showerror(APP_TITLE, "Build number: 1, 7 or 1.0.3 (up to three numbers separated by dots).")
            return False
        if mode == "pubspec" and not re.fullmatch(self.BUILD_RE, self._pubspec_build(p)):
            messagebox.showerror(APP_TITLE, "pubspec.yaml has no valid build number: its “version:” line needs +N, "
                                            "for example version: 1.0.0+1. Press “+1” to set one.")
            return False
        o = self.cfg.setdefault("build_opts", {}).setdefault(p["path"], {})
        o["mode"] = mode
        if mode == "manual":
            o["value"] = value
        save_cfg(self.cfg)
        return True

    @staticmethod
    def _plus_one(number):
        parts = (number or "0").split(".")
        parts[-1] = str(int(parts[-1]) + 1)
        return ".".join(parts)

    def _build_plus(self, p=None, quiet=False):
        """Raise the build number by 1: pubspec mode writes pubspec.yaml, manual mode the stored value."""
        p = p or self.current(quiet=True)
        if not p:
            return
        mode, value = self._build_mode_of(p) if quiet else (
            next(k for k, v in self.BUILD_MODES.items() if v == self.v_build_mode.get()), self.v_build_val.get().strip())
        try:
            if mode == "pubspec":
                old = self._pubspec_build(p)
                new = self._plus_one(old if re.fullmatch(self.BUILD_RE, old) else "0")
                self._set_pubspec_build(p, new)
            elif mode == "manual":
                if not re.fullmatch(self.BUILD_RE, value):
                    value = "0"
                new = self._plus_one(value)
                self.cfg.setdefault("build_opts", {}).setdefault(p["path"], {}).update(mode="manual", value=new)
                save_cfg(self.cfg)
            else:
                return
        except OSError as e:
            if not quiet:
                messagebox.showerror(APP_TITLE, f"Build number: {e}")
            return
        if self.current(quiet=True) is p:
            self.v_build_val.set(new)
        self.logln(f"{p['name']}: next build number is {new}" + (" (pubspec.yaml)" if mode == "pubspec" else ""), "ok")

    def _build_number_sh(self, p, upload):
        """bash that exports BUILD_NUMBER for this project's mode, and before an upload stops when App Store
        Connect already has that build for the same version (Apple would refuse it after the whole build).
        Validate keeps the project's own number in date mode, as before."""
        mode, value = self._build_mode_of(p)
        q = shlex.quote
        if mode == "date":
            if not upload:
                return ""
            s = 'export BUILD_NUMBER=$(date -u +%Y%m%d%H%M)\n'
        elif mode == "pubspec":
            s = (f'export BUILD_NUMBER=$(sed -n "s/^version:[[:space:]]*[^+[:space:]#]*+\\([0-9][0-9.]*\\).*/\\1/p" '
                 f'{q(p["path"])}/pubspec.yaml | head -1)\n'
                 '[ -n "$BUILD_NUMBER" ] || { echo "FAIL: pubspec.yaml has no build number (version: 1.0.0+N)"; exit 1; }\n')
        else:
            s = f'export BUILD_NUMBER={q(value)}\n'
        s += f'echo "Build number: $BUILD_NUMBER ({self.BUILD_MODES[mode]})"\n'
        if upload and mode != "date":
            check = r'''(cd "$REPO/tools" && "$PY" - BUNDLE VERSION "$BUILD_NUMBER" <<'PYEOF'
import sys, asc
bid, ver, num = sys.argv[1:4]
apps = [a for a in asc.call("GET", f"/v1/apps?filter[bundleId]={bid}")["data"] if a["attributes"]["bundleId"] == bid]
if apps:
    r = asc.call("GET", f"/v1/builds?filter[app]={apps[0]['id']}&filter[version]={num}&include=preReleaseVersion&limit=50")
    vers = {i["attributes"]["version"] for i in r.get("included", []) if i["type"] == "preReleaseVersions"}
    if r["data"] and (not ver or ver in vers):
        hint = ""
        if ver:
            same = asc.call("GET", f"/v1/builds?filter[app]={apps[0]['id']}&filter[preReleaseVersion.version]={ver}"
                                   "&sort=-uploadedDate&limit=200")["data"]
            nums = [b["attributes"]["version"] for b in same]
            key = lambda n: [int(x) if x.isdigit() else 0 for x in n.split(".")]
            if nums:
                top = max(nums, key=key)
                parts = top.split(".")
                parts[-1] = str(int(parts[-1]) + 1) if parts[-1].isdigit() else parts[-1]
                hint = f" The highest uploaded build of {ver} is {top}: use {'.'.join(parts)}."
        print(f"FAIL: build {num} of version {ver or ', '.join(sorted(vers))} is already in App Store Connect: "
              f"Apple refuses a repeated build number.{hint} Set it next to Build (+1) and try again.")
        sys.exit(1)
print(f"Build {num} is not in App Store Connect yet: OK")
PYEOF
) || exit 1
'''
            s += check.replace("BUNDLE", q(p["bundle"]), 1).replace("VERSION", q(self.v_version.get().strip()), 1)
        return s

    def _save_flutter_opts(self, p):
        flavor = self.v_flavor.get().strip()
        if flavor and not re.fullmatch(r"[A-Za-z0-9_-]+", flavor):
            messagebox.showerror(APP_TITLE, "Flavor: Latin letters, digits, _ and -.")
            return False
        for label, var in (("iPhone", self.v_def_dev), ("App Store", self.v_def_store)):
            for item in var.get().split():
                if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*=\S*", item):
                    messagebox.showerror(APP_TITLE, f"dart-define ({label}): “{item}” must be KEY=VALUE, "
                                                    "space-separated, with no spaces inside a value.")
                    return False
        self.cfg.setdefault("flutter_opts", {})[p["path"]] = {
            "flavor": flavor, "defines_dev": " ".join(self.v_def_dev.get().split()),
            "defines_store": " ".join(self.v_def_store.get().split())}
        save_cfg(self.cfg)
        return True

    def _flutter_build(self, p, store, install=False):
        """bash command for flutter/build.sh with this project's flavor and dart-defines."""
        opts = self.cfg.get("flutter_opts", {}).get(p["path"], {})
        env = f"FLAVOR={shlex.quote(opts['flavor'])} " if opts.get("flavor") else ""
        defines = opts.get("defines_store" if store else "defines_dev", "").split()
        args = " ".join(shlex.quote(d) for d in defines)
        return (FLUTTER_WRAP + XIB_SKIP + f"omarchy_skip_xibs {shlex.quote(p['path'])} || exit 1\n"
                + f'{env}"$REPO/flutter/build.sh"' + (" --install" if install else "")
                + f" {shlex.quote(p['path'])}" + (f" {args}" if args else ""))

    def open_build_dir(self):
        p = self.current()
        if not p:
            return
        rel = "build/ios-linux" if p.get("kind") == "flutter" else "xtool"
        d = self.unc(p["path"]) / rel.replace("/", "\\")
        if not d.exists():
            messagebox.showinfo(APP_TITLE, f"No builds yet ({rel}/ appears after the first build).")
            return
        os.startfile(str(d))

    def save_log(self):
        fn = filedialog.asksaveasfilename(title="Save log", defaultextension=".txt",
                                          initialfile=time.strftime("omarchy-log-%Y%m%d-%H%M%S.txt"),
                                          filetypes=[("Text", "*.txt")])
        if fn:
            Path(fn).write_text(self.log.get("1.0", "end"), encoding="utf-8")
            self.logln(f"Log saved: {fn}", "ok")

    # Flutter project settings live in pubspec.yaml, ios/Runner/Info.plist and the Xcode project.
    def _load_flutter_form(self, p, base):
        self.v_bundle.set(p["bundle"])
        try:
            pub = (base / "pubspec.yaml").read_text(encoding="utf-8")
        except OSError:
            pub = ""
        m = re.search(r"^version:\s*([^\s+#]+)", pub, re.M)
        self.v_version.set(m.group(1) if m else "")
        try:
            info = plistlib.loads((base / FL_INFO.replace("/", "\\")).read_bytes())
        except Exception:
            info = {}
        disp = info.get("CFBundleDisplayName", "")
        self.v_display.set("" if disp.startswith("$(") else disp)
        self.v_noenc.set(info.get("ITSAppUsesNonExemptEncryption") is False)

    def _save_flutter_form(self, p, bundle, version, display, quiet):
        base = self.unc(p["path"])
        try:
            if bundle != p["bundle"] and p["bundle"]:
                pbx = base / FL_PBX.replace("/", "\\")
                t = pbx.read_text(encoding="utf-8")
                t2 = re.sub(rf"(PRODUCT_BUNDLE_IDENTIFIER = \"?){re.escape(p['bundle'])}(\"?;)",
                            lambda m: m.group(1) + bundle + m.group(2), t)
                if t2 == t:
                    messagebox.showerror(APP_TITLE, "PRODUCT_BUNDLE_IDENTIFIER not found in project.pbxproj.")
                    return False
                pbx.write_text(t2, encoding="utf-8", newline="\n")
            if version:
                pf = base / "pubspec.yaml"
                pub = pf.read_text(encoding="utf-8")
                m = re.search(r"^version:\s*[^\s+#]+(\+\d+)?", pub, re.M)
                build_no = (m.group(1) or "") if m else "+1"
                line = f"version: {version}{build_no}"
                pub = (pub[:m.start()] + line + pub[m.end():]) if m else pub.rstrip("\n") + "\n" + line + "\n"
                pf.write_text(pub, encoding="utf-8", newline="\n")
            ip = base / FL_INFO.replace("/", "\\")
            info = plistlib.loads(ip.read_bytes())
            before = dict(info)
            if display:
                info["CFBundleDisplayName"] = display
            if self.v_noenc.get():
                info["ITSAppUsesNonExemptEncryption"] = False
            else:
                info.pop("ITSAppUsesNonExemptEncryption", None)
            if info != before:
                ip.write_bytes(plistlib.dumps(info))
        except OSError as e:
            messagebox.showerror(APP_TITLE, f"Write error: {e}")
            return False
        return self._saved(p, bundle, quiet)

    def set_icon(self):
        p = self.current()
        if not p:
            return
        fn = filedialog.askopenfilename(title="Icon 1024×1024 PNG", filetypes=[("PNG", "*.png")])
        if not fn:
            return
        data = Path(fn).read_bytes()
        try:
            w, h, *_ = png_header(data)
        except ValueError as e:
            messagebox.showerror(APP_TITLE, str(e))
            return
        if (w, h) != (1024, 1024):
            messagebox.showerror(APP_TITLE, f"It must be exactly 1024×1024; this file is {w}×{h}.")
            return
        rel_set = FL_ICONSET if p.get("kind") == "flutter" else ICONSET_REL
        dest = self.unc(p["path"]) / rel_set.replace("/", "\\")
        self.logln("Icon: processing…")

        def work():
            try:
                out, flattened = png_flatten(data)
                dest.mkdir(parents=True, exist_ok=True)
                for old in dest.glob("*.png"):  # a single 1024 icon replaces the old size list
                    old.unlink()
                (dest / "AppIcon-1024.png").write_bytes(out)
                (dest / "Contents.json").write_text(json.dumps({
                    "images": [{"filename": "AppIcon-1024.png", "idiom": "universal",
                                "platform": "ios", "size": "1024x1024"}],
                    "info": {"author": "xcode", "version": 1}}, indent=2), encoding="utf-8", newline="\n")
                self.logln(f"Icon set: {rel_set}" +
                           (" (transparency removed: the App Store rejects it)" if flattened else ""), "ok")
                self.post("call", self._show_icon, p, dest)
            except Exception as e:
                self.logln(f"Icon: error: {e}", "err")
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------ new project
    def new_project_dialog(self):
        if not self.guard() or not self.home:
            return
        win = tk.Toplevel(self.root)
        win.title("New project")
        win.transient(self.root)
        win.resizable(False, False)
        mode = tk.StringVar(value="flutter")
        v_name, v_bundle, v_url, v_src = tk.StringVar(), tk.StringVar(), tk.StringVar(), tk.StringVar()
        modes = [("flutter", "Flutter (iOS + Android)", "flutter create: a new Flutter project"),
                 ("swift", "Native Swift / SwiftUI (xtool)", "xtool new: a new SwiftUI project"),
                 ("git", "Clone from GitHub / git", "git clone from https://github.com/… or git@…"),
                 ("copy", "Copy from a folder (Windows or WSL)",
                  "Copy an existing project into WSL. Building from a Windows drive (/mnt/…) is slow, so it is copied; "
                  "build, .dart_tool, .build and Pods are skipped.")]
        mf = ttk.LabelFrame(win, text="What to do")
        mf.grid(row=0, column=0, columnspan=3, sticky="we", padx=10, pady=(10, 6))
        for val, text, tip in modes:
            rb = ttk.Radiobutton(mf, text=text, value=val, variable=mode)
            rb.pack(anchor="w", padx=8, pady=2)
            Tooltip(rb, tip)
        rows = {}

        def row(r, label, var, browse=None):
            lab = ttk.Label(win, text=label)
            lab.grid(row=r, column=0, sticky="w", padx=10, pady=3)
            e = ttk.Entry(win, textvariable=var, width=52)
            e.grid(row=r, column=1, sticky="we", padx=4, pady=3)
            b = None
            if browse:
                b = ttk.Button(win, text="Browse…", command=browse)
                b.grid(row=r, column=2, padx=(0, 10))
            rows[label] = (lab, e, b)

        def browse_src():
            d = filedialog.askdirectory(parent=win, title="Project folder")
            if d:
                v_src.set(d.replace("/", "\\"))
        row(1, "Git URL", v_url)
        row(2, "Source folder", v_src, browse_src)
        row(3, "Folder / project name", v_name)
        row(4, "Bundle ID", v_bundle)
        hint = ttk.Label(win, style="Hint.TLabel", wraplength=520, justify="left")
        hint.grid(row=5, column=0, columnspan=3, sticky="w", padx=10, pady=4)

        def autoname(*_):
            m = mode.get()
            src = v_url.get().strip() if m == "git" else v_src.get().strip() if m == "copy" else ""
            if src:
                base = re.split(r"[\\/:]", src.rstrip("/\\"))[-1]
                v_name.set(re.sub(r"\.git$", "", base))

        def bundle_default(*_):
            n = v_name.get().strip()
            if mode.get() in ("flutter", "swift") and n and (not v_bundle.get() or v_bundle.get().startswith("com.example.")):
                camel = re.sub(r"_([a-z0-9])", lambda m: m.group(1).upper(), n)
                v_bundle.set(f"com.example.{camel}")

        def on_mode(*_):
            m = mode.get()
            show = {"Git URL": m == "git", "Source folder": m == "copy",
                    "Folder / project name": True, "Bundle ID": m in ("flutter", "swift")}
            for label, (lab, e, b) in rows.items():
                st = "normal" if show[label] else "disabled"
                e.configure(state=st)
                if b:
                    b.configure(state=st)
            hint.configure(text={
                "flutter": "Name: lowercase Latin letters, digits and _ (for example my_app). The Bundle ID can be changed later.",
                "swift": "Name: Latin letters and digits, starting with a letter (for example MyApp).",
                "git": "The project is cloned into the projects folder. A Flutter project (with an ios folder) or an xtool project works.",
                "copy": "Pick a folder on a Windows drive (D:\\…) or in WSL (\\\\wsl.localhost\\…).",
            }[m] + f"\nDestination: {self.cfg['projects_root']}/<name> in WSL.")
            autoname()
        mode.trace_add("write", on_mode)
        v_url.trace_add("write", autoname)
        v_src.trace_add("write", autoname)
        v_name.trace_add("write", bundle_default)
        on_mode()

        def ok():
            if self._create_project(mode.get(), v_name.get().strip(), v_bundle.get().strip(),
                                    v_url.get().strip(), v_src.get().strip(), win):
                win.destroy()
        bf = ttk.Frame(win)
        bf.grid(row=6, column=0, columnspan=3, sticky="e", padx=10, pady=(4, 10))
        ttk.Button(bf, text="Create", command=ok).pack(side="left", padx=6)
        ttk.Button(bf, text="Cancel", command=win.destroy).pack(side="left")
        win.grab_set()

    def _create_project(self, mode, name, bundle, url, src, win):
        err = lambda m: messagebox.showerror(APP_TITLE, m, parent=win) or False  # noqa: E731
        q = shlex.quote
        root = shpath(self.cfg["projects_root"])
        if mode == "flutter":
            if not self.status.get("flutter"):
                return err("No ~/flutter in WSL.")
            if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
                return err("Flutter project name: lowercase Latin letters, digits and _, starting with a letter.")
        elif mode == "swift":
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name):
                return err("Name: Latin letters, digits and _, starting with a letter.")
        elif not re.fullmatch(r"[A-Za-z0-9._-]+", name or ""):
            return err("Folder name: Latin letters, digits, . _ -")
        if mode in ("flutter", "swift") and not re.fullmatch(BUNDLE_RE, bundle):
            return err("Bundle ID like com.company.app.")
        head = f'cd {root} || exit 1\n[ -e {q(name)} ] && {{ echo "FAIL: folder {name} already exists"; exit 1; }}\n'
        if mode == "flutter":
            org = bundle.rsplit(".", 1)[0]
            body = f'''
flutter create --platforms ios,android --org {q(org)} --project-name {q(name)} {q(name)} </dev/null || exit 1
old=$(python3 "$REPO/flutter/tools/xcode_settings.py" {q(name)}/ios Release PRODUCT_BUNDLE_IDENTIFIER | head -1)
if [ -n "$old" ] && [ "$old" != {q(bundle)} ]; then
  sed -i "s/PRODUCT_BUNDLE_IDENTIFIER = ${{old//./\\\\.}};/PRODUCT_BUNDLE_IDENTIFIER = {bundle};/" {q(name)}/ios/Runner.xcodeproj/project.pbxproj
fi
cd {q(name)}
'''
        elif mode == "swift":
            body = f'''
xtool new {q(name)} --skip-setup </dev/null || exit 1
sed -i 's/^bundleID:.*/bundleID: {bundle}/' {q(name)}/xtool.yml
cd {q(name)}
'''
        elif mode == "git":
            if not re.match(r"^(https?://|git@|ssh://)\S+$", url):
                return err("A URL like https://github.com/user/repo.git")
            body = f'''
GIT_TERMINAL_PROMPT=0 git -c http.version=HTTP/1.1 clone --progress {q(url)} {q(name)} </dev/null || {{
  echo "FAIL: git clone failed. For a private repository, set up an ssh key or gh auth login in WSL."; exit 1; }}
cd {q(name)}
'''
        else:
            try:
                lsrc = win_to_linux(src, self.cfg["distro"])
            except ValueError as e:
                return err(f"Source folder: {e}")
            body = f'''
[ -d {q(lsrc)} ] || {{ echo "FAIL: no folder {lsrc}"; exit 1; }}
mkdir -p {q(name)}
echo "Copying {lsrc} …"
rsync -a --exclude=build/ --exclude=.dart_tool/ --exclude=.build/ --exclude=/xtool/ \\
  --exclude=Pods/ --exclude=.gradle/ --exclude=node_modules/ {q(lsrc)}/ {q(name)}/ || exit 1
cd {q(name)}
echo "Copied: $(du -sh . | cut -f1)"
'''
        script = head + body + 'echo "Created: $(pwd)"\n' + DETECT_SCRIPT
        dest = f"{self.home}/{name}" if self.cfg["projects_root"] == "~" else None

        def done(rc, lines):
            self.refresh_projects_then(dest)
        self.run_job(f"New project {name}", script, on_done=done)
        return True

    def refresh_projects_then(self, select_path):
        if select_path:
            self.cfg["last_project"] = select_path
        self.refresh_projects()

    def open_vscode(self):
        p = self.current()
        if not p:
            return
        code = shutil.which("code")
        if not code:
            messagebox.showerror(APP_TITLE, "VS Code (the code command) was not found.")
            return
        subprocess.Popen(f'"{code}" --remote wsl+{self.cfg["distro"]} "{p["path"]}"', shell=True, creationflags=NOWIN)

    def open_explorer(self):
        p = self.current()
        if p:
            os.startfile(str(self.unc(p["path"])))

    # ------------------------------------------------------------ build / run / upload
    def _asc_env(self):
        return (f"export ASC_KEY_ID={shlex.quote(self.v_key_id.get().strip())} "
                f"ASC_ISSUER_ID={shlex.quote(self.v_issuer.get().strip())} "
                f"ASC_KEY_PATH={shpath(self.v_key_path.get().strip())}\n")

    def _project_prep(self):
        if not self.guard(heavy=True):
            return None
        p = self.current()
        if not p or not self.save_project_form(quiet=True):
            return None
        return p

    def _flutter_ready(self):
        if self.status.get("flutter_ios"):
            return True
        messagebox.showerror(APP_TITLE, "Flutter for iOS is not set up: it needs ~/flutter in WSL and “Set up Flutter”.")
        return False

    def run_on_device(self):
        p = self._project_prep()
        if not p:
            return
        if p.get("kind") == "flutter" and not self._flutter_ready():
            return
        if p.get("kind") == "flutter":
            script = self._flutter_build(p, store=False, install=True)
        else:
            script = f'cd {shlex.quote(p["path"])} && "$REPO/device-run.sh"'
        if self.v_runlog.get():
            script += (" && {\n" + self._app_snippet(p) + 'echo "== $EXE log from the iPhone (until “Stop”) =="\n'
                       '"$PMD3" syslog live -pn "$EXE"\n}')
        self._with_iphone(f"Run {p['name']} on iPhone", script)

    def _with_iphone(self, title, script):
        """Attach the iPhone (Windows side, usbipd), then run the job."""
        self.set_busy(True, "Connecting iPhone")

        def work():
            ok = self.ensure_iphone()
            self.post("call", self.set_busy, False)
            if ok:
                self.post("call", self.run_job, title, script)
        threading.Thread(target=work, daemon=True).start()

    def _app_snippet(self, p):
        """bash: APP = the last built .app of the project, EXE = its executable name."""
        q = shlex.quote(p["path"])
        if p.get("kind") == "flutter":
            find_app, fallback = f'APP={q}/build/ios-linux/Payload/Runner.app; [ -d "$APP" ] || APP=', "Runner"
        else:
            find_app, fallback = f'APP=$(ls -dt {q}/xtool/*.app 2>/dev/null | head -1)', p["name"]
        return (find_app + "\nEXE=\n"
                '[ -n "$APP" ] && [ -f "$APP/Info.plist" ] && EXE=$("$PY" -c \'import plistlib,sys; '
                'print(plistlib.load(open(sys.argv[1],"rb")).get("CFBundleExecutable",""))\' "$APP/Info.plist")\n'
                f'[ -n "$EXE" ] || EXE={shlex.quote(fallback)}\n')

    def app_log(self):
        if not self.guard():
            return
        p = self.current()
        if not p:
            return
        script = self._app_snippet(p) + ('echo "== $EXE log from the iPhone. Start the app on the phone; '
                                         'press “Stop” to end it =="\n"$PMD3" syslog live -pn "$EXE"')
        self._with_iphone(f"{p['name']} log from iPhone", script)

    def crash_reports(self):
        if not self.guard():
            return
        p = self.current()
        if not p:
            return
        script = self._app_snippet(p) + f'''
out={shlex.quote(p["path"])}/crash-$(date +%Y%m%d-%H%M%S)
mkdir -p "$out"
echo "== $EXE crash reports from the iPhone"
"$PMD3" crash pull "$out" -m "^$EXE" || exit 1
n=$(find "$out" -name '*.ips' | wc -l)
if [ "$n" = 0 ]; then echo "No $EXE crash reports on the phone."; rm -rf "$out"; exit 0; fi
bins=()
if [ -n "$APP" ]; then
  for f in "$APP/$EXE" "$APP"/Frameworks/*.framework/*; do
    [ -f "$f" ] && file -b "$f" | grep -q Mach-O && bins+=(--binary "$f")
  done
else echo "(no built .app: addresses stay without function names)"; fi
find "$out" -name '*.ips' | sort | while read -r f; do
  echo "━━ $(basename "$f")"
  python3 "$REPO/tools/ips-symbolicate.py" "$f" "${{bins[@]}}" | head -150
done
echo "Reports: $n. Files: $out"
'''
        self._with_iphone(f"{p['name']} crash reports", script)

    # ------------------------------------------------------------ App Store Connect builds
    def refresh_builds(self):
        p = self.current(quiet=True)
        if not p:
            self.builds_label.configure(text="Select a project on the “Projects” tab.")
            return
        if not self._asc_ready():
            return
        self.builds_label.configure(text=f"{p['bundle']}: asking App Store Connect…")

        def work():
            rc, out = self._fetch_builds(p)
            self.post("call", self._fill_builds, p, rc, out)
        threading.Thread(target=work, daemon=True).start()

    def _fetch_builds(self, p):
        """Worker thread: App Store Connect builds of the project, newest first, as BUILDS_PY prints them."""
        script = self._asc_env() + f'cd "$REPO/tools" && "$PY" - {shlex.quote(p["bundle"])} <<\'PYEOF\'\n{BUILDS_PY}\nPYEOF\n'
        return self.wsl_quiet(script, timeout=120)

    def _fill_builds(self, p, rc, out):
        self.builds.delete(*self.builds.get_children())
        if "NOAPP" in out:
            self.builds_label.configure(text=f"{p['bundle']}: no app record in App Store Connect: "
                                             "create it on the website (Apps → + → New App).", style="Bad.TLabel")
            return
        rows = [l.split("|")[1:] for l in out.splitlines() if l.startswith("B|")]
        if rc != 0 and not rows:
            self.builds_label.configure(text="Error: " + (out.strip().splitlines() or ["?"])[-1][:200], style="Bad.TLabel")
            return
        hint = ""
        for ver, build, date, proc, tf, expired in rows:
            tf_ru = "expired" if expired else STATE_RU.get(tf, tf.lower().replace("_", " "))
            self.builds.insert("", "end", text=ver, values=(build, date, STATE_RU.get(proc, proc), tf_ru))
            if tf == "MISSING_EXPORT_COMPLIANCE":
                hint = "  Tip: turn on “No custom encryption” in the project settings so later builds don't " \
                       "wait for this answer; answer it on the website for this one."
        self.builds_label.configure(text=f"{p['bundle']}: {len(rows)} builds" + hint, style="Hint.TLabel")

    def publish_dialog(self):
        """Pick an uploaded, processed build from App Store Connect (not a local .ipa, which “Validate” overwrites)."""
        p = self.current()
        if not p or not self.guard() or not self._asc_ready():
            return
        self.logln(f"Prepare for review: asking App Store Connect for the {p['bundle']} builds…")

        def work():
            rc, out = self._fetch_builds(p)
            self.post("call", self._publish_dialog2, p, rc, out)
        threading.Thread(target=work, daemon=True).start()

    def _publish_dialog2(self, p, rc, out):
        self._fill_builds(p, rc, out)
        if "NOAPP" in out:
            messagebox.showerror(APP_TITLE, f"App Store Connect has no app {p['bundle']}.")
            return
        rows = [l.split("|")[1:] for l in out.splitlines() if l.startswith("B|")]
        ready = [r for r in rows if r[3] == "VALID" and not r[5]]
        if not ready:
            busy = [r for r in rows if r[3] == "PROCESSING"]
            messagebox.showinfo(APP_TITLE, (
                "No ready builds: " + ("Apple is still processing the upload (5–30 minutes), try again later."
                                          if busy else "run “Distribute: TestFlight” first.")))
            return
        win = tk.Toplevel(self.root)
        win.title(f"Prepare for review — {p['name']}")
        win.transient(self.root)
        ttk.Label(win, wraplength=540, justify="left", text=(
            "Creates (or finds) the App Store version, attaches the chosen build and fills in “What's New” "
            "in every store language.\nDoes NOT submit for review: that is “Add for Review” on the website.")).pack(
            fill="x", padx=10, pady=(10, 6))
        ttk.Label(win, text="Build (uploaded and processed by Apple, newest first):").pack(anchor="w", padx=10)
        labels = [f"version {v} · build {b} · uploaded {d} UTC" for v, b, d, *_ in ready]
        v_build = tk.StringVar(value=labels[0])
        ttk.Combobox(win, textvariable=v_build, values=labels, state="readonly", width=60).pack(
            fill="x", padx=10, pady=(2, 8))
        ttk.Label(win, text="What's New in this version:").pack(anchor="w", padx=10)
        txt = tk.Text(win, height=7, width=64, wrap="word")
        txt.pack(fill="both", expand=True, padx=10)

        def go():
            notes = txt.get("1.0", "end").strip()
            if not notes:
                messagebox.showerror(APP_TITLE, "Write what's new.", parent=win)
                return
            ver, build = ready[labels.index(v_build.get())][:2]
            win.destroy()
            data = json.dumps([{"language": "en-US", "text": notes}], ensure_ascii=False)
            q = shlex.quote
            # asc.py publish reads only CFBundleIdentifier / ShortVersionString / Version from its target's
            # Info.plist: give it exactly the chosen App Store Connect build.
            script = self._asc_env() + f'''
d=$(mktemp -d); notes=$(mktemp)
"$PY" - "$d" {q(p["bundle"])} {q(ver)} {q(build)} <<'PYEOF'
import plistlib, sys
d, bid, ver, num = sys.argv[1:5]
plistlib.dump({{"CFBundleIdentifier": bid, "CFBundleShortVersionString": ver, "CFBundleVersion": num}},
              open(d + "/Info.plist", "wb"))
PYEOF
printf '%s' {q(data)} > "$notes"
"$PY" "$REPO/tools/asc.py" publish "$d" "$notes"; rc=$?; rm -rf "$d" "$notes"; exit $rc
'''
            self.run_job(f"Prepare {p['name']} {ver} ({build}) for review", script,
                         on_done=lambda rc, l: self.refresh_builds())
        bf = ttk.Frame(win)
        bf.pack(fill="x", padx=10, pady=10)
        ttk.Button(bf, text="Prepare", command=go).pack(side="right")
        ttk.Button(bf, text="Cancel", command=win.destroy).pack(side="right", padx=6)
        win.grab_set()

    def build_check(self):
        p = self._project_prep()
        if not p:
            return
        if self.icon_img is None and not self.v_icon.get().endswith("(Icon Composer)"):
            self.logln("Note: the project has no icon, so the 4 icon checks will fail and the App Store would reject "
                       "this build. Add one with “Icon 1024×1024 PNG…”.", "err")
        if p.get("kind") == "flutter":
            if not self._flutter_ready():
                return
            d = shlex.quote(p["path"])
            script = f'unset ASC_KEY_ID\n{self._build_number_sh(p, upload=False)}{self._flutter_build(p, store=True)} && "$REPO/flutter/ship.sh" {d}'
        else:
            script = f'unset ASC_KEY_ID\n{self._build_number_sh(p, upload=False)}cd {shlex.quote(p["path"])} && "$REPO/ship.sh"'
        self.run_job(f"Validate {p['name']} (offline)", script)

    def _asc_ready(self):
        if not (self.v_key_id.get().strip() and self.v_issuer.get().strip() and self.v_key_path.get().strip()):
            messagebox.showerror(APP_TITLE, "Fill in the App Store Connect tab: Key ID, Issuer ID and .p8.")
            return False
        return True

    def _store_ready(self, p, need_record=True):
        """Checks shared by Distribute and Export (App Store Connect signing)."""
        if not self._asc_ready():
            return False
        if p.get("kind") == "flutter" and not self._flutter_ready():
            return False
        if need_record and p["bundle"].startswith("com.example."):
            messagebox.showerror(APP_TITLE, "Bundle ID is com.example.*: set your own, the same as the App Store Connect record.")
            return False
        if self.icon_img is None and not self.v_icon.get().endswith("(Icon Composer)") and \
                not messagebox.askyesno(APP_TITLE, "No icon found: Apple will reject the build. Continue anyway?"):
            return False
        return True

    def _upload_script(self, p):
        """bash: build, sign with the Apple Distribution identity and upload. BUILD_NUMBER is set here (the
        project's build number mode) and known to the steps that follow."""
        s = self._asc_env() + self._build_number_sh(p, upload=True)
        if p.get("kind") == "flutter":
            return s + f'{self._flutter_build(p, store=True)} && "$REPO/flutter/ship.sh" --upload {shlex.quote(p["path"])}'
        return s + f'cd {shlex.quote(p["path"])} && "$REPO/ship.sh" --upload'

    def upload(self):
        """Distribute: TestFlight (Xcode: Distribute App → App Store Connect)."""
        p = self._project_prep()
        if not p or not self._store_ready(p):
            return
        if not messagebox.askyesno(APP_TITLE, (
                f"Distribute: TestFlight — {p['name']} ({p['bundle']})\n\n"
                "Build, sign with your certificate and upload to App Store Connect. After Apple's processing "
                "(5–30 minutes) the build shows up in TestFlight. It is not submitted for review.")):
            return

        def done(rc, lines):
            if rc == 0:
                self.logln("Build uploaded. Apple processes it in 5–30 minutes: see its status on the "
                           "App Store Connect tab, “Builds”.", "ok")
                self._build_plus(p, quiet=True)
                self.refresh_builds()
        self.run_job(f"Distribute {p['name']}: TestFlight", self._upload_script(p), on_done=done)

    def distribute_appstore(self):
        """Distribute: App Store — upload, wait for Apple's processing, then version + build + What's New."""
        p = self._project_prep()
        if not p or not self._store_ready(p):
            return
        ver = self.v_version.get().strip() or "from the project"
        win = tk.Toplevel(self.root)
        win.title(f"Distribute: App Store — {p['name']}")
        win.transient(self.root)
        ttk.Label(win, wraplength=540, justify="left", text=(
            f"{p['bundle']}, version {ver}.\n\n"
            "1. Build, sign and upload (as Distribute: TestFlight).\n"
            "2. Wait until Apple processes the build (usually 5–30 minutes, the app waits up to an hour; you can "
            "close the window, the task keeps running).\n"
            "3. Create or find the App Store version, attach this build, fill in “What's New”.\n\n"
            "The app does NOT submit for review: on the website, check the version page and press "
            "“Add for Review”.\n\nWhat's New in this version:")).pack(fill="x", padx=10, pady=(10, 4))
        txt = tk.Text(win, height=6, width=64, wrap="word")
        txt.pack(fill="both", expand=True, padx=10)

        def go():
            notes = txt.get("1.0", "end").strip()
            if not notes:
                messagebox.showerror(APP_TITLE, "Write what's new.", parent=win)
                return
            win.destroy()
            data = json.dumps([{"language": "en-US", "text": notes}], ensure_ascii=False)
            q = shlex.quote
            script = self._upload_script(p) + " || exit 1\n" + f'''
echo "== Waiting for App Store Connect to process build $BUILD_NUMBER…"
ver=$(cd "$REPO/tools" && "$PY" - {q(p["bundle"])} "$BUILD_NUMBER" <<'PYEOF'
import sys, time, asc
bid, num = sys.argv[1], sys.argv[2]
app = asc.call("GET", f"/v1/apps?filter[bundleId]={{bid}}")["data"][0]["id"]
last = None
for _ in range(80):
    r = asc.call("GET", f"/v1/builds?filter[app]={{app}}&filter[version]={{num}}&include=preReleaseVersion")
    if r["data"]:
        b = r["data"][0]
        st = b["attributes"]["processingState"]
        if st != last:
            print("Apple processing:", st, file=sys.stderr, flush=True)
            last = st
        if st == "VALID":
            inc = {{i["id"]: i["attributes"] for i in r.get("included", [])}}
            print(inc[b["relationships"]["preReleaseVersion"]["data"]["id"]]["version"])
            sys.exit(0)
        if st in ("INVALID", "FAILED"):
            print("FAIL: Apple rejected the build: the reason is in Apple's email and on the website (TestFlight)", file=sys.stderr)
            sys.exit(1)
    elif last is None:
        print("the build is not in App Store Connect yet", file=sys.stderr, flush=True)
        last = "none"
    time.sleep(45)
print("FAIL: Apple did not process the build within an hour: later, use “Prepare for review…”", file=sys.stderr)
sys.exit(1)
PYEOF
) || exit 1
echo "== Version $ver, build $BUILD_NUMBER is ready: preparing it for review"
d=$(mktemp -d); notes=$(mktemp)
"$PY" -c 'import plistlib,sys; plistlib.dump({{"CFBundleIdentifier":sys.argv[2],"CFBundleShortVersionString":sys.argv[3],"CFBundleVersion":sys.argv[4]}}, open(sys.argv[1]+"/Info.plist","wb"))' "$d" {q(p["bundle"])} "$ver" "$BUILD_NUMBER"
printf '%s' {q(data)} > "$notes"
"$PY" "$REPO/tools/asc.py" publish "$d" "$notes"; rc=$?; rm -rf "$d" "$notes"; exit $rc
'''

            def done(rc, lines):
                if rc == 0:
                    self.logln("Done: the version is filled in and the build attached. On the App Store Connect website, "
                               "check the version page (screenshots, description) and press “Add for Review”.", "ok")
                if rc == 0 or any("Waiting for App Store Connect to process" in l for l in lines):
                    self._build_plus(p, quiet=True)  # uploaded: that number is taken even if a later step failed
                self.refresh_builds()
            self.run_job(f"Distribute {p['name']}: App Store", script, on_done=done, collect=True)
        bf = ttk.Frame(win)
        bf.pack(fill="x", padx=10, pady=10)
        ttk.Button(bf, text="Start", command=go).pack(side="right")
        ttk.Button(bf, text="Cancel", command=win.destroy).pack(side="right", padx=6)
        win.grab_set()

    def export_dialog(self):
        """Export .ipa (Xcode: Distribute App → Custom → Export): App Store Connect or Development signing."""
        p = self._project_prep()
        if not p or not self._asc_ready():
            return
        if p.get("kind") == "flutter" and not self._flutter_ready():
            return
        win = tk.Toplevel(self.root)
        win.title(f"Export .ipa — {p['name']}")
        win.transient(self.root)
        method = tk.StringVar(value="appstore")
        mf = ttk.LabelFrame(win, text="Method (as in Xcode)")
        mf.pack(fill="x", padx=10, pady=(10, 6))
        for val, text, tip in (
                ("appstore", "App Store Connect — Apple Distribution signing",
                 "To upload to App Store Connect another way (Transporter on a Mac, another computer). "
                 "Such an .ipa cannot be installed on an iPhone."),
                ("dev", "Development — for your registered iPhones",
                 "Developer signing: installs on the iPhones registered in your developer account "
                 "(all enabled team devices). The app creates the certificate and profile itself.")):
            rb = ttk.Radiobutton(mf, text=text, value=val, variable=method)
            rb.pack(anchor="w", padx=8, pady=2)
            Tooltip(rb, tip)
        ttk.Label(win, wraplength=520, style="Hint.TLabel", justify="left", text=(
            "omarchy-apple-dev does not support Ad Hoc (Release Testing) or Enterprise.")).pack(fill="x", padx=10)
        df = ttk.Frame(win)
        df.pack(fill="x", padx=10, pady=8)
        ttk.Label(df, text="Save to:").pack(side="left")
        v_dest = tk.StringVar(value=self.cfg.get("export_dir") or str(Path.home() / "Downloads"))
        ttk.Entry(df, textvariable=v_dest, width=44).pack(side="left", padx=6)
        ttk.Button(df, text="Browse…", command=lambda: (lambda d: d and v_dest.set(d.replace("/", "\\")))(
            filedialog.askdirectory(parent=win, initialdir=v_dest.get()))).pack(side="left")

        def go():
            try:
                dest = win_to_linux(v_dest.get(), self.cfg["distro"])
            except ValueError as e:
                messagebox.showerror(APP_TITLE, str(e), parent=win)
                return
            m = method.get()
            self.cfg["export_dir"] = v_dest.get()
            save_cfg(self.cfg)
            win.destroy()
            self._export(p, m, dest, v_dest.get())
        bf = ttk.Frame(win)
        bf.pack(fill="x", padx=10, pady=(0, 10))
        ttk.Button(bf, text="Export", command=go).pack(side="right")
        ttk.Button(bf, text="Cancel", command=win.destroy).pack(side="right", padx=6)
        win.grab_set()

    def _export(self, p, method, dest, dest_win):
        q = shlex.quote
        path = q(p["path"])
        bn = self._build_number_sh(p, upload=False)
        s = self._asc_env() + (bn or 'export BUILD_NUMBER=$(date -u +%Y%m%d%H%M)\n')
        if method == "appstore":
            if p.get("kind") == "flutter":
                s += f'{self._flutter_build(p, store=True)} && "$REPO/flutter/ship.sh" {path} || exit 1\n'
                s += f'IPA={path}/build/ios-linux/Runner-store.ipa\n'
            else:
                s += f'cd {path} && "$REPO/ship.sh" || exit 1\nIPA=$(ls -t {path}/xtool/*.ipa | head -1)\n'
            kind = "appstore"
        else:
            if p.get("kind") == "flutter":
                s += f'{self._flutter_build(p, store=False)} || exit 1\nAPP={path}/build/ios-linux/Payload/Runner.app\n'
            else:
                s += (f'cd {path} && "$REPO/ship.sh" --device || exit 1\n'
                      f'APP=$(ls -dt {path}/xtool/*.app | head -1)\n')
            s += r'''
ids=$("$PY" -c 'import plistlib,sys,glob
app=sys.argv[1]
for d in [app]+sorted(glob.glob(app+"/PlugIns/*.appex")):
    print(plistlib.load(open(d+"/Info.plist","rb"))["CFBundleIdentifier"])' "$APP") || exit 1
echo "== Development profiles for: $ids"
"$PY" "$REPO/tools/provision-dev.py" --bundle-id $ids || exit 1
IPA=$(mktemp -d)/app-dev.ipa
"$REPO/tools/sign-dev.sh" "$APP" "$IPA" || exit 1
'''
            kind = "development"
        s += f'''
[ -f "$IPA" ] || {{ echo "FAIL: no .ipa was produced"; exit 1; }}
mkdir -p {q(dest)}
out={q(dest)}/{q(p["name"])}-$BUILD_NUMBER-{kind}.ipa
cp "$IPA" "$out" && echo "Saved: $out"
'''

        def done(rc, lines):
            if rc == 0:
                self.logln(f"Export done: {dest_win}", "ok")
                try:
                    os.startfile(dest_win)
                except OSError:
                    pass
        self.run_job(f"Export {p['name']} .ipa ({'App Store Connect' if method == 'appstore' else 'Development'})",
                     s, on_done=done)

    # ------------------------------------------------------------ ASC settings
    def pick_p8(self):
        if not self.home:
            return
        fn = filedialog.askopenfilename(title="App Store Connect key", filetypes=[("API key", "*.p8")])
        if not fn:
            return
        src = Path(fn)
        m = re.match(r"AuthKey_([A-Z0-9]{10})\.p8$", src.name)
        if m:
            self.v_key_id.set(m.group(1))
        key_id = self.v_key_id.get().strip() or src.stem
        rel = f"~/.appstoreconnect/private_keys/AuthKey_{key_id}.p8"
        dest = self.unc(rel)
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(src.read_bytes())
        except OSError as e:
            messagebox.showerror(APP_TITLE, f"Could not copy into WSL: {e}")
            return
        self.wsl_quiet('chmod 700 "$HOME/.appstoreconnect" "$HOME/.appstoreconnect/private_keys"; '
                       f'chmod 600 {shpath(rel)}', timeout=30)
        self.v_key_path.set(rel)
        self.save_asc()
        self.logln(f"Key copied into WSL: {rel}", "ok")

    def fill_from_auth(self):
        if self.status.get("auth_key"):
            self.v_key_id.set(self.status["auth_key"])
            self.v_issuer.set(self.status.get("auth_issuer", ""))
        else:
            messagebox.showinfo(APP_TITLE, "xtool auth did not sign in with an API key: enter the IDs by hand.")

    def save_asc(self):
        self.cfg.update(asc_key_id=self.v_key_id.get().strip(), asc_issuer_id=self.v_issuer.get().strip(),
                        asc_key_path=self.v_key_path.get().strip())
        save_cfg(self.cfg)

    def check_asc(self):
        if not self.guard() or not self._asc_ready():
            return
        self.save_asc()
        p = self.current(quiet=True)
        script = self._asc_env() + r'''
[ -f "$ASC_KEY_PATH" ] || { echo "FAIL: no file $ASC_KEY_PATH"; exit 1; }
cd "$REPO/tools" && "$PY" - <<'PYEOF'
import asc
d = asc.call("GET", "/v1/apps?limit=200")["data"]
print("The key works. Apps in App Store Connect:", len(d))
for a in d:
    print("APP", a["attributes"]["bundleId"], "-", a["attributes"]["name"])
PYEOF
'''

        def done(rc, lines):
            if rc != 0 or not p:
                return
            ids = {l.split()[1] for l in lines if l.startswith("APP ")}
            if p["bundle"] in ids:
                self.logln(f"{p['bundle']} has an app record: ready to upload.", "ok")
            else:
                self.logln(f"No app record for {p['bundle']}. Create it: App Store Connect → Apps → + → New App, "
                           "same Bundle ID.", "err")
                if messagebox.askyesno(APP_TITLE, f"No app record for {p['bundle']}. Open App Store Connect?"):
                    webbrowser.open(ASC_URL)
        self.run_job("Test App Store Connect key", script, on_done=done, collect=True)

    # ------------------------------------------------------------ settings
    def browse_wsl_dir(self, var):
        start = self.unc(var.get() or "~") if self.home else Path("\\\\wsl.localhost\\" + self.cfg["distro"])
        d = filedialog.askdirectory(title="Folder in WSL", initialdir=str(start if start.exists() else self.unc("~")))
        if not d:
            return
        try:
            lp = win_to_linux(d, self.v_distro.get().strip() or self.cfg["distro"])
        except ValueError as e:
            messagebox.showerror(APP_TITLE, str(e))
            return
        if lp.startswith("/mnt/"):
            if not messagebox.askyesno(APP_TITLE, "This is a folder on a Windows drive: building from there is slow and can "
                                                  "break on file permissions. Use it anyway?"):
                return
        if self.home and (lp == self.home or lp.startswith(self.home + "/")):
            lp = "~" + lp[len(self.home):]
        if var is self.v_repo and not (self.unc(lp) / "ship.sh").exists():
            if not messagebox.askyesno(APP_TITLE, f"{lp} has no ship.sh: is this really omarchy-apple-dev?"):
                return
        var.set(lp)

    def save_settings(self):
        changed = self.v_distro.get().strip() != self.cfg["distro"]
        self.cfg.update(distro=self.v_distro.get().strip() or "archlinux", user=self.v_user.get().strip(),
                        repo=self.v_repo.get().strip() or "~/omarchy-apple-dev",
                        projects_root=self.v_proot.get().strip() or "~")
        save_cfg(self.cfg)
        if changed:
            self.home = None
            self.start_keepalive()
        self.logln("Settings saved.", "ok")
        self.refresh_status()
        if not changed:
            self.refresh_projects()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
