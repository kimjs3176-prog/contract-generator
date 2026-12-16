"""프로그램 안에서 새 버전 받기.

GitHub 릴리스(공개 저장소)의 최신 버전을 확인하고, zip 을 받아 풀어 둔 뒤,
프로그램이 끝나면 PowerShell 스크립트가 설치 폴더의 파일을 새 것으로 바꾸고 다시 실행한다.
- 교체에 실패하면 예전 파일(_internal)로 되돌린다.
- 설정·등록한 서식·거래처 기록은 %LOCALAPPDATA% 에 있어 그대로 남는다.
- exe 로 실행 중(PyInstaller)이고 설치 폴더에 쓸 수 있을 때만 자동 설치, 아니면 릴리스 페이지를 연다.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

from . import __version__

REPO = "kimjs3176-prog/contract-generator"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"
ASSET = "contract-generator-windows.zip"
TIMEOUT = 15


# 업데이트한 뒤 처음 켤 때 보여 줄 '바뀐 점' (새 버전을 낼 때 맨 위에 더한다)
CHANGES: dict[str, list[str]] = {
    "1.7.0": ["[특허 검색] 탭 — 번호(여러 건)나 낱말(발명의 명칭·출원인)로 특허만 찾아보고, 복사·엑셀 저장·계약서에 바로 넣기.",
              "실시기간이 특허 존속기간(출원일 + 20년, 실용신안 10년)을 넘으면 알려 줘요 — 한 건·엑셀 모두. "
              "조회하면 '출원일'이 채워져요.",
              "[계약 대장…] — 만든 계약이 자동으로 적혀요. 실시기간이 곧 끝나는 계약은 켤 때 위쪽에 알려 주고, 엑셀로 내보낼 수 있어요.",
              "엑셀 일괄 목록의 줄을 두 번 누르면 '한 건 만들기'로 불러와 고쳐서 만들 수 있어요.",
              "[미리보기] — 만들기 전에 계약서에 들어갈 값과 확인할 점을 한 화면으로 봐요.",
              "[법령 바로가기…] — 특허법·국가공무원 직무발명 규정 등 현행 법령·조문을 국가법령정보센터에서 바로 열어요.",
              "PDF는 저장됐는데 '만들지 못했어요'로 나올 수 있던 경우를 막았어요."],
    "1.6.7": ["엑셀 일괄 탭에도 [전체 초기화] — 읽어 들인 엑셀·계약 목록·만든 결과를 비워요 "
              "(기본 서식·옵션은 그대로, 만드는 중에는 누를 수 없어요).",
              "수량·단가에 '1만개'·'5천원'·'1억 2천만원'처럼 한글 단위를 써도 제대로 읽어요 — 예전엔 '1만'을 1로 읽어 "
              "실시료가 아주 작게 나왔어요. 개수·금액에 '1.5'처럼 소수가 있으면 확인할 점으로 알려 줘요."],
    "1.6.6": ["엑셀 백분율을 표시된 값대로 읽고, 잘못된 요율이 있으면 해당 계약서를 만들지 않아요.",
              "같은 폴더에서 다시 생성해도 기존 계약서·PDF·결과 엑셀을 보존하고 새 이름으로 저장해요."],
    "1.6.5": ["예정 실시료를 원 단위까지 정확히 계산해요 — 금액이 아주 클 때 드물게 1원 적게 나오던 문제를 고쳤어요.",
              "한글·엑셀에서 열어 둔 파일에 저장하면 까닭을 알려 줘요. 엑셀 일괄은 그 계약만 빼고 나머지를 만들고, "
              "열려 있는 '생성결과.xlsx' 대신 '생성결과 (2).xlsx'에 결과를 남겨요.",
              "엑셀·제품 표에 '1,000개'·'10,000원'처럼 단위를 붙여 적어도 숫자로 읽어요. 못 읽는 칸은 확인할 점으로 알려 줘요.",
              "특허 조회(KIPRIS)도 암호화 연결(HTTPS)로 해요 — 인증키가 그대로 네트워크에 오가지 않아요.",
              "설정·거래처 기록을 안전하게 저장해요 — 저장 중 꺼져도 파일이 깨지지 않고, 깨진 파일은 '.broken'으로 남겨 둬요."],
    "1.6.4": ["한 건 만들기 아래 줄에 [전체 초기화] — 실시권자·특허·실시기간·제품·계약일·특약사항을 한 번에 처음 상태로 "
              "(서식·설정·거래처 기록은 그대로, 누르면 한 번 확인해요)."],
    "1.6.3": ["업데이트 창이 깜빡이거나 사라졌다 다시 뜨던 문제를 고쳤어요 — 한 창에서 내려받기(MB)·풀기·다시 열기 단계를 보여 줘요.",
              "설치 중에는 창이 닫히거나 설치가 두 번 시작되지 않아요. 업데이트 후 안내는 프로그램 창이 뜬 뒤에 나와요."],
    "1.6.2": ["한 건 만들기도 특허가 등록인지 출원 중인지, 권리자(보유기관)가 어디인지, 제품이 몇 개인지에 맞춰 서식을 자동으로 골라요.",
              "특허 표에 '권리자' 칸이 생겼어요 (조회하면 채워지고 직접 고쳐도 돼요). 엑셀에도 '권리자' 열(선택)이 생겼어요.",
              "서식 이름 맨 앞 '기관명_'(예: 검역본부_…)이 권리자에 들어 있으면 그 기관 서식을 써요 — 직접 등록한 서식도 같아요."],
    "1.6.1": ["대표자가 바뀐 사업자도 현행 대표자를 자동으로 채워요 — 기업정보(변경 이력)·국민연금·거래처 기록·입력한 대표자 "
              "후보를 개업일자 후보(입력·기록·설립일·국민연금 적용일)와 함께 국세청 진위확인으로 맞춰 골라요.",
              "국세청으로 확인된 현행 대표자는 거래처 기록에 남고, 조회 결과의 예전 대표자로 덮어쓰지 않아요.",
              "엑셀 일괄도 같은 방식 — 엑셀의 대표자가 예전 대표자면 현행 대표자로 바꾸고 알려 줘요."],
    "1.6.0": ["개인사업자처럼 기업기본정보에 없는 사업자는 국민연금 가입 사업장 자료에서 상호·주소(대표자는 자료에 있으면)를 찾아요.",
              "국민연금 자료는 사업자번호 앞 6자리만 공개돼 후보를 확인해 골라요 (상호를 먼저 넣고 조회하면 그 상호로 좁혀 바로 채워요). "
              "채운 값은 [진위확인]으로 맞는지 확인하세요.",
              "[인증키 설정 › 키 확인]이 국민연금 사업장 조회도 시험하고 응답 항목을 보여 줘요.",
              "사업자 조회 아래에 참고 정보를 보여 줘요 — 개인: 업종·국민연금 가입자 수·적용일, 법인: 법인등록번호·설립일·업종·전화 등."],
    "1.5.3": ["머리줄 버전 옆 '바뀐 점'을 누르면 버전별로 바뀐 점을 볼 수 있어요.",
              "1.5.2 에서 프로그램 안 업데이트로 설치된 첫 버전이에요 — 이 안내가 보이면 자동 업데이트가 잘 된 거예요."],
    "1.5.2": ["전체 화면에서 '한 건 만들기'가 스크롤 없이 한 화면에 들어와요 (125% 배율 노트북 1536×800 포함).",
              "개업일자·진위확인을 대표자 줄로, 표의 줄 추가·지우기를 카드 머리줄로 옮겼어요.",
              "자동 업데이트가 내려받기만 하고 설치되지 않던 문제를 고쳤어요. 설치하지 못하면 다음에 켤 때 까닭을 알려 줘요."],
    "1.5.1": ["창 머리줄에 지금 버전을 보여 줘요.",
              "새 버전으로 업데이트한 뒤 처음 켜면 바뀐 점을 알려 줘요 (지금 보고 있는 이 안내)."],
    "1.5.0": ["인증키는 [인증키 설정…]에서 각자 넣어요 — [키 확인]으로 바로 시험할 수 있어요.",
              "프로그램 안에서 새 버전을 받아 설치해요 ([업데이트 확인])."],
}


def changes_since(previous: str, current: str = __version__) -> list[tuple[str, list[str]]]:
    """previous 다음부터 current 까지의 바뀐 점 [(버전, [항목])], 새 버전부터."""
    pv, cv = parse_version(previous), parse_version(current)
    return sorted(((v, items) for v, items in CHANGES.items() if pv < parse_version(v) <= cv),
                  key=lambda x: parse_version(x[0]), reverse=True)


def changelog_text(current: str = __version__, limit: int = 8) -> str:
    """지금 버전까지의 바뀐 점 (새 버전부터, 최근 limit 개 버전)."""
    lines = []
    for v, items in changes_since("0", current)[:limit]:
        lines.append(f"■ {v}" + ("  (지금 버전)" if v == current else ""))
        lines += [f"  · {x}" for x in items]
        lines.append("")
    return "\n".join(lines).strip()


def after_update_message(lib, current: str = __version__) -> str:
    """업데이트하고 처음 켰으면 안내 글, 아니면 빈 글. 지금 버전을 설정에 남긴다 (처음 설치면 조용히)."""
    last = lib.config().get("last_version", "")
    if last != current:
        lib.set_config(last_version=current)
    if not last or parse_version(last) >= parse_version(current):
        return ""
    lines = [f"{last} → {current} 로 업데이트했어요.", ""]
    for v, items in changes_since(last, current):
        lines.append(f"■ {v}")
        lines += [f"  · {x}" for x in items]
    return "\n".join(lines)


class UpdateError(RuntimeError):     # 화면에 그대로 보여 줄 오류
    pass


@dataclass
class Release:
    version: str          # 1.5.0
    url: str              # zip 내려받을 주소
    size: int = 0
    notes: str = ""
    page: str = RELEASES_PAGE


def parse_version(text: str) -> tuple[int, ...]:
    """'v1.4.0' / '1.4' → (1, 4, 0). 숫자가 없으면 (0,)."""
    nums = [int(n) for n in re.findall(r"\d+", (text or "").split("-")[0])[:3]]
    return tuple(nums + [0] * (3 - len(nums))) if nums else (0,)


def is_newer(latest: str, current: str = __version__) -> bool:
    return parse_version(latest) > parse_version(current)


def _get(url: str, accept: str = "application/vnd.github+json") -> bytes:
    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "contract-generator-updater"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise UpdateError("릴리스를 찾지 못했어요 (저장소가 비공개이거나 아직 릴리스가 없어요).") from e
        if e.code == 403:
            raise UpdateError("GitHub 조회 한도를 넘었어요. 잠시 뒤 다시 확인하세요.") from e
        raise UpdateError(f"업데이트 서버 오류 ({e.code}).") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise UpdateError("업데이트 서버에 연결하지 못했어요. 인터넷·사내 방화벽을 확인하세요.") from e


def latest_release(fetch=None) -> Release:
    """최신 릴리스 (zip 첨부가 있는 것)."""
    try:
        data = json.loads((fetch or _get)(LATEST))
    except ValueError as e:
        raise UpdateError("업데이트 정보를 읽지 못했어요.") from e
    asset = next((a for a in data.get("assets") or [] if a.get("name") == ASSET), None)
    if not asset:
        raise UpdateError("최신 릴리스에 설치 파일(zip)이 없어요.")
    return Release(version=str(data.get("tag_name", "")).lstrip("vV"), url=asset["browser_download_url"],
                   size=int(asset.get("size") or 0), notes=(data.get("body") or "").strip(),
                   page=data.get("html_url") or RELEASES_PAGE)


def check(fetch=None) -> Release | None:
    """새 버전이 있으면 그 릴리스, 없으면 None."""
    rel = latest_release(fetch)
    return rel if is_newer(rel.version) else None


# ---------------------------------------------------------------- 설치
def install_dir() -> Path | None:
    """exe 로 실행 중이면 설치 폴더 (exe 가 있는 곳), 소스로 실행 중이면 None."""
    if not getattr(sys, "frozen", False):
        return None
    return Path(sys.executable).resolve().parent


def can_self_update(folder: Path | None = None) -> bool:
    folder = folder or install_dir()
    if folder is None or sys.platform != "win32":
        return False
    probe = folder / ".update-probe"
    try:
        probe.write_text("x", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def download(rel: Release, dest: Path, progress=None, opener=None) -> Path:
    """zip 을 dest 폴더에 받는다. progress(받은 바이트, 전체 바이트)."""
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / ASSET
    req = urllib.request.Request(rel.url, headers={"User-Agent": "contract-generator-updater"})
    try:
        with (opener or urllib.request.urlopen)(req, timeout=60) as r, open(out, "wb") as f:
            total = int(r.headers.get("Content-Length") or rel.size or 0)
            got = 0
            while True:
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                got += len(chunk)
                if progress:
                    progress(got, total)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise UpdateError(f"새 버전을 내려받지 못했어요: {e}") from e
    if rel.size and out.stat().st_size != rel.size:
        raise UpdateError("내려받은 파일 크기가 맞지 않아요. 다시 시도하세요.")
    return out


def extract(zip_path: Path, dest: Path, exe_name: str) -> Path:
    """zip 을 풀고, exe_name 과 _internal 이 함께 든 폴더(새 프로그램 폴더)를 돌려준다."""
    try:
        with zipfile.ZipFile(zip_path) as z:
            root = dest.resolve()
            for m in z.infolist():                       # zip 밖으로 나가는 경로는 막는다
                target = (dest / m.filename).resolve()
                # 글 앞부분 비교(startswith)는 'new' 폴더 옆 'new2' 같은 폴더를 막지 못한다 → 경로로 비교
                if target != root and not target.is_relative_to(root):
                    raise UpdateError("설치 파일에 잘못된 경로가 있어요.")
            z.extractall(dest)
    except zipfile.BadZipFile as e:
        raise UpdateError("내려받은 설치 파일이 깨졌어요. 다시 시도하세요.") from e
    for exe in dest.rglob(exe_name):
        if (exe.parent / "_internal").is_dir():
            return exe.parent
    raise UpdateError("설치 파일 안에서 프로그램을 찾지 못했어요.")


def _ps(text: str) -> str:
    return "'" + str(text).replace("'", "''") + "'"


def script(pid: int, new_dir: Path, target: Path, exe_name: str, work: Path, log: Path | None = None,
           version: str = "") -> str:
    """프로그램이 끝나기를 기다렸다가 파일을 바꾸고 다시 실행하는 PowerShell 스크립트.
    log: 단계마다 남기는 기록 (설정 폴더에 두면 다음에 켰을 때 실패 까닭을 보여 줄 수 있다)."""
    log = log or (work / "update.log")
    return f"""$ErrorActionPreference = 'Stop'
