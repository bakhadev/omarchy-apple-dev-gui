"""ogui.history and scripts.JOBS_LIST: the task history list."""
import os
import shutil
import subprocess
import time

import pytest

from ogui.history import duration_text, parse_jobs, result_text
from ogui.scripts import JOBS_DIR, JOBS_LIST

START = time.mktime(time.strptime("20261201-101500", "%Y%m%d-%H%M%S"))


def job(**kw):
    base = {"name": "20261201-101500-Run-App", "state": "done", "rc": "0", "title": "Run App",
            "end": None, "size": 0, "start": START}
    return {**base, **kw}


def test_parse_jobs():
    out = ("noise\n"
           f"J|20261201-101500-Run-App|done|0|{int(START) + 75}|1234|Run App on iPhone\n"
           "J|20261201-090000-Update|running|||99|Update omarchy-apple-dev\n"
           "J|weird-name|dead||||Title | with a bar\n")
    a, b, c = parse_jobs(out)
    assert a == {"name": "20261201-101500-Run-App", "state": "done", "rc": "0", "title": "Run App on iPhone",
                 "end": int(START) + 75, "size": 1234, "start": START}
    assert b["state"] == "running" and b["end"] is None and b["size"] == 99
    assert c["start"] is None and c["title"] == "Title | with a bar"


@pytest.mark.parametrize("kw, text, tag", [
    ({"rc": "0"}, "done ✔", "ok"), ({"rc": "130"}, "stopped", "warn"), ({"rc": "143"}, "stopped", "warn"),
    ({"rc": "2"}, "failed ✘ (exit 2)", "bad"), ({"state": "dead", "rc": ""}, "interrupted", "bad"),
    ({"state": "running", "rc": ""}, "running…", "run"),
])
def test_result_text(kw, text, tag):
    assert result_text(job(**kw)) == (text, tag)


@pytest.mark.parametrize("seconds, text", [(0, "0 s"), (59, "59 s"), (75, "1 min 15 s"), (3600, "1 h 00 min"),
                                           (5 * 3600 + 7 * 60 + 9, "5 h 07 min")])
def test_duration_text(seconds, text):
    assert duration_text(job(end=START + seconds)) == text


def test_duration_running_and_unknown():
    assert duration_text(job(state="running", end=None), now=START + 30) == "30 s"
    assert duration_text(job(state="dead", end=None)) == ""
    assert duration_text(job(start=None, end=START)) == ""


@pytest.mark.skipif(os.name == "nt" or not shutil.which("bash"), reason="needs a Linux bash: run in WSL")
def test_jobs_list_script(tmp_path):
    jobs = tmp_path / JOBS_DIR
    for name, files in (("20261201-090000-A", {"title": "Old task\n", "log": "x" * 10, "rc": "0\n"}),
                        ("20261201-100000-B", {"title": "Dead task\n", "log": "y", "pgid": "999999\n"}),
                        ("20261201-110000-C", {"title": "Failed task\n", "rc": "1\n"})):
        d = jobs / name
        d.mkdir(parents=True)
        for f, text in files.items():
            (d / f).write_text(text)
    os.utime(jobs / "20261201-090000-A", (1, 1))  # oldest directory last, as ls -t sorts
    r = subprocess.run(["bash", "-c", JOBS_LIST], capture_output=True, text=True, env={**os.environ, "HOME": str(tmp_path)})
    got = {j["name"]: j for j in parse_jobs(r.stdout)}
    assert got["20261201-090000-A"]["state"] == "done" and got["20261201-090000-A"]["size"] == 10
    assert result_text(got["20261201-100000-B"])[0] == "interrupted"
    assert result_text(got["20261201-110000-C"])[0] == "failed ✘ (exit 1)"
    assert got["20261201-110000-C"]["title"] == "Failed task" and got["20261201-110000-C"]["end"]
    assert list(got)[-1] == "20261201-090000-A"
