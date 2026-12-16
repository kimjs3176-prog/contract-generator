"""곁들이 화면 — 계약 대장, 만들기 전 미리보기, 특허 검색 탭, 법령 바로가기."""
from __future__ import annotations

import datetime as _dt
import re
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QBrush, QColor, QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame,
                               QHBoxLayout, QHeaderView, QLineEdit, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox,
                               QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import laws, ledger
from .contract import DEAD_STATUS, PatentRow, date_text
from .keystore import get_secret
from .ui import GREEN, WARN, Worker, label
from .xlsx import write_xlsx

ROW = 30


def _save_bytes(parent, path: str, data: bytes) -> bool:
    try:
        Path(path).write_bytes(data)
        return True
    except OSError as e:
        QMessageBox.warning(parent, "저장하지 못했어요",
                            f"{Path(path).name} 에 저장하지 못했어요.\n\n같은 파일이 엑셀에서 열려 있으면 닫고 다시 저장하세요.\n\n"
                            f"({e.strerror or e})")
        return False


def _ro_table(cols: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(cols))
    t.setHorizontalHeaderLabels(cols)
    t.verticalHeader().setVisible(False)
    t.verticalHeader().setDefaultSectionSize(ROW)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setWordWrap(False)
    return t


def _iso_text(iso: str) -> str:
    try:
        return date_text(_dt.date.fromisoformat(iso))
    except ValueError:
        return iso or ""


