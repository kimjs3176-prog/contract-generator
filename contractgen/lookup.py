"""계약서에 넣을 특허·사업자 정보 조회.

- 특허: KIPRIS Plus (특허청·한국특허정보원) — plus.kipris.or.kr
    · 출원번호 → 서지 상세정보(getBibliographyDetailInfoSearch): 발명의 명칭·등록번호·등록상태
    · 등록번호 → 전체검색(getAdvancedSearch, registerNumber): 출원번호를 찾아 위와 같이
- 사업자: 공공데이터포털 (같은 인증키로 둘 다 활용신청)
    · 국세청 사업자등록정보 상태조회(api.odcloud.kr …/status, POST JSON): 계속사업자·휴업·폐업
    · 금융위원회 기업기본정보(getCorpOutline_V2): 상호·대표자·주소 (법인만, 개인사업자는 직접 입력)

네트워크·키 오류는 LookupError(사람이 읽을 이유)로 알린다. 조회 결과는 사람이 확인하고 고칠 수 있는 '초안 값'이다.
"""
from __future__ import annotations

import datetime as _dt
import json
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

KIPRIS = "https://plus.kipris.or.kr/kipo-api/kipi/patUtiModInfoSearchSevice"
NTS_STATUS = "https://api.odcloud.kr/api/nts-businessman/v1/status"
CORP_OUTLINE = "https://apis.data.go.kr/1160100/service/GetCorpBasicInfoService_V2/getCorpOutline_V2"
TIMEOUT = 15
RETRY_WAIT = 0.8            # 일시 오류 뒤 다시 하기까지 (초)


class LookupError(RuntimeError):     # noqa: A001 — 화면에 그대로 보여 줄 오류
    pass


# ---------------------------------------------------------------- 번호 꼴
def digits(s: str) -> str:
    return re.sub(r"\D", "", s or "")


def format_application(no: str) -> str:
    """1020200123456 → 10-2020-0123456"""
    d = digits(no)
    return f"{d[:2]}-{d[2:6]}-{d[6:]}" if len(d) == 13 else (no or "").strip()


def format_registration(no: str) -> str:
    """1023456780000 / 1023456780 / 10-2345678 → 10-2345678"""
    d = digits(no)
    if len(d) == 13 and d.endswith("0000"):
        d = d[:9]
    elif len(d) == 10 and d.endswith("0"):          # 10 + 7자리 + 0 꼴
        d = d[:9]
    return f"{d[:2]}-{d[2:]}" if len(d) == 9 else (no or "").strip()


def kipris_page(application_number: str) -> str:
    """KIPRIS 누리집의 특허 상세(원문) 주소 — 특허 DOI(10.8080/출원번호)로 연다 (인증키 필요 없음). 출원번호 13자리가 아니면 빈 글.
    아직 공개되지 않은 출원은 DOI 가 없어 열리지 않는다."""
    d = digits(application_number)
    return f"https://doi.org/10.8080/{d}" if len(d) == 13 else ""


def kipris_register_number(no: str) -> str:
    """KIPRIS 등록번호 꼴(13자리): 10-2345678 → 1023456780000"""
    d = digits(no)
    if len(d) == 9:
        d = d + "0000"
    return d


def format_bizno(no: str) -> str:
    d = digits(no)
    return f"{d[:3]}-{d[3:5]}-{d[5:]}" if len(d) == 10 else (no or "").strip()


# ---------------------------------------------------------------- HTTP
def _get(url: str, params: dict) -> bytes:
    q = urllib.parse.urlencode(params, safe="%")
    req = urllib.request.Request(f"{url}?{q}", headers={"User-Agent": "contract-generator"})
    return _open(req)


def _open(req) -> bytes:
    """요청 한 번. 서버의 일시 오류(5xx)나 끊긴 연결은 잠깐 뒤 한 번만 더 해 본다 (오래 기다린 시간 초과는 다시 하지 않는다)."""
    try:
        return _read(req)
    except urllib.error.HTTPError as e:
        if e.code < 500:
            _raise(e)
    except (urllib.error.URLError, OSError) as e:
        if isinstance(e, TimeoutError) or isinstance(getattr(e, "reason", None), TimeoutError):
            _raise(e)
    time.sleep(RETRY_WAIT)
    try:
        return _read(req)
    except OSError as e:                               # URLError·HTTPError·TimeoutError 모두 OSError
        _raise(e)


def _read(req) -> bytes:
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read()


def _raise(e):
    if isinstance(e, urllib.error.HTTPError):
        if e.code in (401, 403):
            raise LookupError("인증키가 올바르지 않거나 이 서비스에 활용신청이 되어 있지 않습니다. [인증키 설정…]의 키를 확인하세요.") from e
        if e.code == 429:
            raise LookupError("조회를 너무 많이 했어요 (하루 사용량이나 속도 제한). 잠시 뒤나 내일 다시 하세요.") from e
        raise LookupError(f"조회 서버 오류 ({e.code}). 잠시 뒤 다시 시도하세요.") from e
    raise LookupError("조회 서버에 연결하지 못했습니다. 인터넷·사내 방화벽을 확인하세요.") from e


