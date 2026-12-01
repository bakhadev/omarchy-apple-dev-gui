"""Run on iPhone, app log, crash reports, Validate, Export and Distribute."""
import json
import os
import shlex
import threading
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from ogui.config import APP_TITLE, save_cfg
from ogui.helpers import Tooltip, shpath, win_to_linux
from ogui.jobs import heavy
from ogui.scripts import UPLOAD_PY


class DistributeMixin:
    # ------------------------------------------------------------ build / run / upload
    def _asc_env(self):
        return (f"export ASC_KEY_ID={shlex.quote(self.v_key_id.get().strip())} "
                f"ASC_ISSUER_ID={shlex.quote(self.v_issuer.get().strip())} "
                f"ASC_KEY_PATH={shpath(self.v_key_path.get().strip())}\n")

    def _project_prep(self):
        """Selected project, saved; the callers are @heavy, which checked WSL background tasks."""
        if not self.guard():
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

    @heavy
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

    @heavy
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
        project's build number mode) and known to the steps that follow. ship.sh runs without --upload (with
        ASC_KEY_ID set it still signs with the Apple identity) and UPLOAD_PY uploads the .ipa it wrote, with the
        same asc.upload() but printing the progress. The script ends in one && chain: callers append “|| exit 1”."""
        q = shlex.quote(p["path"])
        s = (self._asc_env() + self._build_number_sh(p, upload=True) +
             f"read -r -d '' upload_py <<'PYEOF'\n{UPLOAD_PY.strip()}\nPYEOF\nstamp=$(mktemp)\n"
             'fresh_ipa() { [ -f "$1" ] && [ "$1" -nt "$stamp" ] || '
             '{ echo "error: the build wrote no new .ipa (${1:-none found}); nothing was uploaded" >&2; return 1; }; }\n')
        if p.get("kind") == "flutter":
            build = (f'{self._flutter_build(p, store=True)} && "$REPO/flutter/ship.sh" {q} && '
                     f'ipa={q}/build/ios-linux/Runner-store.ipa && fresh_ipa "$ipa"')
        else:
            build = (f'cd {q} && "$REPO/ship.sh" && '
                     'ipa=$(find "$PWD/xtool" -maxdepth 1 -name "*.ipa" -newer "$stamp" -print -quit); fresh_ipa "$ipa"')
        return s + (f'{build} && echo "== Upload to App Store Connect ==" && '
                    '(cd "$REPO/tools" && "$PY" -c "$upload_py" "$ipa")')

    @heavy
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

    @heavy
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
echo "== Apple is processing build $BUILD_NUMBER =="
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

    @heavy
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
