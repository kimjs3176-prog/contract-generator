"""조회용 인증키 보관: 사용자가 [인증키 설정…]에서 넣은 키를 운영체제의 안전한 저장소(Windows 자격 증명 관리자 등)에,
안전한 저장소가 없는 PC에서만 설정 파일(config.json)에 둔다. 없으면 환경변수를 쓴다.
프로그램(배포 파일)에는 키를 넣지 않는다 — 각자 KIPRIS Plus·공공데이터포털에서 발급받아 넣는다.
"""
from __future__ import annotations

import os
import sys

SERVICE = "기술이전계약서 생성기"
LEGACY_SERVICE = "문서의달인"            # 문서의달인 안에 있던 시절 저장한 키도 읽는다


def _store():
    """쓸 수 있는 keyring 모듈, 없으면 None."""
    try:
        import keyring
        from keyring.errors import KeyringError
    except ImportError:
        return None
    try:
        backend = keyring.get_keyring()
        name = type(backend).__module__ + "." + type(backend).__name__
        if "fail" in name or "null" in name.lower() or getattr(backend, "priority", 1) <= 0:
            return None
        keyring.get_password(SERVICE, "__probe__")
        return keyring
    except (KeyringError, RuntimeError, OSError):
        return None
    except Exception:  # noqa: BLE001 — 백엔드마다 다른 오류
        return None


def store_name() -> str:
    if _store() is None:
        return "설정 파일"
    return "Windows 자격 증명 관리자" if sys.platform == "win32" else "시스템 키 저장소"


# ---------------------------------------------------------------- 다른 API 키 (특허·공공데이터)
SECRETS = {"kipris": "kipris_api_key", "datagokr": "datagokr_api_key"}


def get_secret(lib, name: str) -> str | None:
    """KIPRIS Plus·공공데이터포털 키. 직접 넣은 키(안전한 저장소 → 설정 파일) → 환경변수(KIPRIS_API_KEY,
    DATAGOKR_API_KEY) 순."""
    return _own_secret(lib, name) or os.environ.get(f"{name.upper()}_API_KEY")


def secret_source(lib, name: str) -> str:
    """'직접 넣은 키' / '환경변수' / '' (없음)."""
    if _own_secret(lib, name):
        return "직접 넣은 키"
    return "환경변수" if os.environ.get(f"{name.upper()}_API_KEY") else ""


def _own_secret(lib, name: str) -> str | None:
    account = SECRETS[name]
    kr = _store()
    if kr is not None:
        for service in (SERVICE, LEGACY_SERVICE):
            try:
                key = kr.get_password(service, account)
                if key:
                    return key
            except Exception:  # noqa: BLE001
                pass
    if lib is not None and lib.config().get(account):
        return lib.config()[account]
    return None


def set_secret(lib, name: str, value: str) -> str:
    account = SECRETS[name]
    value = (value or "").strip()
    kr = _store()
    if kr is not None:
        try:
            if value:
                kr.set_password(SERVICE, account, value)
            else:
                try:
                    kr.delete_password(SERVICE, account)
                except Exception:  # noqa: BLE001
                    pass
            if account in lib.config():
                lib.del_config(account)
            return store_name()
        except Exception:  # noqa: BLE001
            pass
    lib.set_config(**{account: value})
    return "설정 파일"
