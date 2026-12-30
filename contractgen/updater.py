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
import urllib.error
import urllib.parse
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
    "1.15.0": ["공동특허면 공유자에게 보낼 '실시허락 동의 알림 및 회신 요청' 공문을 만들어요. 권리자가 국가 말고 더 있으면 계약 특허 아래에 버튼이 나와요.",
               "엑셀로 여러 건을 만들 때도 공동특허의 공문을 계약서와 같은 폴더에 함께 만들어요 (끌 수 있어요)."],
    "1.14.0": ["계약 특허가 여럿이면 특허마다 계약서를 하나씩, 한 번에 만들어요 (한 건 만들기·엑셀 모두). 서식도 특허마다 맞춰 골라요.",
               "제품 표의 '특허' 칸에 몇 번째 특허의 제품인지 적으면 그 계약서에만 들어가요. 비우면 모든 계약서에 같은 실시료로 들어가요.",
               "예전처럼 한 계약서에 특허를 모두 넣으려면 '특허마다 계약서 따로'를 끄세요."],
    "1.13.1": ["기본 서식에서 기업이 날인할 자리를 주황색 네모칸으로 표시했어요: 실선은 계약할 때, 점선은 나중에 제출하는 서식(정산서 등)이에요."],
    "1.13.0": ["기본 서식을 개정 양식 5종으로 바꿨어요: 통상실시권(농촌진흥청) · 무상 · 전용실시권 · 출원 중 직무발명 · 농림축산검역본부.",
               "계약서 앞의 '수의계약신청서'도 입력한 값으로 함께 채워요 (전용실시권 양식에는 신청서가 없어요). "
               "행정정보 공동이용 동의 여부는 신청인이 답한 대로 골라 표시할 수 있고, 고르지 않으면 비워 둬요.",
               "연락처·법인등록번호·신청일·수의계약의 근거·행정정보 동의·최소실시료(전용) 칸이 생겼어요. 엑셀 양식에도 같은 칸이 있고, 예전 엑셀도 그대로 쓸 수 있어요.",
               "실시권자의 아무 칸(사업자등록번호·상호·대표자·주소·연락처 등)에 일부만 적어도 전에 쓴 거래처를 보여 주고, 고르면 나머지 칸을 채워요.",
               "무상·전용실시권 양식은 자동으로 고르지 않아요 — 서식 목록에서 직접 고르세요.",
               "예전 기본 서식 이름을 적어 둔 엑셀은 그에 맞는 새 양식으로 만들어요."],
    "1.12.1": ["거래처의 개업일자가 엑셀 가져오기나 계약서를 만들 때의 자동 저장으로 바뀌면, 예전 개업일자로 받은 '대표자 확인' 표시를 "
               "없애요. [진위확인]을 다시 하면 표시돼요."],
    "1.12.0": ["머리줄에 [거래처 목록…]: 계약서를 만들거나 조회할 때 자동으로 쌓인 거래처를 찾아보고, 추가·고치기·지우기를 할 수 있어요.",
               "거래처 목록에서 고른 곳을 바로 계약서의 실시권자 칸에 넣을 수 있어요.",
               "거래처를 엑셀로 내보내고 가져올 수 있어요 — 다른 PC로 옮기거나 여러 곳을 한 번에 넣을 때 쓰세요.",
               "특허 검색 결과의 [상세보기]를 누르면 KIPRIS 누리집의 그 특허 화면(공보 원문)이 브라우저로 열려요."],
    "1.11.0": ["제품·특허 표에 엑셀·한글 표에서 복사한 여러 칸을 Ctrl+V 로 한 번에 붙여 넣을 수 있어요.",
               "계약 특허 표에 [상태 확인] 단추: 표의 특허를 다시 조회해 소멸·거절된 것과 번호·명칭이 다른 것을 알려 줘요.",
               "명칭 검색·특허 검색에 '등록 특허만'을 넣었어요. 긴 명칭을 통째로 넣어도 찾아요.",
               "엑셀 일괄: 명칭만 적은 특허는 똑같은 명칭이 한 건이면 출원번호를 찾아 넣고, 여러 건이면 후보를 알려 줘요.",
               "엑셀 읽기: 빈 줄이 있어도 안내하는 행 번호가 엑셀과 맞고, 머리글 위에 제목 줄이 있어도 읽어요. 수식 오류(#N/A) 칸은 비우고 알려 줘요.",
               "숫자·날짜 읽기: '1 000'·'1E+5'를 제대로 읽고, '1000~2000'처럼 정할 수 없는 값은 고치라고 알려 줘요.",
               "엑셀 일괄: 만드는 중에 [중지]할 수 있고, 목록을 오른쪽 클릭하면 만든 계약서 열기·불러오기·확인할 점 복사가 나와요.",
               "같은 특허를 두 번 적었거나 주소가 비었거나 실시기간이 50년을 넘으면 알려 줘요.",
               "조회 서버가 잠깐 끊기면 한 번 더 해 보고, 사용량을 다 쓴 것과 키가 틀린 것을 구분해 알려 줘요.",
               "엑셀 일괄: 같은 계약번호에 다른 상호·사업자번호·날짜 등이 섞여 있으면 몇 번째 줄인지 알려 줘요.",
               "잘못 적은 계약일·실시기간, 꼴이 맞지 않는 출원·등록번호를 알려 줘요.",
               "계약일이 실시 시작일보다 늦거나 똑같은 제품을 두 번 적으면 알려 줘요."],
    "1.10.0": ["'한 건 만들기'에 입력하던 내용을 자동으로 저장해요. 창을 닫거나 PC 가 꺼져도 다음에 켤 때 이어서 할 수 있어요.",
               "엑셀 일괄: 다 적은 특허도 KIPRIS 로 확인해 소멸·거절된 특허와, 등록번호·명칭이 다른 것을 알려 줘요.",
               "사업자등록번호를 잘못 치면 바로 알려 줘요 (인증키가 없어도 돼요)."],
    "1.9.0": ["자동 업데이트: 켤 때 새 버전이 있으면 뒤에서 알아서 받아 두고, 다음에 프로그램을 켤 때 저절로 설치해요. "
              "버튼이 [새 버전 x 준비됨]으로 바뀌면 눌러서 바로 다시 시작해 설치할 수도 있어요.",
              "자동 업데이트는 업데이트 안내 창 아래 칸에서 끄고 켤 수 있어요 (끄면 예전처럼 버튼을 눌러 설치).",
              "업데이트 안정성: 창이 여러 개 켜져 있거나 설치 중에 다시 켜도 꼬이지 않고, 실패한 버전은 저절로 되풀이하지 않아요.",
              "계약 특허 칸에 발명의 명칭(일부)을 넣으면 찾은 특허 목록에서 골라 넣을 수 있어요.",
              "서식 목록을 두 번 누르면 서식 파일이 바로 열려요. 오른쪽 클릭하면 이름 바꾸기·서식 목록에 복사·"
              "다른 이름으로 저장 같은 메뉴가 나와요."],
    "1.8.2": ["계약서 마지막 쪽 서명란(농진원·실시권자)의 줄 간격을 넓혀 인장을 찍기 편해졌어요.",
              "서식 목록을 접어 둘 수 있어요 — 평소에는 고른 서식 이름만 보이고 [목록 펼치기]로 바꿔요. "
              "노트북 화면에서도 계약 특허 표와 특약사항 칸이 가려지지 않아요.",
              "[특허 검색] 탭에서는 서식 목록을 숨겨 검색 결과를 더 넓게 보여 줘요.",
              "계약 특허 표의 열 너비를 글자에 맞췄어요. 소멸·거절 특허는 줄 전체를 빨갛게, 번호 앞에 ⚠ 표시."],
    "1.8.1": ["[계약 대장…]을 [만든 계약…]으로 간소화했어요 — 최근 만든 계약을 찾아 파일을 열거나, 내용을 다시 불러와 고쳐 만들고, "
              "엑셀로 내보내요. 만료 알림·갱신 계약·갱신용 엑셀·백업·가져오기는 뺐어요.",
              "목록은 최근 300건까지만 남겨요."],
    "1.8.0": ["특허를 조회하면 등록상태가 소멸·거절·취하·포기·무효일 때 빨갛게 표시하고, 미리보기·만들기·엑셀 일괄에서 "
              "'계약할 수 있는 특허인지 확인하세요'라고 알려 줘요.",
              "[계약 대장…] → [갱신용 엑셀…] — 곧 끝나는(또는 고른) 계약 여러 건을 갱신 내용으로 엑셀 일괄 양식에 적어 "
              "[엑셀로 여러 건 만들기]에 바로 불러와요.",
              "[계약 대장…] → [백업·가져오기] — 대장을 파일로 백업하고, 다른 PC의 백업을 가져와 합쳐요.",
              "[특허 검색]에서 줄을 두 번 누르면 요약·출원인·출원일·등록일·존속기간 만료 예정을 한 화면으로 봐요."],
    "1.7.2": ["[계약 대장…]에서 [불러오기] — 만들었던 계약의 내용을 '한 건 만들기'에 그대로 불러와 고쳐서 다시 만들어요.",
              "[계약 대장…]에서 [갱신 계약 만들기] — 같은 내용에 실시 시작일만 앞 계약이 끝난 다음 날로 맞춰 불러와요. "
              "(이 버전부터 만든 계약은 주소·제품까지 모두 불러와요)",
              "프로그램을 켜면 바로 사업자등록번호 칸에서 입력을 시작해요."],
    "1.7.1": ["업데이트가 더 안정적이에요 — 새 파일을 모두 옮겨 확인한 뒤 한꺼번에 바꾸고, 새 버전이 켜지지 않으면 예전 버전으로 되돌려요.",
              "내려받다 끊기면 이어서 다시 받고, 받은 파일이 온전한지 확인한 뒤 설치해요.",
              "기관 인터넷에서 '새 버전 확인'이 막히던 경우(GitHub 조회 한도)에도 다른 길로 확인해요.",
              "프로그램 창이 여러 개 열려 있어도 모두 닫힌 뒤에 바꿔요. 업데이트가 남긴 임시 파일은 알아서 치워요."],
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
    digest: str = ""      # 'sha256:…' (GitHub 이 알려 주면) — 내려받은 파일 확인용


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
        if e.code in (403, 429):
            raise UpdateError("GitHub 조회 한도를 넘었어요. 잠시 뒤 다시 확인하세요.") from e
        raise UpdateError(f"업데이트 서버 오류 ({e.code}).") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise UpdateError("업데이트 서버에 연결하지 못했어요. 인터넷·사내 방화벽을 확인하세요.") from e


