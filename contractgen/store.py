"""설정 보관: %LOCALAPPDATA%/기술이전계약서 생성기/config.json (등록한 서식·저장 폴더·선택 사항)."""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

APP_NAME = "기술이전계약서 생성기"


def resource_path(*parts: str) -> Path:
    """프로그램에 들어 있는 파일 (exe 로 실행하면 _internal 아래, 소스로 실행하면 저장소 폴더)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base.joinpath(*parts)


def write_json(path: Path, data) -> None:
    """JSON 을 임시 파일에 다 쓴 뒤 한 번에 바꿔 넣는다 — 쓰는 도중 꺼져도(전원·강제 종료) 예전 파일이 깨지지 않는다."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def read_json(path: Path, default):
    """JSON 읽기. 없으면 default. 깨진 파일은 '<이름>.broken' 으로 남겨 두고 default — 다음 저장이 덮어써도
    예전 기록(등록한 서식·거래처)을 손으로 되살릴 수 있게."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return default
    try:
        data = json.loads(text)
    except ValueError:
        try:
            shutil.copyfile(path, path.with_name(path.name + ".broken"))
        except OSError:
            pass
        return default
    return data if isinstance(data, type(default)) else default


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
        return read_json(self.config_path, {})

    def set_config(self, **kv) -> None:
        cfg = self.config()
        cfg.update(kv)
        write_json(self.config_path, cfg)

    def del_config(self, key: str) -> None:
        cfg = self.config()
        cfg.pop(key, None)
        write_json(self.config_path, cfg)
