"""엑셀(xlsx) 읽기·쓰기 — 외부 라이브러리 없이 (표 값만, 서식은 머리행 굵게·열 너비 정도).

읽기는 보이는 시트마다 행 목록(칸 글)을, 쓰기는 {시트 이름: 행 목록}을 받는다.
날짜 칸은 엑셀이 일련번호(1900 날짜 체계)로 저장하므로 date_value() 로 바꿔 읽는다.
"""
from __future__ import annotations

import datetime as _dt
import io
import re
import zipfile
from decimal import Decimal, InvalidOperation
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


def _percentage_styles(styles: bytes) -> list[bool | None]:
    """cellXfs 별로 실제 %, 숫자 서식, 또는 해석이 모호한 혼합 서식을 구분한다."""
    root = etree.fromstring(styles)
    custom = {}
    for item in root.iter(f"{_XL}numFmt"):
        # 따옴표, 이스케이프, 정렬 문자와 조건/색상에 들어간 퍼센트 기호는 숫자 서식이 아니다.
        code = re.sub(r'"[^"]*"|[\\_*].|\[[^\]]*\]', '', item.get("formatCode", ""))
        counts = [section.count("%") for section in code.split(";")[:3] if section and section != "@"]
        custom[item.get("numFmtId")] = (True if counts and all(n == 1 for n in counts) else
                                      None if any(counts) else False)
    formats = root.find(f"{_XL}cellXfs")
    if formats is None:
        return []
    return [custom.get(xf.get("numFmtId"), xf.get("numFmtId") in ("9", "10")) for xf in formats]


def _percentage_text(value: str, style: bool | None) -> str:
    if style is False:
        return value
    if style is not None and value:
        try:
            rate = Decimal(value)
            if rate.is_finite() and 0 <= rate <= 1:
                return f"{rate * 100}%"
        except InvalidOperation:
            pass
    # 빈 셀은 호출하지 않는다. 계산 캐시 없는 수식과 해석할 수 없는 값은 기본율로 넘어가지 않는다.
    return "백분율 값을 확인하세요"


def read_sheets(data: bytes, *, percentage_columns: tuple[str, ...] = (),
                header=None) -> list[tuple[str, list[list[str]]]]:
    """[(시트 이름, 행들)] — 숨긴 시트는 뺀다. 옵션을 켜면 백분율 서식 숫자는 표시 단위로 읽는다.
    header(칸 글 목록) → 머리행인지. 머리행 위에 안내 줄이 있을 때 비율 열을 엉뚱한 줄에서 정하지 않게 (없으면 첫 줄)."""
    out = []
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise ValueError("엑셀 통합 문서(.xlsx)가 아니에요. 예전 형식(.xls)이거나 암호가 걸린 파일이면, 엑셀에서 열어 "
                         "암호를 풀고 [다른 이름으로 저장] → 'Excel 통합 문서 (*.xlsx)'로 저장한 뒤 다시 고르세요.")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if "xl/workbook.xml" not in z.namelist():
            raise ValueError("엑셀 통합 문서(.xlsx)가 아니에요. 엑셀에서 'Excel 통합 문서 (*.xlsx)'로 저장한 파일을 고르세요.")
        names = set(z.namelist())
        pct_styles = _percentage_styles(z.read("xl/styles.xml")) if percentage_columns and "xl/styles.xml" in names else []
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            for si in etree.fromstring(z.read("xl/sharedStrings.xml")).iter(f"{_XL}si"):
                shared.append("".join(t.text or "" for t in si.iter(f"{_XL}t")
                                      if t.getparent().tag != f"{_XL}rPh"))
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
            pct_columns: set[int] = set()
            headed = False
            for row in etree.fromstring(z.read(path)).iter(f"{_XL}row"):
                cells: dict[int, str] = {}
                for c in row.iter(f"{_XL}c"):
                    ref = c.get("r")
                    col = _col_index(ref) if ref else len(cells)
                    t, v = c.get("t"), c.find(f"{_XL}v")
                    if t == "s" and v is not None:
                        val = shared[int(v.text)] if v.text and int(v.text) < len(shared) else ""
                    elif t == "inlineStr":
                        val = "".join(x.text or "" for x in c.iter(f"{_XL}t"))
                    else:
                        val = v.text if v is not None and v.text else ""
                        style_index = c.get("s", "0")
                        style = (pct_styles[int(style_index)]
                                 if style_index.isascii() and style_index.isdecimal()
                                 and int(style_index) < len(pct_styles) else False)
                        formula = c.find(f"{_XL}f") is not None
                        if col in pct_columns and formula and not val:
                            val = "수식의 계산값이 없습니다"
                        elif col in pct_columns and t in (None, "n") and (val or formula) and style is not False:
                            val = _percentage_text(val, style)
                        elif re.fullmatch(r"-?\d+\.\d{6,}", val):       # 부동소수 잔여 자리 정리
                            val = f"{float(val):.10g}"
                    cells[col] = val
                if any(cells.values()):
                    no = row.get("r") or ""
                    while no.isdecimal() and len(rows) < int(no) - 1:    # 빈 줄도 자리를 지킨다 — 엑셀의 행 번호와 맞게
                        rows.append([])
                    if percentage_columns and not headed and (header is None or header(list(cells.values()))):
                        headed = True
                        pct_columns = {i for i, title in cells.items()
                                       if re.sub(r"\s", "", title).startswith(percentage_columns)}
                    width = max(cells) + 1
                    rows.append([cells.get(i, "") for i in range(width)])
            out.append((sh.get("name"), rows))
    return out


def date_value(text: str) -> _dt.date | None:
    """'2026. 1. 1.' / '2026-01-01' / '20260101' / 엑셀 날짜 일련번호(46023) → 날짜."""
    t = (text or "").strip()
    if not t:
        return None
    t = re.sub(r"\s*\([일월화수목금토](요일)?\)$|[ T]\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?$", "", t)      # 뒤에 붙은 요일·시각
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
