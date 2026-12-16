"""업데이트 안정화: 조회 한도에 막히지 않는 버전 확인, 끊겨도 이어받기, 깨진 파일 거르기,
반쯤 바뀐 설치 폴더가 남지 않는 교체(준비 → 이름 바꾸기 → 켜짐 확인 → 되돌리기)."""
from __future__ import annotations

import hashlib
import io
import shutil
import subprocess
import sys
import urllib.error
import zipfile
from pathlib import Path

import pytest

from contractgen import updater
from contractgen.store import Library

WIN = pytest.mark.skipif(sys.platform != "win32", reason="Windows 의 PowerShell 로만 돈다 (CI windows-latest)")


class Resp(io.BytesIO):
    def __init__(self, data: bytes, status: int = 200, length: int | None = None, final: str = ""):
        super().__init__(data)
        self.status, self.headers, self._final = status, {"Content-Length": str(len(data) if length is None else length)}, final

    def geturl(self):
        return self._final

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_check_falls_back_when_api_is_limited():
    """GitHub API 가 조회 한도로 막혀도 릴리스 페이지 주소로 새 버전을 찾는다."""
    def limited(url):
        raise updater.UpdateError("GitHub 조회 한도를 넘었어요.")
    final = f"https://github.com/{updater.REPO}/releases/tag/v9.9.9"
    rel = updater.check(fetch=limited, redirect=lambda: updater.latest_by_redirect(lambda req, timeout: Resp(b"", final=final)))
    assert rel.version == "9.9.9" and rel.url.endswith(f"/releases/download/v9.9.9/{updater.ASSET}") and rel.size == 0
    same = f"https://github.com/{updater.REPO}/releases/tag/v0.0.1"
    assert updater.check(fetch=limited, redirect=lambda: updater.latest_by_redirect(lambda r, timeout: Resp(b"", final=same))) is None
    with pytest.raises(updater.UpdateError, match="조회 한도"):       # 둘 다 안 되면 처음 까닭을 알린다
        updater.check(fetch=limited, redirect=lambda: updater.latest_by_redirect(
            lambda r, timeout: Resp(b"", final=f"https://github.com/{updater.REPO}/releases")))


def test_download_resumes_and_verifies(tmp_path):
    """내려받다 끊기면 받은 데부터 이어받고, 크기·해시가 다르면 버린다."""
    data = bytes(range(256)) * 4000                                   # 1,024,000 바이트
    cut = 300_000
    calls = []

    def flaky(req, timeout):
        rng = req.headers.get("Range")
        calls.append(rng)
        if len(calls) == 1:
            return Resp(data[:cut], length=len(data))                 # 덜 오고 끊김
        if len(calls) == 2:
            raise urllib.error.URLError("reset")
        assert rng == f"bytes={cut}-"
        return Resp(data[cut:], status=206)
    rel = updater.Release("9.0.0", "https://example/a.zip", size=len(data), digest="sha256:" + hashlib.sha256(data).hexdigest())
    seen = []
    out = updater.download(rel, tmp_path / "a", progress=lambda g, t: seen.append((g, t)), opener=flaky, sleep=lambda s: None)
    assert out.read_bytes() == data and calls == [None, f"bytes={cut}-", f"bytes={cut}-"] and seen[-1] == (len(data), len(data))

    def no_range(req, timeout):                                       # 이어받기를 못 하는 서버 → 처음부터 다시
        calls.append(req.headers.get("Range"))
        return Resp(data[:cut], length=len(data)) if len(calls) == 4 else Resp(data)
    out = updater.download(rel, tmp_path / "b", opener=no_range, sleep=lambda s: None)
    assert out.read_bytes() == data

    bad = updater.Release("9.0.0", "https://example/a.zip", size=len(data), digest="sha256:" + "0" * 64)
    with pytest.raises(updater.UpdateError, match="달라요"):
        updater.download(bad, tmp_path / "c", opener=lambda req, timeout: Resp(data), sleep=lambda s: None)
    assert not (tmp_path / "c" / updater.ASSET).exists()

    def down(req, timeout):
        raise urllib.error.URLError("no route")
    with pytest.raises(updater.UpdateError, match="여러 번"):
        updater.download(rel, tmp_path / "d", opener=down, sleep=lambda s: None)


