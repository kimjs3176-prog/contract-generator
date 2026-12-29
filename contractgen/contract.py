"""기술이전(통상실시권) 계약서 자동 작성.

기관이 쓰는 계약서 양식(HWPX)을 그대로 두고, 아래 자리만 입력값으로 채운다. 글자 모양·표·조항은 손대지 않는다.
  · 서문: 실시권자 상호, 대표자
  · 제1조: 특허번호(출원번호), 발명의 명칭 — 특허가 여럿이면 두 줄을 특허 수만큼 되풀이
  · 제2조: 실시기간(n년간), 총예정실시료(한글 병기), 제품별 표(예정 실시료·총판매예정수량·제품판매단가·점유율·
           기본율·국가지분율·실시제품명). 제품이 여럿이면 〈제품 n〉 묶음을 제품 수만큼 만든다.
  · 마지막: 실시권자 상호·사업자등록번호·주소·대표자
  · (선택) 계약일

양식은 '문구'로 자리를 찾는다(예: '○ 발명의 명칭 :', '1. 실시기간 :', '실시권자 :'). 그래서 조항 번호나 쪽 배치가
조금 달라도 같은 문구를 쓰는 양식이면 동작하고, 찾지 못한 자리는 missing 으로 알려 준다.

예정 실시료 = 총판매예정수량 × 제품판매단가 × 점유율 × 기본율 × 국가지분율 (원 단위 아래 버림).
"""
from __future__ import annotations

import copy
import datetime as _dt
import math
import re
from dataclasses import dataclass, field, replace
from decimal import ROUND_FLOOR, Decimal, InvalidOperation
from pathlib import Path

from .hwpxio import HP, HwpxPackage, cell_paragraphs, iter_cells, local, para_text, parse_xml, run_texts, set_t, \
    t_text, tables_in, to_bytes
from .korean import hangul_amount
from .fit import fit_cells, value_cells
from .placeholders import KEEP_LOOK, PH, fields_in, fill_placeholders


def _dec(v) -> Decimal:
    """숫자 → 10진수 (부동소수는 보이는 값 그대로: 77.6 → Decimal('77.6'))."""
    try:
        return Decimal(str(v))
    except InvalidOperation:
        return Decimal(0)


def to_number(text, kind=float):
    """칸 글 → 숫자. '1,000개'·'10,000 원'·'30 %'·'₩5,000' 처럼 단위가 붙어도 앞의 숫자를 읽는다.
    '1만개'·'5천원'·'1억 2천만원'·'1.5만' 같은 한글 단위도 읽는다 (예전엔 '1만'을 1로 읽어 실시료가 만 배 작아졌다).
    읽을 숫자가 없거나, 정수 칸(kind=int)에 '1.5'처럼 소수가 오면 None (빈 칸은 0)."""
    t = str(text if text is not None else "").replace(",", "").strip()
    if not t:
        return kind(0)
    if re.fullmatch(r"-?\d+(?:\.\d+)?[eE][+-]?\d{1,2}", t):       # 엑셀이 큰 수를 적는 꼴 (1E+5)
        t = f"{Decimal(t):f}"
    t = re.sub(r"(?<![\d.])\d{1,3}(?: \d{3})+(?![\d.])", lambda k: k.group(0).replace(" ", ""), t)   # '1 000' = 1000
    if re.search(r"\d[^\d\s]{0,3}\s*[~～∼–]\s*\d", t):            # '1000~2000' — 어느 값인지 사람이 정해야 한다
        return None
    m = re.search(r"-?\d+(?:\.\d+)?", t)
    if not m:
        return None
    neg, pos = m.group(0).startswith("-"), m.start() + (1 if m.group(0).startswith("-") else 0)
    small = {"십": 10, "백": 100, "천": 1000}
    big = {"만": 10 ** 4, "억": 10 ** 8, "조": 10 ** 12}
    total = group = Decimal(0)
    rx = re.compile(r"\s*(\d+(?:\.\d+)?)?\s*([십백천만억조])?")
    while pos < len(t):
        u = rx.match(t, pos)
        num, unit = u.group(1), u.group(2)
        if not num and not unit:
            break
        if not unit:                                 # 단위 없는 숫자로 끝난다 ('1억 5000')
            group += Decimal(num)
            pos = u.end()
            break
        if unit in small:
            group += (Decimal(num) if num else Decimal(1)) * small[unit]
        else:                                        # 만·억·조: 앞의 묶음('2천', '1.5')에 곱한다
            g = group + (Decimal(num) if num else 0)
            total += (g or Decimal(1)) * big[unit]
            group = Decimal(0)
        pos = u.end()
    v = -(total + group) if neg else total + group
    if kind is int:
        return int(v) if v == v.to_integral_value() else None
    return kind(v)


def parse_percent(text: str, *, default: float = 0.0) -> float | None:
    """비율은 퍼센트 단위의 한 숫자만 허용한다. 빈칸과 잘못된 값은 구분한다."""
    value = text.strip()
    if not value:
        return default
    m = re.fullmatch(r"((?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)\s*[%％]?", value)
    if not m:
        return None
    try:
        number = Decimal(m.group(1))
    except InvalidOperation:
        return None
    return (float(number) or None) if 0 < number <= 100 else None


@dataclass
class Product:
    name: str = ""
    quantity: int = 0            # 총판매예정수량
    unit: str = "개"             # 수량 단위 (개·병·kg …)
    price: int = 0               # 제품판매단가 (원/단위)
    share: float = 0.0           # 점유율 %
    base_rate: float = 3.0       # 기본율 %
    gov_share: float = 100.0     # 국가지분율 %
    patent_no: int = 0           # 특허마다 계약서를 따로 만들 때: 몇 번째 특허의 제품인지 (0 이면 모든 계약서에)

    def invalid_rates(self) -> list[str]:
        return [name for name, value in (("점유율", self.share), ("기본율", self.base_rate), ("국가지분율", self.gov_share))
                if not math.isfinite(value) or not 0 < value <= 100]

    @property
    def royalty(self) -> int:
        """예정 실시료 (원 단위 아래 버림). 소수 오차로 1원 모자라지 않게 10진수로 정확히 계산한다
        (부동소수로는 467,300 × 865,875 × 77.6% × 3% 같은 큰 금액이 1원 적게 나왔다)."""
        v = _dec(self.quantity) * _dec(self.price) * _dec(self.share) * _dec(self.base_rate) * _dec(self.gov_share)
        return int((v / 1_000_000).to_integral_value(ROUND_FLOOR))


