"""거래처 기록: 한 번 넣은 사업자 정보(상호·대표자·직함·주소·개업일자)를 이 PC에 남겨 다음에 자동으로 채운다.

개인사업자는 공공 API 로 상호·대표자·주소를 찾을 수 없으므로, 직접 입력하거나 조회한 값을 사업자등록번호별로 기억한다.
파일: <설정 폴더>/partners.json  { "1234567890": {"bizno", "company", "ceo", "ceo_title", "address", "start_date", "updated"} }
"""
from __future__ import annotations

import datetime as _dt
import json
import re
from pathlib import Path

FIELDS = ("company", "ceo", "ceo_title", "address", "start_date")


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s or "")


def _path(lib) -> Path:
    return Path(lib.home) / "partners.json"


def load(lib) -> dict[str, dict]:
    try:
        data = json.loads(_path(lib).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(lib, data: dict) -> None:
    _path(lib).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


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
    rec = dict(data.get(d) or {})
    if verified and vals["ceo"]:
        rec["ceo_verified"] = vals["ceo"]
        rec["verified"] = _dt.date.today().isoformat()
    elif rec.get("ceo_verified") and vals["ceo"] and vals["ceo"] != rec["ceo_verified"]:
        vals["ceo"] = rec["ceo_verified"]                    # 확인된 현행 대표자를 지킨다
    rec.update({k: v for k, v in vals.items() if v})
    rec["bizno"] = f"{d[:3]}-{d[3:5]}-{d[5:]}"
    rec["updated"] = _dt.date.today().isoformat()
    data[d] = rec
    _save(lib, data)
    return True


def forget(lib, bizno: str) -> None:
    data = load(lib)
    if data.pop(_digits(bizno), None) is not None:
        _save(lib, data)


def by_company(lib) -> dict[str, dict]:
    """상호 → 기록 (자동완성용). 같은 상호가 여럿이면 가장 최근 것."""
    out: dict[str, dict] = {}
    for rec in sorted(load(lib).values(), key=lambda r: r.get("updated", "")):
        if rec.get("company"):
            out[rec["company"]] = rec
    return out


def current_ceo(lib, bizno: str) -> str:
    """국세청 진위확인으로 확인한 현행 대표자 (없으면 빈 글)."""
    return (get(lib, bizno) or {}).get("ceo_verified", "")


def fill(lib, data) -> list[str]:
    """ContractInput 의 빈 상호·대표자·주소(·직함)를 기록으로 채운다. 채운 항목 이름 목록."""
    rec = get(lib, data.bizno)
    if not rec:
        return []
    done = []
    for attr, key, label in (("company", "company", "상호"), ("ceo", "ceo", "대표자"), ("address", "address", "주소")):
        if not getattr(data, attr) and rec.get(key):
            setattr(data, attr, rec[key])
            done.append(label)
    return done
