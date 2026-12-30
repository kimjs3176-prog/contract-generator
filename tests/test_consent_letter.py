"""1.15.0 공동특허 공유자에게 보내는 동의요청 공문."""
import datetime as dt
from dataclasses import replace

import pytest

from contractgen.consent_letter import agency, co_owners, fill_letter, guess_recipient, letters_for, split_holders, template
from contractgen.contract import ContractInput, PatentRow, Product
from contractgen.contract_batch import BatchItem, run_batch
from contractgen.hwpxio import HP, HwpxPackage, para_text, parse_xml
from contractgen.store import Library, resource_path
from contractgen.verify import verify

UNIV = PatentRow("10-2021-0000002", "", "포도 저장 방법", "대한민국(농촌진흥청장), 가나대학교 산학협력단")
CORP = PatentRow("10-2020-0000001", "10-2000001", "딸기 재배 방법", "대한민국(농림축산검역본부장), 주식회사 다라, Foo Co., Ltd.")
ALONE = PatentRow("10-2022-0000003", "", "감 말리는 방법", "대한민국(농촌진흥청장)")


def _data(patents, share=5.0, **kw):
    base = dict(company="주식회사 마바", ceo="김마바", bizno="123-45-67891", address="서울시 1", patents=patents,
                start=dt.date(2027, 1, 1), years=3, products=[Product("잼", 1000, "병", 10000, 30, 3, share)])
    return ContractInput(**{**base, **kw})


def _text(src):
    pkg = HwpxPackage.open(src)
    return "\n".join(para_text(p) for sp in pkg.section_paths() for p in parse_xml(pkg.files[sp]).iter(f"{{{HP}}}p"))


def test_holders():
    assert split_holders(CORP.holder) == ["대한민국(농림축산검역본부장)", "주식회사 다라", "Foo Co., Ltd."]
    assert co_owners(UNIV) == ("대한민국(농촌진흥청장)", ["가나대학교 산학협력단"])
    assert co_owners(ALONE)[1] == [] and co_owners(PatentRow(holder="주식회사 다라, 홍길동"))[1] == []
    assert agency("대한민국(관리부서:농촌진흥청장)") == "농촌진흥청"
    assert guess_recipient("가나대학교 산학협력단") == ("가나대학교총장", "귀 대학")
    assert guess_recipient("주식회사 다라") == ("주식회사 다라 대표이사", "귀 사")
    assert guess_recipient("한국식품연구원") == ("한국식품연구원장", "귀 기관") and guess_recipient("홍길동") == ("홍길동", "귀하")


def test_letter_for_application():
    (x,) = letters_for(_data([UNIV, ALONE]))
    out = fill_letter(x, {"phone": "063-000-0000", "email": "a@example.com"})
    t = _text(out)
    assert verify(out) == [] and "{{" not in t
    for s in ("가나대학교총장", "농촌진흥청 공동 출원 발명의 실시허락 동의 알림 및 회신 요청(제10-2021-0000002호)",
              "귀 대학과 농촌진흥청 공동 출원 발명에 대한", "공동소유출원 발명 동의정보", "(대표자: 김마바)", "2029. 12. 31.", "(3년)",
              "063-000-0000", "a@example.com"):
        assert s in t, s
    assert (x.state_share, x.owner_share) == ("5", "95")


def test_letter_for_registered_each_owner():
    a, b = letters_for(_data([CORP]))
    t = _text(fill_letter(a))
    assert [a.owner, b.owner] == ["주식회사 다라", "Foo Co., Ltd."] and (a.state_share, a.owner_share) == ("5", "")   # 공유자가 둘이면 모른다
    assert "농림축산검역본부 공동 소유 특허의 실시허락" in t and "제10-2000001호" in t and "출원" not in t
    assert letters_for(_data([UNIV], share=100))[0].state_share == ""                       # 100%는 공동특허의 지분이 아니다
    assert letters_for(_data([UNIV], company=""))[0].problems()


def test_template_has_no_personal_data():
    pkg = HwpxPackage.open(template())
    t = "".join("".join(parse_xml(v).itertext()) for k, v in pkg.files.items() if k.startswith("Contents/") and k.endswith("xml"))
    assert "@" not in t and "063-" not in t and len(pkg.files["Preview/PrvImage.png"]) < 200


def test_batch_makes_letters(tmp_path):
    form = next(resource_path("assets", "contract_templates").glob("04*"))
    items = [BatchItem("A", data=_data([UNIV])), BatchItem("B", data=_data([ALONE]))]
    run_batch(items, {"s": str(form)}, "s", tmp_path, report=False, letters={})
    letters = [p.name for p in tmp_path.iterdir() if "동의요청공문" in p.name]
    assert letters == ["A_동의요청공문_10-2021-0000002_가나대학교_산학협력단.hwpx"] and any(letters[0] in n for n in items[0].notes)
    assert not any("공문" in n for n in items[1].notes)
    run_batch([BatchItem("C", data=_data([UNIV]))], {"s": str(form)}, "s", tmp_path, report=False)      # 끄면 만들지 않는다
    assert not [p for p in tmp_path.iterdir() if p.name.startswith("C_동의")]


def test_dialog(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import contractgen.contract_gui as cg
    import contractgen.extras_gui as eg
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(cg, "get_secret", lambda lib, name: "")
    said, out = [], tmp_path / "out"
    out.mkdir()
    monkeypatch.setattr(eg.QMessageBox, "warning", staticmethod(lambda *a, **k: said.append(a[2])))
    monkeypatch.setattr(eg.QMessageBox, "information", staticmethod(lambda *a, **k: said.append(a[1])))
    monkeypatch.setattr(eg.QMessageBox, "question", staticmethod(lambda *a, **k: eg.QMessageBox.Yes))
    monkeypatch.setattr(eg.QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(out)))
    monkeypatch.setattr(eg.QDesktopServices, "openUrl", staticmethod(lambda *a: True))
    lib = Library(tmp_path / "lib")
    w = cg.ContractDialog(lib)
    try:
        assert w.letter_btn.isHidden()
        w._load_input(_data([replace(UNIV), replace(CORP), replace(ALONE)], share=100))
        assert not w.letter_btn.isHidden() and "2건" in w.letter_btn.text()
        dlg = eg.LettersDialog(lib, letters_for(w._input()), w)
        assert dlg.table.rowCount() == 3
        dlg.table.item(0, 4).setText("5%")
        assert dlg.table.item(0, 5).text() == "95"
        dlg.table.item(0, 2).setText("가나대학교 산학협력단장")
        for r in (1, 2):
            dlg.table.item(r, 0).setCheckState(eg.Qt.Unchecked)
        dlg.contact["phone"].setText("063-111-1111")
        dlg._make()
        assert "1건" in said[-1]
        t = _text(next(out.iterdir()))
        assert "가나대학교 산학협력단장" in t and "063-111-1111" in t and "\n95\n" in t
        assert lib.config()["letter_contact"]["phone"] == "063-111-1111"
        dlg.table.item(0, 4).setText("오")
        dlg._make()
        assert "지분율 '오'" in said[-1]
        w._reset_patents()
        assert w.letter_btn.isHidden()
    finally:
        w.close()