def latest_release(fetch=None) -> Release:
    """최신 릴리스 (zip 첨부가 있는 것) — GitHub API."""
    try:
        data = json.loads((fetch or _get)(LATEST))
    except ValueError as e:
        raise UpdateError("업데이트 정보를 읽지 못했어요.") from e
    asset = next((a for a in data.get("assets") or [] if a.get("name") == ASSET), None)
    if not asset:
        raise UpdateError("최신 릴리스에 설치 파일(zip)이 없어요.")
    return Release(version=str(data.get("tag_name", "")).lstrip("vV"), url=asset["browser_download_url"],
                   size=int(asset.get("size") or 0), notes=(data.get("body") or "").strip(),
                   page=data.get("html_url") or RELEASES_PAGE, digest=str(asset.get("digest") or ""))


def latest_by_redirect(opener=None) -> Release:
    """API 없이 최신 릴리스 찾기 — 릴리스 페이지의 '최신' 주소가 넘겨 주는 곳(…/releases/tag/v1.2.3)에서 버전을 읽는다.
    GitHub API 는 한 IP 에서 한 시간에 60번까지만 돼, 여럿이 같은 회선을 쓰는 기관에서는 자주 막힌다. 이 길은 막히지 않는다."""
    req = urllib.request.Request(RELEASES_PAGE, headers={"User-Agent": "contract-generator-updater"})
    try:
        with (opener or urllib.request.urlopen)(req, timeout=TIMEOUT) as r:
            final = r.geturl()
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise UpdateError("업데이트 서버에 연결하지 못했어요. 인터넷·사내 방화벽을 확인하세요.") from e
    m = re.search(r"/releases/tag/([^/?#]+)", final or "")
    if not m:
        raise UpdateError("릴리스를 찾지 못했어요 (아직 릴리스가 없어요).")
    tag = urllib.parse.unquote(m.group(1))
    return Release(version=tag.lstrip("vV"), url=f"https://github.com/{REPO}/releases/download/{tag}/{ASSET}",
                   page=f"https://github.com/{REPO}/releases/tag/{tag}")


