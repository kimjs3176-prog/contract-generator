"""1.13.0 개정 양식 5종과 수의계약신청서 채우기."""
import datetime as dt
import re

import pytest

from contractgen import ledger, partners
from contractgen.contract import ContractInput, PatentRow, Product, fill_contract, summary_text, template_fields
from contractgen.contract_batch import COLUMNS, EXAMPLE, choose_template, parse_rows, run_batch, template_holder, template_kind
from contractgen.hwpxio import HH, HP, HwpxPackage, cell_paragraphs, iter_cells, local, para_text, parse_xml
from contractgen.store import Library, resource_path
from contractgen.verify import verify

FORMS = {f.stem[:2]: str(f) for f in resource_path("assets", "contract_templates").glob("*.hwpx")}
LAW = "「국가공무원 등 직무발명의 처분ㆍ관리 및 보상 등에 관한 규정」 제11조제1항"


def _data(**kw):
    base = dict(company="주식회사 가나", ceo="김가나", bizno="123-45-67891", address="서울시 1", phone="02-000-0000",
                patents=[PatentRow("10-2020-0123456", "10-2345678", "딸기")], start=dt.date(2027, 1, 1), years=3,
                products=[Product("잼", 1000, "병", 10000, 30, 3, 100)], min_royalty=500000, corp_no="110111-1234567")
    return ContractInput(**{**base, **kw})


def _roots(out):
    pkg = HwpxPackage.open(out)
    return pkg, [parse_xml(pkg.files[sp]) for sp in pkg.section_paths()]


def _cells(root):
    out = {}
    for tc in iter_cells(next(root.iter(f"{{{HP}}}tbl"))):
        a = next(e for e in tc if local(e) == "cellAddr")
        out[int(a.get("rowAddr")), int(a.get("colAddr"))] = tc
    return out


def _app(out):
    """신청서 칸 → 글 (띄어쓰기 하나로)."""
    return {k: re.sub(r"\s+", " ", " ".join(para_text(p) for p in cell_paragraphs(tc))).strip()
            for k, tc in _cells(_roots(out)[1][0]).items()}


def _body(out):
    return [para_text(p).strip() for p in _roots(out)[1][-1] if local(p) == "p"]


@pytest.mark.parametrize("no", ["01", "02", "04", "05"])
def test_application_filled(no):
    pats = [PatentRow("10-2020-0123456", "", "딸기")] if no == "04" else _data().patents
    out, missing = fill_contract(FORMS[no], _data(patents=pats, apply_date=dt.date(2026, 12, 30)))
    a = _app(out)
    assert missing == [] and verify(out) == []
    assert a[5, 2] == "성명(명칭) 주식회사 가나" and a[5, 7] == "주민등록번호(사업자등록번호) 123-45-67891"
    assert a[6, 2] == "주소 서울시 1" and a[6, 7] == "연락처 02-000-0000"
    assert a[8, 2].endswith("제 10-2020-0123456호" if no == "04" else "제 10-2345678호") and a[9, 2] == "명칭 딸기"
    assert "[√] 통상실시권" in a[10, 2] and a[10, 2].count("√") == 1
    assert a[11, 2] == ("견적 금액 무상" if no == "02" else "견적 금액 금 90,000원(금구만원)")
    assert "2027. 1. 1. ~ 2029. 12. 31.(3년간)" in a[12, 2] and "실시제품: 잼" in a[12, 2] and LAW in a[13, 2]
    assert a[15, 0] == "2026년 12월 30일" and a[16, 5].startswith("대표이사 김가나")
    assert a[25, 0] == "[ ] 동의함 [ ] 동의하지 않음"                    # 동의 여부는 신청인이 직접
    assert a[3, 2] == a[3, 3] == ""                                       # 접수일은 기관이


def test_application_blank_day_and_own_basis():
    out, _ = fill_contract(FORMS["01"], _data(basis="같은 규정 제11조제2항제1호"))
    a = _app(out)
    assert re.fullmatch(r"년 월 일", a[15, 0]) and a[13, 2] == "수의계약의 근거 같은 규정 제11조제2항제1호"


