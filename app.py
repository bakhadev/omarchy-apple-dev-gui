# Omarchy Apple Dev GUI — an unofficial Windows GUI for omarchy-apple-dev running in WSL.
# https://github.com/bakhadev/omarchy-apple-dev-gui  (MIT License)
# This file is loaded at runtime by OmarchyAppleDevGUI.exe (launcher.py) when it sits next to the exe:
# edit it or `git pull` and restart the exe; no rebuild needed. The exe also carries a bundled copy.
# All build/sign/upload logic stays in the omarchy-apple-dev scripts inside WSL.
import sys
from pathlib import Path

# launcher.py runs this file with runpy, which does not put its folder on sys.path: add it so the
# ogui package next to it is imported (and not an older copy bundled in the exe).
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ctypes
import queue
import subprocess
import threading
import traceback
import webbrowser

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from ogui import config
from ogui.compat import UPSTREAM_TESTED
from ogui.config import APP_TITLE, APP_VERSION, ASC_URL, GUI_DIR, NOWIN, REPO_URL, load_cfg, save_cfg
from ogui.helpers import LogText, Tooltip, linux_to_win, run_quiet, set_window_icon, shpath, win_to_linux
from ogui.scripts import PRELUDE
from ogui.jobs import JobsMixin
from ogui.status import StatusMixin
from ogui.maintenance import MaintenanceMixin
from ogui.projects import ProjectsMixin
from ogui.new_project import NewProjectMixin
from ogui.distribute import DistributeMixin
from ogui.simulator import SimulatorMixin
from ogui.appstore import AppStoreMixin
from ogui.updates import UpdatesMixin
from ogui.logview import LogViewMixin
from ogui.history import HistoryMixin
from ogui.shortcuts import ShortcutsMixin
from ogui.progress import ProgressMixin