def check(fetch=None, redirect=None) -> Release | None:
    """새 버전이 있으면 그 릴리스, 없으면 None. API 가 막히면(조회 한도·서버 오류) 릴리스 페이지 주소로 다시 확인한다."""
    try:
        rel = latest_release(fetch)
    except UpdateError as first:
        try:
            rel = (redirect or latest_by_redirect)()
        except UpdateError:
            raise first from None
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


DOWNLOAD_TRIES = 4


def download(rel: Release, dest: Path, progress=None, opener=None, sleep=None) -> Path:
    """zip 을 dest 폴더에 받는다. progress(받은 바이트, 전체 바이트).
    중간에 끊기면 받은 데까지 이어서 다시 받는다 (최대 DOWNLOAD_TRIES 번). 크기·해시가 다르면 받은 파일을 버린다."""
    import hashlib
    import time
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / ASSET
    out.unlink(missing_ok=True)
    last: Exception | None = None
    done = False
    for attempt in range(DOWNLOAD_TRIES):
        have = out.stat().st_size if out.exists() else 0
        headers = {"User-Agent": "contract-generator-updater"}
        if have:
            headers["Range"] = f"bytes={have}-"
        req = urllib.request.Request(rel.url, headers=headers)
        try:
            with (opener or urllib.request.urlopen)(req, timeout=60) as r:
                if have and getattr(r, "status", 200) != 206:      # 이어받기를 못 하는 응답 → 처음부터
                    have = 0
                length = int(r.headers.get("Content-Length") or 0)
                total = (have + length) if length else int(rel.size or 0)
                with open(out, "ab" if have else "wb") as f:
                    got = have
                    while True:
                        chunk = r.read(256 * 1024)
                        if not chunk:
                            break
                        f.write(chunk)
                        got += len(chunk)
                        if progress:
                            progress(got, total)
            if total and out.stat().st_size < total:               # 서버가 말한 크기보다 덜 왔다 → 이어받기
                raise OSError(f"연결이 끊겼어요 ({out.stat().st_size:,}/{total:,}바이트)")
            done = True
            break
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 416:                                      # 이어받을 범위가 맞지 않음 → 처음부터
                out.unlink(missing_ok=True)
            elif e.code in (401, 403, 404):                        # 다시 해도 같다
                break
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            last = e
        if attempt + 1 < DOWNLOAD_TRIES:
            (sleep or time.sleep)(1.5 * (attempt + 1))
    if not done:
        out.unlink(missing_ok=True)
        raise UpdateError(f"새 버전을 내려받지 못했어요 (여러 번 다시 시도했어요): {last}")
    if rel.size and out.stat().st_size != rel.size:
        out.unlink(missing_ok=True)
        raise UpdateError("내려받은 파일 크기가 맞지 않아요. 다시 시도하세요.")
    if rel.digest.lower().startswith("sha256:"):
        h = hashlib.sha256()
        with open(out, "rb") as f:
            for block in iter(lambda: f.read(1024 * 1024), b""):
                h.update(block)
        if h.hexdigest() != rel.digest.split(":", 1)[1].strip().lower():
            out.unlink(missing_ok=True)
            raise UpdateError("내려받은 파일이 릴리스의 파일과 달라요 (내려받는 중에 깨졌을 수 있어요). 다시 시도하세요.")
    return out