def _service_key(key: str) -> str:
    """공공데이터포털 키는 인코딩된 키·디코딩된 키 둘 다 받는다 (이미 % 인코딩이면 그대로)."""
    key = (key or "").strip()
    return key if "%" in key else urllib.parse.quote(key, safe="")


# ---------------------------------------------------------------- 특허
@dataclass
class Patent:
    application_number: str = ""     # 10-2020-0123456
    register_number: str = ""        # 10-2345678 (등록 전이면 빈칸)
    title: str = ""
    status: str = ""                 # 등록·공개·거절·소멸 …
    applicants: list[str] = field(default_factory=list)
    application_date: _dt.date | None = None   # 출원일 (분할출원은 원출원일 — 존속기간을 세는 날)
    register_date: _dt.date | None = None
    abstract: str = ""               # 요약 (검색 결과에만)

    def number_text(self) -> str:
        """계약서 문구: 특허등록 제10-2345678호(제10-2020-0123456호) / 특허출원 제10-2020-0123456호"""
        if self.register_number:
            return f"특허등록 제{self.register_number}호(제{self.application_number}호)"
        return f"특허출원 제{self.application_number}호"


def _xml_items(data: bytes) -> ET.Element:
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        raise LookupError("특허 조회 응답을 읽지 못했습니다.") from e
    code = root.findtext(".//resultCode") or root.findtext(".//successYN")
    msg = root.findtext(".//resultMsg") or ""
    if code not in (None, "00", "Y", "0") and "NORMAL" not in msg.upper():
        if code == "22" or "LIMITED NUMBER" in msg.upper().replace("_", " "):
            raise LookupError("KIPRIS 사용량을 다 썼어요. 사용량이 다시 채워진 뒤 조회하거나 KIPRIS Plus 에서 사용량을 확인하세요.")
        if "KEY" in msg.upper() or code in ("30", "31", "20"):
            raise LookupError("KIPRIS 인증키가 올바르지 않거나 사용 기간이 지났습니다. [인증키 설정…]의 키를 확인하세요.")
        raise LookupError(f"KIPRIS 조회 오류: {msg or code}")
    return root


def number_kind(number: str) -> str:
    """'출원' / '등록'. 10-2020-0123456(하이픈 2개)·숫자 13자리(끝이 0000 아님)는 출원, 10-2345678·숫자 9자리는 등록."""
    s = (number or "").strip()
    if s.count("-") >= 2:
        return "출원"
    if s.count("-") == 1:
        return "등록"
    d = digits(s)
    return "출원" if len(d) == 13 and not d.endswith("0000") else "등록"


def _date(text) -> _dt.date | None:
    """'2020.09.24'·'20200924'·'2020-09-24' → 날짜 (못 읽으면 None)."""
    d = digits(text or "")
    try:
        return _dt.date(int(d[:4]), int(d[4:6]), int(d[6:8])) if len(d) == 8 else None
    except ValueError:
        return None


SEARCH_FIELDS = {"전체": "word", "발명의 명칭": "inventionTitle", "출원인": "applicant"}


def search_patents(query: str, key: str, field_name: str = "전체", page: int = 1, rows: int = 30,
                   opener=None, live: bool = False) -> tuple[list[Patent], int]:
    """낱말로 특허·실용신안을 찾는다 → (결과, 전체 건수). field_name: '전체'(자유 검색)·'발명의 명칭'·'출원인'.
    live: 등록상태가 '등록'인 것만 (소멸·거절·공개 등은 빼고)."""
    if not key:
        raise LookupError("KIPRIS Plus 인증키가 없습니다. [인증키 설정…]에서 키를 넣으세요.")
    query = (query or "").strip()
    if not query:
        raise LookupError("검색어를 넣으세요.")
    root = _xml_items((opener or _get)(f"{KIPRIS}/getAdvancedSearch",
                                       {SEARCH_FIELDS.get(field_name, "word"): query, "ServiceKey": key,
                                        "patent": "true", "utility": "true", "numOfRows": str(rows), "pageNo": str(page),
                                        **({"lastvalue": "R"} if live else {})}))
    out = []
    for it in root.iter("item"):
        app = digits(it.findtext("applicationNumber") or "")
        if not app:
            continue
        reg = (it.findtext("registerNumber") or "").strip()
        out.append(Patent(application_number=format_application(app), register_number=format_registration(reg) if reg else "",
                          title=(it.findtext("inventionTitle") or "").strip(),
                          status=(it.findtext("registerStatus") or "").strip(),
                          applicants=[a.strip() for a in re.split(r"[|;]", it.findtext("applicantName") or "") if a.strip()],
                          application_date=_date(it.findtext("applicationDate")),
                          register_date=_date(it.findtext("registerDate")),
                          abstract=(it.findtext("astrtCont") or "").strip()))
    total = digits(root.findtext(".//totalCount") or "")
    return out, int(total) if total else len(out)


