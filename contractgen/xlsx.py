"""엑셀(xlsx) 읽기·쓰기 — 외부 라이브러리 없이 (표 값만, 서식은 머리행 굵게·열 너비 정도).

읽기는 보이는 시트마다 행 목록(칸 글)을, 쓰기는 {시트 이름: 행 목록}을 받는다.
날짜 칸은 엑셀이 일련번호(1900 날짜 체계)로 저장하므로 date_value() 로 바꿔 읽는다.
"""
from __future__ import annotations

import datetime as _dt
import io
import re
import zipfile
from xml.sax.saxutils import escape

from lxml import etree

_XL = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def _col_index(ref: str) -> int:
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n - 1


def _col_name(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def read_sheets(data: bytes) -> list[tuple[str, list[list[str]]]]:
    """[(시트 이름, 행들)] — 숨긴 시트는 뺀다. 칸 글은 문자열 (숫자는 엑셀에 적힌 값 그대로)."""
    out = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = set(z.namelist())
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            for si in etree.fromstring(z.read("xl/sharedStrings.xml")).iter(f"{_XL}si"):
                shared.append("".join(t.text or "" for t in si.iter(f"{_XL}t")))
        wb = etree.fromstring(z.read("xl/workbook.xml"))
        rels = {}
        if "xl/_rels/workbook.xml.rels" in names:
            for r in etree.fromstring(z.read("xl/_rels/workbook.xml.rels")):
                rels[r.get("Id")] = r.get("Target")
        for sh in wb.iter(f"{_XL}sheet"):
            if sh.get("state") in ("hidden", "veryHidden"):
                continue
            target = rels.get(sh.get(f"{_REL}id"), "")
            path = target.lstrip("/") if target.startswith("/") else "xl/" + target
            if path not in names:
                continue
            rows: list[list[str]] = []
            for row in etree.fromstring(z.read(path)).iter(f"{_XL}row"):
                cells: dict[int, str] = {}
                for c in row.iter(f"{_XL}c"):
                    t, v = c.get("t"), c.find(f"{_XL}v")
                    if t == "s" and v is not None:
                        val = shared[int(v.text)] if v.text and int(v.text) < len(shared) else ""
                    elif t == "inlineStr":
                        val = "".join(x.text or "" for x in c.iter(f"{_XL}t"))
                    else:
                        val = v.text if v is not None and v.text else ""
                        if re.fullmatch(r"-?\d+\.\d{6,}", val):       # 부동소수 잔여 자리 정리
                            val = f"{float(val):.10g}"
                    ref = c.get("r")
                    cells[_col_index(ref) if ref else len(cells)] = val
                if cells:
                    width = max(cells) + 1
                    rows.append([cells.get(i, "") for i in range(width)])
            out.append((sh.get("name"), rows))
    return out


def date_value(text: str) -> _dt.date | None:
    """'2026. 1. 1.' / '2026-01-01' / '20260101' / 엑셀 날짜 일련번호(46023) → 날짜."""
    t = (text or "").strip()
    if not t:
        return None
    if re.fullmatch(r"\d{5}(\.\d+)?", t):                       # 엑셀 일련번호 (1900 날짜 체계, 시각이 붙은 날짜도)
        return _dt.date(1899, 12, 30) + _dt.timedelta(days=int(float(t)))
    m = re.fullmatch(r"(\d{4})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})\s*[.일]?", t) or \
        re.fullmatch(r"(\d{4})(\d{2})(\d{2})", t)
    if m:
        try:
            return _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    return None


def write_xlsx(sheets: dict[str, list[list]], widths: dict[str, list[int]] | None = None) -> bytes:
    """{시트 이름: 행들} → xlsx. 첫 행은 굵게(머리행). 글은 inline 문자열, 숫자는 숫자로."""
    widths = widths or {}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        names = list(sheets)
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                   + "".join(f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                             for i in range(len(names))) + "</Types>")
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                   "</Relationships>")
        z.writestr("xl/workbook.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                   + "".join(f'<sheet name="{escape(n)}" sheetId="{i + 1}" r:id="rId{i + 1}"/>' for i, n in enumerate(names))
                   + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   + "".join(f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i + 1}.xml"/>'
                             for i in range(len(names)))
                   + f'<Relationship Id="rId{len(names) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                   "</Relationships>")
        z.writestr("xl/styles.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   '<fonts count="2"><font><sz val="11"/><name val="맑은 고딕"/></font>'
                   '<font><b/><sz val="11"/><name val="맑은 고딕"/></font></fonts>'
                   '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
                   '<fill><patternFill patternType="solid"><fgColor rgb="FFE8EEF5"/></patternFill></fill></fills>'
                   '<borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>'
                   '<cellXfs count="2"><xf/><xf fontId="1" fillId="2" applyFont="1" applyFill="1"/></cellXfs>'
                   "</styleSheet>")
        for i, name in enumerate(names):
            rows = sheets[name]
            cols = ""
            if widths.get(name):
                cols = "<cols>" + "".join(f'<col min="{k + 1}" max="{k + 1}" width="{w}" customWidth="1"/>'
                                          for k, w in enumerate(widths[name])) + "</cols>"
            body = []
            for r, row in enumerate(rows):
                cells = []
                for c, v in enumerate(row):
                    ref = f"{_col_name(c)}{r + 1}"
                    st = ' s="1"' if r == 0 else ""
                    if isinstance(v, (int, float)) and not isinstance(v, bool):
                        cells.append(f'<c r="{ref}"{st}><v>{v}</v></c>')
                    elif v not in (None, ""):
                        cells.append(f'<c r="{ref}" t="inlineStr"{st}><is><t xml:space="preserve">{escape(str(v))}</t></is></c>')
                body.append(f'<row r="{r + 1}">' + "".join(cells) + "</row>")
            z.writestr(f"xl/worksheets/sheet{i + 1}.xml",
                       '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                       '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                       + cols + "<sheetData>" + "".join(body) + "</sheetData></worksheet>")
    return buf.getvalue()
