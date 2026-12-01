"""New versions of this app: a daily check against GitHub, the version and an Update button at the bottom of the
window. Update: a git checkout pulls; a plain exe downloads the release's exe, checks its SHA-256 against the
release's .sha256 file, swaps itself (Windows lets a running exe be renamed, not deleted) and restarts."""
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from tkinter import messagebox, ttk

from ogui.config import APP_TITLE, APP_VERSION, GUI_DIR, NOWIN, save_cfg
from ogui.helpers import run_quiet

LATEST_API = "https://api.github.com/repos/bakhadev/omarchy-apple-dev-gui/releases/latest"
GUI_RELEASES = "https://github.com/bakhadev/omarchy-apple-dev-gui/releases"
EXE_NAME = "OmarchyAppleDevGUI.exe"
CHECK_EVERY = 24 * 3600


def parse_version(tag):
    """"v1.2.3" or "1.2.3" -> (1, 2, 3); anything else -> None."""
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", (tag or "").strip())
    return tuple(int(x) for x in m.groups()) if m else None


def is_newer(tag, current=APP_VERSION):
    latest, now = parse_version(tag), parse_version(current)
    return bool(latest and now and latest > now)


def parse_release(data):
    """GitHub's release JSON -> {tag, url, exe, sha256} (download URLs; exe/sha256 None when the asset is missing)."""
    assets = {a.get("name"): a.get("browser_download_url") for a in data.get("assets", [])}
    return {"tag": data.get("tag_name", ""), "url": data.get("html_url", ""),
            "exe": assets.get(EXE_NAME), "sha256": assets.get(EXE_NAME + ".sha256")}


def _get(url, timeout=30):
    """urllib is imported here: an older exe running this code from a git checkout may not bundle it, and the app
    must still start (only the update then fails)."""
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": f"OmarchyAppleDevGUI/{APP_VERSION}",
                                               "Accept": "application/vnd.github+json"})
    return urllib.request.urlopen(req, timeout=timeout)


def fetch_latest(timeout=15):
    """The latest GitHub release (parse_release). Anonymous: the request carries only the app's name and version."""
    with _get(LATEST_API, timeout) as r:
        return parse_release(json.load(r))


def expected_sha256(text):
    """The hash in a `<sha256>  <file>` line, as build.ps1 writes it."""
    m = re.match(r"\s*([0-9a-fA-F]{64})\b", text)
    if not m:
        raise ValueError("the .sha256 file has no SHA-256")
    return m.group(1).lower()


def swap_exe(exe, new):
    """Put the downloaded exe in place of the running one: exe -> exe.old, new -> exe. Undone if the second step
    fails. The .old file is deleted at the next start (remove_old_exe)."""
    exe, new = Path(exe), Path(new)
    old = exe.with_name(exe.name + ".old")
    if old.exists():
        old.unlink()
    os.replace(exe, old)
    try:
        os.replace(new, exe)
    except OSError:
        os.replace(old, exe)
        raise
    return old


def restart_env(env):
    """Environment for starting the app again from itself: a PyInstaller onefile child must not inherit its parent's
    unpacking state, or it would run as part of the closing process."""
    env = {k: v for k, v in env.items() if not k.startswith("_PYI_") and k != "_MEIPASS2"}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def remove_old_exe(exe=None, tries=30):
    """Delete the exe left by an update once the previous process has let go of it."""
    old = Path(exe or sys.executable)
    old = old.with_name(old.name + ".old")
    for _ in range(tries):
        if not old.exists():
            return
        try:
            old.unlink()
            return
        except OSError:
            time.sleep(1)


