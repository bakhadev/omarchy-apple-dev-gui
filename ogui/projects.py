"""Projects list and the project settings form (bundle, version, build number, icon, Flutter)."""
import json
import os
import plistlib
import re
import shlex
import threading
import time
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox

from ogui.config import APP_TITLE, BUNDLE_RE, FL_ICONSET, FL_INFO, FL_PBX, ICONSET_REL, save_cfg
from ogui.helpers import shpath
from ogui.icons import iconset_best_png, png_flatten, png_header
from ogui.scripts import FLUTTER_WRAP, PROJECT_SCAN, XIB_SKIP, parse_project_scan


class ProjectsMixin:
    # ------------------------------------------------------------ projects
    def refresh_projects(self):
        """Projects in the projects folder (3 levels down) and the folders opened with “Open project…”."""
        script = PROJECT_SCAN + f"omarchy_projects {shpath(self.cfg['projects_root'])} 3 root\n" + "".join(
            f"omarchy_projects {shpath(x)} 1 extra\n" for x in self.cfg.get("extra_projects", []))

        # Two scans can overlap (one at start, one after “Open project…”): only the newest one fills the list.
        self._scan_gen = gen = getattr(self, "_scan_gen", 0) + 1

        def work():
            rc, out = self.wsl_quiet(script, timeout=60)
            self.post("call", lambda: gen == self._scan_gen and self._fill_projects(*parse_project_scan(out)))
        threading.Thread(target=work, daemon=True).start()

    def _fill_projects(self, items, missing=(), empty=(), select_path=None):
        self.tree.delete(*self.tree.get_children())
        self.projects.clear()
        sel = None
        want = select_path or self.cfg.get("last_project")
        for tag, kind, path, bundle in sorted(items, key=lambda x: x[2].lower()):
            name = path.rstrip("/").rsplit("/", 1)[-1]
            extra = tag == "extra"
            iid = self.tree.insert("", "end", text=name, tags=("extra",) if extra else (),
                                   values=("Flutter" if kind == "flutter" else "Swift", bundle, path))
            self.projects[iid] = {"path": path, "name": name, "bundle": bundle, "kind": kind, "extra": extra}
            if path == want:
                sel = iid
        # An opened folder that is not there now (a Windows drive, a moved folder) or holds no project: kept, shown
        # grayed; the drive may be back next time. Right-click removes it.
        self.missing_rows = {}
        for state, rows in (("Not found", missing), ("No project", empty)):
            for tag, folder in rows:
                if tag == "extra":
                    name = folder.rstrip("/").rsplit("/", 1)[-1]
                    iid = self.tree.insert("", "end", text=name, tags=("missing",), values=(state, "", folder))
                    self.missing_rows[iid] = folder
        if sel or self.projects:
            sel = sel or next(iter(self.projects))
            self.tree.selection_set(sel)
            self.tree.see(sel)

    def _tree_menu(self, event):
        """Right-click on a project: open its folder; forget a project opened with “Open project…”."""
        iid = self.tree.identify_row(event.y)
        m = tk.Menu(self.tree, tearoff=False)
        if iid in getattr(self, "missing_rows", {}):
            m.add_command(label="Remove from list", command=lambda: self.forget_project(self.missing_rows[iid]))
            m.tk_popup(event.x_root, event.y_root)
            return
        if iid not in self.projects:
            return
        self.tree.selection_set(iid)
        p = self.projects[iid]
        m.add_command(label="Open in Explorer", command=self.open_explorer)
        m.add_command(label="Open in VS Code", command=self.open_vscode)
        m.add_command(label="Open terminal here", command=self.open_terminal)
        m.add_separator()
        m.add_command(label="Remove from list (files stay)", command=lambda: self.forget_project(p["path"]),
                      state="normal" if p.get("extra") else "disabled")
        m.tk_popup(event.x_root, event.y_root)

    def forget_project(self, path):
        self.cfg["extra_projects"] = [x for x in self.cfg.get("extra_projects", []) if x != path]
        if self.cfg.get("last_project") == path:
            self.cfg["last_project"] = ""
        save_cfg(self.cfg)
        self.logln(f"Removed from the list: {path} (the folder is untouched).")
        self.refresh_projects()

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
from datetime import datetime
bid, ver, num = sys.argv[1:4]
key = lambda n: [int(x) if x.isdigit() else 0 for x in n.split(".")]
apps = [a for a in asc.call("GET", f"/v1/apps?filter[bundleId]={bid}")["data"] if a["attributes"]["bundleId"] == bid]
if apps:
    app = apps[0]["id"]
    r = asc.call("GET", f"/v1/builds?filter[app]={app}&filter[version]={num}&include=preReleaseVersion&limit=50")
    vers = {i["attributes"]["version"] for i in r.get("included", []) if i["type"] == "preReleaseVersions"}
    built = bool(r["data"]) and (not ver or ver in vers)
    # Uploads Apple received but has not turned into a build yet (processing), or rejected, take their number too,
    # and a new one must be higher. AWAITING_UPLOAD never sent its file (a dropped connection): Apple lets that
    # number be used again.
    taken = [(u["attributes"].get("cfBundleVersion") or "", (u["attributes"].get("state") or {}).get("state") or "?",
              u["attributes"].get("createdDate") or "")
             for u in asc.call("GET", f"/v1/apps/{app}/buildUploads?limit=200")["data"]
             if (not ver or u["attributes"].get("cfBundleShortVersionString") == ver)
             and (u["attributes"].get("state") or {}).get("state") != "AWAITING_UPLOAD"]
    nums = [t[0] for t in taken]
    if ver:
        nums += [b["attributes"]["version"] for b in asc.call(
            "GET", f"/v1/builds?filter[app]={app}&filter[preReleaseVersion.version]={ver}&limit=200")["data"]]
    top = max(nums, key=key) if nums else ""
    if built or (top and key(num) <= key(top)):
        parts = top.split(".")
        parts[-1] = str(int(parts[-1]) + 1) if parts[-1].isdigit() else parts[-1]
        use = f" Use {'.'.join(parts)}: higher than {top}, the highest of {ver} so far." if top else ""
        same = [t for t in taken if t[0] == num]
        when = lambda d: datetime.fromisoformat(d).astimezone().strftime("%Y-%m-%d %H:%M") if d else "?"
        if built:
            why = f"build {num} of version {ver or ', '.join(sorted(vers))} is already in App Store Connect."
        elif same:
            why = (f"build {num} was uploaded at {when(same[0][2])} and Apple's state of it is {same[0][1]}"
                   + (": it will appear in App Store Connect without another upload." if same[0][1] == "PROCESSING"
                      else "."))
        else:
            why = f"Apple needs a build number higher than the last one it received ({top})."
        print(f"FAIL: {why} Apple refuses a repeated or lower build number.{use} "
              "Set it next to Build (+1) and try again.")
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
