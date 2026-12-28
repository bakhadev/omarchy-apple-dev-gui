"""What this app expects from the omarchy-apple-dev checkout in WSL, and whether it is still there.

The app builds nothing itself: it runs the scripts of omarchy-apple-dev by name, passes them flags and environment
variables, and reads their output. A `git pull` of that repository can rename a script, drop a flag or change
tools/asc.py, and nothing here would notice until a build fails halfway. So the Status panel checks the contract
after every refresh (COMPAT_SCRIPT, read by compat_status), and the commit this app version was checked with is
recorded (UPSTREAM_TESTED): the panel says when the checkout is newer, and Maintenance can return to it."""

# The omarchy-apple-dev commit this app version was checked with: `git rev-parse HEAD` in the checkout a release
# was tested against (last: Validate of a Flutter app with 19 plugins, 49/49 checks). Bump it with a release after
# testing against a newer checkout. "version" is the nearest tag, with the commits past it when there are any.
UPSTREAM_TESTED = {"commit": "4ca7ba1f0f0cc955daad5d37a82d9b48bdf52b55", "date": "2026-12-24", "version": "v0.4.10+44"}

# Every file of the checkout the app runs or imports (tests/test_compat.py keeps this list and the code in step).
# *.sh are run directly and must be executable; the rest are given to an interpreter.
UPSTREAM_FILES = (
    "ship.sh",                          # build, sign, package (and --device for a development build)
    "install-toolchain.sh",             # Update all, Repair (--repair)
    "device-run.sh",                    # Run on iPhone (Swift)
    "flutter/ship.sh",                  # Flutter store build
    "flutter/build.sh",                 # Flutter device build (--install, $FLUTTER)
    "flutter/setup.sh",                 # Set up Flutter
    "flutter/tools/xcode_settings.py",  # <dir>/ios Release PRODUCT_BUNDLE_IDENTIFIER
    "tools/asc.py",                     # App Store Connect: publish, and asc.call/asc.upload imported by scripts.UPLOAD_PY
    "tools/provision-dev.py",           # Export .ipa (Development): --bundle-id
    "tools/sign-dev.sh",                # Export .ipa (Development): APP.app OUT.ipa
    "tools/ips-symbolicate.py",         # Crash reports
    "tools/xcodeproj2xtool.py",         # named in the message for an Xcode project
)

# Flags and arguments the app passes; each must still be mentioned in the script's text (its usage or its parser).
UPSTREAM_FLAGS = (
    ("ship.sh", "--device"),
    ("ship.sh", "--simulator"),         # Run on Simulator
    ("ship.sh", "--upload"),            # the app relies on the build without it making no upload
    ("flutter/ship.sh", "--upload"),
    ("flutter/build.sh", "--install"),
    ("tools/provision-dev.py", "--bundle-id"),
)

# Of these, the ones only an optional feature needs: a checkout without them gets a note, not a red line.
OPTIONAL_FLAGS = {"ship.sh:--simulator": "Run on Simulator needs omarchy-apple-dev v0.4.8 or newer for Swift projects"}

# Run in $REPO/tools with the pymobiledevice3 venv's python: what scripts.UPLOAD_PY hooks into asc.py.
# Prints one line: "ok", "warn: …" (the upload still works, the app loses something) or "fail: …".
ASC_CHECK_PY = r'''
import inspect, sys
try:
    import asc
except BaseException as e:  # SystemExit too: asc.die() at import
    print(f"fail: tools/asc.py does not import ({str(e).strip() or type(e).__name__})"); sys.exit(0)
fail, warn = [], []
for name in ("API", "call", "upload"):
    if not hasattr(asc, name):
        fail.append(f"asc.{name} is gone")
if hasattr(asc, "call"):
    try:
        params = list(inspect.signature(asc.call).parameters)
        if params[:2] != ["method", "path"] or len(params) < 3:
            fail.append("asc.call(" + ", ".join(params) + ") changed")
    except (TypeError, ValueError):
        pass
if hasattr(asc, "upload"):
    try:
        if "urlopen" not in inspect.getsource(asc.upload):
            warn.append("asc.upload no longer uses urllib: no upload progress or retry")
    except (OSError, TypeError):
        pass
print("fail: " + "; ".join(fail + warn) if fail else "warn: " + "; ".join(warn) if warn else "ok")
'''


