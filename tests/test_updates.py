"""ogui.updates: which GitHub release counts as newer."""
import pytest

from ogui.updates import (EXE_NAME, expected_sha256, is_newer, parse_release, parse_version, remove_old_exe,
                          restart_env, swap_exe)


@pytest.mark.parametrize("tag, version", [("v0.1.5", (0, 1, 5)), ("1.10.0", (1, 10, 0)), (" v2.0.0 ", (2, 0, 0)),
                                          ("v1.2", None), ("v1.2.3-beta", None), ("", None), (None, None)])
def test_parse_version(tag, version):
    assert parse_version(tag) == version


@pytest.mark.parametrize("tag, current, newer", [
    ("v0.1.6", "0.1.5", True), ("v0.2.0", "0.1.9", True), ("v0.1.10", "0.1.9", True),  # numbers, not text
    ("v0.1.5", "0.1.5", False), ("v0.1.4", "0.1.5", False),
    ("nightly", "0.1.5", False), ("v0.1.6", "dev", False),                               # unknown: never nag
])
def test_is_newer(tag, current, newer):
    assert is_newer(tag, current) is newer


# ---------------------------------------------------------------- self-update pieces

RELEASE = {"tag_name": "v0.1.7", "html_url": "https://github.com/x/y/releases/tag/v0.1.7", "assets": [
    {"name": EXE_NAME, "browser_download_url": "https://dl/exe"},
    {"name": EXE_NAME + ".sha256", "browser_download_url": "https://dl/sha"},
    {"name": "other.zip", "browser_download_url": "https://dl/zip"}]}


def test_parse_release():
    assert parse_release(RELEASE) == {"tag": "v0.1.7", "url": "https://github.com/x/y/releases/tag/v0.1.7",
                                      "exe": "https://dl/exe", "sha256": "https://dl/sha"}
    assert parse_release({"tag_name": "v1.0.0"})["exe"] is None


def test_expected_sha256():
    h = "A79C7AC6220ED8BE1FBB8D0BE287915A0720D3E50F29D26B7605E4A108327FEE"
    assert expected_sha256(f"{h}  {EXE_NAME}\r\n") == h.lower()
    with pytest.raises(ValueError):
        expected_sha256("not a hash")


def test_swap_exe(tmp_path):
    exe, new = tmp_path / EXE_NAME, tmp_path / (EXE_NAME + ".new")
    exe.write_text("old version")
    new.write_text("new version")
    (tmp_path / (EXE_NAME + ".old")).write_text("leftover from an earlier update")
    old = swap_exe(exe, new)
    assert exe.read_text() == "new version" and old.read_text() == "old version" and not new.exists()


def test_swap_exe_undone_when_the_new_file_is_missing(tmp_path):
    exe = tmp_path / EXE_NAME
    exe.write_text("old version")
    with pytest.raises(OSError):
        swap_exe(exe, tmp_path / "missing.new")
    assert exe.read_text() == "old version" and not (tmp_path / (EXE_NAME + ".old")).exists()


def test_restart_env():
    env = restart_env({"PATH": "x", "_PYI_ARCHIVE_FILE": "a", "_PYI_PARENT_PROCESS_LEVEL": "1", "_MEIPASS2": "m",
                       "APPDATA": "y"})
    assert env == {"PATH": "x", "APPDATA": "y", "PYINSTALLER_RESET_ENVIRONMENT": "1"}


def test_remove_old_exe(tmp_path):
    exe = tmp_path / EXE_NAME
    (tmp_path / (EXE_NAME + ".old")).write_text("x")
    remove_old_exe(exe, tries=1)
    assert not (tmp_path / (EXE_NAME + ".old")).exists()
    remove_old_exe(exe, tries=1)  # nothing left: no error