TITLE_ROWS = 100


def flat_title(text: str) -> str:
    """명칭이 같은지 볼 때 쓰는 꼴 — 띄어쓰기·문장부호·대소문자 차이는 같은 것으로."""
    return re.sub(r"[\W_]", "", text or "").lower()


def patents_titled(title: str, key: str, search=None) -> list[Patent]:
    """발명의 명칭이 똑같은 특허들. KIPRIS 는 긴 명칭을 통째로 넣으면 '및'·'위한' 같은 말 때문에 못 찾는 일이 많아,
    못 찾으면 긴 낱말부터 하나씩, 그다음 두 개씩 넣어 찾은 것 가운데 명칭이 같은 것을 고른다."""
    search = search or search_patents
    words = sorted(dict.fromkeys(re.findall(r"\w{2,}", title)), key=len, reverse=True)[:4]
    pairs = [f"{a} {b}" for i, a in enumerate(words) for b in words[i + 1:]]
    for query in dict.fromkeys([title.strip(), *words, *pairs]):
        found, total = search(query, key, "발명의 명칭", 1, TITLE_ROWS)
        same = [p for p in found if flat_title(p.title) == flat_title(title)]
        if same and total <= TITLE_ROWS:               # 다 받지 못했으면 같은 명칭이 더 있을 수 있다 → 더 좁혀서
            return same
        if query in words and 0 < total <= TITLE_ROWS:
            break                                      # 그 낱말이 든 특허를 다 봤는데 없다 → 더 찾을 필요가 없다
    return []


def search_title(title: str, key: str, page: int = 1, live: bool = False) -> tuple[list[Patent], int]:
    """발명의 명칭으로 찾는다. 긴 명칭을 통째로 넣어 못 찾으면 patents_titled 로 다시 찾는다 → (결과, 전체 건수)."""
    found, total = search_patents(title, key, "발명의 명칭", page, live=live)
    if not found and page == 1 and len(title.split()) > 2:
        found = [p for p in patents_titled(title, key) if not live or p.status == "등록"]
        total = len(found)
    return found, total


def lookup_patent(number: str, key: str, opener=None, kind: str | None = None) -> Patent:
    """출원번호(10-2020-0123456)나 등록번호(10-2345678)로 특허 정보를 찾는다. kind: '출원'/'등록' (없으면 번호 꼴로)."""
    if not key:
        raise LookupError("KIPRIS Plus 인증키가 없습니다. [인증키 설정…]에서 키를 넣으세요.")
    fetch = opener or _get
    d = digits(number)
    if len(d) not in (9, 10, 13):
        raise LookupError("특허번호는 출원번호 13자리(10-2020-0123456)나 등록번호(10-2345678)로 넣으세요.")
    if (kind or number_kind(number)) == "출원":
        app = d
    else:                                              # 등록번호 → 출원번호
        root = _xml_items(fetch(f"{KIPRIS}/getAdvancedSearch",
                                {"registerNumber": kipris_register_number(number), "ServiceKey": key,
                                 "patent": "true", "utility": "true", "numOfRows": "5", "pageNo": "1"}))
        item = root.find(".//item")
        if item is None or not item.findtext("applicationNumber"):
            raise LookupError(f"등록번호 {number} 로 찾은 특허가 없습니다. 출원번호로 다시 조회해 보세요.")
        app = digits(item.findtext("applicationNumber"))
    root = _xml_items(fetch(f"{KIPRIS}/getBibliographyDetailInfoSearch", {"applicationNumber": app, "ServiceKey": key}))
    info = root.find(".//biblioSummaryInfo")
    if info is None:
        raise LookupError(f"출원번호 {format_application(app)} 의 서지 정보가 없습니다.")
    reg = (info.findtext("registerNumber") or "").strip()
    filed = [x for x in (_date(info.findtext("applicationDate")), _date(info.findtext("originalApplicationDate"))) if x]
    return Patent(application_date=min(filed) if filed else None, register_date=_date(info.findtext("registerDate")),
                  application_number=format_application(info.findtext("applicationNumber") or app),
                  register_number=format_registration(reg) if reg else "",
                  title=(info.findtext("inventionTitle") or "").strip(),
                  status=(info.findtext("registerStatus") or "").strip(),
                  applicants=list(dict.fromkeys(
                      (a.findtext("name") or "").strip() for a in root.iter()
                      if a.tag in ("applicantInfo", "rightHolderInfo", "rightholderInfo") and (a.findtext("name") or "").strip())))


