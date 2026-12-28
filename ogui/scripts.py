"""Bash and Python snippets run inside WSL."""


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

# The CopyStrings encoding defaults install-toolchain.sh sets in Swift Build's xcspecs (Linux can only write
# binary .strings and must be told the input encoding). For a package-owned toolchain (AUR swift-bin under
# /usr/lib/swift) it only warns, the files being root's, and a swift-bin reinstall puts the stock ones back.
# `check` prints "<patched> <total>"; `apply` (as root) sets the values, the same edit as install-toolchain.sh.
# Usage: python3 - check|apply <<'PY' ... PY   (toolchain root from the swift on PATH)
XCSPEC_PY = r'''
import os, re, shutil, sys
swift = shutil.which("swift")
if not swift:
    print("0 0"); sys.exit(0)
root = re.sub(r"/usr/bin/[^/]+$", "", os.path.realpath(swift))
FIXES = (("usr/share/pm/SwiftBuild_SWBUniversalPlatform.bundle/CopyStringsFile.xcspec", "STRINGS_FILE_INPUT_ENCODING", "utf-8"),
         ("usr/share/pm/SwiftBuild_SWBCore.bundle/CoreBuildSystem.xcspec", "STRINGS_FILE_OUTPUT_ENCODING", "binary"),
         ("usr/share/pm/SwiftBuild_SWBCore.bundle/NativeBuildSystem.xcspec", "STRINGS_FILE_OUTPUT_ENCODING", "binary"))
apply = sys.argv[1:2] == ["apply"]
done = total = 0
for rel, setting, value in FIXES:
    p = os.path.join(root, rel)
    if not os.path.isfile(p):
        continue
    total += 1
    lines = open(p).read().split("\n")
    seen = wrong = 0  # a file may define the setting in several specs: each one counts
    for i, line in enumerate(lines):
        if f'Name = "{setting}";' in line or f"Name = {setting};" in line:
            for j in range(i + 1, min(i + 12, len(lines))):
                if "DefaultValue =" in lines[j]:
                    seen += 1
                    if f'"{value}";' not in lines[j]:
                        wrong += 1
                        lines[j] = re.sub(r'"[^"]*"\s*;', f'"{value}";', lines[j])
                    break
    if seen and wrong and apply:
        open(p + ".tmp", "w").write("\n".join(lines))
        os.replace(p + ".tmp", p)
        print(f"patched {rel}: {setting} = {value} ({wrong} of {seen})")
    if seen and (not wrong or apply):
        done += 1
print(f"{done} {total}") if not apply else print(f"Swift xcspec patches: {done} of {total} in place")
sys.exit(0 if done == total else 1)
'''

