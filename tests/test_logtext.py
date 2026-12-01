"""ogui.helpers.LogText: the log panes are read-only for the keyboard, writable from code, and copy what is shown."""
import tkinter as tk

import pytest

from ogui.helpers import LogText


@pytest.fixture
def log():
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display for Tk")
    root.withdraw()
    w = LogText(root)
    yield w
    root.destroy()


def test_code_writes_but_the_widget_stays_read_only(log):
    log.insert("end", "one\n")
    log.insert("end", "two\n")
    assert log.get("1.0", "end-1c") == "one\ntwo\n"
    assert str(log.cget("state")) == "disabled"
    log.tk.call(log._w, "insert", "end", "typed")  # what a key binding does: ignored while disabled
    assert log.get("1.0", "end-1c") == "one\ntwo\n"
    log.delete("1.0", "end")
    assert log.get("1.0", "end-1c") == ""


def test_copy_selection_and_copy_all(log):
    log.insert("end", "first line\nsecond line\n")
    log.copy_selection()  # nothing selected: the clipboard is left alone
    log.tag_add("sel", "2.0", "2.6")
    log.copy_selection()
    assert log.clipboard_get() == "second"
    log.select_all()
    log.copy_selection()
    assert log.clipboard_get() == "first line\nsecond line\n"


def test_copy_skips_hidden_lines(log):
    log.tag_config("plain", elide=True)  # “Errors only”
    log.insert("end", "noise\n", ("plain",))
    log.insert("end", "error!\n", ("err",))
    log.copy_all()
    assert log.clipboard_get() == "error!\n"
