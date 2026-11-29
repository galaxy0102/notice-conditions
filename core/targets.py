"""안내 대상 좁히기, 발송 방법(문자·이메일), 발송용 CSV.

- 판정(core/evaluator.py)이 끝난 결과를 담당자가 더 좁힌다. 판정 상태를 바꾸지 않고, 대장을 다시 조회하지 않는다.
- 이 시스템에는 전화번호·이메일 주소가 없다. CSV의 '연락처' 칸은 비워 두고 담당자가 채운다.
- 파일을 만들 뿐 발송하지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from core import letters
from core.conditions import NoticeConditions
from core.evaluator import CANDIDATE, NEEDS_CHECK, REASON_TEXT, STATUS_LABEL

SMS, EMAIL = "SMS", "EMAIL"
METHOD_LABEL = {SMS: "문자", EMAIL: "이메일"}
SENDABLE = (CANDIDATE, NEEDS_CHECK)
PK = "mgmBldrgstPk"


@dataclass
class Filters:
    statuses: list[str] = field(default_factory=lambda: [CANDIDATE])
    reasons: list[str] = field(default_factory=list)  # 확인필요 사유. 비면 전부
    dongs: list[str] = field(default_factory=list)  # bjdongCd
    uses: list[str] = field(default_factory=list)  # 대장 주용도
    structures: list[str] = field(default_factory=list)  # 대장 주구조
    max_floors: int = 0  # 0 = 제한 없음
    min_area: float = 0.0
    max_area: float = 0.0
    exclude_collective: bool = False
    address: str = ""
    pins: set[str] | None = None  # 지도에서 고른 건물만


def column(df: pd.DataFrame, name: str) -> pd.Series:
    """열을 문자열로(없으면 빈 값)."""
    if name not in df.columns:
        return pd.Series("", index=df.index, dtype=str)
    return df[name].fillna("").astype(str).str.strip()


def apply(df: pd.DataFrame, f: Filters) -> pd.DataFrame:
    """조건에 맞는 안내 대상(지번주소 순). 값이 대장에 없는 건물은 그 수치 조건을 켜면 빠진다."""
    out = df[df["status"].isin([s for s in f.statuses if s in SENDABLE])]
    if f.reasons:  # 사유 필터는 확인필요 건물에만 건다(1차 후보는 사유가 없다)
        wanted = set(f.reasons)
        has = out["check_reasons"].map(lambda c: bool(wanted & set(c or [])))
        out = out[(out["status"] != NEEDS_CHECK) | has.astype(bool)]
    for name, values in (("bjdongCd", f.dongs), ("mainPurpsCdNm", f.uses), ("strctCdNm", f.structures)):
        if values:
            out = out[column(out, name).isin(values)]
    if f.max_floors:
        out = out[pd.to_numeric(out["grndFlrCnt"], errors="coerce") <= f.max_floors]
    if f.min_area:
        out = out[pd.to_numeric(out["totArea"], errors="coerce") >= f.min_area]
    if f.max_area:
        out = out[pd.to_numeric(out["totArea"], errors="coerce") <= f.max_area]
    if f.exclude_collective:
        out = out[column(out, "regstrGbCdNm") != "집합"]
    if f.address.strip():
        text = column(out, "platPlc") + " " + column(out, "newPlatPlc") + " " + column(out, "bldNm")
        out = out[text.str.contains(f.address.strip(), regex=False)]
    if f.pins is not None:
        out = out[column(out, PK).isin(f.pins)]
    return out.assign(_addr=column(out, "platPlc")).sort_values("_addr", kind="stable").drop(columns="_addr").reset_index(drop=True)


# ---------------------------------------------------------------- 발송 파일


def sendable_body(template: str, row: dict, notice: NoticeConditions | None, today: date) -> str:
    """받는 사람에게 갈 본문. 담당자용 '발송 전 담당자 검토' 줄은 뺀다(화면에서 확인을 받는다)."""
    text = letters.fill(template, row, notice, today)
    return "\n".join(line for line in text.splitlines() if "발송 전 담당자 검토" not in line).strip()


def _cell(v: str) -> str:
    """엑셀이 수식으로 실행하지 않게."""
    return "'" + v if v.startswith(("=", "+", "-", "@")) else v


def send_table(rows: pd.DataFrame, template: str, notice: NoticeConditions | None, today: date, method: str) -> pd.DataFrame:
    out = []
    for r in rows.to_dict("records"):
        body = sendable_body(template, r, notice, today)
        item = {
            "받는사람": letters.recipient(r),
            ("휴대전화번호" if method == SMS else "이메일주소"): "",
        }
        if method == EMAIL:
            program = (notice.program_name if notice else None) or "소규모 노후건축물 안전점검 지원"
            item["제목"] = f"「{program}」 신청 안내"
        item["본문"] = body
        if method == SMS:
            item["문자종류"] = letters.sms_kind(body)
            item["바이트"] = letters.sms_bytes(body)
        item |= {
            "지번주소": str(r.get("platPlc") or ""),
            "도로명주소": str(r.get("newPlatPlc") or ""),
            "판정상태": STATUS_LABEL.get(r.get("status"), r.get("status")),
            "확인필요사유": "; ".join(REASON_TEXT.get(c, c) for c in (r.get("check_reasons") or [])),
            "대장PK": str(r.get(PK) or ""),
        }
        out.append({k: _cell(v) if isinstance(v, str) else v for k, v in item.items()})
    return pd.DataFrame(out)


def send_csv(rows: pd.DataFrame, template: str, notice: NoticeConditions | None, today: date, method: str) -> bytes:
    return send_table(rows, template, notice, today, method).to_csv(index=False).encode("utf-8-sig")
