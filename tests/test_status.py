"""ogui.status: the Status panel lines made from the WSL answer, on a stub window (no Tk)."""
import pytest

from ogui.status import StatusMixin

KEYS = ("wsl", "swift", "xtool", "sdk", "usbmuxd", "patches", "auth", "repo", "compat", "iphone", "flutter", "sim", "bg")

# A real answer of STATUS_SCRIPT + COMPAT_SCRIPT + BG_SCRIPT, parsed as refresh_status does.
ANSWER = {"home": "/home/u", "user": "u", "swift": "6.4.3", "xtool": "7cc56c391a", "sdk": "ok", "usbmuxd": "1.1.1",
          "patches": "3 3", "auth": "Logged in.", "auth_key": "", "repo_ok": "1", "repo": "acc1ece 2026-12-08",
          "behind": "0", "compat_missing": "", "compat_flags": "", "compat_asc": "ok", "repo_head": "acc1ece",
          "repo_rel": "same", "repo_dirty": "0", "flutter": "3.38.0", "flutter_ios": "ok", "device": "",
          "bg": [], "_usb": [], "_rc": 0, "_out": ""}


class Label:
    def __init__(self):
        self.text, self.style = "…", "TLabel"

    def configure(self, text=None, style=None):
        self.text, self.style = text, style


class Var:
    def set(self, v):
        self.value = v


class Window(StatusMixin):
    """Only what _show_status touches."""
    def __init__(self):
        self.cfg = {"distro": "archlinux", "repo": "~/omarchy-apple-dev", "asc_key_id": "K"}
        self.st_labels = {k: Label() for k in KEYS}
        self.st_state, self.home, self.status = {}, None, {}
        self.sum_label, self.v_key_id, self.v_issuer = Label(), Var(), Var()
        self.details_shown, self.log, self.calls = True, [], []

    def logln(self, text, tag=None):
        self.log.append((text, tag))

    def toggle_details(self, show=None):
        pass

    def refresh_projects(self):
        self.calls.append("refresh_projects")

    def scan_jobs(self):
        self.calls.append("scan_jobs")


def test_all_lines_are_set_from_a_good_answer():
    w = Window()
    w._show_status(ANSWER)
    assert all(lb.text != "…" for lb in w.st_labels.values()), {k: lb.text for k, lb in w.st_labels.items()}
    assert w.st_labels["compat"].text == "scripts, flags and asc.py as expected"
    assert w.st_labels["compat"].style == "Ok.TLabel"
    assert w.st_labels["repo"].text == "acc1ece 2026-12-08 · up to date"
    assert w.sum_label.text == "✓ all good"
    assert w.calls == ["refresh_projects", "scan_jobs"]  # the first answer starts the project list and the job scan


@pytest.mark.parametrize("change, key, style, text_part", [
    ({"compat_missing": "ship.sh"}, "compat", "Bad.TLabel", "missing: ship.sh"),
    ({"compat_asc": "warn: asc.upload no longer uses urllib"}, "compat", "Warn.TLabel", "urllib"),
    ({"repo_rel": "newer", "behind": "44"}, "repo", "Warn.TLabel", "44 new commits, newer than checked"),
    ({"repo_dirty": "3"}, "repo", "Warn.TLabel", "3 locally changed files"),
    ({"repo_ok": ""}, "repo", "Bad.TLabel", "not found in ~/omarchy-apple-dev"),
    ({"repo_ok": ""}, "compat", "Warn.TLabel", "—"),
])
def test_compat_and_repo_lines(change, key, style, text_part):
    w = Window()
    w._show_status({**ANSWER, **change})
    assert w.st_labels[key].style == style
    assert text_part in w.st_labels[key].text


def test_summary_names_the_compatibility_problem():
    w = Window()
    w._show_status({**ANSWER, "compat_asc": "fail: asc.call is gone"})
    assert w.sum_label.text == "⚠ problem: Compatibility" and w.sum_label.style == "Bad.TLabel"


def test_no_answer_from_wsl():
    w = Window()
    w._show_status({"_out": "wsl: distro not found", "_usb": None})
    assert w.st_labels["wsl"].style == "Bad.TLabel"
    assert all(lb.text == "—" for k, lb in w.st_labels.items() if k != "wsl")
    assert w.log == [("wsl: distro not found", "err")]
