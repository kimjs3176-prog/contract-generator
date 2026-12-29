"""1.14.0 특허가 여럿이면 특허마다 계약서를 하나씩."""
import datetime as dt

import pytest

from contractgen import ledger
from contractgen.contract import ContractInput, PatentRow, Product, split_by_patent, split_problems
from contractgen.contract_batch import COLUMNS, parse_rows, run_batch, split_items
from contractgen.hwpxio import HP, HwpxPackage, para_text, parse_xml
from contractgen.store import Library, resource_path

FORMS = {f.stem[:2]: f for f in resource_path("assets", "contract_templates").glob("*.hwpx")}
P1 = PatentRow("10-2020-0000001", "10-2000001", "딸기 재배 방법")
P2 = PatentRow("10-2021-0000002", "", "포도 저장 방법")


def _data(**kw):
    base = dict(company="주식회사 가나", ceo="김가나", bizno="123-45-67891", address="서울시 1", patents=[P1, P2],
                start=dt.date(2027, 1, 1), years=3,
                products=[Product("딸기잼", 1000, "병", 10000, 30, 3, 100, 1), Product("포도즙", 500, "병", 10000, 30, 3, 100, 2),
                          Product("선물세트", 10, "개", 10000, 30, 3, 100)])
    return ContractInput(**{**base, **kw})


def _text(path):
    pkg = HwpxPackage.open(path)
    return "\n".join(para_text(p) for sp in pkg.section_paths() for p in parse_xml(pkg.files[sp]).iter(f"{{{HP}}}p"))


def _rows(*rows):
    return [COLUMNS] + [[str(r.get(c, "")) for c in COLUMNS] for r in rows]


def _row(app="", title="", product="", **kw):
    amounts = {"실시제품명": product, "총판매예정수량": 100, "제품판매단가(원)": 1000, "점유율(%)": 50, "국가지분율(%)": 100} if product else {}
    return {"계약번호": "A", "출원번호": app, "발명의 명칭": title, **amounts, **kw}


HEAD = {"상호": "주식회사 가나", "대표자": "김가나", "사업자등록번호": "123-45-67891", "주소": "서울시", "실시 시작일": "2027-01-01",
        "실시기간(년)": 3}


def test_split_products_by_patent():
    a, b = split_by_patent(_data())
    assert ([p.title for p in a.patents], [p.name for p in a.products]) == (["딸기 재배 방법"], ["딸기잼", "선물세트"])
    assert ([p.title for p in b.patents], [p.name for p in b.products]) == (["포도 저장 방법"], ["포도즙", "선물세트"])
    assert split_problems(_data()) == [] and split_by_patent(_data(patents=[P1]))[0].patents == [P1]
    assert "1~2" in split_problems(_data(products=[Product("잼", patent_no=3)]))[0]
    assert "두 번" in split_problems(_data(patents=[P1, P1]))[0]


def test_excel_split():
    rows = _rows(_row("10-2020-0000001", "가", "잼", **HEAD), _row(product="청"), _row("10-2021-0000002", "나", "즙"),
                 {**_row("10-2022-0000003", "다", "술", **HEAD), "계약번호": "B"})
    items = split_items(parse_rows(rows))
    assert [(i.key, i.data.patents[0].title, [p.name for p in i.data.products]) for i in items] == \
        [("A-1", "가", ["잼", "청"]), ("A-2", "나", ["즙"]), ("B", "다", ["술"])]           # 특허가 빈 줄은 바로 위 특허의 제품
    assert not items[0].notes
    shared = split_items(parse_rows(_rows(_row("10-2020-0000001", "가", "잼", **HEAD), _row("10-2021-0000002", "나"))))
    assert [[p.name for p in i.data.products] for i in shared] == [["잼"], ["잼"]]
    assert all("같은 제품·실시료" in i.notes[0] for i in shared)                          # 금액이 계약마다 들어가는 것을 알린다
    lack = split_items(parse_rows(_rows(_row("10-2020-0000001", "가", "잼", **HEAD), _row("10-2021-0000002", "나"),
                                        _row("10-2022-0000003", "다", "술"))))
    assert "제품을 하나 이상 입력하세요." in lack[1].data.problems()                       # 남의 제품을 넣지 않는다


