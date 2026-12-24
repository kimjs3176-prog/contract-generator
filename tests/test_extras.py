"""1.7.0: 존속기간 확인, 계약 대장·만료 알림, 일괄 → 한 건 불러오기, 미리보기, 특허 검색, 법령 바로가기."""
from __future__ import annotations

import datetime as dt

import pytest

from contractgen import laws, ledger
from contractgen.contract import ContractInput, PatentRow, Product, summary_text
from contractgen.store import Library


def _data(**kw) -> ContractInput:
    base = dict(company="예시(주)", ceo="홍길동", bizno="123-45-67891", address="서울",
                patents=[PatentRow("10-2020-0123456", "10-2345678", "발명", "대한민국")],
                start=dt.date(2026, 1, 1), years=3, products=[Product("제품", 1000, "개", 10000, 30, 3, 100)])
    base.update(kw)
    return ContractInput(**base)


def test_term_notes():
    """실시기간이 존속기간(출원일 + 20년, 실용신안 10년)을 넘으면 알린다. 출원일을 모르면 출원번호 연도로."""
    assert _data().term_notes() == []                                           # 2028 < 2040
    late = _data(start=dt.date(2039, 1, 1))                                     # 2041. 12. 31. 까지
    [n] = late.term_notes()                                                     # 출원일 모름 → 늦어도 2040년
    assert "10-2020-0123456" in n and "늦어도 2040년" in n
    edge = _data(start=dt.date(2038, 1, 1))                                     # 2040. 12. 31. 까지 — 연도로는 넘지 않음
    assert edge.term_notes() == []
    edge.patents[0].application_date = dt.date(2020, 9, 24)                     # 출원일을 알면 2040. 9. 24.
    [n] = edge.term_notes()
    assert "2040. 9. 24." in n and "출원일 2020. 9. 24. + 20년" in n
    util = _data(patents=[PatentRow("20-2020-0001234", "", "고안")], start=dt.date(2029, 1, 1))
    [n] = util.term_notes()                                                     # 실용신안 10년 → 2030년
    assert "실용신안권" in n and "2030" in n
    assert PatentRow("", "10-2345678").expiry() == (None, False)                # 출원번호 없으면 판단하지 않음
    assert PatentRow("10-2020-0123456", application_date=dt.date(2020, 2, 29)).expiry() == (dt.date(2040, 2, 29), True)


BIB = ("<response><header><resultCode>00</resultCode></header><body><item><biblioSummaryInfoArray><biblioSummaryInfo>"
       "<applicationNumber>1020200123456</applicationNumber><applicationDate>2020.09.24</applicationDate>"
       "<originalApplicationDate>2018.03.02</originalApplicationDate><registerDate>2022.01.05</registerDate>"
       "<inventionTitle>발명</inventionTitle><registerNumber>1023456780000</registerNumber>"
       "<registerStatus>등록</registerStatus></biblioSummaryInfo></biblioSummaryInfoArray>"
       "<applicantInfoArray><applicantInfo><name>대한민국(농촌진흥청장)</name></applicantInfo></applicantInfoArray>"
       "</item></body></response>").encode()
SEARCH = ("<response><header><resultCode>00</resultCode></header><body><items>"
          "<item><applicationNumber>1020200123456</applicationNumber><applicationDate>20200924</applicationDate>"
          "<inventionTitle>토마토 재배 방법</inventionTitle><registerNumber>1023456780000</registerNumber>"
          "<registerStatus>등록</registerStatus><applicantName>대한민국(농촌진흥청장)</applicantName>"
          "<astrtCont>요약</astrtCont></item>"
          "<item><applicationNumber>1020230001111</applicationNumber><applicationDate>20230110</applicationDate>"
          "<inventionTitle>토마토 수확 장치</inventionTitle><registerNumber></registerNumber>"
          "<registerStatus>공개</registerStatus><applicantName>예시(주)</applicantName></item>"
          "</items></body><count><totalCount>57</totalCount></count></response>").encode()


