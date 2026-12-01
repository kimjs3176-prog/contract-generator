"""금액 한글 병기."""


def hangul_amount(n: int) -> str:
    """113560 → 일십일만삼천오백육십 (공문 금액 병기 관행: 일십·일백·일천·일만의 '일'을 살린다)."""
    if n == 0:
        return "영"
    digits, units, big = "영일이삼사오육칠팔구", ["", "십", "백", "천"], ["", "만", "억", "조", "경", "해"]
    out, gi = [], 0
    while n:
        n, g = divmod(n, 10000)
        if g:
            s = "".join(digits[int(c)] + units[len(str(g)) - 1 - k] for k, c in enumerate(str(g)) if c != "0")
            out.append(s + big[gi])
        gi += 1
    return "".join(reversed(out))
