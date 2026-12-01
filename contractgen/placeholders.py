"""사용자가 만든 서식 채우기: 서식 안의 자리표시 {{상호}} 를 입력값으로 바꾼다.

기본 서식은 문구('○ 발명의 명칭 :' 등)로 자리를 찾지만, 문구가 다른 서식은 그 방법으로 채울 수 없다.
그래서 서식에 {{자리 이름}} 을 적어 두면 문구와 상관없이 그 자리에 값을 넣는다. 글자 모양은 자리표시의 모양을 따른다.

· 띄어쓰기는 무시한다: {{발명의 명칭}} = {{발명의명칭}}
· 특허·제품 자리({{발명의명칭}}, {{제품명}} …)가 든 문단은 특허·제품 수만큼 되풀이된다.
  이어진 문단 여럿에 있으면 그 묶음을, 표 안에 있으면 그 줄(행)을 통째로 되풀이한다.
· 모르는 자리 이름은 그대로 두고 '채우지 못한 자리'로 알려 준다.
"""
from __future__ import annotations

import copy
import re

from .hwpxio import HP, local, para_text

PH = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")


def _key(name: str) -> str:
    return re.sub(r"\s+", "", name)


# 화면 안내용: (자리 이름, 들어가는 값 예)
SINGLE_FIELDS = [
    ("상호", "주식회사 예시바이오"), ("대표자", "홍길동"), ("직함", "대표이사"),
    ("사업자등록번호", "123-45-67890"), ("주소", "세종특별자치시 예시로 1"),
    ("시작일", "2026. 1. 1."), ("종료일", "2028. 12. 31."), ("기간", "3년간"),
    ("실시기간", "2026. 1. 1. ~ 2028. 12. 31.(3년간)"),
    ("총예정실시료", "금 90,000원(금구만원)"), ("총예정실시료숫자", "90,000"),
    ("계약일", "2026년 1월 2일 (안 넣으면 '      년      월      일')"),
    ("특약사항", "특약 내용 (없으면 '없음')"),
]
PATENT_FIELDS = [
    ("특허번호", "특허등록 제10-2345678호(제10-2020-0123456호)"), ("출원번호", "10-2020-0123456"),
    ("등록번호", "10-2345678"), ("발명의명칭", "예시 발명"), ("특허순번", "1"),
]
PRODUCT_FIELDS = [
    ("제품명", "제품1"), ("수량", "1,000"), ("단위", "개"), ("단가", "10,000"), ("점유율", "30%"),
    ("기본율", "3%"), ("국가지분율", "100%"), ("예정실시료", "금 90,000원(금구만원)"),
    ("예정실시료숫자", "90,000"), ("제품순번", "1"),
]
_PATENT_KEYS = {k for k, _ in PATENT_FIELDS}
_PRODUCT_KEYS = {k for k, _ in PRODUCT_FIELDS}
KNOWN = {k for k, _ in SINGLE_FIELDS} | _PATENT_KEYS | _PRODUCT_KEYS


def help_text() -> str:
    rows = ["서식(HWPX)에 아래 자리표시를 적어 두면 그 자리에 값이 들어가요. 예) 실시권자 {{상호}} (대표 {{대표자}})", ""]
    for title, fields in (("한 번 들어가는 값", SINGLE_FIELDS),
                          ("특허마다 (그 문단·표 줄이 특허 수만큼 되풀이)", PATENT_FIELDS),
                          ("제품마다 (그 문단·표 줄이 제품 수만큼 되풀이)", PRODUCT_FIELDS)):
        rows.append(f"■ {title}")
        rows += [f"   {{{{{k}}}}}  →  {v}" for k, v in fields]
        rows.append("")
    rows.append("띄어쓰기는 무시해요({{발명의 명칭}}도 돼요). 자리표시가 하나라도 있으면 그 서식은 자리표시로만 채워요.")
    return "\n".join(rows)


def fields_in(root) -> list[str]:
    """서식에 적힌 자리표시 이름 (띄어쓰기 뺀 꼴, 나온 차례, 중복 없이)."""
    out = []
    for p in root.iter(f"{{{HP}}}p"):
        for m in PH.finditer(para_text(p)):
            k = _key(m.group(1))
            if k not in out:
                out.append(k)
    return out


def _single_values(data) -> dict[str, str]:
    from .contract import date_text, won
    end = data.end
    lines = [ln.strip() for ln in (data.special or "").splitlines() if ln.strip()]
    cd = data.contract_date
    return {
        "상호": data.company, "대표자": data.ceo, "직함": data.ceo_title or "대표이사",
        "사업자등록번호": data.bizno, "주소": data.address,
        "시작일": date_text(data.start) if data.start else "", "종료일": date_text(end) if end else "",
        "기간": f"{data.years}년간",
        "실시기간": f"{date_text(data.start)} ~ {date_text(end)}({data.years}년간)" if data.start and end else "",
        "총예정실시료": won(data.total_royalty), "총예정실시료숫자": f"{data.total_royalty:,}",
        "계약일": f"{cd.year}년 {cd.month}월 {cd.day}일" if cd else "      년      월      일",
        "특약사항": " ".join(lines) if lines else "없음",
    }