def _flag_checks():
    return "\n".join(f'[ -f "$REPO/{f}" ] && ! grep -qF -- {flag!r} "$REPO/{f}" && flags="$flags {f}:{flag}"'
                     for f, flag in UPSTREAM_FLAGS)


# Appended to scripts.STATUS_SCRIPT. Lines: compat_missing (files), compat_flags (file:flag), compat_asc (see
# ASC_CHECK_PY), repo_head, repo_rel (same|newer|older|unknown, against UPSTREAM_TESTED), repo_dirty (changed files).
COMPAT_SCRIPT = r'''
missing=""; flags=""
for f in ''' + " ".join(UPSTREAM_FILES) + r'''; do
  case "$f" in
    *.sh) [ -x "$REPO/$f" ] || missing="$missing $f" ;;
    *) [ -f "$REPO/$f" ] || missing="$missing $f" ;;
  esac
done
echo "compat_missing=${missing# }"
''' + _flag_checks() + r'''
echo "compat_flags=${flags# }"
if [ -x "$PY" ] && [ -f "$REPO/tools/asc.py" ]; then
  echo "compat_asc=$(cd "$REPO/tools" && timeout 30 "$PY" - <<'ASCCHECK' 2>&1 | tail -1
''' + ASC_CHECK_PY + r'''
ASCCHECK
)"
else
  echo "compat_asc=fail: no pymobiledevice3 venv ($PY): run install-toolchain"
fi
T=''' + UPSTREAM_TESTED["commit"] + r'''
if [ -d "$REPO/.git" ]; then
  h=$(git -C "$REPO" rev-parse HEAD 2>/dev/null)
  echo "repo_head=$h"
  if [ "$h" = "$T" ]; then echo repo_rel=same
  elif git -C "$REPO" merge-base --is-ancestor "$T" "$h" 2>/dev/null; then echo repo_rel=newer
  elif git -C "$REPO" merge-base --is-ancestor "$h" "$T" 2>/dev/null; then echo repo_rel=older
  else echo repo_rel=unknown; fi
  echo "repo_dirty=$(git -C "$REPO" status --porcelain --untracked-files=no 2>/dev/null | grep -c .)"
fi
'''


def compat_status(st):
    """(ok, text) for the Compatibility line of the Status panel from the parsed status output. ok: True fine,
    None a note, False a build is likely to fail."""
    if not st.get("repo_ok"):
        return None, "—"
    missing = st.get("compat_missing", "").split()
    flags = st.get("compat_flags", "").split()
    asc = st.get("compat_asc", "").strip()
    if missing:
        return False, "missing: " + ", ".join(missing)
    gone = [f for f in flags if f not in OPTIONAL_FLAGS]
    if gone:
        return False, "flag gone: " + ", ".join(gone)
    if asc.startswith("fail:"):
        return False, asc[5:].strip()
    if asc.startswith("warn:"):
        return None, asc[5:].strip()
    if asc != "ok":
        return None, "asc.py check gave no answer" if not asc else asc
    if flags:
        return None, "; ".join(OPTIONAL_FLAGS[f] for f in flags)
    return True, "scripts, flags and asc.py as expected"


def repo_status(st, tested=UPSTREAM_TESTED):
    """(ok, text) for the omarchy-apple-dev line: version, new commits on the server, position against the
    checked commit, local changes."""
    if not st.get("repo_ok"):
        return False, None  # the caller knows the folder to name
    if not st.get("repo"):
        return None, "found (not a git repository)"
    notes = []
    behind = st.get("behind", "")
    if behind and behind != "0":
        notes.append(f"{behind} new commits")
    rel = st.get("repo_rel", "")
    short = tested["commit"][:7]
    if rel == "newer":
        notes.append(f"newer than checked ({short})")
    elif rel == "older":
        notes.append(f"older than checked ({short})")
    elif rel == "unknown":
        notes.append(f"not on the checked line ({short})")
    dirty = st.get("repo_dirty", "")
    if dirty and dirty != "0":
        notes.append(f"{dirty} locally changed files")
    if notes:
        return None, f"{st['repo']} · " + ", ".join(notes)
    return True, f"{st['repo']} · up to date"