def test_lookup_dates_and_search():
    from contractgen import lookup
    p = lookup.lookup_patent("10-2020-0123456", "k", opener=lambda url, params: BIB)
    assert p.application_date == dt.date(2018, 3, 2) and p.register_date == dt.date(2022, 1, 5)   # 분할출원은 원출원일
    seen = {}

    def opener(url, params):
        seen.update(params, url=url)
        return SEARCH
    found, total = lookup.search_patents("토마토", "k", "발명의 명칭", page=2, opener=opener)
    assert total == 57 and [x.application_number for x in found] == ["10-2020-0123456", "10-2023-0001111"]
    assert found[0].register_number == "10-2345678" and found[0].application_date == dt.date(2020, 9, 24)
    assert found[1].register_number == "" and found[1].status == "공개" and found[0].applicants == ["대한민국(농촌진흥청장)"]
    assert seen["inventionTitle"] == "토마토" and seen["pageNo"] == "2" and seen["url"].endswith("getAdvancedSearch")
    with pytest.raises(lookup.LookupError):
        lookup.search_patents("  ", "k")
    with pytest.raises(lookup.LookupError):
        lookup.search_patents("토마토", "")


def test_laws_urls():
    from urllib.parse import unquote
    assert unquote(laws.law_url("특허법", "제88조")) == "https://www.law.go.kr/법령/특허법/제88조"
    u = unquote(laws.law_url("국가공무원 등 직무발명의 처분ㆍ관리 및 보상 등에 관한 규정"))
    assert u == "https://www.law.go.kr/법령/국가공무원등직무발명의처분ㆍ관리및보상등에관한규정"
    assert all(name and group for group, name, _d, _a in laws.LAWS)


def test_summary_text():
    t = summary_text(_data(contract_date=dt.date(2026, 1, 2), special="특약 1"), "서식 A")
    for want in ("[서식] 서식 A", "예시(주)", "특허등록 제10-2345678호(제10-2020-0123456호)", "2026. 1. 1. ~ 2028. 12. 31. (3년간)",
                 "금 90,000원", "1,000개 × 10,000원 × 점유율 30% × 기본율 3% × 국가지분율 100% = 90,000원",
                 "2026년 1월 2일", "특약 1"):
        assert want in t, want


# ---------------------------------------------------------------- 화면
@pytest.fixture
def win(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import contractgen.contract_gui as cg
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(cg, "get_secret", lambda lib, name: "")
    import contractgen.extras_gui as eg
    monkeypatch.setattr(eg, "get_secret", lambda lib, name: "")
    d = cg.ContractDialog(Library(tmp_path / "lib"))
    yield d
    d.close()


def _fill(win, start=(2026, 1, 1)):
    from PySide6.QtCore import QDate
    win.bizno.setText("123-45-67891"); win.company.setText("예시(주)"); win.ceo.setText("홍길동"); win.address.setText("서울")
    win._add_row(win.patents, ["10-2020-0123456", "10-2345678", "발명", "대한민국", "2020-09-24"])
    win.products.setRowCount(0)
    win._add_row(win.products, ["제품", "1,000", "개", "10,000", "30", "3", "100", ""])
    win.start.setDate(QDate(*start))


def test_single_warns_and_records(win, tmp_path, monkeypatch):
    """한 건: 존속기간을 넘으면 물어보고, 만들면 만든 계약 목록에 적힌다."""
    import contractgen.contract_gui as cg
    _fill(win, start=(2039, 1, 1))
    assert win._input().patents[0].application_date == dt.date(2020, 9, 24)
    assert "존속기간을 넘어요" in win.period.text() and "2040. 9. 24." in win.period.toolTip()
    asked = []
    monkeypatch.setattr(cg.QMessageBox, "question", staticmethod(lambda *a, **k: asked.append(a[2]) or cg.QMessageBox.No))
    monkeypatch.setattr(cg.QMessageBox, "information", staticmethod(lambda *a, **k: None))
    monkeypatch.setattr(cg.QDesktopServices, "openUrl", staticmethod(lambda *a: True))
    out = tmp_path / "out.hwpx"
    monkeypatch.setattr(cg.QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(out), "")))
    win.pdf.setChecked(False)
    win._make()
    assert asked and "그래도 이대로 만들까요" in asked[0] and not out.exists()            # '아니요' → 만들지 않음
    today = dt.date.today()
    _fill_start = today.replace(year=today.year - 3) + dt.timedelta(days=30)             # 30일 뒤 끝나는 3년 계약
    from PySide6.QtCore import QDate
    win.start.setDate(QDate(_fill_start.year, _fill_start.month, _fill_start.day))
    assert "존속기간" not in win.period.text()
    win._make()
    assert out.exists()
    [rec] = ledger.load(win.lib)
    assert rec["company"] == "예시(주)" and rec["file"] == str(out) and rec["patents"] == ["10-2020-0123456"]


