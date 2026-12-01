"""기술이전계약서 생성기 화면 실행.

설정(등록한 서식·저장 폴더)은 %LOCALAPPDATA%/기술이전계약서 생성기 에 둔다 (문서의달인 안에 있던 시절과 같은 곳).
조회용 인증키는 빌드 때 넣은 키를 쓰고, [인증키 설정…]에서 직접 넣은 키가 있으면 그것을 먼저 쓴다.
"""
from __future__ import annotations

import sys

from . import __version__
from .store import APP_NAME


def run(argv=None) -> int:
    from PySide6.QtCore import QTimer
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
    dlg = ContractDialog(Library())
    dlg.setWindowTitle(f"{APP_NAME} {__version__}")
    dlg.showMaximized()                     # 처음부터 크게 — 입력칸을 한 화면에서
    if dlg.lib.config().get("check_updates", True):
        QTimer.singleShot(1500, lambda: dlg.start_update_check(__version__))
    return app.exec()