def extract(zip_path: Path, dest: Path, exe_name: str) -> Path:
    """zip 을 풀고, exe_name 과 _internal 이 함께 든 폴더(새 프로그램 폴더)를 돌려준다.
    풀기 전에 zip 안의 파일이 온전한지(CRC) 모두 확인한다 — 깨진 파일로 프로그램을 바꾸지 않게."""
    try:
        with zipfile.ZipFile(zip_path) as z:
            root = dest.resolve()
            for m in z.infolist():                       # zip 밖으로 나가는 경로는 막는다
                target = (dest / m.filename).resolve()
                # 글 앞부분 비교(startswith)는 'new' 폴더 옆 'new2' 같은 폴더를 막지 못한다 → 경로로 비교
                if target != root and not target.is_relative_to(root):
                    raise UpdateError("설치 파일에 잘못된 경로가 있어요.")
            bad = z.testzip()
            if bad:
                raise UpdateError(f"내려받은 설치 파일이 깨졌어요 ({bad}). 다시 시도하세요.")
            z.extractall(dest)
    except (zipfile.BadZipFile, EOFError, zlib_error()) as e:
        raise UpdateError("내려받은 설치 파일이 깨졌어요. 다시 시도하세요.") from e
    for exe in dest.rglob(exe_name):
        if (exe.parent / "_internal").is_dir():
            return exe.parent
    raise UpdateError("설치 파일 안에서 프로그램을 찾지 못했어요.")


def zlib_error():
    import zlib
    return zlib.error


def _ps(text: str) -> str:
    return "'" + str(text).replace("'", "''") + "'"


MARKER = "update.ok"        # 새 버전이 켜지면 설정 폴더에 남기는 표식 — 교체 스크립트가 보고 '잘 켜졌다'고 판단한다


