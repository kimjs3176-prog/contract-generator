"""거래처 목록 화면: 찾기·추가·고치기·지우기·엑셀 주고받기."""
from __future__ import annotations

import datetime as dt
import json

import pytest

from contractgen import partners
from contractgen.store import Library
from contractgen.xlsx import read_sheets, write_xlsx

A, B = "123-45-67891", "222-22-22227"


@pytest.fixture
def lib(tmp_path):
    lib = Library(tmp_path / "lib")
    partners.remember(lib, A, verified=True, company="예시(주)", ceo="홍길동", ceo_title="대표이사", address="서울", start_date="2019. 3. 5.")
    partners.remember(lib, B, company="다른농장", ceo="김철수", ceo_title="대표", address="전북 익산")
    return lib


def _assert_unverified(lib, bizno):
    rec = partners.get(lib, bizno)
    assert "ceo_verified" not in rec and "verified" not in rec
    assert partners.current_ceo(lib, bizno) == ""
    assert partners.rows([rec])[1][6] == ""


def test_edit_record(lib):
    vals = dict(company="예시(주)", ceo="홍길동", ceo_title="대표이사", address="", start_date="2019-03-05")
    partners.edit(lib, A, A, **vals)                                   # 지운 칸은 지워지고, 확인은 남는다
    rec = partners.get(lib, A)
    assert rec["address"] == "" and rec["start_date"] == "2019. 3. 5." and rec["ceo_verified"] == "홍길동"
    partners.edit(lib, A, A, **dict(vals, ceo="이영희"))                 # 대표자를 고치면 확인 표시가 없어진다
    assert partners.get(lib, A)["ceo"] == "이영희"
    _assert_unverified(lib, A)
    for bad in (dict(bizno=B), dict(bizno="123"), dict(company=""), dict(start_date="작년")):
        with pytest.raises(ValueError):
            partners.edit(lib, A, **{"bizno": A, **vals, **bad})
    assert len(partners.records(lib)) == 2
    partners.edit(lib, A, "333-33-33336", **vals)                      # 번호를 고치면 예전 번호 기록은 없다
    assert partners.get(lib, A) is None and len(partners.records(lib)) == 2


def test_export_import(lib, tmp_path):
    [(_, table)] = read_sheets(write_xlsx({"거래처": partners.rows(partners.records(lib))}))
    other = Library(tmp_path / "other")
    assert partners.import_rows(other, table) == (2, 0, [])
    assert partners.get(other, B)["address"] == "전북 익산"
    _assert_unverified(other, A)
    new, changed, notes = partners.import_rows(lib, [
        ["거래처 모음"], [], ["사업자 등록번호", "상호", "대표자", "주소", "개업일자"],
        ["1234567891", "예시(주)", "옛대표", "", "43530"], ["12", "짧은번호"], ["3333333336", "새회사", "박", "#N/A", "언젠가"], ["", ""]])
    assert (new, changed) == (1, 1)
    rec = partners.get(lib, A)
    assert (rec["ceo"], rec["address"], rec["start_date"]) == ("홍길동", "서울", "2019. 3. 6.")
    _assert_unverified(lib, A)
    assert "address" not in partners.get(lib, "3333333336")
    assert len(notes) == 3 and "4행" in notes[0] and "5행" in notes[1] and "언젠가" in notes[2]
    with pytest.raises(ValueError):
        partners.import_rows(lib, [["이름", "번호"], ["a", "b"]])


@pytest.mark.parametrize("number, start", [("3333333336", "20190305"), (A, ""), (A, "20190306")])
def test_edit_invalidates_verification(lib, number, start):
    partners.edit(lib, A, number, company="예시", ceo="홍길동", start_date=start)
    _assert_unverified(lib, number)


@pytest.mark.parametrize("source", ["edit", "import", "remember"])
def test_same_identity_keeps_original_verification(lib, source):
    # 번호가 키에만 있는 예전 JSON에서도 추가 필드와 원래 확인일을 보존한다.
    path = lib.home / "partners.json"
    old = dict(ceo="홍길동", ceo_verified="홍길동", verified="2021-02-03", start_date="20190305", extra=7)
    if source == "remember":
        old["start_date"] = 20190305  # 숫자로 남은 날짜도 같은 날로 비교한다.
    path.write_text(json.dumps({"1234567891": old}), encoding="utf-8")
    vals = dict(company="변경상호", ceo="홍길동", address="전주", start_date="2019-03-05")
    if source == "edit":
        partners.edit(lib, A, "1234567891", **vals)
    elif source == "import":
        partners.import_rows(lib, [partners.HEAD, ["변경상호", A, "옛대표", "", "전주", "43529", "2099-01-01"]])
    else:
        partners.remember(lib, A, **dict(vals, ceo="옛대표"))
    rec = partners.get(lib, A)
    assert (rec["company"], rec["address"], rec["extra"]) == ("변경상호", "전주", 7)
    assert (rec["ceo"], rec["ceo_verified"], rec["verified"]) == ("홍길동", "홍길동", "2021-02-03")


