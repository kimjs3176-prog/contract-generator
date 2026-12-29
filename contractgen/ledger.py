"""만든 계약 목록 — 만든 계약서를 이 PC(contracts.json)에 적어 두고, 다시 불러와 고쳐 만들 수 있게 한다.

기록 하나: 만든 날·계약번호·실시권자(상호·사업자등록번호·대표자)·특허·실시기간·총예정실시료·서식·파일·입력 전체.
같은 실시권자·같은 특허·같은 실시기간으로 다시 만들면 앞 기록을 바꿔 적는다 (고쳐서 다시 만든 것).
오래 쌓아 두는 자료가 아니라 최근 작업을 다시 찾는 용도 — 가장 최근 KEEP 건만 남긴다.
"""
from __future__ import annotations

import datetime as _dt
import uuid
from pathlib import Path

from .store import read_json, write_json

KEEP = 300                                  # 이보다 많아지면 오래된 것부터 버린다

HEAD = ["만든 날", "계약번호", "상호", "사업자등록번호", "대표자", "특허", "발명의 명칭", "실시 시작일", "실시 종료일",
        "실시기간(년)", "총예정실시료(원)", "서식", "파일"]


def _path(lib) -> Path:
    return Path(lib.home) / "contracts.json"


def load(lib) -> list[dict]:
    return [r for r in read_json(_path(lib), []) if isinstance(r, dict)]


def _same(a: dict, b: dict) -> bool:
    return all(a.get(k) == b.get(k) for k in ("bizno", "patents", "start", "end")) and \
        (a.get("bizno") or a.get("company") == b.get("company"))


def add(lib, data, file: str = "", template: str = "", key: str = "", today: _dt.date | None = None,
        royalty: int | None = None) -> dict:
    """계약 한 건을 대장에 적는다 (data: ContractInput). royalty: 무상·전용 서식이면 셈한 예정 실시료 대신 적을 금액."""
    end = data.end
    rec = {"id": uuid.uuid4().hex[:10], "made": (today or _dt.date.today()).isoformat(), "key": key,
           "company": data.company, "bizno": data.bizno, "ceo": data.ceo,
           "patents": [p.application_number or p.register_number for p in data.patents],
           "registers": [p.register_number for p in data.patents],
           "titles": [p.title for p in data.patents],
           "start": data.start.isoformat() if data.start else "", "end": end.isoformat() if end else "",
           "years": data.years, "royalty": data.total_royalty if royalty is None else royalty, "template": template, "file": file,
           "input": _dump(data)}                      # 입력 전체 — 대장에서 불러오거나 갱신 계약을 만들 때 쓴다
    records = [r for r in load(lib) if not _same(r, rec)]
    records.append(rec)
    write_json(_path(lib), records[-KEEP:])
    return rec


def _dump(data) -> dict:
    iso = lambda d: d.isoformat() if d else ""       # noqa: E731
    return {"company": data.company, "ceo": data.ceo, "ceo_title": data.ceo_title, "bizno": data.bizno,
            "address": data.address, "start": iso(data.start), "years": data.years,
            "contract_date": iso(data.contract_date), "special": data.special,
            "phone": data.phone, "corp_no": data.corp_no, "apply_date": iso(data.apply_date), "basis": data.basis,
            "min_royalty": data.min_royalty, "consent": data.consent,
            "patents": [{"application_number": p.application_number, "register_number": p.register_number,
                         "title": p.title, "holder": p.holder, "application_date": iso(p.application_date),
                         "status": p.status}
                        for p in data.patents],
            "products": [{"name": p.name, "quantity": p.quantity, "unit": p.unit, "price": p.price, "share": p.share,
                          "base_rate": p.base_rate, "gov_share": p.gov_share, "patent_no": p.patent_no} for p in data.products]}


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
                     base_rate=num(p.get("base_rate"), float, 3.0), gov_share=num(p.get("gov_share"), float, 100.0),
                     patent_no=num(p.get("patent_no"), int, 0))
             for p in src.get("products") or [] if isinstance(p, dict)]
    return ContractInput(company=str(src.get("company") or ""), ceo=str(src.get("ceo") or ""),
                         ceo_title=str(src.get("ceo_title") or "대표이사"), bizno=str(src.get("bizno") or ""),
                         address=str(src.get("address") or ""), patents=pats, start=_day(src.get("start")),
                         years=max(1, num(src.get("years"), int, 1)), products=prods,
                         contract_date=_day(src.get("contract_date")), special=str(src.get("special") or ""),
                         phone=str(src.get("phone") or ""), corp_no=str(src.get("corp_no") or ""),
                         apply_date=_day(src.get("apply_date")), basis=str(src.get("basis") or ""),
                         min_royalty=num(src.get("min_royalty"), int, 0), consent=str(src.get("consent") or ""))


def has_input(rec: dict) -> bool:
    return isinstance(rec.get("input"), dict)


def remove(lib, ids) -> int:
    ids = set(ids)
    records = load(lib)
    keep = [r for r in records if r.get("id") not in ids]
    write_json(_path(lib), keep)
    return len(records) - len(keep)


def rows(records: list[dict]) -> list[list]:
    """엑셀로 내보낼 행 (머리행 포함)."""
    out = [list(HEAD)]
    for r in sorted(records, key=lambda r: (r.get("made") or "", r.get("company") or "")):
        out.append([r.get("made", ""), r.get("key", ""), r.get("company", ""), r.get("bizno", ""), r.get("ceo", ""),
                    ", ".join(r.get("patents") or []), " / ".join(t for t in (r.get("titles") or []) if t),
                    r.get("start", ""), r.get("end", ""), r.get("years", ""), r.get("royalty", 0),
                    r.get("template", ""), r.get("file", "")])
    return out
