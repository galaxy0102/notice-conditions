"""일반인용: 경로 1 '내 건물 확인하기' / 경로 2 '내 지역 지원 사업 찾기'. 가운데 760px 열에 단계 카드(app/ui.card)를 쌓는다.

상태는 general.* 키(app/state.py 계약). 경로 1은 my_building.py, 경로 2는 support.py, 저장한 결과 보기는 'result'.
"""

from __future__ import annotations

import streamlit as st

from app import motion
from app.general import my_building, result, support

STEP = "general.step"  # None(셸 C2로) | 'my_building' | 'support' | 'result'(저장된 작업에서 불러온 결과)
LOADED = "general.loaded"  # 불러온 saved_works payload


def _go(step: str | None) -> None:
    st.session_state[STEP] = step


def render() -> None:
    step = st.session_state.get(STEP)
    if step not in ("my_building", "support", "result"):  # 경로는 셸 G0 모달에서 고른다
        st.session_state["shared.mode"] = None
        st.rerun()
    if step == "result" and not st.session_state.get(LOADED):
        _go(None)
        st.rerun()
    with st.container(key="gpage"), motion.view(step, scope="general"):  # 경로를 바꾸면 셸과 같은 문법으로 들어온다
        if step == "my_building":
            my_building.render()
        elif step == "support":
            support.render()
        else:
            res, notice, sources = result.from_payload(st.session_state[LOADED])
            st.button("뒤로", key="step-back-loaded", icon=":material/arrow_back:", type="tertiary",
                      on_click=lambda: st.session_state.update({"shared.mode": None}))
            st.subheader("저장한 확인 결과")
            result.render(res, notice, sources, key="g-loaded")