def test_ignored_dates_keep_verification(lib):
    before = partners.get(lib, A)
    with pytest.raises(ValueError):
        partners.edit(lib, A, A, company="예시", ceo="홍길동", start_date="20190230")
    partners.remember(lib, A, company="예시", start_date=" ")
    rows = [["예시", A, "", "", "", day] for day in ("", "#N/A", "20190230")]
    _, _, notes = partners.import_rows(lib, [partners.HEAD, *rows])
    assert len(notes) == 1 and "20190230" in notes[0]
    rec = partners.get(lib, A)
    for key in ("start_date", "ceo", "ceo_verified", "verified"):
        assert rec[key] == before[key]


@pytest.mark.parametrize("ceo", ["", "홍길동", "옛대표"])
def test_autosave_changed_date(lib, ceo):
    assert partners.remember(lib, A, company="예시", ceo=ceo, start_date="20190306")
    rec = partners.get(lib, A)
    assert (rec["ceo"], rec["start_date"], rec["address"]) == ("홍길동", "20190306", "서울")
    _assert_unverified(lib, A)


def test_reverification_requires_explicit_name(lib):
    partners.remember(lib, A, company="예시", verified=True, ceo="새대표", start_date="20200101")
    rec = partners.get(lib, A)
    assert rec["ceo"] == partners.current_ceo(lib, A) == "새대표"
    assert rec["verified"] == dt.date.today().isoformat() and rec["start_date"] == "20200101"
    partners.remember(lib, A, company="예시", verified=True, ceo="", start_date="20200102")
    assert partners.get(lib, A)["ceo"] == "새대표"
    _assert_unverified(lib, A)


def test_import_protects_name_across_duplicate_rows(lib):
    result = partners.import_rows(lib, [partners.HEAD, ["예시", A, "", "", "", "43530"],
                                       ["예시", A, "옛대표", "", "전주", "", "2099-01-01"]])
    rec = partners.get(lib, A)
    assert result[:2] == (0, 1) and "옛대표" in result[2][0]
    assert (rec["ceo"], rec["start_date"], rec["address"]) == ("홍길동", "2019. 3. 6.", "전주")
    _assert_unverified(lib, A)


def test_first_date_on_legacy_record_requires_new_check(lib):
    partners.remember(lib, B, company="다른농장", ceo="김철수", verified=True)
    assert partners.current_ceo(lib, B) == "김철수"
    partners.remember(lib, B, company="다른농장", start_date="20190305")
    _assert_unverified(lib, B)


def test_partners_dialog(lib, tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import contractgen.contract_gui as cg
    import contractgen.extras_gui as eg
    QApplication.instance() or QApplication([])
    said = []
    for m in ("information", "warning"):
        monkeypatch.setattr(eg.QMessageBox, m, staticmethod(lambda *a, **k: said.append(a[2])))
    answer = [eg.QMessageBox.No]
    monkeypatch.setattr(eg.QMessageBox, "question", staticmethod(lambda *a, **k: answer[0]))
    monkeypatch.setattr(eg.QDesktopServices, "openUrl", staticmethod(lambda *a: True))
    monkeypatch.setattr(cg, "get_secret", lambda lib, name: "")
    monkeypatch.setattr(eg, "get_secret", lambda lib, name: "")
    win = cg.ContractDialog(lib)
    try:
        dlg = eg.PartnersDialog(lib, win)
        assert dlg.table.rowCount() == 2 and "2곳" in dlg.summary.text() and not dlg.buttons["고치기…"].isEnabled()
        for word, name in (("22222", "다른농장"), ("홍길", "예시(주)"), ("익산", "다른농장"), ("123-45", "예시(주)")):
            dlg.find.setText(word)
            assert dlg.table.rowCount() == 1 and dlg.table.item(0, 0).text() == name
        dlg.find.clear()

        ed = eg.PartnerEditDialog(lib, None, dlg)
        ed.edits["company"].setText("새회사")
        ed.edits["bizno"].setText("3333333335")                         # 검증번호가 틀리면 묻는다
        ed._save()
        assert len(partners.records(lib)) == 2
        ed.edits["bizno"].setText("3333333336")
        ed._save()
        assert ed.result() == eg.QDialog.Accepted and partners.get(lib, "3333333336")["company"] == "새회사"

        out = tmp_path / "거래처.xlsx"
        monkeypatch.setattr(eg.QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(out), "")))
        monkeypatch.setattr(eg.QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (str(out), "")))
        dlg.refresh(select="333-33-33336")
        assert [r["company"] for r in dlg._selected()] == ["새회사"]
        dlg._export()
        dlg._remove()                                                   # '아니요'면 그대로
        assert dlg.table.rowCount() == 3
        answer[0] = eg.QMessageBox.Yes
        dlg._remove()
        assert dlg.table.rowCount() == 2
        dlg._import()
        assert dlg.table.rowCount() == 3 and "새로 1곳" in said[-1] and "2곳을 고쳤" in said[-1]

        win.tabs.setCurrentIndex(1)
        monkeypatch.setattr(eg.PartnersDialog, "exec", lambda self: (self.refresh(select=B), self._pick()))
        win._open_partners()
        got = win._input()
        assert (got.company, got.ceo, got.ceo_title, got.bizno) == ("다른농장", "김철수", "대표", B) and win.tabs.currentIndex() == 0
        win.ceo_title.setEditText("공동대표이사")                       # 직함이 빈 거래처에 앞 회사 직함이 남지 않는다
        win.use_partner(partners.get(lib, "3333333336") | {"ceo_title": ""})
        assert win._input().company == "새회사" and win._input().ceo_title == "대표이사"
        assert [r["company"] for r in partners.search(lib, "company", "새회")] == ["새회사"]
    finally:
        win.close()