def test_run_batch_makes_one_file_each(tmp_path):
    items = split_items(parse_rows(_rows(_row("10-2020-0000001", "가 방법", "잼", 등록번호="10-2000001", **HEAD),
                                         _row("10-2021-0000002", "나 방법", "즙"))))
    names = {f.stem: str(f) for f in FORMS.values()}
    assert run_batch(items, names, FORMS["01"].stem, tmp_path, auto_kind=True, report=False) is None
    assert [i.ok for i in items] == [True, True] and len(list(tmp_path.iterdir())) == 2
    a, b = (_text(tmp_path / i.output) for i in items)
    assert "가 방법" in a and "나 방법" not in a and "나 방법" in b and "가 방법" not in b and "잼" not in b
    assert "출원중" in items[1].used_template and "출원중" not in items[0].used_template   # 서식도 특허마다


def test_same_patent_found_by_lookup_is_made_once(tmp_path):
    items = split_items(parse_rows(_rows(_row("10-2020-0000001", "가", "잼", **HEAD), _row("", "가 (등록)", "즙", 등록번호="10-2000001"))))
    items[1].data.patents[0].application_number = "10-2020-0000001"                       # 조회로 번호가 채워졌다
    run_batch(items, {"s": str(FORMS["01"])}, "s", tmp_path)
    assert [i.ok for i in items] == [True, False] and "또 만들지 않았어요" in items[1].notes[-1]


@pytest.fixture
def win(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import contractgen.contract_gui as cg
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(cg, "get_secret", lambda lib, name: "")
    monkeypatch.setattr(cg.QDesktopServices, "openUrl", staticmethod(lambda *a: True))
    w = cg.ContractDialog(Library(tmp_path / "lib"))
    w.pdf.setChecked(False)
    monkeypatch.setattr(w, "_run", lambda fn, done, btn, fail=None: done(fn()))
    yield w
    w.close()


def test_gui_makes_each(win, tmp_path, monkeypatch):
    import contractgen.contract_gui as cg
    asked, said = [], []
    monkeypatch.setattr(cg.QMessageBox, "question", staticmethod(lambda *a, **k: asked.append(a[2]) or cg.QMessageBox.Yes))
    monkeypatch.setattr(cg.QMessageBox, "information", staticmethod(lambda *a, **k: said.append(a[1])))
    monkeypatch.setattr(cg.QMessageBox, "warning", staticmethod(lambda *a, **k: said.append(a[2])))
    out = tmp_path / "out"
    out.mkdir()
    monkeypatch.setattr(cg.QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(out)))
    win._load_input(_data())
    assert win._input().products == _data().products and not win.products.isColumnHidden(cg.PATENT_NO_COL)
    assert win.make_btn.text() == "계약서 2건 만들기" and "2건" in win.total.text()
    win._make()
    assert "선물세트: 제품 표의 '특허' 칸이 비어" in asked[-1]
    assert "딸기잼, 선물세트" in asked[-1] and "포도즙, 선물세트" in asked[-1] and "2건 중 2건" in said[-1]
    files = sorted(p.name for p in out.iterdir())
    assert len(files) == 2 and files[0].startswith("10-2020-0000001_") and files[1].startswith("10-2021-0000002_")
    assert "포도 저장 방법" not in _text(out / files[0]) and "딸기 재배 방법" not in _text(out / files[1])
    assert sorted(r["titles"] for r in ledger.load(win.lib)) == [["딸기 재배 방법"], ["포도 저장 방법"]]
    win.split.setChecked(False)                                                          # 끄면 한 계약서에 모두
    assert win.make_btn.text() == "이 계약서 만들기" and win.products.isColumnHidden(cg.PATENT_NO_COL)


def test_gui_removed_patent_never_moves_products(win, monkeypatch):
    import contractgen.contract_gui as cg
    said = []
    monkeypatch.setattr(cg.QMessageBox, "warning", staticmethod(lambda *a, **k: said.append(a[2])))
    win._load_input(_data(patents=[P1, P2, PatentRow("10-2022-0000003", "", "감")]))
    win.patents.removeRow(0)
    assert [win._cell(win.products, r, cg.PATENT_NO_COL) for r in range(3)] == ["?", "1", ""]
    win._make()
    assert "딸기잼" in said[-1] and "1~2" in said[-1]


def test_gui_excel_toggle(win, tmp_path):
    from contractgen.xlsx import write_xlsx
    f = tmp_path / "a.xlsx"
    f.write_bytes(write_xlsx({"계약": _rows(_row("10-2020-0000001", "가", "잼", **HEAD), _row("10-2021-0000002", "나", "즙"))}))
    win._load_xlsx(str(f))
    assert [i.key for i in win.batch_items] == ["A-1", "A-2"] == [win.batch_table.item(r, 1).text() for r in range(2)]
    win.batch_split.setChecked(False)
    assert [(i.key, len(i.data.patents)) for i in win.batch_items] == [("A", 2)] and len(win._batch_base) == 1