def script(pid: int, new_dir: Path, target: Path, exe_name: str, work: Path, log: Path | None = None,
           version: str = "", marker: Path | None = None, health_wait: int = 120) -> str:
    """프로그램이 끝나기를 기다렸다가 파일을 바꾸고 다시 실행하는 PowerShell 스크립트.

    설치 폴더가 반쯤 바뀐 채 남지 않게 '준비 → 한 번에 바꾸기 → 확인' 순서로 한다.
      1) 새 파일을 설치 폴더 안에 '이름.new'로 미리 복사하고 원본과 크기를 맞춰 본다 (프로그램이 켜져 있어도 된다).
      2) 프로그램이 끝나면 '이름' → '이름.old', '이름.new' → '이름' 으로 이름만 바꾼다 (복사가 없어 금방 끝난다).
         하나라도 안 되면 모두 되돌린다.
      3) marker 가 있으면 새 버전을 켠 뒤 표식 파일을 기다린다 — health_wait 초 안에 안 생기면 예전 버전으로 되돌린다.
    log: 단계마다 남기는 기록 (설정 폴더에 두면 다음에 켰을 때 실패 까닭을 보여 줄 수 있다)."""
    log = log or (work / "update.log")
    return f"""$ErrorActionPreference = 'Stop'
$src = {_ps(new_dir)}
$dst = {_ps(target)}
$log = {_ps(log)}
$exe = Join-Path $dst {_ps(exe_name)}
$marker = {_ps(marker or "")}
$appPid = {int(pid)}
function Log($m) {{ try {{ Add-Content -LiteralPath $log -Value ((Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + ' ' + $m) -Encoding UTF8 }} catch {{ }} }}
function Others() {{
  $found = @()
  foreach ($p in @(Get-Process -ErrorAction SilentlyContinue)) {{
    try {{ if ($p.Id -ne $PID -and $p.Path -and ($p.Path -ieq $exe)) {{ $found += $p }} }} catch {{ }}
  }}
  return ,$found
}}
function Measure-Item($p) {{
  if (Test-Path -LiteralPath $p -PathType Container) {{
    $n = 0; $s = 0
    foreach ($f in @(Get-ChildItem -LiteralPath $p -Recurse -Force -File)) {{ $n++; $s += $f.Length }}
    return ('' + $n + '/' + $s)
  }}
  return ('1/' + (Get-Item -LiteralPath $p -Force).Length)
}}
function Remove-New() {{
  foreach ($n in $names) {{
    $new = Join-Path $dst ($n + '.new')
    if (Test-Path -LiteralPath $new) {{ Remove-Item -LiteralPath $new -Recurse -Force -ErrorAction SilentlyContinue }}
  }}
}}
function Restore-Old() {{
  # '.old' 가 있는 항목은 바꾸던 중이거나 바꾼 것 — 예전 것으로 되돌린다
  foreach ($n in $names) {{
    $cur = Join-Path $dst $n; $old = Join-Path $dst ($n + '.old'); $new = Join-Path $dst ($n + '.new')
    if (Test-Path -LiteralPath $old) {{
      for ($r = 0; $r -lt 20; $r++) {{
        try {{
          if (Test-Path -LiteralPath $cur) {{
            if (Test-Path -LiteralPath $new) {{ Remove-Item -LiteralPath $new -Recurse -Force }}
            Rename-Item -LiteralPath $cur -NewName ($n + '.new')
          }}
          Rename-Item -LiteralPath $old -NewName $n
          break
        }} catch {{ Log ('되돌리기 [' + $r + '] ' + $n + ': ' + $_); Start-Sleep -Milliseconds 500 }}
      }}
    }}
    elseif ((Test-Path -LiteralPath $cur) -and -not (Test-Path -LiteralPath $new)) {{
      # 예전에 없던 새 항목을 이미 넣은 경우 — 다시 '.new' 로 돌려 둔다
      try {{ Rename-Item -LiteralPath $cur -NewName ($n + '.new') }} catch {{ Log ('되돌리기 ' + $n + ': ' + $_) }}
    }}
  }}
}}
function Start-App() {{
  try {{ return (Start-Process -FilePath $exe -WorkingDirectory $dst -PassThru) }} catch {{ Log ('다시 실행하지 못함: ' + $_); return $null }}
}}

Log ('시작: ' + {_ps(version)} + ' 설치, 프로그램(PID ' + $appPid + ')')
$names = @(Get-ChildItem -LiteralPath $src -Force | ForEach-Object {{ $_.Name }})

# 1) 준비: 새 파일을 '이름.new' 로 미리 복사하고 크기를 맞춰 본다
$staged = $false
for ($i = 0; $i -lt 5 -and -not $staged; $i++) {{
  try {{
    foreach ($n in $names) {{
      $new = Join-Path $dst ($n + '.new'); $old = Join-Path $dst ($n + '.old')
      if (Test-Path -LiteralPath $old) {{ Remove-Item -LiteralPath $old -Recurse -Force }}   # 지난 업데이트가 남긴 것 — 되돌릴 때 섞이지 않게
      if (Test-Path -LiteralPath $new) {{ Remove-Item -LiteralPath $new -Recurse -Force }}
      Copy-Item -LiteralPath (Join-Path $src $n) -Destination $new -Recurse -Force
      if ((Measure-Item (Join-Path $src $n)) -ne (Measure-Item $new)) {{ throw ($n + ': 복사한 파일이 원본과 달라요') }}
    }}
    $staged = $true
  }} catch {{
    Log ('준비 [' + $i + '] ' + $_)
    Start-Sleep -Seconds 2
  }}
}}

# 프로그램이 끝나기를 기다린다 (60초). 그래도 안 끝나면 끝낸다 — 사용자가 설치를 눌렀고, 창은 이미 닫혔다
for ($w = 0; $w -lt 120; $w++) {{
  if (-not (Get-Process -Id $appPid -ErrorAction SilentlyContinue)) {{ break }}
  Start-Sleep -Milliseconds 500
}}
if (Get-Process -Id $appPid -ErrorAction SilentlyContinue) {{
  Log '60초가 지나도 프로그램이 끝나지 않아 끝냄'
  try {{ Stop-Process -Id $appPid -Force }} catch {{ Log ('끝내지 못함: ' + $_) }}
}}
for ($w = 0; $w -lt 20 -and (Others).Count -gt 0; $w++) {{ Start-Sleep -Milliseconds 500 }}
if ((Others).Count -gt 0) {{ Log '프로그램이 다른 창에서도 켜져 있음 — 켜져 있으면 파일을 바꿀 수 없어요' }}
Start-Sleep -Milliseconds 500

# 2) 바꾸기: 이름만 바꾼다. 하나라도 안 되면 모두 되돌리고 다시
$ok = $false
if ($staged) {{
  for ($i = 0; $i -lt 30 -and -not $ok; $i++) {{
    try {{
      foreach ($n in $names) {{
        $cur = Join-Path $dst $n; $old = Join-Path $dst ($n + '.old'); $new = Join-Path $dst ($n + '.new')
        if (Test-Path -LiteralPath $old) {{ Remove-Item -LiteralPath $old -Recurse -Force }}
        if (Test-Path -LiteralPath $cur) {{ Rename-Item -LiteralPath $cur -NewName ($n + '.old') }}
        Rename-Item -LiteralPath $new -NewName $n
      }}
      $ok = $true
    }} catch {{
      Log ('[' + $i + '] ' + $_)
      Restore-Old
      Start-Sleep -Seconds 1
    }}
  }}
}}
if (-not $ok) {{
  Remove-New
  if ((Others).Count -gt 0) {{ Log '실패: 프로그램이 다른 창에서도 켜져 있어 파일을 바꾸지 못함 — 창을 모두 닫고 다시 업데이트하세요' }}
  else {{ Log '실패: 파일을 바꾸지 못해 예전 버전을 그대로 둠' }}
  [void](Start-App)
  exit 0
}}

# 3) 새 버전을 켜고, 잘 켜졌는지 확인한다
if ($marker) {{ Remove-Item -LiteralPath $marker -Force -ErrorAction SilentlyContinue }}
$app = Start-App
if ($marker) {{
  $good = $false
  for ($h = 0; $h -lt {int(health_wait) * 2}; $h++) {{
    if (Test-Path -LiteralPath $marker) {{ $good = $true; break }}
    Start-Sleep -Milliseconds 500
  }}
  if (-not $good) {{
    Log '실패: 새 버전이 켜지지 않아 예전 버전으로 되돌림'
    try {{ if ($app -and -not $app.HasExited) {{ Stop-Process -Id $app.Id -Force }} }} catch {{ }}
    foreach ($p in (Others)) {{ try {{ Stop-Process -Id $p.Id -Force }} catch {{ }} }}
    Start-Sleep -Seconds 1
    Restore-Old
    Remove-New
    [void](Start-App)
    exit 0
  }}
}}
foreach ($n in $names) {{
  $old = Join-Path $dst ($n + '.old')
  if (Test-Path -LiteralPath $old) {{ Remove-Item -LiteralPath $old -Recurse -Force -ErrorAction SilentlyContinue }}
}}
Log '파일을 바꿨음 — 새 버전으로 다시 실행'
Start-Sleep -Seconds 2
Remove-Item -LiteralPath {_ps(work)} -Recurse -Force -ErrorAction SilentlyContinue
"""