class UpdatesMixin:
    # ------------------------------------------------------------ bottom bar and app updates
    def _build_footer(self, parent):
        f = self.footer = ttk.Frame(parent)
        lab = ttk.Label(f, text=f"{APP_TITLE} {APP_VERSION}", style="Hint.TLabel")
        lab.pack(side="left")
        if self.build_id and self.build_id != f"v{APP_VERSION}":
            ttk.Label(f, text=f"  ({self.build_id})", style="Hint.TLabel").pack(side="left")
        self.update_btn = ttk.Button(f, text="⬆ Update", command=self.do_update)
        self.update_note = ttk.Label(f, style="Link.TLabel", cursor="hand2")
        self.update_info = {}
        if getattr(sys, "frozen", False):
            threading.Thread(target=remove_old_exe, daemon=True).start()
        return f

    def check_updates(self, force=False):
        """At start (at most once a day, unless turned off in Settings) or on “Check now” (force)."""
        if not force and not self.cfg.get("update_check", True):
            return
        cached = self.cfg.get("update_latest") or {}
        if not force and time.time() - self.cfg.get("update_checked", 0) < CHECK_EVERY:
            self._show_update(cached, force)
            return

        def work():
            try:
                info = fetch_latest()
            except Exception as e:  # offline, rate limit, GitHub down: say so only when asked
                if force:
                    self.logln(f"Update check failed: {e}", "err")
                return
            self.post("call", self._update_checked, info, force)
        threading.Thread(target=work, daemon=True).start()

    def _update_checked(self, info, force):
        self.cfg.update(update_checked=time.time(), update_latest={"tag": info["tag"], "url": info["url"]})
        save_cfg(self.cfg)
        self._show_update(info, force)

    def _show_update(self, info, force):
        tag = info.get("tag", "")
        if not is_newer(tag):
            self.update_btn.pack_forget()
            self.update_note.pack_forget()
            if force:
                self.logln(f"{tag or APP_VERSION} is the latest version: nothing to update.", "ok")
            return
        self.update_info = info
        version = tag.lstrip("v")
        self.update_note.configure(text=f"Version {version} is available — what's new")
        self.update_note.bind("<Button-1>", lambda e: webbrowser.open(info.get("url") or GUI_RELEASES))
        self.update_btn.configure(text=f"⬆ Update to {version}")
        self.update_btn.pack(side="right")
        self.update_note.pack(side="right", padx=(0, 10))
        if force:
            self.logln(f"Version {version} is available (this is {APP_VERSION}): press “Update” at the bottom.", "ok")

    def do_update(self):
        if not self.guard():
            return
        tag = self.update_info.get("tag", "")
        version = tag.lstrip("v")
        if (GUI_DIR / ".git").exists():
            if not messagebox.askyesno(APP_TITLE, f"Update to {version}?\n\nThis copy is a git checkout ({GUI_DIR}): "
                                                  "git pull, then the app restarts."):
                return
            self._run_update(self._update_git)
        elif getattr(sys, "frozen", False):
            if not messagebox.askyesno(APP_TITLE, (
                    f"Update to {version}?\n\nDownloads {EXE_NAME} ({version}) from GitHub, checks its SHA-256, "
                    f"replaces {Path(sys.executable).name} and restarts the app.")):
                return
            self._run_update(self._update_exe)
        else:
            webbrowser.open(self.update_info.get("url") or GUI_RELEASES)

    def _run_update(self, work):
        self.set_busy(True, "Updating the app")

        def run():
            try:
                ok = work()
            except Exception as e:
                self.logln(f"Update failed: {e}", "err")
                ok = False
            self.post("call", self._update_done, ok)
        threading.Thread(target=run, daemon=True).start()

    def _update_done(self, ok):
        self.set_busy(False)
        if not ok:
            messagebox.showerror(APP_TITLE, "The update did not complete: see the log.")
            return
        if messagebox.askyesno(APP_TITLE, "Updated. Restart the app now?"):
            self.restart_app()

    def _update_git(self):
        rc, out = run_quiet(["git", "-C", str(GUI_DIR), "pull", "--ff-only"], timeout=180)
        self.logln("git pull: " + (out.strip() or "ok"), None if rc == 0 else "err")
        return rc == 0

    def _update_exe(self):
        info = fetch_latest()  # fresh: the cached check has no download links
        if not is_newer(info["tag"]):
            self.logln(f"{info['tag']} is not newer than {APP_VERSION}: nothing to update.", "ok")
            return False
        if not info["exe"] or not info["sha256"]:
            raise RuntimeError(f"release {info['tag']} has no {EXE_NAME} or its .sha256")
        with _get(info["sha256"]) as r:
            want = expected_sha256(r.read().decode("utf-8", "replace"))
        exe = Path(sys.executable)
        new = exe.with_name(exe.name + ".new")
        h, done, last = hashlib.sha256(), 0, -1
        with _get(info["exe"], timeout=60) as r, open(new, "wb") as fh:
            total = int(r.headers.get("Content-Length") or 0)
            while chunk := r.read(256 * 1024):
                fh.write(chunk)
                h.update(chunk)
                done += len(chunk)
                pct = done * 100 // total if total else -1
                if pct >= 0 and pct // 10 != last:
                    last = pct // 10
                    self.post("call", lambda t=f"Downloading {info['tag']}: {pct}%": self.task_label.configure(text=t))
        if h.hexdigest() != want:
            new.unlink(missing_ok=True)
            raise RuntimeError(f"SHA-256 mismatch: got {h.hexdigest()}, the release says {want}. Nothing was replaced.")
        self.logln(f"Downloaded {info['tag']} ({done // 1000} KB), SHA-256 matches the release.", "ok")
        swap_exe(exe, new)
        self.logln(f"{exe.name} replaced; the previous one is removed at the next start.", "ok")
        return True

    def restart_app(self):
        """Start a new instance (the updated exe or app.py), then close this one."""
        argv = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, str(GUI_DIR / "app.py")]
        flags = NOWIN | 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        subprocess.Popen(argv, env=restart_env(os.environ), cwd=str(Path(argv[-1]).parent), creationflags=flags,
                         close_fds=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.on_close()

