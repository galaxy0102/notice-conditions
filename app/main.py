"""소규모 노후건축물 안전점검 지원 대상 선별 — Streamlit 앱.

진입·허브 셸(app/entry_shell.py, 늘 맨 위 같은 컴포넌트): 랜딩·인증(C1) → 용도 허브·저장된 이전 작업(C2) → 시작 모달(G0/W0).
본 작업 화면에서는 같은 셸이 헤더 한 줄로 남는다(제목을 누르면 C2). 그 아래: 일반인용(app/general/) | 실무용 | 전체 관리(app/saved_view.py).
실무용 처음 화면(app/home.py): 소규모 노후건축물 검색(조례 기준) | 사업 공고문 업로드 → '후보 건물 찾기'.
실무용 작업 화면: 2 후보 건물(조회 범위 카드 + 후보 건물 카드) | 3 안내문 | 보고서 만들기(단계 밖). 좌측 사이드바는 쓰지 않는다.
지역(구·군)은 처음 화면에서 고르고, 읍·면·동·공고는 2 후보 건물의 조회 범위 카드에서 고른다. 공고 분석·조건 검수는 처음 화면에서.

실행(저장소 루트):  streamlit run app/main.py

화면 전환은 st.tabs 대신 선택 버튼을 쓴다. st.tabs는 숨은 탭까지 매번 모두 그려서
지도(브이월드 경계·folium)와 안내문 처리가 다른 화면을 볼 때도 돌아갔다. 지금은 고른 화면만 그린다.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

from app import account, candidates_view, entry_shell, guest, home, motion, region_picker, report_view, saved_view, sidebar, state, tab_letters, tab_region  # noqa: E402
from app.general import view as general_view  # noqa: E402
from core import regions  # noqa: E402
from core.store import accounts, db, usage  # noqa: E402

SCREENS = ("region", "letters", "report")  # 2 후보 건물, 3 안내문, 보고서 만들기(단계 밖 보기)

st.set_page_config(page_title="노후건축물 안전점검 대상 선별", layout="wide")
state.load_secrets_into_env()
state.init()
state.keep_widgets()

motion.inject()  # 공통 모양(셸과 같은 토큰)·화면 전환 움직임·실행 중 표시(app/motion.py, app/ui.css)



@st.cache_resource(show_spinner=False)
def _boot(db_file: str) -> bool:
    """DB 파일마다 한 번: 표 만들기, 예전 APP_ID 로그인을 계정으로 옮기기."""
    db.migrate()
    accounts.bootstrap_from_env()
    regions.warm()  # 지역 목록·검색 색인을 미리 읽어 첫 선택이 느리지 않게
    return True


_boot(str(db.db_path()))

@st.cache_resource(show_spinner=False)
def _warn_no_secret() -> bool:
    """개발자용 안내는 화면이 아니라 서버 로그에 한 번."""
    if not os.environ.get("APP_SECRET"):
        logging.getLogger(__name__).warning("APP_SECRET이 설정되지 않아 서버를 다시 켜면 게스트 사용량 식별이 처음부터 다시 시작됩니다.")
    return True


_warn_no_secret()

# 셸은 늘 같은 자리에 먼저 그린다. 로그인 전(C1)·허브(C2)에서는 아래의 어떤 기능도 실행하지 않는다
if entry_shell.render() != "header":
    st.stop()

# 이번 실행에서 외부 호출(대장·검색·LLM)을 누구 몫으로 셀지
usage.set_subject(f"account:{account.current()['account_id']}" if account.is_member() else guest.subject())


def work() -> None:
    heading = st.container()
    ss = st.session_state
    if not region_picker.current().ready:
        st.info("먼저 조회 범위에서 시·군·구를 고르세요.")
        st.button("조회 범위로", type="primary", key="to-home", on_click=lambda: ss.update(stage="home"))
        return
    ss["visited_work"] = True  # 처음 화면으로 돌아가도 2·3 단계로 바로 돌아올 수 있게
    if ss.get("screen") not in SCREENS:
        ss["screen"] = "region"
    section = ss["screen"]

    def _back() -> None:
        screen = st.session_state.get("screen")
        if screen == "letters":
            st.session_state["screen"] = "region"
        elif screen == "report":
            st.session_state["screen"] = st.session_state.get("report_from", "region")
        else:
            st.session_state["stage"] = "home"

    motion.step_bar(section, steps=motion.STEPS_UPLOAD if ss.get(home.MODE_KEY) == "upload" else motion.STEPS, nav={
        1: lambda: ss.update(stage="home"),
        2: lambda: ss.update(screen="region"),
        3: lambda: ss.update(screen="letters"),
    }, on_back=_back)
    with motion.view(section, scope="section"):  # 화면 사이를 옮기면 진행 방향으로 들어온다
        # 조건 칸은 '후보 건물'의 조회 범위 카드에만 그린다. 다른 화면은 거기서 고른 값을 그대로 쓴다
        ctx = candidates_view.render() if section == "region" else sidebar.render(show=False)
        with heading:  # 읍·면·동을 고른 뒤의 값으로 위 제목을 채운다
            motion.region_heading(ctx.region_label, ctx.dong_label, kicker=motion.work_kicker(ctx.notice, section))
        if section == "letters":
            tab_letters.render(ctx, tab_region.current_view(ctx)[0])
        elif section == "report":
            report_view.render(ctx)


mode = st.session_state[state.MODE]
if mode not in state.MODES or (mode == "saved" and not account.is_member()):  # 게스트는 전체 관리가 없다
    st.session_state[state.MODE] = None
    st.rerun()
if mode == "general":
    general_view.render()
elif mode == "saved":
    saved_view.render()
elif mode == "work":
    # 처음 화면(지역 선택 | 공고문 올리기) → '후보 건물 찾기'로 작업 화면
    stage = st.session_state.setdefault("stage", "home")
    with motion.view(stage):  # 처음 화면 → 작업 화면은 오른쪽에서, 되돌아가면 왼쪽에서
        if stage == "home":
            home.render()
        else:
            work()

with st.expander("데이터 보관 안내", icon=":material/info:"):
    st.caption(
        "조회한 건축물대장과 공고 검색 결과는 앱이 실행되는 컴퓨터(서버)에 저장해, 같은 동·지역을 다시 조회할 때 API를 부르지 않고 씁니다. "
        "새로 받으려면 '새로 조회'(실무용)나 '다시 찾기'(일반인용)를 누르세요. 화면의 판정 결과는 새로고침하면 사라지고, 다시 로그인해야 합니다."
    )
