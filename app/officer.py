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


def _full_name(sido: str, display: str) -> str:
    if not display or display == sido:
        return sido
    return f"{sido} {display}"


def _default_index(options: list[str], wanted: str, fallback: str | None = None) -> int:
    if wanted in options:
        return options.index(wanted)
    if fallback and fallback in options:
        return options.index(fallback)
    return 0


def render(container, *, key_prefix: str, apply_region: bool = True) -> dict | None:
    """로그인. 시·도·구·군 선택으로 LAWD_CD를 자동 지정하고 officer_session에 저장한다."""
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

    box.markdown("**관할 지자체명**")
    sidos = regions.list_sido()
    if not sidos:
        box.error("법정동코드 목록을 읽지 못했습니다.")
        return None
    sido = box.selectbox(
        "시·도",
        sidos,
        index=_default_index(sidos, "서울특별시"),
        key=f"{key_prefix}-sido",
    )
    items = regions.list_sigungu(sido)
    if not items:
        box.warning("이 시·도에 선택할 시·군·구가 없습니다.")
        return None
    displays = [d for _, d in items]
    display = box.selectbox(
        "시·군·구",
        displays,
        index=_default_index(displays, "종로구", displays[0]),
        key=f"{key_prefix}-sgg-{sido}",
    )
    lawd_cd = next(c for c, d in items if d == display)
    jurisdiction_name = _full_name(sido, display)
    box.info(f"💡 자동 적용된 관할 코드: {lawd_cd}")

    if box.button("로그인", key=f"{key_prefix}-login", type="primary"):
        parsed = parse(officer_id, jurisdiction_name, lawd_cd)
        if isinstance(parsed, str):
            box.error(parsed)
        else:
            _login(parsed, apply_region)
            st.rerun()
    return None