# 권리가 살아 있지 않은 KIPRIS 등록상태 → 까닭 ('등록'·'공개'는 계약할 수 있다 — 공개는 출원 중)
DEAD_STATUS = {"소멸": "권리가 이미 끝났어요(존속기간 만료·등록료 미납 등).", "거절": "등록이 거절된 출원이에요.",
               "취하": "취하된 출원이에요.", "포기": "포기된 출원·권리예요.", "무효": "무효가 된 권리예요."}


NO_ADDRESS = "실시권자 주소가 비어 있어요 — 계약서의 주소 자리가 빈칸이 돼요."
MAX_YEARS = 50                       # 특허 존속기간(20년)보다 넉넉히 — 이보다 길면 연도 등을 잘못 적은 것


def add_years(d: _dt.date, years: int) -> _dt.date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:                                      # 2. 29.
        return d.replace(year=d.year + years, day=28)


def bizno_ok(text: str) -> bool:
    """사업자등록번호 10자리의 검증번호(마지막 자리)가 맞는지 — 한 자리를 잘못 치면 거의 항상 어긋난다."""
    d = [int(c) for c in re.sub(r"[^0-9]", "", text or "")]
    if len(d) != 10:
        return False
    total = sum(a * w for a, w in zip(d, (1, 3, 7, 1, 3, 7, 1, 3, 5))) + d[8] * 5 // 10
    return (10 - total % 10) % 10 == d[9]


@dataclass
class PatentRow:
    application_number: str = ""     # 10-2020-0123456
    register_number: str = ""        # 10-2345678 (등록 전이면 빈칸)
    title: str = ""
    holder: str = ""                 # 권리자·출원인 (예: 대한민국(농림축산검역본부장)) — 서식 자동 선택에 쓴다
    application_date: _dt.date | None = None   # 출원일 (조회하면 채워짐) — 존속기간 확인에 쓴다
    status: str = ""                 # KIPRIS 등록상태 (등록·공개·소멸·거절·취하·포기·무효) — 조회했을 때만

    def number_text(self) -> str:
        if self.register_number:
            return f"특허등록 제{self.register_number}호(제{self.application_number}호)"
        return f"특허출원 제{self.application_number}호"

    def contract_text(self) -> str:
        """2026년 개정 계약서 제2조의 번호 꼴: '특허 제…호(출원 제…호)' / 등록 전이면 '특허 출원 제…호'."""
        kind = "실용신안" if re.sub(r"\D", "", self.register_number or self.application_number or "")[:2] == "20" else "특허"
        if not self.register_number:
            return f"{kind} 출원 제{self.application_number}호"
        return f"{kind} 제{self.register_number}호" + (f"(출원 제{self.application_number}호)" if self.application_number else "")

    def expiry(self) -> tuple[_dt.date | None, bool]:
        """(존속기간 만료 예정일, 출원일로 정확히 셌는지). 특허는 출원일 후 20년(특허법 제88조), 실용신안은 10년
        (실용신안법 제22조)이 되는 날까지. 출원일을 모르면 출원번호의 연도로 가장 늦은 날(그해 12. 31. 출원)을 잡는다.
        존속기간 연장·소멸은 알 수 없으니 '확인할 점'으로만 쓴다."""
        d = re.sub(r"\D", "", self.application_number or "")
        years = 10 if d[:2] == "20" else 20
        if self.application_date:
            return add_years(self.application_date, years), True
        if len(d) == 13 and 1947 <= int(d[2:6]) <= 2200:
            return _dt.date(int(d[2:6]) + years, 12, 31), False
        return None, False


CONSENT = ("동의함", "동의하지 않음")     # 수의계약신청서의 행정정보 공동이용 사전동의


def parse_consent(text: str) -> str | None:
    """엑셀 칸 글 → CONSENT 의 하나. 빈 칸이면 "", 알 수 없으면 None."""
    t = re.sub(r"\s", "", text or "")
    if not t:
        return ""
    if t in ("동의함", "동의", "예", "Y", "y", "O", "o", "○"):
        return CONSENT[0]
    if t in ("동의하지않음", "동의안함", "미동의", "비동의", "아니오", "아니요", "N", "n", "X", "x", "×"):
        return CONSENT[1]
    return None