def test_preview(win, monkeypatch):
    import contractgen.extras_gui as eg
    _fill(win, start=(2039, 1, 1))
    shown = {}

    def fake_exec(self):
        shown.update(text=self.box.toPlainText(), notes=self.notes_box.toPlainText(), can=self.make_btn.isEnabled())
        return 0
    monkeypatch.setattr(eg.PreviewDialog, "exec", fake_exec)
    win._preview()
    assert "예시(주)" in shown["text"] and "존속기간" in shown["notes"] and shown["can"]
    win.company.clear()
    win._preview()
    assert "상호" in shown["notes"] and not shown["can"]


def test_batch_row_to_single(win, monkeypatch):
    import contractgen.contract_gui as cg
    from contractgen.contract_batch import COLUMNS, EXAMPLE, parse_rows
    win.batch_items = parse_rows([COLUMNS, [str(c) for c in EXAMPLE]])
    it = win.batch_items[0]
    win._show_batch()
    win.tabs.setCurrentIndex(1)
    win.company.setText("지울 값")
    monkeypatch.setattr(cg.QMessageBox, "question", staticmethod(lambda *a, **k: cg.QMessageBox.No))
    assert win._batch_to_single(0) is False and win.company.text() == "지울 값"
    monkeypatch.setattr(cg.QMessageBox, "question", staticmethod(lambda *a, **k: cg.QMessageBox.Yes))
    assert win._batch_to_single(0) is True and win.tabs.currentIndex() == 0
    got = win._input()
    assert (got.company, got.ceo, got.bizno, got.address) == (it.data.company, it.data.ceo, it.data.bizno, it.data.address)
    assert [p.application_number for p in got.patents] == [p.application_number for p in it.data.patents]
    assert [(p.name, p.quantity, p.price, p.share, p.gov_share) for p in got.products] == \
        [(p.name, p.quantity, p.price, p.share, p.gov_share) for p in it.data.products]
    assert got.start == it.data.start and got.years == it.data.years and got.total_royalty == it.data.total_royalty
    assert win._batch_to_single(5) is False


def test_patent_search_tab(win, monkeypatch):
    import contractgen.extras_gui as eg
    from contractgen import lookup
    tab = win.search_tab
    assert tab.number_tokens("10-2020-0123456, 10-2345678") == ["10-2020-0123456", "10-2345678"]
    assert tab.number_tokens("토마토 재배") is None and tab.number_tokens("2020") is None
    assert not tab.go.isEnabled() and "인증키" in tab.empty.text()                      # 키 없음
    monkeypatch.setattr(eg, "get_secret", lambda lib, name: "k")
    tab.apply_key_state()
    assert tab.go.isEnabled()
    found, total = lookup.search_patents("토마토", "k", opener=lambda u, p: SEARCH)
    tab._done((found, total, [], ("토마토", "전체", 1)), replace=True)
    assert tab.table.rowCount() == 2 and "57" in tab.status.text() and not tab.more.isHidden()
    assert tab.table.item(0, 6).text() == "2040. 9. 24." and tab.table.item(0, 5).text() == "2020. 9. 24."
    tab._done((found, total, [], ("토마토", "전체", 2)), replace=False)                  # 같은 결과는 다시 넣지 않는다
    assert tab.table.rowCount() == 2
    tab.table.selectRow(0)
    tab._add_to_contract()
    pats = win._input().patents
    assert [(p.application_number, p.register_number, p.application_date) for p in pats] == \
        [("10-2020-0123456", "10-2345678", dt.date(2020, 9, 24))] and win.tabs.currentIndex() == 0
    tab._add_to_contract()                                                               # 두 번 넣지 않는다
    assert len(win._input().patents) == 1 and "건너뛰었어요" in tab.status.text()
    tab._copy()
    from PySide6.QtWidgets import QApplication
    assert "토마토 재배 방법" in QApplication.clipboard().text()
    tab.reset()
    assert tab.table.rowCount() == 0 and tab.results == []


