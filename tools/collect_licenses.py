#!/usr/bin/env python3
"""배포 파일에 넣을 오픈소스 라이선스 모음을 만든다.

requirements.txt 의 라이브러리와 그것들이 실제로 쓰는 라이브러리(이 PC·이 OS 기준)를 따라가며
설치된 패키지 안의 LICENSE·COPYING·NOTICE·AUTHORS 파일을 그대로 복사하고,
이름·버전·라이선스·출처를 적은 THIRD_PARTY_NOTICES.txt 를 만든다. 빌드할 때마다 실행해 버전과 맞춘다.

    python tools/collect_licenses.py <출력폴더>
"""
from __future__ import annotations

import importlib.metadata as md
import re
import shutil
import sys
from pathlib import Path

from packaging.markers import default_environment
from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parent.parent
LICENSE_FILE = re.compile(r"(^|/)(LICEN[CS]E|COPYING|NOTICE|AUTHORS)[^/]*$", re.I)
SOURCE_EXT = (".py", ".pyc", ".pyi", ".so", ".pyd", ".dll")
# 라이선스 파일을 싣지 않은 패키지에 넣을 공식 전문 (assets/licenses 에 FSF 원문 그대로)
EXTRA_TEXTS = {"pyside6": ["LGPL-3.0.txt", "GPL-3.0.txt"], "shiboken6": ["LGPL-3.0.txt", "GPL-3.0.txt"]}

QT_NOTE = """\
Qt / PySide6 / shiboken6 — GNU LGPL v3
  이 프로그램은 Qt for Python(PySide6)을 수정하지 않고 그대로 씁니다.
  Qt 라이브러리 파일은 프로그램 폴더의 _internal/PySide6 안에 따로 들어 있어, 같은 버전의 다른 Qt 빌드로
  바꿔 끼울 수 있습니다(LGPL 제4조).
  소스: https://download.qt.io/official_releases/  ·  https://code.qt.io/cgit/pyside/pyside-setup.git
  라이선스 전문: licenses/PySide6/ (LGPL-3.0, GPL-3.0 사본 포함)
"""

FONT_NOTE = """\
Pretendard (글꼴) — SIL Open Font License 1.1
  Copyright (c) 2021, Kil Hyung-jin (https://github.com/orioncactus/pretendard)
  화면 글꼴로 함께 배포합니다. 라이선스 전문: assets/fonts/LICENSE.txt
"""


def _name(req: str) -> str:
    return re.split(r"[<>=!~;\[ ]", req.strip(), maxsplit=1)[0]


def closure(roots: list[str]) -> list[md.Distribution]:
    """roots 와, 이 환경에서 실제로 필요한(추가 기능 extra 가 아닌) 의존성을 모두."""
    env = default_environment()
    seen: dict[str, md.Distribution] = {}
    todo = list(roots)
    while todo:
        name = todo.pop()
        key = re.sub(r"[-_.]+", "-", name).lower()
        if key in seen:
            continue
        try:
            dist = md.distribution(name)
        except md.PackageNotFoundError:
            continue
        seen[key] = dist
        for r in dist.requires or []:
            req = Requirement(r)
            if req.marker is None or req.marker.evaluate({**env, "extra": ""}):
                todo.append(req.name)
    return sorted(seen.values(), key=lambda d: d.metadata["Name"].lower())


def license_name(dist: md.Distribution) -> str:
    m = dist.metadata
    expr = m.get("License-Expression")
    if expr:
        return expr
    lic = (m.get("License") or "").strip()
    if lic and len(lic) < 80 and "\n" not in lic:
        return lic
    cls = [c.split("::")[-1].strip() for c in (m.get_all("Classifier") or []) if c.startswith("License ::")]
    return ", ".join(cls) or "(패키지 정보에 없음 — 아래 라이선스 파일 참고)"


def homepage(dist: md.Distribution) -> str:
    m = dist.metadata
    for v in m.get_all("Project-URL") or []:
        label, _, url = v.partition(",")
        if label.strip().lower() in ("source", "source code", "repository", "homepage", "home"):
            return url.strip()
    return (m.get("Home-page") or "").strip()


def main(out: str) -> int:
    out_dir = Path(out)
    lic_dir = out_dir / "licenses"
    if lic_dir.exists():
        shutil.rmtree(lic_dir)
    lic_dir.mkdir(parents=True)
    roots = [_name(l) for l in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
             if l.strip() and not l.startswith("#")]
    lines = ["기술이전계약서 생성기 — 함께 배포하는 오픈소스 구성 요소", "=" * 50, "",
             "이 프로그램에는 아래 오픈소스 소프트웨어가 들어 있습니다. 각 라이선스 전문은 licenses/ 폴더에 있습니다.", "",
             QT_NOTE, FONT_NOTE, "-" * 44, ""]
    missing = []
    for dist in closure(roots):
        name, ver = dist.metadata["Name"], dist.version
        copied = []
        for f in dist.files or []:
            rel = str(f).replace("\\", "/")
            if LICENSE_FILE.search(rel) and not rel.lower().endswith(SOURCE_EXT):
                src = Path(dist.locate_file(f))
                if src.is_file():
                    # 같은 이름(LICENSE)이 여러 곳에 있을 수 있어 패키지 안 경로를 이름에 담는다
                    flat = rel.split(".dist-info/", 1)[-1].replace("/", "__")
                    dst = lic_dir / name / flat
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(src, dst)
                    copied.append(dst.name)
        base = re.sub(r"[-_.]+", "-", name).lower().split("-")[0]
        for text in EXTRA_TEXTS.get(base, []):
            dst = lic_dir / name / text
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / "assets" / "licenses" / text, dst)
            copied.append(text)
        if not copied:
            missing.append(name)
        lines.append(f"{name} {ver}")
        lines.append(f"  라이선스: {license_name(dist)}")
        if homepage(dist):
            lines.append(f"  출처: {homepage(dist)}")
        lines.append(f"  전문: licenses/{name}/" + (", ".join(copied) if copied else " (패키지에 라이선스 파일이 없음)"))
        lines.append("")
    (out_dir / "THIRD_PARTY_NOTICES.txt").write_text("\n".join(lines), encoding="utf-8")
    print(f"{len(closure(roots))}개 구성 요소, 라이선스 파일 없는 것: {', '.join(missing) or '없음'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "build/notices"))