@dataclass
class ContractInput:
    company: str = ""                # 실시권자 상호
    ceo: str = ""                    # 대표자
    ceo_title: str = "대표이사"      # 서명란 직함 (개인사업자는 '대표')
    bizno: str = ""                  # 000-00-00000
    address: str = ""
    patents: list[PatentRow] = field(default_factory=list)
    start: _dt.date | None = None    # 실시 시작일
    years: int = 1                   # 실시기간 (년)
    products: list[Product] = field(default_factory=list)
    contract_date: _dt.date | None = None
    special: str = ""                # 특약사항 (비우면 양식의 '없음' 그대로, 여러 줄이면 줄마다 한 문단)
    phone: str = ""                  # 연락처 (수의계약신청서)
    corp_no: str = ""                # 법인등록번호 (검역본부 서식의 서명란, 법인만)
    apply_date: _dt.date | None = None   # 수의계약신청서의 신청일 (비우면 빈칸)
    basis: str = ""                  # 수의계약의 근거 (비우면 서식에 적힌 기본 근거)
    min_royalty: int = 0             # 최소실시료 (전용실시권 서식)
    consent: str = ""                # 행정정보 공동이용 동의: "" 표시 안 함 / CONSENT 의 하나

    @property
    def end(self) -> _dt.date | None:
        if self.start is None or self.start.year + self.years > 9999:
            return None
        try:
            nxt = self.start.replace(year=self.start.year + self.years)
        except ValueError:                                  # 2. 29.
            nxt = self.start.replace(year=self.start.year + self.years, day=28)
        return nxt - _dt.timedelta(days=1)

    @property
    def total_royalty(self) -> int:
        return sum(p.royalty for p in self.products)

    def term_notes(self) -> list[str]:
        """실시기간이 특허 존속기간을 넘으면 알려 줄 글 (계약서는 만들 수 있다 — 확인할 점)."""
        out = []
        end = self.end
        if end is None:
            return out
        for p in self.patents:
            exp, exact = p.expiry()
            if exp is None or end <= exp:
                continue
            no = p.application_number or p.register_number
            kind = "실용신안권" if re.sub(r"\D", "", p.application_number or "")[:2] == "20" else "특허권"
            years = 10 if kind == "실용신안권" else 20
            if exact:
                why = f"{date_text(exp)} (출원일 {date_text(p.application_date)} + {years}년)"
            else:
                why = f"늦어도 {exp.year}년 (출원 연도 {exp.year - years}년 + {years}년)"
            out.append(f"{no}: 실시기간이 {date_text(end)}까지인데 {kind} 존속기간은 {why}에 끝나요. 실시기간을 확인하세요.")
        return out

    def status_notes(self) -> list[str]:
        """조회한 등록상태가 소멸·거절·취하·포기·무효이면 알려 줄 글 (권리가 살아 있지 않을 수 있다)."""
        out = []
        for p in self.patents:
            if (p.status or "").strip() in DEAD_STATUS:
                out.append(f"{p.application_number or p.register_number}: KIPRIS 등록상태가 '{p.status.strip()}'이에요 — "
                           f"{DEAD_STATUS[p.status.strip()]} 계약할 수 있는 특허인지 확인하세요.")
        return out

    def check_notes(self) -> list[str]:
        """만들기 전에 확인할 점 — 사업자등록번호·특허번호 오타, 권리 상태, 날짜, 존속기간, 겹친 제품."""
        return (self.bizno_notes() + ([] if self.address.strip() else [NO_ADDRESS]) + self.number_notes() + self.twice_notes() + self.status_notes() + self.date_notes() + self.term_notes()
                + self.product_notes())

    def number_notes(self) -> list[str]:
        """출원번호·등록번호의 자릿수나 앞자리(특허 10·실용신안 20)가 맞지 않으면 알려 줄 글."""
        out = []
        for p in self.patents:
            for name, text, sizes, eg in (("출원번호", p.application_number, (13,), "10-2020-0123456"),
                                          ("등록번호", p.register_number, (9, 13), "10-2345678")):
                d = re.sub(r"[^0-9]", "", text or "")
                if (text or "").strip() and (len(d) not in sizes or d[:2] not in ("10", "20")):
                    out.append(f"{name} '{text}': 번호 꼴이 맞지 않아요 — 빠지거나 잘못 친 숫자가 있는지 확인하세요 (예: {eg}).")
        return out

    def twice_notes(self) -> list[str]:
        """같은 특허를 두 줄에 적었으면 알려 줄 글 (제1조에 두 번 들어간다)."""
        out, seen = [], set()
        for p in self.patents:
            keys = {k for k in (("a", re.sub(r"[^0-9]", "", p.application_number or "")),
                                ("r", re.sub(r"[^0-9]", "", p.register_number or "")[:9])) if k[1]}
            if keys & seen:
                out.append(f"{p.application_number or p.register_number}: 같은 특허가 두 번 들어 있어요. 한 줄을 지우세요.")
            seen |= keys
        return out

    def date_notes(self) -> list[str]:
        if not (self.contract_date and self.start and self.contract_date > self.start):
            return []
        return [f"계약일({date_text(self.contract_date)})이 실시 시작일({date_text(self.start)})보다 늦어요. 날짜를 확인하세요."]

    def product_notes(self) -> list[str]:
        """이름·수량·단가·비율이 모두 같은 제품이 되풀이되면 알려 줄 글 (실시료가 그만큼 여러 번 더해진다)."""
        seen: dict[tuple, list[int]] = {}
        for i, p in enumerate(self.products, 1):
            if p.name:
                seen.setdefault((p.name, p.quantity, p.unit, p.price, p.share, p.base_rate, p.gov_share), []).append(i)
        return [f"제품 {'·'.join(map(str, nos))}번({key[0]})의 내용이 똑같아요 — 실시료가 {len(nos)}번 더해져요. 겹쳐 적었는지 확인하세요."
                for key, nos in seen.items() if len(nos) > 1]

    def bizno_notes(self) -> list[str]:
        """사업자등록번호 10자리의 검증번호가 맞지 않으면 알려 줄 글 (자릿수가 모자라면 problems 가 맡는다)."""
        if len(re.sub(r"[^0-9]", "", self.bizno)) != 10 or bizno_ok(self.bizno):
            return []
        return [f"사업자등록번호 {self.bizno}: 검증번호가 맞지 않아요 — 잘못 친 숫자가 있는지 확인하세요."]

    def problems(self, fields: set[str] | None = None) -> list[str]:
        """채우기 전에 사람이 고쳐야 할 입력. fields: 고른 서식의 자리표시 이름들(template_fields) —
        수량·단가·비율을 쓰지 않는 서식(무상·전용실시권)이면 그 값은 없어도 된다."""
        amounts, rates = uses_amounts(fields), fields is None or bool(fields & _RATE_FIELDS)
        out = []
        if not self.company.strip():
            out.append("실시권자 상호를 입력하세요.")
        if not self.ceo.strip():
            out.append("대표자를 입력하세요.")
        if len(re.sub(r"\D", "", self.bizno)) != 10:
            out.append("사업자등록번호는 숫자 10자리입니다.")
        if not self.patents or not all(p.application_number and p.title for p in self.patents):
            out.append("특허마다 출원번호와 발명의 명칭이 필요합니다.")
        if self.start is None or self.years < 1:
            out.append("실시 시작일과 기간(1년 이상)을 입력하세요.")
        elif self.years > MAX_YEARS:
            out.append(f"실시기간이 {self.years:,}년이에요 — 잘못 적었는지 확인하세요 ({MAX_YEARS}년까지).")
        if not self.products:
            out.append("제품을 하나 이상 입력하세요.")
        for i, p in enumerate(self.products, 1):
            if amounts and (not p.name or p.quantity <= 0 or p.price <= 0):
                out.append(f"제품 {i}: 제품명·수량·단가를 모두 입력하세요.")
            elif not p.name:
                out.append(f"제품 {i}: 제품명을 입력하세요.")
            for name in p.invalid_rates() if rates else ():
                out.append(f"제품 {i}: {name}은(는) 0% 초과 100% 이하의 숫자로 입력하세요.")
        return out


