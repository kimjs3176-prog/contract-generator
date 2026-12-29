"""한 쪽짜리 신청서 표에서 긴 값을 칸 높이에 맞추기.

수의계약신청서는 A4 한 장이 꽉 찬 표라, 한 칸이라도 줄이 늘면 표가 쪽 밖으로 넘친다.
그래서 값을 넣은 칸이 정해진 높이를 넘으면 넣은 값의 글자만 조금씩 줄인다 (라벨 글자는 그대로).
한글 없이 셈하는 어림값이라 폭은 넉넉히 잡는다: 한글 1글자 = 글자 크기, 영문·숫자·빈칸 = 절반.
"""
from __future__ import annotations

import copy

from .hwpxio import HH, HP, cell_paragraphs, iter_cells, local, para_text, parse_xml, t_text, to_bytes

STEPS = (1000, 900, 800, 700, 600)      # 줄여 볼 글자 크기 (1/100 pt)
SAFE = 1.06                             # 낱말 단위 줄바꿈으로 버려지는 폭


def _runs(p):
    return [r for r in p if local(r) == "run"]


def _text(r) -> str:
    return "".join(t_text(t) for t in r if local(t) == "t")


def value_cells(root, pattern) -> list[tuple]:
    """자리표시가 든 칸과 그 글자 조각(run)들 — 값을 넣기 전에 불러 둔다."""
    out = []
    for tbl in root.iter(f"{{{HP}}}tbl"):
        for tc in iter_cells(tbl):
            runs = [r for p in cell_paragraphs(tc) for r in _runs(p) if pattern.search(_text(r))]
            if runs:
                out.append((tbl, tc, runs))
    return out


def _part(el, name: str):
    return next((e for e in el if local(e) == name), None)


def fit_cells(files: dict, cells: list[tuple]) -> bool:
    """칸을 넘친 값의 글자를 줄인다. 모두 칸에 들어가면 True, 가장 작게 해도 넘치는 칸이 있으면 False."""
    if not cells or "Contents/header.xml" not in files:
        return True
    hdr = parse_xml(files["Contents/header.xml"])
    chars = {c.get("id"): c for c in hdr.iter(f"{{{HH}}}charPr")}
    spacing = {}
    for pp in hdr.iter(f"{{{HH}}}paraPr"):
        ls = next((e for e in pp.iter() if local(e) == "lineSpacing"), None)
        spacing[pp.get("id")] = int(ls.get("value", "160")) / 100 if ls is not None and ls.get("type") == "PERCENT" else 1.6
    made: dict[tuple[str, int], str] = {}

    def small(cid: str, size: int) -> str:
        if (cid, size) not in made:
            new = copy.deepcopy(chars[cid])
            new.set("id", str(max(int(i) for i in chars if i.isdigit()) + 1))
            new.set("height", str(size))
            chars[cid].getparent().append(new)
            chars[new.get("id")] = new
            made[cid, size] = new.get("id")
        return made[cid, size]

    def height(tc, width: float, sizes: dict[int, int], skip=()) -> float:
        total = last = 0.0
        for p in cell_paragraphs(tc):
            gap = spacing.get(p.get("paraPrIDRef"), 1.6)
            w, big, first = 0.0, 0, 0
            for r in _runs(p):
                size = sizes.get(id(r)) or int(chars[r.get("charPrIDRef")].get("height", "1000"))
                first = first or size
                for ch in "" if id(r) in skip else _text(r):
                    cw = (size if ord(ch) > 0x2E7F else size * 0.55) * SAFE
                    if w + cw > width:                   # 다음 줄로
                        total += big * gap
                        w, big = 0.0, 0
                    w, big = w + cw, max(big, size)
            big = big or first or 1000                   # 빈 문단도 한 줄
            total += big * gap
            last = big * (gap - 1)
        return total - last                 # 한글은 칸 높이를 셈할 때 마지막 줄의 줄 간격은 넣지 않는다

    ok = True
    for tbl, tc, runs in cells:
        size, margin = _part(tc, "cellSz"), _part(tc, "cellMargin")
        if tc.get("hasMargin") != "1" or margin is None:
            margin = _part(tbl, "inMargin")
        side = lambda *k: sum(int(margin.get(x, "0")) for x in k) if margin is not None else 0      # noqa: E731, B023
        width = int(size.get("width")) - side("left", "right")
        # 양식 그대로(값 없이)도 어림 높이가 칸보다 크면 그 높이까지는 넘친 것이 아니다
        room = max(int(size.get("height")) - side("top", "bottom"), height(tc, width, {}, {id(r) for r in runs}))
        base = {id(r): int(chars[r.get("charPrIDRef")].get("height", "1000")) for r in runs}
        for step in (None, *STEPS):
            sizes = {k: min(v, step or v) for k, v in base.items()}
            if height(tc, width, sizes) <= room:
                break
        else:
            ok = False
        for r in runs:
            if sizes[id(r)] < base[id(r)]:
                r.set("charPrIDRef", small(r.get("charPrIDRef"), sizes[id(r)]))
    if made:
        parent = next(iter(chars.values())).getparent()
        parent.set("itemCnt", str(sum(local(c) == "charPr" for c in parent)))
        files["Contents/header.xml"] = to_bytes(hdr)
    return ok
