"""기술이전(통상실시권) 계약서 만들기 창.

양식(HWPX) 두 가지(제품 1개 / 여러 개)를 한 번 골라 두면, 실시권자·특허·실시기간·제품만 넣어 계약서를 만든다.
사업자등록번호·특허번호의 [조회]는 공공데이터포털·KIPRIS Plus 로 값을 채우고, 사람이 확인하고 고칠 수 있다.
"""
from __future__ import annotations

import copy
import datetime as _dt
import re
from pathlib import Path

from PySide6.QtCore import QDate, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QIcon, QKeySequence, QShortcut
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (QStyle, QAbstractItemView, QApplication, QBoxLayout, QCheckBox, QComboBox, QDateEdit, QDialog, QFileDialog, QFrame,
                               QGridLayout, QHBoxLayout, QHeaderView, QLineEdit, QMenu,
                               QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSpinBox,
                               QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .contract import CONSENT, DEAD_STATUS, MAX_YEARS, NO_ADDRESS, ContractInput, bizno_ok, PatentRow, Product, split_by_patent, split_problems, document_title, fill_contract, parse_percent, summary_text, \
    template_fields, to_number, uses_amounts, won
from .consent_letter import co_owners, letters_for
from .contract_batch import STOPPED, BatchItem, split_items, pick_template, read_contracts, run_batch, template_xlsx
from .keystore import get_secret, secret_source, set_secret
from .lookup import LookupError, format_bizno, lookup_business, lookup_patent, number_kind
from .lookup import digits as digits_of
from .lookup import extra_text
from .verify import verify

PRODUCT_COLS = ["실시제품명", "판매예정수량", "단위", "판매단가(원)", "점유율%", "기본율%", "국가지분%", "예정 실시료", "특허"]
ROYALTY_COL, PATENT_NO_COL = 7, 8        # 셈하는 칸 / 특허마다 따로 만들 때만 보이는 칸
PRODUCT_TIPS = ["실시제품명", "총판매예정수량", "수량 단위 (개·병·kg …)", "제품판매단가 (원/단위)", "점유율 (%)", "기본율 (%)",
                "국가지분율 (%)", "예정 실시료 = 수량 × 단가 × 점유율 × 기본율 × 국가지분율 (자동 계산)",
                "이 제품이 들어갈 계약서 — 위 계약 특허 표의 몇 번째 특허인지 1, 2 …로 적으세요.\n비우면 모든 특허의 계약서에 들어가요"]
PATENT_COLS = ["출원번호", "등록번호", "발명의 명칭", "권리자", "출원일"]
PASTE_ALIAS = {"출원인·권리자": "권리자", "총판매예정수량": "판매예정수량", "제품판매단가": "판매단가", "국가지분율": "국가지분",
               "제품명": "실시제품명"}       # 특허 검색·엑셀 양식의 머리글 → 표의 머리글
PASTE_TIP = "엑셀·한글 표에서 여러 칸을 복사해 칸을 고른 뒤 Ctrl+V 로 붙여 넣을 수 있어요"
TABLE_ROW = 36          # 표 한 줄 높이 — 칸을 눌러 고칠 때 글자가 잘리지 않게


def _num(text: str, kind=float):
    """표 칸 글 → 숫자 ('1,000개'·'30%'도). 못 읽으면 0 (만들기 전 입력 확인에서 걸린다)."""
    v = to_number(text, kind)
    return kind(0) if v is None else v


def _write_file(parent, path: str, data: bytes, app: str) -> bool:
    """파일 저장. 못 쓰면(같은 파일을 한글·엑셀에서 열어 둠, 쓸 수 없는 폴더) 까닭을 보여 주고 False."""
    try:
        Path(path).write_bytes(data)
        return True
    except OSError as e:
        QMessageBox.warning(parent, "저장하지 못했어요",
                            f"{Path(path).name} 에 저장하지 못했어요.\n\n같은 파일이 {app}에서 열려 있으면 닫고 다시 저장하거나, "
                            f"다른 이름·폴더로 저장하세요.\n\n({e.strerror or e})")
        return False


BUILTIN_DIR = ("assets", "contract_templates")


def builtin_templates() -> list[dict]:
    """프로그램에 들어 있는 기본 서식 (assets/contract_templates/*.hwpx, 파일 이름이 서식 이름)."""
    from .store import resource_path
    d = resource_path(*BUILTIN_DIR)
    return [{"name": f.stem, "path": str(f), "builtin": True} for f in sorted(d.glob("*.hwpx"))] if d.exists() else []


def templates(lib) -> list[dict]:
    """쓸 수 있는 계약서 서식 [{name, path, builtin?, stem?}]: 기본 서식 + 사용자가 등록한 서식.
    기본 서식 이름은 사용자가 바꾼 이름(설정 builtin_names)을 따른다. 같은 이름이면 사용자가 등록한 서식이 앞선다.
    예전 버전의 '제품 1개/여러 개 양식' 설정은 옮겨 온다."""
    names = lib.config().get("builtin_names") or {}
    users = user_templates(lib)
    built = [dict(t, stem=t["name"], name=names.get(t["name"]) or t["name"]) for t in builtin_templates()]
    return [t for t in built if t["name"] not in {u["name"] for u in users}] + users


def check_key(name: str, key: str, opener=None, post=None, get=None) -> str:
    """인증키가 되는지 한 번 불러 본다. 되면 안내 글, 안 되면 LookupError (사람이 읽을 이유)."""
    from .lookup import business_statuses
    if name == "datagokr":
        from .lookup import CEO_KEYS, pension_fields
        business_statuses(["1234567891"], key, post=post)          # 아무 번호나 — 키가 틀리면 401/403
        try:                                                        # 국민연금 사업장은 선택 (개인사업자 보완)
            fields = pension_fields(key, get=get)
            has_ceo = any(f in CEO_KEYS or any(t in f.lower() for t in ("rprs", "repr", "ceo")) for f in fields)
            nps = "국민연금 사업장 조회도 돼요" + (
                f" (대표자 항목 {'있음' if has_ceo else '없음'} · 응답 항목: {', '.join(fields)})" if fields else "")
        except LookupError:
            nps = "국민연금 사업장 조회는 안 돼요 — 개인사업자 상호·주소를 찾으려면 '국민연금공단_국민연금 가입 사업장 내역' 활용신청"
        return f"✔ 공공데이터포털 키가 돼요 (국세청 상태조회 확인) · {nps}"
    try:
        lookup_patent("10-2020-0000001", key, opener=opener)
    except LookupError as e:
        if "인증키" in str(e) or "연결" in str(e):
            raise
    return "✔ KIPRIS Plus 키가 돼요"


# 1.12.1 까지의 기본 서식 이름 → 지금의 기본 서식 (예전에 적어 둔 엑셀·만든 계약 목록이 그대로 쓰이게)
OLD_BUILTIN = {
    "“국가직무발명특허권”의 통상실시권 실시계약서(회사명)": "01_통상실시권 실시 계약서(농촌진흥청)_개정",
    "“출원 중 직무발명”의 통상실시권 실시계약서(회사명)": "04_출원중 직무발명 통상실시권 실시 계약서_개정",
    "검역본부_계약서_제품갯수 단일": "05_통상실시권 실시 계약서(농림축산검역본부)_개정",
    "검역본부_계약서_제품갯수 여러개": "05_통상실시권 실시 계약서(농림축산검역본부)_개정",
}


def template_aliases(lib) -> dict[str, str]:
    """엑셀 '서식' 칸에 적을 수 있는 이름 → 파일. 기본 서식은 바꾸기 전 원래 이름(파일 이름)과
    예전 버전의 기본 서식 이름으로도 찾는다."""
    out = {t["name"]: t["path"] for t in templates(lib)}
    for t in templates(lib):
        if t.get("builtin"):
            out.setdefault(t["stem"], t["path"])
    renamed = lib.config().get("builtin_names") or {}
    for old, new in OLD_BUILTIN.items():              # 예전 기본 서식 이름과, 그때 사용자가 바꿔 붙인 이름
        path = next((t["path"] for t in templates(lib) if t.get("stem") == new), None)
        for name in (old, renamed.get(old)):
            if name and path:
                out.setdefault(name, path)
    return out


def rename_template(lib, entry: dict, new_name: str) -> None:
    """서식 이름 바꾸기. 기본 서식은 설정에 바꾼 이름을 남긴다(비우면 원래 이름). 겹치는 이름이면 ValueError."""
    new_name = (new_name or "").strip()
    if entry.get("builtin") and not new_name:
        new_name = entry["stem"]
    if not new_name:
        raise ValueError("서식 이름을 비울 수 없어요.")
    if new_name == entry["name"]:
        return
    if any(t["name"] == new_name for t in templates(lib)):
        raise ValueError(f"'{new_name}' 이름의 서식이 이미 있어요. 다른 이름을 적어 주세요.")
    cfg = lib.config()
    if entry.get("builtin"):
        names = dict(cfg.get("builtin_names") or {})
        if new_name == entry["stem"]:
            names.pop(entry["stem"], None)
        else:
            names[entry["stem"]] = new_name
        lib.set_config(builtin_names=names)
        return
    items = user_templates(lib)
    for t in items:
        if t["path"] == entry["path"] and t["name"] == entry["name"]:
            t["name"] = new_name
    lib.set_config(contract_templates=items, contract_tpl_single="", contract_tpl_multi="")


def rename_template_file(lib, entry: dict, new_file: str) -> str:
    """직접 등록한 서식의 실제 파일 이름 바꾸기 (같은 폴더, .hwpx 유지). 새 경로를 돌려준다. 안 되면 ValueError."""
    if entry.get("builtin"):
        raise ValueError("기본 서식은 프로그램에 들어 있는 파일이라 파일 이름 대신 서식 이름을 바꿔 주세요.")
    stem = (new_file or "").strip()
    if stem.lower().endswith(".hwpx"):
        stem = stem[:-5].rstrip()
    if not stem or any(c in stem for c in '\\/:*?"<>|'):
        raise ValueError('파일 이름이 비었거나 쓸 수 없는 글자(\\ / : * ? " < > |)가 있어요.')
    old = Path(entry["path"])
    new = old.with_name(stem + ".hwpx")
    if new == old:
        return str(old)
    if not old.exists():
        raise ValueError(f"{old} 파일이 없어요.")
    if new.exists():
        raise ValueError(f"같은 폴더에 '{new.name}' 파일이 이미 있어요.")
    try:
        old.rename(new)
    except OSError as e:
        raise ValueError(f"파일 이름을 바꾸지 못했어요: {e}") from e
    items = user_templates(lib)
    for t in items:
        if t["path"] == str(old):
            t["path"] = str(new)
    lib.set_config(contract_templates=items, contract_tpl_single="", contract_tpl_multi="")
    if lib.config().get("contract_tpl_selected") == str(old):      # 고른 서식이면 선택도 따라간다
        lib.set_config(contract_tpl_selected=str(new))
    return str(new)


def user_templates(lib) -> list[dict]:
    cfg = lib.config()
    items = list(cfg.get("contract_templates") or [])
    for key, name in (("contract_tpl_single", "제품 1개 양식"), ("contract_tpl_multi", "제품 여러 개 양식")):
        if cfg.get(key) and not any(t["path"] == cfg[key] for t in items):
            items.append({"name": name, "path": cfg[key]})
    return items


def template_name(path: str) -> str:
    """서식 이름 기본값: 문서 제목(첫 줄) — 없으면 파일 이름."""
    try:
        from .hwpxio import HwpxPackage, local, para_text, parse_xml
        pkg = HwpxPackage.open(path)
        root = parse_xml(pkg.files[pkg.section_paths()[0]])
        first = next((para_text(p).strip() for p in root if local(p) == "p" and para_text(p).strip()), "")
        if first:
            return first.replace("“", "").replace("”", "").replace('"', "")[:40]
    except Exception:  # noqa: BLE001
        pass
    return Path(path).stem


def contract_qss() -> str:
    """파란 톤(연회색 바탕 + 흰 카드 + 파란 강조, 문서의달인과 같은 디자인)으로 구역을 카드로 나눈다."""
    from .ui import BG, BLUE, BLUE_SOFT, CARD, LINE, SUB, TEXT
    return f"""
    QDialog#contractWin {{ background: {BG}; }}
    QWidget#contractBody, QScrollArea, QScrollArea > QWidget > QWidget {{ background: {BG}; }}
    QFrame#ccard {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 16px; }}
    QFrame#ccard QLabel {{ background: transparent; }}
    QFrame#ccard QLabel#badge {{ background: {BLUE}; color: white; border-radius: 11px; min-width: 22px; max-width: 30px;
                    min-height: 22px; max-height: 22px; font-size: 12px; font-weight: 700; padding: 0 4px; }}
    QFrame#ccard QLabel#ctitle {{ font-size: 15px; font-weight: 700; color: {TEXT}; }}
    QFrame#ccard QLabel#total {{ background: {BLUE_SOFT}; color: {BLUE}; border-radius: 10px; padding: 8px 12px;
                    font-size: 15px; font-weight: 700; }}
    QFrame#ccard QLineEdit, QFrame#ccard QComboBox, QFrame#actionBar QComboBox {{ padding: 4px 10px; font-size: 14px; }}
    QFrame#ccard QDateEdit, QFrame#ccard QSpinBox {{ padding: 2px 6px; }}
    QFrame#ccard QPushButton {{ padding: 6px 12px; font-size: 13px; border-radius: 10px; }}
    QFrame#ccard QPlainTextEdit {{ padding: 6px 10px; font-size: 14px; }}
    QFrame#actionBar QPushButton#primary {{ padding: 10px 20px; font-size: 15px; }}
    QFrame#actionBar {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 16px; }}
    QTableWidget#tplList {{ background: {BG}; border: none; border-radius: 10px; }}
    QTableWidget#tplList::item {{ padding: 3px 6px; }}
    QTableWidget#tplList::item:selected {{ background: {BLUE_SOFT}; color: {BLUE}; }}
    QPushButton#small {{ padding: 6px 12px; font-size: 13px; }}
    QTabWidget#contractTabs::pane {{ border: none; background: transparent; }}
    QTabWidget#contractTabs QTabBar::tab {{ background: transparent; color: {SUB}; padding: 8px 16px; margin-right: 4px;
                                             font-size: 14px; font-weight: 600; border-bottom: 3px solid transparent; }}
    QTabWidget#contractTabs QTabBar::tab:selected {{ color: {BLUE}; border-bottom: 3px solid {BLUE}; }}
    QTabWidget#contractTabs QTabBar::tab:hover {{ color: {TEXT}; }}
    QFrame#ccard QTableWidget {{ border: 1px solid {LINE}; border-radius: 8px; gridline-color: {LINE};
                                 background: {CARD}; selection-background-color: {BLUE_SOFT}; selection-color: {TEXT}; }}
    QFrame#ccard QHeaderView::section {{ background: {BG}; border: none; border-right: 1px solid {LINE};
                                         padding: 6px; font-weight: 600; color: {SUB}; }}
    """


class ContractDialog(QDialog):
    def __init__(self, lib, parent=None):
        super().__init__(parent)
        from .ui import CARD, StatusLabel, Worker, hline, label
        self._Worker, self._label = Worker, label
        self.lib = lib
        self.workers = []
        self.setWindowTitle("기술이전 계약서 만들기")
        # 대화 상자가 아니라 일반 창처럼: 최소화·최대화·크기 조절
        self.setWindowFlags(Qt.Window | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)
        self.setSizeGripEnabled(True)
        self.setMinimumSize(760, 560)
        self.resize(1000, 860)
        cfg = lib.config()

        self.setObjectName("contractWin")
        self.setStyleSheet(contract_qss())
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 12, 20, 12)
        outer.setSpacing(8)
        head = QHBoxLayout()
        htxt = QVBoxLayout()
        htxt.setSpacing(2)
        from . import __version__
        trow = QHBoxLayout()
        trow.setSpacing(8)
        trow.addWidget(label("기술이전 계약서 만들기", "h2"))
        self.version_label = label(f"버전 {__version__} · <a href='changes'>바뀐 점</a>", "faint")
        self.version_label.setToolTip("버전별로 바뀐 점 보기")
        self.version_label.linkActivated.connect(lambda _: self._show_changes())
        trow.addWidget(self.version_label, 0, Qt.AlignBottom)
        trow.addStretch(1)
        htxt.addLayout(trow)
        self.head_sub = label("통상실시권 실시계약서 양식과 수의계약신청서를 입력한 값으로 채워요. 나머지 조항은 양식 그대로예요.", "sub")
        htxt.addWidget(self.head_sub)
        head.addLayout(htxt, 1)
        keys = QPushButton("인증키 설정…")
        keys.setToolTip("KIPRIS Plus·공공데이터포털 인증키 확인·바꾸기")
        keys.clicked.connect(self._edit_keys)
        self.update_btn = QPushButton("업데이트 확인")
        self.update_btn.setToolTip("새 버전이 있는지 확인하고, 있으면 프로그램 안에서 바로 설치해요")
        self.update_btn.clicked.connect(lambda: self._check_update(quiet=False))
        self.ledger_btn = QPushButton("만든 계약…")
        self.ledger_btn.setToolTip("만든 계약 목록 — 파일을 열거나, 내용을 다시 불러와 고쳐 만들어요")
        self.ledger_btn.clicked.connect(lambda: self._open_ledger())
        self.partners_btn = QPushButton("거래처 목록…")
        self.partners_btn.setToolTip("자동으로 쌓인 거래처(상호·대표자·주소 등)를 찾고 고치거나, 계약서에 넣고, 엑셀로 주고받아요")
        self.partners_btn.clicked.connect(lambda: self._open_partners())
        laws_btn = QPushButton("법령 바로가기…")
        laws_btn.setToolTip("특허법·국가공무원 직무발명 규정 등 관련 법령의 현행 본문을 국가법령정보센터에서 열어요")
        laws_btn.clicked.connect(self._open_laws)
        head.addWidget(self.ledger_btn, 0, Qt.AlignTop)
        head.addWidget(self.partners_btn, 0, Qt.AlignTop)
        head.addWidget(laws_btn, 0, Qt.AlignTop)
        head.addWidget(self.update_btn, 0, Qt.AlignTop)
        head.addWidget(keys, 0, Qt.AlignTop)
        self._new_release = None
        self._auto_state = None                        # 자동 업데이트: None / 'downloading' / 'ready'
        from .updater import after_update_message, check_pending
        failed = check_pending(lib)                    # 지난번 업데이트가 실제로 깔렸는지 (안 됐으면 까닭)
        msg = after_update_message(lib)                # 업데이트하고 처음 켰으면 바뀐 점을 한 번 알려 준다
        # 안내 창은 창이 화면에 뜬 뒤에 (먼저 뜨면 엉뚱한 자리에 뜨거나 창 뒤로 숨는다) — showEvent 에서
        self._startup_popup = (lambda: self._update_failed(failed)) if failed else \
            (lambda: QMessageBox.information(self, "업데이트했어요", msg)) if msg else None
        import sys as _sys
        if getattr(_sys, "frozen", False) and cfg.get("auto_update_check", True):   # exe 로 켰을 때만, 조금 뒤에
            QTimer.singleShot(1500, lambda: self._check_update(quiet=True))
        if getattr(_sys, "frozen", False):               # 지난 업데이트가 남긴 파일은 한참 뒤에 치운다 (교체 확인이 끝난 뒤)
            from .updater import clean_leftovers
            QTimer.singleShot(180_000, lambda: clean_leftovers())
        outer.addLayout(head)

        # 등록한 서식 (모든 탭 공통) — 늘 펼쳐 두되 안내·옵션은 머리줄에 모아 높이를 줄인다
        tcard, tl = self._card("서식", "계약서 서식 (HWPX)",
                               "눌러서 고른 서식으로 계약서를 만들어요 · 두 번 누르면 서식 파일 열기 · 오른쪽 클릭하면 이름 바꾸기·복사 등")
        self.unify = QCheckBox("글꼴·크기·여백 하나로 맞추기")
        self.unify.setToolTip("서식마다 다른 글꼴·글자 크기·쪽 여백을 하나로 맞춰요 (함초롬바탕, 본문 10pt, 제목 17pt).\n"
                              "기본 서식(개정 표준 양식)은 모양이 정해져 있어 이 선택과 상관없이 그대로 둬요")
        self.unify.setChecked(cfg.get("contract_unify", True))
        self.unify.toggled.connect(lambda v: self.lib.set_config(contract_unify=v))
        thead = tl.itemAt(0).layout()
        self.tpl_hint = thead.itemAt(thead.count() - 2).widget()    # 펼쳤을 때만 보이는 안내 글
        # 접었을 때: 고른 서식 이름 한 줄 + [목록 펼치기] — 작은 화면에서 아래 입력칸이 가려지지 않게
        self.tpl_current = self._label("", "faint")
        thead.insertWidget(thead.count() - 1, self.tpl_current)
        self.tpl_toggle = QPushButton()
        self.tpl_toggle.setObjectName("small")
        self.tpl_toggle.setToolTip("서식 목록을 펼치거나 접어요 (서식 고르기·추가·이름 바꾸기는 펼쳐서)")
        self.tpl_toggle.clicked.connect(lambda: self._set_tpl_open(not self.tpl_body.isVisible()))
        thead.addWidget(self.unify)
        thead.addWidget(self.tpl_toggle)
        self.tpl_body = QWidget()
        trow = QHBoxLayout(self.tpl_body)
        trow.setContentsMargins(0, 0, 0, 0)
        # 서식 목록: 두 번 누르면 서식 파일을 연다 (한글). 이름·파일 이름은 F2 나 [이름 바꾸기]로 그 자리에서 고친다
        self.tpl_list = QTableWidget(0, 2)
        self.tpl_list.setObjectName("tplList")
        self.tpl_list.setHorizontalHeaderLabels(["서식 이름", "파일 이름"])
        self.tpl_list.verticalHeader().setVisible(False)
        self.tpl_list.verticalHeader().setDefaultSectionSize(24)
        self.tpl_list.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tpl_list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tpl_list.setEditTriggers(QAbstractItemView.EditKeyPressed)
        self.tpl_list.cellDoubleClicked.connect(lambda r, _c: self._open_template_file(r))
        self.tpl_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tpl_list.customContextMenuRequested.connect(self._template_menu_at)
        self.tpl_list.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tpl_list.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.tpl_list.horizontalHeader().setFixedHeight(26)
        self.tpl_list.setFixedHeight(26 + 24 * 5 + 4)  # 기본 서식 5줄이 꼭 맞게 (머리 26 + 줄 24 × 5 + 테두리)
        self.tpl_list.itemChanged.connect(self._template_edited)
        self.tpl_list.itemSelectionChanged.connect(self._template_selected)
        trow.addWidget(self.tpl_list, 1)
        tbtn = QVBoxLayout()
        tbtn.setSpacing(4)
        for text, fn in (("서식 추가…", self._add_template), ("이름 바꾸기", self._rename_template),
                         ("목록에서 빼기", self._remove_template), ("자리표시 안내", self._placeholder_help)):
            b_ = QPushButton(text)
            b_.setObjectName("small")
            b_.clicked.connect(fn)
            tbtn.addWidget(b_)
        tbtn.addStretch(1)
        trow.addLayout(tbtn)
        tl.addWidget(self.tpl_body)
        outer.addWidget(tcard)
        self.tpl_card = tcard

        self.tabs = QTabWidget()
        self.tabs.setObjectName("contractTabs")
        outer.addWidget(self.tabs, 1)
        single = QWidget()
        single_lay = QVBoxLayout(single)
        single_lay.setContentsMargins(0, 6, 0, 0)
        single_lay.setSpacing(8)
        self.tabs.addTab(single, "한 건 만들기")
        self.tabs.addTab(self._build_batch(), "엑셀로 여러 건 만들기")
        from .extras_gui import PatentSearchTab
        self.search_tab = PatentSearchTab(self)
        self.tabs.addTab(self.search_tab, "특허 검색")
        # 특허 검색은 서식과 상관없다 — 서식 카드를 숨겨 결과를 더 보여 준다
        self.tabs.currentChanged.connect(lambda i: self.tpl_card.setVisible(self.tabs.widget(i) is not self.search_tab))
        self._set_tpl_open(bool(cfg.get("tpl_open", False)), save=False)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        body.setObjectName("contractBody")
        # 넓은 창에서는 두 열(왼쪽: 실시권자·특허 / 오른쪽: 실시기간·제품)로 한 화면에, 좁으면 한 열로
        self._cols = QBoxLayout(QBoxLayout.TopToBottom, body)
        self._cols.setContentsMargins(0, 0, 4, 0)
        self._cols.setSpacing(10)
        left, right = QVBoxLayout(), QVBoxLayout()
        for col in (left, right):
            col.setSpacing(8)
            self._cols.addLayout(col, 1)
        area.setWidget(body)
        single_lay.addWidget(area, 1)

        # ① 실시권자
        c1, l1 = self._card("1", "실시권자", "아무 칸에나 일부만 적으면 전에 쓴 거래처를 찾아 줘요")
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        self.bizno = QLineEdit()
        self.bizno.setPlaceholderText("000-00-00000 (Enter 조회)")
        self.bizno.setMaxLength(20)
        self.bizno.returnPressed.connect(self._bizno_enter)
        self.bizno.editingFinished.connect(self._bizno_done)
        self.biz_btn = QPushButton("조회")
        self.biz_btn.setObjectName("soft")
        self.biz_btn.clicked.connect(self._lookup_business)
        self.company = QLineEdit()
        self.ceo = QLineEdit()
        self.ceo.setToolTip("사업자등록증의 현행 대표자. 조회된 대표자는 예전 정보일 수 있어 [진위확인]으로 확인하세요.")
        self.ceo_title = QComboBox()
        self.ceo_title.setEditable(True)
        self.ceo_title.addItems(["대표이사", "대표", "공동대표이사"])
        self.address = QLineEdit()
        # 개업일자 + 국세청 진위확인 (개인사업자도 대표자·개업일자가 맞는지 확인할 수 있다)
        self.start_date = QLineEdit()
        self.start_date.setPlaceholderText("2019. 3. 5.")
        self.start_date.setToolTip("사업자등록증의 '개업연월일'. 대표자 성명과 함께 국세청 자료와 맞는지 확인할 때 써요.")
        self.start_date.returnPressed.connect(lambda: self.verify_btn.isVisible() and self._verify_business())
        self.verify_btn = QPushButton("진위확인")
        self.verify_btn.setObjectName("soft")
        self.verify_btn.setToolTip("사업자등록번호·대표자 성명·개업일자(상호를 넣었으면 상호도)가 국세청 자료와 맞는지 확인해요.\n"
                                   "개인사업자처럼 조회로 정보를 찾을 수 없을 때 직접 넣은 값을 확인하는 데 좋아요.")
        self.verify_btn.clicked.connect(self._verify_business)
        self.biz_status = label("", "faint", wrap=True)
        self.phone = QLineEdit()
        self.phone.setPlaceholderText("063-000-0000")
        self.phone.setToolTip("계약서 앞의 수의계약신청서 '연락처' 칸에 들어가요")
        self.corp_no = QLineEdit()
        self.corp_no.setPlaceholderText("000000-0000000")
        self.corp_no.setToolTip("법인만 — 농림축산검역본부 서식의 서명란에 들어가요. 법인은 사업자 조회를 하면 채워져요")
        self._build_partner_search()
        grid.addWidget(label("사업자등록번호", "field"), 0, 0)
        row = QHBoxLayout()
        row.addWidget(self.bizno, 1)
        row.addWidget(self.biz_btn)
        row.addSpacing(6)
        row.addWidget(label("법인등록번호", "field"))
        row.addWidget(self.corp_no, 1)
        self.biz_reset = QPushButton("초기화")
        self.biz_reset.setObjectName("soft")
        self.biz_reset.setToolTip("사업자등록번호·상호·대표자·주소를 비워요")
        self.biz_reset.clicked.connect(self._reset_business)
        row.addWidget(self.biz_reset)
        grid.addLayout(row, 0, 1)
        grid.addWidget(label("상호", "field"), 1, 0)
        r1 = QHBoxLayout()                                # 연락처는 상호 줄에 함께 (줄을 늘리면 특허 표가 좁아진다)
        r1.addWidget(self.company, 5)
        r1.addSpacing(6)
        r1.addWidget(label("연락처", "field"))
        r1.addWidget(self.phone, 3)
        grid.addLayout(r1, 1, 1)
        grid.addWidget(label("대표자", "field"), 2, 0)
        r2 = QHBoxLayout()
        r2.addWidget(self.ceo, 3)
        r2.addWidget(self.ceo_title, 2)
        r2.addSpacing(6)
        r2.addWidget(label("개업일자", "field"))          # 대표자 줄에 함께 — 진위확인은 대표자·개업일자로
        r2.addWidget(self.start_date, 3)
        r2.addWidget(self.verify_btn)
        grid.addLayout(r2, 2, 1)
        grid.addWidget(label("주소", "field"), 3, 0)
        grid.addWidget(self.address, 3, 1)
        grid.setColumnStretch(1, 1)
        l1.addLayout(grid)
        self.biz_bad = label("⚠ 사업자등록번호의 검증번호가 맞지 않아요 — 잘못 친 숫자가 있는지 확인하세요.", "faint", wrap=True)
        self.biz_bad.setStyleSheet("color:#D22030")
        self.biz_bad.hide()
        self.bizno.textChanged.connect(self._check_bizno)
        l1.addWidget(self.biz_bad)
        l1.addWidget(self.biz_status)
        left.addWidget(c1)

        # ② 특허
        c2, l2 = self._card("2", "계약 특허", "여럿이면 줄 추가")
        prow = QHBoxLayout()
        self.pat_no = QLineEdit()
        self.pat_no.setPlaceholderText("출원번호·등록번호")
        self.pat_kind = QComboBox()
        self.pat_kind.addItems(["자동 판단", "출원번호", "등록번호", "발명의 명칭"])
        self.pat_btn = QPushButton("조회해서 추가")
        self.pat_btn.setObjectName("soft")
        self.pat_btn.clicked.connect(self._lookup_patent)
        self.pat_no.returnPressed.connect(self._lookup_patent)
        self.pat_no.setToolTip("여러 건은 쉼표·띄어쓰기·줄바꿈으로 나눠 한꺼번에 붙여 넣을 수 있어요. Enter 로 추가돼요.")
        prow.addWidget(self.pat_no, 1)
        prow.addWidget(self.pat_kind)
        prow.addWidget(self.pat_btn)
        self.pat_reset = QPushButton("초기화")
        self.pat_reset.setObjectName("soft")
        self.pat_reset.setToolTip("입력한 번호와 계약 특허 표를 모두 비워요")
        self.pat_reset.clicked.connect(self._reset_patents)
        prow.addWidget(self.pat_reset)
        l2.addLayout(prow)
        self.patents = self._table(PATENT_COLS, [140, 110, 260, 150])
        ph = self.patents.horizontalHeader()             # 발명의 명칭이 남는 폭을 받고, 번호·권리자·출원일은 글 폭만큼
        ph.setMinimumSectionSize(60)
        for c in (0, 1, 4):
            ph.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        ph.setSectionResizeMode(3, QHeaderView.Interactive)      # 공동특허는 권리자가 길어 명칭을 밀어낸다 — 끌어서 넓힐 수 있다
        self.patents.setColumnWidth(3, 140)
        ph.setSectionResizeMode(2, QHeaderView.Stretch)
        self._table_keys(self.patents, ["", "", "", "", ""])
        self.patents.setToolTip(PASTE_TIP)
        self.patents.itemChanged.connect(lambda it: self._unmark_patent(it.row()))
        self.patents.horizontalHeaderItem(4).setToolTip("출원일 (조회하면 채워져요, 예: 2020-09-24). 실시기간이 특허 존속기간"
                                                         "(출원일 + 20년)을 넘는지 확인하는 데 써요. 비워 두면 출원번호의 연도로 봐요.")
        self.patents.horizontalHeaderItem(3).setToolTip("특허권자·출원인 (조회하면 채워져요). 서식 자동 선택에 써요 — "
                                                         "예) 대한민국(농림축산검역본부장) → 검역본부 서식")
        l2.addWidget(self.patents, 1)            # 창을 키우면 표가 함께 늘어난다
        prow2 = self._row_buttons(self.patents, lambda: self._add_row(self.patents, ["", "", "", "", ""]))
        self.pat_check = QPushButton("상태 확인")
        self.pat_check.setToolTip("표에 있는 특허를 KIPRIS 로 다시 조회해 소멸·거절된 것과 등록번호·명칭이 다른 것을 알려 줘요. "
                                  "빈 칸은 채우고, 적은 값은 그대로 둬요")
        self.pat_check.clicked.connect(self._recheck_patents)
        prow2.insertWidget(0, self.pat_check)
        self.split = QCheckBox("특허마다 계약서 따로")
        self.split.setToolTip("특허가 여럿이면 특허마다 계약서를 하나씩, 한 번에 만들어요 (서식 자동 선택도 특허마다 따로).\n"
                              "끄면 한 계약서에 특허를 모두 넣어요")
        self.split.setChecked(cfg.get("split_patents", True))
        self.split.toggled.connect(lambda v: (self.lib.set_config(split_patents=v), self._recalc()))
        prow2.insertWidget(0, self.split)
        self.patents.model().rowsRemoved.connect(self._patents_removed)
        self._head_buttons(l2, prow2)
        self.pat_status = StatusLabel()
        l2.addWidget(self.pat_status)
        self.letter_btn = QPushButton()                   # 공동특허가 있을 때만 보인다
        self.letter_btn.setObjectName("soft")
        self.letter_btn.setToolTip("권리자가 국가 말고 더 있는 특허예요. 공유자에게 보낼 '실시허락 동의 알림 및 회신 요청' 공문을 만들어요")
        self.letter_btn.clicked.connect(self._open_letters)
        self.letter_btn.hide()
        l2.addWidget(self.letter_btn)
        left.addWidget(c2, 1)

        # ③ 실시기간·실시료
        c3, l3 = self._card("3", "실시기간·실시료", "제품마다 한 줄")
        drow = QHBoxLayout()
        self.start = QDateEdit(QDate.currentDate())
        self.start.setCalendarPopup(True)
        self.start.setDisplayFormat("yyyy. M. d.")
        self.years = QSpinBox()
        self.years.setRange(1, MAX_YEARS)
        self.years.setValue(3)
        self.years.setSuffix("년간")
        self.period = label("", "sub")
        drow.addWidget(label("실시 시작일", "field"))
        drow.addWidget(self.start)
        drow.addWidget(self.years)
        drow.addWidget(self.period, 1)
        l3.addLayout(drow)
        self.products = self._table(PRODUCT_COLS, [], fit=True)
        for i, tip in enumerate(PRODUCT_TIPS):
            self.products.horizontalHeaderItem(i).setToolTip(tip)
        self.products.itemChanged.connect(lambda *_: self._recalc())
        self._table_keys(self.products, ["", "", "개", "", "", "3", "100", "", ""])
        self.products.setToolTip(PASTE_TIP)
        self.products.setColumnHidden(PATENT_NO_COL, True)
        l3.addWidget(self.products, 1)
        self._head_buttons(l3, self._row_buttons(self.products, lambda: self._add_row(
            self.products, ["", "", "개", "", "", "3", "100", "", ""])))
        self.total = label("", "total")
        self.total.setToolTip("예정 실시료 = 총판매예정수량 × 제품판매단가 × 점유율 × 기본율 × 국가지분율 (원 단위 아래 버림)")
        self.min_royalty = QLineEdit()                    # 전용실시권 서식에만 쓴다
        self.min_royalty.setPlaceholderText("원")
        self.min_royalty.setFixedWidth(110)
        self.min_royalty.setToolTip("전용실시권 서식의 '최소실시료' (다른 서식에서는 쓰지 않아요)")
        trow3 = QHBoxLayout()
        trow3.addWidget(self.total, 1)
        trow3.addSpacing(6)
        trow3.addWidget(label("최소실시료(전용)", "field"))
        trow3.addWidget(self.min_royalty)
        l3.addLayout(trow3)
        right.addWidget(c3, 1)

        # ④ 계약일
        c4, l4 = self._card("4", "계약일·특약사항·신청서", "모두 선택 — 비워 두면 서식 그대로")
        crow = QHBoxLayout()
        self.use_date = QCheckBox("계약일 넣기")
        self.cdate = QDateEdit(QDate.currentDate())
        self.cdate.setCalendarPopup(True)
        self.cdate.setDisplayFormat("yyyy년 M월 d일")
        self.cdate.setEnabled(False)
        self.use_date.toggled.connect(self.cdate.setEnabled)
        crow.addWidget(self.use_date)
        crow.addWidget(self.cdate)
        crow.addSpacing(14)
        self.use_apply = QCheckBox("신청일 넣기")
        self.use_apply.setToolTip("계약서 앞의 수의계약신청서에 적는 날짜예요")
        self.adate = QDateEdit(QDate.currentDate())
        self.adate.setCalendarPopup(True)
        self.adate.setDisplayFormat("yyyy년 M월 d일")
        self.adate.setEnabled(False)
        self.use_apply.toggled.connect(self.adate.setEnabled)
        crow.addWidget(self.use_apply)
        crow.addWidget(self.adate)
        crow.addStretch(1)
        l4.addLayout(crow)
        arow = QHBoxLayout()
        self.basis = QLineEdit()
        self.basis.setPlaceholderText("비우면 직무발명 처분 규정 제11조제1항")
        self.basis.setToolTip("수의계약신청서의 '수의계약의 근거' 칸. 비우면 서식에 적힌 기본 근거가 들어가요:\n"
                              "「국가공무원 등 직무발명의 처분ㆍ관리 및 보상 등에 관한 규정」 제11조제1항")
        arow.addWidget(label("수의계약의 근거", "field"))
        arow.addWidget(self.basis, 3)
        self.consent = QComboBox()
        self.consent.addItems(["표시 안 함", *CONSENT])
        self.consent.setToolTip("수의계약신청서의 '행정정보 공동이용 사전동의' 칸에 √ 를 넣어요. 신청인이 답한 대로 고르세요.\n"
                                "'표시 안 함'이면 두 칸을 비워 두고 신청인이 직접 표시해요")
        arow.addSpacing(6)
        arow.addWidget(label("행정정보 동의", "field"))
        arow.addWidget(self.consent)
        l4.addLayout(arow)
        l4.addWidget(label("특약사항 — 여러 줄이면 줄마다 한 문단으로 들어가요", "field"))
        self.special = QPlainTextEdit()
        self.special.setPlaceholderText("예) 1. 실시권자는 계약 후 3개월 안에 기술지도를 1회 받는다.\n    2. 실시료는 두 번에 나누어 낸다.")
        self.special.setFixedHeight(58)
        l4.addWidget(self.special)
        right.addWidget(c4)

        for t in (self.patents, self.products):        # 특허·제품이 바뀌면 서식 자동 선택
            m = t.model()
            for sig in (m.rowsInserted, m.rowsRemoved, m.dataChanged):
                sig.connect(lambda *_: QTimer.singleShot(0, self._auto_template))
        self.start.dateChanged.connect(lambda *_: self._recalc())
        self.years.valueChanged.connect(lambda *_: self._recalc())
        self._add_row(self.products, ["", "", "개", "", "", "3", "100", "", ""])

        # 아래 고정 줄: (서식 목록에서 고른 서식) + 만들기
        bar = QFrame()
        bar.setObjectName("actionBar")
        btns = QHBoxLayout(bar)
        btns.setContentsMargins(16, 6, 8, 6)
        self.tpl_using = label("", "sub")
        btns.addWidget(self.tpl_using, 1)
        self.single_auto = QCheckBox("특허·보유기관에 맞춰 서식 자동 선택")
        self.single_auto.setToolTip("특허가 등록인지 출원 중인지, 권리자(보유기관)가 어디인지, 제품이 몇 개인지에 맞춰\n"
                                    "위 서식 목록에서 서식을 골라요. 서식 이름 맨 앞 '기관명_'(예: 검역본부_…)이 권리자에\n"
                                    "들어 있으면 그 기관 서식, 아니면 기관 표시 없는 서식. 무상·전용실시권 서식은 직접 고르세요. 직접 다른 서식을 눌러도 돼요.")
        self.single_auto.setChecked(cfg.get("single_auto_template", True))
        self.single_auto.toggled.connect(lambda v: (self.lib.set_config(single_auto_template=v), self._auto_template()))
        btns.addWidget(self.single_auto)
        self.reset_all_btn = QPushButton("전체 초기화")
        self.reset_all_btn.setToolTip("실시권자·특허·실시기간·제품·계약일·특약사항을 모두 처음 상태로 (서식·설정·거래처 기록은 그대로)")
        self.reset_all_btn.clicked.connect(lambda: self._reset_all(ask=True))
        btns.addWidget(self.reset_all_btn)
        self.pdf = self._pdf_box(cfg)
        btns.addWidget(self.pdf)
        self.preview_btn = QPushButton("미리보기")
        self.preview_btn.setToolTip("만들기 전에 계약서에 들어갈 값과 확인할 점(못 채우는 자리·존속기간 등)을 한 화면으로 봐요")
        self.preview_btn.clicked.connect(self._preview)
        btns.addWidget(self.preview_btn)
        make = QPushButton("이 계약서 만들기")
        make.setObjectName("primary")
        make.clicked.connect(lambda: self._make())
        btns.addWidget(make)
        self.make_btn = make
        single_lay.addWidget(bar)
        self._refresh_templates()
        self._apply_key_state()
        self._recalc()

    # ---------------------------------------------------------------- 만든 계약·법령
    def _open_ledger(self):
        from .extras_gui import LedgerDialog
        dlg = LedgerDialog(self.lib, self)
        dlg.exec()
        if dlg.picked:
            self.load_from_ledger(dlg.picked)

    def _open_partners(self):
        from .extras_gui import PartnersDialog
        dlg = PartnersDialog(self.lib, self)
        dlg.exec()
        if dlg.picked:
            self.use_partner(dlg.picked)

    def use_partner(self, rec: dict, where: str = "목록에서") -> None:
        """고른 거래처를 '한 건 만들기'의 실시권자 칸에 채운다 (특허·제품 등은 그대로)."""
        self.ceo_title.setCurrentIndex(0)               # 직함이 빈 기록이면 앞 회사의 직함이 남지 않게 처음 값으로
        self.ceo_title.setEditText(self.ceo_title.itemText(0))
        self._partner_values({k: v or "" for k, v in rec.items()})
        self.tabs.setCurrentIndex(0)
        self.biz_status.setText(f"거래처 {where} 채웠어요 ({rec.get('updated') or ''} 기록) — 바뀐 것이 없는지 확인하세요.")

    def load_from_ledger(self, rec: dict) -> bool:
        """만든 계약 목록의 계약을 '한 건 만들기'에 불러온다."""
        from . import ledger
        data = ledger.to_input(rec)
        if not self._load_input(data, rec.get("template") or "", title="만든 계약 불러오기",
                                name=f"{data.company or '상호 없음'} 계약"):
            return False
        if not ledger.has_input(rec):
            QMessageBox.information(self, "만든 계약 불러오기", "예전 버전에서 적힌 계약이라 주소·제품 내용은 남아 있지 않아요 — "
                                    "사업자등록번호 [조회]와 제품 표를 채워 주세요.")
        return True

    def _open_laws(self):
        from .extras_gui import LawsDialog
        LawsDialog(self).exec()

    def _record_contract(self, data, file: str, template: str, key: str = "", fields=None):
        """만든 계약을 목록에 적는다 (못 적어도 계약서 만들기는 그대로)."""
        from . import ledger
        try:
            ledger.add(self.lib, data, file, template, key, royalty=None if uses_amounts(fields) else
                       data.min_royalty if "최소실시료" in fields else 0)
        except OSError:
            pass

    def _pdf_box(self, cfg) -> QCheckBox:
        """'PDF로도 저장' — 이 PC의 한글로 만든다. 한글이 없으면 꺼 둔다."""
        from .pdf_export import available
        box = QCheckBox("PDF로도 저장")
        if available():
            box.setChecked(cfg.get("contract_pdf", True))
            box.setToolTip("이 PC의 한글로 같은 이름의 PDF 파일을 함께 만들어요")
            box.toggled.connect(self._pdf_toggled)
        else:
            box.setChecked(False)
            box.setEnabled(False)
            box.setText("PDF로도 저장 (한글 필요)")
            box.setToolTip("PDF는 이 PC에 설치된 한글(한컴오피스)로 만들어요. 한글이 설치된 PC에서 쓸 수 있어요.")
        return box

    def _pdf_toggled(self, v: bool):
        self.lib.set_config(contract_pdf=v)
        for b in (getattr(self, "pdf", None), getattr(self, "batch_pdf", None)):      # 두 탭의 선택을 같게
            if b is not None and b.isChecked() != v:
                b.blockSignals(True)
                b.setChecked(v)
                b.blockSignals(False)

    def _card(self, num: str, title: str, hint: str = ""):
        """번호 붙은 흰 카드 (구역 구분)."""
        fr = QFrame()
        fr.setObjectName("ccard")
        lay = QVBoxLayout(fr)
        lay.setContentsMargins(16, 10, 16, 12)
        lay.setSpacing(6)
        head = QHBoxLayout()
        head.setSpacing(8)
        badge = self._label(num, "badge")
        badge.setAlignment(Qt.AlignCenter)
        head.addWidget(badge)
        head.addWidget(self._label(title, "ctitle"))
        if hint:
            head.addWidget(self._label(hint, "faint"))
        head.addStretch(1)
        lay.addLayout(head)
        return fr, lay

    WIDE = 1280             # 이 폭 이상이면 두 열

    def resizeEvent(self, e):
        super().resizeEvent(e)
        wide = self.width() >= self.WIDE
        want = QBoxLayout.LeftToRight if wide else QBoxLayout.TopToBottom
        if self._cols.direction() != want:
            self._cols.setDirection(want)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:            # 실수로 Esc 를 눌러 입력하던 내용이 사라지지 않게
            e.ignore()
            return
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            # 입력칸에서 Enter 를 누르면 QDialog 는 '기본 버튼'(맨 처음 만든 [인증키 설정…])을 누른다.
            # 입력칸의 Enter 동작(조회·추가)은 각 칸의 returnPressed 가 맡으므로 창에서는 삼킨다.
            e.accept()
            return
        super().keyPressEvent(e)

    def showEvent(self, e):
        pop = getattr(self, "_startup_popup", None)
        if pop is not None:                           # 처음 화면에 뜰 때 한 번만
            self._startup_popup = None
            QTimer.singleShot(400, pop)
        # 버튼이 포커스를 받으면 기본 버튼이 되는 Qt 기본값도 끈다 (Enter 로 엉뚱한 버튼이 눌리지 않게)
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
            b.setDefault(False)
        super().showEvent(e)

    def _apply_key_state(self):
        """인증키가 있으면 조회, 없으면 직접 입력하게 버튼·안내를 바꾼다 (키를 바꾼 뒤에도 다시 부른다)."""
        has_biz = bool(get_secret(self.lib, "datagokr"))
        has_pat = bool(get_secret(self.lib, "kipris"))
        self.biz_btn.setVisible(has_biz)
        self.verify_btn.setVisible(has_biz)
        self.bizno.setPlaceholderText("000-00-00000 (Enter 조회)" if has_biz else "000-00-00000")
        self.biz_status.setText("" if has_biz else
                                "공공데이터포털 인증키가 없어 상호·대표자·주소를 직접 입력해요. "
                                "[인증키 설정…]에서 키를 넣으면 사업자등록번호로 조회할 수 있어요.")
        self.pat_check.setVisible(has_pat)
        self.pat_btn.setText("조회해서 추가" if has_pat else "추가")
        self.pat_no.setPlaceholderText("출원번호·등록번호 또는 발명의 명칭" if has_pat else "출원번호 또는 등록번호")
        self.pat_no.setToolTip("예) 출원번호 10-2020-0123456, 등록번호 10-2345678. 여러 건은 쉼표·띄어쓰기로 나눠 한꺼번에 넣고 "
                               "Enter 를 누르세요." + ("\n발명의 명칭(일부)을 넣으면 찾은 특허 목록에서 골라 넣어요." if has_pat else " 추가한 뒤 표에서 나머지 번호·발명의 명칭을 적으세요."))
        self.pat_status.setText("" if has_pat else
                                "KIPRIS Plus 인증키가 없어 특허 정보를 직접 입력해요. 표의 칸을 두 번 눌러 고치세요.")
        any_key = has_biz or has_pat
        self.batch_lookup.setEnabled(any_key)
        self.batch_lookup.setChecked(any_key)
        self.batch_lookup.setText("빈 칸은 조회해서 채우기" if any_key else "조회 안 함 (인증키 없음)")
        self.batch_lookup.setToolTip("엑셀에 비어 있는 발명의 명칭·등록번호·상호·대표자·주소를 KIPRIS·공공데이터포털로 채워요" if any_key
                                     else "인증키가 없어 엑셀에 적은 값만 써요. 빈 칸은 '확인할 점'으로 알려 드려요.")
        if hasattr(self, "batch_table"):
            self._show_batch()
        if hasattr(self, "search_tab"):
            self.search_tab.apply_key_state()

    # ---------------------------------------------------------------- 업데이트
    def _check_update(self, quiet: bool):
        """새 버전 확인. quiet: 켤 때 자동 확인 — 새 버전이 없거나 실패하면 아무것도 띄우지 않는다."""
        from . import __version__, updater
        if getattr(self, "_installing", False) or self._auto_state == "downloading":   # 설치·미리 받기 중에는 다시 않는다
            return
        if self._auto_state == "ready" and not quiet:
            return self._offer_restart()
        if self._new_release is not None and not quiet:
            return self._offer_update(self._new_release)
        self.update_btn.setEnabled(False)
        w = self._Worker(updater.check)
        self.workers.append(w)

        def done(rel):
            self.update_btn.setEnabled(True)
            if rel is None:
                if not quiet:
                    box = QMessageBox(QMessageBox.Information, "최신 버전이에요",
                                      f"지금 쓰는 {__version__} 이(가) 최신 버전이에요.", QMessageBox.Ok, self)
                    self._auto_checkbox(box)
                    box.exec()
                return
            self._new_release = rel
            self._set_update_btn(f"새 버전 {rel.version} 설치")
            ready = updater.staged(self.lib) if quiet and updater.auto_enabled(self.lib) else None
            if ready and ready[0] == rel.version:   # 이미 받아 두었으면 (다른 창이 켜져 있어 미룬 경우) 다시 받지 않는다
                self._auto_ready(rel.version)
            elif quiet and updater.auto_allowed(self.lib, rel.version) and updater.can_self_update():
                self._auto_download(rel)          # 자동 업데이트: 알아서 받아 두고 다음에 켤 때 설치
            elif not quiet:
                self._offer_update(rel)

        def fail(msg):
            self.update_btn.setEnabled(True)
            if not quiet:
                QMessageBox.warning(self, "업데이트를 확인하지 못했어요", msg)
        w.done.connect(done)
        w.failed.connect(fail)
        w.start()

    def _set_update_btn(self, text: str, primary: bool = True, enabled: bool = True, tip: str = ""):
        self.update_btn.setText(text)
        self.update_btn.setEnabled(enabled)
        self.update_btn.setToolTip(tip or "새 버전이 있는지 확인하고, 있으면 프로그램 안에서 바로 설치해요")
        self.update_btn.setObjectName("primary" if primary else "")
        self.update_btn.style().unpolish(self.update_btn)
        self.update_btn.style().polish(self.update_btn)

    def _auto_checkbox(self, box: QMessageBox) -> QCheckBox:
        """업데이트 안내 창 아래에 '자동 업데이트' 켜기·끄기 칸을 붙인다 (바로 저장)."""
        from . import updater
        cb = QCheckBox("자동 업데이트 — 새 버전을 알아서 받아 두고, 다음에 켤 때 설치")
        cb.setChecked(updater.auto_enabled(self.lib))
        cb.toggled.connect(self._set_auto_update)
        box.setCheckBox(cb)
        return cb

    def _set_auto_update(self, on: bool):
        from . import updater
        self.lib.set_config(auto_update=bool(on))
        if not on and self._auto_state == "ready":     # 끄면 받아 둔 것은 버리고 직접 설치로
            updater.drop_staged(self.lib)
            self._auto_state = None
            if self._new_release is not None:
                self._set_update_btn(f"새 버전 {self._new_release.version} 설치")

    def _auto_ready(self, version: str):
        self._auto_state = "ready"
        self._set_update_btn(f"새 버전 {version} 준비됨",
                             tip="새 버전을 받아 두었어요. 다음에 프로그램을 켤 때 저절로 설치돼요. 눌러서 지금 설치할 수도 있어요.")

    def _others_open(self) -> bool:
        """이 프로그램 창이 또 켜져 있으면 알리고 True — 켜져 있으면 파일을 바꿀 수 없어 설치가 실패한다."""
        from . import updater
        if not updater.other_running(self.lib):
            return False
        QMessageBox.information(self, "다른 창을 닫아 주세요", "이 프로그램 창이 하나 더 켜져 있어 지금은 설치할 수 없어요.\n"
                                                      "다른 창을 닫은 뒤 다시 눌러 주세요.")
        return True

    def _auto_download(self, rel):
        """자동 업데이트: 새 버전을 조용히 받아 풀어 둔다. 다 되면 다음에 켤 때 저절로 설치되고,
        버튼으로 바로 다시 시작해 설치할 수도 있다. 실패하면 조용히 [새 버전 설치] 버튼으로 돌아간다."""
        from . import updater
        self._auto_state = "downloading"
        self._set_update_btn(f"새 버전 {rel.version} 받는 중…", enabled=False,
                             tip="자동 업데이트 — 새 버전을 뒤에서 받고 있어요. 계속 쓰셔도 돼요.")
        lib = self.lib
        w = self._Worker(lambda: updater.prepare(rel, work=updater.stage_work(lib)))
        self.workers.append(w)

        def done(res):
            work, new_dir = res
            updater.save_staged(self.lib, rel.version, work, new_dir)
            self._auto_ready(rel.version)

        def fail(_msg):
            self._auto_state = None
            self._set_update_btn(f"새 버전 {rel.version} 설치")
        w.done.connect(done)
        w.failed.connect(fail)
        w.start()

    def _offer_restart(self):
        """미리 받아 둔 새 버전 — 지금 다시 시작해 설치할지, 다음에 켤 때 설치할지."""
        from . import __version__, updater
        st = updater.staged(self.lib)
        if st is None:                                  # 받아 둔 파일이 없어졌으면 처음부터
            self._auto_state = None
            self._new_release = None
            self._set_update_btn("업데이트 확인", primary=False)
            return self._check_update(quiet=False)
        version, work, new_dir = st
        box = QMessageBox(self)
        box.setWindowTitle(f"새 버전 {version}")
        box.setText(f"새 버전 {version} 을(를) 받아 두었어요 (지금 {__version__}).\n\n"
                    "[지금 다시 시작]을 누르면 프로그램을 닫고 새 버전으로 다시 열어요. 입력 중인 내용은 저장해 두니 다시 열린 뒤 이어서 할 수 있어요.\n"
                    "[다음에 켤 때]를 누르면 지금은 그대로 쓰고, 다음에 프로그램을 켤 때 저절로 설치돼요.")
        if self._new_release is not None and self._new_release.notes:
            n = self._new_release.notes
            box.setDetailedText(n[:1200] + ("…" if len(n) > 1200 else ""))
        now = box.addButton("지금 다시 시작", QMessageBox.AcceptRole)
        box.addButton("다음에 켤 때", QMessageBox.RejectRole)
        self._auto_checkbox(box)
        box.exec()
        if box.clickedButton() is not now or self._auto_state != "ready":   # 창에서 자동 업데이트를 껐으면 그대로
            return
        if self._others_open():
            return
        self._installing = True
        self.update_btn.setEnabled(False)
        dlg = UpdateDialog(version, 0, self)
        dlg.show()
        self._launch_update(version, work, new_dir, dlg, {"stage": "restart", "got": 0, "total": 0},
                            lambda text: (dlg.finish(), setattr(self, "_installing", False),
                                          self.update_btn.setEnabled(True),
                                          QMessageBox.warning(self, "업데이트하지 못했어요", text)))

    def _launch_update(self, version: str, work, new_dir, dlg, state: dict, failed) -> None:
        """받아 둔 새 버전으로 교체 스크립트를 띄우고 프로그램을 끝낸다. 띄우지 못하면 failed(안내 글)."""
        from . import updater
        try:
            log = updater.begin_install(self.lib, version)   # 다음에 켰을 때 실제로 깔렸는지 확인
            # 새 버전이 켜지면 남기는 표식 — 스크립트가 기다렸다가, 안 생기면 예전 버전으로 되돌린다
            updater.launch(work, new_dir, log=log, version=version, marker=Path(self.lib.home) / updater.MARKER)
        except OSError as e:
            self.lib.set_config(pending_update="")
            updater.cleanup(work)
            return failed(f"설치를 시작하지 못했어요: {e}")
        self.save_draft()                          # 다시 열린 뒤 이어서 할 수 있게
        state["stage"] = "restart"
        dlg.show_stage(state)
        # 창이 '다시 여는 중'을 보여 준 뒤 끝낸다 — 끝나면 스크립트가 파일을 바꾸고 새 버전을 연다
        QTimer.singleShot(700, QApplication.instance().quit)
        updater.exit_soon(6)                     # 조회 중인 작업 등으로 안 끝나면 강제로 — 끝나야 파일을 바꾼다

    def _show_changes(self):
        from . import __version__
        from .updater import RELEASES_PAGE, changelog_text
        box = QMessageBox(self)
        box.setWindowTitle("바뀐 점")
        box.setText(f"지금 버전: {__version__}\n\n{changelog_text()}")
        page = box.addButton("릴리스 페이지", QMessageBox.ActionRole)
        box.addButton("닫기", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is page:
            QDesktopServices.openUrl(QUrl(RELEASES_PAGE))

    def _update_failed(self, text: str):
        from . import updater
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("업데이트하지 못했어요")
        box.setText(text)
        page = box.addButton("릴리스 페이지 열기", QMessageBox.ActionRole)
        box.addButton("닫기", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is page:
            QDesktopServices.openUrl(QUrl(updater.RELEASES_PAGE))

    def _offer_update(self, rel):
        from . import __version__, updater
        notes = rel.notes[:1200] + ("…" if len(rel.notes) > 1200 else "")
        if not updater.can_self_update():
            if QMessageBox.question(self, f"새 버전 {rel.version}",
                                    f"지금 {__version__} → 새 버전 {rel.version}\n\n"
                                    + ("소스로 실행 중이라" if updater.install_dir() is None else
                                       "프로그램 폴더에 쓸 수 없어(예: Program Files)")
                                    + " 자동 설치를 할 수 없어요. 릴리스 페이지를 열까요?") == QMessageBox.Yes:
                QDesktopServices.openUrl(QUrl(rel.page))
            return
        box = QMessageBox(self)
        box.setWindowTitle(f"새 버전 {rel.version}")
        box.setText(f"지금 {__version__} → 새 버전 {rel.version} 을(를) 설치할까요?\n\n"
                    "내려받은 뒤 프로그램을 닫고 새 버전으로 다시 열어요. 입력 중인 내용은 저장해 두니 다시 열린 뒤 이어서 할 수 있어요. "
                    "등록한 서식·설정·거래처 기록은 그대로예요.")
        if notes:
            box.setDetailedText(notes)
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.button(QMessageBox.Yes).setText("지금 설치")
        box.button(QMessageBox.No).setText("나중에")
        self._auto_checkbox(box)
        if box.exec() != QMessageBox.Yes or self._others_open():
            return
        self._install_update(rel)

    def _install_update(self, rel):
        """새 버전을 받아 풀고, 프로그램을 닫으면 교체 스크립트가 바꾸고 다시 연다.
        진행은 한 창(UpdateDialog)에서 단계별로 보여 주고, 설치 중에는 닫히거나 두 번 시작되지 않게 막는다."""
        from . import updater
        if getattr(self, "_installing", False):
            return
        self._installing = True
        self.update_btn.setEnabled(False)
        dlg = UpdateDialog(rel.version, rel.size, self)
        state = {"stage": "download", "got": 0, "total": rel.size}

        def progress(got, total):                  # 작업 스레드 — 값만 남기고 타이머가 그린다
            state["got"], state["total"] = got, total or state["total"]

        def stage(name):
            state["stage"] = name
        dlg.start_polling(state)
        dlg.show()
        w = self._Worker(lambda: updater.prepare(rel, progress, stage=stage))
        self.workers.append(w)

        def finish_failed(text):
            dlg.finish()
            self._installing = False
            self.update_btn.setEnabled(True)
            QMessageBox.warning(self, "업데이트하지 못했어요", text)

        def done(res):
            work, new_dir = res
            self._launch_update(rel.version, work, new_dir, dlg, state, finish_failed)

        def fail(msg):
            finish_failed(msg + f"\n\n릴리스 페이지에서 직접 받을 수도 있어요: {rel.page}")
        w.done.connect(done)
        w.failed.connect(fail)
        w.start()

    def _edit_keys(self):
        if KeyDialog(self.lib, self).exec():
            self._apply_key_state()

    # ---------------------------------------------------------------- 서식 목록
    def _templates(self) -> list[dict]:
        return templates(self.lib)

    def _user_templates(self) -> list[dict]:
        return user_templates(self.lib)

    def _save_templates(self, items):
        self.lib.set_config(contract_templates=items, contract_tpl_single="", contract_tpl_multi="")
        self._refresh_templates()

    def _refresh_templates(self):
        items = self._templates()
        self._tpl_rows = items
        self.tpl_list.blockSignals(True)
        self.tpl_list.setRowCount(0)
        for t in items:
            r = self.tpl_list.rowCount()
            self.tpl_list.insertRow(r)
            name = QTableWidgetItem(t["name"])
            name.setToolTip("두 번 누르면 서식 파일을 열어요. F2 를 눌러 이름을 고쳐요. 엑셀 '서식' 칸에 이 이름을 적어요."
                            + (f"\n기본 서식 원래 이름: {t['stem']} (이름을 비우면 되돌아가요)" if t.get("builtin") else ""))
            if t.get("builtin"):
                file_ = QTableWidgetItem("기본 서식 (프로그램에 들어 있음)")
                file_.setFlags(file_.flags() & ~Qt.ItemIsEditable)
                file_.setToolTip(f"{Path(t['path']).name}\n프로그램에 들어 있는 파일이에요. 이름은 왼쪽 '서식 이름'에서 바꿔요.")
            else:
                ok = Path(t["path"]).exists()
                file_ = QTableWidgetItem(Path(t["path"]).stem if ok else f"{Path(t['path']).name} (파일 없음)")
                if not ok:
                    file_.setFlags(file_.flags() & ~Qt.ItemIsEditable)
                file_.setToolTip(t["path"] + ("\n두 번 누르면 파일을 열고, F2 로 실제 파일 이름을 바꿔요 (.hwpx 는 그대로)" if ok else ""))
            self.tpl_list.setItem(r, 0, name)
            self.tpl_list.setItem(r, 1, file_)
        self.tpl_list.blockSignals(False)
        want = self.lib.config().get("contract_tpl_selected", "")
        r = next((i for i, t in enumerate(items) if t["path"] == want), 0)
        if items:
            self.tpl_list.blockSignals(True)
            self.tpl_list.selectRow(r)
            self.tpl_list.blockSignals(False)
        self._update_using()
        if not items:
            self.tpl_list.setRowCount(1)
            empty = QTableWidgetItem("서식이 없어요. [서식 추가…]로 계약서 서식(HWPX)을 등록하세요.")
            empty.setFlags(Qt.ItemIsEnabled)
            self.tpl_list.setItem(0, 0, empty)
            self._tpl_rows = []

    def _selected_template(self) -> dict | None:
        """서식 목록에서 고른 서식 (없으면 저장해 둔 선택, 그것도 없으면 첫 서식)."""
        rows = getattr(self, "_tpl_rows", [])
        r = self.tpl_list.currentRow() if self.tpl_list.selectedItems() else -1
        if 0 <= r < len(rows):
            return rows[r]
        want = self.lib.config().get("contract_tpl_selected", "")
        return next((t for t in rows if t["path"] == want), rows[0] if rows else None)

    def _template_selected(self):
        if not getattr(self, "_auto_selecting", False) and self.tpl_list.hasFocus():
            self._auto_why = ""                       # 사람이 직접 고르면 자동 까닭은 지운다
        r = self.tpl_list.currentRow()
        rows = getattr(self, "_tpl_rows", [])
        if 0 <= r < len(rows) and self.tpl_list.selectedItems():
            self.lib.set_config(contract_tpl_selected=rows[r]["path"])
        self._update_using()
        if hasattr(self, "batch_auto"):                # 엑셀 목록의 '서식' 미리보기도 새 기본 서식으로
            self._show_batch()

    def _set_tpl_open(self, open_: bool, save: bool = True):
        """서식 목록 펼치기·접기 (마지막 상태를 기억한다)."""
        self.tpl_body.setVisible(open_)
        self.tpl_hint.setVisible(open_)
        self.tpl_current.setVisible(not open_)
        self.tpl_toggle.setText("목록 접기 ▴" if open_ else "목록 펼치기 ▾")
        if save:
            self.lib.set_config(tpl_open=open_)
        self._update_using()

    def _update_using(self):
        """아래 줄에 지금 고른 서식을 보여 준다 (자동으로 골랐으면 그 까닭도)."""
        sel = self._selected_template()
        name = sel["name"] if sel else "(서식 없음)"
        why = getattr(self, "_auto_why", "")
        if hasattr(self, "tpl_current"):
            self.tpl_current.setText(f"고른 서식: <b style='color:#191F28'>{name}</b>")
        for lab, head in ((getattr(self, "tpl_using", None), "서식"), (getattr(self, "batch_using", None), "기본 서식")):
            if lab is not None:
                opened = self.tpl_body.isVisible() if hasattr(self, "tpl_body") else True
                tail = (f"자동 · {why}" if why and head == "서식" else
                        "위 서식 목록에서 눌러 바꿔요" if opened else "위 [목록 펼치기]를 눌러 바꿔요")
                lab.setText(f"{head}: <b>{name}</b> <span style='color:#8B95A1'>— {tail}</span>")
                lab.setToolTip(sel["path"] if sel else "")

    def _auto_template(self):
        """한 건 만들기: 특허 종류(등록·출원)·보유기관(권리자)·제품 수에 맞는 서식을 목록에서 고른다."""
        from .contract_batch import choose_template, patent_kind
        if not hasattr(self, "single_auto") or not self.single_auto.isChecked():
            self._auto_why = ""
            self._update_using()
            return
        data = self._input()
        if not data.patents:
            return
        rows = getattr(self, "_tpl_rows", [])
        templates = {t["name"]: t["path"] for t in rows}
        sel = self._selected_template()
        name, why = choose_template(templates, patent_kind(data), [p.holder for p in data.patents],
                                    len(data.products), sel["name"] if sel else "")
        r = next((i for i, t in enumerate(rows) if t["name"] == name), None)
        if why and r is not None:
            self._auto_why = why
            if self.tpl_list.currentRow() != r:
                self._auto_selecting = True
                try:
                    self.tpl_list.selectRow(r)    # _template_selected 가 기억·표시
                finally:
                    self._auto_selecting = False
            self._update_using()

    def _template_edited(self, item):
        """목록에서 이름(0번 칸)·파일 이름(1번 칸)을 고쳤을 때."""
        r = item.row()
        if not (0 <= r < len(getattr(self, "_tpl_rows", []))):
            return
        entry = self._tpl_rows[r]
        try:
            if item.column() == 0:
                rename_template(self.lib, entry, item.text())
            else:
                rename_template_file(self.lib, entry, item.text())
        except ValueError as e:
            QMessageBox.warning(self, "바꾸지 못했어요", str(e))
        col = item.column()

        def redraw():                                  # 고치던 칸의 처리가 끝난 뒤 다시 그린다
            self._refresh_templates()
            self.tpl_list.setCurrentCell(r, col)
        QTimer.singleShot(0, redraw)

    def _add_template(self):
        files, _ = QFileDialog.getOpenFileNames(self, "계약서 서식 고르기", str(Path.home()), "한글 문서 (*.hwpx)")
        if not files:
            return
        items = self._user_templates()
        taken = {t["name"] for t in self._templates()}
        added = []
        for f in files:
            if any(t["path"] == f for t in items):
                continue
            base = name = template_name(f)
            n = 2
            while name in taken:                       # 겹치면 '이름 (2)'
                name, n = f"{base} ({n})", n + 1
            taken.add(name)
            items.append({"name": name, "path": f})
            added.append((f, name))
        self._save_templates(items)
        for f, name in added:
            self._check_template(f, name)
        if added:                                      # 추가한 서식 이름을 바로 고칠 수 있게
            r = next((i for i, t in enumerate(self._tpl_rows) if t["path"] == added[-1][0]), None)
            if r is not None:
                self.tpl_list.setCurrentCell(r, 0)
                self.tpl_list.editItem(self.tpl_list.item(r, 0))

    def _check_template(self, path: str, name: str):
        """새 서식을 예시 값으로 채워 보고, 어떤 방식으로 채워지는지·못 채우는 자리를 알려 준다."""
        from .contract import PatentRow, template_report
        sample = ContractInput(company="예시", ceo="예시", bizno="123-45-67891", address="예시",
                               patents=[PatentRow("10-2020-0123456", "", "예시")], start=_dt.date.today(), years=1,
                               products=[Product("예시", 1, "개", 1, 1, 3, 100)])
        try:
            mode, missing = template_report(path, sample)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "서식을 읽지 못했어요", f"{Path(path).name}: {e}")
            return
        if mode == "자리표시":
            msg = f"'{name}'은(는) {{{{자리표시}}}}로 채워요."
            if missing:
                msg += "\n\n확인할 점:\n· " + "\n· ".join(missing)
            QMessageBox.information(self, "서식을 추가했어요", msg)
            return
        if missing:
            QMessageBox.information(
                self, "서식을 추가했어요 — 채우지 못하는 자리가 있어요",
                f"'{name}'은(는) 기본 서식의 문구로 자리를 찾는데, 아래 자리를 찾지 못했어요:\n· " + "\n· ".join(missing)
                + "\n\n한글에서 서식을 열어 그 자리에 {{상호}}·{{발명의 명칭}} 같은 자리표시를 적어 두면 "
                  "문구와 상관없이 채워져요. [자리표시 안내]에서 쓸 수 있는 이름을 볼 수 있어요.")

    def _placeholder_help(self):
        from .placeholders import help_text
        dlg = QDialog(self)
        dlg.setWindowTitle("자리표시 안내")
        dlg.resize(620, 640)
        lay = QVBoxLayout(dlg)
        box = QPlainTextEdit(help_text())
        box.setReadOnly(True)
        lay.addWidget(box, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        copy_btn = QPushButton("전체 복사")
        copy_btn.clicked.connect(lambda: (QApplication.clipboard().setText(help_text()), copy_btn.setText("복사했어요")))
        close = QPushButton("닫기")
        close.clicked.connect(dlg.accept)
        row.addWidget(copy_btn)
        row.addWidget(close)
        lay.addLayout(row)
        dlg.exec()

    def _selected_user_index(self) -> int | None:
        """목록에서 고른 서식이 사용자가 등록한 서식이면 그 번호. 기본 서식이면 알리고 None."""
        r = self.tpl_list.currentRow()
        allt = self._templates()
        if not (0 <= r < len(allt)):
            return None
        if allt[r].get("builtin"):
            QMessageBox.information(self, "기본 서식", "기본 서식은 목록에서 뺄 수 없어요. 이름은 F2 나 [이름 바꾸기]로 바꿀 수 있어요.")
            return None
        users = self._user_templates()
        return next((i for i, t in enumerate(users) if t["path"] == allt[r]["path"] and t["name"] == allt[r]["name"]), None)

    def _rename_template(self):
        """고른 서식의 이름 칸을 그 자리에서 고치게 연다 (기본 서식도)."""
        r = self.tpl_list.currentRow()
        if not (0 <= r < len(getattr(self, "_tpl_rows", []))):
            QMessageBox.information(self, "서식을 골라 주세요", "이름을 바꿀 서식을 목록에서 먼저 눌러 주세요.")
            return
        self.tpl_list.setCurrentCell(r, 0)
        self.tpl_list.editItem(self.tpl_list.item(r, 0))

    def _remove_template(self):
        r = self._selected_user_index()
        items = self._user_templates()
        if r is not None:
            items.pop(r)
            self._save_templates(items)

    def _open_template_file(self, row: int) -> str:
        """서식 목록 줄을 두 번 누르면 그 서식 파일을 한글로 연다 → 연 파일 경로 (못 열면 빈 글).
        기본 서식은 프로그램 안 파일이 바뀌지 않게 임시 폴더에 복사본을 만들어 연다."""
        import shutil
        import tempfile
        rows = getattr(self, "_tpl_rows", [])
        if not 0 <= row < len(rows):
            return ""
        t = rows[row]
        src = Path(t["path"])
        if not src.exists():
            QMessageBox.warning(self, "서식 열기", f"서식 파일이 없어요:\n{src}")
            return ""
        path = src
        if t.get("builtin"):
            try:
                d = Path(tempfile.gettempdir()) / "계약서 서식 보기"
                d.mkdir(exist_ok=True)
                path = d / src.name
                try:
                    shutil.copyfile(src, path)
                except PermissionError:
                    if not path.exists():              # 이미 한글에서 열어 둔 복사본이면 그것을 그대로 연다
                        raise
            except OSError as e:
                QMessageBox.warning(self, "서식 열기", f"서식을 열지 못했어요: {e}")
                return ""
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        return str(path)

    def _template_menu_at(self, pos):
        r = self.tpl_list.rowAt(pos.y())
        if r >= 0:
            self.tpl_list.setCurrentCell(r, 0)
        self._template_menu(r).exec(self.tpl_list.viewport().mapToGlobal(pos))

    def _template_menu(self, row: int) -> QMenu:
        """서식 목록 오른쪽 클릭 메뉴. 빈 곳(row < 0)이면 [서식 추가…]만."""
        menu = QMenu(self)
        menu.setAttribute(Qt.WA_DeleteOnClose)
        rows = getattr(self, "_tpl_rows", [])
        if 0 <= row < len(rows):
            mine, exists = not rows[row].get("builtin"), Path(rows[row]["path"]).exists()

            def add(text, fn, on=True):
                menu.addAction(text, fn).setEnabled(on)
            add("열기", lambda: self._open_template_file(row), exists)
            add("이름 바꾸기", self._rename_template)
            if mine:                                   # 기본 서식은 프로그램 안 파일이라 파일 쪽 기능은 없다
                add("파일 이름 바꾸기", lambda: self.tpl_list.editItem(self.tpl_list.item(row, 1)), exists)
            add("서식 목록에 복사", lambda: self._duplicate_template(row), exists)
            add("다른 이름으로 저장…", lambda: self._export_template(row), exists)
            if mine:
                add("파일이 있는 폴더 열기", lambda: QDesktopServices.openUrl(
                    QUrl.fromLocalFile(str(Path(rows[row]["path"]).parent))), Path(rows[row]["path"]).parent.exists())
                menu.addSeparator()
                add("목록에서 빼기", self._remove_template)
            menu.addSeparator()
        menu.addAction("서식 추가…", self._add_template)
        return menu

    def _duplicate_template(self, row: int) -> str:
        """서식 파일을 복사해 새 서식으로 목록에 넣고 이름을 바로 고치게 연다 → 새 파일 경로 (못 하면 빈 글).
        등록한 서식은 같은 폴더에, 기본 서식은 설정 폴더의 '서식' 폴더에 (업데이트해도 남게) 복사한다."""
        t = self._tpl_rows[row]
        src = Path(t["path"])
        folder = Path(self.lib.home) / "서식" if t.get("builtin") else src.parent
        taken = {x["name"] for x in self._templates()}
        n = 1
        while True:                                    # 이름도 파일도 겹치지 않게
            tail = " 복사본" if n == 1 else f" 복사본 ({n})"
            name, dst = t["name"] + tail, folder / f"{src.stem}{tail}.hwpx"
            if name not in taken and not dst.exists():
                break
            n += 1
        try:
            folder.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(src.read_bytes())
        except OSError as e:
            QMessageBox.warning(self, "복사하지 못했어요", f"{dst} 에 복사하지 못했어요.\n\n({e.strerror or e})")
            return ""
        self._save_templates(self._user_templates() + [{"name": name, "path": str(dst)}])
        r = next((i for i, x in enumerate(self._tpl_rows) if x["path"] == str(dst)), None)
        if r is not None:
            self.tpl_list.setCurrentCell(r, 0)
            self.tpl_list.editItem(self.tpl_list.item(r, 0))
        return str(dst)

    def _export_template(self, row: int):
        t = self._tpl_rows[row]
        path, _ = QFileDialog.getSaveFileName(self, "서식 저장", str(Path.home() / Path(t["path"]).name), "한글 문서 (*.hwpx)")
        if not path or Path(path) == Path(t["path"]):
            return
        try:
            data = Path(t["path"]).read_bytes()
        except OSError as e:
            QMessageBox.warning(self, "서식을 읽지 못했어요", str(e.strerror or e))
            return
        _write_file(self, path, data, "한글")

    def _template_path(self, name: str) -> str:
        return template_aliases(self.lib).get(name, "")

    # ---------------------------------------------------------------- 엑셀로 여러 건
    def _build_batch(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 10, 0, 0)
        lay.setSpacing(10)
        # 엑셀 고르기 + 계약 목록을 한 카드에 — 목록이 세로 공간을 더 받게
        c2, l2 = self._card("1", "엑셀 계약 목록", "한 줄에 제품 하나, 같은 계약번호 줄은 한 계약 · "
                                                   "'서식' 칸이 비면 아래 '기본 서식'으로 만들어요")
        row = QHBoxLayout()
        get = QPushButton("엑셀 양식 내려받기…")
        get.setObjectName("small")
        get.clicked.connect(self._save_xlsx_template)
        pick = QPushButton("작성한 엑셀 고르기…")
        pick.setObjectName("soft")
        pick.clicked.connect(self._load_xlsx)
        self.batch_reload = QPushButton("다시 읽기")
        self.batch_reload.setObjectName("small")
        self.batch_reload.setToolTip("엑셀을 고쳐 저장한 뒤 누르면 같은 파일을 다시 읽어요")
        self.batch_reload.setEnabled(False)
        self.batch_reload.clicked.connect(lambda: self._load_xlsx(self._batch_path))
        self.batch_file = self._label("", "faint")
        row.addWidget(get)
        row.addWidget(pick)
        row.addWidget(self.batch_file, 1)
        self.batch_letters = QCheckBox("공동특허면 동의요청 공문도")
        self.batch_letters.setToolTip("권리자가 국가 말고 더 있는 특허는 공유자에게 보낼 동의요청 공문도 계약서와 같은 폴더에 만들어요.\n"
                                      "'권리자' 칸이 비면 KIPRIS 조회로 채운 권리자를 봐요. 담당자 연락처는 한 건 만들기의 공문 창에서 적은 것을 써요")
        self.batch_letters.setChecked(self.lib.config().get("batch_letters", True))
        self.batch_letters.toggled.connect(lambda v: self.lib.set_config(batch_letters=v))
        row.addWidget(self.batch_letters)
        row.addWidget(self.batch_reload)
        l2.addLayout(row)
        self.batch_summary = self._label("", "field")
        l2.itemAt(0).layout().addWidget(self.batch_summary)
        self.batch_table = QTableWidget(0, 8)
        self.batch_table.setHorizontalHeaderLabels(["상태", "계약번호", "상호", "서식", "특허", "제품", "총예정실시료", "확인할 점"])
        self.batch_table.verticalHeader().setVisible(False)
        self.batch_table.verticalHeader().setDefaultSectionSize(TABLE_ROW)
        self.batch_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.batch_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.batch_table.setWordWrap(False)              # 긴 글은 … 로 줄이고 툴팁에 전체
        self.batch_table.setToolTip("줄을 두 번 누르면 그 계약을 '한 건 만들기'로 불러와 고쳐서 만들 수 있어요. 오른쪽 클릭하면 메뉴가 나와요")
        self.batch_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.batch_table.customContextMenuRequested.connect(self._batch_menu_at)
        self.batch_table.doubleClicked.connect(lambda ix: self._batch_to_single(ix.row()))
        bh = self.batch_table.horizontalHeader()
        for i in (0, 1, 4, 5, 6):
            bh.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        for i, wd in ((2, 170), (3, 240)):
            self.batch_table.setColumnWidth(i, wd)
        bh.setSectionResizeMode(7, QHeaderView.Stretch)
        self.batch_empty = self._label("엑셀을 고르면 여기에 계약 목록이 나와요. 처음이면 [엑셀 양식 내려받기…]로 양식을 받아 적으세요.",
                                       "faint", wrap=True)
        self.batch_empty.setAlignment(Qt.AlignCenter)
        l2.addWidget(self.batch_empty, 1)
        l2.addWidget(self.batch_table, 1)
        lay.addWidget(c2, 1)

        # 아래 고정 줄: 기본 서식·옵션·진행·모두 만들기 (한 건 만들기 탭과 같은 자리)
        bar = QFrame()
        bar.setObjectName("actionBar")
        b = QVBoxLayout(bar)
        b.setContentsMargins(16, 10, 10, 10)
        b.setSpacing(6)
        top = QHBoxLayout()
        self.batch_using = self._label("", "sub")
        top.addWidget(self.batch_using, 1)
        self.batch_auto = QCheckBox("특허 종류에 맞춰 서식 자동 선택")
        self.batch_auto.setToolTip("엑셀 '서식' 칸이 빈 계약은 특허가 모두 출원 중이면 '출원 중 직무발명' 서식으로, "
                                   "등록 특허면 등록 특허 서식으로 만들어요.\n고른 기본 서식이 맞는 종류면 그대로 써요. "
                                   "'서식' 칸에 적은 서식은 바꾸지 않아요.")
        self.batch_auto.setChecked(self.lib.config().get("batch_auto_kind", True))
        self.batch_auto.toggled.connect(lambda v: (self.lib.set_config(batch_auto_kind=v), self._show_batch()))
        top.addWidget(self.batch_auto)
        self.batch_split = QCheckBox("특허마다 계약서 따로")
        self.batch_split.setToolTip("한 계약번호에 특허가 여럿이면 특허마다 계약서를 하나씩 만들어요 (계약번호 뒤에 -1, -2 …).\n"
                                    "끄면 한 계약서에 특허를 모두 넣어요")
        self.batch_split.setChecked(self.lib.config().get("batch_split_patents", True))
        self.batch_split.toggled.connect(self._batch_split_toggled)
        top.addWidget(self.batch_split)
        self.batch_lookup = QCheckBox("빈 칸은 조회해서 채우기")
        self.batch_lookup.setChecked(True)
        top.addWidget(self.batch_lookup)
        self.batch_pdf = self._pdf_box(self.lib.config())
        top.addWidget(self.batch_pdf)
        self.batch_open = QPushButton("결과 폴더 열기")
        self.batch_open.hide()
        self.batch_open.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self._batch_out)))
        top.addWidget(self.batch_open)
        self.batch_reset = QPushButton("전체 초기화")
        self.batch_reset.setToolTip("읽어 들인 엑셀·계약 목록·만든 결과를 비워요 (기본 서식·옵션·설정은 그대로)")
        self.batch_reset.clicked.connect(lambda: self._reset_batch(ask=True))
        top.addWidget(self.batch_reset)
        self.batch_go = QPushButton("모두 만들기")
        self.batch_go.setObjectName("primary")
        self.batch_go.setEnabled(False)
        self.batch_go.clicked.connect(self._run_batch)
        top.addWidget(self.batch_go)
        b.addLayout(top)
        prog = QHBoxLayout()
        self.batch_bar = QProgressBar()
        self.batch_bar.setTextVisible(False)
        self.batch_bar.setFixedHeight(8)
        self.batch_now = self._label("", "faint")
        prog.addWidget(self.batch_bar, 1)
        prog.addWidget(self.batch_now)
        self.batch_stop = QPushButton("중지")
        self.batch_stop.setObjectName("small")
        self.batch_stop.setToolTip("만들던 계약까지만 끝내고 멈춰요. 이미 만든 계약서는 그대로 있어요")
        self.batch_stop.clicked.connect(self._stop_batch)
        self.batch_stop.hide()
        prog.addWidget(self.batch_stop)
        b.addLayout(prog)
        self.batch_bar.hide()
        self.batch_now.hide()
        lay.addWidget(bar)
        self.batch_items = []
        self._batch_read = []
        self._batch_path = ""
        self._batch_base = []
        self._batch_ran = False
        self._batch_out = ""
        self._batch_progress = None
        self._batch_stop = False
        self.batch_timer = QTimer(self)
        self.batch_timer.setInterval(150)
        self.batch_timer.timeout.connect(self._batch_tick)
        self._show_batch()
        return w

    def _save_xlsx_template(self):
        path, _ = QFileDialog.getSaveFileName(self, "엑셀 양식 저장", str(Path.home() / "계약서_일괄작성.xlsx"),
                                              "엑셀 (*.xlsx)")
        if path:
            if not _write_file(self, path, template_xlsx([t["name"] for t in self._templates()]), "엑셀"):
                return
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _load_xlsx(self, path: str = ""):
        if not path:
            start = str(Path(self._batch_path).parent) if self._batch_path else str(Path.home())
            path, _ = QFileDialog.getOpenFileName(self, "작성한 엑셀 고르기", start, "엑셀 (*.xlsx)")
        if not path:
            return
        try:
            self.batch_items = read_contracts(path)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "엑셀을 읽지 못했어요", str(e))
            return
        self._batch_path = path
        from .contract_batch import fill_from_partners
        fill_from_partners(self.batch_items, self.lib)   # 개인사업자 등 빈 상호·대표자·주소를 거래처 기록으로 (미리보기에도)
        self._batch_read = self.batch_items
        self._split_batch()
        self.batch_reload.setEnabled(True)
        self.batch_file.setText(f"{Path(path).name} — 계약번호 {len(self._batch_read)}개")
        self.batch_file.setToolTip(path)
        self.batch_open.hide()
        self._show_batch()
        self.batch_go.setEnabled(bool(self.batch_items))

    def _split_batch(self):
        """읽은 계약을 (켜져 있으면) 특허마다 하나씩 나눠 목록으로 삼는다. 만들기 전 상태로 돌아간다."""
        self.batch_items = [copy.deepcopy(it) for it in self._batch_read]
        if self.batch_split.isChecked():
            self.batch_items = split_items(self.batch_items)
        self._batch_base = [(list(it.notes), copy.deepcopy(it.data), it.start_date) for it in self.batch_items]
        self._batch_ran = False

    def _batch_split_toggled(self, on: bool):
        self.lib.set_config(batch_split_patents=on)
        self._split_batch()
        self.batch_open.hide()
        self._show_batch()

    def _batch_notes(self, it) -> list[str]:
        names = set(template_aliases(self.lib))
        notes = list(it.notes)
        if it.template and it.template not in names and not any(it.template in n for n in notes):
            notes.append(f"등록하지 않은 서식 '{it.template}'")
        if not it.output:
            it.fields = template_fields(template_aliases(self.lib).get(self._batch_template(it)[0], ""))
            notes += [p for p in it.data.problems(it.fields) if p not in notes and
                      ("출원번호와 발명의 명칭" not in p or not self.batch_lookup.isChecked())]
            notes += [n for n in it.data.check_notes() if n not in notes and
                      (n != NO_ADDRESS or not self.batch_lookup.isChecked())]      # 주소도 조회로 채울 수 있다
        return notes

    def _show_batch(self):
        from PySide6.QtGui import QBrush, QColor
        from .ui import GREEN, WARN
        t = self.batch_table
        t.setRowCount(0)
        ready = check = made = failed = 0
        for it in self.batch_items:
            r = t.rowCount()
            t.insertRow(r)
            notes = self._batch_notes(it)
            if it.ok:
                state, color = "✔ 만듦", GREEN
                made += 1
            elif self._batch_ran:
                state, color = "✖ 못 만듦", WARN
                failed += 1
            elif notes:
                state, color = "! 확인 필요", WARN
                check += 1
            else:
                state, color = "준비됨", GREEN
                ready += 1
            tpl_text, tpl_tip = self._batch_template_text(it)
            vals = [state, it.key, it.data.company, tpl_text, str(len(it.data.patents)),
                    str(len(it.data.products)),
                    f"{it.royalty_for_display:,}원" if it.royalty_for_display != "" else "비율 확인",
                    " / ".join(x for x in ([f"파일: {it.output}"] if it.output else []) + notes if x)]
            for c, v in enumerate(vals):
                cell = QTableWidgetItem(v)
                if c == 0:
                    cell.setForeground(QBrush(QColor(color)))
                if c == 2:
                    cell.setToolTip(v)
                if c == 3:
                    cell.setToolTip(tpl_tip or v)
                if c == 7 and notes:
                    cell.setToolTip("\n".join(([f"파일: {it.output}"] if it.output else []) + notes))
                    cell.setForeground(QBrush(QColor(WARN)))
                if c == 1 and it.rows:
                    cell.setToolTip(f"엑셀 {', '.join(map(str, it.rows))}번째 줄")
                t.setItem(r, c, cell)
        has = bool(self.batch_items)
        t.setVisible(has)
        self.batch_empty.setVisible(not has)
        parts = [f"계약 {len(self.batch_items)}건"] if has else []
        for n, label_ in ((made, "만듦"), (failed, "못 만듦"), (ready, "준비됨"), (check, "확인 필요")):
            if n:
                parts.append(f"{label_} {n}")
        self.batch_summary.setText(" · ".join(parts))

    def _batch_template(self, it) -> tuple[str, str]:
        """이 계약에 쓸 서식 이름과 (자동으로 골랐으면) 그 까닭."""
        sel = self._selected_template()
        return pick_template(it, template_aliases(self.lib), sel["name"] if sel else "", self.batch_auto.isChecked())

    def _batch_template_text(self, it) -> tuple[str, str]:
        """목록의 '서식' 칸 글과 툴팁. 만든 뒤면 실제로 쓴 서식, 전이면 쓸 서식을 미리 보여 준다."""
        if it.used_template and (it.ok or self._batch_ran):
            return ("자동 · " if it.auto_reason else "") + it.used_template, it.auto_reason
        if it.template:
            return it.template, "엑셀 '서식' 칸에 적은 서식"
        name, why = self._batch_template(it)
        tip = why or "고른 기본 서식"
        if self.batch_auto.isChecked() and self.batch_lookup.isChecked() and any(
                not p.register_number for p in it.data.patents):
            tip += "\n등록번호가 빈 특허는 조회로 등록번호를 찾으면 등록 특허 서식으로 바뀔 수 있어요."
        return ("자동 · " if why else "") + name, tip

    def _batch_tick(self):
        p = self._batch_progress
        if p:
            k, n, key = p
            self.batch_bar.setRange(0, n)
            self.batch_bar.setValue(k)
            self.batch_now.setText(f"{k + 1}/{n} · {key} " + ("까지만 만들고 멈춰요…" if self._batch_stop else "만드는 중…"))

    def _stop_batch(self):
        self._batch_stop = True
        self.batch_stop.setEnabled(False)

    def _batch_menu_at(self, pos):
        r = self.batch_table.rowAt(pos.y())
        if r >= 0:
            self.batch_table.selectRow(r)
            self._batch_menu(r).exec(self.batch_table.viewport().mapToGlobal(pos))

    def _batch_menu(self, row: int) -> QMenu:
        """엑셀 계약 목록 오른쪽 클릭 메뉴."""
        menu = QMenu(self)
        menu.setAttribute(Qt.WA_DeleteOnClose)
        it, idle = self.batch_items[row], not self.batch_timer.isActive()
        file = Path(self._batch_out) / it.output.split(", ")[0] if it.ok and it.output and self._batch_out else None
        notes = self._batch_notes(it)
        menu.addAction("만든 계약서 열기", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(file)))
                       ).setEnabled(bool(idle and file and file.exists()))
        menu.addAction("한 건 만들기로 불러오기", lambda: self._batch_to_single(row)).setEnabled(idle)
        menu.addAction("확인할 점 복사", lambda: QApplication.clipboard().setText(
            "\n".join([f"{it.key} {it.data.company}".strip(), *(f"· {n}" for n in notes)]))).setEnabled(bool(notes))
        return menu

    def _run_batch(self):
        out = QFileDialog.getExistingDirectory(self, "계약서를 저장할 폴더", self.lib.config().get("save_dir") or str(Path.home()))
        if not out:
            return
        tpls = template_aliases(self.lib)
        sel = self._selected_template()
        default = sel["name"] if sel else ""
        kipris = get_secret(self.lib, "kipris") if self.batch_lookup.isChecked() else ""
        datak = get_secret(self.lib, "datagokr") if self.batch_lookup.isChecked() else ""
        items, unify = self.batch_items, self.unify.isChecked()
        for it, base in zip(items, self._batch_base):   # 다시 만들 때 앞 결과는 지우고 엑셀을 읽었을 때로
            it.output, it.ok = "", False                # (조회로 채운 값도 되돌려 다시 조회하고, 알림도 다시 나오게)
            it.notes, it.data, it.start_date = list(base[0]), copy.deepcopy(base[1]), base[2]
        self.batch_bar.setRange(0, 0)              # 진행 중 표시 (작업은 뒤에서)
        self.batch_bar.show()
        self.batch_now.setText("준비 중…")
        self.batch_now.show()
        self._batch_stop = False
        self.batch_stop.setEnabled(True)
        self.batch_stop.show()
        self.batch_go.setEnabled(False)
        self.batch_reload.setEnabled(False)
        self.batch_split.setEnabled(False)               # 만드는 중에 목록이 바뀌지 않게
        self.batch_reset.setEnabled(False)               # 만드는 중에는 비우지 않게
        self.batch_open.hide()
        self._batch_out = out
        self._batch_progress = None
        self.batch_timer.start()
        pdf = self.batch_pdf.isChecked()

        def progress(k, n, key):                   # 작업 스레드에서 부른다 — 값만 남기고 화면은 타이머가 그린다
            self._batch_progress = (k, n, key)
        auto = self.batch_auto.isChecked()
        letters = (self.lib.config().get("letter_contact") or {}) if self.batch_letters.isChecked() else None
        w = self._Worker(lambda: run_batch(items, tpls, default, out, kipris or "", datak or "", unify,
                                           progress=progress, pdf=pdf, auto_kind=auto, partners_lib=self.lib,
                                           stop=lambda: self._batch_stop, letters=letters))
        self.workers.append(w)

        def finish_ui():
            self.batch_timer.stop()
            self.batch_reset.setEnabled(True)
            self.batch_split.setEnabled(True)
            self.batch_bar.hide()
            self.batch_now.hide()
            self.batch_stop.hide()
            self.batch_go.setEnabled(True)
            self.batch_reload.setEnabled(bool(self._batch_path))

        def done(report):
            self._batch_ran = True
            for it in items:                             # 만든 계약은 목록에
                if it.ok:
                    self._record_contract(it.data, str(Path(out) / it.output.split(", ")[0]),
                                          it.used_template or it.template or default, it.key, fields=it.fields)
            finish_ui()
            self.batch_open.show()
            self._show_batch()
            made = sum(1 for i in items if i.ok)
            extra = f" (PDF {sum(1 for i in items if '.pdf' in i.output)}건)" if pdf else ""
            left = sum(1 for i in items if STOPPED in i.notes)
            QMessageBox.information(self, f"중지했어요 — {left}건 남음" if left else "다 만들었어요",
                                    f"{len(items)}건 중 {made}건을 만들었어요{extra}.\n결과와 확인할 점은 '{report.name}'에 적어 뒀어요.")
            QDesktopServices.openUrl(QUrl.fromLocalFile(out))

        def fail(msg):
            finish_ui()
            QMessageBox.warning(self, "만들지 못했어요", msg)
        w.done.connect(done)
        w.failed.connect(fail)
        w.start()

    # ---------------------------------------------------------------- 부품
    def _table(self, cols, widths, fit: bool = False):
        """fit: 첫 칸이 남는 폭을 받고 나머지는 글 폭에 맞춘다 — 좁은 카드에서도 가로 스크롤 없이."""
        t = QTableWidget(0, len(cols))
        t.setHorizontalHeaderLabels(cols)
        t.verticalHeader().setVisible(False)
        t.verticalHeader().setDefaultSectionSize(TABLE_ROW)
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.setMinimumHeight(96)                  # 머리 + 2줄은 늘 보이게 (창이 크면 늘어난다)
        # 표가 원하는 높이는 무시하고 남는 세로 공간만 받는다 — 창을 키우면 표가 늘고, 작으면 스크롤
        t.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        h = t.horizontalHeader()
        if fit:
            h.setMinimumSectionSize(44)
            for i in range(len(cols)):
                h.setSectionResizeMode(i, QHeaderView.Stretch if i == 0 else QHeaderView.ResizeToContents)
            return t
        for i, w in enumerate(widths):
            t.setColumnWidth(i, w)
        h.setSectionResizeMode(len(cols) - 1, QHeaderView.Stretch)
        return t

    @staticmethod
    def _grid_text(text: str) -> list[list[str]]:
        """엑셀·한글 표에서 복사한 글 → 줄·칸 (칸 안의 줄바꿈은 빈칸으로).
        가운데 빈 줄은 그대로 둔다 — 빼면 뒤의 값이 한 줄씩 밀려 엉뚱한 특허·제품에 들어간다. 끝의 빈 줄만 뺀다."""
        import csv
        import io
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        rows = csv.reader(io.StringIO(text), dialect="excel-tab") if text.count('"') % 2 == 0 else \
            [ln.split("\t") for ln in text.split("\n")]                # 짝이 안 맞는 따옴표는 그냥 글자
        out = [[re.sub(r"\s+", " ", c).strip() for c in r] for r in rows]
        while out and not any(out[-1]):
            out.pop()
        return [r or [""] for r in out]

    def _table_keys(self, table, blank: list[str]):
        """표에서 Ctrl+C(고른 줄 복사)·Ctrl+V(엑셀 등에서 복사한 여러 칸 붙여넣기). 칸을 고치는 중에는 그 칸의 글만 다룬다."""
        for seq, fn in ((QKeySequence.Copy, lambda: self._copy_rows(table)),
                        (QKeySequence.Paste, lambda: self._paste_rows(table, blank))):
            sc = QShortcut(QKeySequence(seq), table)
            sc.setContext(Qt.WidgetShortcut)
            sc.activated.connect(fn)

    def _copy_rows(self, table):
        rows = sorted({i.row() for i in table.selectedIndexes()})
        if rows:
            QApplication.clipboard().setText("\n".join("\t".join(self._cell(table, r, c) for c in range(table.columnCount()))
                                                       for r in rows))

    def _paste_rows(self, table, blank: list[str]) -> int:
        """클립보드의 표를 지금 칸부터 채운다. 줄이 모자라면 더한다. 머리글 줄이 있으면 머리글 이름에 맞는 열에 넣고
        표에 없는 열(특허 검색의 '상태' 등)은 버린다 → 붙인 줄 수."""
        grid = self._grid_text(QApplication.clipboard().text())
        flat = lambda s: re.sub(r"[\s%]|\(.*?\)", "", s)              # noqa: E731
        last = ROYALTY_COL if table is self.products else table.columnCount()   # 예정 실시료는 계산하는 칸
        heads = {flat(table.horizontalHeaderItem(c).text()): c for c in range(table.columnCount())}
        cols = [heads.get(PASTE_ALIAS.get(flat(c), flat(c))) for c in grid[0]] if grid else []
        named = sum(c is not None for c in cols) >= min(2, len(cols) or 1)
        if named:
            grid = grid[1:]
        if not grid:
            return 0
        top, left = max(0, table.currentRow()), max(0, table.currentColumn())
        width = max(map(len, grid))
        if width > 1 and width > last - left:
            left = 0                                                   # 줄째로 복사한 것은 첫 칸부터
        for i, cells in enumerate(grid):
            r = top + i
            if r >= table.rowCount():
                self._add_row(table, blank)
            table.blockSignals(True)
            for i_col, v in enumerate(cells):
                c = (cols[i_col] if i_col < len(cols) else None) if named else left + i_col
                if c is not None and (c < last or named and c == PATENT_NO_COL):
                    if table.item(r, c) is None:
                        table.setItem(r, c, QTableWidgetItem())
                    table.item(r, c).setText(v)
            table.blockSignals(False)
            if table is self.patents:
                self._unmark_patent(r)
        self._recalc()
        return len(grid)

    @staticmethod
    def _head_buttons(card_lay, row):
        """표의 줄 추가·지우기 버튼을 카드 머리줄 오른쪽에 둔다 (세로 공간을 아끼려고)."""
        head = card_lay.itemAt(0).layout()
        for i in range(row.count()):
            w = row.itemAt(i).widget()
            if w is not None:
                w.setObjectName("small")
                head.addWidget(w)

    def _row_buttons(self, table, add):
        row = QHBoxLayout()
        a = QPushButton("＋ 줄 추가")
        a.clicked.connect(add)
        d = QPushButton("선택한 줄 지우기")
        d.clicked.connect(lambda: [table.removeRow(r) for r in sorted({i.row() for i in table.selectedIndexes()},
                                                                      reverse=True)] and self._recalc())
        row.addWidget(a)
        row.addWidget(d)
        row.addStretch(1)
        return row

    def _add_row(self, table, values):
        table.blockSignals(True)
        r = table.rowCount()
        table.insertRow(r)
        for c, v in enumerate(values):
            it = QTableWidgetItem(v)
            if table is self.products and c == ROYALTY_COL:
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
            table.setItem(r, c, it)
        table.blockSignals(False)
        self._recalc()

    def _cell(self, table, r, c) -> str:
        it = table.item(r, c)
        return it.text().strip() if it else ""

    def _mark_patent(self, r: int, status: str) -> None:
        """조회한 등록상태를 특허 줄에 붙여 둔다 (번호를 고치면 버린다). 살아 있지 않은 권리는 눈에 띄게."""
        from .lookup import digits
        it = self.patents.item(r, 0)
        if it is None or not status:
            return
        it.setData(Qt.UserRole, (digits(self._cell(self.patents, r, 0)), digits(self._cell(self.patents, r, 1)), status))
        dead = status in DEAD_STATUS
        for c in range(self.patents.columnCount()):
            cell = self.patents.item(r, c)
            if cell is not None:
                cell.setToolTip(f"KIPRIS 등록상태: {status}" + (f" — {DEAD_STATUS[status]}" if dead else ""))
                if dead:
                    cell.setForeground(QBrush(QColor("#C92A2A")))
                    cell.setBackground(QBrush(QColor("#FFF0F0")))
        if dead:                                        # 번호 앞에 경고 표시 (글자는 그대로 — 계약서에 들어가는 값)
            it.setIcon(self.style().standardIcon(QStyle.SP_MessageBoxWarning))

    def _unmark_patent(self, r: int) -> None:
        """번호를 고쳐 조회한 상태가 더는 맞지 않으면 빨간 표시를 지운다."""
        it = self.patents.item(r, 0)
        if it is None or not it.data(Qt.UserRole) or self._patent_status(r):
            return
        self.patents.blockSignals(True)
        it.setData(Qt.UserRole, None)
        it.setIcon(QIcon())
        for c in range(self.patents.columnCount()):
            cell = self.patents.item(r, c)
            if cell is not None:
                cell.setToolTip("")
                cell.setData(Qt.ForegroundRole, None)
                cell.setData(Qt.BackgroundRole, None)
        self.patents.blockSignals(False)

    def _patent_status(self, r: int) -> str:
        from .lookup import digits
        it = self.patents.item(r, 0)
        mark = it.data(Qt.UserRole) if it is not None else None
        if not mark or len(mark) != 3:
            return ""
        return mark[2] if (mark[0], mark[1]) == (digits(self._cell(self.patents, r, 0)),
                                                 digits(self._cell(self.patents, r, 1))) else ""

    # ---------------------------------------------------------------- 값
    def _patents_removed(self, _parent, first: int, last: int) -> None:
        """특허 줄을 지우면 제품의 '특허' 번호도 당긴다. 지운 특허를 가리키던 제품은 '?' — 모르는 새 다른 계약서에 들어가지 않게."""
        if not hasattr(self, "products"):
            return
        self.products.blockSignals(True)
        for r in range(self.products.rowCount()):
            v = self._cell(self.products, r, PATENT_NO_COL)
            if v.isdecimal() and int(v) > first:
                self.products.item(r, PATENT_NO_COL).setText("?" if int(v) <= last + 1 else str(int(v) - (last - first + 1)))
        self.products.blockSignals(False)
        self._recalc()

    def _patent_rows(self) -> list[int]:
        """계약 특허 표에서 빈 줄을 뺀 줄 번호."""
        return [r for r in range(self.patents.rowCount()) if any(self._cell(self.patents, r, c) for c in range(3))]

    def _products(self) -> list[Product]:
        out, rows = [], self._patent_rows()

        def patent_no(text):                             # 표의 몇 번째 줄 → 빈 줄을 뺀 몇 번째 특허 (없는 줄이면 -1)
            if not text:
                return 0
            return rows.index(int(text) - 1) + 1 if text.isdecimal() and int(text) - 1 in rows else -1
        for r in range(self.products.rowCount()):
            g = lambda c: self._cell(self.products, r, c)
            if not any(g(c) for c in (0, 1, 3, 4)):
                continue
            out.append(Product(g(0), _num(g(1), int), g(2) or "개", _num(g(3), int),
                               parse_percent(g(4)) or 0.0, parse_percent(g(5), default=3.0) or 0.0,
                               parse_percent(g(6)) or 0.0, patent_no(g(PATENT_NO_COL))))
        return out

    def _input(self) -> ContractInput:
        from .xlsx import date_value
        pats = [PatentRow(*(self._cell(self.patents, r, c) for c in range(4)),
                          application_date=date_value(self._cell(self.patents, r, 4)), status=self._patent_status(r))
                for r in self._patent_rows()]
        d = self.start.date()
        cd = self.cdate.date()
        return ContractInput(company=self.company.text().strip(), ceo=self.ceo.text().strip(),
                             ceo_title=self.ceo_title.currentText().strip() or "대표이사",
                             bizno=format_bizno(self.bizno.text()), address=self.address.text().strip(), patents=pats,
                             start=_dt.date(d.year(), d.month(), d.day()), years=self.years.value(),
                             products=self._products(),
                             contract_date=_dt.date(cd.year(), cd.month(), cd.day()) if self.use_date.isChecked() else None,
                             special=self.special.toPlainText().strip() if hasattr(self, "special") else "",
                             phone=self.phone.text().strip(), corp_no=self.corp_no.text().strip(),
                             apply_date=self.adate.date().toPython() if hasattr(self, "adate") and self.use_apply.isChecked() else None,
                             basis=self.basis.text().strip() if hasattr(self, "basis") else "",
                             min_royalty=_num(self.min_royalty.text(), int) if hasattr(self, "min_royalty") else 0,
                             consent=self.consent.currentText() if hasattr(self, "consent") and self.consent.currentIndex() else "")

    def _recalc(self):
        if not hasattr(self, "total"):
            return
        data = self._input()
        many = self.split.isChecked() and len(data.patents) > 1
        self.products.setColumnHidden(PATENT_NO_COL, not many)
        self.patents.verticalHeader().setVisible(many)       # 제품의 '특허' 칸에 적을 번호가 보이게
        joint = sum(1 for p in data.patents if co_owners(p)[1])
        self.letter_btn.setVisible(bool(joint))
        self.letter_btn.setText(f"공동특허 {joint}건 — 공유자 동의요청 공문 만들기…")
        if hasattr(self, "make_btn"):
            self.make_btn.setText(f"계약서 {len(data.patents)}건 만들기" if many else "이 계약서 만들기")
        self.products.blockSignals(True)
        k = 0
        for r in range(self.products.rowCount()):
            if not any(self._cell(self.products, r, c) for c in (0, 1, 3, 4)):
                continue
            p = data.products[k]
            k += 1
            it = self.products.item(r, ROYALTY_COL)
            if it is not None:
                it.setText("비율 확인" if p.invalid_rates() else f"{p.royalty:,}원")
        self.products.blockSignals(False)
        if any(p.invalid_rates() for p in data.products):
            self.total.setText("총예정실시료: 제품의 비율을 확인해 주세요")
        elif many and data.total_royalty:
            sums = [d.total_royalty for d in split_by_patent(data)]
            self.total.setText(f"계약서 {len(sums)}건 · 예정 실시료 모두 {sum(sums):,}원")
        else:
            self.total.setText(f"총예정실시료: {won(data.total_royalty)}" if data.total_royalty else
                               "총예정실시료: 제품의 수량·단가·점유율을 넣으면 계산돼요")
        if data.end:
            text = f"→ {data.end.year}. {data.end.month}. {data.end.day}.까지"
            over = data.term_notes()
            if over:                                   # 실시기간이 특허 존속기간을 넘는다
                text += "  <span style='color:#A85100'>⚠ 특허 존속기간을 넘어요</span>"
            self.period.setText(text)
            self.period.setToolTip("\n".join(over))

    # ---------------------------------------------------------------- 조회
    def _run(self, fn, done, btn, on_fail=None):
        btn.setEnabled(False)
        w = self._Worker(fn)
        self.workers.append(w)

        def finish(res):
            btn.setEnabled(True)
            done(res)

        def fail(msg):
            btn.setEnabled(True)
            if on_fail:
                on_fail(msg)
            else:
                QMessageBox.warning(self, "조회하지 못했어요", msg)
        w.done.connect(finish)
        w.failed.connect(fail)
        w.start()

    def _lookup_business(self):
        key = get_secret(self.lib, "datagokr")
        no = self.bizno.text()
        # 상호 칸 값은 사람이 직접 적었을 때만 힌트로 (앞서 조회해 채운 다른 회사 이름이면 새 번호가 조회되지 않았다)
        typed = self.company.text().strip()
        hint = typed if typed and typed != getattr(self, "_filled_company", "") else ""
        self.biz_status.setText("조회 중…")

        def done(biz):
            from . import partners
            self.bizno.setText(biz.bizno)
            rec = partners.get(self.lib, biz.bizno)
            notes = list(biz.notes)
            picked = None
            before = getattr(self, "_filled_company", "")
            if before or biz.source == "fsc":       # 앞 회사의 연락처·법인등록번호가 남지 않게 (직접 넣은 것은 그대로)
                if before and before != biz.name:
                    self.phone.clear()
                    self.corp_no.clear()
                corp = dict(biz.extra).get("법인등록번호", "") if biz.source == "fsc" else ""
                if corp:
                    self.corp_no.setText(corp)
                tel = dict(biz.extra).get("전화", "") if biz.source == "fsc" and not (rec or {}).get("phone") else ""
                if tel and not self.phone.text().strip():
                    self.phone.setText(tel)
            for ed, k in ((self.phone, "phone"), (self.corp_no, "corp_no")):
                if rec and rec.get(k) and not ed.text().strip():
                    ed.setText(rec[k])
            typed_ceo = self.ceo.text().strip()
            typed_ceo = typed_ceo if typed_ceo and typed_ceo != getattr(self, "_filled_ceo", "") else ""
            if biz.source == "fsc":         # 금융위 기업기본정보(법인) — 상호·주소는 그대로, 대표자는 현행인지 가린다
                for ed, v in ((self.company, biz.name), (self.address, biz.address)):
                    ed.setText(v)
                ceo, note = self._current_ceo(biz.bizno, biz.ceo, typed_ceo, rec)
                self.ceo.setText(ceo)
                self._filled_ceo = ceo
                if note:
                    notes.append(note)
                if rec and rec.get("start_date") and not self.start_date.text().strip():
                    self.start_date.setText(rec["start_date"])
                self._filled_company = biz.name
                self._partner_filled = ""
                self._remember_partner()    # 확인된 현행 대표자는 덮어쓰지 않는다 (partners.remember)
            elif rec:                       # 개인사업자: 사람이 확인한 거래처 기록이 국민연금 후보보다 먼저
                self._partner_values(rec)
                notes = [n for n in notes if "직접 입력" not in n and "국민연금" not in n] + \
                    [f"거래처 기록에서 채웠어요 ({rec.get('updated', '')} 기록)"]
            elif biz.source == "nps" or biz.candidates:   # 국민연금 사업장 — 하나면 채우고, 여럿이면 고른다 (기록은 확인 뒤에)
                from .lookup import Workplace
                if biz.source == "nps":      # 상호로 하나로 좁혀져 조회에서 상세까지 더한 값
                    pick = Workplace(name=biz.name, address=biz.address, ceo=biz.ceo)
                else:                       # 앞 6자리만으로 찾은 후보 — 하나라도 사람이 확인해 고른다
                    pick = self._choose_workplace(biz.candidates)
                picked = pick
                self.ceo.setText(typed_ceo)
                self.start_date.setText("")
                if pick is not None:
                    self.company.setText(pick.name)
                    self.address.setText(pick.address)
                    ceo, note = self._current_ceo(biz.bizno, pick.ceo, typed_ceo, None)
                    self.ceo.setText(ceo)                   # 응답에 대표자가 있을 때만 (직접 넣은 대표자가 먼저)
                    self._filled_ceo = ceo
                    if note:
                        notes.append(note)
                    notes = [n for n in notes if "곳 있어요" not in n] + (
                        [f"국민연금 사업장 자료({pick.data_month} 기준)에서 고른 상호·주소예요. 대표자·개업일자를 넣고 "
                         "[진위확인]으로 맞는지 확인하세요."] if biz.source != "nps" else [])
                    self._filled_company = pick.name
                else:
                    self.company.setText("")
                    self.address.setText("")
                self._partner_filled = ""
            else:
                for ed in (self.company, self.ceo, self.address, self.start_date):
                    ed.setText("")          # 못 찾은 값은 비워서 앞 회사 정보가 남지 않게
                notes.append("입력한 뒤 개업일자를 넣고 [국세청 진위확인]으로 맞는지 확인할 수 있어요.")
            if biz.ceo_verified and (biz.source or picked is not None or rec):   # 국세청으로 고른 현행 대표자
                self.ceo.setText(biz.ceo)
                self._filled_ceo = biz.ceo
                if biz.start_date:
                    self.start_date.setText(biz.start_date)
                if self.company.text().strip():
                    partners.remember(self.lib, biz.bizno, verified=True, company=self.company.text(), ceo=biz.ceo,
                                      ceo_title=self.ceo_title.currentText(), address=self.address.text(),
                                      start_date=self.start_date.text(), phone=self.phone.text(),
                                      corp_no=self.corp_no.text())
                notes = [n for n in notes if not n.startswith(("조회된 대표자는", "직접 넣은"))]
            msg = [f"국세청: {biz.status or '알 수 없음'}" + (f" ({biz.tax_type})" if biz.tax_type else "")] + notes
            extra = biz.extra if biz.source in ("fsc", "nps") and not (rec and biz.source != "fsc") else []
            self.biz_status.setText(" · ".join(msg) + (f"\n참고: {extra_text(extra)}" if extra else ""))
            if picked is not None and biz.source != "nps":       # 목록에서 고른 곳은 상세(업종·가입자 수 등)를 더 본다
                self._workplace_detail(picked, " · ".join(msg))
            if not biz.ceo_verified:
                self._auto_check_ceo(biz.bizno)  # 고른 후보의 대표자가 현행인지 (개업일자를 알면) 국세청으로 확인
            (self.pat_no if self.company.text() else self.company).setFocus()   # 다음에 입력할 칸으로

        def fail(msg):
            self.biz_status.setText("")
            QMessageBox.warning(self, "조회하지 못했어요", msg)
        from . import partners
        rec0 = partners.get(self.lib, no) or {}
        names = [x for x in (rec0.get("ceo_verified"), self.ceo.text().strip(), rec0.get("ceo")) if x]
        starts = [x for x in (self.start_date.text().strip(), rec0.get("start_date")) if x]
        self._run(lambda: lookup_business(no, key or "", hint, known_names=names, known_starts=starts),
                  done, self.biz_btn, fail)

    def _current_ceo(self, bizno: str, looked: str, typed: str, rec) -> tuple[str, str]:
        """쓸 대표자와 안내 한 줄. 국세청 확인된 현행 대표자 → 직접 넣은 대표자 → 조회된 대표자 순.
        조회된 대표자(기업정보·국민연금)는 대표자가 바뀐 뒤에도 예전 이름이 남아 있을 수 있다."""
        from . import partners
        verified = partners.current_ceo(self.lib, bizno)
        if verified:
            note = (f"조회된 대표자 '{looked}'는 예전 정보로 보여 국세청에서 확인된 현행 대표자 '{verified}'를 썼어요"
                    if looked and looked != verified else "")
            return verified, note
        if typed:
            note = (f"조회된 대표자는 '{looked}'인데 직접 넣은 '{typed}'를 그대로 뒀어요 — [진위확인]으로 현행 대표자를 확인하세요"
                    if looked and looked != typed else "")
            return typed, note
        return looked, ""

    def _auto_check_ceo(self, bizno: str):
        """조회로 채운 대표자를 (개업일자를 알면) 뒤에서 국세청 진위확인 — 다르면 사업자등록증의 현행 대표자를 넣으라고 알린다."""
        from . import partners
        from .lookup import validate_business
        ceo, start = self.ceo.text().strip(), self.start_date.text().strip()
        key = get_secret(self.lib, "datagokr")
        if not (ceo and start and key) or partners.current_ceo(self.lib, bizno) == ceo:
            return
        head = self.biz_status.text()

        def done(v):
            if v.valid:
                self.biz_status.setText(head + f"\n✔ 대표자 '{ceo}'는 국세청 자료와 맞아요 (현행 대표자)")
                partners.remember(self.lib, bizno, verified=True, company=self.company.text(), ceo=ceo,
                                  ceo_title=self.ceo_title.currentText(), address=self.address.text(), start_date=start)
            else:
                self.biz_status.setText(head + f"\n! 대표자 '{ceo}'가 국세청 자료와 달라요 — 대표자가 바뀌었을 수 있어요. "
                                               "사업자등록증의 현행 대표자를 넣고 [진위확인] 하세요.")
        self._run(lambda: validate_business(bizno, key, ceo, start), done, self.verify_btn, lambda msg: None)

    def _workplace_detail(self, w, head: str):
        """고른 국민연금 사업장의 상세(업종·가입자 수·적용일·대표자)를 뒤에서 가져와 참고로 보여 준다."""
        from .lookup import pension_detail
        key = get_secret(self.lib, "datagokr") or ""

        def done(d):
            if d.ceo and not self.ceo.text().strip():
                self.ceo.setText(d.ceo)
            if d.extra:
                self.biz_status.setText(head + f"\n참고: {extra_text(d.extra)}")
        self._run(lambda: pension_detail(w, key), done, self.biz_btn, lambda msg: None)

    def _choose_workplace(self, cands):
        """국민연금 사업장 후보가 여럿일 때 고르기. 안 고르면 None."""
        from PySide6.QtWidgets import QInputDialog
        items = [f"{c.name}" + (f" ({c.ceo})" if c.ceo else "") + f" — {c.address or '주소 없음'}"
                 + (f" [{extra_text(c.extra)}]" if c.extra else "") + ("" if c.personal else " (법인)")
                 + ("" if c.active else " (탈퇴)") for c in cands]
        none = "(목록에 없음 — 직접 입력)"
        text, ok = QInputDialog.getItem(self, "사업장 확인",
                                        "국민연금 사업장 자료에서 사업자번호 앞 6자리가 같은 곳이에요.\n"
                                        "앞 6자리는 같은 세무서의 여러 사업자가 함께 쓰니, 이 사업자가 맞는지 확인해 고르세요\n"
                                        "(상호를 먼저 넣고 조회하면 그 상호로 좁혀요):", items + [none], 0, False)
        return cands[items.index(text)] if ok and text in items else None

    def _reset_business(self):
        for ed in (self.bizno, self.company, self.ceo, self.address, self.start_date, self.phone, self.corp_no):
            ed.clear()
        self._partner_filled = ""
        self._filled_ceo = self._filled_company = ""
        self.ceo_title.setCurrentIndex(0)
        self._apply_key_state()                 # 안내 문구를 처음 상태로
        self.bizno.setFocus()

    def _reset_batch(self, ask: bool = True) -> bool:
        """엑셀 일괄 탭을 처음 상태로: 읽어 들인 엑셀·계약 목록·만든 결과를 비운다. 만드는 중에는 하지 않는다.
        기본 서식·자동 선택·조회·PDF 옵션과 설정은 그대로 둔다."""
        if self.batch_timer.isActive():
            QMessageBox.information(self, "전체 초기화", "계약서를 만드는 중이에요. 다 만든 뒤에 초기화하세요.")
            return False
        if ask and self.batch_items and QMessageBox.question(
                self, "전체 초기화", "읽어 들인 엑셀과 계약 목록·만든 결과를 모두 지울까요?\n"
                "(만들어 저장한 파일과 기본 서식·옵션은 그대로예요)",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return False
        self.batch_items = []
        self._batch_read = []
        self._batch_path = ""
        self._batch_base = []
        self._batch_ran = False
        self._batch_out = ""
        self._batch_progress = None
        self.batch_file.setText("")
        self.batch_file.setToolTip("")
        self.batch_reload.setEnabled(False)
        self.batch_go.setEnabled(False)
        self.batch_open.hide()
        self.batch_bar.hide()
        self.batch_now.hide()
        self._show_batch()
        return True

    def _reset_all(self, ask: bool = True) -> bool:
        """한 건 만들기의 입력을 모두 처음 상태로. 서식 목록·인증키·설정·거래처 기록은 그대로 둔다."""
        if ask and QMessageBox.question(
                self, "전체 초기화", "입력한 실시권자·특허·실시기간·제품·계약일·특약사항을 모두 지울까요?\n"
                "(등록한 서식·설정·거래처 기록은 그대로예요)",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return False
        self._reset_business()
        self._reset_patents()
        self.products.setRowCount(0)
        self._add_row(self.products, ["", "", "개", "", "", "3", "100", "", ""])
        self.start.setDate(QDate.currentDate())
        self.years.setValue(3)
        self.use_date.setChecked(False)
        self.cdate.setDate(QDate.currentDate())
        self.special.clear()
        self.use_apply.setChecked(False)
        self.adate.setDate(QDate.currentDate())
        self.basis.clear()
        self.consent.setCurrentIndex(0)
        self.min_royalty.clear()
        self._auto_why = ""
        self._update_using()
        self._recalc()
        self.bizno.setFocus()
        return True

    def _reset_patents(self):
        self.pat_no.clear()
        self.pat_kind.setCurrentIndex(0)
        self.patents.setRowCount(0)
        self._apply_key_state()
        self.pat_no.setFocus()

    def _check_bizno(self, text: str):
        """10자리를 다 치면 바로 검증번호를 확인한다 (인증키·인터넷 없이)."""
        self.biz_bad.setVisible(len(digits_of(text)) == 10 and not bizno_ok(text))

    # -- 입력하던 내용 임시 저장 (draft.py)
    def _draft_state(self) -> dict:
        from .ledger import _dump
        sel = self._selected_template()
        return {"input": _dump(self._input()), "start_date": self.start_date.text().strip(),
                "template": sel["name"] if sel else ""}

    def start_draft(self):
        """임시 저장을 시작하고, 꺼진 창이 남긴 입력이 있으면 이어서 할지 묻는다. 프로그램으로 켰을 때만 부른다."""
        from . import draft
        self._draft_clean = self._draft_last = None
        left = draft.leftover(self.lib)
        self._draft_timer = QTimer(self)
        self._draft_timer.timeout.connect(self.save_draft)
        self._draft_timer.start(3000)
        QApplication.instance().aboutToQuit.connect(self.save_draft)
        if left:
            self._offer_draft_later(800, *left)

    def _offer_draft_later(self, ms: int, file: Path, state: dict):
        # 그 사이에 창을 닫았으면 묻지 않는다 (다음에 켤 때 다시 묻는다)
        QTimer.singleShot(ms, self, lambda: self._offer_draft(file, state) if self.isVisible() else None)

    def save_draft(self):
        """바뀌었으면 적는다. 비었거나, 이미 만들었거나, 불러온 그대로면 지운다."""
        from . import draft
        if not hasattr(self, "_draft_clean"):
            return
        state = self._draft_state()
        if state["input"] == self._draft_clean or not draft.has_content(self._input()):
            state = None
        if state != self._draft_last or (state and not draft.path(self.lib).exists()):
            draft.save(self.lib, state)
            self._draft_last = state

    def _draft_settled(self):
        """지금 입력은 잃어도 되는 상태(만들었음·목록이나 엑셀에서 불러온 그대로)."""
        if hasattr(self, "_draft_clean"):
            self._draft_clean = self._draft_state()["input"]
            self.save_draft()

    def _offer_draft(self, file: Path, state: dict):
        from . import draft, ledger
        if QApplication.activeModalWidget() is not None:       # 업데이트 안내 등이 떠 있으면 닫힌 뒤에
            self._offer_draft_later(500, file, state)
            return
        data = ledger.to_input(state)
        what = data.company or (data.patents[0].title if data.patents else "") or "상호 없음"
        again = QMessageBox.question(
            self, "이어서 할까요?", f"지난번에 입력하다 만 내용이 있어요 ({what}).\n불러와서 이어서 할까요?\n\n"
            "[아니요]를 누르면 그 내용은 지워요.", QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) == QMessageBox.Yes
        if again:
            if not self._load_input(data, state.get("template") or "", start_date_text=state.get("start_date") or "",
                                    title="이어서 하기", name="지난번 입력"):
                return                                        # 지금 입력을 지키기로 함 — 다음에 켤 때 다시 묻는다
            self._draft_clean = None                          # 아직 만들지 않은 내용이니 계속 저장한다
            self.save_draft()
        if file != draft.path(self.lib):                      # 내 파일은 save_draft 가 맡는다
            file.unlink(missing_ok=True)

    def _bizno_done(self):
        """사업자번호 칸을 벗어날 때: 꼴 맞추고, 거래처 기록이 있으면 채운다."""
        self.bizno.setText(format_bizno(self.bizno.text()))
        self._fill_from_partner()

    def _bizno_enter(self):
        self.bizno.setText(format_bizno(self.bizno.text()))
        found = self._fill_from_partner()
        if self.biz_btn.isVisible() and self.biz_btn.isEnabled():
            self._lookup_business()
        else:
            (self.pat_no if found else self.company).setFocus()

    # ---------------------------------------------------------------- 거래처 기록
    def _partner_values(self, rec: dict) -> None:
        for ed, k in ((self.company, "company"), (self.ceo, "ceo"), (self.address, "address"),
                      (self.start_date, "start_date"), (self.phone, "phone"), (self.corp_no, "corp_no")):
            ed.setText(rec.get(k, ""))
        if rec.get("ceo_title"):
            self.ceo_title.setCurrentText(rec["ceo_title"])
        if rec.get("bizno"):
            self.bizno.setText(rec["bizno"])
        if rec.get("ceo_verified"):                   # 국세청 확인된 현행 대표자
            self.ceo.setText(rec["ceo_verified"])
        self._partner_filled = digits_of(rec.get("bizno", ""))
        self._filled_ceo = self.ceo.text()
        self._filled_company = self.company.text()

    def _fill_from_partner(self) -> bool:
        """사업자번호에 맞는 거래처 기록이 있으면 상호·대표자·직함·주소·개업일자를 채운다.
        칸이 비었거나 앞서 다른 거래처 기록으로 채운 값일 때만 (직접 고친 값은 그대로)."""
        from . import partners
        d = digits_of(self.bizno.text())
        rec = partners.get(self.lib, d)
        if not rec or getattr(self, "_partner_filled", "") == d:
            return bool(rec)
        empty = not any(e.text().strip() for e in (self.company, self.ceo, self.address))
        if empty or getattr(self, "_partner_filled", ""):
            self._partner_values(rec)
            self.biz_status.setText(f"거래처 기록에서 채웠어요 ({rec.get('updated', '')} 기록) — 바뀐 것이 없는지 확인하세요.")
        return True

    def _build_partner_search(self):
        """실시권자 칸에 일부만 적어도 거래처 기록에서 맞는 곳을 아래에 보여 주고, 고르면 나머지 칸까지 채운다."""
        from PySide6.QtCore import QModelIndex
        from PySide6.QtGui import QStandardItemModel
        from PySide6.QtWidgets import QCompleter
        self._partner_search = {}
        for ed, key in ((self.bizno, "bizno"), (self.company, "company"), (self.ceo, "ceo"), (self.address, "address"),
                        (self.phone, "phone"), (self.corp_no, "corp_no")):
            c = QCompleter(self)
            c.setModel(QStandardItemModel(c))
            c.setCompletionMode(QCompleter.UnfilteredPopupCompletion)      # 거르기는 partners.search 가 한다
            c.setCompletionRole(Qt.UserRole)                               # 고르면 칸에 들어갈 값 (보이는 글은 한 줄 요약)
            c.setMaxVisibleItems(8)
            c.popup().setMinimumWidth(460)
            c.activated[QModelIndex].connect(self._partner_chosen)
            ed.textEdited.connect(lambda text, k=key: self._suggest_partners(k, text))   # setCompleter 보다 먼저 이어야 목록이 새것
            ed.setCompleter(c)
            self._partner_search[key] = c

    def _suggest_partners(self, key: str, text: str):
        from PySide6.QtCore import QModelIndex
        from PySide6.QtGui import QStandardItem
        from . import partners
        c = self._partner_search[key]
        recs = partners.search(self.lib, key, text)
        c.model().clear()
        for rec in recs:
            row = QStandardItem(" · ".join(str(x) for x in (rec.get("company"), rec["bizno"], rec["ceo"], rec.get("address")) if x))
            row.setData(str(rec.get(key) or ""), Qt.UserRole)
            row.setData(rec, Qt.UserRole + 1)
            row.setToolTip(row.text())
            c.model().appendRow(row)
        # 목록이 뜨면 Qt 가 첫 줄을 골라 두는데, 그러면 새 회사 이름을 치고 Enter 를 눌렀을 때 다른 회사로 바뀐다 → 고르지 않은
        # 상태로 되돌린다. 사업자등록번호 일부에 맞는 곳이 하나뿐일 때만 골라 두어 Enter 만으로 채운다.
        only = key == "bizno" and len(recs) == 1

        def mark():
            if c.popup().isVisible():
                c.popup().setCurrentIndex(c.completionModel().index(0, 0) if only else QModelIndex())
        QTimer.singleShot(0, self, mark)

    def _partner_chosen(self, index):
        rec = index.data(Qt.UserRole + 1)
        if rec:                                          # 칸에 고른 값이 들어간 다음에 나머지를 채운다
            QTimer.singleShot(0, self, lambda: self.use_partner(rec, "기록에서"))

    def _remember_partner(self, data=None):
        from . import partners
        d = data or self._input()
        partners.remember(self.lib, d.bizno, company=d.company, ceo=d.ceo, ceo_title=d.ceo_title,
                          address=d.address, start_date=self.start_date.text(), phone=d.phone, corp_no=d.corp_no)

    # ---------------------------------------------------------------- 국세청 진위확인
    def _verify_business(self):
        from .lookup import validate_business
        key = get_secret(self.lib, "datagokr")
        args = (self.bizno.text(), key or "", self.ceo.text(), self.start_date.text(), self.company.text())
        self.biz_status.setText("국세청 진위확인 중…")

        def done(v):
            self.biz_status.setText(("✔ " if v.valid and v.name_ok is not False else "! ") + v.message)
            if v.valid:                            # 대표자·개업일자가 맞으면 현행 대표자로 기억 (상호가 다르면 상호는 고쳐 쓰게)
                from . import partners
                d = self._input()
                partners.remember(self.lib, d.bizno, verified=True, company=d.company, ceo=d.ceo,
                                  ceo_title=d.ceo_title, address=d.address, start_date=self.start_date.text(),
                                  phone=d.phone, corp_no=d.corp_no)
                self._filled_ceo = d.ceo

        def fail(msg):
            self.biz_status.setText("")
            QMessageBox.warning(self, "진위확인을 하지 못했어요", msg)
        self._run(lambda: validate_business(*args), done, self.verify_btn, fail)

    @staticmethod
    def _patent_cells(p) -> list[str]:
        """조회한 특허(lookup.Patent) → 계약 특허 표 한 줄."""
        d = getattr(p, "application_date", None)
        return [p.application_number, p.register_number, p.title, ", ".join(p.applicants), d.isoformat() if d else ""]

    def add_patents(self, items) -> tuple[int, int]:
        """특허 검색에서 고른 특허를 계약 특허 표에 넣는다 → (넣은 수, 이미 있어 건너뛴 수)."""
        from .lookup import digits
        added = skipped = 0
        for p in items:
            have = self._patent_numbers()
            if digits(p.application_number) in have or (p.register_number and digits(p.register_number) in have):
                skipped += 1
                continue
            for r in range(self.patents.rowCount() - 1, -1, -1):       # 빈 줄은 치운다
                if not any(self._cell(self.patents, r, c) for c in range(5)):
                    self.patents.removeRow(r)
            self._add_row(self.patents, self._patent_cells(p))
            self._mark_patent(self.patents.rowCount() - 1, p.status)
            added += 1
        return added, skipped

    def _batch_to_single(self, row: int) -> bool:
        """엑셀 일괄 목록의 한 계약을 '한 건 만들기'에 불러온다 (고쳐서 만들 수 있게)."""
        if not 0 <= row < len(self.batch_items) or self.batch_timer.isActive():
            return False
        it = self.batch_items[row]
        return self._load_input(it.data, it.template, start_date_text=it.start_date or "", title="한 건 만들기로 불러오기",
                                name=f"계약 {it.key} ({it.data.company or '상호 없음'})")

    def _load_input(self, d, template: str = "", start_date_text: str = "", title: str = "불러오기",
                    name: str = "") -> bool:
        """계약 입력(ContractInput)을 '한 건 만들기'에 채운다 — 입력하던 내용이 있으면 먼저 물어본다."""
        cur = self._input()
        if (cur.company or cur.bizno or cur.patents or any(p.name for p in cur.products)) and QMessageBox.question(
                self, title, f"'한 건 만들기'에 입력한 내용을 지우고 {name or '이 계약'}을 불러올까요?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) != QMessageBox.Yes:
            return False
        self._reset_all(ask=False)
        self.bizno.setText(format_bizno(d.bizno))
        self.company.setText(d.company)
        self.ceo.setText(d.ceo)
        self.address.setText(d.address)
        self.phone.setText(d.phone)
        self.corp_no.setText(d.corp_no)
        self.start_date.setText(start_date_text)
        if d.ceo_title:
            self.ceo_title.setCurrentText(d.ceo_title)
        self._filled_ceo, self._filled_company = d.ceo, d.company
        for p in d.patents:
            self._add_row(self.patents, [p.application_number, p.register_number, p.title, p.holder,
                                         p.application_date.isoformat() if p.application_date else ""])
            self._mark_patent(self.patents.rowCount() - 1, p.status)
        if d.products:
            self.products.setRowCount(0)
            for p in d.products:
                self._add_row(self.products, [p.name, f"{p.quantity:,}" if p.quantity else "", p.unit,
                                              f"{p.price:,}" if p.price else "", f"{p.share:g}" if p.share else "",
                                              f"{p.base_rate:g}",
                                              f"{p.gov_share:g}" if p.gov_share else "", "",
                                              str(p.patent_no) if p.patent_no > 0 else "?" if p.patent_no else ""])
        if d.start:
            self.start.setDate(QDate(d.start.year, d.start.month, d.start.day))
        self.years.setValue(max(1, min(MAX_YEARS, d.years)))
        if d.contract_date:
            self.use_date.setChecked(True)
            self.cdate.setDate(QDate(d.contract_date.year, d.contract_date.month, d.contract_date.day))
        self.special.setPlainText(d.special or "")
        if d.apply_date:
            self.use_apply.setChecked(True)
            self.adate.setDate(QDate(d.apply_date.year, d.apply_date.month, d.apply_date.day))
        self.basis.setText(d.basis)
        self.consent.setCurrentIndex(CONSENT.index(d.consent) + 1 if d.consent in CONSENT else 0)
        self.min_royalty.setText(f"{d.min_royalty:,}" if d.min_royalty else "")
        if template:                                   # 적어 둔 서식이 있으면 그 서식으로
            path = template_aliases(self.lib).get(template)       # 예전 버전의 기본 서식 이름으로 적혀 있어도 찾는다
            for r, t in enumerate(self._tpl_rows):
                if path and t["path"] == path:
                    self.tpl_list.selectRow(r)
        self._recalc()
        self.tabs.setCurrentIndex(0)
        self._draft_settled()
        return True

    def _patent_numbers(self) -> set[str]:
        """표에 이미 있는 출원·등록번호 (숫자만) — 같은 특허를 두 번 넣지 않게."""
        from .lookup import digits
        return {digits(self._cell(self.patents, r, c)) for r in range(self.patents.rowCount()) for c in (0, 1)} - {""}

    def _recheck_patents(self):
        """표에 있는 특허(직접 적었거나 예전 계약에서 불러온 것 포함)의 지금 상태를 조회한다."""
        from .contract_batch import _patent_diff
        key = get_secret(self.lib, "kipris")
        nos = [(self._cell(self.patents, r, 0), self._cell(self.patents, r, 1)) for r in range(self.patents.rowCount())]
        nos = list(dict.fromkeys(n for n in nos if any(n)))
        if not nos:
            self.pat_status.setText("확인할 특허가 없어요. 번호를 먼저 넣으세요.")
            return
        self.pat_status.setText(f"상태 확인 중… ({len(nos)}건)")

        def work():
            out = {}
            for app, reg in nos:
                try:
                    out[app, reg] = lookup_patent(app or reg, key or "", kind="출원" if app else "등록")
                except LookupError as e:
                    out[app, reg] = str(e)
            return out

        def done(results):
            notes, good = [], 0
            for r in range(self.patents.rowCount()):           # 조회하는 사이에 줄을 고치거나 지웠을 수 있어 번호로 맞춘다
                app, reg = self._cell(self.patents, r, 0), self._cell(self.patents, r, 1)
                p = results.get((app, reg))
                if p is None:
                    continue
                if isinstance(p, str):
                    notes.append(f"{app or reg}: {p}")
                    continue
                diff = _patent_diff(PatentRow(app, reg, self._cell(self.patents, r, 2)), p)
                for c, v in enumerate(self._patent_cells(p)):
                    if v and not self._cell(self.patents, r, c):
                        self.patents.setItem(r, c, QTableWidgetItem(v))
                it = self.patents.item(r, 0)
                if it.data(Qt.UserRole):                       # 예전 표시를 지우고 새로 붙인다
                    it.setData(Qt.UserRole, ("", "", ""))
                self._unmark_patent(r)
                self._mark_patent(r, p.status)
                if p.status in DEAD_STATUS:
                    diff.insert(0, f"⚠ {app or reg}: 등록상태 '{p.status}' — {DEAD_STATUS[p.status]}")
                notes += diff
                good += not diff
            if good:
                notes.insert(0, f"✔ {good}건은 이상 없어요.")
            self.pat_status.setText("\n".join(notes))
            self._recalc()

        def fail(msg):
            self.pat_status.setText("")
            QMessageBox.warning(self, "확인하지 못했어요", msg)
        self._run(work, done, self.pat_check, fail)

    def _is_title(self, text: str) -> bool:
        """계약 특허 입력칸의 글이 발명의 명칭인지 — '발명의 명칭'을 골랐거나, 자동일 때 글자가 있고 번호다운 긴 숫자가 없으면."""
        import re
        if self.pat_kind.currentIndex() == 3:
            return True
        return (self.pat_kind.currentIndex() == 0 and bool(re.search(r"[^\W\d_]", text))
                and not re.search(r"\d(?:-?\d){6,}", text))

    def _search_title(self, text: str, key: str | None):
        """발명의 명칭으로 찾아 목록에서 고른 특허를 계약 특허 표에 넣는다. 키가 없으면 명칭만 적은 줄을 넣는다."""
        from .extras_gui import PatentPickDialog
        from .lookup import search_title
        if not key:
            self._add_row(self.patents, ["", "", text, ""])
            self.pat_no.clear()
            self.pat_status.setText("KIPRIS Plus 인증키가 없어 명칭만 넣었어요. 번호는 표에서 직접 적으세요.")
            return
        self.pat_status.setText(f"'{text}' 찾는 중…")

        def done(res):
            found, total = res
            self.pat_no.setFocus()
            if not found:
                self.pat_status.setText(f"발명의 명칭이 '{text}'인 특허를 찾지 못했어요. 낱말을 줄여 다시 찾아 보세요.")
                return
            self.pat_status.setText("")
            dlg = PatentPickDialog(text, found, total, key, self)
            if not dlg.exec() or not dlg.picked:
                return
            added, skipped = self.add_patents(dlg.picked)
            notes = [f"{added}건을 넣었어요."] if added else []
            if skipped:
                notes.append(f"이미 표에 있는 {skipped}건은 건너뛰었어요.")
            notes += [f"⚠ {p.title}: {DEAD_STATUS[p.status]} 계약할 수 있는 특허인지 확인하세요"
                      for p in dlg.picked if p.status in DEAD_STATUS]
            self.pat_status.setText("\n".join(notes))
            self.pat_no.clear()

        def fail(msg):
            self.pat_status.setText("")
            QMessageBox.warning(self, "찾지 못했어요", msg)
        self._run(lambda: search_title(text, key), done, self.pat_btn, fail)

    def _lookup_patent(self):
        import re
        from .lookup import digits, format_application, format_registration, kipris_register_number
        key = get_secret(self.lib, "kipris")
        text = self.pat_no.text().strip()
        if text and self._is_title(text):
            return self._search_title(text, key)
        nos = [n for n in re.split(r"[,;\s]+", text) if n]
        kind = {1: "출원", 2: "등록"}.get(self.pat_kind.currentIndex())
        have = self._patent_numbers()
        dup = [n for n in nos if digits(n) in have or kipris_register_number(n) in have
               or digits(format_registration(n)) in have]
        nos = [n for n in nos if n not in dup]
        dup_note = f"이미 표에 있는 번호는 건너뛰었어요: {', '.join(dup)}" if dup else ""
        if not key:                                   # 키가 없으면 번호만 넣고 나머지는 직접
            if not nos and not dup:
                self._add_row(self.patents, ["", "", "", ""])
            for no in nos:
                if (kind or number_kind(no)) == "출원":
                    self._add_row(self.patents, [format_application(no), "", "", ""])
                else:
                    self._add_row(self.patents, ["", format_registration(no), "", ""])
            if nos or not dup:
                r = self.patents.rowCount() - 1
                self.patents.setCurrentCell(r, 2)
                self.patents.editItem(self.patents.item(r, 2))
            self.pat_no.clear()
            self.pat_status.setText(dup_note)
            return
        if not nos:
            self.pat_status.setText(dup_note or "출원번호나 등록번호를 넣으세요.")
            return
        self.pat_status.setText(f"조회 중… ({len(nos)}건)")

        def work():
            out = []
            for no in nos:
                try:
                    out.append((no, lookup_patent(no, key or "", kind=kind), ""))
                except LookupError as e:
                    out.append((no, None, str(e)))
            return out

        def done(results):
            notes, failed = [], []
            for no, p, err in results:
                if p is None:
                    failed.append(no)
                    notes.append(f"{no}: {err}")
                    continue
                self._add_row(self.patents, self._patent_cells(p))
                self._mark_patent(self.patents.rowCount() - 1, p.status)
                note = f"{p.title} — 등록상태: {p.status or '알 수 없음'}"
                if p.status in DEAD_STATUS:
                    note += f" ⚠ {DEAD_STATUS[p.status]} 계약할 수 있는 특허인지 확인하세요"
                elif p.status and p.status not in ("등록",):
                    note += " (등록 특허가 아니면 '특허출원'으로 적혀요. 계약 가능한지 확인하세요)"
                notes.append(note)
            if dup_note:
                notes.append(dup_note)
            self.pat_status.setText("\n".join(notes))
            self.pat_no.setText(" ".join(failed))     # 실패한 번호만 남겨 고쳐서 다시 조회
            self.pat_no.setFocus()

        def fail(msg):
            self.pat_status.setText("")
            QMessageBox.warning(self, "조회하지 못했어요", msg)
        self._run(work, done, self.pat_btn, fail)

    # ---------------------------------------------------------------- 만들기
    def _preview(self):
        """만들기 전 미리보기: 들어갈 값 + 확인할 점 (입력 빠진 곳·존속기간·서식에서 못 채우는 자리)."""
        from .extras_gui import PreviewDialog
        data = self._input()
        if self._is_split(data):
            return self._preview_many(data)
        sel = self._selected_template()
        tpl = sel["path"] if sel else ""
        fields = template_fields(tpl) if tpl else None
        problems = data.problems(fields)
        notes = problems + data.check_notes()
        can = not problems
        if not tpl or not Path(tpl).exists():
            notes.append("서식을 고르지 않았어요 — 위 서식 목록에서 서식을 누르세요.")
            can = False
        else:
            try:
                out, missing = fill_contract(tpl, data, unify=self.unify.isChecked())
                notes += [f"서식에서 찾지 못해 채우지 못하는 자리: {m}" for m in missing]
                notes += [f"한글에서 열 때 문제가 될 수 있는 점: {v}" for v in verify(out)[:5]]
            except Exception as e:  # noqa: BLE001
                notes.append(f"서식을 읽지 못했어요: {e}")
                can = False
        dlg = PreviewDialog(summary_text(data, sel["name"] if sel else "", fields), notes, self, can_make=can)
        if dlg.exec() == QDialog.Accepted:
            self._make(confirmed=True)

    def _open_letters(self):
        """공동특허의 공유자에게 보낼 동의요청 공문 (수신·지분율을 확인하고 만든다)."""
        from .extras_gui import LettersDialog
        LettersDialog(self.lib, letters_for(self._input()), self).exec()

    # -- 특허마다 계약서 따로
    def _is_split(self, data) -> bool:
        return self.split.isChecked() and len(data.patents) > 1

    def _split_plan(self, data):
        """특허마다 만들 계약(BatchItem — 서식까지 정함)과 고쳐야 할 입력."""
        sel = self._selected_template()
        names = template_aliases(self.lib)
        problems, items = split_problems(data), []
        for part in split_by_patent(data):
            p = part.patents[0]
            it = BatchItem(p.application_number or p.register_number, data=part)
            it.template, it.auto_reason = pick_template(it, names, sel["name"] if sel else "", self.single_auto.isChecked())
            path = names.get(it.template, "")
            it.fields = template_fields(path) if path else None
            if not path or not Path(path).exists():
                problems.append("위 서식 목록에서 계약서를 만들 서식을 눌러 고르세요.")
            for x in part.problems(it.fields):
                # 상호·기간처럼 계약서마다 똑같은 문제는 한 번만, 특허·제품 문제는 어느 특허인지 붙여서
                problems.append(f"{it.key or '번호 없는 특허'}: {x}" if x.startswith(("제품", "특허")) else x)
            items.append(it)
        return items, list(dict.fromkeys(problems))

    def _split_notes(self, items) -> list[str]:
        out = []
        shared = [p.name for p in self._products() if p.patent_no == 0]
        if shared:
            out.append(f"{', '.join(shared)}: 제품 표의 '특허' 칸이 비어 있어 계약서 {len(items)}건에 같은 제품·실시료가 각각 들어가요.")
        for it in items:
            whole = [n for n in it.data.check_notes() if n not in it.data.product_notes()]
            out += whole + [f"{it.key}: {n}" for n in it.data.product_notes()]
        return list(dict.fromkeys(out))

    def _split_lines(self, items) -> list[str]:
        out = []
        for i, it in enumerate(items, 1):
            money = it.royalty_for_display
            money = f"{money:,}원" if isinstance(money, int) else "비율 확인"
            out.append(f"{i}. {it.key} {it.data.patents[0].title}\n    {it.template} · {money} · "
                       f"제품: {', '.join(p.name for p in it.data.products) or '없음'}")
        return out

    def _preview_many(self, data):
        from .extras_gui import PreviewDialog
        items, problems = self._split_plan(data)
        notes, texts = problems + self._split_notes(items), []
        names, can = template_aliases(self.lib), not problems
        for i, it in enumerate(items, 1):
            texts.append(f"━━ 계약서 {i}/{len(items)} ━━\n" + summary_text(it.data, it.template, it.fields))
            try:
                out, missing = fill_contract(names.get(it.template, ""), it.data, unify=self.unify.isChecked())
                notes += [f"{it.key}: 서식에서 찾지 못해 채우지 못하는 자리: {m}" for m in missing]
                notes += [f"{it.key}: 한글에서 열 때 문제가 될 수 있는 점: {v}" for v in verify(out)[:5]]
            except Exception as e:  # noqa: BLE001
                notes.append(f"{it.key}: 서식을 읽지 못했어요: {e}")
                can = False
        dlg = PreviewDialog("\n\n".join(texts), notes, self, can_make=can)
        if dlg.exec() == QDialog.Accepted:
            self._make(confirmed=True)

    def _make_many(self, data, confirmed: bool):
        """특허마다 계약서 하나씩 — 고른 폴더에 한 번에 저장한다."""
        items, problems = self._split_plan(data)
        if problems:
            QMessageBox.warning(self, "입력을 확인해 주세요", "\n".join(problems))
            return
        notes = self._split_notes(items)
        if not confirmed and QMessageBox.question(
                self, f"계약서 {len(items)}건 만들기", f"특허마다 계약서를 하나씩, 모두 {len(items)}건 만들어요.\n\n"
                + "\n".join(self._split_lines(items)) + ("\n\n확인할 점:\n· " + "\n· ".join(notes) if notes else "")
                + "\n\n이대로 만들까요?", QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No if notes else QMessageBox.Yes) != QMessageBox.Yes:
            return
        out = QFileDialog.getExistingDirectory(self, f"계약서 {len(items)}건을 저장할 폴더",
                                               self.lib.config().get("save_dir") or str(Path.home()))
        if not out:
            return
        self.lib.set_config(save_dir=out)
        names, unify, pdf = template_aliases(self.lib), self.unify.isChecked(), self.pdf.isChecked()
        self.make_btn.setText("만드는 중…")

        def done(_):
            made = [it for it in items if it.ok]
            for it in made:
                self._record_contract(it.data, str(Path(out) / it.output.split(", ")[0]), it.template, fields=it.fields)
            if made:
                self._remember_partner(data)
            if len(made) == len(items) and self._input() == data:   # 못 만든 것이 있거나 그 사이 고쳤으면 입력을 계속 지킨다
                self._draft_settled()
            self._recalc()
            text = "\n".join(f"{'✔' if it.ok else '✖ 못 만듦 —'} {it.output or it.key}"
                             + "".join(f"\n    · {n}" for n in it.notes) for it in items)
            (QMessageBox.information if len(made) == len(items) else QMessageBox.warning)(
                self, f"계약서 {len(items)}건 중 {len(made)}건을 만들었어요",
                text + "\n\n특허번호·발명의 명칭·사업자 정보와 실시료 계산을 한 번 더 확인하세요.")
            if made:
                QDesktopServices.openUrl(QUrl.fromLocalFile(out))

        def fail(msg):
            self._recalc()
            QMessageBox.warning(self, "만들지 못했어요", msg)
        self._run(lambda: run_batch(items, names, "", out, unify=unify, pdf=pdf, report=False), done, self.make_btn, fail)

    def _make(self, confirmed: bool = False):
        data = self._input()
        if self._is_split(data):
            return self._make_many(data, confirmed)
        sel = self._selected_template()
        fields = template_fields(sel["path"]) if sel else None
        problems = data.problems(fields)
        if problems:
            QMessageBox.warning(self, "입력을 확인해 주세요", "\n".join(problems))
            return
        over = data.check_notes()
        if over and not confirmed and QMessageBox.question(
                self, "사업자등록번호를 확인해 주세요" if data.bizno_notes() else "특허를 확인해 주세요" if data.status_notes() else "만들기 전에 확인해 주세요", "\n".join(over) + "\n\n그래도 이대로 만들까요?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        tpl = sel["path"] if sel else ""
        if not tpl or not Path(tpl).exists():
            QMessageBox.warning(self, "서식을 골라 주세요", "위 서식 목록에서 계약서를 만들 서식을 눌러 고르세요. "
                                                      "목록에 없으면 [서식 추가…]로 등록하세요.")
            return
        try:
            out, missing = fill_contract(tpl, data, unify=self.unify.isChecked())
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "만들지 못했어요", f"양식을 읽지 못했어요: {e}")
            return
        problems = verify(out)
        who = re.sub(r'[\\/:*?"<>|\s]+', " ", data.company).strip(" .")      # 파일 이름에 못 쓰는 글자는 빈칸으로
        default = Path(self.lib.config().get("save_dir") or Path.home()) / \
            f"{document_title(sel['name'])}_{who or '실시권자'}.hwpx"
        path, _ = QFileDialog.getSaveFileName(self, "계약서 저장", str(default), "한글 문서 (*.hwpx)")
        if not path:
            return
        if not _write_file(self, path, out, "한글"):
            return
        self.lib.set_config(save_dir=str(Path(path).parent))
        self._remember_partner(data)                  # 다음에 같은 사업자번호면 자동으로 채운다
        self._record_contract(data, path, sel["name"] if sel else "", fields=fields)
        self._draft_settled()
        msg = f"{Path(path).name} 로 저장했어요."
        if missing:
            msg += "\n\n양식에서 찾지 못해 채우지 못한 자리:\n· " + "\n· ".join(missing)
        if problems:
            msg += "\n\n한글에서 열 때 문제가 될 수 있는 점:\n· " + "\n· ".join(problems[:5])
        if over:
            msg += "\n\n확인할 점:\n· " + "\n· ".join(over)
        msg += "\n\n특허번호·발명의 명칭·사업자 정보와 실시료 계산을 한 번 더 확인하세요."
        if not self.pdf.isChecked():
            QMessageBox.information(self, "계약서를 만들었어요", msg)
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
            return
        from .pdf_export import to_pdf
        self.make_btn.setText("PDF 만드는 중…")

        def done(pdf_path):
            self.make_btn.setText("이 계약서 만들기")
            QMessageBox.information(self, "계약서를 만들었어요",
                                    msg.replace(" 로 저장했어요.", f", {pdf_path.name} 로 저장했어요.", 1))
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(pdf_path)))

        def fail(err):
            self.make_btn.setText("이 계약서 만들기")
            QMessageBox.warning(self, "PDF는 만들지 못했어요", f"{Path(path).name} (한글 파일)은 저장했어요.\n\nPDF: {err}")
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        self._run(lambda: to_pdf(path), done, self.make_btn, fail)


class UpdateDialog(QDialog):
    """업데이트 진행 창: 내려받기(바이트) → 압축 풀기 → 다시 열기. 설치 중에는 Esc·닫기로 닫히지 않는다.
    QProgressDialog 는 100%에서 저절로 닫혔다가 다음 값에 다시 떠 깜빡였다 — 한 창이 끝까지 단계만 바꾼다."""
    TEXT = {"download": "새 버전을 내려받는 중…", "extract": "내려받은 파일을 푸는 중…",
            "restart": "프로그램을 닫고 새 버전으로 다시 여는 중…"}

    def __init__(self, version: str, size: int = 0, parent=None):
        super().__init__(parent)
        from .ui import label
        self.setWindowTitle(f"새 버전 {version} 설치")
        self.setWindowFlags(Qt.Dialog | Qt.CustomizeWindowHint | Qt.WindowTitleHint)   # 닫기 단추 없음
        self.setWindowModality(Qt.WindowModal)
        self.setMinimumWidth(420)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(10)
        self.title = label(self.TEXT["download"], "section")
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        self.detail = label("", "faint")
        lay.addWidget(self.title)
        lay.addWidget(self.bar)
        lay.addWidget(self.detail)
        lay.addWidget(label("등록한 서식·설정·거래처 기록은 그대로예요.", "faint"))
        self._busy = True
        self._state = None
        self._timer = QTimer(self)
        self._timer.setInterval(150)
        self._timer.timeout.connect(lambda: self.show_stage(self._state))

    def start_polling(self, state: dict):
        self._state = state
        self.show_stage(state)
        self._timer.start()

    def show_stage(self, state: dict | None):
        if not state:
            return
        st = state.get("stage", "download")
        self.title.setText(self.TEXT.get(st, ""))
        if st == "download":
            got, total = state.get("got", 0), state.get("total", 0)
            if self.bar.maximum() != 100:
                self.bar.setRange(0, 100)
            self.bar.setValue(int(got * 100 / total) if total else 0)
            mb = lambda n: f"{n / 1048576:.1f}"
            self.detail.setText(f"{mb(got)} / {mb(total)} MB" if total else f"{mb(got)} MB")
        else:                                          # 푸는 중·다시 여는 중: 끝을 모르는 진행 표시
            if self.bar.maximum() != 0:
                self.bar.setRange(0, 0)
            self.detail.setText("")

    def finish(self):
        """설치가 실패해 닫을 때."""
        self._timer.stop()
        self._busy = False
        self.close()

    def keyPressEvent(self, e):
        if self._busy and e.key() == Qt.Key_Escape:   # 설치 중에는 Esc 로 닫히지 않게
            return
        super().keyPressEvent(e)

    def closeEvent(self, e):
        if self._busy:
            e.ignore()
            return
        super().closeEvent(e)

    def reject(self):
        if not self._busy:
            super().reject()


class KeyDialog(QDialog):
    """조회용 인증키 넣기·바꾸기. 키는 각자 발급받아 넣는다 (프로그램에는 들어 있지 않다)."""
    NAMES = (("kipris", "KIPRIS Plus 인증키", "특허번호로 발명의 명칭·등록번호·등록상태 조회",
              "https://plus.kipris.or.kr", "KIPRIS Plus 에서 회원가입 → 'OpenAPI 활용신청'(특허·실용 공개·등록공보)"),
             ("datagokr", "공공데이터포털 인증키", "사업자 휴·폐업 상태·진위확인(국세청), 법인 상호·대표자·주소(금융위), "
                                                   "개인사업자 상호·주소 후보(국민연금 사업장)",
              "https://www.data.go.kr", "공공데이터포털에서 '국세청_사업자등록정보 진위확인 및 상태조회 서비스', "
                                       "'금융위원회_기업기본정보', '국민연금공단_국민연금 가입 사업장 내역'을 활용신청 → "
                                       "마이페이지의 일반 인증키(Decoding)"))

    def __init__(self, lib, parent=None):
        super().__init__(parent)
        from .ui import label
        from .keystore import _own_secret
        self.lib = lib
        self.setWindowTitle("인증키 설정")
        self.setMinimumWidth(600)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.addWidget(label("인증키 설정", "h2"))
        lay.addWidget(label("조회 기능을 쓰려면 각자 발급받은 인증키를 넣으세요 (무료). 키는 이 PC의 Windows 자격 증명 관리자에 "
                            "저장되고, 조회할 때 특허번호·사업자등록번호 등 필요한 값만 보냅니다. 키가 없어도 모든 칸을 직접 "
                            "입력해 계약서를 만들 수 있어요.", "sub", wrap=True))
        self.edits, self.results = {}, {}
        for name, title, desc, url, how in self.NAMES:
            lay.addWidget(label(title, "section"))
            lay.addWidget(label(f"{desc}<br><span style='color:#8B95A1'>발급: {how} — "
                                f"<a href='{url}'>{url.split('//')[1]}</a></span>", "faint", wrap=True))
            lay.itemAt(lay.count() - 1).widget().setOpenExternalLinks(True)
            row = QHBoxLayout()
            e = QLineEdit(_own_secret(lib, name) or "")
            e.setEchoMode(QLineEdit.Password)
            src = secret_source(lib, name)
            e.setPlaceholderText("환경변수의 키를 써요" if src == "환경변수" else "키를 붙여 넣으세요 — 비우면 직접 입력")
            row.addWidget(e, 1)
            test = QPushButton("키 확인")
            test.setObjectName("small")
            test.clicked.connect(lambda _=False, n=name: self._test(n))
            row.addWidget(test)
            lay.addLayout(row)
            res = label("", "faint", wrap=True)
            lay.addWidget(res)
            self.edits[name], self.results[name] = e, res
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("닫기")
        cancel.clicked.connect(self.reject)
        save = QPushButton("저장")
        save.setObjectName("primary")
        save.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(save)
        lay.addLayout(row)

    def _test(self, name: str):
        """넣은 키로 한 번 불러 본다 (저장 전에도)."""
        from .ui import Worker
        key = self.edits[name].text().strip() or get_secret(self.lib, name) or ""
        res = self.results[name]
        if not key:
            res.setText("키를 먼저 넣으세요.")
            return
        res.setText("확인 중…")
        w = Worker(lambda: check_key(name, key))
        self._worker = w
        w.done.connect(lambda msg: res.setText(msg))
        w.failed.connect(lambda msg: res.setText("! " + msg))
        w.start()

    def accept(self):
        for name, e in self.edits.items():
            set_secret(self.lib, name, e.text())
        super().accept()
