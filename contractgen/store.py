"""설정 보관: %LOCALAPPDATA%/기술이전계약서 생성기/config.json (등록한 서식·저장 폴더·선택 사항)."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

APP_NAME = "기술이전계약서 생성기"


def resource_path(*parts: str) -> Path:
    """프로그램에 들어 있는 파일 (exe 로 실행하면 _internal 아래, 소스로 실행하면 저장소 폴더)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base.joinpath(*parts)


def default_home() -> Path:
    if os.environ.get("CONTRACT_HOME"):
        return Path(os.environ["CONTRACT_HOME"])
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / APP_NAME
    return Path.home() / ".contract-generator"


class Library:
    """설정 파일 하나."""

    def __init__(self, home: str | Path | None = None):
        self.home = Path(home) if home else default_home()
        self.home.mkdir(parents=True, exist_ok=True)

    @property
    def config_path(self) -> Path:
        return self.home / "config.json"

    def config(self) -> dict:
        try:
            return json.loads(self.config_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def set_config(self, **kv) -> None:
        cfg = self.config()
        cfg.update(kv)
        self.config_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")

    def del_config(self, key: str) -> None:
        cfg = self.config()
        cfg.pop(key, None)
        self.config_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
