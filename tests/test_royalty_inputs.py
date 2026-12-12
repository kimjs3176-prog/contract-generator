"""Excel cell style and invalid royalty input regression cases."""
import io
import zipfile
from pathlib import Path

import pytest
from lxml import etree

from contractgen.contract import parse_percent
from contractgen.contract_batch import COLUMNS, read_contracts, run_batch
from contractgen.xlsx import _XL, _col_name, write_xlsx


def _fixture(tmp_path, share, base, government=100, styles=None, no_cache=False):
    row = {"계약번호": "가상-1", "상호": "가상 기업", "대표자": "가상 대표",
           "사업자등록번호": "123-45-67890", "주소": "가상 주소",
           "실시 시작일": "2026-12-07", "출원번호": "10-2023-0123456",
           "등록번호": "10-1234567", "발명의 명칭": "가상 기술",
           "실시제품명": "가상 제품", "총판매예정수량": 1000, "제품판매단가(원)": 10000,
           "점유율(%)": share, "기본율(%)": base, "국가지분율(%)": government}
    source = write_xlsx({"계약": [COLUMNS, [row.get(c, "") for c in COLUMNS]]})
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(source)) as original, zipfile.ZipFile(out, "w") as updated:
        for name in original.namelist():
            data = original.read(name)
            if name == "xl/styles.xml" and styles:
                root = etree.fromstring(data)
                xfs = root.find(f"{_XL}cellXfs")
                for fmt in styles.values():
                    etree.SubElement(xfs, f"{_XL}xf", numFmtId=str(fmt))
                xfs.set("count", str(len(xfs)))
                data = etree.tostring(root)
            elif name == "xl/worksheets/sheet1.xml" and (styles or no_cache):
                root = etree.fromstring(data)
                targets = {_col_name(COLUMNS.index(k)) + "2": str(n)
                           for n, k in enumerate((styles or {}), 2)}
                base_ref = _col_name(COLUMNS.index("기본율(%)")) + "2"
                for cell in root.iter(f"{_XL}c"):
                    ref = cell.get("r")
                    if ref in targets:
                        cell.set("s", targets[ref])
                    if no_cache and ref == base_ref:
                        cell.attrib.pop("t", None)
                        for child in list(cell):
                            cell.remove(child)
                        etree.SubElement(cell, f"{_XL}f").text = "2"
                data = etree.tostring(root)
            updated.writestr(name, data)
    p = tmp_path / "계약.xlsx"
    p.write_bytes(out.getvalue())
    return read_contracts(p)


@pytest.mark.parametrize("share,base,gov,styles", [
    (0.3, 0.02, 1.0, {"점유율(%)": 9, "기본율(%)": 10, "국가지분율(%)": 9}),
    ("30%", "2 %", 100, None),
    (30, 2, 100, None),
])
def test_equivalent_excel_rate_formats(tmp_path, share, base, gov, styles):
    [item] = _fixture(tmp_path, share, base, gov, styles)
    assert not item.data.problems()
    assert item.data.total_royalty == 60000


@pytest.mark.parametrize("bad_base", ["abc", "2~4%", "0%", "120%", "NaN", "-2%"])
def test_invalid_rate_does_not_generate_contract(tmp_path, bad_base):
    [item] = _fixture(tmp_path, 30, bad_base)
    default = str(next(Path("assets/contract_templates").glob("*여러개*")))
    run_batch([item], {"기본": default}, "기본", tmp_path)
    assert not item.ok
    assert not list(tmp_path.glob("*.hwpx"))
    assert any("기본율" in note for note in item.notes)
    assert item.royalty_for_display == ""


def test_only_blank_base_rate_defaults(tmp_path):
    [item] = _fixture(tmp_path, 30, "")
    assert item.data.products[0].base_rate == 3.0
    [formula] = _fixture(tmp_path, 30, 2, no_cache=True)
    assert formula.data.products[0].base_rate == 0.0
    assert any("기본율" in problem for problem in formula.data.problems())
    assert parse_percent(" 2.5 % ") == 2.5
