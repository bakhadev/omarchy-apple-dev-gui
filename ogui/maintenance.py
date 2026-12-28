"""Update, repair, Flutter setup and git history."""
import re
import shlex
import threading
import webbrowser

import tkinter as tk
from tkinter import messagebox, ttk

from ogui.compat import UPSTREAM_TESTED
from ogui.config import APP_TITLE, APP_VERSION, GUI_DIR
from ogui.helpers import LogText, run_quiet, shpath
from ogui.jobs import heavy
from ogui.scripts import SUDO_SHIM, XCSPEC_PY


class MaintenanceMixin:
    # ------------------------------------------------------------ update / repair
    @heavy
    def update_all(self):
        behind = self.status.get("behind") or "?"
        news = "no new commits: only the tools are checked" if behind == "0" else f"new commits: {behind}"
        dirty = self.status.get("repo_dirty", "")
        if dirty and dirty != "0":
            if not messagebox.askyesno(APP_TITLE, (
                    f"omarchy-apple-dev has {dirty} locally changed files, so git pull will be refused and only "
                    "install-toolchain.sh will run.\n\nTo update the scripts, commit or stash the changes first "
                    "(Terminal: git stash, then “Update all…”, then git stash pop).\n\nContinue anyway?"),
                    icon="warning"):
                return
        t = UPSTREAM_TESTED
        checked = (f"This app ({APP_VERSION}) was checked with omarchy-apple-dev {t['version']} ({t['commit'][:7]}, "
                   f"{t['date']}). Newer commits may rename a script or change its output: Status → Compatibility "
                   "shows that after the update, and “Roll back omarchy-apple-dev” returns to the checked commit.")
        if not messagebox.askyesno(APP_TITLE, (
                "What happens:\n\n"
                f"1. git pull omarchy-apple-dev ({news}). The commit list goes to the log. {checked}\n"
                "2. install-toolchain.sh: downloads and installs a new Swift (~1 GB), xtool, ipsw if needed, "
                "rebuilds the SDK. On a slow connection this can take hours.\n"
                "3. While it runs, builds, Run on iPhone and App Store uploads are unavailable.\n"
                "4. If Swift is upgraded, its patches may be lost; if “Swift patches” turns red, press “Repair”.\n"
                "5. Your usbmuxd-wsl (needed for an iPhone over USB) is kept.\n\n"
                "You may close the app: the update keeps running in WSL.\n\nStart?"), icon="warning"):
            return
        def pull_gui():
            if (GUI_DIR / ".git").exists() and run_quiet(["git", "-C", str(GUI_DIR), "remote"])[1].strip():
                rc, out = run_quiet(["git", "-C", str(GUI_DIR), "pull", "--ff-only"], timeout=120)
                self.logln("Interface (git pull): " + (out.strip() or "ok"), None if rc == 0 else "err")
                if rc == 0 and "Already up to date" not in out and "Уже актуально" not in out:
                    self.logln("Interface updated: restart the app to apply it.", "ok")
        threading.Thread(target=pull_gui, daemon=True).start()
        script = SUDO_SHIM + r'''
cd "$REPO" || { echo "FAIL: no repository at $REPO"; exit 1; }
git -c http.version=HTTP/1.1 fetch || exit 1
n=$(git rev-list --count 'HEAD..@{u}')
if [ "$n" = 0 ]; then echo "omarchy-apple-dev is up to date."; else
  echo "New commits: $n"; git log --oneline 'HEAD..@{u}' | head -60
  if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
    echo "FAIL: $REPO has local changes, git pull skipped:"; git status -s --untracked-files=no; exit 1
  fi
  git pull --ff-only || exit 1
fi
echo "== install-toolchain.sh (safe to rerun: finished steps are skipped)"
./install-toolchain.sh </dev/null
'''
        self.run_job("Update omarchy-apple-dev", script, on_done=lambda rc, l: self.refresh_status(),
                     retries=10, watchdog=True)

    @heavy
    def rollback_upstream(self):
        """Return the omarchy-apple-dev checkout to UPSTREAM_TESTED (git reset --hard on its branch, so the
        upstream tracking and “new commits” stay right and “Update all…” can fast-forward again)."""
        t = UPSTREAM_TESTED
        if self.status.get("repo_rel") == "same":
            messagebox.showinfo(APP_TITLE, f"omarchy-apple-dev is already at the checked commit {t['commit'][:7]} "
                                           f"({t['date']}, {t['version']}).")
            return
        if not messagebox.askyesno(APP_TITLE, (
                f"Return omarchy-apple-dev to the commit this app was checked with?\n\n{t['version']}, "
                f"{t['commit'][:7]}, {t['date']}\n\n"
                "git fetch, then git reset --hard: the checkout becomes exactly that commit. Refused if the repository "
                "has local changes (commit or stash them first). Swift, xtool and the iOS SDK stay as installed; "
                "“Update all…” brings the scripts forward again later."), icon="warning"):
            return
        script = r'''cd "$REPO" || { echo "FAIL: no repository at $REPO"; exit 1; }
T=''' + t["commit"] + r'''
git -c http.version=HTTP/1.1 fetch || echo "fetch failed: using the local history"
git cat-file -e "$T^{commit}" 2>/dev/null || { echo "FAIL: commit $T is not in this repository (a fork, or not omarchy-apple-dev?)"; exit 1; }
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "FAIL: $REPO has local changes, nothing was changed:"; git status -s --untracked-files=no; exit 1
fi
echo "Was at: $(git log -1 --oneline)"
git reset --hard "$T" || exit 1
echo "Now at: $(git log -1 --oneline)"
'''
        self.run_job("Roll back omarchy-apple-dev", script, on_done=lambda rc, l: self.refresh_status())

    @heavy
    def repair(self):
        if not messagebox.askyesno(APP_TITLE, "Run install-toolchain.sh --repair?\n\nRe-registers the iOS SDK "
                                              "and reapplies the Swift patches. A few minutes; builds are unavailable meanwhile."):
            return
        # install-toolchain.sh only warns about the xcspecs of a root-owned toolchain (AUR swift-bin): set them as root
        # here (passwordless sudo is a requirement, see README).
        script = (SUDO_SHIM + 'cd "$REPO" && ./install-toolchain.sh --repair </dev/null || exit 1\n'
                  'echo "== Swift xcspec patches (as root)"\n'
                  "sudo -n python3 - apply <<'XCSPEC'\n" + XCSPEC_PY + "\nXCSPEC\n")
        self.run_job("install-toolchain.sh --repair", script, on_done=lambda rc, l: self.refresh_status())

    @heavy
    def flutter_setup(self):
        if not self.status.get("flutter"):
            messagebox.showerror(APP_TITLE, "No ~/flutter in WSL. Clone Flutter: git clone -b <version> "
                                            "https://github.com/flutter/flutter.git ~/flutter")
            return
        if not messagebox.askyesno(APP_TITLE, (
                "flutter/setup.sh builds the Dart iOS compiler from source:\n"
                "~7 GB download, 5–15 minutes. Repeat when the Flutter version changes.\nRun it?")):
            return
        self.run_job("Flutter for iOS (setup.sh)", '"$REPO/flutter/setup.sh" </dev/null',
                     on_done=lambda rc, l: self.refresh_status(), retries=30, watchdog=True)

    # ------------------------------------------------------------ git history
    def show_git_history(self, path, title, local=False):
        """Commit history window. local=True: a Windows folder (this GUI), read with Windows git."""
        if not local and not self.home:
            return
        win = tk.Toplevel(self.root)
        win.title(f"Git history — {title}")
        win.geometry("900x600")
        info = ttk.Label(win, text="loading…")
        info.pack(fill="x", padx=8, pady=(8, 4))
        bar = ttk.Frame(win)
        bar.pack(fill="x", padx=8)
        pw = ttk.PanedWindow(win, orient="vertical")
        pw.pack(fill="both", expand=True, padx=8, pady=8)
        tree = ttk.Treeview(pw, columns=("date", "author", "subject"), height=12)
        for col, text, w in (("#0", "Commit", 80), ("date", "Date", 90), ("author", "Author", 140), ("subject", "Message", 520)):
            tree.heading(col, text=text)
            tree.column(col, width=w, stretch=(col == "subject"))
        pw.add(tree, weight=3)
        detail = LogText(pw, height=10, font=("Consolas", 9))
        pw.add(detail, weight=2)
        q = shlex.quote(path) if not path.startswith("~") else shpath(path)
        state = {"remote": ""}

        def git(*args, timeout=60):
            if local:
                return run_quiet(["git", "-C", path, *args], timeout=timeout)
            return self.wsl_quiet(f"cd {q} && git " + " ".join(shlex.quote(a) for a in args), timeout=timeout)

        def load():
            if git("rev-parse", "--is-inside-work-tree")[0] != 0:
                self.post("call", fill, "NOGIT")
                return
            one = lambda *a: (lambda r: r[1].strip() if r[0] == 0 else "")(git(*a))  # noqa: E731
            dirty = len([l for l in one("status", "--porcelain").splitlines() if l.strip()])
            out = "B|" + "|".join([one("branch", "--show-current"), one("rev-list", "--count", "@{u}..HEAD"),
                                   one("rev-list", "--count", "HEAD..@{u}"), str(dirty),
                                   one("remote", "get-url", "origin")]) + "\n"
            out += git("log", "-150", "--date=short", "--format=C|%h|%ad|%an|%s")[1]
            self.post("call", fill, out)

        def fill(out):
            if not win.winfo_exists():
                return
            tree.delete(*tree.get_children())
            if "NOGIT" in out:
                info.configure(text="Not a git folder. Press “git init” to start a history.")
                return
            for line in out.splitlines():
                if line.startswith("B|"):
                    _, br, ahead, behind, dirty, remote = (line.split("|", 5) + [""] * 6)[:6]
                    state["remote"] = remote
                    parts = [f"Branch: {br or '(detached)'}"]
                    if remote:
                        parts.append(f"origin: {remote}")
                    if ahead and ahead != "0":
                        parts.append(f"unpushed commits: {ahead}")
                    if behind and behind != "0":
                        parts.append(f"new on the server: {behind}")
                    parts.append(f"changed files: {dirty}" if dirty.strip() != "0" else "no uncommitted changes")
                    info.configure(text="   ·   ".join(parts))
                elif line.startswith("C|"):
                    _, h, d, a, s = (line.split("|", 4) + [""] * 5)[:5]
                    tree.insert("", "end", iid=h, text=h, values=(d, a, s))

        def show_commit(_=None):
            sel = tree.selection()
            if not sel:
                return
            h = sel[0]

            def work():
                rc, out = git("show", "--stat", "--format=%H%n%an <%ae>  %ad%n%n%B", h)
                out = "\n".join(out.splitlines()[:300])
                self.post("call", lambda: win.winfo_exists() and (detail.delete("1.0", "end"), detail.insert("1.0", out)))
            threading.Thread(target=work, daemon=True).start()

        def pull():
            if local:
                rc, out = git("pull", "--ff-only", timeout=120)
                self.logln(f"git pull ({title}): {out.strip()}", None if rc == 0 else "err")
                threading.Thread(target=load, daemon=True).start()
                return
            if not self.guard():
                return
            self.run_job(f"git pull — {title}", f"cd {q} && git -c http.version=HTTP/1.1 pull --ff-only",
                         on_done=lambda rc, l: threading.Thread(target=load, daemon=True).start())

        def init():
            rc, out = git("init", "-q")
            self.logln(f"git init {path}: {'ok' if rc == 0 else out.strip()}")
            threading.Thread(target=load, daemon=True).start()

        def open_web():
            r = state["remote"]
            m = re.match(r"^(?:git@([^:]+):|https?://(?:[^@/]+@)?([^/]+)/)(.+?)(?:\.git)?$", r)
            if m:
                webbrowser.open(f"https://{m.group(1) or m.group(2)}/{m.group(3)}/commits")
            else:
                messagebox.showinfo(APP_TITLE, "The repository has no GitHub/GitLab origin.", parent=win)

        tree.bind("<<TreeviewSelect>>", show_commit)
        for text, cmd, tip in (("Refresh", lambda: threading.Thread(target=load, daemon=True).start(), "Reload the history"),
                               ("git pull", pull, "Fetch new commits from the server (fast-forward only)"),
                               ("git init", init, "Start a git history in this folder"),
                               ("Open in browser", open_web, "Commits page on GitHub/GitLab")):
            self.btn(bar, text, cmd, tip, side="left", padx=(0, 6))
        threading.Thread(target=load, daemon=True).start()
        win.tree, win.info = tree, info
        return win