def split_problems(data: ContractInput) -> list[str]:
    """특허마다 따로 만들기 전에 고쳐야 할 입력 — 제품이 가리키는 특허가 없거나, 같은 특허가 두 줄인 것."""
    n = len(data.patents)
    return [f"제품 {i}({p.name or '이름 없음'}): '특허' 칸에는 몇 번째 특허의 제품인지 1~{n} 중 하나로 적으세요. "
            "비우면 모든 계약서에 들어가요." for i, p in enumerate(data.products, 1) if not 0 <= p.patent_no <= n] + data.twice_notes()


def split_by_patent(data: ContractInput) -> list[ContractInput]:
    """특허가 여럿인 계약 → 특허마다 계약 하나씩. 제품은 그 특허의 것과 특허를 정하지 않은 것(patent_no 0)이 들어간다."""
    if len(data.patents) < 2:
        return [data]
    return [replace(data, patents=[replace(p)],
                    products=[replace(x, patent_no=0) for x in data.products if x.patent_no in (0, i)])
            for i, p in enumerate(data.patents, 1)]


_AMOUNT_FIELDS = {"수량", "단가", "예정실시료", "예정실시료숫자", "예정실시료한글",
                  "총예정실시료", "총예정실시료숫자", "총예정실시료한글"}
_RATE_FIELDS = _AMOUNT_FIELDS | {"점유율", "기본율", "국가지분율", "실시료율"}


def uses_amounts(fields: set[str] | None) -> bool:
    """서식이 수량·단가로 셈한 예정 실시료를 쓰는지 (자리표시 없는 서식은 쓰는 것으로 본다)."""
    return fields is None or bool(fields & _AMOUNT_FIELDS) or not fields & {"제품명", "제품명목록"}


_FIELDS_CACHE: dict[tuple, set[str] | None] = {}


def template_fields(path: str | Path) -> set[str] | None:
    """서식에 적힌 자리표시 이름들. 자리표시가 없거나 읽지 못하면 None."""
    try:
        st = Path(path).stat()
        key = (str(path), st.st_mtime, st.st_size)
        if key not in _FIELDS_CACHE:
            pkg = HwpxPackage.open(path)
            _FIELDS_CACHE[key] = {n for sp in pkg.section_paths() for n in fields_in(parse_xml(pkg.files[sp]))} or None
        return _FIELDS_CACHE[key]
    except Exception:  # noqa: BLE001 — 못 읽는 서식은 만들 때 까닭을 알린다
        return None


def document_title(template: str) -> str:
    """저장할 파일 이름에 쓸 문서 이름 (서식 이름으로 가린다)."""
    return "전용실시권_설정계약서" if "전용실시권" in template else "통상실시권_실시계약서"


def won(n: int) -> str:
    """금 1,234,000원(금일백이십삼만사천원)"""
    return f"금 {n:,}원(금{hangul_amount(n)}원)"


def date_text(d: _dt.date) -> str:
    return f"{d.year}. {d.month}. {d.day}."


def pct(v: float) -> str:
    return f"{v:g}%"


# ---------------------------------------------------------------- 문단 안 글 바꾸기 (글자 모양 유지)
def _segments(p):
    """문단의 글자 요소들과 각 요소가 맡은 글 범위."""
    segs, pos = [], 0
    for t in run_texts(p):
        s = t_text(t)
        segs.append([t, pos, s])
        pos += len(s)
    return segs


def para_sub(p, pattern: str | re.Pattern, repl) -> int:
    """문단 글에 정규식 바꾸기. 바뀐 글은 그 자리가 시작된 글자 요소에 넣어 그 글자 모양을 따른다. 바꾼 횟수."""
    rx = re.compile(pattern) if isinstance(pattern, str) else pattern
    matches = list(rx.finditer(para_text(p)))
    for m in reversed(matches):
        new = m.expand(repl) if isinstance(repl, str) else repl(m)
        segs = _segments(p)
        if not segs:
            continue
        start, end = m.start(), m.end()
        host = next((k for k, (_, s0, s_) in enumerate(segs) if start < s0 + len(s_)), len(segs) - 1)
        for k, (t, s0, s_) in enumerate(segs):
            a, b = max(start, s0), min(end, s0 + len(s_))
            if k == host:
                set_t(t, s_[:a - s0] + new + s_[max(b, a) - s0:])
            elif a < b:
                set_t(t, s_[:a - s0] + s_[b - s0:])
    if matches:
        for e in list(p.iter(f"{{{HP}}}linesegarray")):      # 바뀐 문단의 옛 줄 배치 정보는 지운다
            e.getparent().remove(e)
    return len(matches)


def _set_after_label(p, label: str, value: str) -> bool:
    """'라벨 : 옛값' → '라벨 : 새값' (라벨 앞부분과 그 글자 모양은 그대로)."""
    return para_sub(p, rf"({label}\s*[:：]\s*)(.*)$", lambda m: m.group(1) + value) > 0


# ---------------------------------------------------------------- 양식 채우기
_PREAMBLE = re.compile(r"(한다\s*\)\s*과\s*)(.+?)(\(\s*대표이사\(자\)\s*[:：]\s*|\(\s*대표\S*\s*[:：]\s*)(.+?)([.,，]\s*이하)")
_SHARE = re.compile(r"(점유율\s*[:：]?\s*)[\d.]*\s*%?(\s*[,，]\s*기본율\s*[:：]?\s*)[\d.]*\s*%?"
                    r"(\s*[,，]\s*국가지분율\s*[:：]?\s*)[\d.]*\s*%?")


def _top_paras(root):
    return [p for p in root if local(p) == "p"]


def _find(paras, pattern: str, start: int = 0, end: int | None = None):
    rx = re.compile(pattern)
    for i in range(start, len(paras) if end is None else min(end, len(paras))):
        if rx.search(para_text(paras[i])):
            return i
    return None


def cell_text_simple(tc) -> str:
    return " ".join(para_text(p) for p in cell_paragraphs(tc))