# ---------------------------------------------------------------- 계약 대장
class LedgerDialog(QDialog):
    """만든 계약 목록 — 실시기간이 곧 끝나는 계약을 가려 보고, 엑셀로 내보낸다."""
    COLS = ["상태", "만든 날", "계약번호", "상호", "특허", "실시기간", "총예정실시료", "파일"]

    def __init__(self, lib, parent=None, only_expiring: bool = False):
        super().__init__(parent)
        self.lib = lib
        self.setWindowTitle("계약 대장")
        self.resize(1040, 560)
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.find = QLineEdit()
        self.find.setPlaceholderText("상호·사업자등록번호·특허번호·발명의 명칭으로 찾기")
        self.find.setClearButtonEnabled(True)
        self.find.textChanged.connect(lambda *_: self.refresh())
        top.addWidget(self.find, 1)
        self.only = QCheckBox("곧 끝나는 계약만")
        self.only.setChecked(only_expiring)
        self.only.toggled.connect(lambda *_: self.refresh())
        top.addWidget(self.only)
        self.months = QSpinBox()
        self.months.setRange(1, 36)
        self.months.setValue(int(lib.config().get("ledger_months", 3) or 3))
        self.months.setSuffix("개월 안에 끝나면 알림")
        self.months.setToolTip("실시기간이 이 기간 안에 끝나는 계약을 '곧 끝남'으로 표시하고, 프로그램을 켤 때 알려 줘요")
        self.months.valueChanged.connect(self._months_changed)
        top.addWidget(self.months)
        lay.addLayout(top)
        self.table = _ro_table(self.COLS)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        h = self.table.horizontalHeader()
        for i in (0, 1, 2, 5, 6):
            h.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        self.table.setColumnWidth(3, 180)
        self.table.setColumnWidth(4, 260)
        h.setSectionResizeMode(7, QHeaderView.Stretch)
        self.table.doubleClicked.connect(lambda *_: self._open())
        lay.addWidget(self.table, 1)
        self.summary = label("", "faint", wrap=True)
        lay.addWidget(self.summary)
        row = QHBoxLayout()
        self.picked = None                              # (기록, 갱신인지) — 닫힌 뒤 '한 건 만들기'에 불러온다
        self.batch_path = ""                            # 갱신용 엑셀을 만들었으면 그 파일 — 닫힌 뒤 엑셀 일괄 탭에서 읽는다
        for text, fn, tip in (
                ("파일 열기", self._open, "만들어 둔 계약서 파일을 열어요 (줄을 두 번 눌러도 돼요)"),
                ("불러오기", lambda: self._pick(False), "이 계약의 내용을 '한 건 만들기'에 그대로 불러와요 — 고쳐서 다시 만들 때"),
                ("갱신 계약 만들기", lambda: self._pick(True),
                 "같은 내용에 실시 시작일만 이 계약이 끝난 다음 날로 바꿔 '한 건 만들기'에 불러와요"),
                ("갱신용 엑셀…", self._renew_xlsx,
                 "고른 계약(고르지 않으면 곧 끝나는 계약 모두)을 갱신 내용으로 엑셀 일괄 양식에 적어, [엑셀로 여러 건 만들기]에서 바로 읽어요"),
                ("선택한 줄 지우기", self._remove, "")):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        exp = QPushButton("엑셀로 내보내기…")
        exp.clicked.connect(self._export)
        more = QPushButton("백업·가져오기")
        more.setToolTip("대장은 이 PC에만 있어요 — 파일로 백업해 두거나, 다른 PC의 백업을 가져와 합쳐요")
        menu = QMenu(more)
        menu.addAction("대장 백업 파일 만들기…", self._backup)
        menu.addAction("백업 파일에서 가져오기…", self._restore)
        more.setMenu(menu)
        row.addWidget(more)
        close = QPushButton("닫기")
        close.clicked.connect(self.accept)
        row.addWidget(exp)
        row.addWidget(close)
        lay.addLayout(row)
        self.shown: list[dict] = []
        self.refresh()

    def _months_changed(self, v: int):
        self.lib.set_config(ledger_months=v)
        self.refresh()

    def refresh(self):
        records = ledger.load(self.lib)
        months = self.months.value()
        word = self.find.text().strip().lower()
        soon = {r["id"] for r in ledger.expiring(records, months)}
        self.shown = []
        for r in sorted(records, key=lambda r: (r.get("end") or "9999", r.get("company") or "")):
            if self.only.isChecked() and r.get("id") not in soon:
                continue
            hay = " ".join([r.get("company", ""), r.get("bizno", ""), re.sub(r"\D", "", r.get("bizno", "")), r.get("key", "")]
                           + (r.get("patents") or []) + (r.get("registers") or []) + (r.get("titles") or [])).lower()
            if word and word not in hay:
                continue
            self.shown.append(r)
        t = self.table
        t.setRowCount(0)
        for r in self.shown:
            st = ledger.state(r, records, months)
            n = len(r.get("patents") or [])
            pat = (r.get("patents") or [""])[0] + (f" 외 {n - 1}건" if n > 1 else "")
            vals = [st or "진행 중", _iso_text(r.get("made", "")), r.get("key", ""), r.get("company", ""), pat,
                    f"{_iso_text(r.get('start', ''))} ~ {_iso_text(r.get('end', ''))}",
                    f"{int(r.get('royalty') or 0):,}원", Path(r.get("file") or "").name]
            row = t.rowCount()
            t.insertRow(row)
            for c, v in enumerate(vals):
                cell = QTableWidgetItem(v)
                if c == 0:
                    cell.setForeground(QBrush(QColor(WARN if st.startswith("곧") else GREEN if not st else "#8B95A1")))
                if c == 4:
                    cell.setToolTip("\n".join(f"{a}  {b}" for a, b in zip(r.get("patents") or [], r.get("titles") or [])))
                if c == 7:
                    cell.setToolTip(r.get("file") or "")
                if c == 6:
                    cell.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                t.setItem(row, c, cell)
        self.summary.setText(
            f"계약 {len(records)}건 · {months}개월 안에 끝나는 계약 {len(soon)}건"
            + (f" · 보이는 줄 {len(self.shown)}건" if len(self.shown) != len(records) else "")
            + " — 계약서를 만들 때마다 자동으로 적혀요 (이 PC에만 남아요)." if records else
            "아직 적힌 계약이 없어요. 계약서를 만들면 여기에 자동으로 적혀요.")

    def _selected(self) -> list[dict]:
        return [self.shown[r] for r in sorted({i.row() for i in self.table.selectedIndexes()}) if r < len(self.shown)]

    def _open(self):
        sel = self._selected()
        if not sel:
            return
        f = sel[0].get("file") or ""
        if f and Path(f).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(f))
        else:
            QMessageBox.information(self, "파일이 없어요", f"파일을 찾지 못했어요 (옮겼거나 지웠을 수 있어요).\n\n{f or '(파일 위치 기록 없음)'}")

    def _pick(self, renew: bool):
        sel = self._selected()
        if not sel:
            QMessageBox.information(self, "계약 대장", "먼저 목록에서 계약을 고르세요.")
            return
        self.picked = (sel[0], renew)
        self.accept()

    def _renew_xlsx(self):
        """갱신할 계약을 엑셀 일괄 양식으로 — 실시 시작일은 앞 계약이 끝난 다음 날."""
        from .contract_batch import contracts_xlsx
        records = ledger.load(self.lib)
        sel = self._selected() or ledger.expiring(records, self.months.value())
        if not sel:
            QMessageBox.information(self, "갱신용 엑셀", "곧 끝나는 계약이 없어요. 갱신할 계약을 목록에서 고른 뒤 다시 누르세요.")
            return
        base = Path(self.lib.config().get("save_dir") or Path.home()) / f"갱신계약_{_dt.date.today():%Y%m%d}.xlsx"
        path, _ = QFileDialog.getSaveFileName(self, f"갱신용 엑셀 저장 ({len(sel)}건)", str(base), "엑셀 (*.xlsx)")
        if not path or not _save_bytes(self, path, contracts_xlsx(ledger.renewal_entries(sel))):
            return
        old = sum(1 for r in sel if not ledger.has_input(r))
        QMessageBox.information(
            self, "갱신용 엑셀", f"{len(sel)}건을 갱신 내용으로 적었어요 — 실시 시작일은 앞 계약이 끝난 다음 날이에요.\n"
            "[엑셀로 여러 건 만들기]에 바로 불러올게요. 수량·단가·기간을 고치려면 그 엑셀을 고쳐 다시 읽으세요."
            + (f"\n\n예전 버전에서 적힌 {old}건은 주소·제품 내용이 대장에 없어 빈칸이에요 — 엑셀에서 채워 주세요." if old else ""))
        self.batch_path = path
        self.accept()

    def _backup(self):
        if not ledger.load(self.lib):
            QMessageBox.information(self, "계약 대장", "백업할 계약이 없어요.")
            return
        base = Path(self.lib.config().get("save_dir") or Path.home()) / f"계약대장_백업_{_dt.date.today():%Y%m%d}.json"
        path, _ = QFileDialog.getSaveFileName(self, "대장 백업 파일 저장", str(base), "대장 백업 (*.json)")
        if path and _save_bytes(self, path, ledger.backup_bytes(self.lib)):
            self.summary.setText(f"백업했어요: {path} — 다른 PC에서는 [백업·가져오기 → 백업 파일에서 가져오기]로 합쳐요.")

    def _restore(self):
        path, _ = QFileDialog.getOpenFileName(self, "대장 백업 파일 고르기", str(Path.home()), "대장 백업 (*.json)")
        if not path:
            return
        try:
            added, skipped = ledger.restore(self.lib, Path(path).read_bytes())
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "가져오지 못했어요", str(e))
            return
        self.refresh()
        self.summary.setText(f"{added}건을 가져왔어요." + (f" 이미 있는 {skipped}건은 건너뛰었어요." if skipped else ""))

    def _remove(self):
        sel = self._selected()
        if not sel or QMessageBox.question(
                self, "대장에서 지우기", f"고른 {len(sel)}건을 대장에서 지울까요?\n(만들어 저장한 계약서 파일은 그대로예요)",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        ledger.remove(self.lib, [r["id"] for r in sel])
        self.refresh()

    def _export(self):
        records = self.shown if (self.only.isChecked() or self.find.text().strip()) else ledger.load(self.lib)
        if not records:
            QMessageBox.information(self, "계약 대장", "내보낼 계약이 없어요.")
            return
        base = Path(self.lib.config().get("save_dir") or Path.home()) / f"계약대장_{_dt.date.today():%Y%m%d}.xlsx"
        path, _ = QFileDialog.getSaveFileName(self, "계약 대장 저장", str(base), "엑셀 (*.xlsx)")
        if not path:
            return
        data = write_xlsx({"계약 대장": ledger.rows(records)},
                          {"계약 대장": [12, 10, 24, 15, 10, 28, 40, 12, 12, 10, 16, 28, 50]})
        if _save_bytes(self, path, data):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))


