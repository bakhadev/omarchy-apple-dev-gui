"""New project dialog: create, clone or copy; open in VS Code or Explorer."""
import os
import re
import shlex
import shutil
import subprocess

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from ogui.config import APP_TITLE, BUNDLE_RE, NOWIN
from ogui.helpers import Tooltip, shpath, win_to_linux
from ogui.scripts import DETECT_SCRIPT


class NewProjectMixin:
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
        # `code` is code.cmd, which cmd.exe parses: an argument with one of these characters could run another
        # command, and Python cannot quote for cmd. Project paths and distro names never need them.
        args = ["--remote", f"wsl+{self.cfg['distro']}", p["path"]]
        if any(c in a for a in args for c in '"%&|<>^!\r\n'):
            messagebox.showerror(APP_TITLE, f"VS Code: the path or distro name has a character cmd.exe would "
                                            f"misread: {p['path']}")
            return
        subprocess.Popen([code, *args], creationflags=NOWIN, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def open_explorer(self):
        p = self.current()
        if p:
            os.startfile(str(self.unc(p["path"])))
