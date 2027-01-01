"""곁들이 화면 — 만든 계약 목록, 거래처 목록, 만들기 전 미리보기, 특허 검색 탭, 법령 바로가기."""
from __future__ import annotations

import datetime as _dt
import re
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QBrush, QColor, QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame,
                               QHBoxLayout, QHeaderView, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton,
                               QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import laws, ledger, partners
from .contract import DEAD_STATUS, PatentRow, bizno_ok, date_text
from .keystore import get_secret
from .lookup import kipris_page
from .ui import BLUE_DARK, GREEN, WARN, Worker, label
from .xlsx import read_sheets, write_xlsx

ROW = 30
KIPRIS_TIP = "KIPRIS 누리집의 이 특허 화면(공보 원문)을 브라우저로 열어요. 아직 공개되지 않은 출원은 열리지 않아요"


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


# ---------------------------------------------------------------- 만든 계약 목록
class LedgerDialog(QDialog):
    """만든 계약 목록 — 파일을 열거나, 내용을 '한 건 만들기'에 다시 불러온다."""
    COLS = ["만든 날", "계약번호", "상호", "특허", "실시기간", "총예정실시료", "파일"]

    def __init__(self, lib, parent=None):
        super().__init__(parent)
        self.lib = lib
        self.setWindowTitle("만든 계약")
        self.resize(980, 520)
        lay = QVBoxLayout(self)
        self.find = QLineEdit()
        self.find.setPlaceholderText("상호·사업자등록번호·특허번호·발명의 명칭으로 찾기")
        self.find.setClearButtonEnabled(True)
        self.find.textChanged.connect(lambda *_: self.refresh())
        lay.addWidget(self.find)
        self.table = _ro_table(self.COLS)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        h = self.table.horizontalHeader()
        for i in (0, 1, 4, 5):
            h.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        self.table.setColumnWidth(2, 180)
        self.table.setColumnWidth(3, 260)
        h.setSectionResizeMode(6, QHeaderView.Stretch)
        self.table.doubleClicked.connect(lambda *_: self._open())
        lay.addWidget(self.table, 1)
        self.summary = label("", "faint", wrap=True)
        lay.addWidget(self.summary)
        row = QHBoxLayout()
        self.picked = None                              # 고른 기록 — 닫힌 뒤 '한 건 만들기'에 불러온다
        for text, fn, tip in (
                ("파일 열기", self._open, "만들어 둔 계약서 파일을 열어요 (줄을 두 번 눌러도 돼요)"),
                ("불러오기", self._pick, "이 계약의 내용을 '한 건 만들기'에 그대로 불러와요 — 고쳐서 다시 만들 때"),
                ("선택한 줄 지우기", self._remove, "")):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        exp = QPushButton("엑셀로 내보내기…")
        exp.clicked.connect(self._export)
        close = QPushButton("닫기")
        close.clicked.connect(self.accept)
        row.addWidget(exp)
        row.addWidget(close)
        lay.addLayout(row)
        self.shown: list[dict] = []
        self.refresh()

    def refresh(self):
        records = ledger.load(self.lib)
        word = self.find.text().strip().lower()
        self.shown = []
        for r in sorted(records, key=lambda r: (r.get("made") or "", r.get("company") or ""), reverse=True):   # 최근 것부터
            hay = " ".join([r.get("company", ""), r.get("bizno", ""), re.sub(r"\D", "", r.get("bizno", "")), r.get("key", "")]
                           + (r.get("patents") or []) + (r.get("registers") or []) + (r.get("titles") or [])).lower()
            if word and word not in hay:
                continue
            self.shown.append(r)
        t = self.table
        t.setRowCount(0)
        for r in self.shown:
            n = len(r.get("patents") or [])
            pat = (r.get("patents") or [""])[0] + (f" 외 {n - 1}건" if n > 1 else "")
            vals = [_iso_text(r.get("made", "")), r.get("key", ""), r.get("company", ""), pat,
                    f"{_iso_text(r.get('start', ''))} ~ {_iso_text(r.get('end', ''))}",
                    f"{int(r.get('royalty') or 0):,}원", Path(r.get("file") or "").name]
            row = t.rowCount()
            t.insertRow(row)
            for c, v in enumerate(vals):
                cell = QTableWidgetItem(v)
                if c == 3:
                    cell.setToolTip("\n".join(f"{a}  {b}" for a, b in zip(r.get("patents") or [], r.get("titles") or [])))
                if c == 6:
                    cell.setToolTip(r.get("file") or "")
                if c == 5:
                    cell.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                t.setItem(row, c, cell)
        self.summary.setText(
            f"최근 만든 계약 {len(records)}건"
            + (f" · 보이는 줄 {len(self.shown)}건" if len(self.shown) != len(records) else "")
            + f" — 계약서를 만들 때마다 자동으로 적혀요 (이 PC에만, 최근 {ledger.KEEP}건까지)." if records else
            "아직 만든 계약이 없어요. 계약서를 만들면 여기에 자동으로 적혀요.")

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

    def _pick(self):
        sel = self._selected()
        if not sel:
            QMessageBox.information(self, "만든 계약", "먼저 목록에서 계약을 고르세요.")
            return
        self.picked = sel[0]
        self.accept()

    def _remove(self):
        sel = self._selected()
        if not sel or QMessageBox.question(
                self, "목록에서 지우기", f"고른 {len(sel)}건을 목록에서 지울까요?\n(만들어 저장한 계약서 파일은 그대로예요)",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        ledger.remove(self.lib, [r["id"] for r in sel])
        self.refresh()

    def _export(self):
        records = self.shown if self.find.text().strip() else ledger.load(self.lib)
        if not records:
            QMessageBox.information(self, "만든 계약", "내보낼 계약이 없어요.")
            return
        base = Path(self.lib.config().get("save_dir") or Path.home()) / f"만든계약_{_dt.date.today():%Y%m%d}.xlsx"
        path, _ = QFileDialog.getSaveFileName(self, "만든 계약 목록 저장", str(base), "엑셀 (*.xlsx)")
        if not path:
            return
        data = write_xlsx({"만든 계약": ledger.rows(records)},
                          {"만든 계약": [12, 10, 24, 15, 10, 28, 40, 12, 12, 10, 16, 28, 50]})
        if _save_bytes(self, path, data):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))