def test_status_notes():
    """조회한 등록상태가 소멸·거절 등이면 확인할 점으로 알린다 — 등록·공개·모름은 조용히."""
    d = _data(patents=[PatentRow("10-2010-0006820", "10-1234567", "끝난 발명", status="소멸"),
                       PatentRow("10-2023-0177984", "", "출원 중", status="공개"),
                       PatentRow("10-2020-0123456", "10-2345678", "발명", status="등록"), PatentRow("10-2021-0000001")])
    [n] = d.status_notes()
    assert "10-2010-0006820" in n and "'소멸'" in n and "확인하세요" in n
    assert d.check_notes()[0] == n


def test_ledger(tmp_path, monkeypatch):
    """만든 계약 목록: 같은 계약은 바꿔 적고, 최근 KEEP 건만 남기고, 입력을 되살린다."""
    lib = Library(tmp_path)
    a = ledger.add(lib, _data(start=dt.date(2024, 1, 1)), "a.hwpx", "서식", "1")
    old = ledger.add(lib, _data(company="다른(주)", bizno="222-22-22227"), "b.hwpx")
    assert a["end"] == "2026-12-31" and a["royalty"] == 90000 and len(ledger.load(lib)) == 2
    ledger.add(lib, _data(start=dt.date(2024, 1, 1)), "a2.hwpx")                 # 같은 계약을 다시 만들면 바꿔 적는다
    recs = ledger.load(lib)
    assert len(recs) == 2 and [r["file"] for r in recs if r["company"] == "예시(주)"] == ["a2.hwpx"]
    rows = ledger.rows(recs)
    assert rows[0] == ledger.HEAD and len(rows) == 3 and all(len(r) == len(ledger.HEAD) for r in rows)
    assert ledger.remove(lib, [old["id"]]) == 1 and len(ledger.load(lib)) == 1
    monkeypatch.setattr(ledger, "KEEP", 3)
    for y in range(2030, 2035):
        ledger.add(lib, _data(start=dt.date(y, 1, 1)), f"{y}.hwpx")
    assert [r["file"] for r in ledger.load(lib)] == ["2032.hwpx", "2033.hwpx", "2034.hwpx"]
    src = _data(contract_date=dt.date(2026, 1, 2), special="특약 한 줄", ceo_title="대표")
    src.patents[0].application_date, src.patents[0].status = dt.date(2020, 9, 24), "등록"
    ledger.add(lib, src, "s.hwpx", "서식")
    rec = ledger.load(lib)[-1]                                       # 파일에 적혔다 읽힌 것으로
    assert ledger.has_input(rec) and ledger.to_input(rec) == src
    old = {k: v for k, v in rec.items() if k != "input"}             # 1.7.1 까지의 기록 — 목록에 있는 것만
    got = ledger.to_input(old)
    assert not ledger.has_input(old) and got.company == "예시(주)" and got.products == [] and got.address == ""
    assert got.patents[0].application_number == "10-2020-0123456" and got.patents[0].register_number == "10-2345678"
    assert ledger.to_input({"input": {"years": "x", "products": [{"quantity": None}, "bad"], "start": "어제"}}).years == 1