# ---------------------------------------------------------------- 사업자
@dataclass
class Business:
    bizno: str = ""          # 000-00-00000
    name: str = ""           # 상호
    ceo: str = ""            # 대표자
    address: str = ""
    status: str = ""         # 계속사업자 / 휴업자 / 폐업자
    tax_type: str = ""
    notes: list[str] = field(default_factory=list)   # 사람이 확인할 점
    candidates: list = field(default_factory=list)   # 국민연금 사업장 후보 (개인사업자, 여럿이면 사람이 고른다)
    source: str = ""         # 'fsc' 금융위 기업기본정보 / 'nps' 국민연금 사업장 (확인 안 된 후보) / '' 못 찾음
    ceo_verified: bool = False   # 국세청 진위확인으로 고른 현행 대표자인지
    start_date: str = ""         # 진위확인에 맞은 개업일자 (YYYY. M. D.)
    ceo_names: list = field(default_factory=list)    # 자료에서 모은 대표자 후보 (최근 것 먼저)
    start_hints: list = field(default_factory=list)  # 자료에서 모은 개업일자 후보 (설립일·국민연금 적용일 등)
    extra: list = field(default_factory=list)        # 참고 정보 [(이름, 값)] — 계약서에는 넣지 않는다


def _post_json(url: str, params: dict, body: dict) -> bytes:
    q = urllib.parse.urlencode(params, safe="%")
    req = urllib.request.Request(f"{url}?{q}", data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Accept": "application/json",
                                          "User-Agent": "contract-generator"})
    return _open(req)


def status_note(row: dict) -> str:
    """국세청 상태조회 한 건 → 확인할 점 (계속사업자면 빈 글). 폐업이면 폐업일자도."""
    cd, stt = row.get("b_stt_cd"), row.get("b_stt") or ""
    if cd in ("02", "03"):
        end = row.get("end_dt") or ""
        end = f" (폐업일 {end[:4]}. {int(end[4:6])}. {int(end[6:8])}.)" if cd == "03" and len(end) == 8 and end.isdigit() else ""
        return f"국세청 상태가 '{stt}'입니다{end}. 계약 가능한지 확인하세요."
    if not cd:
        return "국세청에 등록되지 않은 사업자등록번호입니다. 번호를 확인하세요."
    return ""


def business_statuses(biznos: list[str], key: str, post=None) -> dict[str, dict]:
    """여러 사업자번호의 국세청 상태를 한 번에 (요청 한 번에 100건까지). {숫자10자리: 응답 한 건}"""
    post = post or _post_json
    nums = sorted({digits(b) for b in biznos if len(digits(b)) == 10})
    out: dict[str, dict] = {}
    for i in range(0, len(nums), 100):
        chunk = nums[i:i + 100]
        try:
            res = json.loads(post(NTS_STATUS, {"serviceKey": _service_key(key), "returnType": "JSON"}, {"b_no": chunk}))
        except ValueError as e:
            raise LookupError("국세청 상태조회 응답을 읽지 못했습니다.") from e
        for row in res.get("data") or []:
            if digits(str(row.get("b_no", ""))) in chunk:
                out[digits(str(row["b_no"]))] = row
    return out


def lookup_business(bizno: str, key: str, name_hint: str = "", get=None, post=None,
                    known_names=(), known_starts=()) -> Business:
    """사업자등록번호로 상태(국세청)와 상호·대표자·주소(금융위 기업기본정보 → 국민연금 사업장)를 찾고,
    자료마다 다를 수 있는 대표자 가운데 현행 대표자를 국세청 진위확인으로 고른다.
    known_names·known_starts: 화면·거래처 기록에서 아는 대표자·개업일자 (후보에 더한다)."""
    if not key:
        raise LookupError("공공데이터포털 인증키가 없습니다. [인증키 설정…]에서 키를 넣으세요.")
    d = digits(bizno)
    if len(d) != 10:
        raise LookupError("사업자등록번호는 숫자 10자리입니다 (예: 123-45-67891).")
    get, post = get or _get, post or _post_json
    biz = Business(bizno=format_bizno(d))
    skey = _service_key(key)
    try:
        st = json.loads(post(NTS_STATUS, {"serviceKey": skey, "returnType": "JSON"}, {"b_no": [d]}))
        row = (st.get("data") or [{}])[0]
        biz.status = row.get("b_stt") or ""
        biz.tax_type = row.get("tax_type") or ""
        note = status_note(row)
        if note:
            biz.notes.append(note)
    except (ValueError, KeyError, IndexError):
        biz.notes.append("국세청 상태조회 응답을 읽지 못했습니다.")
    def outline(hint: str) -> list:
        params = {"serviceKey": skey, "resultType": "json", "numOfRows": "20", "pageNo": "1", "bzno": d}
        if hint:
            params["corpNm"] = hint
        data = json.loads(get(CORP_OUTLINE, params))
        items = ((data.get("response") or {}).get("body") or {}).get("items") or {}
        found = items.get("item") or []
        found = found if isinstance(found, list) else [found]
        return [r for r in found if digits(str(r.get("bzno", ""))) == d]

    rows = []
    try:
        rows = outline(name_hint)
        if not rows and name_hint:      # 상호 힌트가 틀리면(예: 앞서 조회한 다른 회사 이름) 번호만으로 다시
            rows = outline("")
    except (ValueError, AttributeError):
        biz.notes.append("기업기본정보 응답을 읽지 못했습니다.")
    if rows:                    # 같은 법인이 여러 행이면 가장 최근 변경분
        rows = sorted(rows, key=lambda x: str(x.get("fssCorpChgDtm") or x.get("basDt") or ""), reverse=True)
        r = rows[0]
        biz.name = (r.get("corpNm") or "").strip()
        biz.ceo = (r.get("enpRprFnm") or "").strip()
        biz.ceo_names = [(x.get("enpRprFnm") or "").strip() for x in rows]      # 변경 이력의 대표자도 후보로
        biz.start_hints = [str(r.get("enpEstbDt") or "")]
        biz.address = " ".join(x for x in ((r.get("enpBsadr") or "").strip(), (r.get("enpDtadr") or "").strip()) if x)
        biz.source = "fsc"
        biz.extra = pick_extra(r, FSC_EXTRA)
    else:
        _from_pension(biz, d, skey, get, name_hint)
        biz.ceo_names = [biz.ceo] if biz.ceo else []
    _resolve_ceo(biz, d, skey, post, known_names, known_starts)
    return biz