# ---------------------------------------------------------------- 거래처 목록
class PartnerEditDialog(QDialog):
    """거래처 한 곳을 고치거나 새로 넣는다. 저장하면 닫힌다."""

    def __init__(self, lib, rec: dict | None = None, parent=None):
        super().__init__(parent)
        self.lib = lib
        rec = rec or {}
        self.old = rec.get("bizno") or ""
        self.setWindowTitle("거래처 고치기" if self.old else "거래처 추가")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        self.edits: dict[str, QLineEdit | QComboBox] = {}
        for key, name, hint in (("company", "상호 *", ""), ("bizno", "사업자등록번호 *", "000-00-00000"), ("ceo", "대표자", ""),
                                ("ceo_title", "대표자 직함", ""), ("address", "주소", ""),
                                ("start_date", "개업일자", "2019. 3. 5. (사업자등록증의 개업연월일)"),
                                ("phone", "연락처", "063-000-0000"), ("corp_no", "법인등록번호", "000000-0000000 (법인만)")):
            lay.addWidget(label(name, "field"))
            if key == "ceo_title":
                ed = QComboBox()
                ed.setEditable(True)
                ed.addItems(["대표이사", "대표", "공동대표이사"])
                ed.setCurrentText(rec.get(key) or ("" if self.old else "대표이사"))
            else:
                ed = QLineEdit(str((rec.get("ceo_verified") if key == "ceo" else "") or rec.get(key) or ""))
                ed.setPlaceholderText(hint)
                ed.setCursorPosition(0)
            self.edits[key] = ed
            lay.addWidget(ed)
        if rec.get("ceo_verified"):
            lay.addWidget(label("대표자가 국세청으로 확인된 거래처예요. 사업자등록번호·대표자·개업일자를 고치면 확인 표시가 없어져요.",
                                "faint", wrap=True))
        row = QHBoxLayout()
        row.addStretch(1)
        save = QPushButton("저장")
        save.setObjectName("primary")
        save.setDefault(True)
        save.clicked.connect(self._save)
        cancel = QPushButton("취소")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        row.addWidget(save)
        row.addWidget(cancel)
        lay.addLayout(row)

    def _save(self):
        v = {k: (e.currentText() if isinstance(e, QComboBox) else e.text()).strip() for k, e in self.edits.items()}
        no = v.pop("bizno")
        if len(re.sub(r"\D", "", no)) == 10 and no != self.old and not bizno_ok(no) and QMessageBox.question(
                self, "사업자등록번호 확인", "사업자등록번호의 검증번호가 맞지 않아요 — 잘못 친 숫자가 있을 수 있어요.\n그래도 저장할까요?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            partners.edit(self.lib, self.old, no, **v)
        except ValueError as e:
            QMessageBox.warning(self, "입력을 확인해 주세요", str(e))
            return
        except OSError as e:
            QMessageBox.warning(self, "저장하지 못했어요", f"거래처 기록을 저장하지 못했어요.\n\n({e.strerror or e})")
            return
        self.accept()


class PartnersDialog(QDialog):
    """거래처 목록 — 자동으로 쌓인 사업자 정보를 찾고, 고치고, 지우고, 엑셀로 주고받는다."""
    COLS = ["상호", "사업자등록번호", "대표자", "직함", "주소", "개업일자", "대표자 확인", "마지막 저장", "연락처"]

    def __init__(self, lib, parent=None):
        super().__init__(parent)
        self.lib = lib
        self.picked = None                              # 고른 기록 — 닫힌 뒤 '한 건 만들기'에 채운다
        self.shown: list[dict] = []
        self.setWindowTitle("거래처 목록")
        self.resize(1080, 560)
        lay = QVBoxLayout(self)
        self.find = QLineEdit()
        self.find.setPlaceholderText("상호·사업자등록번호·대표자·주소로 찾기")
        self.find.setClearButtonEnabled(True)
        self.find.textChanged.connect(lambda *_: self.refresh())
        lay.addWidget(self.find)
        self.table = _ro_table(self.COLS)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        h = self.table.horizontalHeader()
        for i in (1, 2, 3, 5, 6, 7, 8):
            h.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        self.table.setColumnWidth(0, 200)
        h.setSectionResizeMode(4, QHeaderView.Stretch)
        self.table.doubleClicked.connect(lambda *_: self._edit())
        lay.addWidget(self.table, 1)
        self.summary = label("", "faint", wrap=True)
        lay.addWidget(self.summary)
        row = QHBoxLayout()
        self.buttons: dict[str, QPushButton] = {}
        for text, fn, tip in (
                ("계약서에 넣기", self._pick, "고른 거래처를 '한 건 만들기'의 실시권자 칸에 채워요"),
                ("추가…", self._add, "거래처를 직접 넣어요"),
                ("고치기…", self._edit, "고른 거래처를 고쳐요 (줄을 두 번 눌러도 돼요)"),
                ("선택한 줄 지우기", self._remove, "여러 줄은 Ctrl·Shift 를 누른 채 골라요"),
                (None, None, ""),
                ("엑셀에서 가져오기…", self._import, "내보낸 엑셀(또는 같은 머리글의 표)을 이 목록에 합쳐요"),
                ("엑셀로 내보내기…", self._export, "찾기로 좁혔으면 보이는 줄만 내보내요"),
                ("닫기", self.accept, "")):
            if text is None:
                row.addStretch(1)
                continue
            b = QPushButton(text)
            b.setAutoDefault(False)                      # 찾기 칸에서 Enter 를 쳐도 단추가 눌리지 않게
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, f=fn: f())
            self.buttons[text] = b
            row.addWidget(b)
        lay.addLayout(row)
        self.table.itemSelectionChanged.connect(self._buttons)
        self.refresh()

    def refresh(self, select: str = ""):
        recs = partners.records(self.lib)
        word = self.find.text().strip().lower()
        num = re.sub(r"[\s-]", "", word)
        self.shown = [r for r in recs if not word
                      or word in " ".join(str(r.get(k) or "") for k in ("company", "bizno", "ceo", "ceo_verified", "address", "phone")).lower()
                      or (num.isdigit() and num in re.sub(r"\D", "", r["bizno"]))]
        t = self.table
        t.setRowCount(0)
        for row, r in enumerate(self.shown):
            t.insertRow(row)
            seen = r.get("verified") or ""
            for c, v in enumerate([r.get("company"), r["bizno"], r.get("ceo_verified") or r.get("ceo"), r.get("ceo_title"),
                                   r.get("address"), r.get("start_date"), f"✔ {_iso_text(seen)}" if seen else "",
                                   _iso_text(r.get("updated") or ""), r.get("phone")]):
                cell = QTableWidgetItem(str(v or ""))
                if c in (0, 4):
                    cell.setToolTip(str(v or ""))
                if c == 6 and seen:
                    cell.setForeground(QBrush(QColor(GREEN)))
                    cell.setToolTip("국세청 진위확인으로 확인한 현행 대표자예요")
                t.setItem(row, c, cell)
            if select and r["bizno"] == select:
                t.selectRow(row)
        self.summary.setText(
            f"거래처 {len(recs)}곳" + (f" · 보이는 줄 {len(self.shown)}곳" if len(self.shown) != len(recs) else "")
            + " — 계약서를 만들거나 사업자를 조회·진위확인하면 자동으로 쌓여요 (이 PC에만)." if recs else
            "아직 거래처가 없어요. 계약서를 만들거나 사업자를 조회하면 자동으로 쌓이고, [추가…]로 직접 넣을 수도 있어요.")
        self._buttons()

    def _selected(self) -> list[dict]:
        return [self.shown[r] for r in sorted({i.row() for i in self.table.selectedIndexes()}) if r < len(self.shown)]

    def _buttons(self):
        n = len(self._selected())
        self.buttons["계약서에 넣기"].setEnabled(n == 1)
        self.buttons["고치기…"].setEnabled(n == 1)
        self.buttons["선택한 줄 지우기"].setEnabled(n > 0)
        self.buttons["엑셀로 내보내기…"].setEnabled(bool(self.shown))

    def _pick(self):
        sel = self._selected()
        if len(sel) == 1:
            self.picked = sel[0]
            self.accept()

    def _add(self):
        self._edit_dialog(None)

    def _edit(self):
        sel = self._selected()
        if len(sel) == 1:
            self._edit_dialog(sel[0])

    def _edit_dialog(self, rec: dict | None):
        dlg = PartnerEditDialog(self.lib, rec, self)
        if dlg.exec() == QDialog.Accepted:
            d = re.sub(r"\D", "", dlg.edits["bizno"].text())
            self.refresh(select=f"{d[:3]}-{d[3:5]}-{d[5:]}")

    def _remove(self):
        sel = self._selected()
        if not sel:
            return
        names = ", ".join(r.get("company") or r["bizno"] for r in sel[:3]) + (f" 외 {len(sel) - 3}곳" if len(sel) > 3 else "")
        if QMessageBox.question(self, "거래처 지우기", f"{names}\n\n고른 {len(sel)}곳을 목록에서 지울까요? 되돌릴 수 없어요.\n"
                                "(만든 계약서와 '만든 계약' 목록은 그대로예요)",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            partners.forget(self.lib, *(r["bizno"] for r in sel))
        except OSError as e:
            QMessageBox.warning(self, "지우지 못했어요", f"거래처 기록을 저장하지 못했어요.\n\n({e.strerror or e})")
        self.refresh()

    def _export(self):
        if not self.shown:
            return
        base = Path(self.lib.config().get("save_dir") or Path.home()) / f"거래처목록_{_dt.date.today():%Y%m%d}.xlsx"
        path, _ = QFileDialog.getSaveFileName(self, "거래처 목록 저장", str(base), "엑셀 (*.xlsx)")
        if path and _save_bytes(self, path, write_xlsx({"거래처": partners.rows(self.shown)},
                                                       {"거래처": [26, 16, 12, 13, 50, 14, 14, 14]})):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _import(self):
        start = self.lib.config().get("save_dir") or str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self, "거래처 엑셀 고르기", start, "엑셀 (*.xlsx)")
        if not path:
            return
        try:
            sheets = read_sheets(Path(path).read_bytes())
            table = next((r for name, r in sheets if name.strip() == "거래처"), sheets[0][1] if sheets else [])
            new, changed, notes = partners.import_rows(self.lib, table)
        except Exception as e:  # noqa: BLE001 — 깨진 파일·열린 파일 등
            QMessageBox.warning(self, "가져오지 못했어요", str(e))
            return
        self.find.clear()
        self.refresh()
        more = f"\n· … 외 {len(notes) - 12}가지" if len(notes) > 12 else ""
        QMessageBox.information(self, "거래처 가져오기", f"새로 {new}곳을 넣고, 있던 {changed}곳을 고쳤어요."
                                + ("\n\n확인할 점\n· " + "\n· ".join(notes[:12]) + more if notes else ""))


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


