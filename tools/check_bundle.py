"""PyInstaller 로 만든 exe 안에 어떤 모듈이 들었는지 확인한다 (CI 전용).
    python tools/check_bundle.py <exe> --has contractgen._build_keys
    python tools/check_bundle.py <exe> --lacks contractgen._build_keys
"""
import sys

from PyInstaller.archive.readers import CArchiveReader


def modules(exe: str) -> set[str]:
    arch = CArchiveReader(exe)
    names = set()
    for name in arch.toc:
        if name.endswith(".pyz") or name.startswith("PYZ"):
            names |= set(arch.open_embedded_archive(name).toc)
    return names


def main(argv) -> int:
    exe, mode, mod = argv[1], argv[2], argv[3]
    mods = modules(exe)
    if not mods:
        print(f"{exe}: 모듈 목록을 읽지 못했습니다")
        return 1
    found = mod in mods
    print(f"{exe}: {mod} {'있음' if found else '없음'} (모듈 {len(mods)}개)")
    return 0 if found == (mode == "--has") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