def prepare(rel: Release, progress=None, opener=None, work: Path | None = None, stage=None) -> tuple[Path, Path]:
    """받아서 풀어 두고 (작업 폴더, 새 프로그램 폴더)를 돌려준다. 실제 교체는 launch() 로.
    stage(이름): 'download' → 'extract' 단계가 바뀔 때 부른다 (화면 표시용)."""
    target = install_dir()
    if target is None:
        raise UpdateError("소스로 실행 중이라 자동 설치를 할 수 없어요.")
    exe_name = Path(sys.executable).name
    work = work or Path(tempfile.mkdtemp(prefix="contract-update-"))
    try:
        if stage:
            stage("download")
        z = download(rel, work, progress, opener)
        if stage:
            stage("extract")
        new_dir = extract(z, work / "new", exe_name)
    except Exception:
        cleanup(work)                                  # 실패하면 받은 파일을 남기지 않는다
        raise
    return work, new_dir


# Windows 프로세스 만들기 플래그 (subprocess 에 없는 것은 숫자로)
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
CREATE_NO_WINDOW = 0x08000000


def launch(work: Path, new_dir: Path, log: Path | None = None, version: str = "", popen=None,
           target: Path | None = None, exe_name: str | None = None, pid: int | None = None,
           marker: Path | None = None, health_wait: int = 120) -> Path:
    """교체 스크립트를 띄운다. 부른 뒤에는 프로그램을 바로 끝내야 한다. 스크립트 경로를 돌려준다.
    프로그램이 끝날 때 함께 끝나지 않도록 부모의 작업(Job)에서 떼어 내고(되면), 입출력은 비워 둔다
    (창만 있는 exe 에는 콘솔 입출력이 없어 그대로 물려주면 실패할 수 있다)."""
    target = target or install_dir()
    exe_name = exe_name or Path(sys.executable).name
    ps1 = work / "update.ps1"
    ps1.write_text(script(pid or os.getpid(), new_dir, target, exe_name, work, log, version, marker, health_wait),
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


def exit_soon(seconds: float = 5.0, exit_=None) -> None:
    """교체 스크립트를 띄운 뒤: 정해진 시간 안에 프로그램이 끝나지 않으면(조회 중인 작업 등으로) 강제로 끝낸다.
    프로그램이 끝나야 스크립트가 파일을 바꿀 수 있다."""
    import threading
    t = threading.Timer(seconds, exit_ or (lambda: os._exit(0)))
    t.daemon = True
    t.start()


def mark_started(lib, current: str = __version__) -> None:
    """프로그램이 켜졌다는 표식을 설정 폴더에 남긴다 — 교체 스크립트가 보고 새 버전이 잘 켜졌는지 판단한다."""
    try:
        (Path(lib.home) / MARKER).write_text(current, encoding="utf-8")
    except OSError:
        pass


def clean_leftovers(folder: Path | None = None, temp: Path | None = None, max_age: float = 86400.0) -> int:
    """지난 업데이트가 남긴 것 치우기: 설치 폴더의 '이름.old'·'이름.new', 하루 넘은 임시 작업 폴더. 치운 개수."""
    import time
    n = 0
    folder = folder or install_dir()
    if folder is not None:
        for p in list(folder.glob("*.old")) + list(folder.glob("*.new")):
            if (folder / p.name[:-4]).exists():        # 짝(지금 쓰는 것)이 있을 때만 — 바꾸던 중이면 건드리지 않는다
                shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
                n += 1
    temp = temp or Path(tempfile.gettempdir())
    try:
        old = [p for p in temp.glob("contract-update-*") if p.is_dir() and time.time() - p.stat().st_mtime > max_age]
    except OSError:
        old = []
    for p in old:
        shutil.rmtree(p, ignore_errors=True)
        n += 1
    return n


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
        lib.set_config(update_failed="")
        return ""
    lib.set_config(update_failed=want)                 # 이 버전은 저절로 다시 받지 않는다 (켤 때마다 실패를 되풀이하지 않게)
    tail = last_log_lines(Path(lib.home) / "update.log")
    return (f"새 버전 {want} 을(를) 설치하지 못하고 {current} 그대로예요.\n\n"
            + (f"설치 기록:\n{tail}\n\n" if tail else "설치 스크립트가 실행되지 않았어요 (보안 프로그램이 막았을 수 있어요).\n\n")
            + "예전 버전은 그대로라 계속 쓸 수 있어요. 프로그램 창을 모두 닫고 다시 업데이트하거나, "
              "프로그램 폴더를 바탕화면·문서 폴더처럼 쓸 수 있는 곳에 두고 다시 시도하세요. 릴리스 페이지에서 직접 받을 수도 있어요.")


STAGE_DIR = "update-ready"          # 미리 받아 둔 새 버전을 두는 곳 (설정 폴더 안 — 임시 폴더 정리에 지워지지 않게)


def auto_enabled(lib) -> bool:
    """자동 업데이트(새 버전을 알아서 받아 두고 다음에 켤 때 설치)를 켰는지. 처음에는 켜져 있다."""
    return bool(lib.config().get("auto_update", True))


INSTALL_WAIT = 180                    # 초 — 설치가 이보다 오래 걸리면 멈춘 것으로 보고 그냥 켠다


def hold_running(lib, pid: int | None = None):
    """켜져 있는 동안 'running-번호.lock' 을 열어 둔다 (돌려준 파일을 쥐고 있어야 한다). Windows 는 열린 파일을 지울 수 없어,
    다른 창이 그것으로 이 창이 켜져 있는지 안다. 비정상으로 꺼져도 파일이 닫히므로 잘못 남지 않는다."""
    try:
        return open(Path(lib.home) / f"running-{pid or os.getpid()}.lock", "w")
    except OSError:
        return None


def other_running(lib, pid: int | None = None) -> bool:
    """이 프로그램의 다른 창(프로세스)이 켜져 있는지. 켜져 있으면 파일을 바꿀 수 없다. 꺼진 창이 남긴 표식은 치운다."""
    mine, found = f"running-{pid or os.getpid()}.lock", False
    for p in Path(lib.home).glob("running-*.lock"):
        if p.name == mine:
            continue
        try:
            p.unlink(missing_ok=True)
        except OSError:
            found = True
    return found


def auto_allowed(lib, version: str) -> bool:
    """이 버전을 저절로 받아 설치해도 되는지 — 꺼 두었거나, 설치에 실패한 적이 있는 버전이면 안 된다 (직접 설치는 된다)."""
    return auto_enabled(lib) and lib.config().get("update_failed", "") != version


def begin_install(lib, version: str) -> Path:
    """교체 스크립트를 띄우기 직전: 지난 기록을 지우고 '설치 중'으로 적어 둔다 → 기록 파일."""
    import time
    log = Path(lib.home) / "update.log"
    log.unlink(missing_ok=True)                         # 이번 설치 기록만 남게
    lib.set_config(pending_update=version, pending_since=time.time(), staged_update={})
    return log


def installing(lib, current: str = __version__, now: float | None = None) -> str:
    """교체 스크립트가 지금 파일을 바꾸는 중이면 그 버전. 이때 예전 버전이 켜지면 파일이 잠겨 설치가 실패한다."""
    import time
    cfg = lib.config()
    want = cfg.get("pending_update", "")
    if not want or parse_version(current) >= parse_version(want):
        return ""
    age = (time.time() if now is None else now) - float(cfg.get("pending_since") or 0)
    if not 0 <= age < INSTALL_WAIT:
        return ""
    log = last_log_lines(Path(lib.home) / "update.log", 1000)
    if "실패:" in log or "파일을 바꿨음" in log:          # 끝났다 (스크립트가 예전 버전을 다시 켠 경우도)
        return ""
    return want if log or age < 15 else ""              # 15초가 지나도 기록이 없으면 스크립트가 막힌 것


def _measure(folder: Path) -> list[int]:
    sizes = [p.stat().st_size for p in folder.rglob("*") if p.is_file()]
    return [len(sizes), sum(sizes)]


def stage_work(lib) -> Path:
    """미리 받기용 작업 폴더를 새로 만든다. 지난번에 받다 만 것은 지운다 (다른 창이 받는 중일 수 있으면 둔다)."""
    base = Path(lib.home) / STAGE_DIR
    if not other_running(lib):
        cleanup(base)
    base.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="v", dir=base))


