# Entry point of OmarchyAppleDevGUI.exe. Runs app.py (with the ogui/ package beside it) from
# the exe's folder when it is there (so the interface updates by editing/pulling, no rebuild),
# else the copy bundled into the exe. OMARCHY_GUI_BUNDLED=1 forces the bundled copy.
import os
import runpy
import sys
import traceback
from pathlib import Path

# Modules app.py uses: imported here so PyInstaller bundles them.
import ctypes, json, plistlib, queue, re, shlex, shutil, struct, subprocess, threading, time, webbrowser, zlib  # noqa
import urllib.request  # noqa
import tkinter, tkinter.ttk, tkinter.filedialog, tkinter.messagebox, tkinter.simpledialog, tkinter.scrolledtext  # noqa


def main():
    here = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
    src = here / "app.py"
    try:
        if src.exists() and not os.environ.get("OMARCHY_GUI_BUNDLED"):
            runpy.run_path(str(src), run_name="__main__")
        else:
            import app
            app.main()
    except SystemExit:
        raise
    except BaseException:
        from tkinter import messagebox
        messagebox.showerror("Omarchy Apple Dev GUI", "The interface failed to start:\n\n" + traceback.format_exc()[-3000:])


if __name__ == "__main__":
    main()