def test_search_by_part_of_any_field(tmp_path):
    lib = Library(tmp_path)
    partners.remember(lib, "111-22-33332", company="주식회사 그린 바이오", ceo="홍길동", address="전주시 덕진구", phone="063-111-2222")
    partners.remember(lib, "222-22-22227", company="새그린", ceo="김길동", address="서울시", corp_no="110111-1234567")
    find = lambda k, t: [r["company"] for r in partners.search(lib, k, t)]      # noqa: E731
    assert find("company", "그린") == ["주식회사 그린 바이오", "새그린"]          # 그 글로 시작하는 곳이 먼저
    assert find("company", "(주)그린바") == ["주식회사 그린 바이오"] and find("company", "주식회사") == []
    assert find("bizno", "111-2") == find("phone", "1112222") == find("address", "덕진") == ["주식회사 그린 바이오"]
    assert find("corp_no", "110111") == ["새그린"] and len(find("ceo", "길동")) == 2
    assert find("bizno", "1") == find("company", "") == find("company", "없는곳") == []


def test_typing_part_fills_the_rest(tmp_path, monkeypatch):
    """실제로 글자를 쳐서: 후보가 뜨고, 고르면 모든 칸이 채워진다. 같은 상호 두 곳도 가려진다."""
    pytest.importorskip("PySide6")
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QInputMethodEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    import contractgen.contract_gui as cg
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(cg, "get_secret", lambda lib, name: "")
    lib = Library(tmp_path / "lib")
    partners.remember(lib, "111-22-33332", company="그린", ceo="홍길동", ceo_title="대표", address="전주시", phone="063-1")
    partners.remember(lib, "222-22-22227", company="그린", ceo="김철수", address="서울시")
    w = cg.ContractDialog(lib)
    w.show()
    w.activateWindow()

    def settle():
        for _ in range(4):
            app.processEvents()

    def hangul(ed, text):                                                    # 한글 입력기처럼 한 글자씩 확정
        for ch in text:
            e = QInputMethodEvent()
            e.setCommitString(ch)
            app.sendEvent(ed, e)
    try:
        settle()
        w.bizno.setFocus()
        QTest.keyClicks(w.bizno, "1112")
        settle()
        popup = w._partner_search["bizno"].popup()
        assert popup.isVisible() and popup.currentIndex().row() == 0           # 하나뿐이면 Enter 만으로
        QTest.keyClick(popup, Qt.Key_Return)
        settle()
        d = w._input()
        assert (d.bizno, d.company, d.ceo, d.ceo_title, d.address, d.phone) == \
            ("111-22-33332", "그린", "홍길동", "대표", "전주시", "063-1")
        w._reset_business()
        w.company.setFocus()
        hangul(w.company, "그린")
        settle()
        popup = w._partner_search["company"].popup()
        assert popup.isVisible() and popup.model().rowCount() == 2 and not popup.currentIndex().isValid()
        QTest.keyClick(popup, Qt.Key_Return)                                   # 고르지 않고 Enter 면 적은 그대로
        settle()
        assert w._input().bizno == "" and w._input().company == "그린"
        w.company.clear()
        hangul(w.company, "그린")
        settle()
        row = next(i for i in range(2) if "김철수" in popup.model().index(i, 0).data())
        for _ in range(row + 1):
            QTest.keyClick(popup, Qt.Key_Down)
        QTest.keyClick(popup, Qt.Key_Return)
        settle()
        d = w._input()
        assert (d.bizno, d.company, d.ceo, d.ceo_title, d.phone) == ("222-22-22227", "그린", "김철수", "대표이사", "")
        w._reset_business()
        w.company.setFocus()
        hangul(w.company, "처음 보는 회사")                            # 기록에 없으면 적은 그대로
        settle()
        assert not popup.isVisible() and w._input().company == "처음 보는 회사"
    finally:
        w.close()
