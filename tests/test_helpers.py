"""ogui.helpers: output decoding, bash path quoting, Windows ↔ WSL paths, `usbipd list` parsing."""
import subprocess
import os
import shutil

import pytest

from ogui.helpers import dec, linux_to_win, parse_usbipd, shpath, win_to_linux


@pytest.mark.parametrize("path, linux", [
    (r"\\wsl.localhost\archlinux\home\me\proj", "/home/me/proj"),
    (r"\\wsl$\archlinux\home\me", "/home/me"),
    (r"\\wsl.localhost\ArchLinux", "/"),              # distro root; the name matches without case
    ("//wsl.localhost/archlinux/opt/x", "/opt/x"),     # forward slashes from Tk's folder dialog
    (r"D:\Projects\My App", "/mnt/d/Projects/My App"),
    ("D:/", "/mnt/d"),
    ("c:", "/mnt/c"),
    ("/home/me", "/home/me"),                          # already a Linux path
    ("  /home/me  ", "/home/me"),
])
def test_win_to_linux(path, linux):
    assert win_to_linux(path, "archlinux") == linux


@pytest.mark.parametrize("linux, win", [
    ("/home/me/proj", r"\\wsl.localhost\archlinux\home\me\proj"),
    ("/", "\\\\wsl.localhost\\archlinux\\"),
    ("/mnt/d/Projects/My App", r"D:\Projects\My App"),   # a Windows drive: the drive itself, not through WSL
    ("/mnt/d", "D:\\"),
    ("/mnt/c/", "C:\\"),
    ("/mnt/wsl/x", r"\\wsl.localhost\archlinux\mnt\wsl\x"),  # not a drive letter
])
def test_linux_to_win(linux, win):
    assert linux_to_win(linux, "archlinux") == win


@pytest.mark.parametrize("linux", ["/home/me/my app", "/mnt/d/Projects/x", "/mnt/e", "/opt"])
def test_linux_to_win_round_trip(linux):
    assert win_to_linux(linux_to_win(linux, "archlinux"), "archlinux") == linux


def test_win_to_linux_other_distro():
    with pytest.raises(ValueError, match="another WSL distro"):
        win_to_linux(r"\\wsl.localhost\Ubuntu\home", "archlinux")


@pytest.mark.parametrize("path", ["relative/dir", r"\\server\share\x", "~/x"])
def test_win_to_linux_unrecognized(path):
    with pytest.raises(ValueError, match="unrecognized"):
        win_to_linux(path, "archlinux")


@pytest.mark.parametrize("path, quoted", [
    ("~", '"$HOME"'),
    ("", '"$HOME"'),
    ("~/omarchy-apple-dev", '"$HOME"/omarchy-apple-dev'),
    ("~/my app", '"$HOME"/\'my app\''),
    ("/opt/x", "/opt/x"),
    ("/a b/$(rm -rf x)", "'/a b/$(rm -rf x)'"),
])
def test_shpath(path, quoted):
    assert shpath(path) == quoted


@pytest.mark.skipif(os.name == "nt" or not shutil.which("bash"),
                    reason="needs a Linux bash (on Windows `bash` is the WSL launcher): run these in WSL")
@pytest.mark.parametrize("path", ["~/my app", "~/it's", "/tmp/$(echo pwned)", "~"])
def test_shpath_round_trip_in_bash(path):
    """bash expands the quoted form back to the path, with ~ as $HOME and nothing else run."""
    out = subprocess.run(["bash", "-c", f"HOME=/h; printf %s {shpath(path)}"], capture_output=True, text=True).stdout
    assert out == ("/h" + path[1:] if path.startswith("~") else path)


def test_dec_utf8_and_utf16():
    assert dec(b"") == ""
    assert dec("Привет ✓".encode()) == "Привет ✓"
    # wsl.exe writes its own messages in UTF-16LE
    assert dec("There is no distribution\r\n".encode("utf-16-le")) == "There is no distribution\r\n"


USBIPD = """\
Connected:
BUSID  VID:PID    DEVICE                                                        STATE
1-3    046d:c52b  Logitech USB Input Device, USB Input Device                   Not shared
2-1    05ac:12a8  Apple Mobile Device USB Composite Device, Apple Mobile Dev...  Shared
2-4    05AC:12a8  iPhone                                                        Attached

Persisted:
GUID                                  DEVICE
5c4bb3c1-0000-0000-0000-000000000000  05ac:12a8  Old iPhone                     Not shared
"""


def test_parse_usbipd_only_connected_apple_devices():
    assert parse_usbipd(USBIPD) == [
        {"busid": "2-1", "name": "Apple Mobile Device USB Composite Device, Apple Mobile Dev...", "state": "Shared"},
        {"busid": "2-4", "name": "iPhone", "state": "Attached"},
    ]


def test_parse_usbipd_nothing():
    assert parse_usbipd("") == []
    assert parse_usbipd("Connected:\nBUSID  VID:PID  DEVICE  STATE\n\nPersisted:\n") == []
