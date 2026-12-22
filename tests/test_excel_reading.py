"""사람이 손댄 엑셀 읽기: 빈 줄·제목 줄·열 순서·수식 오류·다른 형식."""
import pytest

from contractgen.contract_batch import COLUMNS, read_contracts
from contractgen.xlsx import write_xlsx


def _read(tmp_path, rows):
    p = tmp_path / "a.xlsx"
    p.write_bytes(write_xlsx({"계약": rows}))
    return read_contracts(p)


def R(**k):
    return [k.get(c.replace(" ", "").split("(")[0], "") for c in COLUMNS]


def test_row_numbers_survive_blank_rows(tmp_path):
    row = R(계약번호="1", 상호="가", 실시제품명="x", 총판매예정수량="두개")
    it, = _read(tmp_path, [COLUMNS, [], [], row])
    assert it.rows == [4] and it.notes[0].startswith("4행:")


def test_title_row_above_header(tmp_path):
    it, = _read(tmp_path, [["2026년 계약 목록"], [], COLUMNS, R(계약번호="7", 상호="가")])
    assert (it.key, it.data.company, it.rows) == ("7", "가", [4])


def test_wrong_sheet_is_an_error(tmp_path):
    with pytest.raises(ValueError, match="머리글"):
        _read(tmp_path, [["a", "b"], ["1", "2"]])


def test_column_order_exact_name_first(tmp_path):
    it, = _read(tmp_path, [["대표자 직함", "대표자", "상호"], ["원장", "홍길동", "가"]])
    assert (it.data.ceo, it.data.ceo_title) == ("홍길동", "원장")
    it, = _read(tmp_path, [["대표자 직함", "상호"], ["원장", "가"]])            # '대표자' 열이 없으면 비워 둔다
    assert it.data.ceo == ""


def test_same_patent_listed_once_and_filled(tmp_path):
    it, = _read(tmp_path, [COLUMNS, R(계약번호="1", 발명의명칭="딸기 장치", 실시제품명="x"),
                           R(계약번호="1", 발명의명칭="딸기장치", 실시제품명="y")])
    assert len(it.data.patents) == 1 and len(it.data.products) == 2
    it, = _read(tmp_path, [COLUMNS, R(계약번호="1", 출원번호="10-2020-0123456"),
                           R(계약번호="1", 출원번호="1020200123456", 등록번호="10-1234567", 발명의명칭="가")])
    p, = it.data.patents
    assert (p.application_number, p.register_number, p.title) == ("10-2020-0123456", "10-1234567", "가")


def test_formula_error_is_blank_with_note(tmp_path):
    it, = _read(tmp_path, [COLUMNS, R(계약번호="1", 상호="#N/A", 주소="서울")])
    assert it.data.company == "" and "2행: 상호 칸이 엑셀 오류" in it.notes[0]


def test_percent_column_under_title_row(tmp_path):
    it, = _read(tmp_path, [["제목"], COLUMNS, R(계약번호="1", 실시제품명="x", 총판매예정수량="10", 제품판매단가="100", 점유율="30",
                                                국가지분율="100")])
    assert it.data.products[0].share == 30


def test_old_or_locked_file(tmp_path):
    p = tmp_path / "a.xlsx"
    p.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"0" * 600)
    with pytest.raises(ValueError, match="암호"):
        read_contracts(p)


def test_percent_cells_under_a_guide_line(tmp_path):
    """머리글 위 안내 줄이 '점유율…'로 시작해도 % 서식 칸(0.3 → 30%)을 제대로 읽는다."""
    import zipfile
    p, q = tmp_path / "a.xlsx", tmp_path / "b.xlsx"
    p.write_bytes(write_xlsx({"계약": [["점유율·기본율·국가지분율은 %로 적으세요"], COLUMNS,
                                       [{"점유율(%)": 0.3, "기본율(%)": 0.03, "국가지분율(%)": 1, "실시제품명": "x", "상호": "가",
                                         "총판매예정수량": 1000, "제품판매단가(원)": 1000}.get(c, "") for c in COLUMNS]]}))
    with zipfile.ZipFile(p) as a, zipfile.ZipFile(q, "w") as b:
        for n in a.namelist():
            t = a.read(n).decode()
            if n.endswith("styles.xml"):
                t = t.replace('<cellXfs count="2"><xf/>', '<cellXfs count="3"><xf/>').replace("</cellXfs>", '<xf numFmtId="9"/></cellXfs>')
            if n.endswith("sheet1.xml"):
                for c in "RST":
                    t = t.replace(f'<c r="{c}3">', f'<c r="{c}3" s="2">')
            b.writestr(n, t)
    it, = read_contracts(q)
    x = it.data.products[0]
    assert (x.share, x.base_rate, x.gov_share, x.royalty) == (30, 3, 100, 9000)


def test_error_in_contract_number_starts_its_own_contract(tmp_path):
    a, b = _read(tmp_path, [COLUMNS, R(계약번호="K1", 상호="가", 실시제품명="x"), R(계약번호="#N/A", 상호="나", 실시제품명="y")])
    assert (a.data.company, len(a.data.products), b.key, b.data.company) == ("가", 1, "3행", "나")


def test_title_only_second_row_is_the_same_patent(tmp_path):
    it, = _read(tmp_path, [COLUMNS, R(계약번호="1", 출원번호="10-2020-0123456", 발명의명칭="딸기", 실시제품명="x"),
                           R(계약번호="1", 발명의명칭="딸기", 실시제품명="y")])
    assert len(it.data.patents) == 1 and len(it.data.products) == 2


def test_same_patent_found_after_lookup_is_merged(tmp_path):
    from contractgen.contract_batch import enrich
    from contractgen.lookup import Patent
    it, = _read(tmp_path, [COLUMNS, R(계약번호="1", 출원번호="10-2020-0123456"), R(계약번호="1", 등록번호="10-1234567")])
    assert len(it.data.patents) == 2
    enrich(it, "K", patent_lookup=lambda no, key, kind=None: Patent("10-2020-0123456", "10-1234567", "딸기", "등록"))
    assert len(it.data.patents) == 1


@pytest.mark.parametrize("text, value", [("1 000", 1000), ("12 345 678원", 12345678), ("1E+5", 100000), ("1.5e3", 1500),
                                         ("1000~2000", None), ("1,000개 ~ 2,000개", None), ("1억 5000", 100005000),
                                         ("10,000원/500g", 10000), ("3만 5천원", 35000), ("100", 100)])
def test_numbers_people_type(text, value):
    from contractgen.contract import to_number
    assert to_number(text, int) == value


@pytest.mark.parametrize("text", ["2026. 1. 1.(목)", "2026-01-01 00:00:00", "2026-01-01T09:30", "2026.1.1 (목요일)", "46023"])
def test_dates_people_type(text):
    import datetime as dt
    from contractgen.xlsx import date_value
    assert date_value(text) == dt.date(2026, 1, 1)
