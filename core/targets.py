"""안내 대상 좁히기, 발송 방법(문자·이메일), 발송용 CSV.

- 판정(core/evaluator.py)이 끝난 결과를 담당자가 더 좁힌다. 판정 상태를 바꾸지 않고, 대장을 다시 조회하지 않는다.
- 이 시스템에는 전화번호·이메일 주소가 없다. CSV의 '연락처' 칸은 비워 두고 담당자가 채운다.
- 파일을 만들 뿐 발송하지 않는다.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from core import letters
from core.conditions import NoticeConditions
from core.evaluator import CANDIDATE, NEEDS_CHECK, REASON_TEXT, label_of

SMS, EMAIL = "SMS", "EMAIL"
METHOD_LABEL = {SMS: "문자", EMAIL: "이메일"}
SENDABLE = (CANDIDATE, NEEDS_CHECK)
PK = "mgmBldrgstPk"


# 필터할 수 있는 열: 이름 → (대장 열, 종류). choice=값 고르기, number=범위, text=포함 글자
FIELDS: dict[str, tuple[str, str]] = {
    "읍·면·동": ("bjdongCd", "choice"),
    "주용도": ("mainPurpsCdNm", "choice"),
    "주구조": ("strctCdNm", "choice"),
    "대장 구분(일반·집합)": ("regstrGbCdNm", "choice"),
    "확인필요 사유": ("check_reasons", "choice"),
    "지상층수": ("grndFlrCnt", "number"),
    "연면적(㎡)": ("totArea", "number"),
    "경과연수": ("age_years", "number"),
    "지번주소": ("platPlc", "text"),
    "도로명주소": ("newPlatPlc", "text"),
    "건물명": ("bldNm", "text"),
}
BLANK = "(빈 값)"


@dataclass
class Rule:
    """열 하나의 필터. 비어 있으면 아무것도 거르지 않는다."""

    name: str  # FIELDS의 이름
    values: list[str] = field(default_factory=list)  # choice
    low: float | None = None  # number
    high: float | None = None
    text: str = ""  # text. 쉼표로 여러 개(하나라도 포함)
    exclude: bool = False  # True면 해당하는 건물을 뺀다


@dataclass
class Filters:
    statuses: list[str] = field(default_factory=lambda: [CANDIDATE])
    rules: list[Rule] = field(default_factory=list)  # 모두 만족해야 남는다
    pins: set[str] | None = None  # 지도에서 고른 건물만


def column(df: pd.DataFrame, name: str) -> pd.Series:
    """열을 문자열로(없으면 빈 값)."""
    if name not in df.columns:
        return pd.Series("", index=df.index, dtype=str)
    return df[name].fillna("").astype(str).str.strip()


def choice_values(df: pd.DataFrame, name: str) -> pd.Series:
    """건물별 값 목록(확인필요 사유는 여러 개일 수 있다)."""
    col = FIELDS[name][0]
    if col == "check_reasons":
        return df[col].map(lambda c: list(c or []) or [BLANK])
    return column(df, col).map(lambda v: [v or BLANK])


def counts(df: pd.DataFrame, name: str) -> dict[str, int]:
    """값 → 건수(많은 순)."""
    c = Counter(v for values in choice_values(df, name) for v in values)
    return dict(sorted(c.items(), key=lambda kv: (-kv[1], kv[0])))


def _match(df: pd.DataFrame, r: Rule) -> pd.Series | None:
    col, kind = FIELDS[r.name]
    if kind == "choice":
        if not r.values:
            return None
        wanted = set(r.values)
        return choice_values(df, r.name).map(lambda v: bool(wanted & set(v))).astype(bool)
    if kind == "number":
        if r.low is None and r.high is None:
            return None
        num = pd.to_numeric(df[col], errors="coerce") if col in df.columns else pd.Series(float("nan"), index=df.index)
        hit = num.notna()
        if r.low is not None:
            hit &= num >= r.low
        if r.high is not None:
            hit &= num <= r.high
        return hit
    words = [w.strip() for w in r.text.split(",") if w.strip()]
    if not words:
        return None
    text = column(df, col)
    return text.map(lambda t: any(w in t for w in words)).astype(bool)


def apply(df: pd.DataFrame, f: Filters) -> pd.DataFrame:
    """조건에 맞는 안내 대상(지번주소 순).

    숫자 조건에서 '이 값만 남기기'는 대장에 값이 없는 건물을 빼고, '빼기'는 남긴다.
    """
    out = df[df["status"].isin([s for s in f.statuses if s in SENDABLE])]
    for r in f.rules:
        hit = _match(out, r)
        if hit is not None:
            out = out[~hit if r.exclude else hit]
    if f.pins is not None:
        out = out[column(out, PK).isin(f.pins)]
    return out.assign(_addr=column(out, "platPlc")).sort_values("_addr", kind="stable").drop(columns="_addr").reset_index(drop=True)


# ---------------------------------------------------------------- 발송 파일


def sendable_body(template: str, row: dict, notice: NoticeConditions | None, today: date,
                  overrides: dict | None = None) -> str:
    """받는 사람에게 갈 본문. 담당자용 '발송 전 담당자 검토' 줄은 뺀다(화면에서 확인을 받는다)."""
    text = letters.fill(template, row, notice, today, overrides)
    return "\n".join(line for line in text.splitlines() if "발송 전 담당자 검토" not in line).strip()


def _cell(v: str) -> str:
    """엑셀이 수식으로 실행하지 않게."""
    return "'" + v if v.startswith(("=", "+", "-", "@")) else v


def send_table(rows: pd.DataFrame, template: str, notice: NoticeConditions | None, today: date, method: str,
               overrides: dict | None = None) -> pd.DataFrame:
    out = []
    for r in rows.to_dict("records"):
        body = sendable_body(template, r, notice, today, overrides)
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
            "판정상태": label_of(r),
            "확인필요사유": "; ".join(REASON_TEXT.get(c, c) for c in (r.get("check_reasons") or [])),
            "대장PK": str(r.get(PK) or ""),
        }
        out.append({k: _cell(v) if isinstance(v, str) else v for k, v in item.items()})
    return pd.DataFrame(out)


def send_csv(rows: pd.DataFrame, template: str, notice: NoticeConditions | None, today: date, method: str,
             overrides: dict | None = None) -> bytes:
    return send_table(rows, template, notice, today, method, overrides).to_csv(index=False).encode("utf-8-sig")
