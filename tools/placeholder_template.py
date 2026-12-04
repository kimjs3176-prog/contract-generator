#!/usr/bin/env python3
"""기본 서식(문구로 자리를 찾는 서식)을 {{자리표시}} 서식으로 바꾼다.

방법: 문구 채우기(fill_contract)로 서식을 '표식 값'(§CO§ 같은 글)으로 채운 뒤, 표식을 자리표시로 바꾼다.
그래서 자리표시는 문구 채우기가 값을 넣던 바로 그 자리에, 그 글자 모양 그대로 들어간다.
문단형 서식은 제품 2개로 채워 〈제품 n〉 머리줄을 얻고, 둘째 제품 묶음은 지운다 (머리줄은 {{제품여럿일때}}).

사용:  python tools/placeholder_template.py <원본.hwpx> <저장.hwpx>     (원본과 저장이 같아도 된다)
"""
from __future__ import annotations

import datetime as dt
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from contractgen.contract import ContractInput, PatentRow, Product, fill_contract, para_sub, won  # noqa: E402
from contractgen.hwpxio import HP, HwpxPackage, local, para_text, parse_xml, to_bytes  # noqa: E402
from contractgen.placeholders import fields_in  # noqa: E402

START, YEARS, SIGNED = dt.date(1901, 2, 3), 7, dt.date(1902, 3, 4)
P1 = Product("§PN§", 7777, "§U§", 3333, 11.5, 7.25, 13.75)
P2 = Product("§PNB§", 8888, "§UB§", 4444, 12.5, 6.25, 14.75)


def _data(pending: bool, products) -> ContractInput:
    return ContractInput(company="§CO§", ceo="§CEO§", ceo_title="§TT§", bizno="§BIZ§", address="§ADDR§",
                         patents=[PatentRow("§APP§", "" if pending else "§REG§", "§PT§")], start=START, years=YEARS,
                         products=list(products), contract_date=SIGNED, special="§SP§")


def _is_pending(src: bytes) -> bool:
    root = parse_xml(HwpxPackage.open(src).files["Contents/section0.xml"])
    return not any(re.search(r"특허번호\s*\(\s*출원번호\s*\)\s*[:：]", para_text(p)) for p in root.iter(f"{{{HP}}}p"))


def _blank_texts(src: bytes) -> dict:
    """원본 서식의 비어 있을 때 글 — 특약사항 '(없음)', 계약일 '2026년    월    일' (기본값으로 남긴다)."""
    from contractgen.contract import _NONE
    root = parse_xml(HwpxPackage.open(src).files["Contents/section0.xml"])
    out = {}
    for p in root.iter(f"{{{HP}}}p"):
        t = para_text(p)
        if "special" not in out and re.search(r"[(（]\s*특\s*약\s*사\s*항\s*[)）]", t):
            m = re.search(_NONE + r"\s*$", t)
            if m:
                out["special"] = m.group(0).strip()
        if "date" not in out and re.match(r"^\s*(\d{4}\s*)?년\s+월\s+일\s*$", t):
            out["date"] = t.strip()
    return out