# ---------------------------------------------------------------- 특허 상세
def patent_detail_text(p) -> str:
    """특허 한 건(lookup.Patent)을 읽기 좋은 글로."""
    exp, exact = PatentRow(p.application_number, application_date=p.application_date).expiry()
    status = p.status or "알 수 없음"
    if p.status in DEAD_STATUS:
        status += f" — {DEAD_STATUS[p.status]}"
    lines = [("발명의 명칭", p.title or "-"), ("출원번호", p.application_number or "-"),
             ("등록번호", p.register_number or "(등록 전)"), ("등록상태", status),
             ("출원인·권리자", ", ".join(p.applicants) or "-"),
             ("출원일", date_text(p.application_date) if p.application_date else "-"),
             ("등록일", date_text(p.register_date) if getattr(p, "register_date", None) else "-"),
             ("존속기간 만료 예정", (date_text(exp) if exact else f"늦어도 {exp.year}년") + " (연장·소멸은 반영하지 않은 계산)"
              if exp else "-")]
    text = "\n".join(f"{k}: {v}" for k, v in lines)
    return text + "\n\n[요약]\n" + (p.abstract or "요약이 없어요 (번호로 조회한 특허는 요약을 받아오지 않아요).")


class PatentDetailDialog(QDialog):
    """검색한 특허 한 건을 한 화면으로 — 복사하거나 계약서에 넣는다."""

    def __init__(self, patent, parent=None):
        super().__init__(parent)
        self.setWindowTitle("특허 상세")
        self.resize(640, 520)
        self.add = False
        lay = QVBoxLayout(self)
        lay.addWidget(label(patent.title or patent.application_number, "h2", wrap=True))
        self.text = QPlainTextEdit(patent_detail_text(patent))
        self.text.setReadOnly(True)
        lay.addWidget(self.text, 1)
        row = QHBoxLayout()
        copy = QPushButton("복사")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self.text.toPlainText()))
        row.addWidget(copy)
        row.addStretch(1)
        add = QPushButton("계약서에 넣기")
        add.setObjectName("primary")
        add.clicked.connect(self._add)
        close = QPushButton("닫기")
        close.clicked.connect(self.reject)
        row.addWidget(add)
        row.addWidget(close)
        lay.addLayout(row)

    def _add(self):
        self.add = True
        self.accept()


