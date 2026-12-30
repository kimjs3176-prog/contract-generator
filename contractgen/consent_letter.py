"""공동특허의 공유자에게 보내는 '실시허락 동의 알림 및 회신 요청' 공문 (assets/letters 의 서식을 채운다).

권리자가 '국가 + 다른 권리자'인 특허마다, 공유자마다 공문 하나. 문서번호·시행일·결재는 전자결재에서 붙으므로 비워 둔다."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .contract import ContractInput, PatentRow, date_text, para_sub
from .hwpxio import HP, HwpxPackage, para_text, parse_xml, to_bytes
from .placeholders import PH
from .store import resource_path

HONORS = ("귀 대학", "귀 기관", "귀 사", "귀하")
CONTACT = (("phone", "전화"), ("fax", "팩스"), ("email", "이메일"))      # 공문 아래 담당자 연락처 (이 PC 설정에만 남긴다)
_COMPANY = re.compile(r"주식회사|유한회사|유한책임회사|합자회사|합명회사|농업회사법인|\(주\)|㈜|\(유\)|\b(Inc|Ltd|LLC|Corp|Co)\b", re.I)
_BODY = re.compile(r"(대학|연구원|연구소|공사|공단|재단|진흥원|협회|조합|센터|기술원|과학원|평가원|병원|청|[시군구도])$|재단법인|사단법인")


def split_holders(text: str) -> list[str]:
    """'대한민국(농촌진흥청장), 충남대학교 산학협력단' → 권리자 목록. 'Foo Co., Ltd.' 의 쉼표에서는 나누지 않는다."""
    parts = re.split(r"[;|\n、]|,(?!\s*(?:Inc|Ltd|LLC|Corp|Co)\b)", text or "", flags=re.I)
    return list(dict.fromkeys(p.strip() for p in parts if p.strip()))


def _is_state(name: str) -> bool:
    return bool(re.match(r"대한민국|(농촌진흥청|농림축산검역본부)", re.sub(r"\s", "", name)))


def co_owners(p: PatentRow) -> tuple[str, list[str]]:
    """(국가 권리자, 공유자들). 공동특허가 아니거나 국가가 권리자가 아니면 ('', [])."""
    names = split_holders(p.holder)
    state = next((n for n in names if _is_state(n)), "")
    others = [n for n in names if n != state]
    return (state, others) if state and others else ("", [])


def agency(state: str) -> str:
    """'대한민국(관리부서:농촌진흥청장)' → '농촌진흥청'."""
    m = re.search(r"\(([^()]*)\)", state)
    name = (m.group(1) if m else state).split(":")[-1].strip()
    return re.sub(r"장$", "", name) if name != "대한민국" else "국가"


def guess_recipient(owner: str) -> tuple[str, str]:
    """공유자 이름 → (수신, 부르는 말). 짐작이므로 화면에서 고칠 수 있게 한다."""
    m = re.match(r"(.*?대학교)", owner)
    if m:
        return f"{m.group(1)}총장", HONORS[0]
    if _COMPANY.search(owner):
        return f"{owner} 대표이사", HONORS[2]
    if _BODY.search(owner):
        return (owner if owner.endswith("장") else f"{owner}장"), HONORS[1]
    return owner, HONORS[3] if re.fullmatch(r"[가-힣]{2,4}", owner) else HONORS[1]


@dataclass
class Letter:
    data: ContractInput
    patent: PatentRow
    state: str
    owner: str
    to: str = ""
    honor: str = HONORS[1]
    state_share: str = ""        # 지분율 % (모르면 빈칸)
    owner_share: str = ""

    def problems(self) -> list[str]:
        """공문에 꼭 있어야 하는데 빠진 값."""
        d, p, out = self.data, self.patent, []
        if not (d.company.strip() and d.ceo.strip() and len(re.sub(r"\D", "", d.bizno)) == 10):
            out.append("실시권자의 상호·대표자·사업자등록번호를 입력하세요.")
        if d.end is None:
            out.append("실시 시작일과 기간을 입력하세요.")
        if not (p.title and (p.register_number or p.application_number)):
            out.append("특허의 번호와 발명의 명칭을 입력하세요.")
        if not self.to.strip():
            out.append(f"{self.owner}: 공문의 수신을 입력하세요.")
        return out

    @property
    def number(self) -> str:
        return self.patent.register_number or self.patent.application_number

    def values(self, contact: dict | None = None) -> dict[str, str]:
        d, p = self.data, self.patent
        right = "실용신안" if re.sub(r"\D", "", self.number)[:2] == "20" else "특허"
        reg = bool(p.register_number)
        m = re.match(r"\s*(대한민국)\s*(\(.*\))\s*$", self.state)
        honor = self.honor.strip()
        last = ord(honor[-1]) - 0xAC00 if honor else 0
        return {"수신": self.to.strip(), "기관": agency(self.state), "귀하": honor,
                "귀하와": honor + ("과" if 0 <= last < 11172 and last % 28 else "와"), "번호": self.number,
                "공동발명": f"공동 소유 {right}" if reg else "공동 출원 발명",
                "공동소유": f"공동소유 {right}" if reg else "공동소유출원 발명",
                "정보": f"{right} 정보" if reg else "출원 정보", "번호종류": "등록 번호" if reg else "출원 번호",
                "발명의명칭": p.title, "국가": m.group(1) if m else self.state, "국가기관장": m.group(2) if m else "",
                "국가지분율": self.state_share.strip(), "공유자": self.owner, "공유자지분율": self.owner_share.strip(),
                "상호": d.company, "대표자": d.ceo, "사업자등록번호": d.bizno, "시작일": date_text(d.start) if d.start else "",
                "종료일": date_text(d.end) if d.end else "", "기간": f"{d.years}년",
                **{label: ((contact or {}).get(key) or "").strip() for key, label in CONTACT}}

    @property
    def file_name(self) -> str:
        safe = re.sub(r'[\\/:*?"<>|\s]+', "_", f"{self.number}_{self.owner}").strip("_.")[:80]
        return f"동의요청공문_{safe}.hwpx"


def letters_for(data: ContractInput) -> list[Letter]:
    """이 계약의 공동특허마다·공유자마다 공문 하나. 국가 지분율은 제품에 적은 국가지분율(100%가 아니고 모두 같을 때)."""
    out = []
    for i, p in enumerate(data.patents, 1):
        state, owners = co_owners(p)
        rates = {x.gov_share for x in data.products if x.patent_no in (0, i)}
        rate = rates.pop() if len(rates) == 1 else 0
        known = 0 < rate < 100
        for o in owners:
            to, honor = guess_recipient(o)
            out.append(Letter(data, p, state, o, to, honor, f"{rate:g}" if known else "",
                              f"{round(100 - rate, 6):g}" if known and len(owners) == 1 else ""))
    return out


def template() -> Path:
    return next(resource_path("assets", "letters").glob("*.hwpx"))


def fill_letter(letter: Letter, contact: dict | None = None) -> bytes:
    pkg = HwpxPackage.open(template())
    vals, text = letter.values(contact), []
    for sp in pkg.section_paths():
        root = parse_xml(pkg.files[sp])
        for p in root.iter(f"{{{HP}}}p"):
            para_sub(p, PH, lambda m: vals[m.group(1)])
            text.append(para_text(p))
        pkg.files[sp] = to_bytes(root)
    pkg.files["Preview/PrvText.txt"] = "\n".join(text)[:1024].encode("utf-8")
    return pkg.to_bytes()