def save_staged(lib, version: str, work: Path, new_dir: Path) -> None:
    lib.set_config(staged_update={"version": version, "work": str(work), "new_dir": str(new_dir),
                                  "size": _measure(new_dir)})


def drop_staged(lib) -> None:
    st = lib.config().get("staged_update") or {}
    lib.set_config(staged_update={})
    if st.get("work"):
        cleanup(Path(st["work"]))


def _intact(new_dir: Path, size) -> bool:
    """받아 둔 뒤로 파일이 빠지거나 바뀌지 않았는지 (백신이 일부를 치우는 일이 있다)."""
    try:
        return _measure(new_dir) == size
    except OSError:
        return False


def staged(lib, current: str = __version__, exe_name: str | None = None) -> tuple[str, Path, Path] | None:
    """미리 받아 둔 새 버전 (버전, 작업 폴더, 새 프로그램 폴더). 쓸 수 없으면(이미 그 버전이거나, 파일이 없어졌으면)
    치우고 None."""
    st = lib.config().get("staged_update") or {}
    if not st.get("version"):
        return None
    work, new_dir = Path(st.get("work", "")), Path(st.get("new_dir", ""))
    exe_name = exe_name or Path(sys.executable).name
    if not is_newer(st["version"], current) or not (new_dir / exe_name).is_file() \
            or not (new_dir / "_internal").is_dir() or not _intact(new_dir, st.get("size")):
        drop_staged(lib)
        return None
    return st["version"], work, new_dir


