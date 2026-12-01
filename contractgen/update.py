"""새 버전 확인·자동 업데이트.

릴리스는 main 에 올라간 버전(contractgen/__init__.py 의 __version__)으로 자동으로 만들어진다:
v<버전> 태그에 contract-generator-windows.zip. 저장소가 비공개라, 빌드 때 넣은 읽기 전용 GitHub 토큰
(Secrets 의 UPDATE_GITHUB_TOKEN → contractgen/_build_update.py)으로 릴리스 목록과 파일을 받는다.
토큰이 없거나 막혀 있으면 조용히 넘어간다. 시험판(pre-release)과 초안 릴리스는 알리지 않는다.

설치: 받은 zip 을 임시 폴더에 풀고, 프로그램이 끝나기를 기다렸다가 프로그램 폴더를 새 파일로 바꾼 뒤 다시 실행하는
PowerShell 스크립트를 띄운다. 등록한 서식·설정은 %LOCALAPPDATA% 에 있어 그대로 남는다.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from . import __version__

REPO = "kimjs3176-prog/contract-generator"
API = f"https://api.github.com/repos/{REPO}"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
APPS = {
    "contract": {"prefix": "v", "asset": "contract-generator-windows.zip",
                 "exe": "기술이전계약서 생성기.exe", "name": "기술이전계약서 생성기"},
}
TOKEN_MODULE = "contractgen._build_update"


def parse_version(text: str) -> tuple[int, ...] | None:
    """'v1.2.3', '1.2', '1.2.3-beta' → (1, 2, 3). 숫자 버전이 아니면 None."""
    m = re.match(r"^\s*(?:contract-)?v?(\d+(?:\.\d+)*)", text or "")
    if not m:
        return None
    nums = [int(x) for x in m.group(1).split(".")]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def is_newer(latest: str, current: str = __version__) -> bool:
    a, b = parse_version(latest), parse_version(current)
    return a is not None and b is not None and a > b


def token() -> str:
    """릴리스를 받을 GitHub 토큰: 환경변수 CONTRACT_UPDATE_TOKEN → 빌드 때 넣은 토큰."""
    if os.environ.get("CONTRACT_UPDATE_TOKEN"):
        return os.environ["CONTRACT_UPDATE_TOKEN"].strip()
    from .embedded_keys import embedded
    return embedded("github", TOKEN_MODULE) or ""


def _request(url: str, accept: str = "application/vnd.github+json", auth: bool = True) -> urllib.request.Request:
    headers = {"Accept": accept, "User-Agent": f"contract-generator/{__version__}", "X-GitHub-Api-Version": "2022-11-28"}
    tok = token() if auth else ""
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    return urllib.request.Request(url, headers=headers)


def latest_release(app: str = "contract", timeout: float = 5.0) -> dict | None:
    """그 프로그램의 최신 정식 릴리스. 인터넷이 막혔거나 권한이 없거나 릴리스가 없으면 None.
    {'tag', 'version', 'url', 'name', 'asset_id', 'asset_url', 'size'}"""
    spec = APPS[app]
    try:
        with urllib.request.urlopen(_request(f"{API}/releases?per_page=50"), timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:  # noqa: BLE001  (사내망 차단·오프라인·토큰 만료 등은 조용히 넘긴다)
        return None
    if isinstance(data, dict):                     # 예전 방식(releases/latest) 응답도 받아 준다
        data = [data]
    best = None
    for r in data if isinstance(data, list) else []:
        tag = r.get("tag_name") or ""
        if r.get("draft") or r.get("prerelease") or not tag.startswith(spec["prefix"]):
            continue
        ver = parse_version(tag)
        if ver is None:
            continue
        asset = next((a for a in r.get("assets") or [] if a.get("name") == spec["asset"]), None)
        if best is None or ver > best[0]:
            best = (ver, r, asset)
    if best is None:
        return None
    ver, r, asset = best
    return {"tag": r["tag_name"], "version": ".".join(map(str, ver)), "url": r.get("html_url") or RELEASES_PAGE,
            "name": r.get("name") or r["tag_name"],
            "asset_id": asset.get("id") if asset else None,
            "asset_url": asset.get("browser_download_url") if asset else None,
            "size": asset.get("size", 0) if asset else 0}


def check(current: str = __version__, skip: str = "", timeout: float = 5.0, app: str = "contract") -> dict | None:
    """새 버전이 있으면 릴리스 정보를, 없거나 '이 버전 건너뛰기'한 버전이면 None."""
    rel = latest_release(app, timeout)
    if rel and is_newer(rel["tag"], current) and rel["tag"] != skip:
        return rel
    return None


# ---------------------------------------------------------------- 내려받기
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def download(rel: dict, dest: str | Path, timeout: float = 60.0) -> Path:
    """릴리스의 zip 을 dest 에 받는다. 비공개 저장소는 API 로 받고, 넘겨주는 저장소 주소에서는 토큰을 빼고 받는다."""
    dest = Path(dest)
    if rel.get("asset_id") and token():
        opener = urllib.request.build_opener(_NoRedirect)
        req = _request(f"{API}/releases/assets/{rel['asset_id']}", accept="application/octet-stream")
        try:
            resp = opener.open(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code not in (301, 302, 303, 307, 308):
                raise
            resp = urllib.request.urlopen(_request(e.headers["Location"], accept="*/*", auth=False), timeout=timeout)
    elif rel.get("asset_url"):
        resp = urllib.request.urlopen(_request(rel["asset_url"], accept="*/*", auth=False), timeout=timeout)
    else:
        raise RuntimeError("릴리스에 프로그램 파일이 없어요.")
    with resp, open(dest, "wb") as f:
        while chunk := resp.read(1 << 20):
            f.write(chunk)
    if not zipfile.is_zipfile(dest):
        raise RuntimeError("받은 파일이 올바른 zip 이 아니에요.")
    return dest


# ---------------------------------------------------------------- 설치
def app_dir() -> Path | None:
    """설치된 exe 로 실행 중이면 그 프로그램 폴더 (개발 중 소스 실행이면 None)."""
    return Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else None


def can_self_update() -> bool:
    """이 PC에서 자동으로 바꿔 끼울 수 있는지: Windows 의 exe 실행이고 프로그램 폴더에 쓸 수 있어야 한다."""
    d = app_dir()
    if sys.platform != "win32" or d is None:
        return False
    try:
        with tempfile.NamedTemporaryFile(dir=d, prefix=".upd", delete=True):
            return True
    except OSError:
        return False


def extract(zip_path: str | Path, work: str | Path, exe: str) -> Path:
    """zip 을 풀고 exe 가 든 폴더를 돌려준다 (zip 맨 위 폴더 이름이 달라도 된다)."""
    work = Path(work)
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():                       # 경로 조작 막기
            target = (work / info.filename).resolve()
            if not str(target).startswith(str(work.resolve())):
                raise RuntimeError("zip 안의 경로가 올바르지 않아요.")
        z.extractall(work)
    hits = [p.parent for p in work.rglob(exe)]
    if not hits:
        raise RuntimeError(f"받은 파일에 {exe} 가 없어요.")
    return min(hits, key=lambda p: len(p.parts))


def _ps(s: str) -> str:
    return "'" + str(s).replace("'", "''") + "'"


def write_script(src: Path, dst: Path, exe: str, pid: int, work: Path) -> Path:
    """프로그램이 끝나면 dst 를 src 로 바꾸고 다시 실행하는 PowerShell 스크립트."""
    script = work / "install.ps1"
    log = work / "install.log"
    script.write_text("﻿" + f"""$ErrorActionPreference = 'SilentlyContinue'
