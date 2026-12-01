"""기술이전계약서 생성기 시험: 기본 서식 채우기·엑셀 일괄·조회·특약·PDF·인증키·자동 업데이트.

    python -m pytest -q
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from contractgen.store import Library
from contractgen.verify import verify

ROOT = Path(__file__).resolve().parent.parent
TPL = ROOT / "assets" / "contract_templates"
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
    base = dict(company="주식회사 예시바이오", ceo="홍길동", ceo_title="대표이사", bizno="123-45-67890",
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
    assert "주식회사 예시바이오" in text and "홍길동" in text and "123-45-67890" in text and "예시 발명" in text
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
        assert body == {"b_no": ["1234567890"]}
        return json.dumps({"data": [{"b_no": "1234567890", "b_stt": "계속사업자", "b_stt_cd": "01",
                                     "tax_type": "부가가치세 일반과세자"}]}).encode()

    def get(url, params):
        rows = [{"bzno": "1234567890", "corpNm": "주식회사 그린바이오", "enpRprFnm": "홍길동", "enpBsadr": "전주시 덕진구",
                 "fssCorpChgDtm": "20240101"},
                {"bzno": "1234567890", "corpNm": "주식회사 그린바이오", "enpRprFnm": "김새대표", "enpBsadr": "전주시 완산구",
                 "fssCorpChgDtm": "20260301"}]
        return json.dumps({"response": {"body": {"items": {"item": rows}}}}).encode()
    b = lookup_business("123-45-67890", "KEY", get=get, post=post)
    assert (b.bizno, b.name, b.ceo, b.address, b.status) == ("123-45-67890", "주식회사 그린바이오", "김새대표",
                                                            "전주시 완산구", "계속사업자") and not b.notes
    closed = lambda u, p, bd: json.dumps({"data": [{"b_stt": "폐업자", "b_stt_cd": "03"}]}).encode()
    empty = lambda u, p: json.dumps({"response": {"body": {"items": ""}}}).encode()
    b = lookup_business("1234567890", "KEY", get=empty, post=closed)
    assert any("폐업" in n for n in b.notes) and any("직접 입력" in n for n in b.notes)


def test_contract_batch_from_excel(tmp_path):
    from contractgen.contract_batch import COLUMNS, parse_rows, run_batch, template_xlsx
    from contractgen.xlsx import read_sheets, write_xlsx
    sheets = dict(read_sheets(template_xlsx(["표 양식", "문단 양식"])))
    assert sheets["계약"][0] == COLUMNS and ["문단 양식"] in sheets["작성 방법"]
    rows = [COLUMNS,
            ["A-1", "표 양식", "주식회사 가", "김가", "대표이사", "1234567890", "서울시 1", "10-2020-0123456", "10-2345678",
             "키트", "2026. 1. 1.", "3", "", "제품1", "1,000", "개", "10000", "30", "3", "100"],
            ["A-1", "", "", "", "", "", "", "10-2021-0000009", "", "두번째 특허", "", "", "", "제품2", "500", "병", "8000", "20", "", "50"],
            ["B-1", "", "다농업", "박다", "대표", "345-67-89012", "대구시 3", "1020220000002", "", "", "46023", "1", "",
             "제품4", "2000", "kg", "3000", "40", "3", "100"],
            ["C-1", "없는 양식", "주식회사 마", "정마", "", "567-89-01234", "부산", "10-2024-0000004", "", "x", "2026-01-01",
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
    data = ContractInput(company="주식회사 가", ceo="김가", bizno="123-45-67890", address="서울시 1",
                         patents=[PatentRow("10-2020-0123456", "", "키트")], start=dt.date(2026, 1, 1), years=1,
                         products=[Product("제품1", 10, "개", 1000, 10, 3, 100)])
    for t in built:
        out, missing = fill_contract(t["path"], data)
        assert missing == [] and verify(out) == [], t["name"]
        src = parse_xml(HwpxPackage.open(t["path"]).files["Contents/section0.xml"])
        text = " ".join(para_text(p) for p in src.iter("{http://www.hancom.co.kr/hwpml/2011/paragraph}p"))
        assert not re.search(r"[1-9]\d{0,2},\d{3},\d{3}원|20\d{2}\.\s*[1-9]\d?\.\s*[1-9]\d?\.\s*~", text), t["name"]   # 실제 금액·날짜 없음


def test_embedded_keys_and_priority(tmp_path, monkeypatch):
    """빌드 때 넣은 키는 섞여 저장되고, 직접 넣은 키·환경변수가 있으면 그쪽이 먼저다."""
    import importlib
    import sys
    import types
    from contractgen import embedded_keys, keystore
    from contractgen.store import Library

    pad = b"\x01\x02\x03\x04"
    raw = "plain-key-value-123"
    text = embedded_keys.scramble(raw, pad)
    assert raw not in text and embedded_keys.unscramble(text, pad) == raw

    import base64
    mod = types.ModuleType("contractgen._build_keys")
    mod.PAD = base64.b64encode(pad).decode()
    mod.KEYS = {"kipris": text}
    monkeypatch.setitem(sys.modules, "contractgen._build_keys", mod)
    monkeypatch.setattr(keystore, "_store", lambda: None)
    monkeypatch.delenv("KIPRIS_API_KEY", raising=False)
    monkeypatch.delenv("DATAGOKR_API_KEY", raising=False)
    lib = Library(tmp_path / "home")
    assert keystore.get_secret(lib, "kipris") == raw
    assert keystore.secret_source(lib, "kipris") == "프로그램에 들어 있는 키"
    assert keystore.get_secret(lib, "datagokr") is None and keystore.secret_source(lib, "datagokr") == ""
    monkeypatch.setenv("KIPRIS_API_KEY", "from-env")
    assert keystore.get_secret(lib, "kipris") == "from-env"
    keystore.set_secret(lib, "kipris", "typed")
    assert keystore.get_secret(lib, "kipris") == "typed" and keystore.secret_source(lib, "kipris") == "직접 넣은 키"
    keystore.set_secret(lib, "kipris", "")                     # 지우면 다시 환경변수·내장 키로
    monkeypatch.delenv("KIPRIS_API_KEY")
    assert keystore.get_secret(lib, "kipris") == raw
    monkeypatch.delitem(sys.modules, "contractgen._build_keys")
    importlib.invalidate_caches()


def test_embed_keys_tool(tmp_path, monkeypatch):
    """tools/embed_keys.py: 키 값이 파일에 그대로 적히지 않고, 키가 없으면 파일을 만들지 않는다."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("embed_keys", Path(__file__).resolve().parent.parent / "tools" / "embed_keys.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    out = tmp_path / "_build_keys.py"
    monkeypatch.setattr(tool, "OUT", out)
    monkeypatch.delenv("KIPRIS_API_KEY", raising=False)
    monkeypatch.delenv("DATAGOKR_API_KEY", raising=False)
    assert tool.main() == 0 and not out.exists()
    monkeypatch.setenv("DATAGOKR_API_KEY", "secret-abc-999")
    assert tool.main() == 0
    body = out.read_text(encoding="utf-8")
    assert "secret-abc-999" not in body and "datagokr" in body and "kipris" not in body
    ns = {}
    exec(body, ns)
    import base64
    from contractgen.embedded_keys import unscramble
    assert unscramble(ns["KEYS"]["datagokr"], base64.b64decode(ns["PAD"])) == "secret-abc-999"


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
        it.data = ContractInput(company=f"주식회사 가{i}", ceo="김가", bizno="123-45-67890", address="서울시 1",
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
    from contractgen.contract_gui import builtin_templates
    many = [t for t in builtin_templates() if "여러" in t["name"]]
    if not many:
        pytest.skip("제품 여러 개 서식이 없음")
    data = ContractInput(company="주식회사 가", ceo="김가", bizno="123-45-67890", address="서울시 1",
                         patents=[PatentRow("10-2020-0123456", "", "키트")], start=dt.date(2026, 1, 1), years=2,
                         products=[Product(f"제품{i}", 10, "개", 1000, 10, 3, 100) for i in range(1, 6)])
    out, missing = fill_contract(many[0]["path"], data)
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
    from contractgen.contract_gui import builtin_templates
    built = builtin_templates()
    if not built:
        pytest.skip("기본 계약서 서식이 없음")

    def lines(out):
        x = zipfile.ZipFile(io.BytesIO(out)).read("Contents/section0.xml").decode()
        return [ln.strip() for ln in re.sub(r"<[^>]+>", "", re.sub(r"</hp:p>", "\n", x)).split("\n") if ln.strip()]
    base = dict(company="주식회사 가", ceo="김가", bizno="123-45-67890", address="서울시 1",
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
    row = ["2026-001", "", "주식회사 가", "김가", "", "123-45-67890", "서울", "10-2020-0123456", "", "키트",
           "2026. 1. 1.", "1", "", "제품", "10", "개", "1000", "10", "3", "100", "기술지도 1회"]
    assert len(row) == len(COLUMNS)
    assert parse_rows([COLUMNS, row])[0].data.special == "기술지도 1회"


def test_update_version_compare():
    from contractgen import update
    assert update.parse_version("v1.2") == (1, 2, 0) and update.parse_version("1.10.0-beta") == (1, 10, 0)
    assert update.parse_version("latest") is None
    assert update.is_newer("v1.0.2", "1.0.1") and update.is_newer("v1.10.0", "1.9.9")
    assert not update.is_newer("v1.0.1", "1.0.1") and not update.is_newer("v0.9.0", "1.0.1")
    assert not update.is_newer("nightly", "1.0.1")


def test_update_check(monkeypatch):
    """v* 태그의 최신 정식 릴리스만 본다 (시험판·건너뛴 버전 제외). 토큰이 있으면 인증 머리글을 붙인다."""
    import io
    from contractgen import update
    seen = {}

    def fake(payload):
        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def opener(req, timeout=5):
            seen["auth"] = req.get_header("Authorization")
            return Resp(json.dumps(payload).encode())
        return opener

    def rel(tag, pre=False):
        return {"tag_name": tag, "html_url": f"https://example.invalid/{tag}", "name": tag, "draft": False,
                "prerelease": pre, "assets": [{"id": 7, "name": "contract-generator-windows.zip", "size": 10,
                                                "browser_download_url": "https://example.invalid/a.zip"}]}
    monkeypatch.setattr(update.urllib.request, "urlopen", fake([rel("v9.1.0", pre=True), rel("v9.0.0"), rel("v1.0.0")]))
    monkeypatch.setenv("CONTRACT_UPDATE_TOKEN", "tok")
    r = update.check("1.0.1")
    assert r["tag"] == "v9.0.0" and r["version"] == "9.0.0" and r["asset_id"] == 7 and seen["auth"] == "Bearer tok"
    assert update.check("1.0.1", skip="v9.0.0") is None          # 이 버전 건너뛰기
    assert update.check("9.0.0") is None                          # 이미 최신 (시험판 9.1.0 은 보지 않음)
    monkeypatch.delenv("CONTRACT_UPDATE_TOKEN")
    monkeypatch.setattr(update, "token", lambda: "")
    update.check("1.0.1")
    assert seen["auth"] is None                                   # 토큰이 없으면 인증 없이

    def offline(req, timeout=5):
        raise OSError("network down")
    monkeypatch.setattr(update.urllib.request, "urlopen", offline)
    assert update.check("1.0.1") is None                          # 오프라인이면 조용히


def test_update_download_and_install_script(tmp_path, monkeypatch):
    """비공개 릴리스: API 가 저장소 주소로 넘기면 토큰 없이 받는다. zip 을 풀어 exe 폴더를 찾고, 바꿔 끼우는 스크립트를 쓴다."""
    import io
    import urllib.error
    import zipfile
    from contractgen import update
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("기술이전계약서 생성기/기술이전계약서 생성기.exe", b"MZ")
        z.writestr("기술이전계약서 생성기/_internal/x.txt", b"x")
    payload = buf.getvalue()
    calls = []

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class Opener:
        def open(self, req, timeout=60):
            calls.append(("api", req.full_url, req.get_header("Authorization")))
            raise urllib.error.HTTPError(req.full_url, 302, "Found", {"Location": "https://objects.example/zip?sig=1"}, None)
    monkeypatch.setattr(update.urllib.request, "build_opener", lambda *a: Opener())

    def urlopen(req, timeout=60):
        calls.append(("cdn", req.full_url, req.get_header("Authorization")))
        return Resp(payload)
    monkeypatch.setattr(update.urllib.request, "urlopen", urlopen)
    monkeypatch.setenv("CONTRACT_UPDATE_TOKEN", "tok")
    out = update.download({"asset_id": 5, "asset_url": None}, tmp_path / "d.zip")
    assert out.read_bytes() == payload
    assert calls[0] == ("api", f"{update.API}/releases/assets/5", "Bearer tok")
    assert calls[1] == ("cdn", "https://objects.example/zip?sig=1", None)          # 넘겨받은 주소에는 토큰을 보내지 않는다
    src = update.extract(out, tmp_path / "new", "기술이전계약서 생성기.exe")
    assert (src / "기술이전계약서 생성기.exe").exists() and src.name == "기술이전계약서 생성기"
    script = update.write_script(src, tmp_path / "app's dir", "기술이전계약서 생성기.exe", 1234, tmp_path)
    text = script.read_text(encoding="utf-8-sig")
    assert "Get-Process -Id 1234" in text and "robocopy $src $dst /MIR" in text and "'" + str(tmp_path / "app''s dir") + "'" in text
    assert update.can_self_update() is False                     # 소스로 실행 중이면 자동 설치 안 함
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("../evil.exe", b"x")
    with pytest.raises(RuntimeError):
        update.extract(bad, tmp_path / "bad", "evil.exe")