def apply_staged(lib, current: str = __version__, popen=None, target: Path | None = None,
                 exe_name: str | None = None) -> str:
    """켤 때: 미리 받아 둔 새 버전이 있으면 교체 스크립트를 띄우고 그 버전을 돌려준다 (부른 쪽은 바로 끝내야 한다).
    없거나, 자동 업데이트를 껐거나, 설치할 수 없으면 빈 글 — 그냥 켜면 된다.
    한 번만 시도한다: 스크립트가 실패해도 다음에 켤 때 다시 붙잡지 않고(check_pending 이 까닭을 알려 준다) 그대로 켜진다."""
    st = staged(lib, current, exe_name)
    if st is None:
        return ""
    version, work, new_dir = st
    if other_running(lib):                               # 다른 창이 켜져 있으면 바꿀 수 없다 — 받아 둔 채 다음 기회에
        return ""
    if not auto_enabled(lib) or (target is None and not can_self_update()):
        drop_staged(lib)
        return ""
    try:
        log = begin_install(lib, version)                # 받아 둔 기록도 지운다: 한 번만 — 실패해도 되풀이하지 않게
        launch(work, new_dir, log=log, version=version, popen=popen, target=target, exe_name=exe_name,
               marker=Path(lib.home) / MARKER)
    except OSError:
        lib.set_config(pending_update="", staged_update={}, update_failed=version)
        cleanup(work)
        return ""
    return version


def cleanup(work: Path) -> None:
    shutil.rmtree(work, ignore_errors=True)