def open_kipris(parent, patent) -> None:
    """KIPRIS 누리집의 특허 상세 화면(공보 원문)을 브라우저로 연다."""
    url = kipris_page(patent.application_number)
    if not url:
        QMessageBox.information(parent, "KIPRIS 원문", "출원번호가 없어 KIPRIS 원문을 열 수 없어요.")
    elif not QDesktopServices.openUrl(QUrl(url)):
        QMessageBox.warning(parent, "브라우저를 열지 못했어요", f"아래 주소를 브라우저에 넣어 주세요.\n\n{url}")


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
        self.kipris_btn = QPushButton("KIPRIS 원문 보기")
        self.kipris_btn.setToolTip(KIPRIS_TIP)
        self.kipris_btn.clicked.connect(lambda: open_kipris(self, patent))
        row.addWidget(self.kipris_btn)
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
LIVE_TEXT = "등록 특허만"
LIVE_TIP = "KIPRIS 등록상태가 '등록'인 것만 찾아요 (소멸·거절·취하·출원 중 공개 특허는 빼요)"


class PatentPickDialog(QDialog):
    """발명의 명칭으로 찾은 특허 가운데 계약서에 넣을 것을 고른다 → picked (lookup.Patent 목록)."""
    COLS = ["출원번호", "등록번호", "발명의 명칭", "상태", "출원인·권리자", "출원일"]

    def __init__(self, text: str, found: list, total: int, key: str, parent=None):
        super().__init__(parent)
        self.text, self.key, self.total = text, key, total
        self.results, self.picked, self.page, self.workers = [], [], 1, []
        self.setWindowTitle("발명의 명칭으로 찾기")
        self.resize(980, 480)
        lay = QVBoxLayout(self)
        self.info = label("", "sub", wrap=True)
        lay.addWidget(self.info)
        self.table = _ro_table(self.COLS)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        h = self.table.horizontalHeader()
        for i in (0, 1, 3, 5):
            h.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setColumnWidth(4, 200)
        self.table.itemSelectionChanged.connect(lambda: self.ok.setEnabled(bool(self._rows())))
        self.table.doubleClicked.connect(lambda _ix: self._take())
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.more = QPushButton("더 보기")
        self.more.clicked.connect(self._more)
        self.live = QCheckBox(LIVE_TEXT)
        self.live.setToolTip(LIVE_TIP)
        self.live.toggled.connect(lambda: self._fetch(1))
        row.addWidget(self.live)
        row.addWidget(self.more)
        row.addStretch(1)
        close = QPushButton("닫기")
        close.clicked.connect(self.reject)
        row.addWidget(close)
        self.ok = QPushButton("고른 특허 넣기")
        self.ok.setObjectName("primary")
        self.ok.setEnabled(False)
        self.ok.clicked.connect(self._take)
        row.addWidget(self.ok)
        lay.addLayout(row)
        for b in (self.more, close, self.ok):
            b.setAutoDefault(False)
        self._append(found)

    def _append(self, found: list):
        have = {p.application_number for p in self.results}
        for p in found:
            if p.application_number in have:
                continue
            self.results.append(p)
            r = self.table.rowCount()
            self.table.insertRow(r)
            for c, v in enumerate([p.application_number, p.register_number, p.title, p.status, ", ".join(p.applicants),
                                   date_text(p.application_date) if p.application_date else ""]):
                cell = QTableWidgetItem(v)
                cell.setToolTip(v)
                if c == 3 and v:
                    cell.setForeground(QBrush(QColor(GREEN if v == "등록" else WARN)))
                self.table.setItem(r, c, cell)
        self.more.setVisible(bool(found) and len(self.results) < self.total)
        self.info.setText(f"'{self.text}' — 모두 {self.total:,}건 가운데 {len(self.results):,}건. 넣을 줄을 두 번 누르거나, "
                          "Ctrl·Shift 로 여러 줄을 골라 [고른 특허 넣기]를 누르세요.")

    def _more(self):
        self._fetch(self.page + 1)

    def _fetch(self, page: int):
        """page 쪽을 더 가져온다. 1 이면 처음부터 다시 ('등록 특허만'을 바꿨을 때)."""
        from .lookup import search_title
        live = self.live.isChecked()
        self.more.setEnabled(False)
        self.live.setEnabled(False)
        w = Worker(lambda: search_title(self.text, self.key, page, live=live))
        self.workers.append(w)

        def done(res):
            self.more.setEnabled(True)
            self.live.setEnabled(True)
            self.page, self.total = page, res[1]
            if page == 1:
                self.results = []
                self.table.setRowCount(0)
            self._append(res[0])

        def fail(msg):
            self.more.setEnabled(True)
            self.live.setEnabled(True)
            if page == 1:                      # 목록은 그대로 두니 표시도 되돌린다
                self.live.blockSignals(True)
                self.live.setChecked(not live)
                self.live.blockSignals(False)
            QMessageBox.warning(self, "더 찾지 못했어요", msg)
        w.done.connect(done)
        w.failed.connect(fail)
        w.start()

    def done(self, code):                       # 더 찾는 중에 닫아도 스레드가 끝난 뒤 사라지게
        for w in self.workers:
            w.wait()
        super().done(code)

    def _rows(self) -> list[int]:
        return sorted({i.row() for i in self.table.selectedIndexes()})

    def _take(self):
        self.picked = [self.results[r] for r in self._rows()]
        if self.picked:
            self.accept()