def _fill_product_para(p, prod: Product, n: int) -> None:
    """제품 한 줄(표 칸 안 문단이든 본문 문단이든)에 제품 값을 넣는다."""
    para_sub(p, r"〈\s*제품\s*\d*\s*〉", f"〈제품 {n}〉")
    _set_after_label(p, r"\d\)\s*예정\s*실시료", won(prod.royalty).replace("금 ", "금", 1))
    _set_after_label(p, r"총판매예정수량", f"{prod.quantity:,}{prod.unit}")
    _set_after_label(p, r"제품판매단가", f"{prod.price:,}원/{prod.unit}")
    para_sub(p, _SHARE, lambda m: f"{m.group(1)}{pct(prod.share)}{m.group(2)}{pct(prod.base_rate)}"
                                  f"{m.group(3)}{pct(prod.gov_share)}")
    _set_after_label(p, r"실시제품명", prod.name)


def _fill_products_table(tbl, products: list[Product], grouped: bool) -> bool:
    """제품 표 채우기. grouped: 〈제품 n〉 묶음 양식이면 묶음을 제품 수만큼 만든다."""
    trs = [tr for tr in tbl if local(tr) == "tr"]
    if not trs:
        return False

    def row_text(tr):
        return " ".join(cell_text_simple(tc) for tc in tr if local(tc) == "tc")

    def fill_row(tr, prod, n):
        for tc in (c for c in tr if local(c) == "tc"):
            for q in cell_paragraphs(tc):
                _fill_product_para(q, prod, n)

    if grouped:
        starts = [i for i, tr in enumerate(trs) if re.search(r"〈\s*제품", row_text(tr))]
        if not starts:
            return False
        size = (starts[1] - starts[0]) if len(starts) > 1 else len(trs) - starts[0]
        proto = [copy.deepcopy(tr) for tr in trs[starts[0]:starts[0] + size]]
        anchor = trs[starts[0]].getprevious()
        for tr in trs[starts[0]:]:
            tbl.remove(tr)
        new_rows = []
        for n, prod in enumerate(products, 1):
            for tr in proto:
                tr = copy.deepcopy(tr)
                fill_row(tr, prod, n)
                new_rows.append(tr)
        for tr in reversed(new_rows):
            if anchor is not None:
                anchor.addnext(tr)
            else:
                first_tr = next((i for i, c in enumerate(tbl) if local(c) == "tr"), len(tbl))
                tbl.insert(first_tr, tr)
        rows = [tr for tr in tbl if local(tr) == "tr"]
        for ri, tr in enumerate(rows):                         # 칸 주소·표 크기 다시 매기기
            for tc in (c for c in tr if local(c) == "tc"):
                addr = next((e for e in tc if local(e) == "cellAddr"), None)
                if addr is not None:
                    addr.set("rowAddr", str(ri))
        tbl.set("rowCnt", str(len(rows)))
        sz = tbl.find(f"{{{HP}}}sz")
        if sz is not None:
            h = 0
            for tr in rows:
                tc = next(c for c in tr if local(c) == "tc")
                csz = next((e for e in tc if local(e) == "cellSz"), None)
                h += int(csz.get("height", "0")) if csz is not None else 0
            sz.set("height", str(h))
    else:
        for tr in trs:
            fill_row(tr, products[0], 1)
    for e in list(tbl.iter(f"{{{HP}}}linesegarray")):
        e.getparent().remove(e)
    return True


def _fill_products_paras(root, paras, products: list[Product]) -> bool:
    """본문 문단으로 쓴 제품 정보 (○ 총판매예정수량 … 4. 실시제품명). 제품이 여럿이면 묶음을 되풀이하고
    묶음마다 '〈제품 n〉 예정 실시료' 줄을 단다."""
    a = _find(paras, r"총판매예정수량\s*[:：]")
    b = _find(paras, r"실시제품명\s*[:：]", a or 0)
    if a is None or b is None:
        return False
    block = paras[a:b + 1]
    proto = [copy.deepcopy(e) for e in block]
    for e in block:
        _fill_product_para(e, products[0], 1)
    if len(products) > 1:
        head = copy.deepcopy(proto[0])                       # '〈제품 n〉 예정 실시료' 줄 = 첫 줄 모양
        _set_line(head, f"〈제품 1〉 예정 실시료 : {won(products[0].royalty)}")
        block[0].addprevious(head)
        last = block[-1]
        for n, prod in enumerate(products[1:], 2):
            h = copy.deepcopy(head)
            _set_line(h, f"〈제품 {n}〉 예정 실시료 : {won(prod.royalty)}")
            last.addnext(h)
            last = h
            for e in proto:
                c = copy.deepcopy(e)
                _fill_product_para(c, prod, n)
                last.addnext(c)
                last = c
    return True


def _set_line(p, text: str) -> None:
    """문단 글을 통째로 바꾼다 (앞 빈칸 들여쓰기는 살린다)."""
    para_sub(p, r"^(\s*)(\S.*)$", lambda m: m.group(1) + text)


# ---------------------------------------------------------------- 서식 통일
UNIFIED = {"font": "함초롬바탕", "body": 10.0, "title": 17.0, "title_bold": True,
           "margin_mm": {"left": 19.4, "right": 21.3, "top": 20.0, "bottom": 15.0, "header": 8.2, "footer": 12.1}}
_LANGS = ("hangul", "latin", "hanja", "japanese", "other", "symbol", "user")
_LANG_TAG = {"hangul": "HANGUL", "latin": "LATIN", "hanja": "HANJA", "japanese": "JAPANESE", "other": "OTHER",
             "symbol": "SYMBOL", "user": "USER"}


