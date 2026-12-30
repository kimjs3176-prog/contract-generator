"""엑셀로 계약 여러 건을 한 번에 만들기.

엑셀 한 줄 = 계약 하나의 제품 하나. 같은 '계약번호' 줄은 한 계약으로 묶인다
(계약 정보는 처음 채운 줄 값, 특허는 출원번호로 중복 없이 모으고, 제품은 줄마다 하나씩).
'서식' 칸이 비면 화면에서 고른 기본 서식을 쓰고, 고르면 특허 종류(등록·출원)에 맞는 서식으로 바꾼다. 빈 칸은 (키가 있으면) KIPRIS·공공데이터로 채울 수 있다.

결과: 계약마다 HWPX 파일 하나와, 계약별 결과·확인할 점을 적은 '생성결과.xlsx'.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .contract import split_by_patent, DEAD_STATUS, ContractInput, PatentRow, Product, document_title, fill_contract, parse_consent, parse_percent, \
    template_fields, to_number, uses_amounts
from .xlsx import date_value, read_sheets, write_xlsx

COLUMNS = ["계약번호", "서식", "상호", "대표자", "대표자 직함", "사업자등록번호", "주소",
           "출원번호", "등록번호", "발명의 명칭", "실시 시작일", "실시기간(년)", "계약일",
           "실시제품명", "총판매예정수량", "단위", "제품판매단가(원)", "점유율(%)", "기본율(%)", "국가지분율(%)", "특약사항",
           "개업일자", "권리자", "연락처", "법인등록번호", "신청일", "수의계약의 근거", "최소실시료(원)", "행정정보 동의"]
WIDTHS = [10, 22, 22, 10, 11, 15, 34, 18, 13, 34, 13, 11, 13, 20, 13, 7, 15, 9, 9, 11, 40, 13, 24, 15, 16, 13, 34, 14, 13]
GUIDE = [
    ["엑셀로 계약서 여러 건 만들기 — 작성 방법"],
    [""],
    ["· '계약' 시트에 한 줄에 제품 하나씩 적습니다. 같은 계약번호 줄은 한 계약으로 묶입니다."],
    ["· 계약 정보(상호·대표자·특허·기간 등)는 그 계약의 첫 줄에만 적어도 됩니다."],
    ["· 한 계약번호에 특허가 여럿이면 줄마다 출원번호·발명의 명칭을 다르게 적습니다. 특허마다 계약서가 하나씩 따로 만들어집니다"],
    ["  (화면의 '특허마다 계약서 따로'를 끄면 한 계약서에 모두 들어갑니다). 제품은 같은 줄의 특허 계약서에 들어가고, 특허 칸이 빈 줄의 제품은"],
    ["  바로 위 특허의 것으로 봅니다. 제품을 한 특허에만 적으면 모든 계약서에 같은 제품·실시료가 들어갑니다."],
    ["· '서식'에는 프로그램에 등록한 서식 이름을 적습니다. 비우면 화면에서 고른 기본 서식을 쓰되, '특허 종류에 맞춰 서식 자동 선택'을"],
    ["  켜 두면 특허가 모두 출원 중인 계약은 출원 중 직무발명 서식으로, 등록 특허가 있으면 등록 특허 서식으로 만듭니다."],
    ["· 날짜는 2026. 1. 1. / 2026-01-01 / 엑셀 날짜 모두 됩니다. 기본율이 비면 3%, 단위가 비면 '개'입니다."],
    ["· 등록번호·발명의 명칭·상호·대표자·주소가 비어 있으면, 설정에 인증키가 있을 때 KIPRIS·공공데이터포털로 채웁니다."],
    ["· 예정 실시료 = 총판매예정수량 × 제품판매단가 × 점유율 × 기본율 × 국가지분율 (프로그램이 계산합니다)."],
    ["· 특약사항은 비우면 서식의 '없음' 그대로입니다. 한 칸 안에서 Alt+Enter 로 줄을 바꾸면 줄마다 한 문단이 됩니다."],
    ["· 상호·대표자·주소가 비어 있으면 이 PC의 거래처 기록(전에 계약서를 만든 사업자)으로 채웁니다. 개인사업자도 됩니다."],
    ["· 개업일자(사업자등록증의 개업연월일, 선택)를 적으면 인증키가 있을 때 사업자번호·대표자·개업일자가 국세청 자료와 맞는지 확인합니다."],
    ["· 연락처·신청일·수의계약의 근거는 계약서 앞의 수의계약신청서에 들어갑니다 (모두 선택). 근거가 비면 서식에 적힌 기본 근거를 씁니다."],
    ["· 행정정보 동의는 신청인이 답한 대로 '동의함' 또는 '동의하지 않음'으로 적습니다. 비우면 신청서에 표시하지 않습니다."],
    ["· 법인등록번호는 농림축산검역본부 서식의 서명란에, 최소실시료는 전용실시권 서식에 들어갑니다 (선택)."],
    ["· 무상·전용실시권 서식은 자동으로 고르지 않으니 '서식' 칸에 이름을 적으세요. 무상 서식은 수량·단가·비율을, 전용실시권 서식은 수량·단가를 비워도 됩니다."],
]
EXAMPLE = ["2026-001", "", "주식회사 예시바이오", "홍길동", "대표이사", "123-45-67891", "○○도 ○○시 ○○로 123",
           "10-2020-0123456", "", "", "2026. 1. 1.", 3, "", "예시 제품", 1000, "개", 10000, 30, 3, 100, "", "", "", "063-000-0000", "", "", "", "", ""]


def template_xlsx(template_names: list[str] | None = None) -> bytes:
    """빈 엑셀 양식 (예시 한 줄 + 작성 방법 + 등록한 서식 이름)."""
    guide = GUIDE + ([[""], ["등록한 서식 이름"]] + [[n] for n in template_names] if template_names else [])
    return write_xlsx({"계약": [COLUMNS, EXAMPLE], "작성 방법": guide}, {"계약": WIDTHS, "작성 방법": [110]})


@dataclass
class BatchItem:
    key: str
    template: str = ""
    data: ContractInput = field(default_factory=ContractInput)
    rows: list[int] = field(default_factory=list)        # 엑셀 줄 번호 (사람이 찾기 쉽게)
    notes: list[str] = field(default_factory=list)
    output: str = ""
    ok: bool = False
    used_template: str = ""                               # 실제로 쓴 서식 (자동 선택이면 그 결과)
    start_date: str = ""                                  # 개업일자 (국세청 진위확인용, 선택)
    fields: set[str] | None = None                        # 쓴(쓸) 서식의 자리표시 이름들
    group: str = ""                                       # 특허마다 나눈 계약이면 원래 계약번호
    auto_reason: str = ""                                 # 특허 종류로 서식을 바꿨으면 그 까닭

    @property
    def royalty_for_display(self) -> int | str:
        if not uses_amounts(self.fields):                 # 무상 0원 · 전용실시권 최소실시료
            return self.data.min_royalty if self.fields and "최소실시료" in self.fields else 0
        return "" if any(p.invalid_rates() for p in self.data.products) else self.data.total_royalty


def _rate(text: str, bad: list[str], label: str, *, default: float = 0.0) -> float:
    value = parse_percent(text, default=default)
    if value is None:
        bad.append(f"{label} '{text}'을(를) 유효한 비율로 읽지 못했습니다")
        return 0.0
    return value


def _num(t: str, kind=float, bad: list | None = None, label: str = ""):
    """칸 글 → 숫자 ('1,000개'·'10,000원'·'30%'도). 숫자를 못 읽으면 0, bad 에 사람이 읽을 까닭을 더한다."""
    v = to_number(t, kind)
    if v is None:
        if bad is not None:
            bad.append(f"{label} '{t}'을(를) 숫자로 읽지 못했습니다 (글자만 있거나, 개수·금액에 소수가 있어요)")
        return kind(0)
    return v


# 한 계약에 하나뿐인 칸 — 첫 줄(처음 적은 줄)의 값을 쓴다. 뒤 줄에 다른 값이 있으면 계약번호를 잘못 적었을 수 있다
ONE_PER_CONTRACT = ["서식", "상호", "대표자", "대표자 직함", "사업자등록번호", "주소", "실시 시작일", "실시기간(년)", "계약일", "특약사항",
                    "연락처", "법인등록번호", "신청일", "수의계약의 근거", "최소실시료(원)", "행정정보 동의"]


def _same_key(name: str, text: str) -> str:
    """값이 같은지 볼 때 쓰는 꼴 — 띄어쓰기, 번호의 하이픈, 날짜 적는 법 차이는 같은 것으로."""
    if name in ("사업자등록번호", "법인등록번호", "연락처", "최소실시료(원)"):
        return re.sub(r"[^0-9]", "", text)
    if name in ("실시 시작일", "계약일", "신청일"):
        return str(date_value(text) or text)
    return re.sub(r"\s", "", text)


HEAD_ROWS = 20                                            # 머리행을 찾아볼 줄 수
TEXT_COLUMNS = ["계약번호", "서식", "상호", "대표자", "대표자 직함", "사업자등록번호", "주소", "출원번호", "등록번호", "발명의 명칭",
                "실시제품명", "단위", "특약사항", "개업일자", "권리자", "연락처", "법인등록번호", "수의계약의 근거", "행정정보 동의"]
_XL_ERROR = re.compile(r"#(N/A|REF!|VALUE!|NAME\?|DIV/0!|NULL!|NUM!|SPILL!|CALC!)")


def _head_count(row: list[str]) -> int:
    """줄에 들어 있는 머리글 수."""
    cells = {re.sub(r"\s", "", x).split("(")[0] for x in row}
    return len(cells & {re.sub(r"\s", "", c).split("(")[0] for c in COLUMNS})


def _same_patent(p: PatentRow, app: str, reg: str, title: str) -> bool:
    """이미 적은 특허인지 — 번호는 하이픈 차이를 무시하고, 어느 한쪽에 번호가 없으면 명칭으로 본다."""
    from .lookup import digits, flat_title, format_registration
    if app and p.application_number:
        return digits(app) == digits(p.application_number)
    if reg and p.register_number:
        return digits(format_registration(reg)) == digits(format_registration(p.register_number))
    return bool(title and flat_title(title) == flat_title(p.title)
                and not ((app or reg) and (p.application_number or p.register_number)))


def parse_rows(rows: list[list[str]]) -> list[BatchItem]:
    """'계약' 시트 행들 → 계약 목록. 머리행은 이름으로 찾으므로 열 순서가 바뀌어도 된다."""
    if not any(any(x.strip() for x in r) for r in rows):
        return []
    top = next((i for i, r in enumerate(rows[:HEAD_ROWS]) if _head_count(r) >= 2), None)    # 머리행 위에 제목 줄이 있어도 된다
    if top is None:
        raise ValueError("'계약번호·상호·출원번호' 같은 머리글이 있는 줄을 찾지 못했어요. "
                         "[엑셀 양식 내려받기…]로 받은 양식에 적었는지, '계약' 시트가 맞는지 확인하세요.")
    head = [re.sub(r"\s", "", h) for h in rows[top]]

    def col(name):
        key = re.sub(r"\s", "", name)
        if key in head:                                   # '대표자'가 '대표자직함' 열을 집지 않게, 똑같은 이름이 먼저
            return head.index(key)
        return next((i for i, h in enumerate(head) if h.startswith(key.split("(")[0]) and h not in names), None)
    names = {re.sub(r"\s", "", c) for c in COLUMNS}
    idx = {c: col(c) for c in COLUMNS}
    items: dict[str, BatchItem] = {}
    last_key = ""
    patent_at: dict[str, int] = {}                        # 계약번호 → 마지막으로 적은 특허가 몇 번째인지
    first: dict[str, dict[str, str]] = {}                 # 계약번호 → 처음 적은 값
    for n, row in enumerate(rows[top + 1:], start=top + 2):
        broken = [c for c in TEXT_COLUMNS if idx[c] is not None and idx[c] < len(row) and _XL_ERROR.fullmatch(row[idx[c]].strip())]
        row = ["" if any(i == idx[c] for c in broken) else x for i, x in enumerate(row)]
        g = lambda c: (row[idx[c]].strip() if idx[c] is not None and idx[c] < len(row) else "")
        if not any(x.strip() for x in row):
            continue
        # 계약번호가 수식 오류면 앞 계약에 섞이지 않게 따로 만든다
        key = f"{n}행" if "계약번호" in broken else g("계약번호") or last_key or f"{n}행"
        last_key = key
        it = items.setdefault(key, BatchItem(key))
        it.rows.append(n)
        if broken:
            it.notes.append(f"{n}행: {'·'.join(broken)} 칸이 엑셀 오류(#N/A 등)라 빈 칸으로 봤어요. 엑셀의 수식을 확인하세요.")
        d = it.data
        mine = first.setdefault(key, {})
        fresh = {c for c in ONE_PER_CONTRACT if g(c) and c not in mine}      # 이 줄에서 처음 나온 칸
        diff = [c for c in ONE_PER_CONTRACT if g(c) and c in mine and _same_key(c, g(c)) != _same_key(c, mine[c])]
        mine.update({c: g(c) for c in fresh})
        if diff:
            it.notes.append(f"{n}행: 같은 계약번호({key})인데 앞줄과 달라요 — "
                            + ", ".join(f"{c} '{g(c)[:30]}'(앞줄 '{mine[c][:30]}')" for c in diff)
                            + ". 앞줄 값으로 만드니, 다른 계약이면 계약번호를 고치세요.")
        it.template = it.template or g("서식")
        it.start_date = it.start_date or g("개업일자")
        d.company = d.company or g("상호")
        d.ceo = d.ceo or g("대표자")
        if "대표자 직함" in fresh:
            d.ceo_title = g("대표자 직함")
        d.bizno = d.bizno or g("사업자등록번호")
        d.address = d.address or g("주소")
        d.special = d.special or g("특약사항")
        if d.start is None and g("실시 시작일"):
            d.start = date_value(g("실시 시작일"))
            if d.start is None:
                it.notes.append(f"{n}행: 실시 시작일 '{g('실시 시작일')}'을 날짜로 읽지 못했습니다.")
        bad: list[str] = []
        if "실시기간(년)" in fresh:
            years = _num(g("실시기간(년)"), int, bad, "실시기간")
            if years < 1 and not bad:                     # 숫자로 못 읽은 것은 bad 가 알린다
                it.notes.append(f"{n}행: 실시기간 '{g('실시기간(년)')}'을(를) 쓸 수 없어 1년으로 만들어요. 1년 이상으로 적으세요.")
            d.years = max(1, years)
        if "계약일" in fresh:
            d.contract_date = date_value(g("계약일"))
            if d.contract_date is None:
                it.notes.append(f"{n}행: 계약일 '{g('계약일')}'을 날짜로 읽지 못해 계약일을 비워 만들어요.")
        d.phone = d.phone or re.sub(r"^(10)(\d{4})(\d{4})$", r"0\1-\2-\3", g("연락처"))    # 엑셀이 숫자로 읽어 앞의 0 이 빠진 휴대전화
        d.corp_no = d.corp_no or g("법인등록번호")
        d.basis = d.basis or g("수의계약의 근거")
        if "신청일" in fresh:
            d.apply_date = date_value(g("신청일"))
            if d.apply_date is None:
                it.notes.append(f"{n}행: 신청일 '{g('신청일')}'을 날짜로 읽지 못해 신청일을 비워 만들어요.")
        if "행정정보 동의" in fresh:
            answer = parse_consent(g("행정정보 동의"))
            if answer is None:
                it.notes.append(f"{n}행: 행정정보 동의 '{g('행정정보 동의')}'을(를) 읽지 못해 표시하지 않아요. '동의함' 또는 '동의하지 않음'으로 적으세요.")
            d.consent = answer or ""
        if "최소실시료(원)" in fresh:
            d.min_royalty = _num(g("최소실시료(원)"), int, bad, "최소실시료")
        app, reg, title = g("출원번호"), g("등록번호"), g("발명의 명칭")
        mine_no = patent_at.get(key, 0)                       # 특허 칸이 빈 줄은 바로 위 특허의 제품
        if app or reg or title:
            same = next((p for p in d.patents if _same_patent(p, app, reg, title)), None)
            if same is None:
                d.patents.append(PatentRow(app, reg, title, g("권리자")))
                mine_no = len(d.patents)
            else:                                         # 같은 특허를 다시 적은 줄 — 앞줄에서 빈 칸만 채운다
                mine_no = next(i for i, p in enumerate(d.patents, 1) if p is same)
                same.application_number = same.application_number or app
                same.register_number = same.register_number or reg
                same.title = same.title or title
                same.holder = same.holder or g("권리자")
        patent_at[key] = mine_no
        if g("실시제품명") or g("총판매예정수량"):
            d.products.append(Product(g("실시제품명"), _num(g("총판매예정수량"), int, bad, "총판매예정수량"),
                                      g("단위") or "개",
                                      _num(g("제품판매단가(원)"), int, bad, "제품판매단가"),
                                      _rate(g("점유율(%)"), bad, "점유율"),
                                      _rate(g("기본율(%)"), bad, "기본율", default=3.0),
                                      _rate(g("국가지분율(%)"), bad, "국가지분율"), mine_no))
        it.notes += [f"{n}행: {b}" for b in bad]
    return list(items.values())


def read_contracts(path: str | Path) -> list[BatchItem]:
    sheets = read_sheets(Path(path).read_bytes(), percentage_columns=("점유율", "기본율", "국가지분율"),
                         header=lambda cells: _head_count(cells) >= 2)      # parse_rows 와 같은 줄을 머리행으로
    rows = next((r for name, r in sheets if name.strip() == "계약"), sheets[0][1] if sheets else [])
    return parse_rows(rows)


def split_items(items: list[BatchItem]) -> list[BatchItem]:
    """특허가 여럿인 계약을 특허마다 하나씩 나눈다 (계약번호 뒤에 -1, -2 …). 원래 목록은 그대로 둔다."""
    from dataclasses import replace
    out, keys = [], {it.key for it in items}
    for it in items:
        if len(it.data.patents) < 2:
            out.append(it)
            continue
        data, notes = it.data, list(it.notes)
        if len({p.patent_no for p in data.products} - {0}) <= 1:        # 제품을 한 특허 줄에만 적었다 → 함께 쓴다
            data = replace(data, products=[replace(p, patent_no=0) for p in data.products])
            if data.products:
                notes.append(f"특허 {len(data.patents)}건의 계약서에 같은 제품·실시료가 각각 들어가요. "
                             "특허마다 다르면 엑셀에서 그 특허 줄에 제품을 적으세요.")
        for i, part in enumerate(split_by_patent(data), 1):
            key = f"{it.key}-{i}"
            while key in keys:
                key += "'"
            keys.add(key)
            out.append(BatchItem(key, it.template, part, list(it.rows), list(notes), start_date=it.start_date, group=it.key))
    return out


def fill_from_partners(items: list[BatchItem], lib) -> None:
    """비어 있는 상호·대표자·주소·개업일자를 거래처 기록으로 채운다 (개인사업자도)."""
    from . import partners
    for it in items:
        done = partners.fill(lib, it.data)
        rec = partners.get(lib, it.data.bizno) or {}
        if not it.start_date and rec.get("start_date"):
            it.start_date = rec["start_date"]
        if done:
            note = f"거래처 기록으로 {'·'.join(done)} 채움"
            if note not in it.notes:
                it.notes.append(note)


def check_statuses(items: list[BatchItem], data_key: str, status_post=None) -> None:
    """모든 계약의 사업자번호를 국세청 상태조회로 한 번에 확인 — 휴업·폐업·미등록이면 확인할 점으로.
    (상호·대표자·주소를 엑셀에 다 적은 계약도 확인한다.)"""
    from .lookup import LookupError, business_statuses, digits, status_note
    if not data_key:
        return
    try:
        rows = business_statuses([it.data.bizno for it in items], data_key, post=status_post)
    except LookupError as e:
        for it in items:
            it.notes.append(f"국세청 상태조회 실패: {e}")
        return
    for it in items:
        d = digits(it.data.bizno)
        if len(d) == 10:
            note = status_note(rows.get(d, {}))
            if note and note not in it.notes:
                it.notes.append(note)


def verify_business(item: BatchItem, data_key: str, validate=None) -> None:
    """개업일자가 있으면 국세청 진위확인 — 맞지 않으면 확인할 점으로 남긴다 (계약서는 만든다)."""
    from .lookup import LookupError, validate_business
    d = item.data
    if not (data_key and item.start_date and d.bizno and d.ceo):
        return
    try:
        v = (validate or validate_business)(d.bizno, data_key, d.ceo, item.start_date, d.company)
    except LookupError as e:
        item.notes.append(f"국세청 진위확인 실패: {e}")
        return
    if not v.valid or v.name_ok is False:
        item.notes.append("국세청 진위확인: " + v.message)


def _patent_diff(p, found) -> list[str]:
    """엑셀에 적은 등록번호·발명의 명칭이 KIPRIS 와 다르면 알려 줄 글 (띄어쓰기·문장부호 차이는 같은 것으로)."""
    from .lookup import digits, flat_title, format_registration
    no, out = p.application_number or p.register_number, []
    reg = lambda s: digits(format_registration(s)) if s else ""       # noqa: E731
    if p.application_number and p.register_number and reg(p.register_number) != reg(found.register_number):
        out.append(f"{no}: 적은 등록번호 {p.register_number}이(가) KIPRIS 와 달라요 "
                   f"(KIPRIS: {found.register_number or '등록번호 없음'})")
    if p.title and found.title and flat_title(p.title) != flat_title(found.title):
        out.append(f"{no}: 적은 발명의 명칭이 KIPRIS 와 달라요 (KIPRIS: {found.title})")
    return out


def _cached(fn):
    """같은 특허를 여러 계약에 적었을 때 한 번만 조회한다 (실패는 기억하지 않고 다시 해 본다)."""
    memo = {}

    def look(no, key, kind=None):
        k = (re.sub(r"[^0-9]", "", no), kind)
        if k not in memo:
            memo[k] = fn(no, key, kind=kind)
        return memo[k]
    return look


def _merged(patents: list) -> list:
    """조회로 번호를 채우고 보니 같은 특허인 줄은 하나로 (한 줄은 출원번호, 다른 줄은 등록번호나 명칭만 적었을 때)."""
    out, seen = [], set()
    for p in patents:
        no = re.sub(r"[^0-9]", "", p.application_number or "")
        if no and no in seen:
            continue
        seen.add(no)
        out.append(p)
    return out


def _number_from_title(item, p, key, title_search) -> None:
    """번호 없이 명칭만 적은 특허: 명칭이 똑같은 특허가 하나뿐이면 번호를 채운다. 여럿이면 고르지 않고 후보를 알린다."""
    from .lookup import patents_titled
    same = patents_titled(p.title, key, title_search)
    if len(same) == 1:
        p.application_number = same[0].application_number
        item.notes.append(f"'{p.title}': 명칭이 똑같은 특허를 찾아 출원번호 {p.application_number}을(를) 넣었어요. 맞는지 확인하세요.")
    elif same:
        item.notes.append(f"'{p.title}': 명칭이 똑같은 특허가 {len(same)}건이라 고르지 못했어요 — 출원번호를 적으세요: "
                          + ", ".join(f"{s.application_number}({s.status or '상태 모름'})" for s in same[:5]))
    else:
        item.notes.append(f"'{p.title}': 명칭이 똑같은 특허를 찾지 못했어요. 출원번호를 적으세요.")


def enrich(item: BatchItem, kipris_key: str = "", data_key: str = "", patent_lookup=None, business_lookup=None,
           title_search=None) -> None:
    """비어 있는 특허·사업자 정보를 조회로 채운다 (키가 있을 때만). 조회 실패는 확인할 점으로 남긴다.
    특허는 다 적은 줄도 조회해 권리 상태를 확인하고, 적은 등록번호·명칭이 KIPRIS 와 다르면 알려 준다 (적은 값은 그대로 쓴다)."""
    from .lookup import LookupError, format_application, format_bizno, lookup_business, lookup_patent
    patent_lookup = patent_lookup or lookup_patent
    business_lookup = business_lookup or lookup_business
    d = item.data
    if kipris_key:
        for p in d.patents:
            try:
                if p.title and not p.application_number and not p.register_number:
                    _number_from_title(item, p, kipris_key, title_search)
                if not p.application_number and not p.register_number:
                    continue
                found = patent_lookup(p.application_number or p.register_number, kipris_key,
                                      kind="출원" if p.application_number else "등록")
                item.notes += _patent_diff(p, found)
                p.application_number = p.application_number or found.application_number
                p.register_number = p.register_number or found.register_number
                p.title = p.title or found.title
                p.holder = p.holder or ", ".join(found.applicants)
                p.application_date = p.application_date or getattr(found, "application_date", None)
                p.status = found.status or p.status
                if found.status and found.status != "등록" and p.register_number == "" and found.status not in DEAD_STATUS:
                    item.notes.append(f"{found.application_number}: 등록상태 '{found.status}'")
            except LookupError as e:
                item.notes.append(f"특허 조회 실패({p.application_number or p.register_number or p.title}): {e}")
        d.patents = _merged(d.patents)
    for p in d.patents:
        if re.fullmatch(r"\d{13}", p.application_number or ""):
            p.application_number = format_application(p.application_number)
    if data_key and d.bizno and not (d.company and d.ceo and d.address):
        try:
            known = dict(known_names=[d.ceo] if d.ceo else [], known_starts=[item.start_date] if item.start_date else [])
            try:
                biz = business_lookup(d.bizno, data_key, d.company, **known)
            except TypeError:                                 # 대표자·개업일자 후보를 받지 않는 조회 함수
                biz = business_lookup(d.bizno, data_key, d.company)
            d.company = d.company or biz.name
            if getattr(biz, "ceo_verified", False):          # 국세청으로 고른 현행 대표자가 엑셀 값보다 먼저
                if d.ceo and d.ceo != biz.ceo:
                    item.notes.append(f"엑셀의 대표자 '{d.ceo}' 대신 국세청 자료와 맞는 현행 대표자 '{biz.ceo}'로 만들었어요")
                d.ceo = biz.ceo
                item.start_date = item.start_date or biz.start_date
            d.ceo = d.ceo or biz.ceo
            d.address = d.address or biz.address
            if biz.source == "fsc":
                d.corp_no = d.corp_no or dict(biz.extra).get("법인등록번호", "")
            item.notes += [n for n in biz.notes if n not in item.notes]
        except LookupError as e:
            item.notes.append(f"사업자 조회 실패: {e}")
    d.bizno = format_bizno(d.bizno) if d.bizno else d.bizno


# ---------------------------------------------------------------- 특허 종류에 맞는 서식
_KIND_CACHE: dict[tuple, str | None] = {}


def template_kind(path: str | Path) -> str | None:
    """서식이 어떤 특허용인지: '등록'(특허번호(출원번호)·{{특허번호}}) / '출원'(출원 중 직무발명) / None(모름)."""
    from .hwpxio import HP, HwpxPackage, para_text, parse_xml
    from .placeholders import fields_in
    try:
        st = Path(path).stat()
        key = (str(path), st.st_mtime, st.st_size)
    except OSError:
        return None
    if key in _KIND_CACHE:
        return _KIND_CACHE[key]
    kind = None
    try:
        pkg = HwpxPackage.open(path)
        roots = [parse_xml(pkg.files[sp]) for sp in pkg.section_paths()]
        names = {n for r in roots for n in fields_in(r)}
        if names:
            if names & {"특허번호", "등록번호", "계약특허번호"}:
                kind = "등록"
            elif "출원번호" in names:
                kind = "출원"
        else:
            text = " ".join(para_text(p) for r in roots for p in r.iter(f"{{{HP}}}p"))
            if re.search(r"특허번호\s*\(\s*출원번호\s*\)\s*[:：]", text):
                kind = "등록"
            elif re.search(r"출원번호\s*[:：]", text):
                kind = "출원"
    except Exception:  # noqa: BLE001 — 못 읽는 서식은 '모름'
        kind = None
    _KIND_CACHE[key] = kind
    return kind


def patent_kind(data: ContractInput) -> str:
    """계약 특허가 하나라도 등록번호가 있으면 '등록', 모두 출원 중이면 '출원'."""
    return "등록" if any(p.register_number for p in data.patents) else "출원"


def template_holder(name: str, path: str | Path = "") -> str:
    """서식의 보유기관 표시 — 이름(또는 파일 이름) 맨 앞 '기관명_' (예: '검역본부_계약서…' → '검역본부').
    '05_계약서(농림축산검역본부)_개정'처럼 번호로 시작하면 괄호 안의 기관. 농촌진흥청 서식은 다른 기관 특허에도 쓰는
    일반 서식이라 표시가 없는 것으로 본다. 없으면 빈 글."""
    for n in (name or "", Path(path).stem if path else ""):
        n = n.strip("“”\" ")
        if re.match(r"\d+_", n):
            m = re.search(r"\(([^()]*(?:청|본부|원|부|처|소|센터))\)", n)
            if m and m.group(1) != "농촌진흥청":
                return m.group(1)
        elif "_" in n:
            head = n.split("_", 1)[0].strip()
            if len(head) >= 2:
                return head
    return ""


def special_kind(name: str, path: str | Path = "") -> str:
    """사람이 정해서만 쓰는 서식: '무상' / '전용' (특허만 보고는 알 수 없어 자동으로 고르지 않는다). 아니면 빈 글."""
    text = f"{name} {Path(path).stem if path else ''}"
    return "무상" if "무상" in text else "전용" if "전용실시" in text else ""


def choose_template(templates: dict[str, str], kind: str, holders, n_products: int,
                    default: str = "") -> tuple[str, str]:
    """특허 종류(등록·출원)·보유기관·제품 수에 맞는 서식 (이름, 까닭). 맞는 서식이 없으면 (default, '').
    - 종류: 서식 안의 자리표시·문구로 가린 등록용/출원용 (template_kind)
    - 보유기관: 서식 이름 맨 앞 '기관명_'이 특허 권리자·출원인 글에 들어 있으면 그 서식, 없으면 기관 표시 없는 서식
    - 제품 수: 같은 조건이면 제품이 여럿일 때 '여러' 서식, 하나일 때 '여러'가 아닌 서식"""
    if special_kind(default, templates.get(default, "")):           # 무상·전용실시권을 골라 두었으면 그대로
        return default, ""
    holder_text = " ".join(h for h in holders if h)
    seen, cands = set(), []
    for name, path in templates.items():
        if path in seen or not Path(path).exists():
            continue
        seen.add(path)
        if template_kind(path) == kind and not special_kind(name, path):
            cands.append((name, path, template_holder(name, path)))
    if not cands:
        return default, ""
    if holder_text.strip():
        pool = [c for c in cands if c[2] and c[2] in holder_text] or [c for c in cands if not c[2]] or cands
    else:                                    # 권리자를 모르면 고른 서식이 맞는 종류면 그대로
        pool = [c for c in cands if c[0] == default] or [c for c in cands if not c[2]] or cands

    def multi(c):
        return "여러" in c[0] or "여러" in Path(c[1]).stem
    pool.sort(key=lambda c: (multi(c) != (n_products > 1), c[0] != default))
    name, path, tag = pool[0]
    why = ["등록 특허" if kind == "등록" else "출원 중 특허"]
    if tag and tag in holder_text:
        why.append(f"보유기관 {tag}")
    if any(multi(c) for c in pool) and any(not multi(c) for c in pool):
        why.append(f"제품 {max(n_products, 1)}개")
    return name, " · ".join(why)


def pick_template(it: BatchItem, templates: dict[str, str], default: str, auto: bool) -> tuple[str, str]:
    """쓸 서식 이름과 (자동으로 바꿨으면) 그 까닭.
    엑셀 '서식' 칸에 적었으면 그대로. 비었으면 기본 서식, auto 면 특허 종류(등록·출원)·보유기관·제품 수에 맞는 서식."""
    if it.template or not auto:
        return it.template or default, ""
    name, why = choose_template(templates, patent_kind(it.data), [p.holder for p in it.data.patents],
                                len(it.data.products), default)
    if not why or name == default:
        return default, ""
    return name, f"{why}에 맞춰 '{name}' 서식으로 만들었어요"


def _safe(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|\s]+', "_", name).strip("_")[:60] or "계약"


def _write_unique(path: Path, data: bytes, *, paired_pdf: bool = False, retry_locked: bool = False) -> Path:
    """기존 결과를 보존하고 비어 있는 이름에만 쓴다(Windows 대소문자도 무시)."""
    from itertools import count

    taken = {p.name.casefold() for p in path.parent.iterdir()}
    for n in count(1):
        target = path if n == 1 else path.with_name(f"{path.stem} ({n}){path.suffix}")
        if target.name.casefold() in taken or (paired_pdf and target.with_suffix(".pdf").name.casefold() in taken):
            continue
        try:
            f = target.open("xb")                 # 목록 확인 후 다른 실행이 만들었어도 덮어쓰지 않는다
        except FileExistsError:
            continue
        except PermissionError:
            if not retry_locked or n >= 100:      # 결과 엑셀 잠금은 다음 이름으로 다시 시도한다
                raise
            continue
        try:
            with f:
                f.write(data)
        except OSError:
            try:
                target.unlink()
            except OSError:
                pass
            raise
        return target


STOPPED = "중지해서 만들지 않았어요."


def run_batch(items: list[BatchItem], templates: dict[str, str], default: str, out_dir: str | Path,
              kipris_key: str = "", data_key: str = "", unify: bool = True, progress=None,
              patent_lookup=None, business_lookup=None, pdf: bool = False, pdf_maker=None,
              auto_kind: bool = False, partners_lib=None, validate=None, status_post=None,
              stop=None, report: bool = True,
              letters: dict | None = None) -> Path | None:
    """계약마다 HWPX 를 만들고 '생성결과.xlsx' 경로를 돌려준다. 하나가 실패해도 나머지는 만든다.
    pdf=True 면 만든 HWPX 마다 같은 이름의 PDF 도 만든다 (한글 한 번 띄워 차례로, pdf_maker 는 시험용).
    auto_kind=True 면 '서식' 칸이 빈 계약은 특허 종류(등록·출원)에 맞는 서식으로 만든다 (조회로 등록번호를 채운 뒤 판단).
    report=False 면 결과 엑셀을 만들지 않고 None 을 돌려준다.
    letters 를 주면(담당자 연락처, 비어도 됨) 공동특허마다 공유자에게 보낼 동의요청 공문도 만든다.
    stop() 이 참이 되면 만들던 계약까지만 끝내고 나머지는 만들지 않는다 (결과 엑셀에는 모두 적는다).
    partners_lib 를 주면 빈 사업자 정보를 거래처 기록으로 채우고, 만든 계약의 사업자를 거래처 기록에 남긴다."""
    import contextlib
    from tempfile import TemporaryDirectory
    from .verify import verify
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    if partners_lib is not None:
        fill_from_partners(items, partners_lib)
    check_statuses(items, data_key, status_post)          # 휴·폐업 확인 (한 번에)
    if patent_lookup is None:
        from .lookup import lookup_patent as patent_lookup
    patent_lookup = _cached(patent_lookup)
    stack, seen = contextlib.ExitStack(), set()
    maker = None
    with stack:
        for k, it in enumerate(items):
            if stop is not None and stop():
                it.output, it.ok = "", False
                it.notes.append(STOPPED)
                continue
            _one(it, k, items, templates, default, out_dir, kipris_key, data_key, unify, progress,
                 patent_lookup, business_lookup, verify, auto_kind, validate, pdf=pdf, seen=seen)
            if it.ok and partners_lib is not None:
                from . import partners
                partners.remember(partners_lib, it.data.bizno, company=it.data.company, ceo=it.data.ceo,
                                  ceo_title=it.data.ceo_title, address=it.data.address, start_date=it.start_date)
            if letters is not None and it.ok:
                _letters(it, out_dir, letters)
            if pdf and it.ok:
                try:
                    if maker is None:
                        from .pdf_export import HancomPdf
                        maker = stack.enter_context(pdf_maker or HancomPdf())
                    src = out_dir / it.output
                    pdf_path = src.with_suffix(".pdf")
                    # 한글 변환기는 대상 파일을 먼저 지운다. 작업 폴더에서 변환한 뒤 새 파일로만 내보낸다.
                    with TemporaryDirectory(prefix=".contract-pdf-", dir=out_dir, ignore_cleanup_errors=True) as tmp:
                        p = maker.convert(src, Path(tmp) / pdf_path.name)
                        p = _write_unique(pdf_path, p.read_bytes())
                    it.output += f", {p.name}"
                except Exception as e:  # noqa: BLE001
                    it.notes.append(f"PDF 를 만들지 못했어요: {e}")
    return _report(items, default, out_dir) if report else None


def _letters(it: BatchItem, out_dir: Path, contact: dict) -> None:
    """공동특허면 공유자마다 동의요청 공문. 못 만들어도 계약서는 그대로 둔다."""
    from .consent_letter import fill_letter, letters_for
    for x in letters_for(it.data):
        try:
            f = _write_unique(out_dir / f"{_safe(it.key)}_{x.file_name}", fill_letter(x, contact))
            it.notes.append(f"공동특허({x.owner}) — 동의요청 공문 '{f.name}'도 만들었어요. 수신 '{x.to}'"
                            + ("과 지분율을" if x.state_share else "을 확인하고 빈 지분율을") + (" 확인하세요." if x.state_share else " 채우세요."))
        except Exception as e:  # noqa: BLE001
            it.notes.append(f"공동특허({x.owner}) 동의요청 공문을 만들지 못했어요: {e}")


def _one(it, k, items, templates, default, out_dir, kipris_key, data_key, unify, progress,
         patent_lookup, business_lookup, verify, auto_kind=False, validate=None, *, pdf=False, seen=None) -> None:
    it.output, it.ok = "", False
    if progress:
        progress(k, len(items), it.key)
    if kipris_key or data_key:                       # 조회로 등록번호를 채운 뒤에 특허 종류를 본다
        enrich(it, kipris_key, data_key, patent_lookup, business_lookup)
    if it.group and seen is not None and it.data.patents:      # 조회로 번호를 채우고 보니 같은 특허면 두 번 만들지 않는다
        p = it.data.patents[0]
        no = re.sub(r"[^0-9]", "", p.application_number or "")
        if no and (it.group, no) in seen:
            it.notes.append(f"{p.application_number}: 이 계약번호({it.group})에서 이미 다룬 특허라 또 만들지 않았어요.")
            return
        seen.add((it.group, no))
    verify_business(it, data_key, validate)
    name, why = pick_template(it, templates, default, auto_kind)
    it.used_template, it.auto_reason = name, why
    path = templates.get(name)
    if not path or not Path(path).exists():
        it.notes.append(f"서식 '{name}'을(를) 찾지 못했습니다. 등록한 서식 이름을 확인하세요.")
        return
    fields = template_fields(path)
    it.fields = fields
    problems = it.data.problems(fields)
    if problems:
        it.notes += problems
        return
    try:
        data, missing = fill_contract(path, it.data, unify=unify)
    except Exception as e:  # noqa: BLE001
        it.notes.append(f"만들지 못했습니다: {e}")
        return
    it.notes += missing + verify(data) + [n for n in it.data.check_notes() if n not in it.notes]
    f = out_dir / f"{_safe(it.key)}_{_safe(it.data.company)}_{document_title(name)}.hwpx"
    try:
        f = _write_unique(f, data, paired_pdf=pdf)
    except OSError as e:                             # 한글에서 열어 둔 파일 등 — 이 계약만 못 만들고 나머지는 계속
        it.notes.append(f"'{f.name}'에 저장하지 못했어요 — 한글에서 열려 있으면 닫고 다시 만드세요 ({e.strerror or e}).")
        return
    it.output, it.ok = f.name, True


def _report(items, default, out_dir: Path) -> Path:
    report = [["계약번호", "엑셀 줄", "상호", "서식", "총예정실시료(원)", "결과", "파일", "확인할 점"]]
    for it in items:
        report.append([it.key, ", ".join(map(str, it.rows)), it.data.company, (it.used_template or it.template or default) + (" (특허 종류로 자동)" if it.auto_reason else ""),
                       it.royalty_for_display, "만듦" if it.ok else "못 만듦", it.output, " / ".join(it.notes)])
    data = write_xlsx({"결과": report}, {"결과": [10, 9, 22, 22, 15, 8, 48, 80]})
    return _write_unique(out_dir / "생성결과.xlsx", data, retry_locked=True)