def convert(src: bytes) -> tuple[bytes, list[str]]:
    """원본 서식 → (자리표시 서식, 문구 채우기가 찾지 못한 자리)."""
    pending = _is_pending(src)
    keep = _blank_texts(src)
    out, missing = fill_contract(src, _data(pending, [P1]), unify=False)
    two = False
    root = parse_xml(HwpxPackage.open(out).files["Contents/section0.xml"])
    if not any("〈제품" in para_text(p) for p in root.iter(f"{{{HP}}}p")):
        # 표가 아닌 문단형: 제품 2개로 채워 〈제품 n〉 머리줄을 얻는다
        out2, _ = fill_contract(src, _data(pending, [P1, P2]), unify=False)
        root2 = parse_xml(HwpxPackage.open(out2).files["Contents/section0.xml"])
        if any("〈제품 1〉" in para_text(p) for p in root2.iter(f"{{{HP}}}p")):
            out, root, two = out2, root2, True
    pkg = HwpxPackage.open(out)

    if two:                                       # 둘째 제품 묶음('〈제품 2〉' 머리줄 ~ 실시제품명 줄) 지우기
        paras = [p for p in root if local(p) == "p"]
        a = next(i for i, p in enumerate(paras) if "〈제품 2〉" in para_text(p))
        b = next(i for i, p in enumerate(paras) if "§PNB§" in para_text(p))
        for p in paras[a:b + 1]:
            root.remove(p)

    total = sum(p.royalty for p in ([P1, P2] if two else [P1]))
    subs = [
        ("특허등록 제§REG§호(제§APP§호)", "{{특허번호}}"), ("§APP§", "{{출원번호}}"),
        ("§CEO§", "{{대표자}}"), ("§CO§", "{{상호}}"), ("§TT§", "{{직함}}"), ("§BIZ§", "{{사업자등록번호}}"),
        ("§ADDR§", "{{주소}}"), ("§PT§", "{{발명의 명칭}}"), ("§PN§", "{{제품명}}"), ("§U§", "{{단위}}"),
        ("§SP§", "{{특약사항%s}}" % (f"|{keep['special']}" if keep.get("special") else "")),
        (f"{START.year}. {START.month}. {START.day}.", "{{시작일}}"),
        ("1908. 2. 2.", "{{종료일}}"), (f"({YEARS}년간)", "({{기간}})"),
        (f"{SIGNED.year}년 {SIGNED.month}월 {SIGNED.day}일",
         "{{계약일%s}}" % (f"|{keep['date']}" if keep.get("date") else "")),
        # 총예정실시료는 '금 n원', 표의 제품 예정 실시료는 '금n원'. 제품 하나면 금액이 같아 띄어쓰기로 가린다
        (won(total), "{{총예정실시료}}"),
        (won(P1.royalty).replace("금 ", "금", 1), "금{{예정실시료숫자}}원(금{{예정실시료한글}}원)"),
        ("7,777", "{{수량}}"), ("3,333", "{{단가}}"),
        ("11.5%", "{{점유율}}"), ("7.25%", "{{기본율}}"), ("13.75%", "{{국가지분율}}"),
        ("〈제품 1〉 예정 실시료", "〈제품 {{제품순번}}〉 예정 실시료{{제품여럿일때}}"),
        ("〈제품 1〉", "〈제품 {{제품순번}}〉"),
    ]
    if two:                                       # 문단형 〈제품 n〉 머리줄은 '금 n원'
        subs.append((won(P1.royalty), "{{예정실시료}}"))
    rx = re.compile("|".join(re.escape(a) for a, _ in subs))
    table = dict(subs)
    for p in list(root.iter(f"{{{HP}}}p")):
        para_sub(p, rx, lambda m: table[m.group(0)])
    left = [p for p in root.iter(f"{{{HP}}}p") if "§" in para_text(p)]
    if left:
        missing.append("표식이 남은 문단: " + " / ".join(para_text(p)[:40] for p in left))
    files = dict(pkg.files)
    files["Contents/section0.xml"] = to_bytes(root)
    if "Preview/PrvText.txt" in files:
        text = "\r\n".join(para_text(p).strip() for p in root.iter(f"{{{HP}}}p") if para_text(p).strip())
        files["Preview/PrvText.txt"] = text[:1024].encode("utf-8")
    return HwpxPackage(files).to_bytes(), missing


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    src = Path(argv[1]).read_bytes()
    if fields_in(parse_xml(HwpxPackage.open(src).files["Contents/section0.xml"])):
        print("이미 자리표시 서식입니다.")
        return 1
    out, missing = convert(src)
    Path(argv[2]).write_bytes(out)
    print("저장:", argv[2])
    for m in missing:
        print("  확인:", m)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
