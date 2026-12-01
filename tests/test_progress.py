"""ogui.progress: stage and percentage from task output, elapsed time, job start from its folder name."""
import time

import pytest

from ogui.progress import fmt_elapsed, job_start, parse_line, status_text


@pytest.mark.parametrize("line, stage", [
    ("== 9. Upload to App Store Connect ==", "Upload to App Store Connect"),
    ("== 3. Distribution identity and signature ==", "Distribution identity and signature"),
    ("  == 7. Package ==  ", "Package"),
    ("== Waiting for Apple's processing ==", "Waiting for Apple's processing"),  # no number
])
def test_stage_headers(line, stage):
    assert parse_line(line) == {"stage": stage}


@pytest.mark.parametrize("line, percent, label", [
    ("upload: 3/12 parts, 41% (52.3 / 127.6 MB)", 41, "Upload"),
    ("upload: 1/1 part, 100%", 100, "Upload"),
    ("Receiving objects:  45% (450/1000), 1.2 MiB | 3 MiB/s", 45, "Receiving objects"),
    ("remote: Resolving deltas: 100% (20/20)", 100, "Resolving deltas"),
])
def test_percent_lines(line, percent, label):
    assert parse_line(line) == {"percent": percent, "label": label}


@pytest.mark.parametrize("line", [
    "",
    "uploaded 1234 bytes in 3 part(s)",
    "== ",
    "====",
    "Compiling 45% of something",  # a percentage without a known format is not trusted
    "ok   Info.plist has CFBundleIdentifier",
])
def test_other_lines_are_ignored(line):
    assert parse_line(line) is None


@pytest.mark.parametrize("seconds, text", [(0, "0:00"), (7, "0:07"), (222, "3:42"), (3822, "1:03:42"), (-5, "0:00")])
def test_fmt_elapsed(seconds, text):
    assert fmt_elapsed(seconds) == text


def test_status_text():
    assert status_text("", None, "", 5) == "0:05"
    assert status_text("Package", None, "", 222) == "Package · 3:42"
    assert status_text("Upload to App Store Connect", 41, "Upload", 222) == "Upload 41% · 3:42"


def test_job_start_from_folder_name():
    assert job_start("20261201-182400-Distribute-app") == time.mktime((2026, 12, 1, 18, 24, 0, 0, 0, -1))
    assert job_start("odd-name", default=123.0) == 123.0