# ---------------------------------------------------------------- 미리보기
class PreviewDialog(QDialog):
    """만들기 전에 계약서에 들어갈 값과 확인할 점을 한 화면으로."""

    def __init__(self, text: str, notes: list[str], parent=None, can_make: bool = True):
        super().__init__(parent)
        self.setWindowTitle("만들기 전 미리보기")
        self.resize(680, 620)
        lay = QVBoxLayout(self)
        if notes:
            lay.addWidget(label("확인할 점", "field"))
            warn = QPlainTextEdit("\n".join(f"· {n}" for n in notes))
            warn.setReadOnly(True)
            warn.setFixedHeight(min(190, 28 + 46 * len(notes)))   # 긴 글은 두 줄로 접힌다
            warn.setStyleSheet(f"color: {WARN};")
            lay.addWidget(warn)
            self.notes_box = warn
        else:
            ok = label("확인할 점이 없어요 — 서식의 자리를 모두 채울 수 있어요.", "sub")
            ok.setStyleSheet(f"color: {GREEN};")
            lay.addWidget(ok)
        lay.addWidget(label("계약서에 들어갈 값", "field"))
        self.box = QPlainTextEdit(text)
        self.box.setReadOnly(True)
        lay.addWidget(self.box, 1)
        row = QHBoxLayout()
        copy_btn = QPushButton("전체 복사")
        copy_btn.clicked.connect(lambda: (QApplication.clipboard().setText(
            ("확인할 점\n" + "\n".join(f"· {n}" for n in notes) + "\n\n" if notes else "") + text),
            copy_btn.setText("복사했어요")))
        row.addWidget(copy_btn)
        row.addStretch(1)
        close = QPushButton("닫기")
        close.clicked.connect(self.reject)
        row.addWidget(close)
        self.make_btn = QPushButton("이대로 만들기")
        self.make_btn.setObjectName("primary")
        self.make_btn.setEnabled(can_make)
        self.make_btn.clicked.connect(self.accept)
        row.addWidget(self.make_btn)
        lay.addLayout(row)


