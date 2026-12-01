"""Task history: the WSL jobs of this app (last 40), their result and log."""
import os
import threading
import time

import tkinter as tk
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from ogui.config import APP_TITLE
from ogui.scripts import JOBS_DIR, JOBS_LIST

TAIL_BYTES = 200_000  # the log pane shows the end of a long log


def parse_jobs(out):
    """JOBS_LIST output -> [{name, state, rc, end, size, title, start}], newest first. start/end: epoch or None."""
    jobs = []
    for line in out.splitlines():
        if not line.startswith("J|"):
            continue
        _, name, state, rc, end, size, title = (line.split("|", 6) + [""] * 7)[:7]
        try:  # the directory name starts with the local start time, as run_job writes it
            start = time.mktime(time.strptime(name[:15], "%Y%m%d-%H%M%S"))
        except ValueError:
            start = None
        jobs.append({"name": name, "state": state, "rc": rc.strip(), "title": title,
                     "end": int(end) if end.strip().isdigit() else None,
                     "size": int(size) if size.strip().isdigit() else 0, "start": start})
    return jobs


def result_text(job):
    """(text, tag) for the result column."""
    if job["state"] == "running":
        return "running…", "run"
    if job["state"] == "dead":
        return "interrupted", "bad"
    if job["rc"] == "0":
        return "done ✔", "ok"
    if job["rc"] in ("130", "143"):
        return "stopped", "warn"
    return f"failed ✘ (exit {job['rc'] or '?'})", "bad"


def duration_text(job, now=None):
    if job["start"] is None:
        return ""
    end = job["end"] if job["end"] is not None else (now or time.time()) if job["state"] == "running" else None
    if end is None:
        return ""
    s = max(0, int(end - job["start"]))
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min {s % 60:02d} s"
    return f"{s // 3600} h {s % 3600 // 60:02d} min"


class HistoryMixin:
    # ------------------------------------------------------------ task history window
    def show_task_history(self):
        if not self.home:
            messagebox.showinfo(APP_TITLE, "WSL has not answered yet: press “Refresh”.")
            return
        win = getattr(self, "history_win", None)
        if win is not None and win.winfo_exists():
            win.lift()
            win.refresh()
            return
        win = self.history_win = tk.Toplevel(self.root)
        win.title("Task history")
        win.geometry("980x640")
        top = ttk.Frame(win)
        top.pack(fill="x", padx=8, pady=(8, 4))
        info = ttk.Label(top, text="loading…", style="Hint.TLabel")
        info.pack(side="left")
        pw = ttk.PanedWindow(win, orient="vertical")
        pw.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        tree = ttk.Treeview(pw, columns=("task", "result", "duration"), height=12, selectmode="browse")
        for col, text, w, stretch in (("#0", "Started", 140, False), ("task", "Task", 470, True),
                                      ("result", "Result", 170, False), ("duration", "Duration", 110, False)):
            tree.heading(col, text=text)
            tree.column(col, width=w, stretch=stretch)
        for tag, color in (("ok", "#1a7f37"), ("bad", "#cf222e"), ("warn", "#9a6700"), ("run", "#0550ae")):
            tree.tag_configure(tag, foreground=color)
        pw.add(tree, weight=2)
        detail = ScrolledText(pw, height=12, font=("Consolas", 9), wrap="word")
        pw.add(detail, weight=3)
        jobs = {}

        def selected():
            s = tree.selection()
            return jobs.get(s[0]) if s else None

        def log_path(job):
            return self.unc(f"~/{JOBS_DIR}/{job['name']}") / "log"

        def load():
            rc, out = self.wsl_quiet(JOBS_LIST, timeout=60)
            self.post("call", fill, parse_jobs(out), rc, out)

        def fill(items, rc, out):
            if not win.winfo_exists():
                return
            keep = tree.selection()
            tree.delete(*tree.get_children())
            jobs.clear()
            if rc != 0 and not items:
                info.configure(text="Could not read the task list: " + (out.strip().splitlines() or ["?"])[-1][:150])
                return
            now = time.time()
            for job in items:
                res, tag = result_text(job)
                started = time.strftime("%Y-%m-%d %H:%M", time.localtime(job["start"])) if job["start"] else job["name"]
                tree.insert("", "end", iid=job["name"], text=started, tags=(tag,),
                            values=(job["title"], res, duration_text(job, now)))
                jobs[job["name"]] = job
            failed = sum(1 for j in items if result_text(j)[1] == "bad")
            info.configure(text=f"{len(items)} tasks (the last 40 are kept)" + (f" · {failed} failed" if failed else ""))
            if keep and keep[0] in jobs:
                tree.selection_set(keep[0])
            elif items:
                tree.selection_set(items[0]["name"])

        def show(_=None):
            job = selected()
            if not job:
                return

            def work():
                try:
                    with open(log_path(job), "rb") as fh:
                        size = fh.seek(0, os.SEEK_END)
                        fh.seek(max(0, size - TAIL_BYTES))
                        data = fh.read()
                    text = data.decode("utf-8", errors="replace")
                    if size > TAIL_BYTES:
                        text = f"… (the last {TAIL_BYTES // 1000} KB of {size // 1000} KB; “Open log” shows all)\n" + \
                               text.split("\n", 1)[-1]
                except OSError as e:
                    text = f"No log: {e}"

                def put():
                    if win.winfo_exists() and selected() is job:
                        detail.delete("1.0", "end")
                        detail.insert("1.0", text)
                        detail.see("end")
                self.post("call", put)
            threading.Thread(target=work, daemon=True).start()

        def open_log(_=None):
            job = selected()
            if job:
                try:
                    os.startfile(str(log_path(job)))
                except OSError as e:
                    messagebox.showerror(APP_TITLE, f"Could not open the log: {e}", parent=win)

        def refresh():
            info.configure(text="loading…")
            threading.Thread(target=load, daemon=True).start()

        tree.bind("<<TreeviewSelect>>", show)
        tree.bind("<Double-1>", open_log)
        for text, cmd, tip in (("Refresh", refresh, "Read the task list again"),
                               ("Open log", open_log, "Open the selected task's whole log in the text editor"),
                               ("Folder", lambda: os.startfile(str(self.unc("~/" + JOBS_DIR))),
                                "Open the folder with all task logs")):
            self.btn(top, text, cmd, tip, side="right", padx=(6, 0))
        win.refresh, win.tree, win.detail = refresh, tree, detail
        refresh()
        return win
