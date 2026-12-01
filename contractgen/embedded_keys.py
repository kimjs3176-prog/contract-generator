"""빌드할 때 넣은 조회용 인증키.

키는 소스에 두지 않는다. GitHub Actions 가 저장소 Secrets(KIPRIS_API_KEY, DATAGOKR_API_KEY)로
tools/embed_keys.py 를 돌려 contractgen/_build_keys.py 를 만들고 exe 에 넣는다.
파일 안의 값은 섞어 두어 문자열 검색으로 바로 보이지 않을 뿐, exe 를 풀면 꺼낼 수 있다 —
조회 전용 키에만 쓰고, 새면 발급처에서 재발급한다.
"""
from __future__ import annotations

import base64
import importlib

MODULE = "contractgen._build_keys"


def scramble(value: str, pad: bytes) -> str:
    data = value.encode("utf-8")
    return base64.b64encode(bytes(b ^ pad[i % len(pad)] for i, b in enumerate(data))).decode("ascii")


def unscramble(text: str, pad: bytes) -> str:
    data = base64.b64decode(text)
    return bytes(b ^ pad[i % len(pad)] for i, b in enumerate(data)).decode("utf-8")


def embedded(name: str, module: str = MODULE) -> str | None:
    """빌드 때 넣은 키. 없으면(소스로 실행 중이거나 Secrets 없이 빌드) None.
    module: 기본은 contractgen._build_keys."""
    try:
        mod = importlib.import_module(module)
    except ImportError:
        return None
    try:
        text = getattr(mod, "KEYS", {}).get(name)
        return unscramble(text, base64.b64decode(mod.PAD)) if text else None
    except Exception:  # noqa: BLE001 — 깨진 파일이면 없는 것으로
        return None
