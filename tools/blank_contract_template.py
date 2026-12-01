#!/usr/bin/env python3
"""계약서 서식을 프로그램 기본 서식으로 넣기 전에, 서식에 남은 실제 계약 값을 자리표시로 비운다.

채우는 자리(서문·제1조·제2조·서명란·계약일)를 '0000'·'제품명' 같은 자리표시로 바꾸고, 미리보기 글·그림도 새로 만든다.
글자 모양·조항 문구는 그대로 둔다. 사용:  python tools/blank_contract_template.py <원본.hwpx> <저장.hwpx>
"""
from __future__ import annotations

import re
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from contractgen.contract import _PREAMBLE, _SHARE, _find, _set_after_label, _top_paras, cell_text_simple, \
    para_sub  # noqa: E402
from contractgen.hwpxio import HP, HwpxPackage, cell_paragraphs, iter_cells, local, para_text, parse_xml, \
    tables_in, to_bytes  # noqa: E402


def _blank_png(w: int = 120, h: int = 170) -> bytes:
    """미리보기용 흰 그림."""
    raw = b"".join(b"\x00" + b"\xff\xff\xff" * w for _ in range(h))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def _blank_para(p) -> None:
    _set_after_label(p, r"\d\)\s*예정\s*실시료", "금000,000원(금000원)")
    _set_after_label(p, r"총판매예정수량", "0,000개")
    _set_after_label(p, r"제품판매단가", "0,000원/개")
    para_sub(p, _SHARE, lambda m: f"{m.group(1)}00%{m.group(2)}3%{m.group(3)}00%")
    _set_after_label(p, r"실시제품명", "제품명")


def blank(src: str, dst: str) -> None:
    pkg = HwpxPackage.open(src)
    sp = pkg.section_paths()[0]
    root = parse_xml(pkg.files[sp])
    paras = _top_paras(root)
    i = _find(paras, r"이하\s*[“\"‘']?실시권자")
    if i is not None:
        para_sub(paras[i], _PREAMBLE, lambda m: f"{m.group(1)}회사명{m.group(3)}000{m.group(5)}")
    art2 = _find(paras, r"^\s*제\s*2\s*조")
    for k in range(0, art2 or len(paras)):
        para_sub(paras[k], r"제\s*\d{2}-\d{4}-\d{7}\s*호", "제00-0000-0000000호")
        para_sub(paras[k], r"제\s*\d{2}-\d{7}\s*호", "제00-0000000호")
        _set_after_label(paras[k], r"발명의\s*명칭", "000000")
    for p in paras:
        if re.search(r"실시기간\s*[:：]", para_text(p)):
            _set_after_label(p, "실시기간", "0000. 00. 00. ~ 0000. 00. 00. (0년간)")
        if re.search(r"^\s*\d+\.\s*(?:총\s*)?예정\s*실시료\s*[:：]", para_text(p)):
            _set_after_label(p, r"(?:총\s*)?예정\s*실시료", "금 000,000원(금000원)")
        _blank_para(p)
        for t in tables_in(p):
            for tc in iter_cells(t):
                for q in cell_paragraphs(tc):
                    _blank_para(q)
    files = dict(pkg.files)
    files[sp] = to_bytes(root)
    text = "\r\n".join(para_text(p).strip() for p in root.iter(f"{{{HP}}}p") if para_text(p).strip())
    if "Preview/PrvText.txt" in files:
        files["Preview/PrvText.txt"] = text[:1024].encode("utf-8")
    if "Preview/PrvImage.png" in files:
        files["Preview/PrvImage.png"] = _blank_png()
    Path(dst).write_bytes(HwpxPackage(files).to_bytes())


if __name__ == "__main__":
    blank(sys.argv[1], sys.argv[2])
