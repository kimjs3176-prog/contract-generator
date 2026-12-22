"""'한 건 만들기'에 입력하던 내용 임시 저장 — 창을 닫거나 PC 가 꺼져도 다음에 켤 때 이어서 할 수 있게.

창(프로세스)마다 'draft-번호.json' 하나. 켜져 있는 다른 창의 것은 건드리지 않는다. 계약서를 만들거나 비우면 지운다."""
from __future__ import annotations

import os
from pathlib import Path

from .store import read_json, write_json


def path(lib, pid: int | None = None) -> Path:
    return Path(lib.home) / f"draft-{pid or os.getpid()}.json"


def has_content(data) -> bool:
    """다시 불러올 만한 입력이 있는지 (처음 화면의 기본값 — 날짜·기간·비율 — 만 있으면 없음)."""
    return bool(data.company or data.ceo or data.bizno or data.address or data.special or data.patents
                or any(p.name or p.quantity or p.price for p in data.products))


def save(lib, state: dict | None, pid: int | None = None) -> None:
    """state 를 적는다. None 이면 지운다. 못 적어도(디스크 가득 등) 입력은 그대로 하게 둔다."""
    try:
        if state is None:
            path(lib, pid).unlink(missing_ok=True)
        else:
            write_json(path(lib, pid), state)
    except OSError:
        pass


def leftover(lib, pid: int | None = None) -> tuple[Path, dict] | None:
    """꺼진 창이 남긴 가장 최근 입력 (파일, 내용). 켜져 있는 다른 창의 것은 뺀다."""
    from .updater import other_running
    other_running(lib, pid)                              # 꺼진 창의 표식을 치운다 → 남은 표식은 켜진 창
    found = []
    for p in Path(lib.home).glob("draft-*.json"):
        no = p.stem[len("draft-"):]
        if p != path(lib, pid) and (Path(lib.home) / f"running-{no}.lock").exists():
            continue
        try:
            found.append((p.stat().st_mtime, p))
        except OSError:
            continue
    for _, p in sorted(found, reverse=True):
        state = read_json(p, {})
        if isinstance(state.get("input"), dict):
            return p, state
    return None