@pytest.mark.parametrize("no", ["01", "02", "04", "05"])
def test_consent_mark(no):
    for answer, want in (("", "[ ] 동의함 [ ] 동의하지 않음"), ("동의함", "[√] 동의함 [ ] 동의하지 않음"),
                         ("동의하지 않음", "[ ] 동의함 [√] 동의하지 않음")):
        out, _ = fill_contract(FORMS[no], _data(consent=answer))
        assert _app(out)[25, 0] == want and verify(out) == []


def test_consent_from_excel():
    def read(text):
        row = dict(zip(COLUMNS, map(str, EXAMPLE)))
        row["행정정보 동의"] = text
        return parse_rows([COLUMNS, [row[c] for c in COLUMNS]])[0]
    assert [read(t).data.consent for t in ("", "동의", "동의 안함", "동의하지않음")] == ["", "동의함", "동의하지 않음", "동의하지 않음"]
    it = read("글쎄")
    assert it.data.consent == "" and any("행정정보 동의" in n for n in it.notes)


def test_contract_body_and_blank_special():
    out, _ = fill_contract(FORMS["01"], _data())
    b = _body(out)
    assert "1. 특허번호: 특허 제10-2345678호(출원 제10-2020-0123456호)" in b and "2. 발명의 명칭: 딸기" in b
    assert "4. 실시제품명(또는 기술적용분야): 잼" in b and "5. 예정 실시료: 금 90,000원(금구만원)" in b
    assert any(x.startswith("가. 총판매예정수량: 1,000병(") for x in b)
    assert any(x.startswith("나. 제품의 판매단가: 10,000원/병(") for x in b) and "다. 점유율 30%, 기본율 3%, 국가지분율 100%" in b
    assert not any("〈제품" in x for x in b)
    i = next(k for k, x in enumerate(b) if x.startswith("② 특약사항"))
    assert b[i + 1:i + 3] == ["1.", "2."] and "2027년    월    일" in b
    assert not any("{{" in x for x in b)


def test_several_patents_products_and_special():
    pats = [PatentRow("10-2020-0123456", "10-2345678", "딸기"), PatentRow("20-2021-0000001", "", "상자"),
            PatentRow("10-2022-0000003", "", "셋째")]
    prods = [Product("잼", 1000, "병", 10000, 30, 3, 100), Product("청", 100, "개", 5000, 50, 3, 50)]
    out, missing = fill_contract(FORMS["01"], _data(patents=pats, products=prods, special="1. 가\n2. 나\n3. 다"))
    b, a = _body(out), _app(out)
    assert missing == []
    assert "3. 특허번호: 실용신안 출원 제20-2021-0000001호" in b and "6. 발명의 명칭: 셋째" in b
    i = next(k for k, x in enumerate(b) if x.startswith("〈제품 1〉"))
    assert b[i].startswith("〈제품 1〉 잼 — 예정 실시료: 금 90,000원") and b[i + 4].startswith("〈제품 2〉 청 —")
    i = next(k for k, x in enumerate(b) if x.startswith("② 특약사항"))
    assert b[i + 1:i + 5][:3] == ["1. 가", "2. 나", "3. 다"] and b[i + 4] != "2."
    assert a[8, 2].endswith("제 10-2345678, 20-2021-0000001, 10-2022-0000003호") and a[9, 2] == "명칭 딸기 외 2건"


def test_official_look_is_kept():
    """개정 표준 양식은 '하나로 맞추기'를 켜도 본문 문단·글자 모양이 그대로다."""
    a, b = (_roots(fill_contract(FORMS["01"], _data(), unify=u)[0]) for u in (True, False))
    assert a[0].files["Contents/header.xml"] == b[0].files["Contents/header.xml"]