class PatentSearchTab(QWidget):
    """계약서와 상관없이 특허만 찾아본다 — 번호(여러 건)나 낱말(발명의 명칭·출원인)로."""
    COLS = ["출원번호", "등록번호", "발명의 명칭", "상태", "출원인·권리자", "출원일", "존속기간 만료 예정"]
    LINK = len(COLS)                       # 화면에만 있는 '상세보기' 칸 (복사·엑셀에는 넣지 않는다)
    MODES = ["자동 (번호면 번호 조회)", "전체", "발명의 명칭", "출원인"]

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.results = []                   # lookup.Patent
        self._busy = False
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
        self.live = QCheckBox(LIVE_TEXT)
        self.live.setToolTip(LIVE_TIP + ". 번호로 조회할 때는 쓰지 않아요")
        self.live.toggled.connect(lambda: self._query and self.search())     # 낱말로 찾아 둔 결과가 있으면 바로 다시
        row.addWidget(self.live)
        row.addWidget(self.go)
        row.addWidget(clear)
        cl.addLayout(row)
        self.table = _ro_table(self.COLS + ["KIPRIS 원문"])
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.verticalHeader().setDefaultSectionSize(34)
        h = self.table.horizontalHeader()
        for i in (0, 1, 3, 5, 6, self.LINK):
            h.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setColumnWidth(4, 200)
        self.table.doubleClicked.connect(lambda ix: ix.column() != self.LINK and self._detail(ix.row()))
        self.table.cellClicked.connect(self._cell_clicked)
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
        if self._busy:                      # 찾는 중에 또 누르면 두 결과가 뒤섞인다
            return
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

            live = self.live.isChecked()

            def work():
                found, total = search_patents(text, key, field, 1, live=live)
                return found, total, [], (text, field, 1, live)
        self._start(work, replace=True)

    def _more(self):
        if not self._query:
            return
        from .lookup import search_patents
        text, field, page, live = self._query
        key = self._key()

        def work():
            found, total = search_patents(text, key, field, page + 1, live=live)
            return found, total, [], (text, field, page + 1, live)
        self.status.setText("더 찾는 중…")
        self._start(work, replace=False)

    def _start(self, work, replace: bool):
        self._busy = True
        for x in (self.go, self.more, self.live):
            x.setEnabled(False)
        w = Worker(work)
        self.workers.append(w)

        def idle():
            self._busy = False
            for x in (self.go, self.more, self.live):
                x.setEnabled(True)

        def done(res):
            idle()
            self._done(res, replace)

        def fail(msg):
            idle()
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
            link = QTableWidgetItem("상세보기")
            link.setTextAlignment(Qt.AlignCenter)
            link.setForeground(QBrush(QColor(BLUE_DARK)))
            font = link.font()
            font.setUnderline(True)
            link.setFont(font)
            link.setToolTip(KIPRIS_TIP)
            t.setItem(r, self.LINK, link)
        has = bool(self.results)
        t.setVisible(has)
        self.empty.setVisible(not has)
        self.empty.setText(
            "출원번호·등록번호나 검색어(발명의 명칭·출원인 등)를 넣고 [검색]을 누르세요.\n"
            "번호는 여러 건을 한꺼번에 넣을 수 있고, 찾은 특허는 고른 뒤 계약서에 바로 넣을 수 있어요." if self._key() else
            "KIPRIS Plus 인증키가 있어야 검색할 수 있어요. 위의 [인증키 설정…]에서 키를 넣으세요.")
        self.add_btn.setEnabled(has)

    def _cell_clicked(self, row: int, col: int):
        if col == self.LINK and 0 <= row < len(self.results):
            open_kipris(self, self.results[row])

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


