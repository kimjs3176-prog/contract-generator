"""계약 특허 칸의 발명의 명칭 검색, 서식 두 번 눌러 열기."""
import time
from pathlib import Path

import pytest

from contractgen import lookup
from contractgen.store import Library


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


def _wait(app, cond, sec=5):
    end = time.time() + sec
    while time.time() < end and not cond():
        app.processEvents()
        time.sleep(0.01)
    assert cond()


def test_title_or_number(win):
    _, _, d = win
    assert d._is_title("딸기 재배 장치") and d._is_title("2-메틸 화합물")
    assert not d._is_title("10-2020-0123456") and not d._is_title("제10-2345678호") and not d._is_title("12345")
    d.pat_kind.setCurrentIndex(1)
    assert not d._is_title("딸기")
    d.pat_kind.setCurrentIndex(3)
    assert d._is_title("12345")


def test_title_search_picks_into_contract(win, monkeypatch):
    app, _, d = win
    from contractgen import extras_gui
    pats = [lookup.Patent(application_number=f"10-2020-000000{i}", register_number="", title=f"딸기 장치 {i}",
                          status=st) for i, st in ((1, "등록"), (2, "소멸"), (3, "공개"))]
    asked = []

    def fake(text, key, field="전체", page=1, **k):
        asked.append((text, key, field, page))
        return (pats[:2] if page == 1 else pats[2:]), 3
    monkeypatch.setattr(lookup, "search_patents", fake)

    def run(dlg):
        assert not dlg.more.isHidden() and not dlg.ok.isEnabled()
        dlg._more()
        _wait(app, lambda: dlg.table.rowCount() == 3)
        assert dlg.more.isHidden()
        dlg.table.selectAll()
        dlg._take()
        return dlg.result()
    monkeypatch.setattr(extras_gui.PatentPickDialog, "exec", run)
    d.pat_no.setText("딸기 장치")
    d._lookup_patent()
    _wait(app, lambda: "3건을 넣었어요" in d.pat_status.text())
    assert asked == [("딸기 장치", "KEY", "발명의 명칭", 1), ("딸기 장치", "KEY", "발명의 명칭", 2)]
    titles = {d._cell(d.patents, r, 2) for r in range(d.patents.rowCount())}
    assert titles == {p.title for p in pats}
    assert "⚠ 딸기 장치 2" in d.pat_status.text() and d.pat_no.text() == ""


def test_template_double_click_opens_file(win, monkeypatch, tmp_path):
    _, cg, d = win
    opened = []
    monkeypatch.setattr(cg.QDesktopServices, "openUrl", lambda u: opened.append(Path(u.toLocalFile())))
    d.tpl_list.cellDoubleClicked.emit(0, 0)
    src = Path(d._tpl_rows[0]["path"])
    assert len(opened) == 1 and opened[0] != src and opened[0].read_bytes() == src.read_bytes()   # 기본 서식은 복사본
    mine = tmp_path / "내 서식.hwpx"
    mine.write_bytes(src.read_bytes())
    d._tpl_rows = [{"name": "내 서식", "path": str(mine)}]
    assert Path(d._open_template_file(0)) == mine and opened[-1] == mine
    assert not d.tpl_list.editTriggers() & cg.QAbstractItemView.DoubleClicked


def test_template_context_menu_and_duplicate(win):
    _, _, d = win
    names = lambda r: [a.text() for a in d._template_menu(r).actions() if a.text()]
    assert names(-1) == ["서식 추가…"]
    assert names(0) == ["열기", "이름 바꾸기", "서식 목록에 복사", "다른 이름으로 저장…", "서식 추가…"]
    n, src = len(d._tpl_rows), Path(d._tpl_rows[0]["path"])
    base = d._tpl_rows[0]["name"]
    a, b = Path(d._duplicate_template(0)), Path(d._duplicate_template(0))
    assert a != b and a.read_bytes() == b.read_bytes() == src.read_bytes()
    assert a.parent == Path(d.lib.home) / "서식"
    assert [t["name"] for t in d._tpl_rows[n:]] == [f"{base} 복사본", f"{base} 복사본 (2)"]
    assert d.tpl_list.currentRow() == n + 1                          # 새 서식이 골라져 이름을 고치는 상태
    assert {"파일 이름 바꾸기", "파일이 있는 폴더 열기", "목록에서 빼기"} <= set(names(n))
    c = Path(d._duplicate_template(n))                               # 등록한 서식은 같은 폴더에
    assert c.parent == a.parent and c.exists()
