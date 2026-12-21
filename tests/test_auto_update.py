"""자동 업데이트: 켤 때 새 버전을 뒤에서 받아 두고, 다음에 켤 때 설치한다."""
import time
from pathlib import Path

import pytest

from contractgen import updater
from contractgen.store import Library


def _fake_new(work: Path, exe="앱.exe") -> Path:
    new = work / "new" / "app"
    (new / "_internal").mkdir(parents=True)
    (new / exe).write_bytes(b"exe")
    return new


def test_staged_and_apply_once(tmp_path):
    lib = Library(tmp_path / "lib")
    assert updater.apply_staged(lib, "1.0.0", exe_name="앱.exe", target=tmp_path / "app") == ""   # 받아 둔 것 없음
    work = updater.stage_work(lib)
    assert work == Path(lib.home) / updater.STAGE_DIR and work.is_dir()
    new = _fake_new(work)
    updater.save_staged(lib, "2.0.0", work, new)
    assert updater.staged(lib, "1.0.0", exe_name="앱.exe") == ("2.0.0", work, new)
    calls = []
    v = updater.apply_staged(lib, "1.0.0", popen=lambda cmd, **kw: calls.append(cmd),
                             target=tmp_path / "app", exe_name="앱.exe")
    assert v == "2.0.0" and len(calls) == 1 and (work / "update.ps1").is_file()
    assert lib.config()["pending_update"] == "2.0.0" and lib.config()["staged_update"] == {}
    script = (work / "update.ps1").read_text(encoding="utf-8-sig")
    assert updater.MARKER in script                                 # 새 버전이 켜졌는지 확인하고, 안 되면 되돌린다
    assert updater.apply_staged(lib, "1.0.0", popen=lambda *a, **k: calls.append(1),
                                target=tmp_path / "app", exe_name="앱.exe") == "" and len(calls) == 1   # 한 번만


def test_staged_dropped_when_stale_or_disabled(tmp_path):
    lib = Library(tmp_path / "lib")
    work = updater.stage_work(lib)
    new = _fake_new(work)
    updater.save_staged(lib, "2.0.0", work, new)
    assert updater.staged(lib, "2.0.0", exe_name="앱.exe") is None            # 이미 그 버전 → 치운다
    assert not work.exists() and lib.config()["staged_update"] == {}

    work = updater.stage_work(lib)
    new = _fake_new(work)
    updater.save_staged(lib, "2.0.0", work, new)
    (new / "앱.exe").unlink()
    assert updater.staged(lib, "1.0.0", exe_name="앱.exe") is None            # 파일이 없어졌으면 치운다

    work = updater.stage_work(lib)
    new = _fake_new(work)
    updater.save_staged(lib, "2.0.0", work, new)
    lib.set_config(auto_update=False)
    calls = []
    assert updater.apply_staged(lib, "1.0.0", popen=lambda *a, **k: calls.append(1),
                                target=tmp_path / "app", exe_name="앱.exe") == ""
    assert calls == [] and not work.exists()                                   # 끄면 받아 둔 것은 버린다


def _pump(app, sec):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def test_gui_auto_download_then_ready(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import contractgen.contract_gui as cg
    app = QApplication.instance() or QApplication([])
    lib = Library(tmp_path / "lib")
    rel = updater.Release("9.9.9", "https://example/a.zip", size=10)
    monkeypatch.setattr(updater, "check", lambda *a, **k: rel)
    monkeypatch.setattr(updater, "can_self_update", lambda *a, **k: True)
    gate = {"go": False}
    exe = Path(updater.sys.executable).name

    def fake_prepare(r, progress=None, opener=None, work=None, stage=None):
        while not gate["go"]:
            time.sleep(0.02)
        new = work / "new" / "app"
        (new / "_internal").mkdir(parents=True)
        (new / exe).write_bytes(b"x")
        return work, new
    monkeypatch.setattr(updater, "prepare", fake_prepare)
    d = cg.ContractDialog(lib)
    d._check_update(quiet=True)
    _pump(app, 0.3)
    assert d._auto_state == "downloading" and not d.update_btn.isEnabled() and "받는 중" in d.update_btn.text()
    d._check_update(quiet=False)                                    # 받는 중에는 아무것도 하지 않는다
    gate["go"] = True
    _pump(app, 0.5)
    assert d._auto_state == "ready" and d.update_btn.isEnabled() and "9.9.9 준비됨" in d.update_btn.text()
    st = updater.staged(lib)
    assert st and st[0] == "9.9.9"

    d._set_auto_update(False)                                       # 끄면 받아 둔 것은 버리고 직접 설치로
    assert d._auto_state is None and "9.9.9 설치" in d.update_btn.text()
    assert updater.staged(lib) is None and lib.config()["auto_update"] is False
    d.close()


def test_gui_auto_off_or_fail_falls_back_to_button(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import contractgen.contract_gui as cg
    app = QApplication.instance() or QApplication([])
    lib = Library(tmp_path / "lib")
    rel = updater.Release("9.9.9", "https://example/a.zip", size=10)
    monkeypatch.setattr(updater, "check", lambda *a, **k: rel)
    monkeypatch.setattr(updater, "can_self_update", lambda *a, **k: True)
    called = []

    def bad_prepare(*a, **k):
        called.append(1)
        raise updater.UpdateError("끊김")
    monkeypatch.setattr(updater, "prepare", bad_prepare)
    d = cg.ContractDialog(lib)
    d._check_update(quiet=True)
    _pump(app, 0.4)
    assert called == [1] and d._auto_state is None and "9.9.9 설치" in d.update_btn.text()   # 조용히 버튼으로
    d.close()

    lib.set_config(auto_update=False)
    called.clear()
    d = cg.ContractDialog(lib)
    d._check_update(quiet=True)
    _pump(app, 0.3)
    assert called == [] and d._auto_state is None and "9.9.9 설치" in d.update_btn.text()
    d.close()


def test_gui_restart_now_launches_staged(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication, QMessageBox
    import contractgen.contract_gui as cg
    QApplication.instance() or QApplication([])
    lib = Library(tmp_path / "lib")
    exe = Path(updater.sys.executable).name
    work = updater.stage_work(lib)
    new = _fake_new(work, exe)
    updater.save_staged(lib, "9.9.9", work, new)
    launched, quits = [], []
    monkeypatch.setattr(updater, "launch", lambda w, n, **k: launched.append((w, n, k.get("marker"))))

    class FakeApp:
        @staticmethod
        def instance():
            return type("A", (), {"quit": staticmethod(lambda: quits.append(1))})()
    monkeypatch.setattr(cg, "QApplication", FakeApp)
    monkeypatch.setattr(cg.QTimer, "singleShot", staticmethod(lambda ms, fn: fn()))
    # '지금 다시 시작' 단추를 누른 것으로
    monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda self: next(b for b in self.buttons() if b.text() == "지금 다시 시작"))
    d = cg.ContractDialog(lib)
    d._auto_state = "ready"
    d._check_update(quiet=False)
    assert launched == [(work, new, Path(lib.home) / updater.MARKER)] and quits == [1]
    assert lib.config()["staged_update"] == {} and lib.config()["pending_update"] == "9.9.9"
    for dlg in d.findChildren(cg.UpdateDialog):
        dlg.finish()
    d.close()
