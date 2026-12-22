"""기술이전계약서 생성기 화면 실행.

설정(등록한 서식·저장 폴더)은 %LOCALAPPDATA%/기술이전계약서 생성기 에 둔다 (문서의달인 안에 있던 시절과 같은 곳).
조회용 인증키는 빌드 때 넣은 키를 쓰고, [인증키 설정…]에서 직접 넣은 키가 있으면 그것을 먼저 쓴다.
"""
from __future__ import annotations

import sys

from . import __version__
from .store import APP_NAME


def run(argv=None) -> int:
    from PySide6.QtWidgets import QApplication

    from .contract_gui import ContractDialog
    from .store import Library
    from .ui import QSS, KeyboardFocusOnly, app_icon, load_fonts

    app = QApplication(argv or sys.argv)
    app.setApplicationName(APP_NAME)
    load_fonts()
    app.setStyleSheet(QSS)
    app._focus_filter = KeyboardFocusOnly(app)
    app.installEventFilter(app._focus_filter)
    app.setWindowIcon(app_icon())
    lib = Library()
    if getattr(sys, "frozen", False) and _apply_staged(app, lib):
        return 0                            # 미리 받아 둔 새 버전으로 바꾼 뒤 교체 스크립트가 새 버전을 연다
    from .updater import hold_running
    app._running = hold_running(lib)        # 켜져 있다는 표식 — 다른 창이 업데이트로 파일을 바꾸려 들지 않게
    dlg = ContractDialog(lib)
    dlg.setWindowTitle(f"{APP_NAME} {__version__}")
    dlg.showMaximized()                     # 처음부터 크게 — 입력칸을 한 화면에서
    dlg.bizno.setFocus()                    # 켜자마자 사업자등록번호부터 칠 수 있게
    dlg.start_draft()                       # 입력하던 내용 임시 저장·이어서 하기
    from .updater import mark_started
    mark_started(lib)                       # 업데이트 직후라면 교체 스크립트가 이 표식을 보고 '잘 켜졌다'고 판단한다
    code = app.exec()
    if any(w.isRunning() for w in getattr(dlg, "workers", [])):
        import os
        os._exit(code)                      # 뒤에서 새 버전을 받는 중 등 — 기다리거나 스레드를 둔 채 정리하다 멈추지 않게
    return code


def _apply_staged(app, lib) -> bool:
    """자동 업데이트로 미리 받아 둔 새 버전이 있으면 설치를 시작하고(이미 설치 중이면 그대로 두고), 잠깐 안내를 띄운 뒤 True (곧바로 끝낸다)."""
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import QLabel

    from .updater import apply_staged, exit_soon, installing
    version = installing(lib) or apply_staged(lib)      # 설치하는 사이에 또 켰으면 안내만 하고 끝낸다 (켜져 있으면 설치 실패)
    if not version:
        return False
    note = QLabel(f"  새 버전 {version} 으로 바꾸는 중이에요…\n  잠시 뒤 새 버전이 저절로 열려요.  ")
    note.setWindowFlags(Qt.SplashScreen | Qt.WindowStaysOnTopHint)
    note.setStyleSheet("QLabel{background:#fff;border:1px solid #c8ccd4;padding:18px;font-size:11pt}")
    note.show()
    QTimer.singleShot(1800, app.quit)
    exit_soon(6)
    app.exec()
    return True