def test_extract_rejects_corrupt_zip(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        z.writestr("앱/앱.exe", b"MZ" + b"A" * 5000)
        z.writestr("앱/_internal/lib.bin", b"B" * 5000)
    raw = bytearray(buf.getvalue())
    i = raw.index(b"B" * 100)
    raw[i + 10] = ord("X")                                            # 내용 한 글자가 바뀐 zip (CRC 가 안 맞는다)
    zp = tmp_path / "bad.zip"
    zp.write_bytes(bytes(raw))
    with pytest.raises(updater.UpdateError, match="깨졌어요"):
        updater.extract(zp, tmp_path / "x", "앱.exe")
    assert not (tmp_path / "x" / "앱").exists()                        # 깨진 파일은 풀지 않는다


def test_marker_and_leftovers(tmp_path):
    lib = Library(tmp_path / "lib")
    updater.mark_started(lib, "9.9.9")
    assert (tmp_path / "lib" / updater.MARKER).read_text(encoding="utf-8") == "9.9.9"
    app, temp = tmp_path / "app", tmp_path / "temp"
    for d in ("_internal", "_internal.old", "_internal.new", "orphan.new", "temp_keep"):
        (app / d).mkdir(parents=True)
    (app / "a.exe").write_text("x")
    (app / "a.exe.old").write_text("x")
    (temp / "contract-update-old").mkdir(parents=True)
    (temp / "contract-update-fresh").mkdir()
    import os
    os.utime(temp / "contract-update-old", (0, 0))
    assert updater.clean_leftovers(app, temp) == 4
    assert sorted(p.name for p in app.iterdir()) == ["_internal", "a.exe", "orphan.new", "temp_keep"]   # 짝 없는 것은 둔다
    assert [p.name for p in temp.iterdir()] == ["contract-update-fresh"]
    fired = []
    updater.exit_soon(0.01, lambda: fired.append(1))
    import time
    time.sleep(0.2)
    assert fired == [1]


# ---------------------------------------------------------------- Windows: 실제 교체 스크립트
def _install(tmp_path, new_cmd: str = "", old_cmd: str = "@exit /b 0\r\n"):
    """예전 설치 폴더와 새 프로그램 폴더 (실행 파일은 .cmd — 켜지면 할 일을 적을 수 있다)."""
    target, work = tmp_path / "설치 폴더", tmp_path / "작업"
    new_dir = work / "new" / "앱"
    for d, marker, cmd in ((target, "old.txt", old_cmd), (new_dir, "new.txt", new_cmd or "@exit /b 0\r\n")):
        (d / "_internal" / "sub").mkdir(parents=True)
        (d / "_internal" / marker).write_text("x", encoding="utf-8")
        (d / "_internal" / "sub" / "big.bin").write_bytes(b"z" * 100_000)
        (d / "app.cmd").write_text(cmd, encoding="ascii")
    return target, work, new_dir


def _run(script: str, work: Path) -> subprocess.CompletedProcess:
    ps1 = work / "update.ps1"
    ps1.write_text(script, encoding="utf-8-sig")
    return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1)],
                          capture_output=True, timeout=180)


def _gone_pid() -> int:
    p = subprocess.Popen(["cmd", "/c", "exit"])
    p.wait()
    return p.pid


@WIN
def test_script_confirms_new_version_started(tmp_path):
    """새 버전이 켜져 표식을 남기면 예전 파일을 지우고 끝낸다."""
    marker, log = tmp_path / "update.ok", tmp_path / "update.log"
    target, work, new_dir = _install(tmp_path, new_cmd=f'@echo ok> "{marker}"\r\n')
    r = _run(updater.script(_gone_pid(), new_dir, target, "app.cmd", work, log, "9.9.9", marker, health_wait=30), work)
    text = log.read_text(encoding="utf-8-sig") if log.exists() else ""
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace") + text
    assert (target / "_internal" / "new.txt").exists() and not (target / "_internal" / "old.txt").exists(), text
    assert marker.exists() and "파일을 바꿨음" in text
    assert sorted(p.name for p in target.iterdir()) == ["_internal", "app.cmd"], text      # .old·.new 가 남지 않는다


@WIN
def test_script_rolls_back_when_new_version_does_not_start(tmp_path):
    """새 버전이 켜지지 않으면(표식이 안 생김) 예전 버전으로 되돌린다."""
    marker, log = tmp_path / "update.ok", tmp_path / "update.log"
    target, work, new_dir = _install(tmp_path)                        # 새 버전은 표식을 남기지 않는다
    r = _run(updater.script(_gone_pid(), new_dir, target, "app.cmd", work, log, "9.9.9", marker, health_wait=3), work)
    text = log.read_text(encoding="utf-8-sig") if log.exists() else ""
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace") + text
    assert (target / "_internal" / "old.txt").exists() and not (target / "_internal" / "new.txt").exists(), text
    assert "예전 버전으로 되돌림" in text
    assert sorted(p.name for p in target.iterdir()) == ["_internal", "app.cmd"], text


@WIN
def test_script_keeps_old_version_when_files_are_locked(tmp_path, monkeypatch):
    """파일이 잠겨 바꿀 수 없으면 설치 폴더를 반쯤 바뀐 채 두지 않고 예전 그대로 둔다."""
    log = tmp_path / "update.log"
    target, work, new_dir = _install(tmp_path)
    text = updater.script(_gone_pid(), new_dir, target, "app.cmd", work, log, "9.9.9").replace("$i -lt 30", "$i -lt 3")
    with open(target / "_internal" / "sub" / "big.bin", "rb"):       # 열어 둔 파일이 있으면 폴더 이름을 못 바꾼다
        r = _run(text, work)
    out = log.read_text(encoding="utf-8-sig") if log.exists() else ""
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace") + out
    assert (target / "_internal" / "old.txt").exists() and (target / "_internal" / "sub" / "big.bin").exists(), out
    assert "실패" in out and sorted(p.name for p in target.iterdir()) == ["_internal", "app.cmd"], out
