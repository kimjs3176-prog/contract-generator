"""화면 공통: 파란 톤 색·스타일시트(문서의달인과 같은 디자인), 글꼴, 작은 부품, 작업 스레드."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt, QThread, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QCheckBox, QFrame, QLabel, QPushButton

from .store import resource_path

# ---------------------------------------------------------------- 색·글꼴
# 글자색은 흰 카드와 연회색 바탕 모두에서 대비 4.5:1 이상 (WCAG AA)
BG, CARD, TEXT, SUB, FAINT, LINE = "#F2F4F6", "#FFFFFF", "#191F28", "#4E5968", "#636D79", "#E5E8EB"
BLUE, BLUE_DARK, BLUE_SOFT, RED, GREEN = "#3182F6", "#1B64DA", "#E8F3FF", "#D22030", "#03B26C"
WARN = "#A85100"
AVATARS = ["#3182F6", "#03B26C", "#FF9F0A", "#A234C7", "#F04452", "#00A5B5", "#6B7684"]

QSS = f"""
* {{ font-family: 'Pretendard', '맑은 고딕', 'Malgun Gothic', 'Noto Sans CJK KR', sans-serif; font-size: 14px; color: {TEXT}; }}
QMainWindow, QWidget#root, QWidget#main, QScrollArea, QWidget#scrollBody {{ background: {BG}; }}
QScrollArea {{ border: none; }}
QWidget#sidebar {{ background: {CARD}; }}
QLabel {{ background: transparent; }}
QLabel#logo {{ font-size: 21px; font-weight: 700; }}
QLabel#caption {{ color: {FAINT}; font-size: 13px; font-weight: 500; }}
QLabel#h1 {{ font-size: 28px; font-weight: 700; }}
QLabel#h1sub {{ color: {SUB}; font-size: 15px; }}
QLabel#h2 {{ font-size: 18px; font-weight: 700; }}
QLabel#tag {{ background: {CARD}; color: {SUB}; border: 1px solid {LINE}; border-radius: 10px; padding: 2px 9px; font-size: 12px; font-weight: 600; }}
QLabel#section {{ font-size: 15px; font-weight: 700; padding-top: 6px; }}
QProgressBar {{ background: {LINE}; border: none; border-radius: 3px; }}
QProgressBar::chunk {{ background: {BLUE}; border-radius: 3px; }}
QLabel#cardTitle {{ font-size: 16px; font-weight: 700; }}
QLabel#sub {{ color: {SUB}; font-size: 13px; }}
QLabel#faint {{ color: {FAINT}; font-size: 12px; }}
QLabel#statValue {{ font-size: 21px; font-weight: 700; }}
QLabel#good {{ color: {BLUE_DARK}; font-size: 12px; font-weight: 600; }}
QLabel#warn {{ color: {WARN}; font-size: 12px; font-weight: 600; }}
QLabel#rowTitle {{ font-size: 15px; font-weight: 600; }}
QLabel#field {{ color: {SUB}; font-size: 13px; font-weight: 600; }}
QLabel#chip {{ background: {BG}; border-radius: 15px; padding: 6px 12px; font-size: 13px; color: #333D4B; }}
QLabel#badge {{ background: {BG}; border-radius: 12px; font-size: 18px; font-weight: 700; }}
QLabel#toast {{ background: #333D4B; color: #FFFFFF; border-radius: 18px; padding: 11px 22px; font-size: 14px; font-weight: 500; }}

QFrame#card {{ background: {CARD}; border-radius: 20px; }}
QFrame#option {{ background: {CARD}; border: 2px solid {CARD}; border-radius: 18px; }}
QFrame#option[selected="true"] {{ background: {BLUE_SOFT}; border: 2px solid {BLUE}; }}
QFrame#line {{ background: {BG}; max-height: 1px; min-height: 1px; }}

QListWidget {{ background: transparent; border: none; outline: none; }}
QListWidget::item {{ border-radius: 14px; margin: 1px 0; }}
QListWidget::item:hover {{ background: #F9FAFB; }}
QListWidget::item:selected {{ background: {BG}; }}

QLineEdit, QPlainTextEdit, QComboBox {{ background: {BG}; border: 2px solid {BG}; border-radius: 12px; padding: 10px 12px; font-size: 15px; selection-background-color: {BLUE}; }}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{ border-color: {BLUE}; background: {CARD}; }}
QPushButton:focus, QCheckBox:focus, QFrame#option:focus {{ outline: none; border: 2px solid {BLUE}; }}
QLineEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled {{ color: {FAINT}; }}
QComboBox::drop-down {{ border: none; width: 28px; }}
/* 표 칸 안에서 고칠 때 쓰는 입력칸: 위의 큰 여백을 그대로 쓰면 행 높이보다 커져 글자가 잘린다 */
QAbstractItemView QLineEdit, QAbstractItemView QSpinBox, QAbstractItemView QDoubleSpinBox, QAbstractItemView QDateEdit
    {{ background: {CARD}; border: 1px solid {BLUE}; border-radius: 4px; padding: 0px 6px; margin: 0px; font-size: 14px; }}
QAbstractItemView QComboBox {{ background: {BG}; border: 1px solid {BG}; border-radius: 6px; padding: 2px 6px; font-size: 14px; }}
QAbstractItemView QComboBox:focus {{ border-color: {BLUE}; background: {CARD}; }}
QComboBox QAbstractItemView {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 8px; selection-background-color: {BLUE_SOFT}; selection-color: {TEXT}; padding: 4px; }}

