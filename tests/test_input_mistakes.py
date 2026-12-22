"""말없이 틀린 계약서가 나올 수 있는 입력 실수를 알리는지."""
import datetime as dt

from contractgen.contract import ContractInput, PatentRow, Product
from contractgen.contract_batch import COLUMNS, EXAMPLE, parse_rows


def _row(**k):
    r = dict(zip(COLUMNS, map(str, EXAMPLE)))
    r["발명의 명칭"] = "딸기"
    return [str({**r, **k}[c]) for c in COLUMNS]


def _parse(*rows):
    return parse_rows([COLUMNS, *rows])


def test_clean_rows_have_no_notes():
    blank = {c: "" for c in COLUMNS}
    more = [{**blank, "실시제품명": "둘째", "총판매예정수량": "10", "제품판매단가(원)": "5"}[c] for c in COLUMNS]   # 계약 정보는 첫 줄에만
    same = _row(실시제품명="셋째", 사업자등록번호="1234567891", **{"실시 시작일": "2026-01-01"})    # 적는 법만 다름
    it, = _parse(_row(), more, same)
    assert it.notes == [] and it.data.check_notes() == [] and len(it.data.products) == 3


def test_mixed_contracts_under_one_number():
    it, = _parse(_row(), _row(상호="다른 회사", 사업자등록번호="220-81-62517", 실시제품명="b", **{"실시기간(년)": "5"}))
    assert len(it.notes) == 1 and it.notes[0].startswith("3행") and "다른 회사" in it.notes[0]
    assert "사업자등록번호" in it.notes[0] and "실시기간" in it.notes[0]
    assert it.data.company == "주식회사 예시바이오" and it.data.years == 3       # 앞줄 값으로
    a, b = _parse(_row(), _row(계약번호="2026-002", 상호="다른 회사"))
    assert a.notes == b.notes == []


def test_bad_contract_date_and_years():
    it, = _parse(_row(계약일="2026.13.40"))
    assert it.data.contract_date is None and "계약일 '2026.13.40'" in it.notes[0]
    it, = _parse(_row(**{"실시기간(년)": "0"}))
    assert it.data.years == 1 and len(it.notes) == 1 and "실시기간 '0'" in it.notes[0]


def test_check_notes_for_numbers_dates_products():
    def notes(app="10-2020-0123456", reg="", **k):
        return ContractInput(patents=[PatentRow(app, reg, "t")], address="서울", **k).check_notes()
    assert notes() == notes(reg="10-2345678") == notes(app="1020200123456", reg="10-2345678-0000") == notes(app="20-2020-0003252") == []
    assert "출원번호" in notes(app="10-2020-123")[0] and "출원번호" in notes(app="11-2020-0123456")[0]
    assert "등록번호" in notes(reg="10-234567")[0]
    d = dt.date
    assert notes(start=d(2026, 1, 1), contract_date=d(2026, 1, 1)) == []
    assert "계약일" in notes(start=d(2026, 1, 1), contract_date=d(2026, 1, 2))[0]
    p = lambda name, qty=10: Product(name, qty, "개", 100, 30, 3, 100)       # noqa: E731
    assert notes(products=[p("가"), p("나"), p("가", 20)]) == []
    assert "제품 1·3번(가)" in notes(products=[p("가"), p("나"), p("가")])[0]
