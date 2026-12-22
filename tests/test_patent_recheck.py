"""특허 상태 다시 확인, 등록 특허만, 명칭으로 번호 찾기."""
import time

import pytest

from contractgen import lookup
from contractgen.contract import ContractInput, PatentRow
from contractgen.contract_batch import BatchItem, enrich
from contractgen.lookup import LookupError, Patent, patents_titled, search_patents
from contractgen.store import Library

XML = "<response><body><totalCount>0</totalCount></body></response>".encode()


def test_live_only_param():
    asked = []
    get = lambda url, q: asked.append(q) or XML                        # noqa: E731
    search_patents("딸기", "K", "발명의 명칭", opener=get)
    search_patents("딸기", "K", "발명의 명칭", opener=get, live=True)
    assert "lastvalue" not in asked[0] and asked[1]["lastvalue"] == "R"


def test_titled_falls_back_to_words_and_narrows():
    title = "딸기재배용 장치 및 그를 이용한 방법"
    hit = Patent("10-2020-0000001", "", "딸기 재배용 장치 및 그를 이용한 방법", "등록")
    asked = []

    def search(q, key, field, page, rows):
        asked.append(q)
        if q == title:
            return [], 0
        if q == "딸기재배용":
            return [hit], 500                                          # 다 받지 못함 → 더 좁힌다
        return ([hit, Patent("10-2020-0000002", "", "다른 것")], 2) if q.startswith("딸기재배용 ") else ([], 0)
    assert patents_titled(title, "K", search) == [hit]
    assert asked[0] == title and asked[1] == "딸기재배용" and asked[-1].startswith("딸기재배용 ")


def test_titled_stops_when_a_word_is_exhausted():
    asked = []

    def search(q, *a):
        asked.append(q)
        return ([Patent("10-2020-0000002", "", "다른 것")], 1) if q == "딸기재배용" else ([], 0)
    assert patents_titled("딸기재배용 없는 장치 이름", "K", search) == [] and asked[-1] == "딸기재배용" and len(asked) == 2


def _run(found):
    it = BatchItem("1", data=ContractInput(patents=[PatentRow("", "", "딸기 장치")]))
    enrich(it, "K", patent_lookup=lambda no, key, kind=None: Patent(no, "10-1234567", "딸기 장치", "등록"),
           title_search=lambda *a: (found, len(found)))
    return it


def test_batch_number_from_title():
    a, b = Patent("10-2020-0000001", "", "딸기장치", "등록"), Patent("10-2019-0000002", "", "딸기 장치", "소멸")
    it = _run([a])
    p = it.data.patents[0]
    assert (p.application_number, p.register_number) == ("10-2020-0000001", "10-1234567") and "맞는지 확인" in it.notes[0]
    it = _run([a, b])
    assert not it.data.patents[0].application_number and "2건" in it.notes[0] and "10-2019-0000002(소멸)" in it.notes[0]
    assert "찾지 못했어요" in _run([]).notes[0]


@pytest.fixture
def win(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import contractgen.contract_gui as cg
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(cg, "get_secret", lambda lib, name: "KEY" if name == "kipris" else "")
    d = cg.ContractDialog(Library(tmp_path / "lib"))
    yield app, cg, d
    d.close()


def _wait(app, cond):
    end = time.time() + 5
    while time.time() < end and not cond():
        app.processEvents()
        time.sleep(0.01)
    assert cond()


def test_recheck_marks_and_fills(win, monkeypatch):
    app, cg, d = win
    db = {"10-2020-0000001": Patent("10-2020-0000001", "10-1234567", "가", "소멸", applicants=["농진원"]),
          "10-2020-0000002": Patent("10-2020-0000002", "10-7654321", "나", "등록")}

    def look(no, key, kind=None):
        if no not in db:
            raise LookupError("찾지 못했어요")
        return db[no]
    monkeypatch.setattr(cg, "lookup_patent", look)
    d._add_row(d.patents, ["10-2020-0000001", "10-1234567", "가", ""])      # 예전에 '등록'이던 특허
    d._mark_patent(0, "등록")
    d._add_row(d.patents, ["10-2020-0000002", "", "나", ""])
    d._mark_patent(1, "소멸")                                               # 되살아난 경우 빨간 표시가 지워져야
    d._add_row(d.patents, ["10-2020-0000009", "", "다", ""])
    d._recheck_patents()
    _wait(app, lambda: "상태 확인 중" not in d.pat_status.text())
    text = d.pat_status.text()
    assert "✔ 1건" in text and "'소멸'" in text and "10-2020-0000009: 찾지 못했어요" in text
    assert d._patent_status(0) == "소멸" and d._patent_status(1) == "등록"
    assert d._cell(d.patents, 0, 3) == "농진원" and d._cell(d.patents, 1, 1) == "10-7654321"
    assert d.patents.item(1, 0).icon().isNull()
    assert not d.patents.item(0, 0).icon().isNull()


def test_pick_dialog_live_only(win, monkeypatch):
    app, cg, d = win
    from contractgen.extras_gui import PatentPickDialog
    a, b = Patent("10-2020-0000001", "", "가", "등록"), Patent("10-2020-0000002", "", "나", "소멸")
    asked = []

    def fake(text, key, field="전체", page=1, live=False, **k):
        asked.append((page, live))
        return ([a], 1) if live else ([a, b], 2)
    monkeypatch.setattr(lookup, "search_patents", fake)
    dlg = PatentPickDialog("가", [a, b], 2, "K", d)
    dlg.live.setChecked(True)
    _wait(app, lambda: dlg.table.rowCount() == 1)
    dlg.live.setChecked(False)
    _wait(app, lambda: dlg.table.rowCount() == 2)
    assert asked == [(1, True), (1, False)]


def test_live_only_keeps_result_of_long_title(monkeypatch):
    hit = Patent("10-2020-0000001", "", "딸기재배용 스마트 온실 장치", "등록")
    monkeypatch.setattr(lookup, "search_patents",
                        lambda q, key, field="전체", page=1, rows=30, live=False: ([hit], 1) if q == "딸기재배용" else ([], 0))
    assert lookup.search_title(hit.title, "K", live=True) == ([hit], 1)
    hit.status = "소멸"
    assert lookup.search_title(hit.title, "K", live=True) == ([], 0) and lookup.search_title(hit.title, "K")[1] == 1


def test_long_status_never_covers_the_table(win):
    app, cg, d = win
    d.show()
    text = "\n".join(f"10-2020-000000{i}: 확인할 점" for i in range(9))
    d.pat_status.setText(text)
    for w, h in ((1024, 640), (1366, 728)):
        d.resize(w, h)
        for _ in range(10):
            app.processEvents()
        assert d.pat_status.geometry().top() >= d.patents.geometry().bottom()
    assert d.pat_status.text() == text == d.pat_status.toolTip()
    d.pat_status.setText("")
    assert d.pat_status.minimumHeight() == 0 and not d.pat_status.toolTip()
