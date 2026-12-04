"""2단계 '후보 건물': 탭 「조회 범위」(읍·면·동·공고·판정 설정, 동이 정해지면 접힘) → [건축물대장 조회]
→ 카드 「후보 건물」(판정 근거·현황 → 지도 → 선택한 건물 탭 → 목록 저장 → 건물 목록·내려받기 → [안내문 만들기])."""

from __future__ import annotations

import streamlit as st

from app import map_view, region_picker, sidebar, tab_region, ui
from app.state import Ctx


def _summary(ctx: Ctx) -> str:
    """접힌 조회 범위 카드 한 줄. 지역은 위 제목에 있으니 되풀이하지 않는다."""
    n = ctx.notice
    basis = f"'{n.program_name or n.notice_id}' 공고 기준" if n else "조례 기준" if ctx.ordinance else "법정 기준"
    return f"읍·면·동 {len(ctx.bjdong_cds)}곳 · {basis}"


def _scope_open(ss) -> bool:
    """조회 범위 탭. 동이 없으면 펼친다. 동이 있으면 접어 두고, 조회 뒤에도 접힌다."""
    reg = region_picker.current()
    has = bool(reg.ready and ss["queried"].get(reg.sigungu_cd))
    if not reg.ready or not reg.bjdong_cds:
        return True
    if has and not ss.get(tab_region.EDIT):
        return False
    return bool(ss.get("w3-scope-open", False))


def render() -> Ctx:
    ss = st.session_state
    reg = region_picker.current()
    has = bool(reg.ready and ss["queried"].get(reg.sigungu_cd))
    open_ = _scope_open(ss)

    def _fold() -> None:
        ss["w3-scope-open"] = False
        ss[tab_region.EDIT] = False

    def _unfold() -> None:
        ss["w3-scope-open"] = True
        ss[tab_region.EDIT] = True

    if open_:
        with ui.card("w3scope", "조회 범위", chevron=True, on_fold=_fold):
            ctx = sidebar.render(show=True)
    else:
        ctx = sidebar.render(show=False)
        ui.card("w3scope", "조회 범위", state="done", summary=_summary(ctx) if ctx else "지역을 고르세요",
                chevron=True, on_edit=_unfold)
    if ctx is not None and (open_ or not has):  # 조회 전에는 탭을 접어도 조회 버튼은 아래에 남긴다
        tab_region.query_controls(ctx)
    with ui.card("w3result", "후보 건물"):
        tab_region.banners(ctx)
        res, view = tab_region.results_head(ctx)
        map_view.render(ctx, res)  # 결과가 없어도 경계는 그린다(지도에서 동을 눌러 조회할 수 있게)
        if res is not None and not res.df.empty:
            tab_region.result_list(ctx, res, view)
        if has:  # 카드 맨 아래 오른쪽: 다음 단계로 넘어가는 버튼(왼쪽에 어디로 가는지 한 줄)
            with st.container(key="next-step", horizontal=True, horizontal_alignment="distribute",
                              vertical_alignment="center"):
                st.markdown('<p class="next-hint">다음 단계 <b>3 안내문</b> · 고른 건물에 보낼 안내문을 만듭니다</p>',
                            unsafe_allow_html=True)
                st.button("안내문 만들기", type="secondary" if open_ else "primary", key="to-letters",
                          icon=":material/arrow_forward:", icon_position="right",
                          on_click=lambda: ss.update(screen="letters"))
    return ctx
