"""제품·특허 표에 엑셀에서 복사한 여러 칸 붙여넣기."""
import pytest

from contractgen.store import Library


@pytest.fixture
def win(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import contractgen.contract_gui as cg
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(cg, "get_secret", lambda lib, name: "")
    d = cg.ContractDialog(Library(tmp_path / "lib"))
    yield app, d
    d.close()


BLANK = ["", "", "개", "", "", "3", "100", ""]


def test_products_with_header_and_total(win):
    app, d = win
    app.clipboard().setText("실시제품명\t판매예정수량\t단위\t판매단가(원)\t점유율(%)\r\n"
                            "딸기잼\t1,000\t병\t10,000\t30%\r\n\"배\n즙\"\t500\t\t2,000\t50\r\n")
    d.products.setCurrentCell(0, 0)
    assert d._paste_rows(d.products, BLANK) == 2
    a, b = d._products()
    assert (a.name, a.quantity, a.unit, a.price, a.share, a.base_rate) == ("딸기잼", 1000, "병", 10000, 30, 3)
    assert b.name == "배 즙" and d.products.rowCount() == 2
    assert d._cell(d.products, 0, 7) == "90,000원"


def test_paste_from_middle_cell_and_keep_computed_column(win):
    app, d = win
    app.clipboard().setText("10\t개\t1000\n20\t개\t2000")
    d.products.setCurrentCell(0, 1)
    d._paste_rows(d.products, BLANK)
    assert [d._cell(d.products, r, 1) for r in (0, 1)] == ["10", "20"] and d._cell(d.products, 1, 3) == "2000"
    app.clipboard().setText("\t".join("가나다라마바사아"))
    d.products.setCurrentCell(0, 3)                                      # 줄째로 복사한 것은 첫 칸부터, 계산 칸은 그대로
    d._paste_rows(d.products, BLANK)
    assert d._cell(d.products, 0, 0) == "가" and d._cell(d.products, 0, 7) != "아"


def test_patents_paste_clears_old_status(win):
    app, d = win
    d._add_row(d.patents, ["10-2020-0000001", "", "가", "", ""])
    d._mark_patent(0, "소멸")
    app.clipboard().setText("10-2021-0000002\t\t나")
    d.patents.setCurrentCell(0, 0)
    d._paste_rows(d.patents, [""] * 5)
    assert d._patent_status(0) == "" and d.patents.item(0, 0).icon().isNull()
    d.patents.selectRow(0)
    d._copy_rows(d.patents)
    assert app.clipboard().text().startswith("10-2021-0000002\t\t나")


def test_shortcut_reaches_table(win):
    app, d = win
    from PySide6.QtGui import QKeySequence
    from PySide6.QtTest import QTest
    d.show()
    d.activateWindow()
    app.clipboard().setText("딸기잼\t10")
    d.products.setCurrentCell(0, 0)
    d.products.setFocus()
    app.processEvents()
    QTest.keySequence(d.products, QKeySequence(QKeySequence.Paste))
    app.processEvents()
    assert d._cell(d.products, 0, 0) == "딸기잼" and d._cell(d.products, 0, 1) == "10"


def test_empty_clipboard_does_nothing(win):
    app, d = win
    app.clipboard().setText("")
    assert d._paste_rows(d.products, BLANK) == 0


def test_blank_row_inside_a_column_does_not_shift_values(win):
    app, d = win
    for i in (1, 2, 3):
        d._add_row(d.patents, [f"10-2020-000000{i}", "", "가", "", ""])
    app.clipboard().setText("10-1111111\r\n\r\n10-3333333\r\n")
    d.patents.setCurrentCell(0, 1)
    d._paste_rows(d.patents, [""] * 5)
    assert [d._cell(d.patents, r, 1) for r in range(3)] == ["10-1111111", "", "10-3333333"]


def test_header_names_decide_columns(win):
    """특허 검색 탭의 [복사] 결과: '상태' 열이 권리자로 들어가지 않는다."""
    app, d = win
    from contractgen.extras_gui import PatentSearchTab
    from contractgen.lookup import Patent
    import datetime as dt
    tab = d.findChild(PatentSearchTab)
    tab.results = [Patent("10-2020-0123456", "10-1234567", "딸기", "등록", ["검역본부장"], dt.date(2020, 9, 24))]
    tab._copy()
    d._paste_rows(d.patents, [""] * 5)
    assert [d._cell(d.patents, 0, c) for c in range(5)] == ["10-2020-0123456", "10-1234567", "딸기", "검역본부장", "2020-09-24"]


def test_unbalanced_quote_is_plain_text(win):
    app, d = win
    assert d._grid_text('"친환경 배\t200\r\n사과\t300') == [['"친환경 배', "200"], ["사과", "300"]]
