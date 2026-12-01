"""엑셀로 계약 여러 건을 한 번에 만들기.

엑셀 한 줄 = 계약 하나의 제품 하나. 같은 '계약번호' 줄은 한 계약으로 묶인다
(계약 정보는 처음 채운 줄 값, 특허는 출원번호로 중복 없이 모으고, 제품은 줄마다 하나씩).
'서식' 칸이 비면 화면에서 고른 기본 서식을 쓴다. 빈 칸은 (키가 있으면) KIPRIS·공공데이터로 채울 수 있다.

결과: 계약마다 HWPX 파일 하나와, 계약별 결과·확인할 점을 적은 '생성결과.xlsx'.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .contract import ContractInput, PatentRow, Product, fill_contract
from .xlsx import date_value, read_sheets, write_xlsx

COLUMNS = ["계약번호", "서식", "상호", "대표자", "대표자 직함", "사업자등록번호", "주소",
           "출원번호", "등록번호", "발명의 명칭", "실시 시작일", "실시기간(년)", "계약일",
           "실시제품명", "총판매예정수량", "단위", "제품판매단가(원)", "점유율(%)", "기본율(%)", "국가지분율(%)", "특약사항"]
WIDTHS = [10, 22, 22, 10, 11, 15, 34, 18, 13, 34, 13, 11, 13, 20, 13, 7, 15, 9, 9, 11, 40]
GUIDE = [
    ["엑셀로 계약서 여러 건 만들기 — 작성 방법"],
    [""],
    ["· '계약' 시트에 한 줄에 제품 하나씩 적습니다. 같은 계약번호 줄은 한 계약서로 묶입니다."],
    ["· 계약 정보(상호·대표자·특허·기간 등)는 그 계약의 첫 줄에만 적어도 됩니다."],
    ["· 특허가 여럿이면 줄마다 출원번호·발명의 명칭을 다르게 적으면 모두 제1조에 들어갑니다."],
    ["· '서식'에는 프로그램에 등록한 서식 이름을 적습니다. 비우면 화면에서 고른 기본 서식을 씁니다."],
    ["· 날짜는 2026. 1. 1. / 2026-01-01 / 엑셀 날짜 모두 됩니다. 기본율이 비면 3%, 단위가 비면 '개'입니다."],
    ["· 등록번호·발명의 명칭·상호·대표자·주소가 비어 있으면, 설정에 인증키가 있을 때 KIPRIS·공공데이터포털로 채웁니다."],
    ["· 예정 실시료 = 총판매예정수량 × 제품판매단가 × 점유율 × 기본율 × 국가지분율 (프로그램이 계산합니다)."],
    ["· 특약사항은 비우면 서식의 '없음' 그대로입니다. 한 칸 안에서 Alt+Enter 로 줄을 바꾸면 줄마다 한 문단이 됩니다."],
]
EXAMPLE = ["2026-001", "", "주식회사 예시바이오", "홍길동", "대표이사", "123-45-67890", "○○도 ○○시 ○○로 123",
           "10-2020-0123456", "", "", "2026. 1. 1.", 3, "", "예시 제품", 1000, "개", 10000, 30, 3, 100, ""]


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


def _num(t: str, kind=float):
    t = (t or "").replace(",", "").replace("%", "").replace("원", "").strip()
    try:
        return kind(float(t)) if t else kind(0)
    except ValueError:
        return kind(0)


def parse_rows(rows: list[list[str]]) -> list[BatchItem]:
    """'계약' 시트 행들 → 계약 목록. 머리행은 이름으로 찾으므로 열 순서가 바뀌어도 된다."""
    if not rows:
        return []
    head = [re.sub(r"\s", "", h) for h in rows[0]]

    def col(name):
        key = re.sub(r"\s", "", name)
        return next((i for i, h in enumerate(head) if h == key or h.startswith(key.split("(")[0])), None)
    idx = {c: col(c) for c in COLUMNS}
    items: dict[str, BatchItem] = {}
    last_key = ""
    for n, row in enumerate(rows[1:], start=2):
        g = lambda c: (row[idx[c]].strip() if idx[c] is not None and idx[c] < len(row) else "")
        if not any(x.strip() for x in row):
            continue
        key = g("계약번호") or last_key or f"{n}행"
        last_key = key
        it = items.setdefault(key, BatchItem(key))
        it.rows.append(n)
        d = it.data
        it.template = it.template or g("서식")
        d.company = d.company or g("상호")
        d.ceo = d.ceo or g("대표자")
        if g("대표자 직함"):
            d.ceo_title = g("대표자 직함")
        d.bizno = d.bizno or g("사업자등록번호")
        d.address = d.address or g("주소")
        d.special = d.special or g("특약사항")
        if d.start is None and g("실시 시작일"):
            d.start = date_value(g("실시 시작일"))
            if d.start is None:
                it.notes.append(f"{n}행: 실시 시작일 '{g('실시 시작일')}'을 날짜로 읽지 못했습니다.")
        if g("실시기간(년)"):
            d.years = max(1, _num(g("실시기간(년)"), int))
        if d.contract_date is None and g("계약일"):
            d.contract_date = date_value(g("계약일"))
        app, reg, title = g("출원번호"), g("등록번호"), g("발명의 명칭")
        if app or reg or title:
            if not any((p.application_number == app and app) or (p.register_number == reg and reg) for p in d.patents):
                d.patents.append(PatentRow(app, reg, title))
        if g("실시제품명") or g("총판매예정수량"):
            d.products.append(Product(g("실시제품명"), _num(g("총판매예정수량"), int), g("단위") or "개",
                                      _num(g("제품판매단가(원)"), int), _num(g("점유율(%)")),
                                      _num(g("기본율(%)")) or 3.0, _num(g("국가지분율(%)"))))
    return list(items.values())


def read_contracts(path: str | Path) -> list[BatchItem]:
    sheets = read_sheets(Path(path).read_bytes())
    rows = next((r for name, r in sheets if name.strip() == "계약"), sheets[0][1] if sheets else [])
    return parse_rows(rows)


def enrich(item: BatchItem, kipris_key: str = "", data_key: str = "", patent_lookup=None, business_lookup=None) -> None:
    """비어 있는 특허·사업자 정보를 조회로 채운다 (키가 있을 때만). 조회 실패는 확인할 점으로 남긴다."""
    from .lookup import LookupError, format_application, format_bizno, lookup_business, lookup_patent
    patent_lookup = patent_lookup or lookup_patent
    business_lookup = business_lookup or lookup_business
    d = item.data
    if kipris_key:
        for p in d.patents:
            if p.title and p.application_number and p.register_number:      # 다 채운 줄은 조회하지 않는다
                continue
            try:
                found = patent_lookup(p.application_number or p.register_number, kipris_key,
                                      kind="출원" if p.application_number else "등록")
                p.application_number = p.application_number or found.application_number
                p.register_number = p.register_number or found.register_number
                p.title = p.title or found.title
                if found.status and found.status != "등록" and p.register_number == "":
                    item.notes.append(f"{found.application_number}: 등록상태 '{found.status}'")
            except LookupError as e:
                item.notes.append(f"특허 조회 실패({p.application_number or p.register_number}): {e}")
    for p in d.patents:
        if re.fullmatch(r"\d{13}", p.application_number or ""):
            p.application_number = format_application(p.application_number)
    if data_key and d.bizno and not (d.company and d.ceo and d.address):
        try:
            biz = business_lookup(d.bizno, data_key, d.company)
            d.company = d.company or biz.name
            d.ceo = d.ceo or biz.ceo
            d.address = d.address or biz.address
            item.notes += biz.notes
        except LookupError as e:
            item.notes.append(f"사업자 조회 실패: {e}")
    d.bizno = format_bizno(d.bizno) if d.bizno else d.bizno


def _safe(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|\s]+', "_", name).strip("_")[:60] or "계약"


def run_batch(items: list[BatchItem], templates: dict[str, str], default: str, out_dir: str | Path,
              kipris_key: str = "", data_key: str = "", unify: bool = True, progress=None,
              patent_lookup=None, business_lookup=None, pdf: bool = False, pdf_maker=None) -> Path:
    """계약마다 HWPX 를 만들고 '생성결과.xlsx' 경로를 돌려준다. 하나가 실패해도 나머지는 만든다.
    pdf=True 면 만든 HWPX 마다 같은 이름의 PDF 도 만든다 (한글 한 번 띄워 차례로, pdf_maker 는 시험용)."""
    import contextlib
    from .verify import verify
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stack = contextlib.ExitStack()
    maker = None
    with stack:
        for k, it in enumerate(items):
            _one(it, k, items, templates, default, out_dir, kipris_key, data_key, unify, progress,
                 patent_lookup, business_lookup, verify)
            if pdf and it.ok:
                try:
                    if maker is None:
                        from .pdf_export import HancomPdf
                        maker = stack.enter_context(pdf_maker or HancomPdf())
                    p = maker.convert(out_dir / it.output, (out_dir / it.output).with_suffix(".pdf"))
                    it.output += f", {p.name}"
                except Exception as e:  # noqa: BLE001
                    it.notes.append(f"PDF 를 만들지 못했어요: {e}")
    return _report(items, default, out_dir)


def _one(it, k, items, templates, default, out_dir, kipris_key, data_key, unify, progress,
         patent_lookup, business_lookup, verify) -> None:
    if progress:
        progress(k, len(items), it.key)
    name = it.template or default
    path = templates.get(name)
    if not path or not Path(path).exists():
        it.notes.append(f"서식 '{name}'을(를) 찾지 못했습니다. 등록한 서식 이름을 확인하세요.")
        return
    if kipris_key or data_key:
        enrich(it, kipris_key, data_key, patent_lookup, business_lookup)
    problems = it.data.problems()
    if problems:
        it.notes += problems
        return
    try:
        data, missing = fill_contract(path, it.data, unify=unify)
    except Exception as e:  # noqa: BLE001
        it.notes.append(f"만들지 못했습니다: {e}")
        return
    it.notes += missing + verify(data)
    f = out_dir / f"{_safe(it.key)}_{_safe(it.data.company)}_통상실시권_실시계약서.hwpx"
    f.write_bytes(data)
    it.output, it.ok = f.name, True


def _report(items, default, out_dir: Path) -> Path:
    report = [["계약번호", "엑셀 줄", "상호", "서식", "총예정실시료(원)", "결과", "파일", "확인할 점"]]
    for it in items:
        report.append([it.key, ", ".join(map(str, it.rows)), it.data.company, it.template or default,
                       it.data.total_royalty, "만듦" if it.ok else "못 만듦", it.output, " / ".join(it.notes)])
    out = out_dir / "생성결과.xlsx"
    out.write_bytes(write_xlsx({"결과": report}, {"결과": [10, 9, 22, 22, 15, 8, 48, 80]}))
    return out
