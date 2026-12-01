"""The menu bar: every command of the window in one place, with keyboard shortcuts."""
import webbrowser

import tkinter as tk
from tkinter import messagebox

from ogui.config import APP_TITLE, APP_VERSION, GUI_DIR, REPO_URL

# Shortcut letters and the key Tk reports for them on a Russian keyboard layout
CYRILLIC = {"n": "Cyrillic_te", "s": "Cyrillic_yeru", "q": "Cyrillic_shorti", "f": "Cyrillic_a"}


class MenuMixin:
    # ------------------------------------------------------------ menu bar
    def _build_menu(self):
        self.menu_actions = []  # (menu, label): disabled while a task runs, like the action buttons
        bar = tk.Menu(self.root, tearoff=False)
        self.root.configure(menu=bar)

        def menu(label):
            m = tk.Menu(bar, tearoff=False)
            bar.add_cascade(label=label, menu=m, underline=0)
            return m

        def item(m, label, cmd, key=None, action=False):
            m.add_command(label=label, command=cmd, accelerator=key or "")
            if action:
                self.menu_actions.append((m, label))

        def project_cmd(fn):
            """A command on the selected project's dict (current() explains when none is selected)."""
            return lambda: (lambda p: p and fn(p))(self.current())

        m = menu("File")
        item(m, "New project…", self.new_project_dialog, "Ctrl+N", action=True)
        item(m, "Save project settings", self.save_project_form, "Ctrl+S")
        m.add_separator()
        item(m, "Open project folder", self.open_explorer)
        item(m, "Open build folder", self.open_build_dir)
        item(m, "Open in VS Code", self.open_vscode)
        m.add_separator()
        item(m, "Save log…", self.save_log)
        item(m, "Clear log", self.clear_log)
        m.add_separator()
        item(m, "Exit", self.on_close, "Ctrl+Q")

        m = menu("Project")
        item(m, "▶ Run on iPhone", self.run_on_device, action=True)
        item(m, "✓ Validate (offline)", self.build_check, action=True)
        item(m, "Export .ipa…", self.export_dialog, action=True)
        m.add_separator()
        item(m, "⬆ Distribute: TestFlight", self.upload, action=True)
        item(m, "⬆ Distribute: App Store", self.distribute_appstore, action=True)
        item(m, "Prepare for review…", self.publish_dialog, action=True)
        m.add_separator()
        item(m, "App log", self.app_log, action=True)
        item(m, "Crash reports", self.crash_reports, action=True)
        m.add_separator()
        item(m, "App icon 1024×1024 PNG…", self.set_icon)
        item(m, "Git history", project_cmd(lambda p: self.show_git_history(p["path"], p["name"])))
        item(m, "Refresh project list", self.refresh_projects)

        m = menu("Tools")
        item(m, "Connect iPhone", self.attach_iphone_btn, action=True)
        item(m, "Refresh status", self.refresh_status, "F5")
        m.add_separator()
        item(m, "App Store Connect: test key", self.check_asc, action=True)
        item(m, "App Store Connect: refresh builds", self.refresh_builds)
        m.add_separator()
        item(m, "Update all…", self.update_all, action=True)
        item(m, "Repair (--repair)", self.repair, action=True)
        item(m, "Set up Flutter…", self.flutter_setup, action=True)
        item(m, "omarchy-apple-dev history", lambda: self.show_git_history(self.cfg["repo"], "omarchy-apple-dev"))
        m.add_separator()
        item(m, "Settings", lambda: self.nb.select(self.settings_tab))

        m = menu("View")
        item(m, "Find in log…", self.open_log_search, "Ctrl+F")
        m.add_checkbutton(label="Errors only", variable=self.v_errors_only, command=self._apply_log_filter)
        item(m, "Task history", self.show_task_history)
        item(m, "Status details", self.toggle_details)
        m.add_separator()
        for i, (text, tab) in enumerate((("Projects", self.projects_tab), ("App Store Connect", self.asc_tab),
                                         ("Maintenance", self.service_tab), ("Settings", self.settings_tab))):
            item(m, text, lambda t=tab: self.nb.select(t), f"Ctrl+{i + 1}")
            self._bind_key(f"<Control-Key-{i + 1}>", lambda t=tab: self.nb.select(t))

        m = menu("Help")
        item(m, "Guide: what each button does", lambda: webbrowser.open(REPO_URL + "#guide-what-each-button-does"), "F1")
        item(m, "What's new (releases)", lambda: webbrowser.open(REPO_URL + "/releases"))
        item(m, "Check for updates", lambda: self.check_updates(force=True))
        m.add_separator()
        item(m, "Project page", lambda: webbrowser.open(REPO_URL))
        item(m, "Report a problem", lambda: webbrowser.open(REPO_URL + "/issues"))
        item(m, "App history", lambda: self.show_git_history(str(GUI_DIR), APP_TITLE, local=True))
        m.add_separator()
        item(m, f"About {APP_TITLE}", self.show_about)

        self._bind_key("n", self.new_project_dialog)
        self._bind_key("s", self.save_project_form)
        self._bind_key("q", self.on_close)
        self._bind_key("<F5>", self.refresh_status)
        self._bind_key("<F1>", lambda: webbrowser.open(REPO_URL + "#guide-what-each-button-does"))

    def _bind_key(self, key, cmd):
        """Ctrl+<letter> on any keyboard layout (and its Shift form), or a full event sequence as is."""
        if len(key) == 1:
            seqs = [f"<Control-Key-{key}>", f"<Control-Key-{key.upper()}>"]
            if key in CYRILLIC:
                name = CYRILLIC[key].split("_", 1)[1]  # Cyrillic_te -> te; its capital is Cyrillic_TE
                seqs += [f"<Control-Key-Cyrillic_{name}>", f"<Control-Key-Cyrillic_{name.upper()}>"]
        else:
            seqs = [key]
        for seq in seqs:
            self.root.bind(seq, lambda e: (cmd(), "break")[1])

    def _menu_busy(self, busy):
        for m, label in getattr(self, "menu_actions", []):
            m.entryconfigure(label, state="disabled" if busy else "normal")

    def show_about(self):
        build = f"\nBuild: {self.build_id}" if self.build_id and self.build_id != f"v{APP_VERSION}" else ""
        messagebox.showinfo(f"About {APP_TITLE}", (
            f"{APP_TITLE} {APP_VERSION}{build}\n\n"
            "A Windows GUI for omarchy-apple-dev, which builds iOS apps on Linux (in WSL).\n"
            "Unofficial: not affiliated with omarchy-apple-dev or Apple.\n\n"
            f"{REPO_URL}\nMIT License"))
