"""계약서 HWPX → PDF: 이 PC에 설치된 한글(한컴오피스)로 열어 PDF 로 저장한다.

한글과 똑같은 모양의 PDF 는 한글로만 만들 수 있다. 한글이 없는 PC(또는 Windows 가 아닌 곳)에서는
available() 이 False 이고, 화면에서 PDF 선택이 꺼진다.

한글 자동화는 파일 접근 때 보안 확인 창을 띄울 수 있다. 보안 모듈(FilePathCheckerModule)이 등록돼 있으면
창 없이 저장하고, 없으면 한글이 묻는 창에서 [모두 허용]을 누르면 된다.
"""
from __future__ import annotations

import sys
from pathlib import Path

PROGID = "HWPFrame.HwpObject"


class PdfError(RuntimeError):
    pass


def available() -> bool:
    """이 PC에서 한글로 PDF 를 만들 수 있는지 (한글 자동화 개체가 등록돼 있는지)."""
    if sys.platform != "win32":
        return False
    try:
        import winreg
        import win32com.client  # noqa: F401
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, PROGID):
            return True
    except Exception:  # noqa: BLE001 — pywin32 없음·한글 미설치
        return False


class HancomPdf:
    """한글을 한 번 띄워 여러 파일을 PDF 로 바꾼다 (with 문으로 쓴다). 작업 스레드에서 불러도 된다."""

    def __init__(self):
        self.hwp = None
        self._com = False

    def __enter__(self):
        if not available():
            raise PdfError("이 PC에 한글(한컴오피스)이 없어 PDF 를 만들 수 없어요.")
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        self._com = True
        try:
            self.hwp = win32com.client.DispatchEx(PROGID)
        except Exception as e:  # noqa: BLE001
            raise PdfError(f"한글을 실행하지 못했어요: {e}") from e
        for call in (lambda: self.hwp.RegisterModule("FilePathCheckDLL", "FilePathCheckerModule"),
                     lambda: setattr(self.hwp.XHwpWindows.Item(0), "Visible", False)):
            try:
                call()
            except Exception:  # noqa: BLE001 — 보안 모듈이 없거나 창 숨기기를 못 해도 저장은 된다
                pass
        return self

    def convert(self, src: str | Path, dst: str | Path) -> Path:
        src, dst = Path(src).resolve(), Path(dst).resolve()
        dst.unlink(missing_ok=True)
        try:
            if not self.hwp.Open(str(src), "", "forceopen:true"):
                raise PdfError(f"한글에서 {src.name} 을(를) 열지 못했어요.")
            ok = self.hwp.SaveAs(str(dst), "PDF", "")
        except PdfError:
            raise
        except Exception as e:  # noqa: BLE001
            raise PdfError(f"PDF 로 저장하지 못했어요: {e}") from e
        finally:
            try:
                self.hwp.Clear(1)            # 저장하지 않고 문서 닫기
            except Exception:  # noqa: BLE001
                pass
        if not ok or not dst.exists():
            raise PdfError(f"PDF 로 저장하지 못했어요 ({dst.name}).")
        return dst

    def __exit__(self, *exc):
        try:
            if self.hwp is not None:
                self.hwp.Quit()
        except Exception:  # noqa: BLE001
            pass
        self.hwp = None
        if self._com:
            import pythoncom
            pythoncom.CoUninitialize()
        return False


def to_pdf(src: str | Path, dst: str | Path | None = None) -> Path:
    """HWPX 하나를 PDF 로. dst 가 없으면 같은 이름의 .pdf."""
    dst = Path(dst) if dst else Path(src).with_suffix(".pdf")
    with HancomPdf() as h:
        return h.convert(src, dst)
