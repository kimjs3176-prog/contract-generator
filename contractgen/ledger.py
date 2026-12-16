"""계약 대장 — 만든 계약서를 이 PC(contracts.json)에 적어 두고, 실시기간이 끝나 가는 계약을 알려 준다.

기록 하나: 만든 날·계약번호·실시권자(상호·사업자등록번호·대표자)·특허·실시기간·총예정실시료·서식·파일.
같은 실시권자·같은 특허·같은 실시기간으로 다시 만들면 앞 기록을 바꿔 적는다 (고쳐서 다시 만든 것).
"""
from __future__ import annotations

import datetime as _dt
import re
import uuid
from pathlib import Path

from .store import read_json, write_json

HEAD = ["만든 날", "계약번호", "상호", "사업자등록번호", "대표자", "특허", "발명의 명칭", "실시 시작일", "실시 종료일",
        "실시기간(년)", "총예정실시료(원)", "서식", "파일"]


def _path(lib) -> Path:
    return Path(lib.home) / "contracts.json"


def load(lib) -> list[dict]:
    return [r for r in read_json(_path(lib), []) if isinstance(r, dict)]


def _same(a: dict, b: dict) -> bool:
    return all(a.get(k) == b.get(k) for k in ("bizno", "patents", "start", "end")) and \
        (a.get("bizno") or a.get("company") == b.get("company"))


def add(lib, data, file: str = "", template: str = "", key: str = "", today: _dt.date | None = None) -> dict:
    """계약 한 건을 대장에 적는다 (data: ContractInput)."""
    end = data.end
    rec = {"id": uuid.uuid4().hex[:10], "made": (today or _dt.date.today()).isoformat(), "key": key,
           "company": data.company, "bizno": data.bizno, "ceo": data.ceo,
           "patents": [p.application_number or p.register_number for p in data.patents],
           "registers": [p.register_number for p in data.patents],
           "titles": [p.title for p in data.patents],
           "start": data.start.isoformat() if data.start else "", "end": end.isoformat() if end else "",
           "years": data.years, "royalty": data.total_royalty, "template": template, "file": file}
    records = [r for r in load(lib) if not _same(r, rec)]
    records.append(rec)
    write_json(_path(lib), records)
    return rec


def remove(lib, ids) -> int:
    ids = set(ids)
    records = load(lib)
    keep = [r for r in records if r.get("id") not in ids]
    write_json(_path(lib), keep)
    return len(records) - len(keep)


def end_date(rec: dict) -> _dt.date | None:
    try:
        return _dt.date.fromisoformat(rec.get("end") or "")
    except ValueError:
        return None


def _months_later(d: _dt.date, months: int) -> _dt.date:
    y, m = divmod(d.month - 1 + months, 12)
    y += d.year
    for day in (d.day, 30, 29, 28):
        try:
            return _dt.date(y, m + 1, day)
        except ValueError:
            continue
    return d


def renewed(rec: dict, records: list[dict]) -> bool:
    """같은 실시권자가 같은 특허로 더 늦게 끝나는 계약을 맺었으면 (갱신했으면) True."""
    biz = re.sub(r"\D", "", rec.get("bizno") or "")
    mine, end = set(rec.get("patents") or []), rec.get("end") or ""
    for o in records:
        if o is rec or (o.get("end") or "") <= end:
            continue
        if biz and re.sub(r"\D", "", o.get("bizno") or "") != biz:
            continue
        if not biz and o.get("company") != rec.get("company"):
            continue
        if mine & set(o.get("patents") or []):
            return True
    return False


def expiring(records: list[dict], months: int = 3, today: _dt.date | None = None) -> list[dict]:
    """오늘부터 months 개월 안에 실시기간이 끝나는 계약 (이미 끝났거나 갱신한 계약은 뺀다), 빨리 끝나는 순."""
    today = today or _dt.date.today()
    limit = _months_later(today, months)
    out = [r for r in records if (e := end_date(r)) and today <= e <= limit and not renewed(r, records)]
    return sorted(out, key=lambda r: r["end"])


def state(rec: dict, records: list[dict], months: int = 3, today: _dt.date | None = None) -> str:
    """'끝남' / '갱신함' / '곧 끝남 (D-n)' / '' (진행 중)."""
    today = today or _dt.date.today()
    e = end_date(rec)
    if e is None:
        return ""
    if renewed(rec, records):
        return "갱신함"
    if e < today:
        return "끝남"
    if e <= _months_later(today, months):
        return f"곧 끝남 (D-{(e - today).days})"
    return ""


def rows(records: list[dict]) -> list[list]:
    """엑셀로 내보낼 행 (머리행 포함)."""
    out = [list(HEAD)]
    for r in sorted(records, key=lambda r: (r.get("made") or "", r.get("company") or "")):
        out.append([r.get("made", ""), r.get("key", ""), r.get("company", ""), r.get("bizno", ""), r.get("ceo", ""),
                    ", ".join(r.get("patents") or []), " / ".join(t for t in (r.get("titles") or []) if t),
                    r.get("start", ""), r.get("end", ""), r.get("years", ""), r.get("royalty", 0),
                    r.get("template", ""), r.get("file", "")])
    return out
