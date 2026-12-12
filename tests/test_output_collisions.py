"""Previously exported batch files must never be replaced silently."""
from datetime import date
from pathlib import Path

from contractgen.contract import ContractInput, PatentRow, Product
from contractgen.contract_batch import BatchItem, _write_unique, run_batch
from contractgen.xlsx import read_sheets


def _item(key, product):
    return BatchItem(key, data=ContractInput(
        company="시험 업체", ceo="시험 대표", address="시험 주소", bizno="123-45-67890",
        patents=[PatentRow("10-2020-0123456", "10-1234567", "발명")],
        start=date(2026, 12, 8), products=[Product(product, 1000, "개", 10000, 30, 3)],
    ))


def _templates():
    root = Path(__file__).resolve().parents[1]
    return {"T": next((root / "assets" / "contract_templates").glob("*여러개*.hwpx"))}


def test_repeat_exports_keep_hwp_and_xlsx_with_distinct_names(tmp_path):
    a = _item("A/B", "첫 제품")
    b = _item("a:B", "둘째 제품")
    report1 = run_batch([a, b], _templates(), "T", tmp_path)
    old = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    c = _item("A/B", "새 제품")
    report2 = run_batch([c], _templates(), "T", tmp_path)

    assert all(x.ok for x in (a, b, c))
    assert "(2).hwpx" in b.output and "(3).hwpx" in c.output
    assert len({x.output.casefold() for x in (a, b, c)}) == 3
    assert report1.name == "생성결과.xlsx"
    assert report2.name == "생성결과 (2).xlsx"
    assert all((tmp_path / k).read_bytes() == v for k, v in old.items())
    assert read_sheets(report2.read_bytes())[0][1][1][6] == c.output


def test_existing_pdf_is_not_a_convert_destination(tmp_path):
    item = _item("A", "첫 제품")
    orphan = tmp_path / "A_시험_업체_통상실시권_실시계약서.PDF"
    orphan.write_bytes(b"existing PDF")

    class Pdf:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def convert(self, src, dst):
            assert src.is_file() and dst.parent != tmp_path
            assert not dst.exists()
            dst.write_bytes(b"new PDF")
            return dst

    run_batch([item], _templates(), "T", tmp_path, pdf=True, pdf_maker=Pdf())
    assert item.ok
    hwpx, pdf = (tmp_path / s for s in item.output.split(", "))
    assert hwpx.stem == pdf.stem and hwpx.stem.endswith(" (2)")
    assert pdf.read_bytes() == b"new PDF"
    assert orphan.read_bytes() == b"existing PDF"
    assert not list(tmp_path.glob(".contract-pdf-*"))


def test_exclusive_open_protects_file_created_after_folder_scan(tmp_path, monkeypatch):
    real_open = Path.open
    target = tmp_path / "result.xlsx"

    def open_file(self, mode="r", *args, **kwargs):
        if self == target and mode == "xb" and not self.exists():
            with real_open(self, "wb") as f:
                f.write(b"concurrent writer")
        return real_open(self, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", open_file)
    result = _write_unique(target, b"new file")
    assert result.name == "result (2).xlsx"
    assert result.read_bytes() == b"new file"
    assert target.read_bytes() == b"concurrent writer"