def unify_style(files: dict, root) -> None:
    """여러 계약서 양식의 겉모양을 맞춘다: 글꼴(함초롬바탕), 본문·제목 크기(10pt·17pt 굵게), 쪽 여백.
    본문 크기가 다른 양식은 글자 크기를 같은 비율로 맞추고(13pt 본문 → 10pt), 자간·줄 간격·문구는 그대로 둔다."""
    from collections import Counter
    from .hwpxio import HH
    hdr = parse_xml(files["Contents/header.xml"])
    font_id = {}
    for ff in hdr.iter(f"{{{HH}}}fontface"):
        lang = ff.get("lang", "")
        fonts = [f for f in ff if local(f) == "font"]
        hit = next((f for f in fonts if f.get("face") == UNIFIED["font"]), None)
        if hit is None and fonts:
            hit = copy.deepcopy(fonts[0])
            hit.set("id", str(max(int(f.get("id", "0")) for f in fonts) + 1))
            hit.set("face", UNIFIED["font"])
            hit.set("type", "TTF")
            for sub in list(hit):
                hit.remove(sub)
            ff.append(hit)
            ff.set("fontCnt", str(len(fonts) + 1))
        if hit is not None:
            font_id[lang] = hit.get("id")
    chars = {c.get("id"): c for c in hdr.iter(f"{{{HH}}}charPr")}
    # 본문 크기 = 글자 수가 가장 많은 크기, 제목 = 첫 문단의 글자 모양들
    weight = Counter()
    for p in root.iter(f"{{{HP}}}p"):
        for run in p:
            if local(run) == "run" and run.get("charPrIDRef") in chars:
                n = sum(len(t_text(t)) for t in run if local(t) == "t")
                weight[int(chars[run.get("charPrIDRef")].get("height", "1000"))] += n
    body_h = weight.most_common(1)[0][0] if weight else 1000
    first = next((p for p in root if local(p) == "p" and para_text(p).strip()), None)
    title_ids = {r.get("charPrIDRef") for r in first if local(r) == "run"} if first is not None else set()
    scale = UNIFIED["body"] * 100 / body_h
    for cid, c in chars.items():
        fr = c.find(f"{{{HH}}}fontRef")
        if fr is not None:
            for lang in _LANGS:
                fid = font_id.get(_LANG_TAG[lang])
                if fid is not None:
                    fr.set(lang, fid)
        if cid in title_ids:
            c.set("height", str(int(UNIFIED["title"] * 100)))
            if UNIFIED["title_bold"] and c.find(f"{{{HH}}}bold") is None:
                bold = c.makeelement(f"{{{HH}}}bold", {})
                anchor = next((x for x in c if local(x) in ("underline", "strikeout", "outline", "shadow")), None)
                anchor.addprevious(bold) if anchor is not None else c.append(bold)
        elif abs(scale - 1) > 0.01:
            c.set("height", str(max(600, int(round(int(c.get("height", "1000")) * scale / 50) * 50))))
    files["Contents/header.xml"] = to_bytes(hdr)
    pg = next(root.iter(f"{{{HP}}}pagePr"), None)
    mg = pg.find(f"{{{HP}}}margin") if pg is not None else None
    if mg is not None:
        for k, mm in UNIFIED["margin_mm"].items():
            mg.set(k, str(round(mm * 283.465)))


SIGN_LINE = 250            # 마지막 쪽 서명란 줄 간격(%) — 인장을 찍을 자리가 넉넉하게 (양식은 160~170%)
SIGN_GAP = 1400            # 서명 구역(농진원·실시권자) 위 여백 (HWPUNIT, 약 5mm)


def signature_paras(root) -> list:
    """마지막 쪽 서명란 문단들: 끝의 '(인)' 줄부터 거슬러 올라가 첫 '농 진 원 :' / '실시권자 :' 줄까지."""
    paras = [p for p in root if local(p) == "p"]
    end = next((k for k in range(len(paras) - 1, -1, -1) if re.search(r"\(\s*인\s*\)\s*$", para_text(paras[k]))), None)
    if end is None:
        return []
    start = None
    for k in range(end, max(-1, end - 10), -1):
        if re.match(r"\s*(농\s*진\s*원|실시권자|실\s*시\s*권\s*자)\s*[:：]", para_text(paras[k])):
            start = k
    return paras[start:end + 1] if start is not None else []


def widen_signature(files: dict, root) -> int:
    """서명란 줄 간격을 넓혀 인장 찍을 자리를 만든다. 서명란 문단의 문단 모양만 복제해 바꾸므로 본문은 그대로.
    → 바꾼 문단 수."""
    from .hwpxio import HH
    paras = signature_paras(root)
    if not paras or "Contents/header.xml" not in files:
        return 0
    hdr = parse_xml(files["Contents/header.xml"])
    props = {pp.get("id"): pp for pp in hdr.iter(f"{{{HH}}}paraPr")}
    if not props:
        return 0
    parent = next(iter(props.values())).getparent()
    next_id = max(int(i) for i in props if str(i).isdigit()) + 1
    made: dict[tuple[str, bool], str] = {}
    heads = {id(p) for p in paras if re.match(r"\s*(농\s*진\s*원|실시권자|실\s*시\s*권\s*자)\s*[:：]", para_text(p))}
    for p in paras:
        old = p.get("paraPrIDRef")
        if old not in props:
            continue
        key = (old, id(p) in heads)
        if key not in made:
            pp = copy.deepcopy(props[old])
            pp.set("id", str(next_id))
            for ls in pp.iter(f"{{{HH}}}lineSpacing"):
                if ls.get("type", "PERCENT") == "PERCENT" and int(ls.get("value", "0") or 0) < SIGN_LINE:
                    ls.set("value", str(SIGN_LINE))
            if key[1]:                              # 농진원·실시권자 첫 줄 위는 조금 더 띄운다
                for e in pp.iter():
                    if local(e) == "prev" and int(e.get("value", "0") or 0) < SIGN_GAP:
                        e.set("value", str(SIGN_GAP))
            parent.append(pp)
            made[key] = str(next_id)
            next_id += 1
        p.set("paraPrIDRef", made[key])
    if made:
        parent.set("itemCnt", str(len([x for x in parent if local(x) == "paraPr"])))
        files["Contents/header.xml"] = to_bytes(hdr)
    return len(paras)


_NONE = r"(?:[(（]\s*)?없\s*음(?:\s*[)）])?\.?"           # '없음' / '(없음)' — 앞 빈칸은 남긴다


def fill_special(paras, lines: list[str]) -> bool:
    """'제n조(특약사항) 없음' 의 '없음' 자리에 첫 줄을, 나머지 줄은 그 아래 같은 모양의 문단으로 넣는다."""
    i = _find(paras, r"[(（]\s*특\s*약\s*사\s*항\s*[)）]")
    if i is None:
        return False
    head = paras[i]
    if not re.search(_NONE + r"\s*$", para_text(head)):
        return False
    proto = copy.deepcopy(head)
    para_sub(head, _NONE + r"(\s*)$", lambda m: lines[0])
    anchor = head
    for ln in lines[1:]:
        q = copy.deepcopy(proto)
        para_sub(q, r"^.*?(?=" + _NONE + r"\s*$)", lambda m: "")      # 조항 머리는 빼고
        para_sub(q, _NONE + r"\s*$", lambda m, ln=ln: ln)               # '없음' 자리의 글자 모양으로
        anchor.addnext(q)
        anchor = q
    return True