def _split_names(text: str) -> list[str]:
    """'홍길동, 김철수' / '홍길동 외 1명' 같은 공동대표 표기를 이름별로 (원래 글도 함께)."""
    t = (text or "").strip()
    parts = [p.strip() for p in re.split(r"[,，·/]|\s외\s*\d*\s*명?", t) if p.strip()]
    return [t] + [p for p in parts if p != t] if t else []


def current_representative(bizno: str, key: str, names, starts, post=None, encoded: bool = False):
    """대표자 후보 × 개업일자 후보를 국세청 진위확인 한 번(최대 100건)으로 보내 맞는 조합을 찾는다.
    (대표자, 개업일자 'YYYY. M. D.') 또는 None. 국세청 자료와 맞는 대표자가 현행 대표자다."""
    d = digits(bizno)
    ns = list(dict.fromkeys(n for name in names for n in _split_names(name)))
    ss = list(dict.fromkeys(x for x in (start_date_digits(s) for s in starts) if x))
    combos = [(n, x) for n in ns for x in ss][:100]
    if len(d) != 10 or not combos:
        return None
    body = {"businesses": [{"b_no": d, "start_dt": x, "p_nm": n} for n, x in combos]}
    try:
        res = json.loads((post or _post_json)(NTS_VALIDATE, {"serviceKey": key if encoded else _service_key(key),
                                                             "returnType": "JSON"}, body))
    except ValueError:
        return None
    for (n, x), row in zip(combos, res.get("data") or []):
        if isinstance(row, dict) and row.get("valid") == "01":
            return n, f"{x[:4]}. {int(x[4:6])}. {int(x[6:8])}."
    return None


def _resolve_ceo(biz: Business, d: str, skey: str, post, known_names, known_starts) -> None:
    """자료마다 다른 대표자 가운데 현행 대표자를 국세청으로 고른다 (개업일자 후보가 있을 때)."""
    names = [n for n in [biz.ceo, *biz.ceo_names, *known_names] if n]
    starts = [s for s in [*known_starts, *biz.start_hints] if s]
    if not names:
        return
    if not starts:
        biz.notes.append("개업일자를 넣으면 대표자가 현행인지 국세청으로 확인할 수 있어요.")
        return
    try:
        found = current_representative(d, skey, names, starts, post=post, encoded=True)
    except LookupError as e:
        biz.notes.append(f"현행 대표자를 국세청으로 확인하지 못했어요: {e}")
        return
    if found:
        ceo, start = found
        if biz.ceo and biz.ceo != ceo:
            biz.notes.append(f"조회된 대표자 '{biz.ceo}'는 예전 정보로 보여요 — 국세청 자료와 맞는 현행 대표자 '{ceo}'로 채웠어요.")
        else:
            biz.notes.append(f"대표자 '{ceo}'는 국세청 자료와 맞아요 (현행 대표자).")
        biz.ceo, biz.ceo_verified, biz.start_date = ceo, True, start
    else:
        biz.notes.append("자료의 대표자가 국세청 자료와 맞지 않아요 — 대표자가 바뀌었을 수 있으니 사업자등록증의 현행 대표자와 "
                         "개업일자를 넣고 [진위확인] 하세요.")