QPushButton {{ background: {BG}; border: none; border-radius: 12px; padding: 10px 16px; font-size: 14px; font-weight: 600; color: #4E5968; }}
QPushButton:hover {{ background: {LINE}; }}
QPushButton:disabled {{ color: #B0B8C1; }}
QPushButton::menu-indicator {{ image: none; width: 0; }}
QPushButton#primary {{ background: {BLUE}; color: #FFFFFF; font-size: 16px; font-weight: 700; border-radius: 14px; padding: 15px 20px; }}
QPushButton#primary:hover {{ background: {BLUE_DARK}; }}
QPushButton#primary:disabled {{ background: {BLUE_SOFT}; color: {BLUE_DARK}; }}
QPushButton#soft {{ background: {BLUE_SOFT}; color: {BLUE_DARK}; }}
QPushButton#soft:hover {{ background: #D5E8FF; }}
QPushButton#soft:disabled {{ background: {BG}; color: #B0B8C1; }}
QPushButton#text {{ background: transparent; color: {SUB}; padding: 9px 10px; font-weight: 500; }}
QPushButton#text:hover {{ color: {TEXT}; background: transparent; }}
QPushButton#danger {{ background: transparent; color: {RED}; padding: 6px 8px; font-weight: 500; }}
QFrame#attach {{ background: {BG}; border: 1px dashed #C5CCD3; border-radius: 12px; }}
QPushButton#update {{ background: #E8F8EF; color: #0B8A4B; font-weight: 600; }}
QPushButton#update:hover {{ background: #D3F2E1; }}
QPushButton#white {{ background: {CARD}; }}
QPushButton#white:hover {{ background: {LINE}; }}
QPushButton#seg {{ background: transparent; color: {SUB}; border-radius: 16px; padding: 8px 18px; font-size: 15px; }}
QPushButton#seg:checked {{ background: {TEXT}; color: #FFFFFF; }}
QPushButton#seg:hover:!checked {{ background: {LINE}; }}

QCheckBox {{ color: #4E5968; spacing: 8px; }}
QTextBrowser {{ border: none; background: {CARD}; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px 1px; }}
QScrollBar::handle:vertical {{ background: #D9DEE3; border-radius: 3px; min-height: 30px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ height: 0; }}
QMenu {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 12px; padding: 6px; }}
QMenu::item {{ padding: 9px 18px; border-radius: 8px; }}
QMenu::item:selected {{ background: {BG}; }}
QDialog, QMessageBox, QInputDialog {{ background: {CARD}; }}
"""


def load_fonts() -> None:
    font_dir = resource_path("assets", "fonts")
    if font_dir.exists():
        for f in font_dir.glob("*.otf"):
            QFontDatabase.addApplicationFont(str(f))


def app_icon() -> QIcon:
    pm = QPixmap(128, 128)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(BLUE))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(8, 8, 112, 112, 30, 30)
    p.setPen(QColor("#FFFFFF"))
    f = QFont("Pretendard")
    f.setPixelSize(66)
    f.setBold(True)
    p.setFont(f)
    p.drawText(pm.rect(), Qt.AlignCenter, "계")
    p.end()
    return QIcon(pm)


# ---------------------------------------------------------------- 작은 부품
def label(text: str = "", name: str = "", wrap: bool = False) -> QLabel:
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    return lb


class StatusLabel(QLabel):
    """조회 결과 글. 길면 앞의 몇 줄만 보이고 전체는 툴팁으로 — 위의 표를 밀어내거나 겹치지 않게 제 높이를 지킨다."""
    LINES = 4

    def __init__(self):
        super().__init__("")
        self.setObjectName("faint")
        self.setWordWrap(True)
        self._full = ""
        policy = self.sizePolicy()
        policy.setHeightForWidth(False)
        self.setSizePolicy(policy)

    def setText(self, text: str) -> None:
        self._full = text or ""
        lines = self._full.split("\n")
        shown = lines if len(lines) <= self.LINES else lines[:self.LINES - 1] + [
            f"… 외 {len(lines) - self.LINES + 1}가지 — 마우스를 올리면 모두 보여요"]
        super().setText("\n".join(shown))
        self.setToolTip(self._full if len(lines) > self.LINES else "")
        self._fit()

    def text(self) -> str:
        return self._full

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._fit()

    def hasHeightForWidth(self) -> bool:
        return False                    # 제 높이는 _fit 이 정한다 — 폭에 따른 높이로 두면 배치가 표의 최소 높이를 빼먹어 겹친다

    def _fit(self) -> None:
        self.setMinimumHeight(self.heightForWidth(self.width()) if self._full else 0)


def hline() -> QFrame:
    ln = QFrame()
    ln.setObjectName("line")
    return ln


class KeyboardFocusOnly(QObject):
    """버튼·체크박스·선택 카드는 Tab 으로만 초점을 받게 한다 — 마우스로 누를 땐 초점 테두리가 남지 않고,
    키보드로 이동할 때만 테두리가 보인다 (웹의 :focus-visible 과 같은 효과)."""

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Polish and (isinstance(obj, (QPushButton, QCheckBox)) or
                                           obj.objectName() == "option"):
            obj.setFocusPolicy(Qt.TabFocus)
        return False


class Worker(QThread):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn())
        except Exception as e:  # noqa: BLE001
            self.failed.emit(str(e))
