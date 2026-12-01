"""Background jobs in WSL that outlive the window."""
import functools
import re
import shlex
import subprocess
import threading
import time

from tkinter import messagebox

from ogui.config import ANSI, APP_TITLE, NOWIN
from ogui.helpers import dec, windows_notify
from ogui.progress import job_start, parse_line
from ogui.scripts import BG_SCRIPT, JOBS_DIR, JOBS_SCAN, JOB_RUNNER


def heavy(action):
    """Decorator for actions that must not overlap install-toolchain/setup.sh in WSL (they replace the toolchain).
    The check runs in a worker thread, since a sleeping WSL can take many seconds to answer; the window stays
    responsive meanwhile, and the action itself then runs on the main thread."""
    @functools.wraps(action)
    def wrapper(self, *args, **kwargs):
        if not self.guard():
            return
        self.set_busy(True, "Checking WSL background tasks…")

        def work():
            rc, out = self.wsl_quiet(BG_SCRIPT, timeout=30)
            self.post("call", done, [l.split("=", 1)[1] for l in out.splitlines() if l.startswith("bg=")])

        def done(bg):
            self.set_busy(False)
            if bg:
                self._set("bg", "; ".join(bg), None)
                messagebox.showwarning(APP_TITLE, (
                    "Running in WSL now: " + "; ".join(bg) + ".\n\nIt changes the build tools, so builds "
                    "and maintenance are blocked until it finishes. Logs are in the WSL home folder "
                    "(install-toolchain.log, flutter-setup.log)."))
                return
            action(self, *args, **kwargs)
        threading.Thread(target=work, daemon=True).start()
    return wrapper


