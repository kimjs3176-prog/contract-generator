"""거래처 목록 화면: 찾기·추가·고치기·지우기·엑셀 주고받기."""
from __future__ import annotations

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


def test_edit_record(lib):
    vals = dict(company="예시(주)", ceo="홍길동", ceo_title="대표이사", address="", start_date="2019-03-05")
    partners.edit(lib, A, A, **vals)                                   # 지운 칸은 지워지고, 확인은 남는다
    rec = partners.get(lib, A)
    assert rec["address"] == "" and rec["start_date"] == "2019. 3. 5." and rec["ceo_verified"] == "홍길동"
    partners.edit(lib, A, A, **dict(vals, ceo="이영희"))                 # 대표자를 고치면 확인 표시가 없어진다
    assert partners.get(lib, A)["ceo"] == "이영희" and "verified" not in partners.get(lib, A)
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
    assert partners.get(other, B)["address"] == "전북 익산" and "ceo_verified" not in partners.get(other, A)
    new, changed, notes = partners.import_rows(lib, [
        ["거래처 모음"], [], ["사업자 등록번호", "상호", "대표자", "주소", "개업일자"],
        ["1234567891", "예시(주)", "옛대표", "", "43530"], ["12", "짧은번호"], ["3333333336", "새회사", "박", "#N/A", "언젠가"], ["", ""]])
    assert (new, changed) == (1, 1)
    rec = partners.get(lib, A)
    assert (rec["ceo"], rec["address"], rec["start_date"]) == ("홍길동", "서울", "2019. 3. 6.")
    assert "address" not in partners.get(lib, "3333333336")
    assert len(notes) == 3 and "4행" in notes[0] and "5행" in notes[1] and "언젠가" in notes[2]
    with pytest.raises(ValueError):
        partners.import_rows(lib, [["이름", "번호"], ["a", "b"]])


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
        assert "새회사" in win._completer.model().stringList()
    finally:
        win.close()