STATUS_SCRIPT = r'''
echo "home=$HOME"
echo "user=$(id -un)"
v=$(swift --version 2>/dev/null | head -1); echo "swift=${v#*Swift version }"
echo "xtool=$(xtool --version 2>/dev/null | awk '{print substr($3,1,10)}')"
[ -d "$HOME/.swiftpm/swift-sdks/darwin.artifactbundle" ] && echo sdk=ok || echo sdk=
echo "usbmuxd=$(pacman -Q usbmuxd-wsl 2>/dev/null | awk '{print $2}')"
echo "patches=$(python3 - check <<'XCSPEC'
''' + XCSPEC_PY + r'''
XCSPEC
)"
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

# omarchy_projects FOLDER DEPTH TAG: the projects in FOLDER, found up to DEPTH levels down, one line each:
#   P|TAG|swift|<dir>|<bundle id>   or   P|TAG|flutter|<dir>|<bundle id>   (Flutter only with ios/Runner.xcodeproj)
#   M|TAG|FOLDER   no such folder (a Windows drive not there, a folder moved)
#   N|TAG|FOLDER   the folder is there but holds no project this app can build
# find runs inside FOLDER, so a hidden folder above it (~/.work/app) does not hide its projects; hidden folders,
# build output, omarchy-apple-dev itself and the Flutter SDK below it are skipped.
PROJECT_SCAN = r'''
omarchy_projects() {
  local top=$1 base=${1%/} f d out
  [ -d "$top" ] || { echo "M|$3|$1"; return; }
  out=$(cd "$top" && find . -maxdepth "$2" \( -name xtool.yml -o -name pubspec.yaml \) -not -path '*/.*' \
      -not -path '*/build/*' -not -path '*/xtool/*' 2>/dev/null |
    while read -r f; do
      d=$(dirname "$base/${f#./}")
      case "$d/" in "$REPO"/*|"$HOME/flutter"/*) continue ;; esac
      case "$f" in
        *xtool.yml) echo "P|$3|swift|$d|$(sed -n 's/^bundleID: *//p' "$top/$f" | head -1)" ;;
        *pubspec.yaml) [ -d "$d/ios/Runner.xcodeproj" ] &&
          echo "P|$3|flutter|$d|$(python3 "$REPO/flutter/tools/xcode_settings.py" "$d/ios" Release PRODUCT_BUNDLE_IDENTIFIER 2>/dev/null | head -1)" ;;
      esac
    done)
  [ -n "$out" ] && echo "$out" || echo "N|$3|$1"
}
'''


def parse_project_scan(out):
    """omarchy_projects output -> (projects, missing, empty). projects: [(tag, kind, path, bundle)], one per path,
    the first one found winning (scan the projects folder first); missing/empty: [(tag, folder)]."""
    projects, seen, missing, empty = [], set(), [], []
    for line in out.splitlines():
        parts = line.rstrip("\r").split("|", 4)
        if parts[0] == "P" and len(parts) == 5:
            tag, kind, path, bundle = parts[1:]
            if path not in seen:
                seen.add(path)
                projects.append((tag, kind, path, bundle))
        elif parts[0] in ("M", "N") and len(parts) >= 3:
            (missing if parts[0] == "M" else empty).append((parts[1], "|".join(parts[2:])))
    return projects, missing, empty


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

# Every job directory (newest first), for the task history window. Read-only, unlike JOBS_SCAN.
# J|name|state|rc|end epoch (rc file mtime)|log size|title
JOBS_LIST = r'''
J="$HOME/''' + JOBS_DIR + r'''"
ls -1dt "$J"/*/ 2>/dev/null | while read -r d; do
  d=${d%/}; n=$(basename "$d"); t=$(head -1 "$d/title" 2>/dev/null)
  sz=$(stat -c %s "$d/log" 2>/dev/null || echo 0)
  if [ -f "$d/rc" ]; then echo "J|$n|done|$(cat "$d/rc")|$(stat -c %Y "$d/rc")|$sz|$t"
  else p=$(cat "$d/pgid" 2>/dev/null)
    if [ -n "$p" ] && kill -0 -- -"$p" 2>/dev/null; then echo "J|$n|running|||$sz|$t"
    else echo "J|$n|dead||$(stat -c %Y "$d/log" 2>/dev/null)|$sz|$t"; fi
  fi
done
'''

# Python for "$PY" -c, run in "$REPO/tools": uploads an .ipa with omarchy-apple-dev's own asc.upload() and prints
# its progress, which asc.upload() does not. Two hooks, nothing else changed: each upload part's body is sent
# through a reader that counts bytes (“upload: 41% (52.3 / 127.6 MB)”) and is sent again when the connection
# drops (Apple's upload servers reset it now and then, which failed the whole task), and asc.call() reports when
# the file is committed and how Apple's processing of it goes. Without asc.API, call or upload it fails loudly.
# asc.upload() sends the parts from up to four threads (omarchy-apple-dev #245): the counter is shared under a
# lock, and a part sent again gives back only its own bytes. tests/test_upload_py.py runs this against a fake asc.
UPLOAD_PY = r'''
import http.client, os, sys, threading, time, urllib.error, urllib.request
import asc

RETRY_WAITS = [5, 15, 30]  # seconds before each new attempt of a part whose connection dropped

ipa = sys.argv[1]
total = os.path.getsize(ipa)
sent, shown, processing = 0, [-1, 0.0], [None]
lock = threading.Lock()


def report(force=False):
    pct = 100 if not total else min(100, sent * 100 // total)
    now = time.monotonic()
    if force or (pct != shown[0] and now - shown[1] >= 0.5):
        shown[:] = [pct, now]
        print(f"upload: {pct}% ({sent / 1e6:.1f} / {total / 1e6:.1f} MB)", flush=True)


def count(n, force=False):
    global sent
    with lock:
        sent = max(0, min(total, sent + n))
        report(force)


class Counting:
    """A request body http.client reads in blocks: every block read is a block about to be sent."""
    def __init__(self, data):
        self.data, self.pos = data, 0

    def read(self, n=-1):
        n = len(self.data) - self.pos if n is None or n < 0 else n
        block = self.data[self.pos:self.pos + n]
        self.pos += len(block)
        count(len(block))
        return block


real_urlopen, real_call = urllib.request.urlopen, asc.call


def urlopen(req, *args, **kwargs):
    if not (isinstance(req, urllib.request.Request) and isinstance(req.data, bytes)
            and not req.full_url.startswith(asc.API)):  # an API call, not an upload part
        return real_urlopen(req, *args, **kwargs)
    body = req.data
    for attempt, wait in enumerate(RETRY_WAITS + [None], 1):
        counting = Counting(body)
        req.data = counting  # resets Content-length: set it again, or urllib would send it chunked
        req.add_unredirected_header("Content-length", str(len(body)))
        try:
            return real_urlopen(req, *args, **kwargs)
        except (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError, OSError) as e:
            server = isinstance(e, urllib.error.HTTPError)
            if wait is None or (server and e.code < 500):  # out of attempts, or Apple refused this part
                raise
            count(-counting.pos)  # this part is sent again from its start: take back what was counted for it
            print(f"upload: the connection dropped ({e}); sending this part again in {wait} s "
                  f"(attempt {attempt + 1} of {len(RETRY_WAITS) + 1})", flush=True)
            time.sleep(wait)


def call(method, path, body=None):
    if method == "PATCH" and path.startswith("/v1/buildUploadFiles/"):
        count(total, force=True)
    r = real_call(method, path, body)
    if method == "PATCH" and path.startswith("/v1/buildUploadFiles/"):
        print("== Apple is checking the upload ==", flush=True)
    elif method == "GET" and path.startswith("/v1/buildUploads/"):
        state = ((r.get("data") or {}).get("attributes") or {}).get("state") or {}
        if state.get("state") != processing[0]:
            processing[0] = state.get("state")
            print(f"processing: {processing[0]}", flush=True)
    return r


urllib.request.urlopen, asc.call = urlopen, call
asc.upload(ipa)
'''
