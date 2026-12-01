"""빌드 전에 조회용 인증키(contractgen/_build_keys.py)와 업데이트용 GitHub 토큰(contractgen/_build_update.py)을
만든다 (GitHub Actions 전용). 환경변수 KIPRIS_API_KEY, DATAGOKR_API_KEY, UPDATE_GITHUB_TOKEN 을 읽어 섞은 값으로 적고,
값이 없으면 그 파일을 만들지 않는다(그러면 조회는 직접 입력, 자동 업데이트는 꺼짐). 키 값은 화면에 찍지 않는다.
    python tools/embed_keys.py
"""
import os
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from contractgen.embedded_keys import scramble  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "contractgen" / "_build_keys.py"
ENV = {"kipris": "KIPRIS_API_KEY", "datagokr": "DATAGOKR_API_KEY"}
UPDATE_OUT = OUT.with_name("_build_update.py")
UPDATE_ENV = {"github": "UPDATE_GITHUB_TOKEN"}


def _write(out: Path, env: dict, what: str) -> None:
    import base64
    pad = secrets.token_bytes(32)
    keys = {name: scramble(os.environ[e].strip(), pad) for name, e in env.items() if os.environ.get(e, "").strip()}
    if not keys:
        print(f"넣을 {what}이(가) 없습니다 (Secrets 미등록).")
        out.unlink(missing_ok=True)
        return
    out.write_text("# 빌드할 때 만든 파일 — 저장소에 올리지 않는다\n"
                   f"PAD = {base64.b64encode(pad).decode()!r}\nKEYS = {keys!r}\n", encoding="utf-8")
    print(f"넣은 {what}:", ", ".join(env[n] for n in keys))


def main() -> int:
    _write(OUT, ENV, "조회용 인증키")
    _write(UPDATE_OUT, UPDATE_ENV, "업데이트 토큰")
    return 0


if __name__ == "__main__":
    sys.exit(main())
