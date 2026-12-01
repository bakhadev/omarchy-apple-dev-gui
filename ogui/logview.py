"""The log pane: search (Ctrl+F) and the “Errors only” filter."""
import tkinter as tk
from tkinter import ttk

from ogui.helpers import Tooltip

# Line tags that stay visible with “Errors only”: errors and the task headers (━━ title) that say where they came from.
KEEP_WHEN_FILTERED = ("err", "cmd")


class LogViewMixin:
    # ------------------------------------------------------------ log: insert, filter, search
    def _build_log_tools(self, lbar, logf):
        self.v_errors_only = tk.BooleanVar(value=False)
        cb = ttk.Checkbutton(lbar, text="Errors only", variable=self.v_errors_only, command=self._apply_log_filter)
        cb.pack(side="left", padx=(16, 0))
        Tooltip(cb, "Show only error lines and the task headers they belong to")
        b = ttk.Button(lbar, text="Find…", width=7, command=self.open_log_search)
        b.pack(side="left", padx=(8, 0))
        Tooltip(b, "Search the log (Ctrl+F). Enter: next, Shift+Enter: previous, Esc: close")

        sf = self.log_search = ttk.Frame(logf)
        ttk.Label(sf, text="Find:").pack(side="left")
        self.v_log_find = tk.StringVar()
        e = self.log_find_entry = ttk.Entry(sf, textvariable=self.v_log_find, width=32)
        e.pack(side="left", padx=4)
        for text, step, tip in (("▲", -1, "Previous (Shift+Enter)"), ("▼", 1, "Next (Enter)")):
            b = ttk.Button(sf, text=text, width=3, command=lambda s=step: self._log_find_step(s))
            b.pack(side="left")
            Tooltip(b, tip)
        self.log_find_count = ttk.Label(sf, style="Hint.TLabel", width=16)
        self.log_find_count.pack(side="left", padx=6)
        ttk.Button(sf, text="✕", width=3, command=self.close_log_search).pack(side="right")
        self.v_log_find.trace_add("write", lambda *_: self._log_find_refresh(jump=True))
        e.bind("<Return>", lambda ev: self._log_find_step(1) or "break")
        e.bind("<Shift-Return>", lambda ev: self._log_find_step(-1) or "break")
        e.bind("<Escape>", lambda ev: self.close_log_search())
        # Ctrl+F also on a Russian keyboard layout, where Tk sees the key as Cyrillic_a
        for seq in ("<Control-f>", "<Control-F>", "<Control-Cyrillic_a>", "<Control-Cyrillic_A>"):
            self.root.bind(seq, lambda ev: self.open_log_search() or "break")
        self.root.bind("<F3>", lambda ev: self._log_find_step(1))
        self._log_matches, self._log_cur, self._log_dirty = [], -1, False

    def _config_log_tags(self):
        self.log.tag_config("cmd", foreground="#0550ae")
        self.log.tag_config("err", foreground="#cf222e")
        self.log.tag_config("ok", foreground="#1a7f37")
        self.log.tag_config("plain", elide=False)
        self.log.tag_config("match", background="#fff1a8")
        self.log.tag_config("match_cur", background="#ffb347")
        self.log.tag_raise("match_cur", "match")

    def log_insert(self, text, tag=None):
        """Main thread: append one line. Lines other than errors and task headers carry “plain”, which
        “Errors only” hides."""
        tags = (tag,) if tag in KEEP_WHEN_FILTERED else ((tag, "plain") if tag else ("plain",))
        self.log.insert("end", text + "\n", tags)
        self._log_dirty = True
        self.log.see("end")

    def clear_log(self):
        self.log.delete("1.0", "end")
        self._log_find_refresh()

    def _apply_log_filter(self):
        self.log.tag_config("plain", elide=self.v_errors_only.get())
        self._log_find_refresh()
        self.log.see("end")

    # search
    def open_log_search(self):
        if not self.log_search.winfo_ismapped():
            self.log_search.pack(fill="x", padx=6, pady=(4, 0), before=self.log)
        sel = self.log.tag_ranges("sel")
        if sel:  # start from the selected text, as editors do
            self.v_log_find.set(self.log.get(sel[0], sel[1]).splitlines()[0] if self.log.get(sel[0], sel[1]) else "")
        self.log_find_entry.focus_set()
        self.log_find_entry.select_range(0, "end")
        self._log_find_refresh()

    def close_log_search(self):
        self.log_search.pack_forget()
        self.log.tag_remove("match", "1.0", "end")
        self.log.tag_remove("match_cur", "1.0", "end")
        self._log_matches, self._log_cur = [], -1

    def _log_find_refresh(self, jump=False):
        """Mark every visible match of the search text (case-insensitive)."""
        self.log.tag_remove("match", "1.0", "end")
        self.log.tag_remove("match_cur", "1.0", "end")
        self._log_matches, self._log_cur, self._log_dirty = [], -1, False
        needle = self.v_log_find.get()
        if not needle or not self.log_search.winfo_ismapped():
            self.log_find_count.configure(text="")
            return
        hide = self.v_errors_only.get()
        count, pos = tk.IntVar(), "1.0"
        while True:
            pos = self.log.search(needle, pos, stopindex="end", nocase=True, count=count)
            if not pos or count.get() == 0:
                break
            end = f"{pos}+{count.get()}c"
            if not (hide and "plain" in self.log.tag_names(pos)):
                self._log_matches.append((pos, end))
                self.log.tag_add("match", pos, end)
            pos = end
        if not self._log_matches:
            self.log_find_count.configure(text="no matches")
            return
        if jump:  # typing: go to the last match, nearest to the newest output
            self._log_select(len(self._log_matches) - 1)
        else:
            self.log_find_count.configure(text=f"{len(self._log_matches)} matches")

    def _log_find_step(self, step):
        if not self.log_search.winfo_ismapped():
            self.open_log_search()
            return
        if self._log_dirty or not self._log_matches:  # new lines since the last search
            cur = self._log_matches[self._log_cur] if 0 <= self._log_cur < len(self._log_matches) else None
            self._log_find_refresh()
            if cur in self._log_matches:
                self._log_cur = self._log_matches.index(cur)
        if self._log_matches:
            self._log_select((self._log_cur + step) % len(self._log_matches) if self._log_cur >= 0
                             else (0 if step > 0 else len(self._log_matches) - 1))

    def _log_select(self, i):
        self._log_cur = i
        start, end = self._log_matches[i]
        self.log.tag_remove("match_cur", "1.0", "end")
        self.log.tag_add("match_cur", start, end)
        self.log.see(start)
        self.log_find_count.configure(text=f"{i + 1} / {len(self._log_matches)}")