class JobsMixin:
    # ------------------------------------------------------------ jobs (detached from the window)
    def run_job(self, title, script, on_done=None, collect=False, retries=1, watchdog=False):
        """Start a bash script as a detached WSL job and stream its log here. The job survives the window."""
        if not self.home:
            messagebox.showerror(APP_TITLE, "WSL has not answered yet: press “Refresh”.")
            return
        jid = time.strftime("%Y%m%d-%H%M%S") + "-" + (re.sub(r"[^A-Za-z0-9]+", "-", title).strip("-")[:30] or "job")
        jdir = self.unc(f"~/{JOBS_DIR}/{jid}")
        try:
            jdir.mkdir(parents=True, exist_ok=True)
            for name, text in (("title", title + "\n"), ("script.sh", self.wsl_script(script)),
                               ("run.sh", JOB_RUNNER), ("retries", f"{retries}\n")):
                (jdir / name).write_text(text, encoding="utf-8", newline="\n")
            if watchdog:
                (jdir / "watchdog").write_text("1\n", encoding="utf-8")
        except OSError as e:
            messagebox.showerror(APP_TITLE, f"Could not prepare the task in WSL: {e}")
            return
        argv = self.wsl_base() + ["setsid", "-w", "bash", f"{self.home}/{JOBS_DIR}/{jid}/run.sh"]
        flags = NOWIN | 0x00000200  # CREATE_NEW_PROCESS_GROUP: not killed with the window
        try:
            proc = subprocess.Popen(argv, creationflags=flags | 0x01000000,  # CREATE_BREAKAWAY_FROM_JOB
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            proc = subprocess.Popen(argv, creationflags=flags, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        job = {"title": title, "dir": jdir, "proc": proc, "on_done": on_done, "collect": collect,
               "lines": [], "start": time.time()}
        self._attach_job(job, from_start=True)

    def _attach_job(self, job, from_start=False):
        self.job = job
        self.set_busy(True, job["title"])
        self.progress_begin(job_start(job["dir"].name))  # the real start, also for a job reattached after a restart
        self.logln(f"━━ {job['title']}" + ("" if from_start else " (still running in WSL)"), "cmd")
        threading.Thread(target=self._tail_job, args=(job,), daemon=True).start()

    def _tail_job(self, job):
        log, rcf = job["dir"] / "log", job["dir"] / "rc"
        off, buf, last_check, gone_since = 0, b"", time.time(), None
        if job.get("skip_to_tail"):  # reattached: show only the last part of a long log
            try:
                size = log.stat().st_size
                off = max(0, size - 6000)
            except OSError:
                pass
        while True:
            finished = rcf.exists()
            try:
                with open(log, "rb") as fh:
                    fh.seek(off)
                    data = fh.read()
            except OSError:
                data = b""
            if data:
                off += len(data)
                buf += data
                parts = re.split(rb"\r\n|\n|\r", buf)
                buf = parts.pop()
                for p in parts:
                    self._job_line(dec(p), job)
            if finished:
                if buf:
                    self._job_line(dec(buf), job)
                try:
                    rc = int(rcf.read_text().strip() or 1)
                except (OSError, ValueError):
                    rc = 1
                break
            if job.get("cancelled_rc") is not None:
                rc = job["cancelled_rc"]
                break
            # Started by this window: its wsl.exe ends when the job ends. Reattached: ask WSL now and then.
            now = time.time()
            dead = False
            if job.get("proc") is not None:
                dead = job["proc"].poll() is not None
            elif now - last_check > 20:
                last_check = now
                pg = (job["dir"] / "pgid").read_text().strip() if (job["dir"] / "pgid").exists() else ""
                dead = not pg or self.wsl_quiet(f"kill -0 -- -{pg} 2>/dev/null && echo alive", 20)[1].find("alive") < 0
            if dead:
                gone_since = gone_since or now
                if now - gone_since > 3 and not rcf.exists():
                    rc = -1
                    break
            time.sleep(0.5)
        self.post("call", self._job_done, job, rc)

    def _job_line(self, text, job):
        text = ANSI.sub("", text).rstrip()
        if job["collect"]:
            job["lines"].append(text)
        tag = "err" if re.search(r"\b(FAIL|error|Error|ERROR|fatal)\b", text) else None
        info = parse_line(text)
        if info and "percent" in info:  # the bar shows every step; the log keeps every 10%, not a hundred lines
            step = (info["label"], info["percent"] // 10)
            if step != job.get("logged_step"):
                job["logged_step"] = step
                self.logln(text, tag)
        else:
            self.logln(text, tag)
        if info and self.job is job:
            self.post("call", self.progress_line, info)

    def _job_done(self, job, rc):
        job["done"] = True
        try:
            (job["dir"] / "seen").write_text("1\n", encoding="utf-8")
        except OSError:
            pass
        if self.job is job:
            self.job = None
            self.set_busy(False)
        if rc == 0:
            self.logln(f"✔ {job['title']}: done", "ok")
        elif rc == -1:
            self.logln(f"✘ {job['title']}: interrupted (did WSL stop?). Log: {job['dir']}\\log", "err")
        elif rc in (130, 143):
            self.logln(f"■ {job['title']}: stopped", "err")
        else:
            self.logln(f"✘ {job['title']}: failed, exit code {rc}", "err")
        if time.time() - job.get("start", time.time()) > 20 and rc not in (130, 143):
            windows_notify(self.root, APP_TITLE, f"{job['title']}: " + ("done ✔" if rc == 0 else "failed ✘"))
        if job.get("on_done"):
            job["on_done"](rc, job["lines"])

    def cancel_job(self, wait=False):
        job = self.job
        if not job or job.get("done"):
            return
        self.logln("Stopping…", "err")
        jdir = f"{self.home}/{JOBS_DIR}/{job['dir'].name}"

        def kill():
            self.wsl_quiet(f'd={shlex.quote(jdir)}; p=$(cat "$d/pgid" 2>/dev/null); [ -n "$p" ] && '
                           '{ kill -TERM -- -"$p" 2>/dev/null; sleep 2; kill -KILL -- -"$p" 2>/dev/null; }; '
                           '[ -f "$d/rc" ] || echo 130 > "$d/rc"; true', timeout=20)
            job["cancelled_rc"] = 130

        if wait:
            kill()
        else:
            threading.Thread(target=kill, daemon=True).start()

    def scan_jobs(self):
        """After a restart: report jobs that finished while the window was closed, reattach a running one."""
        def work():
            rc, out = self.wsl_quiet(JOBS_SCAN, timeout=30)
            self.post("call", self._scan_result, [l.split("|", 4) for l in out.splitlines() if l.startswith("J|")])
        threading.Thread(target=work, daemon=True).start()

    def _scan_result(self, items):
        running = None
        for _, name, state, rc, title in sorted(items, key=lambda x: x[1]):
            jdir = self.unc(f"~/{JOBS_DIR}/{name}")
            if state == "running":
                running = {"title": title, "dir": jdir, "proc": None, "on_done": None, "collect": False,
                           "lines": [], "start": time.time(), "skip_to_tail": True}
                continue
            if state == "done":
                ok = rc.strip() == "0"
                self.logln(f"While the window was closed: “{title}” — " + ("done ✔" if ok else f"failed ✘ (exit {rc})")
                           + f". Log: {jdir}\\log", "ok" if ok else "err")
            else:
                self.logln(f"While the window was closed: “{title}” was interrupted. Log: {jdir}\\log", "err")
            try:
                (jdir / "seen").write_text("1\n", encoding="utf-8")
            except OSError:
                pass
        if running and not self.job:
            self._attach_job(running)