$src = {_ps(new_dir)}
$dst = {_ps(target)}
$log = {_ps(log)}
function Log($m) {{ try {{ Add-Content -Path $log -Value ((Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + ' ' + $m) -Encoding UTF8 }} catch {{ }} }}
Log ('시작: ' + {_ps(version)} + ' 설치, 프로그램(PID {int(pid)})이 끝나기를 기다림')
for ($w = 0; $w -lt 120; $w++) {{
  if (-not (Get-Process -Id {int(pid)} -ErrorAction SilentlyContinue)) {{ break }}
  Start-Sleep -Milliseconds 500
}}
if (Get-Process -Id {int(pid)} -ErrorAction SilentlyContinue) {{ Log '60초가 지나도 프로그램이 끝나지 않음 — 그래도 시도' }}
Start-Sleep -Milliseconds 800
$int = Join-Path $dst '_internal'
$old = Join-Path $dst '_internal.old'
$ok = $false
for ($i = 0; $i -lt 15 -and -not $ok; $i++) {{
  try {{
    if (Test-Path $old) {{ Remove-Item $old -Recurse -Force }}
    if (Test-Path $int) {{ Rename-Item $int '_internal.old' }}
    Copy-Item -Path (Join-Path $src '*') -Destination $dst -Recurse -Force
    $ok = $true
  }} catch {{
    Log ('[' + $i + '] ' + $_)
    if ((Test-Path $old) -and -not (Test-Path $int)) {{ try {{ Rename-Item $old '_internal' }} catch {{ Log ('되돌리기 실패: ' + $_) }} }}
    Start-Sleep -Seconds 1
  }}
}}
if ($ok) {{
  Remove-Item $old -Recurse -Force -ErrorAction SilentlyContinue
  Log '파일을 바꿨음 — 새 버전으로 다시 실행'
}} else {{
  Log '실패: 파일을 바꾸지 못해 예전 버전을 그대로 둠'
}}
try {{ Start-Process -FilePath (Join-Path $dst {_ps(exe_name)}) -WorkingDirectory $dst }} catch {{ Log ('다시 실행하지 못함: ' + $_) }}
if ($ok) {{ Start-Sleep -Seconds 2; Remove-Item {_ps(work)} -Recurse -Force -ErrorAction SilentlyContinue }}
"""


def prepare(rel: Release, progress=None, opener=None, work: Path | None = None, stage=None) -> tuple[Path, Path]:
    """받아서 풀어 두고 (작업 폴더, 새 프로그램 폴더)를 돌려준다. 실제 교체는 launch() 로.
    stage(이름): 'download' → 'extract' 단계가 바뀔 때 부른다 (화면 표시용)."""
    target = install_dir()
    if target is None:
        raise UpdateError("소스로 실행 중이라 자동 설치를 할 수 없어요.")
    exe_name = Path(sys.executable).name
    work = work or Path(tempfile.mkdtemp(prefix="contract-update-"))
    if stage:
        stage("download")
    z = download(rel, work, progress, opener)
    if stage:
        stage("extract")
    new_dir = extract(z, work / "new", exe_name)
    return work, new_dir


# Windows 프로세스 만들기 플래그 (subprocess 에 없는 것은 숫자로)
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
CREATE_NO_WINDOW = 0x08000000


def launch(work: Path, new_dir: Path, log: Path | None = None, version: str = "", popen=None,
           target: Path | None = None, exe_name: str | None = None, pid: int | None = None) -> Path:
    """교체 스크립트를 띄운다. 부른 뒤에는 프로그램을 바로 끝내야 한다. 스크립트 경로를 돌려준다.
    프로그램이 끝날 때 함께 끝나지 않도록 부모의 작업(Job)에서 떼어 내고(되면), 입출력은 비워 둔다
    (창만 있는 exe 에는 콘솔 입출력이 없어 그대로 물려주면 실패할 수 있다)."""
    target = target or install_dir()
    exe_name = exe_name or Path(sys.executable).name
    ps1 = work / "update.ps1"
    ps1.write_text(script(pid or os.getpid(), new_dir, target, exe_name, work, log, version),
                   encoding="utf-8-sig")                                   # BOM: 한글 경로
    cmd = ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
           "-File", str(ps1)]
    popen = popen or subprocess.Popen
    # DETACHED_PROCESS(콘솔 없음)로 띄우면 PowerShell 이 시작하자마자 끝나 스크립트가 돌지 않았다 →
    # 보이지 않는 콘솔을 따로 주는 CREATE_NO_WINDOW 로. 출력·오류는 작업 폴더에 남긴다 (실패 까닭 확인용).
    base = CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    out = open(work / "powershell.txt", "wb")
    kw = dict(stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, close_fds=True, cwd=str(work))
    try:
        try:
            popen(cmd, creationflags=base | CREATE_BREAKAWAY_FROM_JOB, **kw)
        except OSError:                                # 작업(Job)이 떼어 내기를 막으면 그대로
            popen(cmd, creationflags=base, **kw)
    finally:
        out.close()                                    # 자식은 자기 핸들을 따로 가진다
    return ps1


def last_log_lines(log: Path, n: int = 8) -> str:
    try:
        return "\n".join(log.read_text(encoding="utf-8-sig", errors="replace").splitlines()[-n:])
    except OSError:
        return ""


def check_pending(lib, current: str = __version__) -> str:
    """지난번에 설치하려던 새 버전이 실제로 깔렸는지. 안 깔렸으면 사람이 읽을 안내(+기록), 아니면 빈 글."""
    want = lib.config().get("pending_update", "")
    if not want:
        return ""
    lib.set_config(pending_update="")
    if parse_version(current) >= parse_version(want):
        return ""
    tail = last_log_lines(Path(lib.home) / "update.log")
    return (f"새 버전 {want} 을(를) 설치하지 못하고 {current} 그대로예요.\n\n"
            + (f"설치 기록:\n{tail}\n\n" if tail else "설치 스크립트가 실행되지 않았어요 (보안 프로그램이 막았을 수 있어요).\n\n")
            + "프로그램 폴더를 바탕화면·문서 폴더처럼 쓸 수 있는 곳에 두고 다시 시도하거나, 릴리스 페이지에서 직접 받으세요.")


def cleanup(work: Path) -> None:
    shutil.rmtree(work, ignore_errors=True)
