"""Small helpers: process output decoding, quiet runs, path conversion, tooltips, notifications, usbipd."""
import ctypes
import os
import re
import shlex
import subprocess

import tkinter as tk
from tkinter.scrolledtext import ScrolledText

from ogui.config import APPLE_VID, NOWIN


def dec(b):
    """wsl.exe prints its own messages in UTF-16LE, Linux programs in UTF-8."""
    if not b:
        return ""
    if len(b) > 3 and b.count(b"\x00") > len(b) // 4:
        return b.decode("utf-16-le", errors="replace").replace("\x00", "")
    return b.decode("utf-8", errors="replace")


def set_window_icon(root, ico_path):
    """Sharp title bar / taskbar icon at any display scaling. Tk's wm iconbitmap uses the FIRST frame of the .ico
    whatever size Windows asks for (at 125% that is 20 and 40 px), so it ends up stretched or squeezed. LoadImageW
    picks the frame closest to the size asked for; setting the window class icon gives it to every Tk dialog too."""
    try:
        root.iconbitmap(default=str(ico_path))  # the fallback, and the only way off Windows
    except tk.TclError:
        return
    try:
        u = ctypes.windll.user32
    except AttributeError:
        return
    P = ctypes.c_void_p
    u.GetParent.restype, u.GetParent.argtypes = P, [P]
    u.LoadImageW.restype = P
    u.LoadImageW.argtypes = [P, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    u.SetClassLongPtrW.restype, u.SetClassLongPtrW.argtypes = P, [P, ctypes.c_int, P]
    root.update_idletasks()
    hwnd = u.GetParent(root.winfo_id()) or root.winfo_id()
    # (GCLP_HICONSM, SM_CXSMICON), (GCLP_HICON, SM_CXICON); 1 = IMAGE_ICON, 0x10 = LR_LOADFROMFILE
    for index, metric in ((-34, 49), (-14, 11)):
        n = u.GetSystemMetrics(metric)
        icon = u.LoadImageW(None, str(ico_path), 1, n, n, 0x10)
        if icon:
            u.SetClassLongPtrW(hwnd, index, icon)


class LogText(ScrolledText):
    """A read-only text pane whose text can be selected and copied: Ctrl+C / Ctrl+Insert, Ctrl+A (also on a Russian
    layout) and a right-click menu. It stays “disabled”, so no key edits it; insert() and delete() from code still
    work. Copying skips lines hidden with elide (“Errors only”): what you see is what you copy."""
    COPY_KEYS = ("c", "C", "Cyrillic_es", "Cyrillic_ES", "Insert")
    SELECT_ALL_KEYS = ("a", "A", "Cyrillic_ef", "Cyrillic_EF")

    def __init__(self, master=None, **kw):
        super().__init__(master, state="disabled", **kw)
        # A disabled Text does not take the focus on a click, and without it Ctrl+C goes elsewhere
        self.bind("<Button-1>", lambda e: self.focus_set(), add=True)
        for key in self.COPY_KEYS:
            self.bind(f"<Control-Key-{key}>", lambda e: self.copy_selection() or "break")
        for key in self.SELECT_ALL_KEYS:
            self.bind(f"<Control-Key-{key}>", lambda e: self.select_all() or "break")
        self.menu = tk.Menu(self, tearoff=False)
        self.menu.add_command(label="Copy", accelerator="Ctrl+C", command=self.copy_selection)
        self.menu.add_command(label="Select all", accelerator="Ctrl+A", command=self.select_all)
        self.menu.add_separator()
        self.menu.add_command(label="Copy all", command=self.copy_all)
        self.bind("<Button-3>", self._popup)

    def insert(self, *args, **kw):
        return self._writable(super().insert, *args, **kw)

    def delete(self, *args, **kw):
        return self._writable(super().delete, *args, **kw)

    def _writable(self, fn, *args, **kw):
        self.configure(state="normal")
        try:
            return fn(*args, **kw)
        finally:
            self.configure(state="disabled")

    def visible_text(self, start, end):
        return self.tk.call(self._w, "get", "-displaychars", start, end)

    def _to_clipboard(self, text):
        if text:
            self.clipboard_clear()
            self.clipboard_append(text)

    def copy_selection(self):
        if self.tag_ranges("sel"):
            self._to_clipboard(self.visible_text("sel.first", "sel.last"))

    def copy_all(self):
        self._to_clipboard(self.visible_text("1.0", "end-1c"))

    def select_all(self):
        self.tag_add("sel", "1.0", "end-1c")

    def _popup(self, event):
        self.focus_set()
        self.menu.entryconfigure("Copy", state="normal" if self.tag_ranges("sel") else "disabled")
        self.menu.tk_popup(event.x_root, event.y_root)


def run_quiet(argv, timeout=60):
    try:
        p = subprocess.run(argv, capture_output=True, timeout=timeout, creationflags=NOWIN,
                           stdin=subprocess.DEVNULL)
        return p.returncode, dec(p.stdout) + dec(p.stderr)
    except FileNotFoundError:
        return 127, f"{argv[0]}: not found"
    except subprocess.TimeoutExpired:
        return 124, "timed out"


def shpath(p):
    """Quote a Linux path for bash, keeping a leading ~ expandable."""
    if p in ("~", ""):
        return '"$HOME"'
    if p.startswith("~/"):
        return '"$HOME"/' + shlex.quote(p[2:])
    return shlex.quote(p)


def win_to_linux(p, distro):
    """\\\\wsl.localhost\\<distro>\\home\\x -> /home/x ; D:\\x -> /mnt/d/x ; Linux paths unchanged."""
    p = p.strip()
    if p.startswith("/") and not p.startswith("//"):
        return p
    q = p.replace("/", "\\")
    m = re.match(r"^\\\\wsl(?:\.localhost|\$)\\([^\\]+)(\\.*)?$", q, re.I)
    if m:
        if m.group(1).lower() != distro.lower():
            raise ValueError(f"the folder is in another WSL distro ({m.group(1)})")
        return (m.group(2) or "\\").replace("\\", "/")
    m = re.match(r"^([A-Za-z]):\\?(.*)$", q)
    if m:
        rest = m.group(2).replace("\\", "/").rstrip("/")
        return f"/mnt/{m.group(1).lower()}" + ("/" + rest if rest else "")
    raise ValueError(f"unrecognized path {p}")


def linux_to_win(p, distro):
    """The Windows path of a Linux path, the reverse of win_to_linux: /mnt/d/x -> D:\\x (the drive itself, not
    through WSL: faster, and works while WSL is stopped); anything else -> \\\\wsl.localhost\\<distro>\\…"""
    m = re.match(r"^/mnt/([A-Za-z])(/.*)?$", p)
    if m:
        return m.group(1).upper() + ":\\" + (m.group(2) or "").strip("/").replace("/", "\\")
    return "\\\\wsl.localhost\\" + distro + p.replace("/", "\\")


class Tooltip:
    def __init__(self, widget, text):
        self.widget, self.text, self.tip = widget, text, None
        widget.bind("<Enter>", self.show, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<ButtonPress>", self.hide, add="+")

    def show(self, _=None):
        if self.tip:
            return
        x = self.widget.winfo_rootx() + 12
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        self.tip = tw = tk.Toplevel(self.widget)
        tw.wm_overrideredirect(True)
        tw.wm_geometry(f"+{x}+{y}")
        tk.Label(tw, text=self.text, justify="left", background="#ffffe0", relief="solid", borderwidth=1,
                 wraplength=420, padx=6, pady=4).pack()

    def hide(self, _=None):
        if self.tip:
            self.tip.destroy()
            self.tip = None


class FLASHWINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("hwnd", ctypes.c_void_p), ("dwFlags", ctypes.c_uint),
                ("uCount", ctypes.c_uint), ("dwTimeout", ctypes.c_uint)]


def windows_notify(root, title, message):
    """Flash the taskbar button until the window is focused, and show a Windows notification."""
    try:
        hwnd = int(root.wm_frame(), 16)
        fi = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd, 0x3 | 0xC, 0, 0)  # FLASHW_ALL | FLASHW_TIMERNOFG
        ctypes.windll.user32.FlashWindowEx(ctypes.byref(fi))
    except Exception:
        pass
    ps = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
          "$n=New-Object System.Windows.Forms.NotifyIcon;$n.Icon=[System.Drawing.SystemIcons]::Information;"
          "$n.Visible=$true;$n.ShowBalloonTip(10000,$env:OG_T,$env:OG_M,'Info');Start-Sleep 11;$n.Dispose()")
    try:
        subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                         env=dict(os.environ, OG_T=title, OG_M=message), creationflags=NOWIN,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def usbipd_iphones():
    """Apple devices usbipd sees on USB now: [{busid, name, state}], or None when usbipd is not installed."""
    rc, out = run_quiet(["usbipd", "list"], timeout=20)
    if rc == 127:
        return None
    return parse_usbipd(out)


def parse_usbipd(out):
    """The Apple devices (VID 05ac) in the “Connected:” section of `usbipd list` output."""
    res, section = [], None
    for line in out.splitlines():
        if line.startswith("Connected"):
            section = "c"
            continue
        if line.startswith("Persisted"):
            section = "p"
            continue
        m = re.match(r"^(\S+)\s+([0-9a-fA-F]{4}):([0-9a-fA-F]{4})\s+(.*?)\s{2,}(\S.*)$", line.rstrip())
        if section == "c" and m and m.group(2).lower() == APPLE_VID:
            res.append({"busid": m.group(1), "name": m.group(4).strip(), "state": m.group(5).strip()})
    return res
