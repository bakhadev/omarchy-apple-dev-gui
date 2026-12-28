"""Status panel and the iPhone over usbipd."""
import ctypes
import subprocess
import threading
import time


from ogui.compat import COMPAT_SCRIPT, compat_status, repo_status
from ogui.config import NOWIN
from ogui.helpers import dec, usbipd_iphones
from ogui.scripts import BG_SCRIPT, STATUS_SCRIPT
from ogui.simulator import SIM_STATUS_SCRIPT, sim_status


class StatusMixin:
    # ------------------------------------------------------------ status
    def refresh_status(self):
        for lb in self.st_labels.values():
            lb.configure(text="checking…", style="TLabel")

        def work():
            rc, out = self.wsl_quiet(STATUS_SCRIPT + COMPAT_SCRIPT + SIM_STATUS_SCRIPT + BG_SCRIPT, timeout=120)
            st = {"bg": []}
            for line in out.splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    if k.strip() == "bg":
                        st["bg"].append(v.strip())
                    else:
                        st[k.strip()] = v.strip()
            st["_rc"] = rc
            st["_out"] = out
            st["_usb"] = usbipd_iphones()
            self.post("call", self._show_status, st)

        threading.Thread(target=work, daemon=True).start()

    def _set(self, key, text, ok):
        style = {True: "Ok.TLabel", False: "Bad.TLabel", None: "Warn.TLabel"}[ok]
        self.st_labels[key].configure(text=text, style=style)
        self.st_state[key] = ok

    TITLES = {"wsl": "WSL", "swift": "Swift", "xtool": "xtool", "sdk": "iOS SDK", "usbmuxd": "usbmuxd-wsl",
              "patches": "Swift patches", "auth": "Apple sign-in", "repo": "omarchy-apple-dev", "compat": "Compatibility",
              "flutter": "Flutter"}

    def _summarize(self):
        bad = [self.TITLES[k] for k, v in self.st_state.items() if k in self.TITLES and v is False]
        warn = [self.TITLES[k] for k, v in self.st_state.items() if k in self.TITLES and v is None]
        if bad:
            self.sum_label.configure(text="⚠ problem: " + ", ".join(bad), style="Bad.TLabel")
            self.toggle_details(True)
        elif warn:
            self.sum_label.configure(text="✓ working; notes: " + ", ".join(warn), style="Warn.TLabel")
        else:
            self.sum_label.configure(text="✓ all good", style="Ok.TLabel")

    def toggle_details(self, show=None):
        show = (not self.details_shown) if show is None else show
        if show and not self.details_shown:
            self.details.pack(fill="x", padx=6, pady=2, before=self.status_bar)
        elif not show and self.details_shown:
            self.details.pack_forget()
        self.details_shown = show
        self.details_btn.configure(text="Hide ▴" if show else "Details ▾")

    def _show_status(self, st):
        self.status = st
        if "home" not in st:
            self._set("wsl", f"no answer from {self.cfg['distro']}", False)
            self.logln(st.get("_out", "").strip(), "err")
            for k in self.st_labels:
                if k != "wsl":
                    self._set(k, "—", None)
            self._summarize()
            return
        first = self.home is None
        self.home = st["home"]
        self._set("wsl", f"{self.cfg['distro']} / {st.get('user')}", True)
        self._set("swift", st.get("swift") or "not found", bool(st.get("swift")))
        self._set("xtool", st.get("xtool") or "not found", bool(st.get("xtool")))
        self._set("sdk", "installed" if st.get("sdk") else "missing: run install-toolchain", bool(st.get("sdk")))
        self._set("usbmuxd", st.get("usbmuxd") or "stock (USB installs may fail)", bool(st.get("usbmuxd")) or None)
        try:
            done, total = (int(x) for x in st.get("patches", "").split())
        except ValueError:
            done = total = 0
        if not total:
            self._set("patches", "xcspecs not found (Swift Build)", None)
        elif done == total:
            self._set("patches", f"in place ({done})", True)
        else:
            self._set("patches", f"{done} of {total} in place: press “Repair”", False)
        auth = st.get("auth", "")
        self._set("auth", auth or "not signed in (xtool auth)", auth.startswith("Logged in"))
        ok, text = repo_status(st)
        self._set("repo", text if text is not None else f"not found in {self.cfg['repo']}: Settings → Browse", ok)
        ok, text = compat_status(st)
        self._set("compat", text, ok)
        usb = st.get("_usb")
        dev = st.get("device")
        if dev:
            self._set("iphone", "in WSL: " + dev, True)
        elif usb is None:
            self._set("iphone", "usbipd is not installed", False)
        elif usb:
            self._set("iphone", f"{usb[0]['busid']}: {usb[0]['state']} — “Connect iPhone”", None)
        else:
            self._set("iphone", "not connected to the PC", None)
        fv = st.get("flutter")
        if not fv:
            self._set("flutter", "no ~/flutter in WSL", None)
        elif fv == "initializing":
            self._set("flutter", "~/flutter is initializing (first run)", None)
        elif st.get("flutter_ios"):
            self._set("flutter", f"{fv} · ready", True)
        else:
            self._set("flutter", f"{fv} · needs “Set up Flutter”", None)
        ok, text = sim_status(st)
        self._set("sim", text, ok)
        bg = st.get("bg") or []
        self._set("bg", "; ".join(bg) if bg else "none", None if bg else True)
        if not self.cfg["asc_key_id"] and st.get("auth_key"):
            self.v_key_id.set(st["auth_key"])
            self.v_issuer.set(st.get("auth_issuer", ""))
        self._summarize()
        if first:
            self.refresh_projects()
            self.scan_jobs()

    # ------------------------------------------------------------ iPhone over usbipd
    def ensure_iphone(self):
        """Worker thread: share + attach the iPhone to WSL, wait until usbmuxd sees it."""
        devs = usbipd_iphones()
        if devs is None:
            self.logln("usbipd-win is not installed: https://github.com/dorssel/usbipd-win/releases", "err")
            return False
        if not devs:
            self.logln("No iPhone on USB. Plug in the cable, unlock the phone and tap “Trust”.", "err")
            return False
        d = devs[0]
        busid = d["busid"]
        self.logln(f"iPhone on bus {busid}: {d['state']}")
        if d["state"].startswith("Not shared"):
            self.logln("usbipd bind needs administrator rights once…")
            r = ctypes.windll.shell32.ShellExecuteW(None, "runas", "usbipd", f"bind --force --busid {busid}", None, 0)
            if r <= 32:
                self.logln("Administrator rights were refused.", "err")
                return False
            for _ in range(60):
                time.sleep(1)
                devs = usbipd_iphones() or []
                if devs and not devs[0]["state"].startswith("Not shared"):
                    break
            else:
                self.logln("usbipd bind did not work.", "err")
                return False
        if not (devs and devs[0]["state"].startswith("Attached")):
            if not (self.attach_proc and self.attach_proc.poll() is None):
                self.logln(f"usbipd attach --wsl --busid {busid} --auto-attach", "cmd")
                self.attach_proc = subprocess.Popen(
                    ["usbipd", "attach", "--wsl", "--busid", busid, "--auto-attach"],
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=NOWIN)
                ap = self.attach_proc

                def drain():
                    for raw in ap.stdout:
                        t = dec(raw).strip()
                        if t and "edevmon" not in t:
                            self.logln("usbipd: " + t)
                threading.Thread(target=drain, daemon=True).start()
        for _ in range(40):
            rc, out = self.wsl_quiet('timeout 8 "$PMD3" usbmux list 2>/dev/null', timeout=20)
            if '"UniqueDeviceID"' in out or '"Identifier"' in out or "DeviceName" in out:
                self.logln("WSL sees the iPhone.", "ok")
                return True
            time.sleep(1.5)
        self.logln("The iPhone is attached to WSL, but usbmuxd does not see it. Unlock the phone and confirm “Trust”.", "err")
        return False

    def attach_iphone_btn(self):
        if not self.guard():
            return
        self.set_busy(True, "Connecting iPhone")

        def work():
            self.ensure_iphone()
            self.post("call", self.set_busy, False)
            self.post("call", self.refresh_status)
        threading.Thread(target=work, daemon=True).start()
