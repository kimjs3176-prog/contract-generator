"""새 버전 알림 → [지금 업데이트] 한 번으로 받아서 바꿔 끼우기 ."""
from __future__ import annotations

import tempfile
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QMessageBox, QProgressDialog

from . import update


def offer(parent, rel: dict, app: str, current: str, lib) -> None:
    """새 버전 안내. 고르면 받아서 설치하거나, 이 버전을 건너뛴다(설정 skip_version)."""
    name = update.APPS[app]["name"]
    auto = update.can_self_update() and (rel.get("asset_id") or rel.get("asset_url"))
    size = f" (약 {rel['size'] / 1e6:.0f}MB)" if rel.get("size") else ""
    box = QMessageBox(parent)
    box.setWindowTitle("새 버전")
    if auto:
        box.setText(f"{name} {rel['tag']}이 나왔어요. (지금 {current})\n\n"
                    f"[지금 업데이트]를 누르면 새 버전을 받은 뒤{size} 프로그램을 닫고 바꿔서 다시 열어요.\n"
                    "보관함·등록한 서식·설정은 그대로 남아요. 작성 중인 내용이 있으면 먼저 저장하세요.")
        go = box.addButton("지금 업데이트", QMessageBox.AcceptRole)
    else:
        box.setText(f"{name} {rel['tag']}이 나왔어요. (지금 {current})\n\n"
                    f"릴리스 페이지에서 {update.APPS[app]['asset']} 을 받아 압축을 풀면 돼요. 설정은 그대로 남아요.")
        go = box.addButton("내려받기 페이지 열기", QMessageBox.AcceptRole)
    skip = box.addButton("이 버전 건너뛰기", QMessageBox.RejectRole)
    box.addButton("나중에", QMessageBox.DestructiveRole)
    box.exec()
    if box.clickedButton() is go:
        if auto:
            install(parent, rel, app)
        else:
            QDesktopServices.openUrl(QUrl(rel["url"]))
    elif box.clickedButton() is skip:
        lib.set_config(skip_version=rel["tag"])
        return "skip"
    return None


def install(parent, rel: dict, app: str) -> None:
    """받는 동안 기다림 창을 띄우고, 다 받으면 바꿔 끼우기를 시작한 뒤 프로그램을 끝낸다."""
    from .ui import Worker
    wait = QProgressDialog("새 버전을 받는 중이에요…", None, 0, 0, parent)
    wait.setWindowTitle("업데이트")
    wait.setWindowModality(Qt.WindowModal)
    wait.setMinimumDuration(0)
    wait.show()
    dest = Path(tempfile.mkdtemp(prefix="contractgen-dl-")) / update.APPS[app]["asset"]
    w = Worker(lambda: update.download(rel, dest))
    parent._update_dl = w                               # 끝날 때까지 붙잡아 둔다

    def done(path):
        try:
            update.start_install(path, app)
        except Exception as e:  # noqa: BLE001
            fail(str(e))
            return
        wait.setLabelText("프로그램을 닫고 새 버전으로 바꿔요…")
        QApplication.quit()

    def fail(msg):
        wait.close()
        r = QMessageBox.warning(parent, "업데이트하지 못했어요",
                                f"{msg}\n\n릴리스 페이지에서 직접 받을 수 있어요. 열까요?",
                                QMessageBox.Yes | QMessageBox.No)
        if r == QMessageBox.Yes:
            QDesktopServices.openUrl(QUrl(rel["url"]))
    w.done.connect(done)
    w.failed.connect(fail)
    w.start()