def test_long_values_shrink_to_fit():
    long = "전북특별자치도 익산시 왕궁면 국가식품클러스터로 100길 25, 식품벤처센터 F동 304호 (예시빌딩)"
    out, missing = fill_contract(FORMS["01"], _data(address=long))
    pkg, roots = _roots(out)
    hdr = parse_xml(pkg.files["Contents/header.xml"])
    size = {c.get("id"): int(c.get("height")) for c in hdr.iter(f"{{{HH}}}charPr")}
    runs = [r for r in _cells(roots[0])[6, 2].iter(f"{{{HP}}}run") if "".join(r.itertext()).strip()]
    assert missing == [] and size[runs[0].get("charPrIDRef")] == 1000 and 600 <= size[runs[-1].get("charPrIDRef")] < 1000
    assert len(size) == int(next(hdr.iter(f"{{{HH}}}charProperties")).get("itemCnt"))
    _, missing = fill_contract(FORMS["01"], _data(address=long * 4))
    assert any("한 쪽에" in m for m in missing)


def test_free_and_exclusive_need_no_amounts():
    data = _data(products=[Product("잼")])
    assert data.problems() and data.problems(template_fields(FORMS["02"])) == []
    assert data.problems(template_fields(FORMS["03"]))                      # 전용은 비율이 필요하다
    data.products = [Product("잼", share=30, gov_share=100)]
    assert data.problems(template_fields(FORMS["03"])) == [] and data.problems(template_fields(FORMS["01"]))
    b = _body(fill_contract(FORMS["03"], data)[0])
    assert "5. 최소실시료: 금 500,000원(금오십만원)" in b and "6. 실시료율: 점유율 30% × 기본율 3% × 국가지분율 100%" in b
    assert "[실시료] 무상" in summary_text(data, "", template_fields(FORMS["02"]))
    assert "최소실시료] 금 500,000원" in summary_text(data, "", template_fields(FORMS["03"]))


def test_animal_quarantine_corp_no():
    assert "[법인등록번호: 110111-1234567]" in _body(fill_contract(FORMS["05"], _data())[0])
    assert any("(법인인 경우)" in x for x in _body(fill_contract(FORMS["05"], _data(corp_no=""))[0]))


def test_auto_choice_never_picks_free_or_exclusive():
    from pathlib import Path
    tpls = {Path(f).stem: f for f in sorted(FORMS.values())}
    by = {n[:2]: n for n in tpls}
    assert {k: template_kind(f) for k, f in FORMS.items()} == {"01": "등록", "02": "등록", "03": "등록", "04": "출원", "05": "등록"}
    assert template_holder(by["05"]) == "농림축산검역본부" and template_holder(by["01"]) == template_holder(by["04"]) == ""
    assert choose_template(tpls, "등록", ["대한민국(농촌진흥청장)"], 1)[0] == by["01"]
    assert choose_template(tpls, "등록", ["대한민국(산림청장)"], 2)[0] == by["01"]
    assert choose_template(tpls, "등록", ["대한민국(농림축산검역본부장)"], 2, by["01"])[0] == by["05"]
    assert choose_template(tpls, "출원", [], 1, by["01"])[0] == by["04"]
    for no in ("02", "03"):
        assert choose_template(tpls, "출원", ["대한민국(농촌진흥청장)"], 1, by[no]) == (by[no], "")


def test_old_builtin_names_still_work(tmp_path):
    pytest.importorskip("PySide6")
    import contractgen.contract_gui as cg
    lib = Library(tmp_path)
    old = "검역본부_계약서_제품갯수 단일"
    lib.set_config(builtin_names={old: "우리 검역"})
    al = cg.template_aliases(lib)
    assert al[old] == al["우리 검역"] == FORMS["05"] and set(cg.OLD_BUILTIN.values()) <= {t["stem"] for t in cg.templates(lib)}


def test_excel_new_columns_and_old_excel(tmp_path):
    row = dict(zip(COLUMNS, map(str, EXAMPLE)))
    row.update({"서식": "무상", "발명의 명칭": "딸기", "연락처": "1012345678", "법인등록번호": "110111-1234567", "신청일": "2026-12-30",
                "수의계약의 근거": "근거", "최소실시료(원)": "1,000원"})
    [it] = parse_rows([COLUMNS, [row[c] for c in COLUMNS]])
    d = it.data
    assert (d.phone, d.corp_no, d.apply_date, d.basis, d.min_royalty) == \
        ("010-1234-5678", "110111-1234567", dt.date(2026, 12, 30), "근거", 1000)
    assert parse_rows([COLUMNS[:23], [str(x) for x in EXAMPLE[:23]]])[0].data.phone == ""
    d.products = [Product("잼")]
    run_batch([it], {"무상": FORMS["02"]}, "무상", tmp_path)
    assert it.ok and it.royalty_for_display == 0


