# PyInstaller 빌드 설정:  pyinstaller --noconfirm contract.spec
# 결과: dist/기술이전계약서 생성기/기술이전계약서 생성기.exe
# 조회용 인증키는 넣지 않는다 — 사용자가 프로그램의 [인증키 설정…]에서 넣는다.
import glob
import os

from PyInstaller.utils.hooks import collect_data_files

NAME = "기술이전계약서 생성기"
datas = [("assets/fonts/*", "assets/fonts")] + collect_data_files("hwpx")
datas += [("assets/letters/*.hwpx", "assets/letters")]
if glob.glob("assets/contract_templates/*.hwpx"):
    datas += [("assets/contract_templates/*.hwpx", "assets/contract_templates")]
if os.path.exists("build/notices/THIRD_PARTY_NOTICES.txt"):
    datas += [("build/notices/THIRD_PARTY_NOTICES.txt", "."), ("build/notices/licenses", "licenses")]
excludes = ["tkinter", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore",
            "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtMultimedia", "PySide6.QtCharts",
            "PySide6.QtDataVisualization", "PySide6.QtPdf", "PySide6.QtNetwork", "matplotlib", "numpy"]
hidden = ["keyring.backends.Windows", "keyring.backends.fail",
          # PDF: 이 PC의 한글을 자동화로 부른다 (pywin32)
          "win32com", "win32com.client", "pythoncom", "pywintypes"]

a = Analysis(["main.py"], pathex=["."], datas=datas, excludes=excludes, noarchive=False, hiddenimports=hidden)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=NAME, console=False,
          icon="assets/app.ico" if os.path.exists("assets/app.ico") else None)
coll = COLLECT(exe, a.binaries, a.datas, name=NAME)