def test_ledger_dialog_and_laws(win, monkeypatch):
    import contractgen.contract_gui as cg
    import contractgen.extras_gui as eg
    said = []
    for mod in (cg, eg):
        monkeypatch.setattr(mod.QMessageBox, "information", staticmethod(lambda *a, **k: said.append(a[2])))
        monkeypatch.setattr(mod.QMessageBox, "question", staticmethod(lambda *a, **k: mod.QMessageBox.Yes))
    rec = ledger.add(win.lib, _data(), "a.hwpx", "", "7", today=dt.date(2026, 1, 5))
    ledger.add(win.lib, _data(company="다른(주)", bizno="222-22-22227"), "b.hwpx", today=dt.date(2026, 3, 1))
    dlg = eg.LedgerDialog(win.lib, win)
    assert dlg.table.rowCount() == 2 and dlg.table.item(0, 2).text() == "다른(주)" and "2건" in dlg.summary.text()   # 최근 것부터
    dlg._pick()                                                      # 고르지 않으면 알리기만
    assert dlg.picked is None and said
    dlg.find.setText("123-45")
    assert dlg.table.rowCount() == 1 and dlg.table.item(0, 2).text() == "예시(주)"
    dlg.table.selectRow(0)
    dlg._pick()
    assert dlg.picked["id"] == rec["id"]
    said.clear()
    assert win.load_from_ledger(dlg.picked) and not said
    got = win._input()
    assert got.company == "예시(주)" and got.address == "서울" and got.start == dt.date(2026, 1, 1) and got.years == 3
    assert got.products[0].name == "제품" and got.products[0].quantity == 1000 and got.patents[0].title == "발명"
    assert win.load_from_ledger({k: v for k, v in rec.items() if k != "input"})
    assert "예전 버전" in said[0] and win._input().company == "예시(주)"
    dlg = eg.LedgerDialog(win.lib, win)
    dlg.table.selectRow(0)
    dlg._remove()
    assert dlg.table.rowCount() == 1 and len(ledger.load(win.lib)) == 1
    opened = []
    ld = eg.LawsDialog(win, opener=opened.append)
    top = ld.tree.topLevelItem(0)
    assert top is not None and ld.tree.topLevelItemCount() >= 3


def test_status_mark_and_detail(win, monkeypatch):
    import contractgen.extras_gui as eg
    from contractgen.lookup import Patent
    dead = Patent("10-2010-0006820", "10-1234567", "끝난 발명", "소멸", ["대한민국"], dt.date(2010, 1, 22), abstract="요약 글")
    assert win.add_patents([dead, Patent("10-2020-0123456", "", "산 발명", "등록")]) == (2, 0)
    got = win._input()
    assert [p.status for p in got.patents] == ["소멸", "등록"] and len(got.status_notes()) == 1
    assert "소멸" in win.patents.item(0, 0).toolTip()
    win.patents.item(0, 0).setText("10-2010-0006821")                 # 번호를 고치면 그 상태는 버린다
    assert win._input().patents[0].status == ""
    text = eg.patent_detail_text(dead)
    assert "등록상태: 소멸 — " in text and "2030. 1. 22." in text and "요약 글" in text and "대한민국" in text
    tab = win.search_tab
    tab.results = [Patent("10-2022-0000009", "", "새 발명", "공개")]
    tab._show()
    monkeypatch.setattr(eg.PatentDetailDialog, "exec", lambda self: self._add())
    tab._detail(0)
    assert any(p.application_number == "10-2022-0000009" for p in win._input().patents)


def test_template_card_collapses_and_hides_on_search(win):
    """서식 목록은 접어 두면 고른 서식 이름만 보이고, 특허 검색 탭에서는 카드를 숨긴다. 펼침 상태는 기억한다."""
    win.resize(1366, 728)
    win.show()
    assert not win.tpl_body.isVisible() and win.tpl_current.isVisible() and "고른 서식" in win.tpl_current.text()
    assert "목록 펼치기" in win.tpl_toggle.text() and "목록 펼치기" in win.tpl_using.text()
    win.tpl_toggle.click()
    assert win.tpl_body.isVisible() and not win.tpl_current.isVisible() and win.lib.config()["tpl_open"] is True
    win.tpl_toggle.click()
    win.tabs.setCurrentWidget(win.search_tab)
    assert not win.tpl_card.isVisible()
    win.tabs.setCurrentIndex(0)
    assert win.tpl_card.isVisible()
    from PySide6.QtWidgets import QApplication
    QApplication.processEvents()
    assert win.patents.viewport().height() >= 2 * win.patents.verticalHeader().defaultSectionSize()   # 특허 두 줄은 보인다
    assert win.special.visibleRegion().boundingRect().height() > 20                                     # 특약사항 칸도