$src = {_ps(src)}; $dst = {_ps(dst)}; $exe = {_ps(exe)}; $log = {_ps(log)}
while (Get-Process -Id {int(pid)} -ErrorAction SilentlyContinue) {{ Start-Sleep -Milliseconds 400 }}
Start-Sleep -Milliseconds 600
robocopy $src $dst /MIR /R:10 /W:1 /NFL /NDL /NJH /NJS /NP /LOG:$log | Out-Null
if ($LASTEXITCODE -ge 8) {{
  Add-Type -AssemblyName PresentationFramework
  [System.Windows.MessageBox]::Show("업데이트 파일을 바꾸지 못했어요. 새 버전 폴더를 엽니다. 압축을 푼 폴더를 직접 옮겨 주세요.", "업데이트") | Out-Null
  Start-Process explorer.exe $src
  exit 1
}}
Start-Process -FilePath (Join-Path $dst $exe) -WorkingDirectory $dst
""", encoding="utf-8")
    return script


def start_install(zip_path: str | Path, app: str) -> None:
    """받은 zip 으로 바꿔 끼우는 일을 띄운다. 부른 쪽은 곧바로 프로그램을 끝내야 한다."""
    if not can_self_update():
        raise RuntimeError("이 PC에서는 자동으로 바꿀 수 없어요 (프로그램 폴더에 쓸 권한이 없거나 설치된 exe 가 아님).")
    spec = APPS[app]
    work = Path(tempfile.mkdtemp(prefix="contractgen-update-"))
    src = extract(zip_path, work / "new", spec["exe"])
    script = write_script(src, app_dir(), spec["exe"], os.getpid(), work)
    flags = 0x00000008 | 0x00000200 | 0x08000000      # DETACHED_PROCESS | NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    subprocess.Popen(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
                      "-File", str(script)], creationflags=flags, close_fds=True)
