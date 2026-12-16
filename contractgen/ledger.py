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
           "years": data.years, "royalty": data.total_royalty, "template": template, "file": file,
           "input": _dump(data)}                      # 입력 전체 — 대장에서 불러오거나 갱신 계약을 만들 때 쓴다
    records = [r for r in load(lib) if not _same(r, rec)]
    records.append(rec)
    write_json(_path(lib), records)
    return rec


def _dump(data) -> dict:
    iso = lambda d: d.isoformat() if d else ""       # noqa: E731
    return {"company": data.company, "ceo": data.ceo, "ceo_title": data.ceo_title, "bizno": data.bizno,
            "address": data.address, "start": iso(data.start), "years": data.years,
            "contract_date": iso(data.contract_date), "special": data.special,
            "patents": [{"application_number": p.application_number, "register_number": p.register_number,
                         "title": p.title, "holder": p.holder, "application_date": iso(p.application_date),
                         "status": p.status}
                        for p in data.patents],
            "products": [{"name": p.name, "quantity": p.quantity, "unit": p.unit, "price": p.price, "share": p.share,
                          "base_rate": p.base_rate, "gov_share": p.gov_share} for p in data.products]}


def _day(s) -> _dt.date | None:
    try:
        return _dt.date.fromisoformat(s or "")
    except (TypeError, ValueError):
        return None


def to_input(rec: dict):
    """대장 기록 → ContractInput. 입력 전체를 적기 전(1.7.1 까지)의 기록은 대장에 있는 것만 (제품·주소는 빈칸)."""
    from .contract import ContractInput, PatentRow, Product
    src = rec.get("input")
    if not isinstance(src, dict):
        nums, regs, titles = (rec.get(k) or [] for k in ("patents", "registers", "titles"))
        pats = [PatentRow(application_number="" if (i < len(regs) and regs[i] == n) else n,
                          register_number=regs[i] if i < len(regs) else "", title=titles[i] if i < len(titles) else "")
                for i, n in enumerate(nums)]
        try:
            years = max(1, int(rec.get("years") or 1))
        except (TypeError, ValueError):
            years = 1
        return ContractInput(company=rec.get("company") or "", ceo=rec.get("ceo") or "", bizno=rec.get("bizno") or "",
                             patents=pats, start=_day(rec.get("start")), years=years)

    def num(v, kind, default):
        try:
            return kind(v)
        except (TypeError, ValueError):
            return default
    pats = [PatentRow(application_number=str(p.get("application_number") or ""),
                      register_number=str(p.get("register_number") or ""), title=str(p.get("title") or ""),
                      holder=str(p.get("holder") or ""), application_date=_day(p.get("application_date")),
                      status=str(p.get("status") or ""))
            for p in src.get("patents") or [] if isinstance(p, dict)]
    prods = [Product(name=str(p.get("name") or ""), quantity=num(p.get("quantity"), int, 0), unit=str(p.get("unit") or "개"),
                     price=num(p.get("price"), int, 0), share=num(p.get("share"), float, 0.0),
                     base_rate=num(p.get("base_rate"), float, 3.0), gov_share=num(p.get("gov_share"), float, 100.0))
             for p in src.get("products") or [] if isinstance(p, dict)]
    return ContractInput(company=str(src.get("company") or ""), ceo=str(src.get("ceo") or ""),
                         ceo_title=str(src.get("ceo_title") or "대표이사"), bizno=str(src.get("bizno") or ""),
                         address=str(src.get("address") or ""), patents=pats, start=_day(src.get("start")),
                         years=max(1, num(src.get("years"), int, 1)), products=prods,
                         contract_date=_day(src.get("contract_date")), special=str(src.get("special") or ""))


def renewal(rec: dict):
    """갱신 계약의 입력 — 같은 내용에 실시 시작일만 앞 계약이 끝난 다음 날로 (계약일은 비운다)."""
    data = to_input(rec)
    end = end_date(rec) or data.end
    if end is not None:
        data.start = end + _dt.timedelta(days=1)
    data.contract_date = None
    return data


def renewal_entries(records: list[dict]) -> list[tuple[str, str, object]]:
    """갱신할 계약들 → 엑셀 일괄 양식에 적을 (계약번호, 서식, 입력). 계약번호가 없거나 겹치면 '갱신-n'."""
    out, used = [], set()
    for n, rec in enumerate(records, start=1):
        key = str(rec.get("key") or "").strip()
        if not key or key in used:
            key = f"갱신-{n}"
        used.add(key)
        data = renewal(rec)
        for p in data.patents:
            p.status = ""                              # 상태는 다시 조회해야 한다
        out.append((key, rec.get("template") or "", data))
    return out


def backup_bytes(lib) -> bytes:
    import json
    return json.dumps({"app": "contract-generator", "kind": "ledger", "records": load(lib)},
                      ensure_ascii=False, indent=1).encode("utf-8")


def restore(lib, data: bytes) -> tuple[int, int]:
    """백업 파일의 계약을 이 PC 대장에 합친다 → (더한 수, 이미 있어 건너뛴 수). 대장 백업이 아니면 ValueError."""
    import json
    try:
        doc = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as e:
        raise ValueError("계약 대장 백업 파일이 아니에요.") from e
    recs = doc.get("records") if isinstance(doc, dict) else doc
    if not isinstance(recs, list) or (isinstance(doc, dict) and doc.get("kind") not in (None, "ledger")):
        raise ValueError("계약 대장 백업 파일이 아니에요.")
    mine = load(lib)
    ids = {r.get("id") for r in mine}
    added = skipped = 0
    for r in recs:
        if not isinstance(r, dict) or not (r.get("company") or r.get("bizno")) or not isinstance(r.get("patents", []), list):
            continue
        if r.get("id") in ids or any(_same(m, r) for m in mine):
            skipped += 1
            continue
        if not r.get("id"):
            r = {**r, "id": uuid.uuid4().hex[:10]}
        mine.append(r)
        ids.add(r["id"])
        added += 1
    if added:
        write_json(_path(lib), mine)
    return added, skipped


def has_input(rec: dict) -> bool:
    return isinstance(rec.get("input"), dict)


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