# ---------------------------------------------------------------- 법령 바로가기
class LawsDialog(QDialog):
    """특허·기술이전 법령을 국가법령정보센터의 현행 본문으로 연다."""

    def __init__(self, parent=None, opener=None):
        super().__init__(parent)
        self._open_url = opener or (lambda u: QDesktopServices.openUrl(QUrl(u)))
        self.setWindowTitle("특허 관련 법령 바로가기")
        self.resize(720, 560)
        lay = QVBoxLayout(self)
        lay.addWidget(label("법령이나 조문을 두 번 누르면 국가법령정보센터(law.go.kr)의 현행 본문이 브라우저에서 열려요.", "sub", wrap=True))
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["법령 · 조문", "내용"])
        self.tree.setColumnWidth(0, 430)
        self.tree.setRootIsDecorated(True)
        groups: dict[str, QTreeWidgetItem] = {}
        for group, name, desc, arts in laws.LAWS:
            g = groups.get(group)
            if g is None:
                g = groups[group] = QTreeWidgetItem(self.tree, [group, ""])
                g.setFlags(g.flags() & ~Qt.ItemIsSelectable)
                f = g.font(0)
                f.setBold(True)
                g.setFont(0, f)
            item = QTreeWidgetItem(g, [name, desc])
            item.setData(0, Qt.UserRole, laws.law_url(name))
            item.setToolTip(0, name)
            for art, title in arts:
                a = QTreeWidgetItem(item, [f"{art} ({title})", ""])
                a.setData(0, Qt.UserRole, laws.law_url(name, art))
        self.tree.expandAll()
        self.tree.itemDoubleClicked.connect(lambda it, _c: self._open(it))
        lay.addWidget(self.tree, 1)
        srow = QHBoxLayout()
        self.query = QLineEdit()
        self.query.setPlaceholderText("목록에 없는 법령은 정확한 이름으로 열기 (예: 국유재산법, 디자인보호법) — Enter")
        self.query.returnPressed.connect(self._search)
        find = QPushButton("이 이름의 법령 열기")
        find.clicked.connect(self._search)
        srow.addWidget(self.query, 1)
        srow.addWidget(find)
        lay.addLayout(srow)
        row = QHBoxLayout()
        row.addStretch(1)
        open_btn = QPushButton("고른 법령 열기")
        open_btn.setObjectName("primary")
        open_btn.clicked.connect(lambda: self._open(self.tree.currentItem()))
        close = QPushButton("닫기")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        row.addWidget(open_btn)
        lay.addLayout(row)

    def _open(self, item):
        url = item.data(0, Qt.UserRole) if item is not None else None
        if url:
            self._open_url(url)

    def _search(self):
        q = self.query.text().strip()
        if q:
            self._open_url(laws.law_url(q))