def _patent_values(pat, n: int) -> dict[str, str]:
    return {"특허번호": pat.number_text(), "출원번호": pat.application_number, "등록번호": pat.register_number,
            "발명의명칭": pat.title, "특허순번": str(n)}


def _product_values(prod, n: int) -> dict[str, str]:
    from .contract import pct, won
    return {"제품명": prod.name, "수량": f"{prod.quantity:,}", "단위": prod.unit, "단가": f"{prod.price:,}",
            "점유율": pct(prod.share), "기본율": pct(prod.base_rate), "국가지분율": pct(prod.gov_share),
            "예정실시료": won(prod.royalty), "예정실시료숫자": f"{prod.royalty:,}", "제품순번": str(n)}


def _fill(el, values: dict[str, str]) -> None:
    """el 안(자신 포함)의 모든 문단에서 values 에 있는 자리표시를 바꾼다."""
    from .contract import para_sub
    for p in list(el.iter(f"{{{HP}}}p")):          # iter 는 el 자신도 포함한다
        para_sub(p, PH, lambda m: values.get(_key(m.group(1)), m.group(0)))


def _has(el, keys: set[str]) -> bool:
    return any(_own_text_has(p, keys) for p in el.iter(f"{{{HP}}}p"))


def _own_text_has(p, keys: set[str]) -> bool:
    """문단 자체의 글(표 안 글은 빼고)에 자리가 있는지."""
    return any(_key(m.group(1)) in keys for m in PH.finditer(para_text(p)))


def _renumber_table(tbl) -> None:
    rows = [tr for tr in tbl if local(tr) == "tr"]
    for ri, tr in enumerate(rows):
        for tc in (c for c in tr if local(c) == "tc"):
            addr = next((e for e in tc if local(e) == "cellAddr"), None)
            if addr is not None:
                addr.set("rowAddr", str(ri))
    tbl.set("rowCnt", str(len(rows)))
    sz = tbl.find(f"{{{HP}}}sz")
    if sz is not None:
        h = 0
        for tr in rows:
            tc = next((c for c in tr if local(c) == "tc"), None)
            csz = None if tc is None else next((e for e in tc if local(e) == "cellSz"), None)
            h += int(csz.get("height", "0")) if csz is not None else 0
        if h:
            sz.set("height", str(h))


def _repeat(root, keys: set[str], items: list[dict[str, str]]) -> None:
    """keys 자리가 든 표 줄·문단 묶음을 items 수만큼 되풀이해 채운다."""
    # 1) 표 줄: 자리가 든 줄이 이어진 묶음
    for tbl in list(root.iter(f"{{{HP}}}tbl")):
        trs = [tr for tr in tbl if local(tr) == "tr"]
        hit = [i for i, tr in enumerate(trs) if _has(tr, keys)]
        if not hit:
            continue
        groups, cur = [], [hit[0]]
        for i in hit[1:]:
            if i == cur[-1] + 1:
                cur.append(i)
            else:
                groups.append(cur)
                cur = [i]
        groups.append(cur)
        for g in reversed(groups):
            block = [trs[i] for i in g]
            _repeat_block(block, items, keys)
        _renumber_table(tbl)
    # 2) 문단: 같은 부모 아래 이어진 문단 묶음 (표 줄로 이미 채운 칸은 자리가 남지 않아 빠진다)
    parents = []
    for p in root.iter(f"{{{HP}}}p"):
        if _own_text_has(p, keys) and p.getparent() not in parents:
            parents.append(p.getparent())
    for parent in parents:
        kids = list(parent)
        hit = [i for i, e in enumerate(kids) if local(e) == "p" and _own_text_has(e, keys)]
        groups, cur = [], [hit[0]]
        for i in hit[1:]:
            if i == cur[-1] + 1:
                cur.append(i)
            else:
                groups.append(cur)
                cur = [i]
        groups.append(cur)
        for g in reversed(groups):
            _repeat_block([kids[i] for i in g], items, keys)


def _repeat_block(block: list, items: list[dict[str, str]], keys: set[str]) -> None:
    proto = [copy.deepcopy(e) for e in block]
    first = items[0] if items else {k: "" for k in keys}     # 넣을 것이 없으면 자리만 비운다
    for e in block:
        _fill(e, first)
    last = block[-1]
    for vals in items[1:]:
        for e in proto:
            c = copy.deepcopy(e)
            _fill(c, vals)
            last.addnext(c)
            last = c


def fill_placeholders(root, data) -> list[str]:
    """root(구역 XML) 의 자리표시를 채운다. 채우지 못한 자리(모르는 이름) 목록을 돌려준다."""
    names = fields_in(root)
    _repeat(root, _PATENT_KEYS, [_patent_values(p, n) for n, p in enumerate(data.patents, 1)])
    _repeat(root, _PRODUCT_KEYS, [_product_values(p, n) for n, p in enumerate(data.products, 1)])
    _fill(root, _single_values(data))
    unknown = [n for n in names if n not in KNOWN]
    return [f"알 수 없는 자리표시 {{{{{n}}}}} — 이름을 확인하세요" for n in unknown]