def fill_contract(template: str | Path | bytes, data: ContractInput, unify: bool = True) -> tuple[bytes, list[str]]:
    """양식을 채운 HWPX 와, 찾지 못해 채우지 못한 자리 목록. unify: 여러 양식의 글꼴·크기·여백을 맞춘다."""
    pkg = HwpxPackage.open(template)
    sec_path = pkg.section_paths()[0]
    root = parse_xml(pkg.files[sec_path])
    if any(fields_in(parse_xml(pkg.files[sp])) for sp in pkg.section_paths()):
        return _fill_by_placeholders(pkg, data, unify)       # 사용자 서식: {{자리표시}} 로 채운다
    paras = _top_paras(root)
    missing = []

    # 서문
    i = _find(paras, r"이하\s*[“\"‘']?실시권자")
    if i is None or not para_sub(paras[i], _PREAMBLE, lambda m: f"{m.group(1)}{data.company}{m.group(3)}{data.ceo}{m.group(5)}"):
        missing.append("서문의 실시권자 상호·대표자")

    # 제1조: 특허 (특허가 여럿이면 번호·명칭 줄을 되풀이)
    art2 = _find(paras, r"^\s*제\s*2\s*조")
    pi = _find(paras, r"특허번호\s*\(\s*출원번호\s*\)\s*[:：]", 0, art2)
    app_only = pi is None
    if app_only:                                         # 출원 중 직무발명 양식: '○ 출원번호 : 특허 출원 제…호'
        pi = _find(paras, r"출원번호\s*[:：]", 0, art2)
    ti = _find(paras, r"발명의\s*명칭\s*[:：]", pi or 0, art2)
    if pi is None or ti is None:
        missing.append("제1조 특허번호·발명의 명칭")
    else:
        proto = [copy.deepcopy(paras[k]) for k in range(pi, ti + 1)]
        last = paras[ti]
        for k, pat in enumerate(data.patents):
            if k == 0:
                block = paras[pi:ti + 1]
            else:
                block = [copy.deepcopy(e) for e in proto]
                for e in block:
                    last.addnext(e)
                    last = e
            if app_only:
                if not para_sub(block[0], r"제\s*[\d\-]+\s*호", f"제{pat.application_number}호"):
                    _set_after_label(block[0], r"출원번호", f"특허 출원 제{pat.application_number}호")
                if pat.register_number:
                    missing.append(f"{pat.application_number}은(는) 등록된 특허입니다 — 출원 중 직무발명 양식이 맞는지 확인하세요")
            else:
                _set_after_label(block[0], r"특허번호\s*\(\s*출원번호\s*\)", pat.number_text())
            _set_after_label(block[-1], r"발명의\s*명칭", pat.title)
        paras = _top_paras(root)

    # 제2조: 실시기간·(총)예정실시료
    i = _find(paras, r"실시기간\s*[:：]")
    if i is None or data.start is None:
        missing.append("제2조 실시기간")
    else:
        _set_after_label(paras[i], "실시기간", f"{date_text(data.start)} ∼ {date_text(data.end)} ({data.years}년간)")
    i = _find(paras, r"^\s*\d+\.\s*(?:총\s*)?예정\s*실시료\s*[:：]")
    if i is None:
        missing.append("제2조 (총)예정실시료")
    else:
        _set_after_label(paras[i], r"(?:총\s*)?예정\s*실시료", won(data.total_royalty))

    # 제품: 표 양식이면 표, 아니면 본문 문단
    tbl_paras = [k for k, p in enumerate(paras) if tables_in(p) and re.search(
        r"실시제품명|총판매예정수량", " ".join(cell_text_simple(tc) for t in tables_in(p) for tc in iter_cells(t)))]
    if not data.products:
        missing.append("제2조 제품")
    elif tbl_paras:
        first = tables_in(paras[tbl_paras[0]])[0]
        grouped = bool(re.search(r"〈\s*제품", " ".join(cell_text_simple(tc) for tc in iter_cells(first))))
        if len(data.products) > 1 and not grouped:
            missing.append("제품이 여럿인데 이 양식의 제품 표에는 〈제품 n〉 묶음이 없습니다 (제품 여러 개 양식을 고르세요)")
        _fill_products_table(first, data.products if grouped else data.products[:1], grouped)
        for k in tbl_paras[1:]:                          # 〈제품 3〉처럼 다음 쪽으로 나뉜 표는 하나로 합쳤으니 지운다
            p = paras[k]
            prev = p.getprevious()
            root.remove(p)
            if prev is not None and local(prev) == "p" and not para_text(prev).strip() and not tables_in(prev):
                root.remove(prev)
        paras = _top_paras(root)
    elif not _fill_products_paras(root, paras, data.products):
        missing.append("제2조 제품 정보(총판매예정수량·실시제품명)")
    paras = _top_paras(root)

    # 마지막: 실시권자 서명란 (한 줄 양식 / 주소·사업자번호·상호 세 줄 양식)
    i = None
    for k in range(len(paras) - 1, -1, -1):
        if re.match(r"\s*실시권자\s*[:：]", para_text(paras[k])):
            i = k
            break
    if i is None:
        missing.append("마지막 쪽 실시권자 정보")
    elif "사업자등록번호" in para_text(paras[i]):
        para_sub(paras[i], r"(실시권자\s*[:：]\s*).*$",
                 lambda m: f"{m.group(1)}{data.company} [사업자등록번호 : {data.bizno}] {data.address} "
                           f"{data.ceo_title}  {data.ceo} (인)")
    else:
        _set_after_label(paras[i], "실시권자", data.address)
        j = _find(paras, r"사업자등록번호\s*[:：]", i + 1, i + 4)
        if j is not None:
            para_sub(paras[j], r"(사업자등록번호\s*[:：]\s*)[^\]］]*", lambda m: m.group(1) + data.bizno)
        k = _find(paras, r"\(\s*인\s*\)", i + 1, i + 5)
        if k is None or not para_sub(paras[k], r"^(\s*)(\S.*?)\s+(대표이사|대표자|대표)\s+(.*?)\s*\(\s*인\s*\)",
                                     lambda m: f"{m.group(1)}{data.company}  {data.ceo_title}  {data.ceo} (인)"):
            missing.append("서명란의 상호·대표자 줄")

    # 계약일 ('2026년    월    일' / '년    월    일')
    if data.contract_date:
        i = _find(paras, r"^\s*(\d{4}\s*)?년\s+월\s+일\s*$")
        if i is not None:
            d = data.contract_date
            para_sub(paras[i], r"(\d{4}\s*)?년\s+월\s+일", f"{d.year}년 {d.month}월 {d.day}일")

    # 특약사항 ('제20조(특약사항) 없음' / '(없음)')
    lines = [ln.strip() for ln in (data.special or "").splitlines() if ln.strip()]
    if lines and not fill_special(paras, lines):
        missing.append("특약사항 조항('(특약사항) 없음')")

    return _finish(pkg, {sec_path: root}, unify), missing


