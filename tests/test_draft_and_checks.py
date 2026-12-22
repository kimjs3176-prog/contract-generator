"""입력 이어서 하기, 엑셀 일괄의 특허 확인, 사업자등록번호 검증번호."""
import datetime as dt
import os

import pytest

from contractgen import draft
from contractgen.contract import ContractInput, PatentRow, bizno_ok
from contractgen.contract_batch import BatchItem, _cached, enrich
from contractgen.lookup import LookupError, Patent
from contractgen.store import Library


def test_bizno_check_digit():
    assert bizno_ok("220-81-62517") and bizno_ok("1234567891")
    assert not bizno_ok("123-45-67890") and not bizno_ok("220-81-62571") and not bizno_ok("12345")
    assert ContractInput(bizno="123-45-67890").bizno_notes() and not ContractInput(bizno="220-81-62517").bizno_notes()
    assert not ContractInput(bizno="123").bizno_notes()                   # 자릿수는 problems 가 맡는다


def _enrich(row, found):
    it = BatchItem("1", data=ContractInput(address="서울", patents=[row]))
    enrich(it, "KEY", patent_lookup=lambda *a, **k: found)
    return it


def test_batch_checks_fully_filled_patents():
    dead = Patent("10-2010-0006820", "10-1234567", "딸기 재배 장치", "소멸")
    it = _enrich(PatentRow("10-2010-0006820", "10-1234567", "딸기재배 장치", "농진원"), dead)
    assert it.notes == [] and "소멸" in it.data.check_notes()[0]           # 띄어쓰기 차이는 같은 명칭
    it = _enrich(PatentRow("10-2010-0006820", "10-7654321", "토마토 재배 장치", "농진원"), dead)
    assert len(it.notes) == 2 and "10-1234567" in it.notes[0] and "딸기 재배 장치" in it.notes[1]
    assert it.data.patents[0].title == "토마토 재배 장치"                    # 적은 값은 그대로
    it = _enrich(PatentRow("10-2010-0006820", "10-1234567-0000", "딸기 재배 장치", "농진원"), dead)
    assert it.notes == []                                                 # 등록번호 13자리 꼴도 같은 번호


def test_batch_lookup_cached_but_not_errors():
    calls = []

    def look(no, key, kind=None):
        calls.append(no)
        if no.startswith("20"):
            raise LookupError("끊김")
        return Patent(no, "", "t")
    c = _cached(look)
    c("10-2020-0000001", "K", kind="출원"), c("1020200000001", "K", kind="출원")
    assert len(calls) == 1
    for _ in range(2):
        with pytest.raises(LookupError):
            c("20-2020-0000001", "K", kind="출원")
    assert len(calls) == 3


@pytest.fixture
def gui(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import contractgen.contract_gui as cg
    QApplication.instance() or QApplication([])
    lib = Library(tmp_path / "lib")
    made = []

    def new():
        d = cg.ContractDialog(lib)
        d.start_draft()
        made.append(d)
        return d
    yield cg, lib, new
    for d in made:
        d._draft_timer.stop()
        QApplication.instance().aboutToQuit.disconnect(d.save_draft)
        d.close()


def test_draft_saved_and_restored(gui, monkeypatch):
    cg, lib, new = gui
    d = new()
    d.save_draft()
    assert draft.leftover(lib) is None                                    # 기본값뿐이면 적지 않는다
    d.company.setText("예시바이오")
    d.start_date.setText("20200101")
    d._add_row(d.patents, ["10-2020-0123456", "", "딸기 장치", "농진원", "2020-01-02"])
    d.special.setPlainText("첫 줄\n둘째 줄")
    d.save_draft()
    old = draft.path(lib, 999999)                                         # 꺼진 창이 남긴 것으로
    os.replace(draft.path(lib), old)
    want = d._draft_state()

    d2 = new()
    file, state = draft.leftover(lib)
    assert file == old
    monkeypatch.setattr(cg.QMessageBox, "question", staticmethod(lambda *a, **k: cg.QMessageBox.Yes))
    d2._offer_draft(file, state)
    got = d2._draft_state()
    assert got["input"] == want["input"] and got["start_date"] == want["start_date"]
    assert not old.exists() and draft.path(lib).exists()                  # 만들 때까지 계속 저장
    d2._reset_all(ask=False)
    d2.save_draft()
    assert draft.leftover(lib) is None                                    # 초기화하면 지운다


def test_draft_declined_or_settled(gui, monkeypatch):
    cg, lib, new = gui
    d = new()
    d.company.setText("예시바이오")
    d.save_draft()
    d._draft_settled()                                                    # 계약서를 만들었으면 지운다
    assert not draft.path(lib).exists()
    d.company.setText("예시바이오2")                                         # 그 뒤 또 고치면 다시 저장
    d.save_draft()
    assert draft.path(lib).exists()
    old = draft.path(lib, 999999)
    os.replace(draft.path(lib), old)
    monkeypatch.setattr(cg.QMessageBox, "question", staticmethod(lambda *a, **k: cg.QMessageBox.No))
    d2 = new()
    d2._offer_draft(*draft.leftover(lib))
    assert not old.exists() and not d2.company.text()


def test_draft_of_live_window_is_left_alone(tmp_path, monkeypatch):
    from contractgen import updater
    lib = Library(tmp_path / "lib")
    draft.save(lib, {"input": {"company": "가"}}, pid=77)
    (lib.home / "running-77.lock").write_text("")
    monkeypatch.setattr(updater, "other_running", lambda *a, **k: True)   # Windows 에서 열린 표식은 남는다
    assert draft.leftover(lib) is None
    (lib.home / "running-77.lock").unlink()
    assert draft.leftover(lib)[1]["input"]["company"] == "가"


def test_typo_warning_shows_at_ten_digits(gui):
    _, _, new = gui
    d = new()
    for text, bad in (("123-45-678", False), ("123-45-67890", True), ("123-45-67891", False)):
        d.bizno.setText(text)
        assert d.biz_bad.isHidden() != bad


def test_no_question_after_window_closed(gui, monkeypatch):
    """이어서 할지 묻기 전에 창을 닫으면 묻지 않는다 (보이지 않는 창의 질문이 떠서 멈추지 않게)."""
    import time
    from PySide6.QtWidgets import QApplication
    cg, lib, new = gui
    draft.save(lib, {"input": {"company": "가"}}, pid=999999)
    asked = []
    monkeypatch.setattr(cg.QMessageBox, "question", staticmethod(lambda *a, **k: asked.append(1)))
    d = new()
    d.show()
    d.close()
    end = time.time() + 1.2
    while time.time() < end:
        QApplication.instance().processEvents()
        time.sleep(0.01)
    assert asked == [] and draft.leftover(lib)                            # 다음에 켤 때 다시 묻는다
