"""Task progress next to the log: the current stage, a percentage when the output gives one, and the elapsed time.

The stage comes from the “== N. Name ==” headers that ship.sh and flutter/ship.sh print. The numbers in them are
not used: they repeat across branches of the script, so “4 of 9” would be wrong. A percentage comes only from lines
that state one; until then there is no bar at all (an endlessly running bar says nothing)."""
import re
import time

from tkinter import ttk

STAGE = re.compile(r"^==\s*(?:\d+\.\s*)?(?P<name>\S.*?)\s*==$")
PERCENT = (
    # tools/asc.py upload, one line per part sent: “upload: 3/12 parts, 41% (52.3 / 127.6 MB)”
    (re.compile(r"^upload: \d+/\d+ parts?, (?P<pct>\d{1,3})%"), "Upload"),
    # git clone --progress
    (re.compile(r"^(?:remote: )?(?P<what>Receiving objects|Resolving deltas|Updating files):\s+(?P<pct>\d{1,3})%"),
     None),
)
JOB_TIME = re.compile(r"^(\d{8}-\d{6})-")


def parse_line(line):
    """{"stage": name}, {"percent": 0-100, "label": what} or None for a line of task output."""
    line = line.strip()
    m = STAGE.match(line)
    if m:
        return {"stage": m["name"]}
    for rx, label in PERCENT:
        m = rx.match(line)
        if m:
            return {"percent": min(100, int(m["pct"])), "label": label or m["what"]}
    return None


def fmt_elapsed(seconds):
    """0:07, 3:42, 1:03:42."""
    s = max(0, int(seconds))
    h, m, s = s // 3600, s // 60 % 60, s % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def job_start(job_dir_name, default=None):
    """When a job started, from its folder name (20261201-182400-Title, local time): right after a restart too."""
    m = JOB_TIME.match(job_dir_name)
    if m:
        try:
            return time.mktime(time.strptime(m[1], "%Y%m%d-%H%M%S"))
        except ValueError:
            pass
    return time.time() if default is None else default


def status_text(stage, percent, label, elapsed):
    """The text beside the bar: “Package · 3:42”, “Upload 41% · 3:42”, or just the time."""
    parts = []
    if percent is not None:
        parts.append(f"{label} {percent}%" if label else f"{percent}%")
    elif stage:
        parts.append(stage)
    parts.append(fmt_elapsed(elapsed))
    return " · ".join(parts)


class ProgressMixin:
    # ------------------------------------------------------------ task progress (stage, percent, elapsed time)
    def _build_progress(self, bar, after):
        """In the log toolbar, right-aligned left of `after`: a status label and a bar shown only with a percentage."""
        self._progress_after = after
        self.progress = ttk.Progressbar(bar, mode="determinate", maximum=100, length=140)
        self.progress_label = ttk.Label(bar)
        self.progress_label.pack(side="right", padx=6, after=after)
        self._task = None

    def progress_begin(self, start=None):
        self._task = {"stage": "", "percent": None, "label": "", "start": start or time.time()}
        self._progress_render()
        self.root.after(1000, self._progress_tick, self._task)

    def progress_end(self):
        self._task = None
        self.progress.pack_forget()
        self.progress_label.configure(text="")

    def progress_line(self, info):
        """Main thread: apply what parse_line found in a line of the running task."""
        t = self._task
        if not t:
            return
        if "stage" in info:
            t.update(stage=info["stage"], percent=None, label="")
        else:
            t.update(percent=info["percent"], label=info["label"])
        self._progress_render()

    def _progress_tick(self, task):
        if self._task is not task:  # that task ended
            return
        self._progress_render()
        self.root.after(1000, self._progress_tick, task)

    def _progress_render(self):
        t = self._task
        if not t:
            return
        self.progress_label.configure(text=status_text(t["stage"], t["percent"], t["label"], time.time() - t["start"]))
        if t["percent"] is None:
            self.progress.pack_forget()
        else:
            self.progress.configure(value=t["percent"])
            if not self.progress.winfo_ismapped():
                self.progress.pack(side="right", padx=(0, 6), after=self._progress_after)

