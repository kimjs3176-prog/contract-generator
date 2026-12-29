"""거래처 기록: 한 번 넣은 사업자 정보(상호·대표자·직함·주소·개업일자·연락처·법인등록번호)를 이 PC에 남겨 다음에 자동으로 채운다.

개인사업자는 공공 API 로 상호·대표자·주소를 찾을 수 없으므로, 직접 입력하거나 조회한 값을 사업자등록번호별로 기억한다.
파일: <설정 폴더>/partners.json  { "1234567891": {"bizno", "company", "ceo", "ceo_title", "address", "start_date", "updated"} }
"""
from __future__ import annotations

import datetime as _dt
import re
from pathlib import Path

from .contract import bizno_ok
from .store import read_json, write_json
from .xlsx import date_value

FIELDS = ("company", "ceo", "ceo_title", "address", "start_date", "phone", "corp_no")
HEAD = ["상호", "사업자등록번호", "대표자", "대표자 직함", "주소", "개업일자", "대표자 확인일", "마지막 저장일",
        "연락처", "법인등록번호"]      # 엑셀 머리행


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s or "")


def _path(lib) -> Path:
    return Path(lib.home) / "partners.json"


def load(lib) -> dict[str, dict]:
    return read_json(_path(lib), {})


def _save(lib, data: dict) -> None:
    write_json(_path(lib), data)


def get(lib, bizno: str) -> dict | None:
    d = _digits(bizno)
    return load(lib).get(d) if len(d) == 10 else None


def remember(lib, bizno: str, verified: bool = False, **values) -> bool:
    """사업자 정보를 남긴다. 빈 값은 예전 값을 지우지 않는다. 남겼으면 True.
    verified: 국세청 진위확인을 통과한 값 — 대표자를 '현행 대표자'로 기억하고, 확인 안 된 값(조회 결과 등)으로는
    그 대표자를 덮어쓰지 않는다 (기업정보·국민연금 자료는 대표자가 바뀐 뒤에도 예전 대표자가 남아 있을 수 있다)."""
    d = _digits(bizno)
    if len(d) != 10:
        return False
    vals = {k: (values.get(k) or "").strip() for k in FIELDS}
    if not vals["company"]:
        return False
    data = load(lib)
    _merge(data, d, vals, verified)
    _save(lib, data)
    return True


def _merge(data: dict, d: str, vals: dict, verified: bool = False) -> None:
    rec = data.get(d) or {}
    changes = {k: v for k, v in vals.items() if v}
    if not verified and rec.get("ceo_verified") and "ceo" in changes:
        changes["ceo"] = rec["ceo_verified"]  # 날짜가 바뀌어 확인이 풀려도 이번 입력에서 이름은 지킨다
    data[d] = _updated_record(rec, d, changes, verified=verified)


def _updated_record(previous: dict, d: str, vals: dict, *, number_changed: bool = False, verified: bool = False) -> dict:
    """빈 칸과 대표자 보호를 처리한 뒤 실제 저장할 값으로 국세청 확인의 유효성을 판단한다."""
    rec = {**previous, **vals}
    if verified and vals.get("ceo"):
        rec["ceo_verified"] = vals["ceo"]
        rec["verified"] = _dt.date.today().isoformat()
    elif (number_changed or not previous.get("ceo_verified") or rec.get("ceo") != previous["ceo_verified"]
          or _digits_of_day(rec.get("start_date")) != _digits_of_day(previous.get("start_date"))):
        rec.pop("ceo_verified", None)
        rec.pop("verified", None)
    rec["bizno"] = f"{d[:3]}-{d[3:5]}-{d[5:]}"
    rec["updated"] = _dt.date.today().isoformat()
    return rec


def forget(lib, *biznos: str) -> int:
    """기록을 지운다. 지운 수."""
    data = load(lib)
    n = sum(data.pop(_digits(b), None) is not None for b in biznos)
    if n:
        _save(lib, data)
    return n


# ---------------------------------------------------------------- 거래처 목록 화면
def records(lib) -> list[dict]:
    """목록에 보일 기록 (상호 순). 'bizno' 가 빠진 기록은 열쇠로 채운다."""
    out = [dict(r, bizno=r.get("bizno") or k) for k, r in load(lib).items() if isinstance(r, dict)]
    return sorted(out, key=lambda r: (r.get("company") or "", r["bizno"]))


def edit(lib, old_bizno: str, bizno: str, **values) -> None:
    """목록 화면에서 사람이 고친 값으로 바꾼다 (remember 와 달리 빈 값도 그대로 — 지운 칸은 지워진다). old_bizno 가 비면 새로.
    국세청 확인은 사업자번호·대표자·개업일자가 그대로일 때만 남는다. 저장할 수 없으면 ValueError(사람이 읽을 까닭)."""
    d, old = _digits(bizno), _digits(old_bizno)
    vals = {k: (values.get(k) or "").strip() for k in FIELDS}
    if not vals["company"]:
        raise ValueError("상호를 넣으세요.")
    if len(d) != 10:
        raise ValueError("사업자등록번호는 숫자 10자리입니다 (예: 123-45-67890).")
    if vals["start_date"]:
        day = date_value(vals["start_date"])
        if day is None:
            raise ValueError("개업일자를 2019. 3. 5. 처럼 넣으세요 (모르면 비워 두세요).")
        vals["start_date"] = f"{day.year}. {day.month}. {day.day}."
    data = load(lib)
    if d != old and d in data:
        raise ValueError(f"같은 사업자등록번호의 거래처가 이미 있어요: {data[d].get('company') or '(상호 없음)'}")
    rec = _updated_record(data.get(old) or {}, d, vals, number_changed=d != old)
    data.pop(old, None)
    data[d] = rec
    _save(lib, data)


