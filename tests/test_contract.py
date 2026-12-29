"""기술이전계약서 생성기 시험: 기본 서식 채우기·엑셀 일괄·조회·특약·PDF·인증키.

    python -m pytest -q
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from contractgen.store import Library
from contractgen.verify import verify

ROOT = Path(__file__).resolve().parent.parent
TPL = ROOT / "tests" / "forms"          # 1.12.1 까지의 기본 서식 — 직접 등록해 쓰는 사람이 있어 계속 채워져야 한다
FORMS = {"many": str(TPL / "검역본부_계약서_제품갯수 여러개.hwpx"), "single": str(TPL / "검역본부_계약서_제품갯수 단일.hwpx"),
         "para": str(TPL / "“국가직무발명특허권”의 통상실시권 실시계약서(회사명).hwpx"),
         "pending": str(TPL / "“출원 중 직무발명”의 통상실시권 실시계약서(회사명).hwpx")}


def _text(data: bytes) -> list[str]:
    import io
    import re
    import zipfile
    x = zipfile.ZipFile(io.BytesIO(data)).read("Contents/section0.xml").decode()
    return [re.sub(r"\s+", " ", ln).strip() for ln in re.sub(r"<[^>]+>", "", re.sub(r"</hp:p>", "\n", x)).split("\n")
            if ln.strip()]


def _input(**kw):
    import datetime as dt
    from contractgen.contract import ContractInput, PatentRow, Product
    base = dict(company="주식회사 예시바이오", ceo="홍길동", ceo_title="대표이사", bizno="123-45-67891",
                address="세종특별자치시 예시로 1", patents=[PatentRow("10-2020-0123456", "10-2345678", "예시 발명")],
                start=dt.date(2026, 1, 1), years=3, products=[Product("제품1", 1000, "개", 10000, 30, 3, 100)],
                contract_date=dt.date(2026, 1, 2))
    base.update(kw)
    return ContractInput(**base)


@pytest.mark.parametrize("kind", ["many", "single", "para", "pending"])
def test_fill_builtin_forms(kind):
    """기본 서식 4종: 서문·제1조·제2조·서명란·계약일이 빈 자리 없이 채워지고 한글에서 열 수 있다."""
    from contractgen.contract import PatentRow, fill_contract
    pats = [PatentRow("10-2020-0123456", "", "예시 발명")] if kind == "pending" else None
    data = _input(**({"patents": pats} if pats else {}))
    out, missing = fill_contract(FORMS[kind], data)
    assert missing == [] and verify(out) == []
    text = " ".join(_text(out))
    assert "주식회사 예시바이오" in text and "홍길동" in text and "123-45-67891" in text and "예시 발명" in text
    assert "2026. 1. 1." in text and "2028. 12. 31." in text and "(3년간)" in text
    assert "90,000원" in text and "구만원" in text and "2026년 1월 2일" in text
    assert "000000" not in text.split("제3조")[0]                          # 서문~제2조에 자리표시가 남지 않음


def test_many_products_table_amounts():
    """여러 개 서식: 제품마다 예정 실시료, 합계는 총예정실시료."""
    from contractgen.contract import Product, fill_contract
    prods = [Product("제품A", 1000, "개", 10000, 30, 3, 100), Product("제품B", 500, "병", 8000, 20, 3, 50)]
    out, missing = fill_contract(FORMS["many"], _input(products=prods))
    text = " ".join(_text(out))
    assert missing == [] and "금 102,000원" in text.replace("금102,000원", "금 102,000원")
    assert "제품A" in text and "제품B" in text and "500병" in text


def test_patent_and_business_lookup():
    from contractgen.lookup import LookupError, lookup_business, lookup_patent, number_kind
    assert number_kind("10-2020-0123456") == "출원" and number_kind("10-2345678") == "등록"
    calls = []
    detail = ("<response><header><resultCode>00</resultCode><resultMsg>NORMAL SERVICE.</resultMsg></header><body><item>"
              "<biblioSummaryInfoArray><biblioSummaryInfo><applicationNumber>1020200123456</applicationNumber>"
              "<inventionTitle>병원균 진단 키트</inventionTitle><registerNumber>1023456780000</registerNumber>"
              "<registerStatus>등록</registerStatus></biblioSummaryInfo></biblioSummaryInfoArray>"
              "<applicantInfoArray><applicantInfo><name>대한민국(농촌진흥청장)</name></applicantInfo></applicantInfoArray>"
              "</item></body></response>").encode()
    search = ("<response><header><resultCode>00</resultCode></header><body><items><item>"
              "<applicationNumber>1020200123456</applicationNumber></item></items></body></response>").encode()

    def fake(url, params):
        calls.append((url.rsplit("/", 1)[-1], params))
        return search if url.endswith("getAdvancedSearch") else detail
    p = lookup_patent("10-2345678", "KEY", opener=fake)
    assert (p.application_number, p.register_number, p.title, p.status) == \
        ("10-2020-0123456", "10-2345678", "병원균 진단 키트", "등록")
    assert calls[0] == ("getAdvancedSearch", {"registerNumber": "1023456780000", "ServiceKey": "KEY", "patent": "true",
                                              "utility": "true", "numOfRows": "5", "pageNo": "1"})
    assert p.number_text() == "특허등록 제10-2345678호(제10-2020-0123456호)"
    bad = b"<response><header><resultCode>30</resultCode><resultMsg>SERVICE KEY IS NOT REGISTERED</resultMsg></header></response>"
    with pytest.raises(LookupError):
        lookup_patent("10-2020-0123456", "KEY", opener=lambda u, p: bad)
    with pytest.raises(LookupError):
        lookup_patent("10-2020-0123456", "")

    def post(url, params, body):
        assert body == {"b_no": ["1234567891"]}
        return json.dumps({"data": [{"b_no": "1234567891", "b_stt": "계속사업자", "b_stt_cd": "01",
                                     "tax_type": "부가가치세 일반과세자"}]}).encode()

    def get(url, params):
        rows = [{"bzno": "1234567891", "corpNm": "주식회사 그린바이오", "enpRprFnm": "홍길동", "enpBsadr": "전주시 덕진구",
                 "fssCorpChgDtm": "20240101"},
                {"bzno": "1234567891", "corpNm": "주식회사 그린바이오", "enpRprFnm": "김새대표", "enpBsadr": "전주시 완산구",
                 "fssCorpChgDtm": "20260301"}]
        return json.dumps({"response": {"body": {"items": {"item": rows}}}}).encode()
    b = lookup_business("123-45-67891", "KEY", get=get, post=post)
    assert (b.bizno, b.name, b.ceo, b.address, b.status) == ("123-45-67891", "주식회사 그린바이오", "김새대표",
                                                            "전주시 완산구", "계속사업자")
    assert b.notes == ["개업일자를 넣으면 대표자가 현행인지 국세청으로 확인할 수 있어요."]
    closed = lambda u, p, bd: json.dumps({"data": [{"b_stt": "폐업자", "b_stt_cd": "03"}]}).encode()
    empty = lambda u, p: json.dumps({"response": {"body": {"items": ""}}}).encode()
    b = lookup_business("1234567891", "KEY", get=empty, post=closed)
    assert any("폐업" in n for n in b.notes) and any("직접 입력" in n for n in b.notes)


def test_contract_batch_from_excel(tmp_path):
    from contractgen.contract_batch import COLUMNS, parse_rows, run_batch, template_xlsx
    from contractgen.xlsx import read_sheets, write_xlsx
    sheets = dict(read_sheets(template_xlsx(["표 양식", "문단 양식"])))
    assert sheets["계약"][0] == COLUMNS and ["문단 양식"] in sheets["작성 방법"]
    rows = [COLUMNS,
            ["A-1", "표 양식", "주식회사 가", "김가", "대표이사", "1234567891", "서울시 1", "10-2020-0123456", "10-2345678",
             "키트", "2026. 1. 1.", "3", "", "제품1", "1,000", "개", "10000", "30", "3", "100"],
            ["A-1", "", "", "", "", "", "", "10-2021-0000009", "", "두번째 특허", "", "", "", "제품2", "500", "병", "8000", "20", "", "50"],
            ["B-1", "", "다농업", "박다", "대표", "345-67-89013", "대구시 3", "1020220000002", "", "", "46023", "1", "",
             "제품4", "2000", "kg", "3000", "40", "3", "100"],
            ["C-1", "없는 양식", "주식회사 마", "정마", "", "567-89-01230", "부산", "10-2024-0000004", "", "x", "2026-01-01",
             "1", "", "제품9", "1", "개", "1", "1", "3", "1"]]
    items = parse_rows(rows)
    assert [i.key for i in items] == ["A-1", "B-1", "C-1"]
    a = items[0].data
    assert len(a.patents) == 2 and len(a.products) == 2 and a.products[1].base_rate == 3.0 and a.years == 3
    assert items[1].data.start.isoformat() == "2026-01-01" and items[1].data.ceo_title == "대표"
    from contractgen.lookup import Patent
    looked = []

    def fake_patent(no, key, kind=None):
        looked.append((no, kind))
        return Patent("10-2022-0000002", "10-3000000", "친환경 비료", "등록")
    tpls = {"표 양식": FORMS["many"], "문단 양식": FORMS["para"]}
    report = run_batch(items, tpls, "문단 양식", tmp_path / "out", kipris_key="K", patent_lookup=fake_patent)
    assert [i.ok for i in items] == [True, True, False] and "없는 양식" in " ".join(items[2].notes)
    assert ("1020220000002", "출원") in looked and items[1].data.patents[0].title == "친환경 비료"
    assert items[1].data.patents[0].application_number == "10-2022-0000002"
    res = dict(read_sheets(report.read_bytes()))["결과"]
    assert res[0][0] == "계약번호" and [r[5] for r in res[1:]] == ["만듦", "만듦", "못 만듦"]
    for it in items[:2]:
        assert verify((tmp_path / "out" / it.output).read_bytes()) == []


def test_builtin_contract_templates(tmp_path):
    """기본 서식: 들어 있으면 모두 목록에 나오고, 같은 입력으로 빈 자리 없이 채워진다. 남은 실제 값이 없어야 한다."""
    import datetime as dt
    import re
    from contractgen.contract import ContractInput, PatentRow, Product, fill_contract
    from contractgen.contract_gui import builtin_templates, templates
    from contractgen.hwpxio import HwpxPackage, local, para_text, parse_xml
    built = builtin_templates()
    if not built:
        pytest.skip("기본 계약서 서식이 없음")
    lib = Library(tmp_path / "lib")
    assert [t["name"] for t in templates(lib)][:len(built)] == [t["name"] for t in built]
    data = ContractInput(company="주식회사 가", ceo="김가", bizno="123-45-67891", address="서울시 1",
                         patents=[PatentRow("10-2020-0123456", "", "키트")], start=dt.date(2026, 1, 1), years=1,
                         products=[Product("제품1", 10, "개", 1000, 10, 3, 100)])
    data.phone, data.min_royalty = "063-000-0000", 1000
    assert len(built) == 5
    for t in built:
        out, missing = fill_contract(t["path"], data)
        assert missing == [] and verify(out) == [], t["name"]
        pkg = HwpxPackage.open(t["path"])
        text = " ".join(para_text(p) for sp in pkg.section_paths() for p in parse_xml(pkg.files[sp]).iter(
            "{http://www.hancom.co.kr/hwpml/2011/paragraph}p"))
        assert not re.search(r"[1-9]\d{0,2},\d{3},\d{3}원|20\d{2}\.\s*[1-9]\d?\.\s*[1-9]\d?\.\s*~", text), t["name"]   # 실제 금액·날짜 없음


def test_keys_are_set_by_user_only(tmp_path, monkeypatch):
    """인증키는 사용자가 넣은 키 → 환경변수 순. 프로그램(배포 파일)에 들어 있는 키는 없다."""
    from contractgen import keystore
    from contractgen.store import Library
    import contractgen
    monkeypatch.setattr(keystore, "_store", lambda: None)
    monkeypatch.delenv("KIPRIS_API_KEY", raising=False)
    monkeypatch.delenv("DATAGOKR_API_KEY", raising=False)
    lib = Library(tmp_path / "home")
    assert keystore.get_secret(lib, "kipris") is None and keystore.secret_source(lib, "kipris") == ""
    monkeypatch.setenv("KIPRIS_API_KEY", "from-env")
    assert keystore.get_secret(lib, "kipris") == "from-env" and keystore.secret_source(lib, "kipris") == "환경변수"
    keystore.set_secret(lib, "kipris", "typed")
    assert keystore.get_secret(lib, "kipris") == "typed" and keystore.secret_source(lib, "kipris") == "직접 넣은 키"
    keystore.set_secret(lib, "kipris", "")                     # 지우면 환경변수로
    assert keystore.get_secret(lib, "kipris") == "from-env"
    pkg = Path(contractgen.__file__).parent                     # 키를 넣던 모듈·도구가 남아 있지 않다
    assert not (pkg / "embedded_keys.py").exists() and not (pkg / "_build_keys.py").exists()
    assert not (pkg.parent / "tools" / "embed_keys.py").exists()


def test_contract_pdf_option(tmp_path):
    """PDF: 한글이 없는 곳(이 시험 환경)에서는 꺼져 있고, 일괄 만들기는 PDF 를 만든 HWPX 마다 하나씩 만든다."""
    import datetime as dt
    from contractgen import pdf_export
    from contractgen.contract import ContractInput, PatentRow, Product
    from contractgen.contract_batch import BatchItem, run_batch
    from contractgen.contract_gui import builtin_templates
    import sys
    if sys.platform != "win32":
        assert pdf_export.available() is False
    built = builtin_templates()
    if not built:
        pytest.skip("기본 계약서 서식이 없음")
    calls = []

    class FakePdf:
        def __enter__(self):
            calls.append("open")
            return self

        def convert(self, src, dst):
            assert Path(src).exists()
            Path(dst).write_bytes(b"%PDF-1.7")
            calls.append(Path(dst).name)
            return Path(dst)

        def __exit__(self, *a):
            calls.append("quit")
            return False
    items = []
    for i in range(2):
        it = BatchItem(f"2026-00{i}")
        it.data = ContractInput(company=f"주식회사 가{i}", ceo="김가", bizno="123-45-67891", address="서울시 1",
                                patents=[PatentRow("10-2020-0123456", "", "키트")], start=dt.date(2026, 1, 1), years=1,
                                products=[Product("제품1", 10, "개", 1000, 10, 3, 100)])
        items.append(it)
    run_batch(items, {t["name"]: t["path"] for t in built}, built[0]["name"], tmp_path, pdf=True, pdf_maker=FakePdf())
    assert calls[0] == "open" and calls[-1] == "quit" and calls.count("open") == 1      # 한글은 한 번만 띄운다
    assert all(it.ok and ".pdf" in it.output for it in items)
    assert len(list(tmp_path.glob("*.pdf"))) == 2


def test_builtin_many_products_beyond_template(tmp_path):
    """제품 여러 개 서식: 서식에 있는 묶음 수(3)보다 많은 제품도 〈제품 n〉 묶음을 늘려 채운다."""
    import datetime as dt
    import io
    import re
    import zipfile
    from contractgen.contract import ContractInput, PatentRow, Product, fill_contract
    data = ContractInput(company="주식회사 가", ceo="김가", bizno="123-45-67891", address="서울시 1",
                         patents=[PatentRow("10-2020-0123456", "", "키트")], start=dt.date(2026, 1, 1), years=2,
                         products=[Product(f"제품{i}", 10, "개", 1000, 10, 3, 100) for i in range(1, 6)])
    out, missing = fill_contract(FORMS["many"], data)
    assert missing == []
    xml = zipfile.ZipFile(io.BytesIO(out)).read("Contents/section0.xml").decode()
    text = re.sub(r"<[^>]+>", "", xml)
    assert all(f"제품 {i}〉" in text or f"제품{i}〉" in text for i in range(1, 6))
    assert all(f"제품{i}" in text for i in range(1, 6))


def test_contract_special_terms(tmp_path):
    """특약사항: 비우면 '없음' 그대로, 한 줄은 '없음' 자리에, 여러 줄은 줄마다 문단. 엑셀 '특약사항' 칸도 읽는다."""
    import datetime as dt
    import io
    import re
    import zipfile
    from contractgen.contract import ContractInput, PatentRow, Product, fill_contract
    from contractgen.contract_batch import COLUMNS, parse_rows
    built = [{"name": k, "path": f} for k, f in FORMS.items()]

    def lines(out):
        x = zipfile.ZipFile(io.BytesIO(out)).read("Contents/section0.xml").decode()
        return [ln.strip() for ln in re.sub(r"<[^>]+>", "", re.sub(r"</hp:p>", "\n", x)).split("\n") if ln.strip()]
    base = dict(company="주식회사 가", ceo="김가", bizno="123-45-67891", address="서울시 1",
                patents=[PatentRow("10-2020-0123456", "", "키트")], start=dt.date(2026, 1, 1), years=1,
                products=[Product("제품1", 10, "개", 1000, 10, 3, 100)])
    for t in built:
        out, missing = fill_contract(t["path"], ContractInput(**base))
        assert missing == [] and any(re.search(r"\(특약사항\)\s*\(?없음", ln) for ln in lines(out)), t["name"]
        out, missing = fill_contract(t["path"], ContractInput(**base, special="1. 기술지도 1회\n2. 분할 납부"))
        L = lines(out)
        i = next(k for k, ln in enumerate(L) if "(특약사항)" in ln)
        assert missing == [] and re.search(r"\(특약사항\) 1\. 기술지도 1회$", L[i]) and L[i + 1] == "2. 분할 납부", t["name"]
        assert "없음" not in L[i]
    row = ["2026-001", "", "주식회사 가", "김가", "", "123-45-67891", "서울", "10-2020-0123456", "", "키트",
           "2026. 1. 1.", "1", "", "제품", "10", "개", "1000", "10", "3", "100", "기술지도 1회", "", ""]
    assert parse_rows([COLUMNS[:len(row)], row])[0].data.special == "기술지도 1회"


def test_business_lookup_ignores_stale_name_hint():
    """상호 칸에 앞서 조회한 다른 회사 이름이 남아 있어도 새 번호로 조회된다."""
    import json
    from contractgen.lookup import lookup_business

    def post(url, params, body):
        return json.dumps({"data": [{"b_stt": "계속사업자", "b_stt_cd": "01"}]}).encode()

    def get(url, params):
        rows = [] if params.get("corpNm") else [{"bzno": "2222222227", "corpNm": "주식회사 둘째", "enpRprFnm": "이대표",
                                                   "enpBsadr": "서울시"}]
        return json.dumps({"response": {"body": {"items": {"item": rows}}}}).encode()
    b = lookup_business("222-22-22227", "KEY", "주식회사 첫째", get=get, post=post)
    assert b.name == "주식회사 둘째" and b.ceo == "이대표"


def _user_template(tmp_path):
    """기본 서식을 바탕으로 {{자리표시}} 를 적은 '사용자 서식'을 만든다 (문단 2줄 묶음 + 표 한 줄)."""
    import copy
    from contractgen.hwpxio import HP, HwpxPackage, cell_paragraphs, iter_cells, local, parse_xml, run_texts, set_t, \
        tables_in, to_bytes
    pkg = HwpxPackage.open(FORMS["many"])
    sp = pkg.section_paths()[0]
    root = parse_xml(pkg.files[sp])
    paras = [p for p in root if local(p) == "p" and run_texts(p) and not tables_in(p)]
    lines = ["계약자 {{상호}} (대표 {{ 대표자 }}, {{사업자등록번호}})", "○ {{특허번호}}", "○ 명칭: {{발명의 명칭}}",
             "기간 {{실시기간}} 총 {{총예정실시료}} {{모르는자리}}"]
    for p, text in zip(paras, lines):
        ts = run_texts(p)
        set_t(ts[0], text)
        for t in ts[1:]:
            set_t(t, "")
    for p in paras[len(lines):]:                       # 나머지 본문 문단은 비워 문구 채우기와 섞이지 않게
        for t in run_texts(p):
            set_t(t, "")
    tbl = next(t for p in root if local(p) == "p" for t in tables_in(p))
    tc = next(iter_cells(tbl))
    set_t(run_texts(cell_paragraphs(tc)[0])[0], "{{제품명}}: {{예정실시료숫자}}원")
    pkg.files[sp] = to_bytes(root)
    out = tmp_path / "user.hwpx"
    out.write_bytes(pkg.to_bytes())
    return out


def test_user_template_placeholders(tmp_path):
    """사용자 서식: {{자리표시}} 로 채우고 특허·제품 자리는 수만큼 되풀이, 모르는 이름은 알려 준다."""
    from contractgen.contract import PatentRow, Product, fill_contract, template_report
    tpl = _user_template(tmp_path)
    data = _input(patents=[PatentRow("10-2020-0123456", "10-2345678", "첫 발명"), PatentRow("10-2021-0000001", "", "둘째 발명")],
                  products=[Product("제품A", 1000, "개", 10000, 30, 3, 100), Product("제품B", 500, "병", 8000, 20, 3, 50)])
    out, missing = fill_contract(str(tpl), data)
    text = "\n".join(_text(out))
    assert "계약자 주식회사 예시바이오 (대표 홍길동, 123-45-67891)" in text
    assert "명칭: 첫 발명" in text and "명칭: 둘째 발명" in text and "특허출원 제10-2021-0000001호" in text
    assert "2026. 1. 1. ~ 2028. 12. 31.(3년간)" in text and "금 102,000원" in text
    assert "제품A: 90,000원" in text and "제품B: 12,000원" in text
    assert "{{" not in text.replace("{{모르는자리}}", "")
    assert len(missing) == 1 and "모르는자리" in missing[0]
    assert verify(out) == []
    assert template_report(str(tpl), data)[0] == "자리표시"
    assert template_report(FORMS["many"], data) == ("자리표시", [])       # 기본 서식도 자리표시 서식


def test_rename_templates(tmp_path):
    """서식 이름 바꾸기: 기본 서식은 바꾼 이름을 설정에 남기고(원래 이름으로도 찾음), 직접 등록한 서식은 실제 파일 이름도 바꾼다."""
    import shutil
    from contractgen.contract_gui import builtin_templates, rename_template, rename_template_file, template_aliases, \
        templates
    built = builtin_templates()
    if not built:
        pytest.skip("기본 계약서 서식이 없음")
    lib = Library(tmp_path / "lib")
    first = templates(lib)[0]
    rename_template(lib, first, "  우리 기관 서식  ")
    assert templates(lib)[0]["name"] == "우리 기관 서식" and templates(lib)[0]["builtin"]
    assert template_aliases(lib)[first["stem"]] == first["path"]            # 예전 엑셀의 원래 이름도 된다
    with pytest.raises(ValueError):
        rename_template(lib, templates(lib)[1], "우리 기관 서식")              # 겹치는 이름
    rename_template(lib, templates(lib)[0], "")                              # 비우면 원래 이름
    assert templates(lib)[0]["name"] == first["stem"]

    src = tmp_path / "내 서식.hwpx"
    shutil.copy(built[0]["path"], src)
    lib.set_config(contract_templates=[{"name": "내 서식", "path": str(src)}])
    mine = templates(lib)[-1]
    rename_template(lib, mine, "새 이름")
    mine = templates(lib)[-1]
    new = rename_template_file(lib, mine, "바꾼 파일.hwpx")
    assert Path(new).name == "바꾼 파일.hwpx" and Path(new).exists() and not src.exists()
    assert templates(lib)[-1] == {"name": "새 이름", "path": new}
    with pytest.raises(ValueError):
        rename_template_file(lib, templates(lib)[-1], "a/b")
    with pytest.raises(ValueError):
        rename_template_file(lib, templates(lib)[0], "x")                    # 기본 서식 파일은 그대로


def test_enter_does_not_open_key_dialog(tmp_path, monkeypatch):
    """입력칸에서 Enter 를 눌러도 창의 기본 버튼([인증키 설정…])이 눌리지 않는다. 사업자번호 칸은 Enter 로 조회한다."""
    pytest.importorskip("PySide6")
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    import contractgen.contract_gui as cg
    app = QApplication.instance() or QApplication([])
    opened = []
    monkeypatch.setattr(cg.KeyDialog, "exec", lambda self: opened.append(1) or 0)
    monkeypatch.setattr(cg, "get_secret", lambda lib, name: "KEY")           # 인증키가 있는 상태
    looked = []
    d = cg.ContractDialog(Library(tmp_path / "lib"))
    monkeypatch.setattr(d, "_lookup_business", lambda: looked.append("biz"))
    monkeypatch.setattr(d, "_lookup_patent", lambda: looked.append("pat"))
    d.pat_no.returnPressed.disconnect()
    d.pat_no.returnPressed.connect(lambda: looked.append("pat"))
    d._apply_key_state()
    d.show()
    for edit, text in ((d.bizno, "1234567891"), (d.pat_no, "10-2345678"), (d.company, "가"), (d.ceo, "나")):
        edit.setFocus()
        edit.setText(text)
        QTest.keyClick(edit, Qt.Key_Return)
        QTest.keyClick(edit, Qt.Key_Enter)
        app.processEvents()
    assert opened == [], "Enter 로 인증키 설정 창이 열렸습니다"
    assert looked.count("biz") == 2 and looked.count("pat") == 2
    d.close()


def test_template_selected_in_list_is_used(tmp_path, monkeypatch):
    """계약서는 서식 목록에서 고른 서식으로 만든다 ('쓸 서식' 칸 없음). 고른 서식은 다시 열어도 기억한다."""
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import contractgen.contract_gui as cg
    app = QApplication.instance() or QApplication([])
    lib = Library(tmp_path / "lib")
    d = cg.ContractDialog(lib)
    assert not hasattr(d, "tpl_pick")
    d.tpl_list.selectRow(2)
    app.processEvents()
    want = cg.templates(lib)[2]
    assert d._selected_template()["path"] == want["path"]
    assert want["name"] in d.tpl_using.text() and want["name"] in d.batch_using.text()
    d2 = cg.ContractDialog(lib)                                     # 다시 열어도 같은 서식
    assert d2._selected_template()["path"] == want["path"] and d2.tpl_list.currentRow() == 2
    used = []
    monkeypatch.setattr(cg, "fill_contract", lambda path, data, unify=True: used.append(path) or (_ for _ in ()).throw(RuntimeError("stop")))
    monkeypatch.setattr(cg.QMessageBox, "warning", staticmethod(lambda *a, **k: None))
    d2._input = lambda: _input(contract_date=None)
    d2._make()
    assert used == [want["path"]]


def test_batch_picks_template_by_patent_kind(tmp_path):
    """엑셀 일괄: '서식' 칸이 빈 계약은 특허 종류에 맞춰 서식을 고른다 — 출원 중이면 출원 중 서식, 등록이면 등록 서식.
    '서식' 칸에 적은 서식은 그대로, 자동 선택을 끄면 기본 서식 그대로. 조회로 등록번호를 찾은 뒤 판단한다."""
    from contractgen.contract_batch import COLUMNS, EXAMPLE, parse_rows, run_batch, template_kind
    from contractgen.lookup import Patent
    tpls = {Path(f).stem: f for f in FORMS.values()}
    reg_name, pend_name = Path(FORMS["many"]).stem, Path(FORMS["pending"]).stem
    assert template_kind(FORMS["many"]) == "등록" and template_kind(FORMS["pending"]) == "출원"

    def row(key, app, reg, tpl=""):
        r = [str(c) for c in EXAMPLE]
        r[0], r[1], r[7], r[8], r[9] = key, tpl, app, reg, "발명"
        return r
    rows = [COLUMNS, row("A", "10-2020-0000001", ""),                 # 출원 중 → 출원 중 서식
            row("B", "10-2020-0000002", "10-2345678"),                # 등록 → 기본(등록) 서식 그대로
            row("C", "10-2020-0000003", "", reg_name),                # 서식 칸에 적음 → 그대로
            row("D", "10-2020-0000004", "")]                          # 조회로 등록번호를 찾음 → 등록 서식
    items = parse_rows(rows)

    def lookup(no, key, kind=None):
        return Patent(application_number=no, register_number="10-9999999" if no.endswith("4") else "",
                      title="발명", status="등록" if no.endswith("4") else "공개")
    run_batch(items, tpls, reg_name, tmp_path, kipris_key="K", auto_kind=True, patent_lookup=lookup)
    used = {it.key: (it.used_template, bool(it.auto_reason), it.ok) for it in items}
    assert used == {"A": (pend_name, True, True), "B": (reg_name, False, True),
                    "C": (reg_name, False, True), "D": (reg_name, False, True)}
    items = parse_rows(rows)                                           # 기본 서식이 출원 중 서식이면 등록 특허는 등록 서식으로
    run_batch(items, tpls, pend_name, tmp_path / "2", auto_kind=True)
    assert items[0].used_template == pend_name and not items[0].auto_reason
    assert template_kind(tpls[items[1].used_template]) == "등록" and items[1].auto_reason
    items = parse_rows(rows)                                           # 자동 선택을 끄면 기본 서식 그대로
    run_batch(items, tpls, reg_name, tmp_path / "3", auto_kind=False)
    assert items[0].used_template == reg_name


@pytest.mark.parametrize("kind", ["single", "many"])
def test_quarantine_forms_signature_lines(kind):
    """검역본부 서식: 마지막 쪽 실시권자는 회사명 / 사업자등록번호 / 주소 / 대표자 줄로 나뉜다."""
    from contractgen.contract import fill_contract
    out, missing = fill_contract(FORMS[kind], _input())
    L = _text(out)
    i = next(k for k, ln in enumerate(L) if ln.startswith("실시권자 :"))
    assert missing == [] and L[i:i + 4] == ["실시권자 : 주식회사 예시바이오", "[사업자등록번호 : 123-45-67891]",
                                            "세종특별자치시 예시로 1", "대표이사 홍길동 (인)"]


def test_validate_business_request_and_result():
    """국세청 진위확인: 사업자번호·대표자·개업일자(+상호는 둘째 건)로 보내고, 일치·불일치·상호 불일치를 가린다."""
    import json
    from contractgen.lookup import LookupError, start_date_digits, validate_business
    assert start_date_digits("2019. 3. 5.") == start_date_digits("2019-03-05") == start_date_digits("20190305") == "20190305"
    sent = []

    def post(answers):
        def _post(url, params, body):
            sent.append((url, body))
            return json.dumps({"status_code": "OK", "data": [
                {"valid": a, "status": {"b_stt": "계속사업자"}} for a in answers]}).encode()
        return _post
    v = validate_business("123-45-67891", "KEY", "홍길동", "2019. 3. 5.", "그린상회", post=post(["01", "01"]))
    url, body = sent[-1]
    assert url.endswith("/validate") and body == {"businesses": [
        {"b_no": "1234567891", "start_dt": "20190305", "p_nm": "홍길동"},
        {"b_no": "1234567891", "start_dt": "20190305", "p_nm": "홍길동", "b_nm": "그린상회"}]}
    assert v.valid and v.name_ok and "일치" in v.message and v.status == "계속사업자"
    v = validate_business("1234567891", "KEY", "홍길동", "20190305", "다른상회", post=post(["01", "02"]))
    assert v.valid and v.name_ok is False and "상호" in v.message
    v = validate_business("1234567891", "KEY", "김철수", "20190305", post=post(["02"]))
    assert not v.valid and v.name_ok is None and "맞지 않" in v.message
    for bad in (("123", "홍길동", "20190305"), ("1234567891", "", "20190305"), ("1234567891", "홍길동", "언젠가")):
        with pytest.raises(LookupError):
            validate_business(bad[0], "KEY", bad[1], bad[2], post=post(["01"]))


def test_partners_records(tmp_path):
    """거래처 기록: 남기고(빈 값은 예전 값 유지), 사업자번호로 찾고, 빈 칸만 채운다."""
    from contractgen import partners
    from contractgen.contract import ContractInput
    lib = Library(tmp_path / "lib")
    assert partners.remember(lib, "123-45-67891", company="그린상회", ceo="홍길동", ceo_title="대표",
                             address="전주시", start_date="2019. 3. 5.")
    assert not partners.remember(lib, "123", company="x") and not partners.remember(lib, "1112233332", company="")
    partners.remember(lib, "1234567891", company="그린상회", ceo="", address="전주시 덕진구")
    rec = partners.get(lib, "1234567891")
    assert rec["ceo"] == "홍길동" and rec["address"] == "전주시 덕진구" and rec["bizno"] == "123-45-67891"
    assert "그린상회" in [r["company"] for r in partners.search(lib, "company", "그린")]
    d = ContractInput(bizno="123-45-67891", ceo="직접 적은 대표")
    assert partners.fill(lib, d) == ["상호", "주소"] and d.ceo == "직접 적은 대표" and d.company == "그린상회"
    partners.forget(lib, "123-45-67891")
    assert partners.get(lib, "1234567891") is None


def test_batch_uses_partner_records_and_validation(tmp_path):
    """엑셀 일괄: 빈 상호·대표자·주소는 거래처 기록으로, 개업일자가 있으면 진위확인, 만든 사업자는 기록에 남긴다."""
    from contractgen import partners
    from contractgen.contract_batch import COLUMNS, EXAMPLE, parse_rows, run_batch
    from contractgen.lookup import Validation
    lib = Library(tmp_path / "lib")
    partners.remember(lib, "111-22-33332", company="개인 그린상회", ceo="홍길동", ceo_title="대표", address="전주시")

    def row(key, bizno, company="", start=""):
        r = [str(c) for c in EXAMPLE]
        r[0], r[2], r[3], r[5], r[6], r[9], r[COLUMNS.index("개업일자")] = key, company, "", bizno, "", "발명", start
        return r
    rows = [COLUMNS, row("A", "111-22-33332"), row("B", "444-55-66667", "새회사", "2020. 1. 1.")]
    rows[2][3], rows[2][6] = "김새", "서울"
    items = parse_rows(rows)
    calls = []

    def validate(bizno, key, ceo, start, company=""):
        calls.append((bizno, ceo, start))
        return Validation(valid=False, message="국세청 자료와 맞지 않아요")
    tpls = {Path(FORMS["many"]).stem: FORMS["many"]}
    import json
    status_calls = []

    def status_post(url, params, body):                    # 국세청 상태조회: 모든 계약을 한 번에, B 는 폐업
        status_calls.append(body["b_no"])
        return json.dumps({"data": [{"b_no": "1112233332", "b_stt": "계속사업자", "b_stt_cd": "01"},
                                    {"b_no": "4445566667", "b_stt": "폐업자", "b_stt_cd": "03",
                                     "end_dt": "20250310"}]}).encode()
    run_batch(items, tpls, Path(FORMS["many"]).stem, tmp_path / "out", data_key="K", partners_lib=lib, validate=validate,
              status_post=status_post)
    a, b = items
    assert status_calls == [["1112233332", "4445566667"]]
    assert any("폐업자" in n and "2025. 3. 10." in n for n in b.notes) and not any("폐업" in n for n in a.notes)
    assert a.ok and a.data.company == "개인 그린상회" and a.data.ceo == "홍길동" and any("거래처 기록" in n for n in a.notes)
    assert calls == [("444-55-66667", "김새", "2020. 1. 1.")]                    # 개업일자가 있는 계약만
    assert b.ok and any("진위확인" in n for n in b.notes)
    assert partners.get(lib, "444-55-66667")["start_date"] == "2020. 1. 1."      # 만든 사업자는 기록에 남는다


def test_gui_fills_from_partner_records(tmp_path, monkeypatch):
    """화면: 사업자번호를 넣으면 거래처 기록으로 채우고, 조회에서 못 찾은 개인사업자도 기록으로 채운다."""
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import contractgen.contract_gui as cg
    from contractgen import partners
    from contractgen.lookup import Business
    app = QApplication.instance() or QApplication([])
    lib = Library(tmp_path / "lib")
    partners.remember(lib, "111-22-33332", company="개인 그린상회", ceo="홍길동", ceo_title="대표", address="전주시",
                      start_date="2019. 3. 5.")
    d = cg.ContractDialog(lib)
    d.bizno.setText("1112233332")
    d._bizno_done()
    assert (d.company.text(), d.ceo.text(), d.ceo_title.currentText(), d.address.text(), d.start_date.text()) == \
        ("개인 그린상회", "홍길동", "대표", "전주시", "2019. 3. 5.")
    d.company.setText("내가 고친 이름")                                     # 직접 고친 값은 다시 덮지 않는다
    d._bizno_done()
    assert d.company.text() == "내가 고친 이름"
    monkeypatch.setattr(d, "_run", lambda fn, done, btn, fail=None: done(fn()))
    monkeypatch.setattr(cg, "lookup_business", lambda no, key, hint="", **kw: Business(bizno="111-22-33332", status="계속사업자",
                                                                        notes=["기업기본정보에 없는 사업자입니다. 직접 입력하세요."]))
    d._lookup_business()
    assert d.company.text() == "개인 그린상회" and "거래처 기록" in d.biz_status.text()
    d._reset_business()
    d.company.setText("개인 그린상회")
    d._suggest_partners("company", "그린")                                  # 일부만 적어 찾은 곳을 고르면
    d._partner_chosen(d._partner_search["company"].model().index(0, 0))
    app.processEvents()
    assert d.bizno.text() == "111-22-33332" and d.ceo.text() == "홍길동"


def test_updater_release_check_and_extract(tmp_path):
    """업데이트: 버전 비교, 최신 릴리스 읽기, zip 풀어 새 프로그램 폴더 찾기, 교체 스크립트."""
    import io
    import json
    import zipfile
    from contractgen import updater
    assert updater.parse_version("v1.10.0") > updater.parse_version("1.9.9") and updater.parse_version("1.4") == (1, 4, 0)
    assert updater.is_newer("v1.5.0", "1.4.0") and not updater.is_newer("1.4.0", "1.4.0")
    rel_json = {"tag_name": "v9.0.0", "body": "고친 점", "html_url": "https://example/r",
                "assets": [{"name": "other.zip", "browser_download_url": "x"},
                           {"name": updater.ASSET, "browser_download_url": "https://example/a.zip", "size": 3}]}
    rel = updater.check(fetch=lambda url: json.dumps(rel_json).encode())
    assert (rel.version, rel.url, rel.size, rel.notes) == ("9.0.0", "https://example/a.zip", 3, "고친 점")
    assert updater.check(fetch=lambda url: json.dumps(dict(rel_json, tag_name="v0.0.1")).encode()) is None
    with pytest.raises(updater.UpdateError):
        updater.latest_release(fetch=lambda url: json.dumps(dict(rel_json, assets=[])).encode())

    buf = io.BytesIO()                                              # 배포 zip 꼴: 맨 위에 한글 폴더
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("기술이전계약서 생성기/기술이전계약서 생성기.exe", b"MZ")
        z.writestr("기술이전계약서 생성기/_internal/base_library.zip", b"x")
    zp = tmp_path / "a.zip"
    zp.write_bytes(buf.getvalue())

    class Resp(io.BytesIO):
        headers = {"Content-Length": str(len(buf.getvalue()))}
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
    got = []
    out = updater.download(updater.Release("9.0.0", "https://example/a.zip", size=len(buf.getvalue())), tmp_path / "dl",
                           progress=lambda g, t: got.append((g, t)), opener=lambda req, timeout: Resp(buf.getvalue()))
    assert out.read_bytes() == buf.getvalue() and got[-1] == (len(buf.getvalue()),) * 2
    new_dir = updater.extract(out, tmp_path / "new", "기술이전계약서 생성기.exe")
    assert new_dir.name == "기술이전계약서 생성기" and (new_dir / "_internal").is_dir()

    bad = tmp_path / "bad.zip"                                      # zip 밖으로 나가는 경로는 막는다
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("../evil.txt", b"x")
    with pytest.raises(updater.UpdateError):
        updater.extract(bad, tmp_path / "x", "a.exe")

    target = Path("C:/Program Files/O'Brien 앱")                     # 작은따옴표는 '' 로 (경로 꼴은 운영체제 따라)
    ps = updater.script(4321, new_dir, target, "앱.exe", tmp_path)
    assert "$appPid = 4321" in ps and "'" + str(target).replace("'", "''") + "'" in ps
    assert ".old" in ps and ".new" in ps and "Restore-Old" in ps and "Start-Process" in ps
    assert "$marker = ''" in ps                                       # 표식을 안 주면 켜짐 확인은 건너뛴다
    assert str(tmp_path / "ok") in updater.script(1, new_dir, target, "앱.exe", tmp_path, marker=tmp_path / "ok")
    assert updater.install_dir() is None and not updater.can_self_update()     # 소스로 실행 중


def test_check_key(monkeypatch):
    """[키 확인]: 공공데이터포털 키는 상태조회로, KIPRIS 키는 특허 조회로 한 번 불러 본다."""
    import json
    import contractgen.contract_gui as cg
    from contractgen.lookup import LookupError
    ok = lambda url, params, body: json.dumps({"data": [{"b_no": "1234567891"}]}).encode()
    nps_ok = lambda url, params: json.dumps({"response": {"body": {"items": ""}}}).encode()
    assert "✔" in cg.check_key("datagokr", "K", post=ok, get=nps_ok) and "국민연금 사업장 조회도 돼요" in cg.check_key(
        "datagokr", "K", post=ok, get=nps_ok)

    def nps_denied(url, params):
        raise LookupError("인증키가 올바르지 않거나 이 서비스에 활용신청이 되어 있지 않습니다.")
    msg = cg.check_key("datagokr", "K", post=ok, get=nps_denied)              # 국민연금만 안 되면 안내만
    assert "✔" in msg and "국민연금공단_국민연금 가입 사업장 내역" in msg

    def denied(url, params, body):
        raise LookupError("인증키가 올바르지 않거나 이 서비스에 활용신청이 되어 있지 않습니다.")
    with pytest.raises(LookupError):
        cg.check_key("datagokr", "K", post=denied)
    monkeypatch.setattr(cg, "lookup_patent", lambda no, key, opener=None: (_ for _ in ()).throw(LookupError("찾지 못했습니다")))
    assert "✔" in cg.check_key("kipris", "K")                       # 키는 되고 번호만 없음
    monkeypatch.setattr(cg, "lookup_patent", lambda no, key, opener=None: (_ for _ in ()).throw(
        LookupError("KIPRIS 인증키가 올바르지 않거나 사용 기간이 지났습니다.")))
    with pytest.raises(LookupError):
        cg.check_key("kipris", "K")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 의 PowerShell 로만 돈다 (CI windows-latest)")
def test_updater_script_replaces_files_on_windows(tmp_path):
    """교체 스크립트: 프로그램이 끝나면 새 파일로 바꾸고(예전 _internal 은 지움), 다시 실행한다 — 한글 경로에서도."""
    import shutil
    import subprocess
    from contractgen import updater
    exe_src = Path(shutil.which("hostname") or r"C:\\Windows\\System32\\HOSTNAME.EXE")
    target, new_dir, work = tmp_path / "설치 폴더", tmp_path / "work" / "새 버전", tmp_path / "work"
    for d, marker in ((target, "old.txt"), (new_dir, "new.txt")):
        (d / "_internal").mkdir(parents=True)
        (d / "_internal" / marker).write_text("x", encoding="utf-8")
        shutil.copy(exe_src, d / "기술이전계약서 생성기.exe")
    done = subprocess.Popen(["cmd", "/c", "exit"])
    done.wait()
    ps1 = work / "update.ps1"
    ps1.write_text(updater.script(done.pid, new_dir, target, "기술이전계약서 생성기.exe", work), encoding="utf-8-sig")
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1)],
                       capture_output=True, timeout=120)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    assert (target / "_internal" / "new.txt").exists() and not (target / "_internal" / "old.txt").exists()
    assert not (target / "_internal.old").exists()


def test_after_update_message(tmp_path):
    """업데이트하고 처음 켜면 그 사이 바뀐 점을 한 번 알려 주고, 처음 설치·같은 버전이면 조용하다."""
    from contractgen import updater
    lib = Library(tmp_path / "lib")
    assert updater.after_update_message(lib, "1.5.1") == "" and lib.config()["last_version"] == "1.5.1"   # 처음 설치
    assert updater.after_update_message(lib, "1.5.1") == ""                                                # 같은 버전
    lib.set_config(last_version="1.4.0")
    msg = updater.after_update_message(lib, "1.5.1")
    assert "1.4.0 → 1.5.1" in msg and "■ 1.5.1" in msg and "■ 1.5.0" in msg and msg.index("1.5.1\n") < msg.index("■ 1.5.0")
    assert updater.after_update_message(lib, "1.5.1") == ""                                                # 한 번만
    from contractgen import __version__
    assert __version__ in updater.CHANGES, "새 버전을 내면 updater.CHANGES 에 바뀐 점을 적으세요"


def test_single_tab_fits_full_hd_without_scroll(tmp_path):
    """전체 화면(1920×1080 최대화 ≈ 1920×1010)에서 '한 건 만들기'에 세로 스크롤이 없다."""
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication, QScrollArea
    import contractgen.contract_gui as cg
    app = QApplication.instance() or QApplication([])
    d = cg.ContractDialog(Library(tmp_path / "lib"))
    d.resize(1920, 1010)
    d.show()
    for _ in range(3):
        app.processEvents()
    area = d.findChildren(QScrollArea)[0]
    assert area.verticalScrollBar().maximum() == 0, (area.viewport().height(), area.widget().minimumSizeHint().height())
    d.close()


def test_update_pending_and_launch_flags(tmp_path):
    """업데이트: 설치하려던 버전이 안 깔렸으면 다음에 켤 때 기록과 함께 알리고, 교체 스크립트는
    부모 작업(Job)에서 떼어 내 띄우되 막히면 그대로 띄운다 (입출력은 비움)."""
    import subprocess
    from contractgen import updater
    lib = Library(tmp_path / "lib")
    assert updater.check_pending(lib, "1.5.1") == ""                              # 설치하려던 것 없음
    lib.set_config(pending_update="1.5.2")
    (tmp_path / "lib" / "update.log").write_text("시작\n[0] 다른 프로세스가 파일을 사용 중\n실패: 파일을 바꾸지 못해", encoding="utf-8")
    msg = updater.check_pending(lib, "1.5.1")
    assert "1.5.2" in msg and "1.5.1 그대로" in msg and "사용 중" in msg
    assert lib.config()["pending_update"] == "" and updater.check_pending(lib, "1.5.1") == ""   # 한 번만
    lib.set_config(pending_update="1.5.2")
    assert updater.check_pending(lib, "1.5.2") == ""                              # 깔렸으면 조용히

    calls = []

    def popen(cmd, creationflags=0, **kw):
        calls.append((creationflags, kw))
        if creationflags & updater.CREATE_BREAKAWAY_FROM_JOB:
            raise OSError("access denied")
    work = tmp_path / "work"
    work.mkdir()
    ps1 = updater.launch(work, work / "new", log=tmp_path / "u.log", version="1.5.2", popen=popen,
                         target=tmp_path / "app", exe_name="앱.exe", pid=1234)
    assert ps1.read_bytes().startswith(b"\xef\xbb\xbf") and "1234" in ps1.read_text(encoding="utf-8-sig")
    assert len(calls) == 2 and calls[0][0] & updater.CREATE_BREAKAWAY_FROM_JOB and not calls[1][0] & updater.CREATE_BREAKAWAY_FROM_JOB
    assert all(c[0] & updater.CREATE_NO_WINDOW and not c[0] & updater.DETACHED_PROCESS for c in calls)   # 콘솔 없이는 PowerShell 이 안 돈다
    assert calls[1][1]["stdin"] is subprocess.DEVNULL and calls[1][1]["stderr"] is subprocess.STDOUT


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 에서만 (CI windows-latest)")
def test_update_survives_program_exit_on_windows(tmp_path):
    """실제 흐름: 프로그램(여기서는 파이썬 프로세스)이 교체 스크립트를 띄우고 바로 끝나도, 스크립트가 살아남아
    파일을 바꾸고 기록을 남긴다."""
    import shutil
    import subprocess
    import time
    exe_src = Path(shutil.which("hostname") or r"C:\\Windows\\System32\\HOSTNAME.EXE")
    target, work = tmp_path / "설치 폴더", tmp_path / "작업"
    new_dir = work / "new" / "기술이전계약서 생성기"
    for d, marker in ((target, "old.txt"), (new_dir, "new.txt")):
        (d / "_internal").mkdir(parents=True)
        (d / "_internal" / marker).write_text("x", encoding="utf-8")
        shutil.copy(exe_src, d / "기술이전계약서 생성기.exe")
    log = tmp_path / "update.log"
    code = ("import os, sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); from contractgen import updater; "
            "updater.launch(Path(sys.argv[2]), Path(sys.argv[3]), log=Path(sys.argv[4]), version='9.9.9', "
            "target=Path(sys.argv[5]), exe_name='기술이전계약서 생성기.exe', pid=os.getpid())")
    root = str(Path(__file__).resolve().parent.parent)
    subprocess.run([sys.executable, "-c", code, root, str(work), str(new_dir), str(log), str(target)], check=True, timeout=60)
    for _ in range(120):                                          # 부모가 끝난 뒤 스크립트가 바꿀 때까지
        if (target / "_internal" / "new.txt").exists() and "다시 실행" in (log.read_text(encoding="utf-8-sig") if log.exists() else ""):
            break
        time.sleep(0.5)
    ps_out = work / "powershell.txt"
    text = (log.read_text(encoding="utf-8-sig") if log.exists() else "(기록 없음 — 스크립트가 실행되지 않음)") + \
        "\n--- powershell ---\n" + (ps_out.read_text(encoding="utf-8", errors="replace") if ps_out.exists() else "")
    assert (target / "_internal" / "new.txt").exists() and not (target / "_internal" / "old.txt").exists(), text
    assert "파일을 바꿨음" in text and not (target / "_internal.old").exists()


def test_changelog_text():
    """'바뀐 점': 지금 버전부터 새 버전 순, 지금 버전 표시."""
    from contractgen import updater
    text = updater.changelog_text("1.5.3")
    assert text.startswith("■ 1.5.3  (지금 버전)") and text.index("■ 1.5.3") < text.index("■ 1.5.2") < text.index("■ 1.5.0")
    assert "■ 1.5.3" not in updater.changelog_text("1.5.2")


def test_pension_workplaces_parse_and_fallback():
    """국민연금 사업장: JSON·XML 응답을 읽고, 새 서비스(V2)가 안 되면 예전 서비스로, 가입 중 개인 사업장 먼저."""
    import json
    from contractgen.lookup import LookupError, NPS_BASES, pension_workplaces
    rows = [{"wkplNm": "탈퇴상회", "wkplRoadNmDtlAddr": "전주시 1", "bzowrRgstNo": "111223", "wkplStylDvcd": "2",
             "wkplJnngStcd": "2", "dataCrtYm": "202611"},
            {"wkplNm": "그린상회", "wkplRoadNmDtlAddr": "전주시 덕진구 2", "bzowrRgstNo": "111223", "wkplStylDvcd": "2",
             "wkplJnngStcd": "1", "dataCrtYm": "202611"},
            {"wkplNm": "그린상회", "wkplRoadNmDtlAddr": "전주시 덕진구 2", "bzowrRgstNo": "111223"},   # 같은 곳은 하나로
            {"wkplNm": "다른번호", "bzowrRgstNo": "999999"}]
    seen = []

    def get_json(url, params):
        seen.append((url, params["bzowr_rgst_no"]))
        return json.dumps({"response": {"body": {"items": {"item": rows}}}}).encode()
    ws = pension_workplaces("111-22-33332", "KEY", get=get_json)
    assert [w.name for w in ws] == ["그린상회", "탈퇴상회"] and ws[0].active and not ws[1].active
    assert ws[0].address == "전주시 덕진구 2" and ws[0].data_month == "2026-11" and seen == [(NPS_BASES[0], "111223")]
    rows[1]["rprsntvNm"] = "홍길동"                                         # 응답에 대표자가 있으면 쓴다
    assert pension_workplaces("1112233332", "KEY", get=get_json)[0].ceo == "홍길동"
    rows[1]["wkplRprsntvNmTxt"] = rows[1].pop("rprsntvNm")                  # 이름이 달라도 'rprs' 가 들어 있으면
    assert pension_workplaces("1112233332", "KEY", get=get_json)[0].ceo == "홍길동"

    xml = ("<response><header><resultCode>00</resultCode></header><body><items><item><wkplNm>엑스상회</wkplNm>"
           "<wkplRoadNmDtlAddr>세종시 3</wkplRoadNmDtlAddr><bzowrRgstNo>111223</bzowrRgstNo></item></items></body></response>")

    def get_v1_only(url, params):
        if url == NPS_BASES[0]:
            raise LookupError("인증키가 올바르지 않거나 이 서비스에 활용신청이 되어 있지 않습니다.")
        return xml.encode()
    assert [w.name for w in pension_workplaces("1112233332", "KEY", get=get_v1_only)] == ["엑스상회"]
    denied = ("<OpenAPI_ServiceResponse><cmmMsgHeader><returnAuthMsg>SERVICE_KEY_IS_NOT_REGISTERED_ERROR</returnAuthMsg>"
              "<returnReasonCode>30</returnReasonCode></cmmMsgHeader></OpenAPI_ServiceResponse>")
    with pytest.raises(LookupError):
        pension_workplaces("1112233332", "KEY", get=lambda url, params: denied.encode())


def test_business_lookup_falls_back_to_pension(tmp_path, monkeypatch):
    """사업자 조회: 기업기본정보에 없으면 국민연금 사업장 후보로 — 하나면 채우고(대표자는 비움), 여럿이면 고르고,
    거래처 기록이 있으면 기록이 먼저. 국민연금으로 채운 값은 기록에 바로 남기지 않는다."""
    import json
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import contractgen.contract_gui as cg
    from contractgen import partners
    from contractgen.lookup import Workplace, lookup_business
    app = QApplication.instance() or QApplication([])
    post = lambda url, params, body: json.dumps({"data": [{"b_no": "1112233332", "b_stt": "계속사업자", "b_stt_cd": "01"}]}).encode()

    def get(url, params):
        if "B552015" in url:
            return json.dumps({"response": {"body": {"items": {"item": [
                {"wkplNm": "그린상회", "wkplRoadNmDtlAddr": "전주시 2", "bzowrRgstNo": "111223", "dataCrtYm": "202611"}]}}}}).encode()
        return json.dumps({"response": {"body": {"items": ""}}}).encode()      # 기업기본정보에 없음
    b = lookup_business("111-22-33332", "KEY", get=get, post=post)            # 앞 6자리만 — 하나여도 채우지 않고 후보로
    assert (b.source, b.name, len(b.candidates)) == ("", "", 1) and any("세무서" in n for n in b.notes)
    b = lookup_business("111-22-33332", "KEY", "그린", get=get, post=post)    # 상호로 좁혀 하나면 채움
    assert (b.source, b.name, b.address, b.ceo) == ("nps", "그린상회", "전주시 2", "") and any("진위확인" in n for n in b.notes)
    assert lookup_business("111-22-33332", "KEY", "다른상호", get=get, post=post).candidates == []

    lib = Library(tmp_path / "lib")
    d = cg.ContractDialog(lib)
    monkeypatch.setattr(d, "_run", lambda fn, done, btn, fail=None: done(fn()))
    two = [Workplace("가상회", "주소1", "111223"), Workplace("나상회", "주소2", "111223")]
    monkeypatch.setattr(cg, "lookup_business", lambda no, key, hint="", **kw: type(b)(bizno="111-22-33332", candidates=two,
                                                                       notes=["… 2곳 있어요. 목록에서 고르세요."]))
    monkeypatch.setattr(d, "_choose_workplace", lambda cands: cands[1])
    d.bizno.setText("111-22-33332")
    d._lookup_business()
    assert (d.company.text(), d.address.text()) == ("나상회", "주소2") and partners.get(lib, "1112233332") is None
    partners.remember(lib, "111-22-33332", company="확인된 상회", ceo="홍길동", address="확인된 주소")
    d._lookup_business()                                                    # 기록이 있으면 기록이 먼저
    assert (d.company.text(), d.ceo.text()) == ("확인된 상회", "홍길동")
    d.close()


def test_pension_fields_for_key_check():
    """[키 확인]: 국민연금 응답에 실제로 든 항목 이름을 보여 줘 대표자 항목이 있는지 알 수 있게."""
    import json
    import contractgen.contract_gui as cg
    from contractgen.lookup import pension_fields
    row = {"wkplNm": "가", "wkplRoadNmDtlAddr": "주소", "rprsntvNm": "홍길동"}
    get = lambda url, params: json.dumps({"response": {"body": {"items": {"item": [row]}}}}).encode()
    assert pension_fields("K", get=get) == ["rprsntvNm", "wkplNm", "wkplRoadNmDtlAddr"]
    ok = lambda url, params, body: json.dumps({"data": []}).encode()
    msg = cg.check_key("datagokr", "K", post=ok, get=get)
    assert "대표자 항목 있음" in msg and "wkplNm" in msg


def test_business_extra_info():
    """참고 정보: 국민연금(업종·가입자 수·적용일·형태)과 금융위(법인등록번호·설립일 등) — 있는 것만, 읽기 좋은 꼴로."""
    import json
    from contractgen.lookup import FSC_EXTRA, NPS_EXTRA, Workplace, extra_text, lookup_business, pension_detail, pick_extra
    assert pick_extra({"vldtVlKrnNm": "식품 제조", "jnngpCnt": "12", "adptDt": "20190305", "wkplStylDvcd": "2",
                       "scsnDt": "00000000"}, NPS_EXTRA) == [
        ("업종", "식품 제조"), ("국민연금 가입자", "12명"), ("국민연금 적용일", "2019. 3. 5."), ("사업장 형태", "개인")]
    assert extra_text(pick_extra({"crno": "1101111234567", "enpEstbDt": "20100102", "enpTlno": "063-123-4567"}, FSC_EXTRA)) == \
        "법인등록번호 110111-1234567 · 설립일 2010. 1. 2. · 전화 063-123-4567"

    detail = {"vldtVlKrnNm": "농업", "jnngpCnt": "3", "rprsntvNm": "김대표"}
    get_detail = lambda url, params: json.dumps({"response": {"body": {"items": {"item": [detail]}}}}).encode()
    w = pension_detail(Workplace("그린상회", "전주시", seq="77", extra=[("사업장 형태", "개인")]), "K", get=get_detail)
    assert w.ceo == "김대표" and ("업종", "농업") in w.extra and ("국민연금 가입자", "3명") in w.extra
    assert pension_detail(Workplace("x"), "K", get=None).extra == []              # 상세 번호 없으면 그대로

    post = lambda url, params, body: json.dumps({"data": [{"b_no": "1112233332", "b_stt": "계속사업자", "b_stt_cd": "01"}]}).encode()

    def get(url, params):
        if "getDetailInfo" in url:
            return get_detail(url, params)
        if "B552015" in url:
            return json.dumps({"response": {"body": {"items": {"item": [
                {"wkplNm": "그린상회", "wkplRoadNmDtlAddr": "전주시 2", "bzowrRgstNo": "111223", "seq": "77"}]}}}}).encode()
        return json.dumps({"response": {"body": {"items": ""}}}).encode()
    b = lookup_business("111-22-33332", "KEY", "그린상회", get=get, post=post)
    assert b.ceo == "김대표" and ("업종", "농업") in b.extra and any("상호·대표자·주소" in n for n in b.notes)


def test_gui_single_prefix_candidate_needs_confirmation(tmp_path, monkeypatch):
    """앞 6자리만으로 찾은 국민연금 후보는 하나여도 확인 창으로 고르게 하고, '목록에 없음'이면 채우지 않는다."""
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import contractgen.contract_gui as cg
    from contractgen.lookup import Business, Workplace
    app = QApplication.instance() or QApplication([])
    d = cg.ContractDialog(Library(tmp_path / "lib"))
    monkeypatch.setattr(d, "_run", lambda fn, done, btn, fail=None: done(fn()))
    one = [Workplace("다른상회", "주소", "111223")]
    monkeypatch.setattr(cg, "lookup_business", lambda no, key, hint="", **kw: Business(bizno="111-22-33332", candidates=one))
    asked = []
    monkeypatch.setattr(d, "_choose_workplace", lambda cands: asked.append(len(cands)) or None)   # '목록에 없음'
    d.bizno.setText("111-22-33332")
    d._lookup_business()
    assert asked == [1] and d.company.text() == "" and d.address.text() == ""
    d.close()


def test_current_representative_from_sources(tmp_path, monkeypatch):
    """현행 대표자: 자료(금융위 변경 이력·국민연금·기록·입력)의 대표자 후보 × 개업일자 후보를 국세청 진위확인 한 번으로
    보내 맞는 사람을 고른다. 기업정보의 최신 행이 예전 대표자여도 국세청과 맞는 사람으로 채운다."""
    import json
    from contractgen.lookup import current_representative, lookup_business
    sent = []

    def post(url, params, body):
        if url.endswith("/status"):
            return json.dumps({"data": [{"b_no": "1234567891", "b_stt": "계속사업자", "b_stt_cd": "01"}]}).encode()
        sent.append(body["businesses"])
        return json.dumps({"data": [{"valid": "01" if (b["p_nm"], b["start_dt"]) == ("김현행", "20150301") else "02"}
                                    for b in body["businesses"]]}).encode()
    assert current_representative("1234567891", "K", ["홍예전, 김현행"], ["2015. 3. 1.", "20100101"], post=post) == \
        ("김현행", "2015. 3. 1.")                                    # 공동대표 표기도 이름별로
    assert current_representative("1234567891", "K", ["홍예전"], [], post=post) is None     # 개업일자 후보 없음

    def get(url, params):        # 금융위: 최신 행이 예전 대표자(홍예전), 설립일 2015-03-01
        rows = [{"bzno": "1234567891", "corpNm": "그린", "enpRprFnm": "홍예전", "fssCorpChgDtm": "20260101",
                 "enpEstbDt": "20150301", "enpBsadr": "전주"},
                {"bzno": "1234567891", "corpNm": "그린", "enpRprFnm": "박옛날", "fssCorpChgDtm": "20200101"}]
        return json.dumps({"response": {"body": {"items": {"item": rows}}}}).encode()
    b = lookup_business("123-45-67891", "K", get=get, post=post, known_names=["김현행"])
    assert (b.ceo, b.ceo_verified, b.start_date) == ("김현행", True, "2015. 3. 1.")
    assert any("예전 정보" in n and "홍예전" in n for n in b.notes)
    b = lookup_business("123-45-67891", "K", get=get, post=post)            # 아무도 안 맞으면 최신 자료 그대로 + 안내
    assert (b.ceo, b.ceo_verified) == ("홍예전", False) and any("사업자등록증의 현행 대표자" in n for n in b.notes)


def test_verified_ceo_is_kept_in_partner_record(tmp_path):
    """거래처 기록: 국세청 확인된 현행 대표자는 확인 안 된 값(조회 결과)으로 덮어쓰지 않는다."""
    from contractgen import partners
    lib = Library(tmp_path / "lib")
    partners.remember(lib, "123-45-67891", verified=True, company="그린", ceo="김현행")
    partners.remember(lib, "123-45-67891", company="그린", ceo="홍예전", address="전주")
    rec = partners.get(lib, "1234567891")
    assert rec["ceo"] == "김현행" and partners.current_ceo(lib, "1234567891") == "김현행" and rec["address"] == "전주"
    partners.remember(lib, "123-45-67891", verified=True, company="그린", ceo="이새대표")     # 확인으로는 바뀐다
    assert partners.current_ceo(lib, "1234567891") == "이새대표"


def test_gui_and_batch_use_verified_current_ceo(tmp_path, monkeypatch):
    """화면·엑셀: 국세청으로 고른 현행 대표자를 채우고(개업일자도), 거래처 기록에 확인된 대표자로 남긴다."""
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import contractgen.contract_gui as cg
    from contractgen import partners
    from contractgen.contract_batch import BatchItem, enrich
    from contractgen.contract import ContractInput
    from contractgen.lookup import Business
    app = QApplication.instance() or QApplication([])
    lib = Library(tmp_path / "lib")
    verified = Business(bizno="123-45-67891", name="그린", ceo="김현행", address="전주", source="fsc", ceo_verified=True,
                        start_date="2015. 3. 1.", notes=["조회된 대표자 '홍예전'는 예전 정보로 보여요 — …"])
    d = cg.ContractDialog(lib)
    monkeypatch.setattr(d, "_run", lambda fn, done, btn, fail=None: done(fn()))
    monkeypatch.setattr(cg, "lookup_business", lambda no, key, hint="", **kw: verified)
    monkeypatch.setattr(cg, "get_secret", lambda lib_, name: "K")
    d.bizno.setText("123-45-67891")
    d._lookup_business()
    assert (d.ceo.text(), d.start_date.text()) == ("김현행", "2015. 3. 1.") and partners.current_ceo(lib, "1234567891") == "김현행"
    d.close()

    it = BatchItem("A", data=ContractInput(bizno="123-45-67891", ceo="홍예전"))     # 엑셀의 예전 대표자
    enrich(it, data_key="K", business_lookup=lambda no, key, hint="", **kw: verified)
    assert it.data.ceo == "김현행" and it.start_date == "2015. 3. 1." and any("현행 대표자" in n for n in it.notes)


def test_choose_template_by_kind_holder_products():
    """서식 자동 선택: 등록·출원 × 보유기관(서식 이름 '기관명_') × 제품 수."""
    from contractgen.contract_batch import choose_template, template_holder
    tpls = {Path(f).stem: f for f in FORMS.values()}
    many, single = Path(FORMS["many"]).stem, Path(FORMS["single"]).stem
    para, pending = Path(FORMS["para"]).stem, Path(FORMS["pending"]).stem
    assert template_holder(many, FORMS["many"]) == "검역본부" and template_holder(para, FORMS["para"]) == ""
    qia = ["대한민국(농림축산검역본부장)"]
    assert choose_template(tpls, "등록", qia, 1)[0] == single
    name, why = choose_template(tpls, "등록", qia, 3)
    assert name == many and "검역본부" in why and "제품 3개" in why
    assert choose_template(tpls, "등록", ["대한민국(농촌진흥청장)"], 1)[0] == para          # 기관 표시 없는 서식
    assert choose_template(tpls, "출원", qia, 1)[0] == pending                              # 출원용은 하나뿐
    assert choose_template(tpls, "등록", [], 1, default=many)[0] == many                    # 권리자 모르면 고른 서식 유지


def test_gui_auto_selects_template(tmp_path):
    """한 건 만들기: 특허(권리자)·제품을 넣으면 서식 목록에서 맞는 서식이 저절로 골라진다."""
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import contractgen.contract_gui as cg
    app = QApplication.instance() or QApplication([])
    d = cg.ContractDialog(Library(tmp_path / "lib"))
    names = {t["stem"][:2]: t["name"] for t in cg.templates(d.lib)}

    def settle():
        for _ in range(3):
            app.processEvents()
    d._add_row(d.patents, ["10-2020-0123456", "10-2345678", "발명", "대한민국(농림축산검역본부장)"])
    d.products.setRowCount(0)
    d._add_row(d.products, ["제품A", "10", "개", "1000", "10", "3", "100", ""])
    settle()
    assert d._selected_template()["name"] == names["05"] and "검역본부" in d.tpl_using.text()
    d._add_row(d.products, ["제품B", "10", "개", "1000", "10", "3", "100", ""])
    settle()
    assert d._selected_template()["name"] == names["05"]
    d.patents.item(0, 1).setText("")                                        # 등록번호를 지우면 출원 중
    settle()
    assert d._selected_template()["name"] == names["04"]
    d.tpl_list.selectRow([t["name"] for t in d._tpl_rows].index(names["02"]))   # 직접 고른 무상 서식은 바꾸지 않는다
    d.patents.item(0, 2).setText("다른 발명")
    settle()
    assert d._selected_template()["name"] == names["02"]
    d.tpl_list.selectRow([t["name"] for t in d._tpl_rows].index(names["04"]))
    d.single_auto.setChecked(False)                                         # 끄면 그대로 둔다
    d.patents.item(0, 1).setText("10-2345678")
    settle()
    assert d._selected_template()["name"] == names["04"]
    d.close()


def test_update_dialog_is_stable(tmp_path, monkeypatch):
    """업데이트 창: 내려받기→풀기→다시 열기 동안 한 창이 떠 있고, 설치 중에는 닫히지 않으며, 두 번 시작되지 않고,
    끝나면 한 번만 프로그램을 닫는다. 업데이트 후 안내는 창이 뜬 뒤에 나온다."""
    pytest.importorskip("PySide6")
    import time
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    import contractgen.contract_gui as cg
    from contractgen import updater
    app = QApplication.instance() or QApplication([])
    lib = Library(tmp_path / "lib")
    d = cg.ContractDialog(lib)
    gate, launched, quits = {"go": False}, [], []

    def fake_prepare(rel, progress=None, opener=None, work=None, stage=None):
        stage("download")
        for k in range(1, 5):
            progress(k * 1048576, 4 * 1048576)
            time.sleep(0.05)
        stage("extract")
        while not gate["go"]:
            time.sleep(0.02)
        return tmp_path / "w", tmp_path / "w" / "new"
    monkeypatch.setattr(updater, "prepare", fake_prepare)
    monkeypatch.setattr(updater, "launch", lambda *a, **k: launched.append((1, k.get("marker"))))
    forced = []
    monkeypatch.setattr(updater, "exit_soon", lambda *a, **k: forced.append(1))   # 진짜로 켜면 시험 자체가 꺼진다

    class FakeApp:
        @staticmethod
        def instance():
            return type("A", (), {"quit": staticmethod(lambda: quits.append(1))})()
    monkeypatch.setattr(cg, "QApplication", FakeApp)

    def pump(sec):
        end = time.time() + sec
        while time.time() < end:
            app.processEvents()
            time.sleep(0.01)
    rel = updater.Release("9.9.9", "https://example/a.zip", size=4 * 1048576)
    d._install_update(rel)
    d._install_update(rel)                                            # 두 번 눌러도 한 번만
    dlg = next(w for w in d.findChildren(cg.UpdateDialog))
    assert len(d.findChildren(cg.UpdateDialog)) == 1 and not d.update_btn.isEnabled()
    pump(0.5)
    assert dlg.isVisible() and dlg.title.text() == cg.UpdateDialog.TEXT["extract"] and dlg.bar.maximum() == 0
    dlg.close()                                                        # 설치 중에는 닫히지 않는다
    QTest.keyClick(dlg, Qt.Key_Escape)
    assert dlg.isVisible()
    gate["go"] = True
    pump(1.2)
    assert [n for n, _ in launched] == [1] and launched[0][1].name == updater.MARKER and forced == [1]
    assert quits == [1] and dlg.title.text() == cg.UpdateDialog.TEXT["restart"]
    dlg.show_stage({"stage": "download", "got": 1048576, "total": 2 * 1048576})
    assert dlg.bar.value() == 50 and dlg.detail.text() == "1.0 / 2.0 MB"
    dlg.finish()
    d.close()

    shown = []                                                         # 업데이트 후 안내: 창이 뜬 뒤에
    monkeypatch.setattr(cg.QMessageBox, "information", staticmethod(lambda *a, **k: shown.append(a[1])))
    lib.set_config(last_version="0.1.0", pending_update="")       # (위 가짜 설치가 남긴 '설치하려던 버전'은 지움)
    d2 = cg.ContractDialog(lib)
    pump(0.6)
    assert shown == []
    d2.show()
    pump(0.6)
    assert shown == ["업데이트했어요"]
    d2.close()


def test_reset_all(tmp_path, monkeypatch):
    """[전체 초기화]: 확인하면 한 건 만들기 입력이 모두 처음 상태로, 서식 선택·거래처 기록은 그대로. 취소하면 그대로."""
    pytest.importorskip("PySide6")
    import datetime as dt
    from PySide6.QtWidgets import QApplication
    import contractgen.contract_gui as cg
    from contractgen import partners
    app = QApplication.instance() or QApplication([])
    lib = Library(tmp_path / "lib")
    partners.remember(lib, "123-45-67891", company="그린", ceo="홍길동")
    d = cg.ContractDialog(lib)
    d.tpl_list.selectRow(2)
    chosen = d._selected_template()["path"]
    d.bizno.setText("123-45-67891"); d.company.setText("그린"); d.ceo.setText("홍길동"); d.address.setText("전주")
    d.start_date.setText("2019. 3. 5.")
    d._add_row(d.patents, ["10-2020-0123456", "", "발명", "대한민국"])
    d._add_row(d.products, ["제품A", "10", "개", "1000", "10", "3", "100", ""])
    d.years.setValue(5); d.use_date.setChecked(True); d.special.setPlainText("특약")
    monkeypatch.setattr(cg.QMessageBox, "question", staticmethod(lambda *a, **k: cg.QMessageBox.No))
    assert d._reset_all() is False and d.company.text() == "그린"                     # 취소하면 그대로
    monkeypatch.setattr(cg.QMessageBox, "question", staticmethod(lambda *a, **k: cg.QMessageBox.Yes))
    assert d._reset_all() is True
    assert [e.text() for e in (d.bizno, d.company, d.ceo, d.address, d.start_date, d.pat_no)] == [""] * 6
    assert d.patents.rowCount() == 0 and d.products.rowCount() == 1 and d._input().products == []
    assert d.years.value() == 3 and not d.use_date.isChecked() and d.special.toPlainText() == ""
    assert d.start.date().toPython() == dt.date.today()
    assert d._selected_template()["path"] == chosen and partners.get(lib, "1234567891")["company"] == "그린"
    d.close()


def test_reset_batch(tmp_path, monkeypatch):
    """엑셀 일괄 [전체 초기화]: 엑셀·목록·결과를 비우고, 옵션은 그대로. 취소하면 그대로, 만드는 중에는 하지 않는다."""
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import contractgen.contract_gui as cg
    from contractgen.contract_batch import COLUMNS, EXAMPLE, parse_rows
    app = QApplication.instance() or QApplication([])
    d = cg.ContractDialog(Library(tmp_path / "lib"))
    d.batch_items = parse_rows([COLUMNS, [str(c) for c in EXAMPLE]])
    d._batch_path, d._batch_ran = str(tmp_path / "a.xlsx"), True
    d.batch_file.setText("a.xlsx — 계약 1건"); d.batch_reload.setEnabled(True); d.batch_go.setEnabled(True)
    d.batch_auto.setChecked(False)
    d._show_batch()
    monkeypatch.setattr(cg.QMessageBox, "question", staticmethod(lambda *a, **k: cg.QMessageBox.No))
    assert d._reset_batch() is False and len(d.batch_items) == 1                       # 취소
    d.batch_timer.start()
    monkeypatch.setattr(cg.QMessageBox, "information", staticmethod(lambda *a, **k: None))
    assert d._reset_batch(ask=False) is False and len(d.batch_items) == 1             # 만드는 중
    d.batch_timer.stop()
    monkeypatch.setattr(cg.QMessageBox, "question", staticmethod(lambda *a, **k: cg.QMessageBox.Yes))
    assert d._reset_batch() is True
    assert d.batch_items == [] and d._batch_path == "" and not d._batch_ran and d.batch_file.text() == ""
    assert not d.batch_reload.isEnabled() and not d.batch_go.isEnabled() and d.batch_table.rowCount() == 0
    assert not d.batch_auto.isChecked()                                                 # 옵션은 그대로
    d.close()


def test_royalty_is_exact_to_the_won():
    """예정 실시료는 10진수로 정확히 (부동소수로는 큰 금액이 1원 모자랐다)."""
    from contractgen.contract import Product
    assert Product("x", 467300, "개", 865875, 77.6, 3, 100).royalty == 9419632461
    assert Product("x", 1000, "개", 10000, 30, 3, 100).royalty == 90000
    assert Product("x", 3, "개", 333, 33.3, 3.3, 50).royalty == 5         # 5.489… → 버림


def test_numbers_with_units_in_cells():
    """'1,000개'·'10,000원'·'30%'도 숫자로 읽고, 못 읽는 칸은 확인할 점으로 남긴다."""
    from contractgen.contract import to_number
    from contractgen.contract_batch import COLUMNS, parse_rows
    assert to_number("1,000개", int) == 1000 and to_number("₩10,000 원", int) == 10000
    assert to_number("30 %") == 30.0 and to_number("") == 0 and to_number("많이") is None
    row = dict.fromkeys(COLUMNS, "")
    row.update({"계약번호": "1", "실시제품명": "제품", "총판매예정수량": "1,000개", "제품판매단가(원)": "10,000원",
                "점유율(%)": "30%", "국가지분율(%)": "많이"})
    [it] = parse_rows([COLUMNS, [row[c] for c in COLUMNS]])
    p = it.data.products[0]
    assert (p.quantity, p.price, p.share, p.gov_share) == (1000, 10000, 30.0, 0.0)
    assert any("국가지분율 '많이'" in n for n in it.notes)


def test_excel_date_serial_with_time():
    from contractgen.xlsx import date_value
    import datetime as dt
    assert date_value("46023.5") == date_value("46023") == dt.date(2026, 1, 1)


def test_kipris_uses_https():
    from contractgen import lookup
    assert lookup.KIPRIS.startswith("https://")


def test_settings_survive_broken_file(tmp_path):
    """깨진 설정·거래처 파일은 .broken 으로 남기고, 저장은 임시 파일을 거쳐 한 번에 바꾼다."""
    from contractgen import partners
    lib = Library(tmp_path)
    (tmp_path / "partners.json").write_text('{"1234567891": {"company": "예시"', encoding="utf-8")
    assert partners.load(lib) == {}
    assert (tmp_path / "partners.json.broken").read_text(encoding="utf-8").startswith('{"1234567891"')
    assert partners.remember(lib, "123-45-67891", company="예시", ceo="홍길동")
    assert partners.get(lib, "1234567891")["ceo"] == "홍길동"
    lib.set_config(save_dir="x")
    assert lib.config()["save_dir"] == "x" and not list(tmp_path.glob("*.tmp"))


def test_batch_continues_when_files_are_locked(tmp_path, monkeypatch):
    """한글·엑셀에서 열어 둔 파일이 있어도 나머지 계약은 만들고, 결과 엑셀은 다른 이름으로 남긴다.
    계약번호가 달라도 파일 이름이 같아지면 덮어쓰지 않는다."""
    from contractgen.contract_batch import BatchItem, run_batch
    items = [BatchItem("2026/1", data=_input()), BatchItem("2026:1", data=_input()), BatchItem("잠김", data=_input())]
    real = Path.open

    def open_file(self, mode="r", *args, **kwargs):
        if mode == "xb" and (self.name.startswith("잠김") or self.name == "생성결과.xlsx"):
            raise PermissionError(13, "Permission denied")
        return real(self, mode, *args, **kwargs)
    monkeypatch.setattr(Path, "open", open_file)
    report = run_batch(items, {"문단": FORMS["para"]}, "문단", tmp_path)
    assert report.name == "생성결과 (2).xlsx" and report.exists()
    assert [i.ok for i in items] == [True, True, False]
    assert items[0].output != items[1].output and (tmp_path / items[1].output).exists()
    assert any("저장하지 못했어요" in n for n in items[2].notes)


def test_updater_rejects_sibling_folder_paths(tmp_path):
    import zipfile
    from contractgen import updater
    z = tmp_path / "u.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("../new2/evil.txt", "x")
    with pytest.raises(updater.UpdateError):
        updater.extract(z, tmp_path / "new", "app.exe")
    assert not (tmp_path / "new2").exists()


def test_gui_save_reports_locked_file(tmp_path, monkeypatch):
    """한글에서 열어 둔 파일에 저장하면 조용히 멈추지 않고 까닭을 알려 준다."""
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication, QMessageBox
    from contractgen import contract_gui
    QApplication.instance() or QApplication([])
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: shown.append(a[2]))

    def locked(self, data):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(Path, "write_bytes", locked)
    assert contract_gui._write_file(None, str(tmp_path / "계약서.hwpx"), b"x", "한글") is False
    assert shown and "한글에서 열려 있으면" in shown[0]


def test_numbers_with_korean_units():
    """'1만개'를 1로 읽으면 실시료가 만 배 작아진다 — 한글 단위를 읽고, 정수 칸의 소수는 못 읽음으로 알린다."""
    from contractgen.contract import to_number
    from contractgen.contract_batch import COLUMNS, parse_rows
    assert to_number("1만개", int) == 10000 and to_number("5천원", int) == 5000
    assert to_number("1억 2천만원", int) == 120_000_000 and to_number("1.5만", int) == 15000
    assert to_number("1만5천", int) == 15000 and to_number("₩10,000 원", int) == 10000
    assert to_number("1.5", int) is None and to_number("1.5") == 1.5
    row = dict.fromkeys(COLUMNS, "")
    row.update({"계약번호": "1", "실시제품명": "제품", "총판매예정수량": "2.5", "제품판매단가(원)": "3만원",
                "점유율(%)": "30", "국가지분율(%)": "100"})
    [it] = parse_rows([COLUMNS, [row[c] for c in COLUMNS]])
    p = it.data.products[0]
    assert (p.quantity, p.price) == (0, 30000)
    assert any("총판매예정수량 '2.5'" in n for n in it.notes)