def test_dead_patent_mark_clears_when_number_changes(win):
    from contractgen.lookup import Patent
    win.add_patents([Patent("10-2010-0006820", "10-1234567", "끝난 발명", "소멸")])
    cell = win.patents.item(0, 2)
    assert cell.background().color().name() == "#fff0f0" and not win.patents.item(0, 0).icon().isNull()
    win.patents.item(0, 0).setText("10-2010-0006821")
    assert win.patents.item(0, 2).toolTip() == "" and win.patents.item(0, 0).icon().isNull()
    assert win._input().patents[0].status == ""


def test_signature_lines_widened():
    """마지막 쪽 서명란은 줄 간격을 넓혀 인장 찍을 자리를 만든다 — 본문 문단 모양은 그대로."""
    import glob, io, zipfile
    from lxml import etree
    from contractgen.contract import SIGN_GAP, SIGN_LINE, fill_contract
    for f in sorted(glob.glob("assets/contract_templates/*.hwpx")):
        out, _ = fill_contract(f, _data())
        z = zipfile.ZipFile(io.BytesIO(out))
        hdr, sec = etree.fromstring(z.read("Contents/header.xml")), etree.fromstring(z.read("Contents/section0.xml"))
        props = {x.get("id"): x for x in hdr.iter("{*}paraPr")}
        assert next(hdr.iter("{*}paraProperties")).get("itemCnt") == str(len(props))
        paras = [p for p in sec if etree.QName(p).localname == "p"]
        text = lambda p: "".join(p.itertext())                                       # noqa: E731
        head = next(k for k, p in enumerate(paras) if text(p).lstrip().startswith("농 진 원"))
        last = max(k for k, p in enumerate(paras) if text(p).rstrip().endswith("(인)"))
        for p in paras[head:last + 1]:
            assert {int(e.get("value")) for e in props[p.get("paraPrIDRef")].iter("{*}lineSpacing")} == {SIGN_LINE}, f
        for p in (paras[head], next(p for p in paras[head:] if text(p).lstrip().startswith("실시권자"))):
            assert {int(e.get("value")) for e in props[p.get("paraPrIDRef")].iter() if etree.QName(e).localname == "prev"} == {SIGN_GAP}
        body = next(p for p in paras if "제1조" in text(p))
        assert all(int(e.get("value")) < SIGN_LINE for e in props[body.get("paraPrIDRef")].iter("{*}lineSpacing"))


def test_open_kipris_page(win, monkeypatch):
    """검색 결과의 [상세보기]·상세 창의 단추는 KIPRIS 누리집의 그 특허를 연다."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    import contractgen.extras_gui as eg
    from contractgen.lookup import Patent, kipris_page
    assert kipris_page("10-2010-0006820") == "https://doi.org/10.8080/1020100006820" and kipris_page("10-1234567") == ""
    opened, said, details = [], [], []
    monkeypatch.setattr(eg.QDesktopServices, "openUrl", staticmethod(lambda u: opened.append(u.toString()) or True))
    monkeypatch.setattr(eg.QMessageBox, "information", staticmethod(lambda *a, **k: said.append(a[2])))
    monkeypatch.setattr(eg.PatentDetailDialog, "exec", lambda self: details.append(self))
    tab = win.search_tab
    p = Patent("10-2010-0006820", "10-1234567", "발명", "등록", ["대한민국"])
    tab.results = [p, Patent("", "10-7654321", "번호 없음", "등록")]
    tab._show()
    win.tabs.setCurrentWidget(tab)
    win.resize(1536, 800)
    win.show()

    def click(row, col, fn=QTest.mouseClick):
        fn(tab.table.viewport(), Qt.LeftButton, Qt.NoModifier, tab.table.visualItemRect(tab.table.item(row, col)).center())
    click(0, 2)
    assert not opened
    click(0, tab.LINK)
    assert opened == ["https://doi.org/10.8080/1020100006820"]
    click(1, tab.LINK)
    assert len(opened) == 1 and said
    tab.table.doubleClicked.emit(tab.table.model().index(0, tab.LINK))
    assert not details
    tab.table.doubleClicked.emit(tab.table.model().index(0, 2))
    details[0].kipris_btn.click()
    assert len(details) == 1 and len(opened) == 2
    assert len(tab._rows([p])[0]) == len(tab._rows([p])[1]) == len(tab.COLS)      # 복사·엑셀에는 넣지 않는다
