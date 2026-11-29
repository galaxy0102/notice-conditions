"""지자체 담당자 로그인. 세션 키는 st.session_state['officer_session']."""

from __future__ import annotations

import streamlit as st

from app import region_picker
from core import regions

SESSION_KEY = "officer_session"


def get() -> dict | None:
    row = st.session_state.get(SESSION_KEY)
    return row if isinstance(row, dict) and row.get("lawd_cd") else None


def parse(officer_id: str, jurisdiction_name: str, lawd_cd: str) -> dict | str:
    oid = (officer_id or "").strip()
    name = (jurisdiction_name or "").strip()
    code = "".join(c for c in (lawd_cd or "") if c.isdigit())
    if not oid:
        return "담당자 ID를 입력해 주세요."
    if len(code) != 5:
        return "법정동코드(LAWD_CD)는 숫자 5자리여야 합니다. 예: 11110"
    loc = regions.locate(code)
    if not name:
        if loc:
            name = " ".join(x for x in loc if x)
        else:
            return "관할 지자체명을 입력해 주세요."
    return {"officer_id": oid[:80], "jurisdiction_name": name[:80], "lawd_cd": code}


def _login(session: dict, apply_region: bool) -> None:
    st.session_state[SESSION_KEY] = session
    if apply_region:
        region_picker.select(session["lawd_cd"])


def render(container, *, key_prefix: str, apply_region: bool = True) -> dict | None:
    """로그인 폼. 성공 시 officer_session을 남기고, apply_region이면 지역 선택에 LAWD_CD를 넣는다."""
    box = container
    session = get()
    box.markdown("**지자체 담당자 로그인 / 관할 구청 선택**")
    if session:
        box.caption(f"{session['jurisdiction_name']} · LAWD_CD {session['lawd_cd']} · {session['officer_id']}")
        c1, c2 = box.columns(2)
        if c1.button("관할 변경", key=f"{key_prefix}-change", use_container_width=True):
            st.session_state.pop(SESSION_KEY, None)
            st.rerun()
        if c2.button("로그아웃", key=f"{key_prefix}-logout", use_container_width=True):
            st.session_state.pop(SESSION_KEY, None)
            st.rerun()
        return session

    officer_id = box.text_input("담당자 ID", key=f"{key_prefix}-id", placeholder="예: jongno-safety-01")
    jurisdiction = box.text_input(
        "관할 지자체명",
        key=f"{key_prefix}-name",
        value="서울특별시 종로구",
        placeholder="예: 서울특별시 종로구",
    )
    lawd = box.text_input(
        "법정동코드 (LAWD_CD)",
        key=f"{key_prefix}-lawd",
        value="11110",
        placeholder="예: 11110",
    )
    if box.button("로그인", key=f"{key_prefix}-login", type="primary"):
        parsed = parse(officer_id, jurisdiction, lawd)
        if isinstance(parsed, str):
            box.error(parsed)
        else:
            _login(parsed, apply_region)
            st.rerun()
    return None
