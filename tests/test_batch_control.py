"""일괄 만들기 중지·다시 만들기·오른쪽 클릭 메뉴, 겹친 특허, 긴 실시기간."""
import datetime as dt
import time

import pytest

from contractgen.contract import ContractInput, PatentRow, Product
from contractgen.contract_batch import STOPPED, BatchItem, run_batch
from contractgen.store import Library


def _data(company="가"):
    return ContractInput(company=company, ceo="홍", bizno="123-45-67891", address="서울",
                         patents=[PatentRow("10-2020-0123456", "10-1234567", "딸기")], start=dt.date(2026, 1, 1),
                         products=[Product("x", 10, "개", 1000, 30, 3, 100)])


def test_stop_keeps_finished_ones(tmp_path):
    from pathlib import Path
    tpl = str(next(Path("assets/contract_templates").glob("*국가직무*.hwpx")))
    items = [BatchItem(str(i), data=_data()) for i in range(3)]
    done = []
    report = run_batch(items, {"t": tpl}, "t", tmp_path, progress=lambda k, n, key: done.append(k), stop=lambda: bool(done))
    assert [i.ok for i in items] == [True, False, False] and items[2].notes == [STOPPED]
    assert report.exists() and len(list(tmp_path.glob("*.hwpx"))) == 1


def test_same_patent_twice_and_long_term():
    d = _data()
    assert not d.twice_notes()
    d.patents.append(PatentRow("1020200123456", "", "딸기"))
    assert len(d.twice_notes()) == 1 and d.twice_notes()[0] in d.check_notes()
    d.patents[1] = PatentRow("10-2021-0000001", "1012345670000", "딸기")
    assert len(d.twice_notes()) == 1
    d.years = 2026
    assert any("2,026년" in p for p in d.problems())
    d.years = 9999
    assert d.end is None and not d.term_notes()


@pytest.fixture
def win(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import contractgen.contract_gui as cg
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(cg, "get_secret", lambda lib, name: "")
    monkeypatch.setattr(cg.QMessageBox, "information", lambda *a: said.append(a[1] + a[2]))
    monkeypatch.setattr(cg.QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()))
    monkeypatch.setattr(cg.QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path / "out"))
    said, opened = [], []
    (tmp_path / "out").mkdir()
    d = cg.ContractDialog(Library(tmp_path / "lib"))
    yield app, cg, d, said, opened
    d.close()


def _load(d, tmp_path, n):
    from contractgen.contract_batch import EXAMPLE, COLUMNS
    from contractgen.xlsx import write_xlsx
    rows = [COLUMNS]
    for i in range(n):
        r = list(EXAMPLE)
        r[0], r[9] = str(i + 1), "딸기"
        rows.append(r)
    p = tmp_path / "b.xlsx"
    p.write_bytes(write_xlsx({"계약": rows}))
    d._load_xlsx(str(p))


def _finish(app, d):
    end = time.time() + 20
    while d.batch_timer.isActive() and time.time() < end:
        app.processEvents()
        time.sleep(0.01)
    assert not d.batch_timer.isActive()


def test_gui_stop_menu_and_rerun(win, tmp_path, monkeypatch):
    app, cg, d, said, opened = win
    _load(d, tmp_path, 3)
    real = cg.run_batch

    def run(items, *a, progress=None, **k):
        def step(i, n, key):
            progress(i, n, key)
            d._batch_stop = True                                         # 첫 계약을 만드는 중에 [중지]
            items[0].data.ceo = "조회로 바뀐 값"
        return real(items, *a, progress=step, **k)
    monkeypatch.setattr(cg, "run_batch", run)
    d._run_batch()
    assert not d.batch_stop.isHidden()
    _finish(app, d)
    assert d.batch_stop.isHidden() and "2건 남음" in said[-1] and [i.ok for i in d.batch_items] == [True, False, False]
    acts = {a.text(): a for a in d._batch_menu(0).actions()}
    acts["만든 계약서 열기"].trigger()
    assert opened[-1].endswith(".hwpx")
    acts = {a.text(): a for a in d._batch_menu(2).actions()}
    assert not acts["만든 계약서 열기"].isEnabled()
    acts["확인할 점 복사"].trigger()
    assert STOPPED in app.clipboard().text()
    monkeypatch.setattr(cg, "run_batch", real)
    d._run_batch()                                                       # 다시 만들면 끝까지, 엑셀 값에서 새로
    _finish(app, d)
    assert all(i.ok for i in d.batch_items) and d.batch_items[0].data.ceo == "홍길동" and "다 만들었어요" in said[-1]


def test_save_name_without_bad_characters(win, tmp_path, monkeypatch):
    app, cg, d, said, opened = win
    asked = []
    monkeypatch.setattr(cg.QFileDialog, "getSaveFileName", lambda p, t, name, f: asked.append(name) or ("", ""))
    d._load_input(_data('A/B:"C" 주식회사'))
    d._make(confirmed=True)
    from pathlib import Path
    assert Path(asked[0]).name == "통상실시권_실시계약서_A B C 주식회사.hwpx"


def test_empty_address_is_told_and_bad_base_rate_stays_bad(win):
    from contractgen.contract import NO_ADDRESS
    app, cg, d, said, opened = win
    x = _data()
    assert NO_ADDRESS not in x.check_notes()
    x.address, x.products[0].base_rate = " ", 0                          # 엑셀에서 읽지 못한 기본율
    assert NO_ADDRESS in x.check_notes()
    d._load_input(x)
    assert any("기본율" in p for p in d._input().problems())             # 3% 로 바뀌지 않는다