def test_saved_with_ledger_and_partners(tmp_path):
    lib = Library(tmp_path)
    d = _data(apply_date=dt.date(2026, 12, 30), basis="근거", consent="동의하지 않음")
    rec = ledger.add(lib, d, royalty=0)
    assert rec["royalty"] == 0 and ledger.to_input(rec) == d
    partners.remember(lib, d.bizno, company=d.company, phone=d.phone, corp_no=d.corp_no)
    empty = ContractInput(bizno=d.bizno)
    partners.fill(lib, empty)
    assert empty.phone == d.phone and empty.corp_no == d.corp_no
    other = Library(tmp_path / "b")
    partners.import_rows(other, partners.rows(partners.records(lib)))
    assert partners.get(other, d.bizno)["phone"] == d.phone and partners.get(other, d.bizno)["corp_no"] == d.corp_no


def test_gui_roundtrip_and_reset(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import contractgen.contract_gui as cg
    from contractgen.lookup import Business
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(cg, "get_secret", lambda lib, name: "K")
    w = cg.ContractDialog(Library(tmp_path / "lib"))
    d = _data(apply_date=dt.date(2026, 12, 30), basis="근거", consent="동의함")
    w._load_input(d, "검역본부_계약서_제품갯수 단일")
    assert w._input() == d and w._selected_template()["path"] == FORMS["05"]
    w._reset_all(ask=False)
    e = w._input()
    assert (e.phone, e.corp_no, e.apply_date, e.basis, e.min_royalty, e.consent) == ("", "", None, "", 0, "")
    found = {"1": Business(bizno="123-45-67891", name="가", source="fsc", extra=[("법인등록번호", "110111-0000001"), ("전화", "02-1")]),
             "2": Business(bizno="222-22-22227", name="나", source="fsc")}
    monkeypatch.setattr(cg, "lookup_business", lambda no, *a, **k: found[no[0]])
    monkeypatch.setattr(w, "_run", lambda fn, done, *a, **k: done(fn()))
    monkeypatch.setattr(w, "_auto_check_ceo", lambda *a: None)
    w.bizno.setText("123-45-67891")
    w._lookup_business()
    assert (w.phone.text(), w.corp_no.text()) == ("02-1", "110111-0000001")
    w.bizno.setText("222-22-22227")
    w._lookup_business()                                                    # 앞 회사의 값이 남지 않는다
    assert (w.phone.text(), w.corp_no.text()) == ("", "")
    w.close()


@pytest.mark.parametrize("no,solid,dash", [("01", 3, 2), ("02", 3, 0), ("03", 1, 2), ("04", 3, 2), ("05", 3, 2)])
def test_seal_boxes(no, solid, dash):
    """기업이 날인할 자리에 주황 네모칸 — 계약할 때 찍는 곳은 실선, 나중에 제출할 서식은 점선. 농진원 자리엔 없다."""
    out, _ = fill_contract(FORMS[no], _data(company="농업회사법인 주식회사 아주긴이름의예시바이오테크놀로지"))
    pkg, roots = _roots(out)
    head = parse_xml(pkg.files["Contents/header.xml"])
    kinds = {b.get("id"): b.find(f"{{{HH}}}leftBorder") for b in head.iter(f"{{{HH}}}borderFill")}
    box = {c.get("id"): kinds[c.get("borderFillIDRef")].get("type") for c in head.iter(f"{{{HH}}}charPr")
           if c.get("borderFillIDRef") in kinds and kinds[c.get("borderFillIDRef")].get("color") == "#F28C28"}
    got = []
    for root in roots:
        for r in root.iter(f"{{{HP}}}run"):
            if r.get("charPrIDRef") in box and "".join(r.itertext()):
                assert "".join(r.itertext()) in ("(인)", "(서명 또는 인)")
                assert not para_text(r.getparent()).startswith("농진원")
                got.append(box[r.get("charPrIDRef")])
    assert (got.count("SOLID"), got.count("DASH")) == (solid, dash)