# ---------------------------------------------------------------- the app
class App(JobsMixin, StatusMixin, MaintenanceMixin, ProjectsMixin, NewProjectMixin,
          DistributeMixin, SimulatorMixin, AppStoreMixin, UpdatesMixin, LogViewMixin,
          HistoryMixin, ShortcutsMixin, ProgressMixin):
    def __init__(self, root):
        self.root = root
        self.cfg = load_cfg()
        self.q = queue.Queue()
        self.job = None          # the current WSL job (dict, see JobsMixin.run_job)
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
        # Sizes are in 96-DPI pixels: scale them to the screen (see enable_dpi_awareness) and keep the window on it.
        k = max(1.0, root.winfo_fpixels("1i") / 96)
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        root.geometry(f"{min(int(1150 * k), sw - 40)}x{min(int(880 * k), sh - 80)}+20+10")
        root.minsize(min(int(950 * k), sw - 40), min(int(640 * k), sh - 80))
        root.report_callback_exception = self._on_tk_error
        set_window_icon(root, GUI_DIR / "assets" / "icon.ico")  # title bar, taskbar and every dialog
        threading.excepthook = self._on_thread_error
        self._build_ui()
        self._bind_shortcuts()
        if config.CFG_LOAD_ERROR:
            self.logln(config.CFG_LOAD_ERROR, "err")
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(100, self._pump)
        self.start_keepalive()
        self.refresh_status()
        root.after(4000, self.check_updates)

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
        st.configure("Link.TLabel", foreground="#0550ae")
        self.action_buttons = []

        top = ttk.LabelFrame(self.root, text="Status")
        top.pack(fill="x", padx=8, pady=(8, 4))
        self.st_labels = {}
        items = [("wsl", "WSL", "WSL distro and user that hold omarchy-apple-dev"),
                 ("swift", "Swift", "Swift compiler (swift-bin package)"),
                 ("xtool", "xtool", "xtool, the Xcode replacement: build, sign, install"),
                 ("sdk", "iOS SDK", "iOS SDK from Xcode, registered with Swift"),
                 ("usbmuxd", "usbmuxd-wsl", "Patched usbmuxd: without it, installing on an iPhone over usbipd fails with muxError"),
                 ("patches", "Swift patches", "CopyStrings encoding defaults in Swift Build's xcspecs (needed for localized .strings). "
                                    "A swift-bin reinstall removes them: use Repair"),
                 ("auth", "Apple sign-in", "xtool auth: Apple Developer sign-in (needed to install on a phone)"),
                 ("repo", "omarchy-apple-dev", "Version of the scripts repository, how many commits came out since, and whether "
                                              "it is the commit this app was checked with (Maintenance → Roll back)"),
                 ("compat", "Compatibility", "Whether the omarchy-apple-dev scripts, flags and tools/asc.py internals this app "
                                           "relies on are still there. Red after an update of omarchy-apple-dev means a build "
                                           "or upload is likely to fail: Maintenance → “Roll back omarchy-apple-dev”"),
                 ("iphone", "iPhone", "Whether WSL sees the phone"),
                 ("flutter", "Flutter for iOS", "Flutter in WSL (~/flutter) and whether its iOS compiler is built (setup.sh)"),
                 ("sim", "Simulator", "Optional: the iOS Simulator in WSL through x86Sim (Maintenance → “Set up Simulator…”)"),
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

        # Bottom bar: the app's version and, when GitHub has a newer one, “Update” (UpdatesMixin)
        self._build_footer(self.root).pack(side="bottom", fill="x", padx=10, pady=(0, 6))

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
        ttk.Button(lbar, text="Clear", command=self.clear_log).pack(side="right", padx=6)
        b = ttk.Button(lbar, text="Save…", command=self.save_log)
        b.pack(side="right")
        Tooltip(b, "Save the log to a text file (for example to send it to someone)")
        b = ttk.Button(lbar, text="History…", command=self.show_task_history)
        b.pack(side="right", padx=(0, 6))
        Tooltip(b, "Earlier tasks with their result, duration and full log")
        self._build_progress(lbar, after=b)
        self._build_log_tools(lbar, logf)
        self.log = LogText(logf, height=8, font=("Consolas", 9), wrap="word")
        self.log.pack(fill="both", expand=True, padx=6, pady=6)
        self._config_log_tags()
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
        self.projects_tab = f
        left = ttk.Frame(f)
        left.pack(side="left", fill="both", expand=True, padx=6, pady=6)
        self.tree = ttk.Treeview(left, columns=("kind", "bundle", "path"), height=9, selectmode="browse")
        for col, text, w in (("#0", "Project", 140), ("kind", "Type", 60), ("bundle", "Bundle ID", 200), ("path", "Folder in WSL", 220)):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=w)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.load_project_form())
        self.tree.bind("<Button-3>", self._tree_menu)
        self.tree.tag_configure("extra", foreground="#1a5fb4")    # opened with “Open project…”
        self.tree.tag_configure("missing", foreground="#8a8a8a")  # opened, but not there now
        lb = ttk.Frame(left)
        lb.pack(fill="x", pady=(6, 0))
        self.btn(lb, "Refresh list", self.refresh_projects, "Find the projects in the projects folder again", side="left")
        self.btn(lb, "New project…", self.new_project_dialog,
                 "Create a Flutter or Swift project, clone one from GitHub or copy one from a folder", action=True,
                 side="left", padx=(6, 0))
        self.btn(lb, "Open project…", self.open_project_dialog,
                 "Add a project from any folder, in WSL or on a Windows drive (D:\\…), to the list. "
                 "It stays where it is; a folder on a Windows drive can be copied into WSL instead.",
                 side="left", padx=6)
        self.btn(lb, "Git history", lambda: self.current() and self.show_git_history(self.current()["path"], self.current()["name"]),
                 "Recent commits of the selected project; click a commit to see its changes", side="left")
        self.btn(lb, "VS Code", self.open_vscode, "Open the project in VS Code through Remote-WSL", side="left", padx=6)
        self.btn(lb, "Project folder", self.open_explorer, "Open the project folder in Explorer", side="left")
        self.btn(lb, "Terminal", self.open_terminal,
                 "Open a WSL terminal in the project folder (Windows Terminal if installed). Ctrl+T",
                 side="left", padx=(6, 0))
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
        self.btn(runrow, "▶ Run on Simulator", self.run_on_simulator,
                 "Build for the iOS Simulator, install and launch; the screen opens in the browser. Runs on x86Sim, set up "
                 "once with Maintenance → “Set up Simulator…”. Flutter apps are built in debug mode.", action=True).pack(side="left", fill="x", expand=True, padx=(6, 0))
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
        self.asc_tab = f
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
            ("Set up Simulator…", self.simulator_setup, (
                "Optional: the iOS Simulator in WSL through x86Sim, a separate program (github.com/x86sim/x86sim). "
                "Downloads iOS from Apple (~8 GB); needs 45 GB free on the drive that holds WSL.")),
            ("Roll back omarchy-apple-dev", self.rollback_upstream, (
                f"Return omarchy-apple-dev to the commit this app version was checked with ({UPSTREAM_TESTED['version']}, "
                f"{UPSTREAM_TESTED['commit'][:7]}, {UPSTREAM_TESTED['date']}) when a build or upload broke after "
                "“Update all…”. git reset --hard; refused if the repository has local changes. Swift, xtool and the SDK "
                "stay as installed. “Update all…” brings it forward again.")),
        ]
        for i, (text, cmd, desc) in enumerate(rows):
            b = ttk.Button(f, text=text, command=cmd, width=27)
            b.grid(row=i, column=0, sticky="nw", padx=8, pady=5)
            self.action_buttons.append(b)
            ttk.Label(f, text=desc, wraplength=760, justify="left", style="Hint.TLabel").grid(
                row=i, column=1, sticky="w", padx=8, pady=5)
        ttk.Separator(f).grid(row=len(rows), column=0, columnspan=2, sticky="we", padx=8, pady=6)
        h = ttk.Frame(f)
        h.grid(row=len(rows) + 1, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 8))
        self.btn(h, "Task history", self.show_task_history,
                 "The last 40 tasks: result, duration and log", side="left", padx=(0, 6))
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
        self.settings_tab = f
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
        uf = ttk.Frame(f)
        uf.grid(row=6, column=0, columnspan=3, sticky="w", padx=8, pady=(10, 0))
        self.v_update_check = tk.BooleanVar(value=self.cfg.get("update_check", True))
        cb = ttk.Checkbutton(uf, text="Check for new versions of this app once a day", variable=self.v_update_check,
                             command=lambda: (self.cfg.update(update_check=self.v_update_check.get()), save_cfg(self.cfg)))
        cb.pack(side="left")
        Tooltip(cb, "Asks GitHub for the latest release (anonymously: only the app's name and version are sent)")
        self.btn(uf, "Check now", lambda: self.check_updates(force=True), "Ask GitHub for the latest release now",
                 side="left", padx=(10, 0))
        ttk.Label(f, style="Hint.TLabel", text=(
            "Folders are paths inside WSL (~/omarchy-apple-dev, /home/user/…). If omarchy-apple-dev moved, "
            "set the new folder and press “Save”.\n"
            f"Interface: {GUI_DIR}\\app.py — changes apply on restart, no exe rebuild needed.")).grid(
            row=5, column=0, columnspan=3, sticky="w", padx=8)

    # ------------------------------------------------------------ errors
    def _on_tk_error(self, exc, val, tb):
        """An exception in a button handler or a posted call: the exe has no console, so without this it would
        vanish and the button would just seem to do nothing."""
        text = "".join(traceback.format_exception(exc, val, tb)).rstrip()
        self.logln(text, "err")
        try:
            messagebox.showerror(APP_TITLE, f"Unexpected error: {val}\n\nThe details are in the log "
                                            "(“Save…” to send them).")
        except tk.TclError:
            pass

    def _on_thread_error(self, args):
        if args.exc_type is SystemExit:
            return
        self.logln(f"Error in a background thread ({args.thread.name if args.thread else '?'}):\n" +
                   "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)).rstrip(),
                   "err")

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
                    self.log_insert(a[0], a[1])
                elif kind == "call":
                    try:
                        a[0](*a[1:])
                    except tk.TclError:
                        if not self.root.winfo_exists():
                            raise
                        self._on_tk_error(*sys.exc_info())
                    except Exception:  # one failing call must not stop the pump (and with it the log)
                        self._on_tk_error(*sys.exc_info())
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
        return Path(linux_to_win(linux_path, self.cfg["distro"]))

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
            self.progress_begin()
        else:
            self.progress_end()

    def guard(self):
        """Refuse while a task runs. Actions that also must not overlap toolchain updates in WSL are @heavy."""
        if self.busy:
            messagebox.showinfo(APP_TITLE, "Wait for the current task to finish, or stop it.")
            return False
        return True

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


def enable_dpi_awareness():
    """Without it Windows draws the window at 96 DPI and stretches the bitmap: blurry at 125–150 % scaling.
    Must run before the first window exists; Tk then scales its fonts to the real DPI."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # system DPI aware (Windows 8.1+)
    except (AttributeError, OSError):
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


def main():
    enable_dpi_awareness()
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