def _digits_of_day(text) -> str:
    text = str(text or "").strip()
    day = date_value(text)
    return day.isoformat() if day else text


def rows(recs: list[dict]) -> list[list]:
    """엑셀로 내보낼 행 (머리행 포함). 그대로 다시 가져올 수 있다."""
    return [list(HEAD)] + [[r.get(k) or "" for k in ("company", "bizno", "ceo", "ceo_title", "address", "start_date",
                                                    "verified", "updated", "phone", "corp_no")] for r in recs]


def import_rows(lib, table: list[list[str]]) -> tuple[int, int, list[str]]:
    """엑셀 행들을 거래처 기록에 합친다 → (새로 넣은 수, 고친 수, 확인할 점).
    빈 칸은 있던 값을 지우지 않고, 국세청으로 확인된 대표자는 그대로 둔다. '대표자 확인일'은 가져오지 않는다 (확인은 이 PC에서)."""
    squash = lambda s: re.sub(r"\s", "", s or "")       # noqa: E731
    names = {squash(h): k for h, k in zip(HEAD, ("company", "bizno", "ceo", "ceo_title", "address", "start_date",
                                                         None, None, "phone", "corp_no")) if k}
    at = next((i for i, r in enumerate(table) if {"상호", "사업자등록번호"} <= {squash(c) for c in r}), None)
    if at is None:
        raise ValueError("'상호'와 '사업자등록번호' 머리글이 있는 줄을 찾지 못했어요. [엑셀로 내보내기]로 만든 파일의 꼴로 적어 주세요.")
    cols: dict[str, int] = {}
    for i, c in enumerate(table[at]):
        if squash(c) in names:
            cols.setdefault(names[squash(c)], i)
    data = load(lib)
    before, new, changed, notes = data.copy(), set(), set(), []
    for n, row in enumerate(table[at + 1:], start=at + 2):
        v = {k: row[i].strip() if i < len(row) else "" for k, i in cols.items()}
        v = {k: "" if x.startswith("#") else x for k, x in v.items()}          # 수식 오류(#N/A 등)는 빈 칸으로
        if not any(v.values()):
            continue
        d = _digits(v["bizno"])
        if len(d) != 10 or not v["company"]:
            notes.append(f"{n}행: " + ("상호가 없어" if len(d) == 10 else f"사업자등록번호 '{v['bizno']}'가 10자리가 아니라") + " 건너뛰었어요")
            continue
        if not bizno_ok(d):
            notes.append(f"{n}행: 사업자등록번호 {v['bizno']}의 검증번호가 맞지 않아요 (넣었으니 확인하세요)")
        vals = {k: v.get(k, "") for k in FIELDS}
        if vals["start_date"]:
            day = date_value(vals["start_date"])
            if day is None:
                notes.append(f"{n}행: 개업일자 '{vals['start_date']}'을(를) 날짜로 읽지 못해 뺐어요")
            vals["start_date"] = f"{day.year}. {day.month}. {day.day}." if day else ""
        # 같은 번호가 여러 행이면 앞 행에서 개업일자가 바뀐 뒤에도 가져오기 전의 대표자를 지킨다.
        kept = (before.get(d) or {}).get("ceo_verified")
        if kept and vals["ceo"] and vals["ceo"] != kept:
            notes.append(f"{n}행: 대표자는 국세청으로 확인된 '{kept}'을(를) 그대로 뒀어요 (엑셀: '{vals['ceo']}')")
            vals["ceo"] = kept
        _merge(data, d, vals)
        (changed if d in before else new).add(d)
    if new or changed:
        _save(lib, data)
    return len(new), len(changed), notes


def _plain(text) -> str:
    """상호·이름·주소를 견줄 꼴: 띄어쓰기·대소문자·'주식회사'·'(주)'·'㈜' 차이는 없는 것으로."""
    return re.sub(r"\s|주식회사|\(주\)|㈜", "", str(text or "")).lower()


def search(lib, field: str, text: str, limit: int = 12) -> list[dict]:
    """한 칸(field)에 일부만 적은 글로 거래처 기록 찾기 — 그 글로 시작하는 것 먼저, 그다음 최근 기록부터.
    번호 칸(사업자등록번호·연락처·법인등록번호)은 숫자만 보고 두 자리부터, 주소도 두 글자부터 찾는다."""
    number = field in ("bizno", "phone", "corp_no")
    flat = _digits if number else _plain
    word = flat(text)
    if len(word) < (2 if number or field == "address" else 1):
        return []
    hits = []
    for rec in records(lib):
        rec["ceo"] = rec.get("ceo_verified") or rec.get("ceo") or ""        # 국세청으로 확인된 현행 대표자가 먼저
        value = flat(rec.get(field))
        if word in value:
            hits.append((value.startswith(word), rec.get("updated") or "", rec))
    hits.sort(key=lambda h: h[1], reverse=True)
    hits.sort(key=lambda h: not h[0])
    return [rec for _, _, rec in hits[:limit]]


def current_ceo(lib, bizno: str) -> str:
    """국세청 진위확인으로 확인한 현행 대표자 (없으면 빈 글)."""
    return (get(lib, bizno) or {}).get("ceo_verified", "")


def fill(lib, data) -> list[str]:
    """ContractInput 의 빈 상호·대표자·주소(·직함)를 기록으로 채운다. 채운 항목 이름 목록."""
    rec = get(lib, data.bizno)
    if not rec:
        return []
    done = []
    for attr, key, label in (("company", "company", "상호"), ("ceo", "ceo", "대표자"), ("address", "address", "주소"),
                             ("phone", "phone", "연락처"), ("corp_no", "corp_no", "법인등록번호")):
        if not getattr(data, attr) and rec.get(key):
            setattr(data, attr, rec[key])
            done.append(label)
    return done