class LettersDialog(QDialog):
    """공동특허 동의요청 공문: 공유자마다 한 줄. 수신·부르는 말·지분율을 고치고 고른 것만 만든다."""

    COLS = ["특허", "공유자", "수신", "부르는 말", "국가 지분%", "공유자 지분%"]

    def __init__(self, lib, letters, parent=None):
        from .consent_letter import CONTACT, HONORS
        super().__init__(parent)
        self.lib, self.letters = lib, letters
        self.setWindowTitle("공동특허 동의요청 공문")
        self.resize(940, 420)
        lay = QVBoxLayout(self)
        lay.addWidget(label("공유자에게 보낼 '실시허락 동의 알림 및 회신 요청' 공문이에요. 수신과 지분율을 확인하고 고치세요. "
                            "문서번호·시행일·결재는 비워 두니 전자결재에서 넣으세요.", "sub", wrap=True))
        t = self.table = QTableWidget(len(letters), len(self.COLS))
        t.setHorizontalHeaderLabels(self.COLS)
        t.verticalHeader().setVisible(False)
        t.verticalHeader().setDefaultSectionSize(36)
        for c, w in enumerate((190, 190, 210, 100, 90, 100)):
            t.setColumnWidth(c, w)
        t.horizontalHeader().setStretchLastSection(True)
        for r, x in enumerate(letters):
            for c, v in enumerate((x.number, x.owner, x.to, x.honor, x.state_share, x.owner_share)):
                it = QTableWidgetItem(v)
                if c == 0:
                    it.setFlags((it.flags() | Qt.ItemIsUserCheckable) & ~Qt.ItemIsEditable)
                    it.setCheckState(Qt.Checked)
                    it.setToolTip(x.patent.title)
                if c == 1:
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                t.setItem(r, c, it)
            box = QComboBox()
            box.addItems(HONORS)
            box.setCurrentText(x.honor)
            t.setCellWidget(r, 3, box)
        t.itemChanged.connect(self._changed)
        lay.addWidget(t, 1)
        if any(not x.state_share for x in letters):
            lay.addWidget(label("지분율은 제품 표의 '국가지분%'에서 가져와요. 100%이거나 제품마다 다르면 비워 두니 직접 적으세요. "
                                "계약서의 실시료에도 쓰이는 값이니 제품 표도 확인하세요.", "faint", wrap=True))
        row = QHBoxLayout()
        row.addWidget(label("담당자 (공문 아래에 들어가고 이 PC에 기억해요)", "field"))
        saved = lib.config().get("letter_contact") or {}
        self.contact = {}
        for key, name in CONTACT:
            ed = self.contact[key] = QLineEdit(saved.get(key, ""))
            ed.setPlaceholderText(name)
            row.addWidget(ed, 2 if key == "email" else 1)
        lay.addLayout(row)
        btns = QHBoxLayout()
        btns.addStretch(1)
        close = QPushButton("닫기")
        close.clicked.connect(self.reject)
        self.make_btn = QPushButton("공문 만들기")
        self.make_btn.setObjectName("primary")
        self.make_btn.clicked.connect(self._make)
        btns.addWidget(close)
        btns.addWidget(self.make_btn)
        lay.addLayout(btns)

    def _changed(self, it) -> None:
        """국가 지분을 적으면 공유자가 하나뿐인 특허는 나머지를 채운다."""
        from .contract import parse_percent
        r = it.row()
        if it.column() != 4 or sum(x.patent is self.letters[r].patent for x in self.letters) != 1:
            return
        v = parse_percent(it.text())
        if v and v < 100:
            self.table.item(r, 5).setText(f"{round(100 - v, 6):g}")

    def chosen(self) -> list:
        """고른 줄의 공문 (화면에서 고친 값으로)."""
        from dataclasses import replace
        t, out = self.table, []
        for r, x in enumerate(self.letters):
            if t.item(r, 0).checkState() == Qt.Checked:
                out.append(replace(x, to=t.item(r, 2).text().strip(), honor=t.cellWidget(r, 3).currentText(),
                                   state_share=t.item(r, 4).text().strip().rstrip("%"),
                                   owner_share=t.item(r, 5).text().strip().rstrip("%")))
        return out

    def _make(self) -> None:
        from .consent_letter import fill_letter
        from .contract import parse_percent
        from .contract_batch import _write_unique
        picked = self.chosen()
        problems = [m for x in picked for m in x.problems()]
        problems += [f"{x.owner}: 지분율 '{s}'은(는) 0보다 크고 100 이하인 숫자로 적으세요." for x in picked
                     for s in (x.state_share, x.owner_share) if s and not parse_percent(s)]
        if not picked:
            problems = ["만들 공문을 하나 이상 고르세요."]
        if problems:
            QMessageBox.warning(self, "입력을 확인해 주세요", "\n".join(dict.fromkeys(problems)))
            return
        if any(not x.state_share or not x.owner_share for x in picked) and QMessageBox.question(
                self, "지분율이 비어 있어요", "지분율을 빈칸으로 두고 만들까요?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        out = QFileDialog.getExistingDirectory(self, "공문을 저장할 폴더", self.lib.config().get("save_dir") or str(Path.home()))
        if not out:
            return
        contact = {k: e.text().strip() for k, e in self.contact.items()}
        self.lib.set_config(letter_contact=contact, save_dir=out)
        made = []
        try:
            for x in picked:
                made.append(_write_unique(Path(out) / x.file_name, fill_letter(x, contact)).name)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "공문을 만들지 못했어요", f"{e}" + ("\n\n만든 공문:\n" + "\n".join(made) if made else ""))
            return
        QMessageBox.information(self, f"공문 {len(made)}건을 만들었어요", "\n".join(made) +
                                "\n\n수신·지분율을 한 번 더 확인하고, 문서번호·시행일·결재는 전자결재에서 넣으세요.")
        QDesktopServices.openUrl(QUrl.fromLocalFile(out))
        self.accept()
