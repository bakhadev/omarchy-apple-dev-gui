"""Tell the user when GitHub has a newer release of this app (checked once a day, in the background)."""
import json
import re
import threading
import time
import webbrowser

from ogui.config import APP_VERSION, GUI_DIR, save_cfg

LATEST_API = "https://api.github.com/repos/bakhadev/omarchy-apple-dev-gui/releases/latest"
CHECK_EVERY = 24 * 3600


def parse_version(tag):
    """"v1.2.3" or "1.2.3" -> (1, 2, 3); anything else -> None."""
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", (tag or "").strip())
    return tuple(int(x) for x in m.groups()) if m else None


def is_newer(tag, current=APP_VERSION):
    latest, now = parse_version(tag), parse_version(current)
    return bool(latest and now and latest > now)


def fetch_latest(timeout=15):
    """(tag, release page URL) of the latest GitHub release. Anonymous: the request carries only the app's name
    and version. urllib is imported here: an older exe running this code from a git checkout may not bundle it,
    and the app must still start (the check then just fails)."""
    import urllib.request
    req = urllib.request.Request(LATEST_API, headers={"Accept": "application/vnd.github+json",
                                                      "User-Agent": f"OmarchyAppleDevGUI/{APP_VERSION}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.load(r)
    return data["tag_name"], data["html_url"]


class UpdatesMixin:
    # ------------------------------------------------------------ app updates
    def check_updates(self, force=False):
        """At start (at most once a day, unless turned off in Settings) or on “Check now” (force)."""
        if not force and not self.cfg.get("update_check", True):
            return
        cached = self.cfg.get("update_latest") or {}
        if not force and time.time() - self.cfg.get("update_checked", 0) < CHECK_EVERY:
            self._show_update(cached.get("tag", ""), cached.get("url", ""), force)
            return

        def work():
            try:
                tag, url = fetch_latest()
            except Exception as e:  # offline, rate limit, GitHub down: say so only when asked
                if force:
                    self.logln(f"Update check failed: {e}", "err")
                return
            self.post("call", self._update_checked, tag, url, force)
        threading.Thread(target=work, daemon=True).start()

    def _update_checked(self, tag, url, force):
        self.cfg.update(update_checked=time.time(), update_latest={"tag": tag, "url": url})
        save_cfg(self.cfg)
        self._show_update(tag, url, force)

    def _show_update(self, tag, url, force):
        if not is_newer(tag):
            self.update_label.pack_forget()
            if force:
                self.logln(f"{tag or APP_VERSION} is the latest version: nothing to update.", "ok")
            return
        version = tag.lstrip("v")
        self.update_label.configure(text=f"⬆ Version {version} is out")
        self.update_label.bind("<Button-1>", lambda e: webbrowser.open(url))
        self.update_label.pack(side="right", padx=(6, 0))
        if (GUI_DIR / ".git").exists():
            how = "This copy is a git checkout: Maintenance → App history → git pull, then restart."
        else:
            how = "Download the new OmarchyAppleDevGUI.exe from the release page and replace this one."
        self.logln(f"A new version is out: {version} (this is {APP_VERSION}). {how} {url}", "ok")