def _from_pension(biz: Business, d: str, skey: str, get, name_hint: str = "") -> None:
    """기업기본정보에 없으면(개인사업자) 국민연금 사업장에서 찾는다.
    사업자번호는 앞 6자리(세무서·구분·일련번호 첫 자리)만 공개돼 같은 앞자리를 쓰는 사업자가 많다 —
    상호(name_hint)로 좁혀 하나일 때만 채우고, 상호 없이 찾은 후보는 사람이 확인해 고르게 둔다."""
    try:
        cands = pension_workplaces(d, skey, get=get, encoded=True, name_hint=name_hint)
    except LookupError as e:
        biz.notes.append(f"기업기본정보에 없는 사업자입니다(개인사업자이거나 등록 전). 국민연금 사업장 조회도 하지 못했어요: {e} "
                         "상호·대표자·주소를 직접 입력하세요.")
        return
    biz.candidates = cands
    if len(cands) == 1 and name_hint.strip():
        c = pension_detail(cands[0], skey, get=get, encoded=True)
        biz.extra = c.extra
        biz.name, biz.address, biz.ceo, biz.source = c.name, c.address, c.ceo, "nps"
        biz.start_hints = [c.start_hint] if c.start_hint else []
        what = "상호·대표자·주소" if c.ceo else "상호·주소"
        biz.notes.append(f"국민연금 사업장 자료({c.data_month} 기준)로 {what}를 채웠어요. "
                         + ("" if c.ceo else "대표자는 직접 넣고 ") + "개업일자를 넣어 [진위확인]으로 맞는지 확인하세요.")
    elif cands:
        biz.notes.append(f"국민연금 사업장 자료에 사업자번호 앞 6자리가 같은 곳이 {len(cands)}곳 있어요"
                         + (f" ('{name_hint}' 포함)" if name_hint.strip() else
                            " — 앞 6자리는 같은 세무서의 여러 사업자가 함께 써서, 상호를 넣고 조회하거나 목록에서 확인해 고르세요")
                         + ".")
    else:
        biz.notes.append("기업기본정보·국민연금 사업장 자료에 없는 사업자입니다(직원 없는 개인사업자 등). "
                         "상호·대표자·주소를 직접 입력하세요.")


# ---------------------------------------------------------------- 국민연금 가입 사업장 (개인사업자 보완)
NPS_BASES = ("https://apis.data.go.kr/B552015/NpsBplcInfoInqireServiceV2/getBassInfoSearchV2",
             "https://apis.data.go.kr/B552015/NpsBplcInfoInqireService/getBassInfoSearch")


@dataclass
class Workplace:
    name: str = ""          # 사업장명 (상호)
    address: str = ""       # 사업장 도로명 주소
    ceo: str = ""           # 대표자 (응답에 있을 때만 — 항목 이름이 정해져 있지 않아 여러 이름을 본다)
    bizno6: str = ""        # 사업자등록번호 앞 6자리 (공개 범위)
    personal: bool = True   # 개인 사업장 (법인이 아니면)
    active: bool = True     # 가입 상태 (탈퇴가 아니면)
    data_month: str = ""    # 자료 생성 연월 (YYYY-MM)
    seq: str = ""           # 상세 조회 번호
    start_hint: str = ""    # 국민연금 적용일 (개업일자 후보)
    extra: list = field(default_factory=list)   # 참고 정보 [(이름, 값)] — 업종·가입자 수·적용일 등


# 참고로 보여 줄 항목 (응답에 있을 때만): (응답 항목 이름들, 화면 이름, 꼴)
FSC_EXTRA = ((("crno",), "법인등록번호", "crno"), (("enpEstbDt",), "설립일", "date"),
             (("sicNm", "enpMainBizNm"), "업종·주요사업", ""), (("enpEmpeCnt",), "종업원", "people"),
             (("enpTlno",), "전화", ""), (("enpHmpgUrl",), "홈페이지", ""))
NPS_EXTRA = ((("vldtVlKrnNm", "wkplIntpNm", "bzowrIntpNm"), "업종", ""), (("jnngpCnt",), "국민연금 가입자", "people"),
             (("adptDt",), "국민연금 적용일", "date"), (("scsnDt",), "탈퇴일", "date"),
             (("wkplStylDvcd",), "사업장 형태", "style"))


def _fmt(value: str, kind: str) -> str:
    v = str(value or "").strip()
    d = digits(v)
    if kind == "date" and len(d) >= 8:
        return f"{d[:4]}. {int(d[4:6])}. {int(d[6:8])}."
    if kind == "people" and d:
        return f"{int(d):,}명"
    if kind == "crno" and len(d) == 13:
        return f"{d[:6]}-{d[6:]}"
    if kind == "style":
        return {"1": "법인", "2": "개인"}.get(v, v)
    return v


def pick_extra(row: dict, spec) -> list[tuple[str, str]]:
    """응답 한 건에서 참고 정보 [(이름, 값)] — 있는 것만, 같은 이름은 한 번."""
    out, seen = [], set()
    for keys, label, kind in spec:
        if label in seen:
            continue
        val = next((row.get(k) for k in keys if str(row.get(k) or "").strip() not in ("", "0", "00000000")), "")
        if val:
            out.append((label, _fmt(val, kind)))
            seen.add(label)
    return out


def extra_text(extra) -> str:
    return " · ".join(f"{k} {v}" for k, v in extra)


