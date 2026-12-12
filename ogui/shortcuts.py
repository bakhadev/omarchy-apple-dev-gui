"""Keyboard shortcuts of the main window (the menu bar that listed them was removed in 0.1.7; see git history)."""
import webbrowser

from ogui.config import REPO_URL

# Shortcut letters and the key Tk reports for them on a Russian keyboard layout
CYRILLIC = {"n": "Cyrillic_te", "o": "Cyrillic_shcha", "s": "Cyrillic_yeru", "q": "Cyrillic_shorti", "f": "Cyrillic_a",
            "t": "Cyrillic_ie"}
GUIDE_URL = REPO_URL + "#guide-what-each-button-does"


class ShortcutsMixin:
    # ------------------------------------------------------------ keyboard shortcuts
    def _bind_shortcuts(self):
        """Ctrl+N new project, Ctrl+O open project, Ctrl+S save project settings, Ctrl+T terminal in the project folder, F5 refresh status, Ctrl+1..4 tabs, F1 guide, Ctrl+Q exit
        (Ctrl+F is the log search, in logview.py)."""
        self._bind_key("n", self.new_project_dialog)
        self._bind_key("o", self.open_project_dialog)
        self._bind_key("s", self.save_project_form)
        self._bind_key("t", self.open_terminal)
        self._bind_key("q", self.on_close)
        self._bind_key("<F5>", self.refresh_status)
        self._bind_key("<F1>", lambda: webbrowser.open(GUIDE_URL))
        for i, tab in enumerate((self.projects_tab, self.asc_tab, self.service_tab, self.settings_tab)):
            self._bind_key(f"<Control-Key-{i + 1}>", lambda t=tab: self.nb.select(t))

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
