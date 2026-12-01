"""App Store Connect tab: builds list, prepare for review, API key."""
import json
import re
import shlex
import threading
import webbrowser
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from ogui.config import APP_TITLE, ASC_URL, save_cfg
from ogui.helpers import shpath
from ogui.scripts import BUILDS_PY, STATE_RU


class AppStoreMixin:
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
        threading.Thread(target=self.wsl_quiet, daemon=True, args=(
            'chmod 700 "$HOME/.appstoreconnect" "$HOME/.appstoreconnect/private_keys"; '
            f'chmod 600 {shpath(rel)}',), kwargs={"timeout": 30}).start()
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