def _rows(data: bytes) -> list[dict]:
    """공공데이터포털 응답(JSON·XML 둘 다)의 item 들."""
    text = data.decode("utf-8", errors="replace").strip()
    if text.startswith("{"):
        body = (json.loads(text).get("response") or {}).get("body") or {}
        items = body.get("items") or {}
        rows = items.get("item") if isinstance(items, dict) else items
        rows = rows or []
        return rows if isinstance(rows, list) else [rows]
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        raise LookupError("국민연금 사업장 응답을 읽지 못했어요.") from e
    msg = (root.findtext(".//returnAuthMsg") or root.findtext(".//resultMsg") or "").upper()
    code = root.findtext(".//returnReasonCode") or root.findtext(".//resultCode") or "00"
    if code not in ("00", "0", "000") or "SERVICE_KEY" in msg or "NOT_REGISTERED" in msg:
        raise LookupError("공공데이터포털에서 '국민연금공단_국민연금 가입 사업장 내역'을 활용신청한 키인지 확인하세요"
                          + (f" ({msg or code})" if (msg or code) else "") + ".")
    return [{c.tag: (c.text or "").strip() for c in it} for it in root.iter("item")]


CEO_KEYS = ("rprsntvNm", "rprsntvFnm", "reprsntvNm", "rpsntvNm", "reprNm", "rprsNm", "ceoNm", "ceoFnm", "wkplRprsntvNm")


def _ceo_of(row: dict) -> str:
    """응답 한 건에서 대표자 이름 (알려진 이름 → 'rprs'·'repr'·'ceo'·'대표'가 든 항목)."""
    for k in CEO_KEYS:
        if (row.get(k) or "").strip():
            return row[k].strip()
    for k, v in row.items():
        if isinstance(v, str) and v.strip() and any(t in k.lower() for t in ("rprs", "repr", "ceo", "대표")):
            return v.strip()
    return ""


NPS_DETAIL = ("https://apis.data.go.kr/B552015/NpsBplcInfoInqireServiceV2/getDetailInfoSearchV2",
              "https://apis.data.go.kr/B552015/NpsBplcInfoInqireService/getDetailInfoSearch")


def pension_detail(w: Workplace, key: str, get=None, encoded: bool = False) -> Workplace:
    """고른 사업장 한 곳의 상세(업종·가입자 수·적용일·대표자 등)를 더한다. 안 되면 그대로 돌려준다."""
    if not w.seq:
        return w
    get = get or _get
    skey = key if encoded else _service_key(key)
    for base in NPS_DETAIL:
        try:
            rows = _rows(get(base, {"serviceKey": skey, "seq": w.seq, "dataType": "json"}))
        except (LookupError, ValueError):
            continue
        if rows:
            r = rows[0]
            have = {k for k, _ in w.extra}
            w.extra += [x for x in pick_extra(r, NPS_EXTRA) if x[0] not in have]
            w.ceo = w.ceo or _ceo_of(r)
            w.start_hint = w.start_hint or str(r.get("adptDt") or "")
            w.address = w.address or (r.get("wkplRoadNmDtlAddr") or "").strip()
            return w
    return w


def pension_fields(key: str, get=None, sample: str = "2208162517") -> list[str]:
    """국민연금 사업장 응답에 실제로 들어 있는 항목 이름 ([키 확인]에서 보여 준다 — 대표자 항목이 있는지 확인용).
    sample: 공개된 큰 사업장의 사업자번호 (앞 6자리로 찾는다)."""
    get = get or _get
    last = None
    for base in NPS_BASES:
        try:
            rows = _rows(get(base, {"serviceKey": _service_key(key), "bzowr_rgst_no": sample[:6], "pageNo": "1",
                                    "numOfRows": "1", "dataType": "json"}))
            return sorted(rows[0]) if rows else []
        except LookupError as e:
            last = e
    raise last or LookupError("국민연금 사업장 조회를 하지 못했어요.")


