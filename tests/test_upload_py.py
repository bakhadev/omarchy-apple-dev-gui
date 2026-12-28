"""scripts.UPLOAD_PY, the upload-progress hooks around asc.upload(), run against a fake asc module and a fake
urlopen: parts sent from several threads, one part's connection dropped once."""
import contextlib
import io
import sys
import time
import types
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import pytest

from ogui.scripts import UPLOAD_PY


def run_upload(tmp_path, monkeypatch, capsys, parts=4, threads=4, drop_part=0, drops=1):
    data = bytes(range(256)) * 400  # 102 400 bytes
    ipa = tmp_path / "app.ipa"
    ipa.write_bytes(data)
    received, attempts = {}, {}

    def fake_urlopen(req, *args, **kwargs):
        body = b""
        while True:  # http.client reads the body in blocks
            block = req.data.read(8192)
            if not block:
                break
            body += block
        off = int(req.get_header("X-offset"))
        attempts[off] = attempts.get(off, 0) + 1
        if off == drop_part and attempts[off] <= drops:
            raise ConnectionResetError("Connection reset by peer")
        received[off] = body
        return contextlib.nullcontext(io.BytesIO(b""))

    asc = types.ModuleType("asc")
    asc.API = "https://api.appstoreconnect.apple.com"
    calls = []

    def call(method, path, body=None):
        calls.append((method, path))
        if method == "GET" and path.startswith("/v1/buildUploads/"):
            return {"data": {"attributes": {"state": {"state": "COMPLETE"}}}}
        return {}

    def upload(path):  # the shape of asc.upload() since omarchy-apple-dev #245: parts in a thread pool
        d = open(path, "rb").read()
        size = len(d) // parts
        ops = [(i * size, size if i < parts - 1 else len(d) - i * size) for i in range(parts)]

        def part(op):
            off, ln = op
            req = urllib.request.Request("https://upload.example/part", data=d[off:off + ln], method="PUT",
                                         headers={"X-Offset": str(off)})
            with urllib.request.urlopen(req, timeout=600) as resp:
                resp.read()
        with ThreadPoolExecutor(max_workers=threads) as pool:
            list(pool.map(part, ops))
        asc.call("PATCH", "/v1/buildUploadFiles/f1", {})
        asc.call("GET", "/v1/buildUploads/u1")

    asc.call, asc.upload = call, upload
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(time, "sleep", lambda s: None)
    monkeypatch.setitem(sys.modules, "asc", asc)
    monkeypatch.setattr(sys, "argv", ["-", str(ipa)])
    ns = {"__name__": "__main__"}
    exec(compile(UPLOAD_PY, "UPLOAD_PY", "exec"), ns)
    joined = b"".join(received[k] for k in sorted(received))
    return data, joined, attempts, ns, calls, capsys.readouterr().out


def test_parallel_parts_with_one_dropped_connection(tmp_path, monkeypatch, capsys):
    data, joined, attempts, ns, calls, out = run_upload(tmp_path, monkeypatch, capsys)
    assert joined == data                       # every part arrived whole and in order
    assert attempts[0] == 2 and all(n == 1 for k, n in attempts.items() if k)
    assert ns["sent"] == len(data)              # the retried part was counted once, not twice
    assert "the connection dropped (Connection reset by peer); sending this part again in 5 s (attempt 2 of 4)" in out
    assert "upload: 100%" in out
    assert "== Apple is checking the upload ==" in out and "processing: COMPLETE" in out
    assert calls[-2:] == [("PATCH", "/v1/buildUploadFiles/f1"), ("GET", "/v1/buildUploads/u1")]


def test_single_part_single_thread(tmp_path, monkeypatch, capsys):
    data, joined, attempts, ns, calls, out = run_upload(tmp_path, monkeypatch, capsys, parts=1, threads=1, drops=0)
    assert joined == data and attempts == {0: 1} and ns["sent"] == len(data)
    assert "dropped" not in out and "upload: 100%" in out


def test_gives_up_after_the_last_attempt(tmp_path, monkeypatch, capsys):
    with pytest.raises(ConnectionResetError):
        run_upload(tmp_path, monkeypatch, capsys, parts=1, threads=1, drops=10)
    out = capsys.readouterr().out
    assert "attempt 4 of 4" in out and "attempt 5 of 4" not in out