# ---------------------------------------------------------------- 특허 검색
class PatentSearchTab(QWidget):
    """계약서와 상관없이 특허만 찾아본다 — 번호(여러 건)나 낱말(발명의 명칭·출원인)로."""
    COLS = ["출원번호", "등록번호", "발명의 명칭", "상태", "출원인·권리자", "출원일", "존속기간 만료 예정"]
    MODES = ["자동 (번호면 번호 조회)", "전체", "발명의 명칭", "출원인"]

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.results = []                   # lookup.Patent
        self._query = None                  # (검색어, 분야, 쪽) — 더 보기
        self.total = 0
        self.workers = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 10, 0, 0)
        lay.setSpacing(8)
        card = QFrame()
        card.setObjectName("ccard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 12, 16, 12)
        cl.setSpacing(8)
        row = QHBoxLayout()
        self.query = QLineEdit()
        self.query.setPlaceholderText("출원번호·등록번호 (여러 건은 쉼표·띄어쓰기) 또는 검색어 — Enter")
        self.query.setClearButtonEnabled(True)
        self.query.returnPressed.connect(self.search)
        self.mode = QComboBox()
        self.mode.addItems(self.MODES)
        self.mode.setToolTip("자동: 번호 꼴이면 그 특허를 조회하고, 아니면 낱말로 찾아요")
        self.go = QPushButton("검색")
        self.go.setObjectName("soft")
        self.go.clicked.connect(self.search)
        clear = QPushButton("초기화")
        clear.setObjectName("soft")
        clear.clicked.connect(self.reset)
        row.addWidget(self.query, 1)
        row.addWidget(self.mode)
        row.addWidget(self.go)
        row.addWidget(clear)
        cl.addLayout(row)
        self.table = _ro_table(self.COLS)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.verticalHeader().setDefaultSectionSize(34)
        h = self.table.horizontalHeader()
        for i in (0, 1, 3, 5, 6):
            h.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setColumnWidth(4, 200)
        self.table.doubleClicked.connect(lambda ix: self._detail(ix.row()))
        self.table.setToolTip("줄을 두 번 누르면 요약·출원인·날짜를 한 화면으로 봐요")
        self.empty = label("", "faint", wrap=True)
        self.empty.setAlignment(Qt.AlignCenter)
        cl.addWidget(self.empty, 1)
        cl.addWidget(self.table, 1)
        lay.addWidget(card, 1)
        bar = QFrame()
        bar.setObjectName("actionBar")
        b = QHBoxLayout(bar)
        b.setContentsMargins(16, 6, 8, 6)
        self.status = label("", "sub")
        b.addWidget(self.status, 1)
        self.more = QPushButton("더 보기")
        self.more.clicked.connect(self._more)
        self.more.hide()
        b.addWidget(self.more)
        copy_btn = QPushButton("복사")
        copy_btn.setToolTip("고른 줄(안 골랐으면 전체)을 엑셀·한글에 붙여 넣을 수 있게 복사해요")
        copy_btn.clicked.connect(self._copy)
        b.addWidget(copy_btn)
        exp = QPushButton("엑셀로 저장…")
        exp.clicked.connect(self._export)
        b.addWidget(exp)
        self.add_btn = QPushButton("고른 특허를 계약서에 넣기")
        self.add_btn.setObjectName("primary")
        self.add_btn.setToolTip("고른 특허를 '한 건 만들기'의 계약 특허 표에 넣어요")
        self.add_btn.clicked.connect(self._add_to_contract)
        b.addWidget(self.add_btn)
        lay.addWidget(bar)
        self.apply_key_state()

    # -- 상태
    def _key(self) -> str:
        return get_secret(self.win.lib, "kipris") or ""

    def apply_key_state(self):
        has = bool(self._key())
        self.go.setEnabled(has)
        self._show()

    def reset(self):
        self.results, self._query, self.total = [], None, 0
        self.query.clear()
        self.mode.setCurrentIndex(0)
        self.status.setText("")
        self._show()
        self.query.setFocus()

    # -- 검색
    @staticmethod
    def number_tokens(text: str) -> list[str] | None:
        """모두 특허번호 꼴이면 번호 목록, 아니면 None (낱말 검색)."""
        toks = [t for t in re.split(r"[,;\s]+", text.strip()) if t]
        ok = toks and all(re.fullmatch(r"[\d\-]+", t) and len(re.sub(r"\D", "", t)) in (9, 10, 13) for t in toks)
        return toks if ok else None

    def search(self):
        from .lookup import LookupError, lookup_patent, search_patents
        key, text = self._key(), self.query.text().strip()
        if not key:
            QMessageBox.information(self, "특허 검색", "KIPRIS Plus 인증키가 있어야 검색할 수 있어요.\n위의 [인증키 설정…]에서 키를 넣으세요.")
            return
        if not text:
            self.status.setText("번호나 검색어를 넣으세요.")
            return
        nos = self.number_tokens(text) if self.mode.currentIndex() == 0 else None
        self.status.setText("찾는 중…")
        self.more.hide()
        if nos:
            def work():
                out, bad = [], []
                for no in dict.fromkeys(nos):
                    try:
                        out.append(lookup_patent(no, key))
                    except LookupError as e:
                        bad.append(f"{no}: {e}")
                return out, len(out), bad, None
        else:
            field = "전체" if self.mode.currentIndex() in (0, 1) else self.mode.currentText()

            def work():
                found, total = search_patents(text, key, field, 1)
                return found, total, [], (text, field, 1)
        self._start(work, replace=True)

    def _more(self):
        if not self._query:
            return
        from .lookup import search_patents
        text, field, page = self._query
        key = self._key()

        def work():
            found, total = search_patents(text, key, field, page + 1)
            return found, total, [], (text, field, page + 1)
        self.status.setText("더 찾는 중…")
        self._start(work, replace=False)

    def _start(self, work, replace: bool):
        self.go.setEnabled(False)
        self.more.setEnabled(False)
        w = Worker(work)
        self.workers.append(w)

        def done(res):
            self.go.setEnabled(True)
            self.more.setEnabled(True)
            self._done(res, replace)

        def fail(msg):
            self.go.setEnabled(True)
            self.more.setEnabled(True)
            self.status.setText("")
            QMessageBox.warning(self, "검색하지 못했어요", msg)
        w.done.connect(done)
        w.failed.connect(fail)
        w.start()

    def _done(self, res, replace: bool):
        found, total, bad, query = res
        have = set() if replace else {p.application_number for p in self.results}
        new = [p for p in found if p.application_number not in have]
        self.results = new if replace else self.results + new
        self._query, self.total = query, total
        self._show()
        if query:
            text = f"'{query[0]}' — 모두 {total:,}건 가운데 {len(self.results):,}건을 보여 줘요." if self.results else \
                f"'{query[0]}'(으)로 찾은 특허가 없어요."
            self.more.setVisible(bool(found) and len(self.results) < total)
        else:
            text = f"{len(self.results)}건을 조회했어요." if self.results else ""
            self.more.hide()
        if bad:
            text += ("  " if text else "") + "못 찾은 번호 — " + " / ".join(bad)
        self.status.setText(text)
        self.status.setToolTip("\n".join(bad))

    def _show(self):
        t = self.table
        t.setRowCount(0)
        for p in self.results:
            exp, exact = PatentRow(p.application_number, application_date=p.application_date).expiry()
            vals = [p.application_number, p.register_number, p.title, p.status, ", ".join(p.applicants),
                    date_text(p.application_date) if p.application_date else "",
                    date_text(exp) if exp and exact else ""]
            r = t.rowCount()
            t.insertRow(r)
            for c, v in enumerate(vals):
                cell = QTableWidgetItem(v)
                if c == 2:
                    cell.setToolTip(v + (f"\n\n{p.abstract[:600]}" if p.abstract else ""))
                if c == 3 and v:
                    cell.setForeground(QBrush(QColor(GREEN if v == "등록" else WARN)))
                if c == 4:
                    cell.setToolTip(v)
                if c == 6 and exp and exact:
                    cell.setToolTip("출원일 + 20년 (실용신안은 10년). 존속기간 연장·소멸은 반영하지 않은 예정일이에요.")
                    if exp < _dt.date.today():
                        cell.setForeground(QBrush(QColor(WARN)))
                t.setItem(r, c, cell)
        has = bool(self.results)
        t.setVisible(has)
        self.empty.setVisible(not has)
        self.empty.setText(
            "출원번호·등록번호나 검색어(발명의 명칭·출원인 등)를 넣고 [검색]을 누르세요.\n"
            "번호는 여러 건을 한꺼번에 넣을 수 있고, 찾은 특허는 고른 뒤 계약서에 바로 넣을 수 있어요." if self._key() else
            "KIPRIS Plus 인증키가 있어야 검색할 수 있어요. 위의 [인증키 설정…]에서 키를 넣으세요.")
        self.add_btn.setEnabled(has)

    def _detail(self, row: int):
        if not 0 <= row < len(self.results):
            return
        dlg = PatentDetailDialog(self.results[row], self)
        dlg.exec()
        if dlg.add:
            self.table.selectRow(row)
            self._add_to_contract()

    # -- 결과 쓰기
    def _picked(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        return [self.results[r] for r in rows if r < len(self.results)]

    def _rows(self, items) -> list[list[str]]:
        out = [list(self.COLS)]
        for p in items:
            exp, exact = PatentRow(p.application_number, application_date=p.application_date).expiry()
            out.append([p.application_number, p.register_number, p.title, p.status, ", ".join(p.applicants),
                        p.application_date.isoformat() if p.application_date else "",
                        exp.isoformat() if exp and exact else ""])
        return out

    def _copy(self):
        items = self._picked() or self.results
        if not items:
            return
        QApplication.clipboard().setText("\n".join("\t".join(r) for r in self._rows(items)))
        self.status.setText(f"{len(items)}건을 복사했어요 — 엑셀·한글에 붙여 넣으세요.")

    def _export(self):
        items = self._picked() or self.results
        if not items:
            QMessageBox.information(self, "특허 검색", "저장할 검색 결과가 없어요.")
            return
        base = Path(self.win.lib.config().get("save_dir") or Path.home()) / f"특허검색_{_dt.date.today():%Y%m%d}.xlsx"
        path, _ = QFileDialog.getSaveFileName(self, "검색 결과 저장", str(base), "엑셀 (*.xlsx)")
        if path and _save_bytes(self, path, write_xlsx({"특허": self._rows(items)}, {"특허": [18, 14, 50, 10, 30, 12, 16]})):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _add_to_contract(self):
        items = self._picked()
        if not items:
            QMessageBox.information(self, "특허 검색", "계약서에 넣을 특허 줄을 먼저 고르세요 (Ctrl·Shift 로 여러 줄).")
            return
        added, skipped = self.win.add_patents(items)
        msg = f"{added}건을 '한 건 만들기'의 계약 특허에 넣었어요." if added else ""
        if skipped:
            msg += ("  " if msg else "") + f"이미 표에 있는 {skipped}건은 건너뛰었어요."
        self.status.setText(msg)
        if added:
            self.win.tabs.setCurrentIndex(0)