def _finish(pkg, roots: dict, unify: bool, keep_look: bool = False) -> bytes:
    """채운 구역들을 패키지에 넣는다 (줄 배치 정보 지우기·서식 통일·미리보기 글)."""
    files = dict(pkg.files)
    for sp, root in roots.items():
        for e in list(root.iter(f"{{{HP}}}linesegarray")):   # 옛 줄 배치 정보는 모두 지운다 (한글이 열 때 다시 계산)
            e.getparent().remove(e)
    first = roots[pkg.section_paths()[0]]
    if not keep_look:                                        # 모양을 그대로 둘 서식(개정 표준 양식)은 건드리지 않는다
        if unify:
            unify_style(files, first)
        widen_signature(files, roots[pkg.section_paths()[-1]])
    for sp, root in roots.items():
        files[sp] = to_bytes(root)
    text = "\r\n".join(para_text(p).strip() for p in first.iter(f"{{{HP}}}p") if para_text(p).strip())
    if "Preview/PrvText.txt" in files:
        files["Preview/PrvText.txt"] = text[:1024].encode("utf-8")
    return HwpxPackage(files).to_bytes()


def _fill_by_placeholders(pkg, data: ContractInput, unify: bool) -> tuple[bytes, list[str]]:
    roots = {sp: parse_xml(pkg.files[sp]) for sp in pkg.section_paths()}
    missing = []
    keep = any(KEEP_LOOK in fields_in(root) for root in roots.values())
    cells = [c for root in roots.values() for c in value_cells(root, PH)] if keep else []
    for root in roots.values():
        missing += [m for m in fill_placeholders(root, data) if m not in missing]
    if not fit_cells(pkg.files, cells):
        missing.append("수의계약신청서의 칸보다 긴 값이 있어요 — 한글에서 신청서가 한 쪽에 들어가는지 확인하세요")
    return _finish(pkg, roots, unify, keep), missing


def template_report(template, data: ContractInput) -> tuple[str, list[str]]:
    """서식을 시험 삼아 채워 보고 (방식, 채우지 못한 자리) — '자리표시' 또는 '문구'."""
    pkg = HwpxPackage.open(template)
    mode = "자리표시" if any(fields_in(parse_xml(pkg.files[sp])) for sp in pkg.section_paths()) else "문구"
    return mode, fill_contract(template, data, unify=False)[1]


def summary_text(data: ContractInput, template_name: str = "", fields: set[str] | None = None) -> str:
    """만들기 전에 보여 줄 '계약서에 들어갈 값' (사람이 읽는 글)."""
    lines = []
    if template_name:
        lines += [f"[서식] {template_name}", ""]
    lines += ["[실시권자]", f"  상호: {data.company}", f"  대표자: {data.ceo_title} {data.ceo}".rstrip(),
              f"  사업자등록번호: {data.bizno}", f"  주소: {data.address}",
              *([f"  연락처: {data.phone}"] if data.phone else []),
              *([f"  법인등록번호: {data.corp_no}"] if data.corp_no else []), "", f"[계약 특허] {len(data.patents)}건"]
    for p in data.patents:
        exp, exact = p.expiry()
        tail = f"  (존속기간 만료 예정 {date_text(exp)})" if exp and exact else ""
        lines += [f"  {p.number_text()}", f"    {p.title}{tail}"]
    lines += ["", "[실시기간]"]
    if data.start and data.end:
        lines.append(f"  {date_text(data.start)} ~ {date_text(data.end)} ({data.years}년간)")
    if uses_amounts(fields):
        lines += ["", f"[실시료] 총예정실시료 {won(data.total_royalty)}"]
    elif "실시료율" in fields:
        lines += ["", "[최소실시료] " + (won(data.min_royalty) if data.min_royalty else "넣지 않음 (서식의 빈칸 그대로)")]
    else:
        lines += ["", "[실시료] 무상 (이 서식에는 실시료가 들어가지 않아요)"]
    for i, p in enumerate(data.products, 1):
        if not uses_amounts(fields):
            lines.append(f"  〈제품 {i}〉 {p.name}" + (
                f": 점유율 {pct(p.share)} × 기본율 {pct(p.base_rate)} × 국가지분율 {pct(p.gov_share)}" if "실시료율" in fields else ""))
            continue
        lines.append(f"  〈제품 {i}〉 {p.name}: {p.quantity:,}{p.unit} × {p.price:,}원 × 점유율 {pct(p.share)} × "
                     f"기본율 {pct(p.base_rate)} × 국가지분율 {pct(p.gov_share)} = {p.royalty:,}원")
    lines += ["", "[계약일] " + (f"{data.contract_date.year}년 {data.contract_date.month}월 {data.contract_date.day}일"
                                if data.contract_date else "넣지 않음 (서식의 빈칸 그대로)"),
              "[특약사항] " + (data.special.strip() or "없음 (서식 그대로)")]
    if fields and "신청특허번호" in fields:
        lines += ["", "[수의계약신청서] 위 값으로 함께 채워요",
                  "  신청일: " + (f"{data.apply_date.year}년 {data.apply_date.month}월 {data.apply_date.day}일"
                              if data.apply_date else "넣지 않음 (서식의 빈칸 그대로)"),
                  f"  수의계약의 근거: {data.basis or '서식에 적힌 기본 근거 그대로'}",
                  f"  행정정보 공동이용: {data.consent or '표시하지 않음 (신청인이 직접 표시)'}"]
    return "\n".join(lines)