def pension_workplaces(bizno: str, key: str, get=None, encoded: bool = False, name_hint: str = "") -> list[Workplace]:
    """사업자등록번호 앞 6자리(+상호)로 국민연금 가입 사업장을 찾는다 (가입 중인 개인 사업장 먼저, 같은 곳은 하나로).
    앞 6자리는 같은 세무서·구분의 많은 사업자가 함께 쓰므로 상호를 주면 그 글자가 든 곳만 남긴다.
    직원이 국민연금에 가입된 사업장만 나온다."""
    hint = re.sub(r"\s|\(주\)|주식회사|㈜", "", name_hint or "")
    d = digits(bizno)
    if len(d) < 6:
        raise LookupError("사업자등록번호를 넣으세요.")
    get = get or _get
    skey = key if encoded else _service_key(key)
    last = None
    for base in NPS_BASES:                               # 새 버전(V2) 먼저, 안 되면 예전 서비스
        params = {"serviceKey": skey, "bzowr_rgst_no": d[:6], "pageNo": "1", "numOfRows": "100", "dataType": "json"}
        if hint:
            params["wkpl_nm"] = hint
        try:
            rows = _rows(get(base, params))
            break
        except LookupError as e:
            last = e
    else:
        raise last or LookupError("국민연금 사업장 조회를 하지 못했어요.")
    out, seen = [], set()
    for r in rows:
        name = (r.get("wkplNm") or "").strip()
        addr = (r.get("wkplRoadNmDtlAddr") or r.get("wkplRoadNmAddr") or "").strip()
        if not name or digits(str(r.get("bzowrRgstNo", "")))[:6] not in ("", d[:6]):
            continue
        if hint and hint not in re.sub(r"\s|\(주\)|주식회사|㈜", "", name):      # 서버가 상호로 걸러 주지 않아도
            continue
        if (name, addr) in seen:
            continue
        seen.add((name, addr))
        ym = str(r.get("dataCrtYm") or "")
        out.append(Workplace(name=name, address=addr, bizno6=d[:6], ceo=_ceo_of(r), seq=str(r.get("seq") or ""),
                             start_hint=str(r.get("adptDt") or ""),
                             extra=pick_extra(r, NPS_EXTRA),
                             personal=str(r.get("wkplStylDvcd", "2")) != "1",
                             active=str(r.get("wkplJnngStcd", "1")) == "1",
                             data_month=f"{ym[:4]}-{ym[4:6]}" if len(ym) >= 6 else ym))
    out.sort(key=lambda w: (not w.active, not w.personal, w.name))
    return out


# ---------------------------------------------------------------- 사업자 진위확인 (개인사업자도)
NTS_VALIDATE = "https://api.odcloud.kr/api/nts-businessman/v1/validate"


@dataclass
class Validation:
    valid: bool = False          # 사업자번호·대표자·개업일자가 국세청 자료와 맞는지
    name_ok: bool | None = None  # 상호도 맞는지 (상호를 보냈을 때만)
    status: str = ""             # 계속사업자 / 휴업자 / 폐업자
    message: str = ""            # 사람이 읽을 결과 한 줄


def start_date_digits(text: str) -> str:
    """개업일자 → YYYYMMDD. '2019. 3. 5.' / '2019-03-05' / '20190305' 모두. 못 읽으면 빈 글."""
    nums = re.findall(r"\d+", text or "")
    if len(nums) == 1 and len(nums[0]) == 8:
        return nums[0]
    if len(nums) >= 3 and len(nums[0]) == 4:
        y, m, d = int(nums[0]), int(nums[1]), int(nums[2])
        if 1 <= m <= 12 and 1 <= d <= 31:
            return f"{y:04d}{m:02d}{d:02d}"
    return ""


def validate_business(bizno: str, key: str, ceo: str, start_date: str, company: str = "", post=None) -> Validation:
    """국세청 진위확인: 사업자등록번호·대표자 성명·개업일자가 국세청 자료와 맞는지 (법인·개인사업자 모두).
    상호를 주면 상호까지 맞는지 따로 알려 준다 (한 번의 요청에 두 건으로 보내 어느 것이 틀렸는지 가린다)."""
    if not key:
        raise LookupError("공공데이터포털 인증키가 없습니다. [인증키 설정…]에서 키를 넣으세요.")
    d = digits(bizno)
    if len(d) != 10:
        raise LookupError("사업자등록번호는 숫자 10자리입니다 (예: 123-45-67891).")
    if not (ceo or "").strip():
        raise LookupError("대표자 성명을 넣어야 진위확인을 할 수 있어요.")
    start = start_date_digits(start_date)
    if not start:
        raise LookupError("개업일자를 2019. 3. 5. 처럼 넣어 주세요 (사업자등록증의 '개업연월일').")
    post = post or _post_json
    base = {"b_no": d, "start_dt": start, "p_nm": ceo.strip()}
    rows = [base] + ([dict(base, b_nm=company.strip())] if (company or "").strip() else [])
    try:
        res = json.loads(post(NTS_VALIDATE, {"serviceKey": _service_key(key), "returnType": "JSON"}, {"businesses": rows}))
        data = res.get("data") or []
        first = data[0]
    except (ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
        raise LookupError("국세청 진위확인 응답을 읽지 못했습니다.") from e
    v = Validation(valid=first.get("valid") == "01", status=((first.get("status") or {}).get("b_stt") or ""))
    if len(rows) > 1 and len(data) > 1 and v.valid:
        v.name_ok = data[1].get("valid") == "01"
    if not v.valid:
        v.message = "국세청 자료와 맞지 않아요 — 사업자등록번호·대표자 성명·개업일자를 사업자등록증과 다시 확인하세요."
    elif v.name_ok is False:
        v.message = "사업자번호·대표자·개업일자는 맞지만 상호가 국세청 자료와 달라요. 사업자등록증의 상호로 고치세요."
    else:
        v.message = "국세청 자료와 일치해요" + (" (상호 포함)" if v.name_ok else "") + (f" · {v.status}" if v.status else "")
    return v
