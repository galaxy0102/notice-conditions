"""세션 상태와 화면 공통 맥락.

대장 원본은 core/store/cache.py가 서버 DB에 저장한다(동 단위, '대장 다시 조회'로 갱신).

판정 결과는 st.session_state에만 둔다(대장 원본은 core/store/cache.py가 서버 DB에도 저장). @st.cache_data는 서버 프로세스에 남아
다른 사용자 세션과 공유되므로 대장 데이터에는 쓰지 않는다. 새로고침·세션 종료 시 사라지는 것이 정상이다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import streamlit as st

from core.conditions import NoticeConditions
from core.evaluator import EvalOptions
from core.ordinances import OrdinanceConditions

# ---------------------------------------------------------------- 세션 상태 계약
# 화면 코드를 갈아엎어도 아래 '데이터 키'의 이름과 값 모양은 유지한다. 위젯 key는 그 화면 코드 안에서만 쓴다.
#   shared.mode   None(허브) | 'general' | 'work' | 'saved'. 위쪽 전환은 이것만 바꾸고 다른 키는 지우지 않는다(돌아오면 이어서).
#   account       app/account.py: {"account_id", "login_id", "guest"}
#   실무용(기존 이름 유지): stage 'home'|'work' · screen 'region'|'letters'|'report' · region(app/region_picker)
#     · draft·reviewed·pending_notice(공고) · KEYS 아래(대장·판정) · map_*(지도) · letter_*(안내문) · rp_*(보고서)
#   일반인용: general.* (app/general/) · g2-open(경로 2에서 펼친 단계 1~4. 경로 1은 검색 없이 1로 연다)
MODE = "shared.mode"
MODES = {"general": "일반인용", "work": "실무용", "saved": "전체 관리"}

KEYS = {
    "raw": dict,  # (sigunguCd, bjdongCd) → 대장 DataFrame
    "results": dict,  # (sigunguCd, bjdongCd, condition_hash) → 판정 DataFrame
    "queried": dict,  # sigunguCd → set(bjdongCd) 조회한 동(누적)
    "failed": dict,  # sigunguCd → {bjdongCd: 사유}
    "notice_edits": dict,  # notice_id → 담당자 수정본(세션 한정)
    "estimate": dict,  # (sigunguCd, 동 목록) → estimate_calls 결과
    "checklist": dict,  # (대장PK, 항목) → 체크 여부
}


def load_secrets_into_env() -> None:
    """배포 서버(Streamlit Community Cloud 등)의 Secrets를 환경변수로 옮긴다.

    core/는 os.environ(.env)에서만 키를 읽는다. 서버에는 .env가 없으므로 Secrets 맨 위 단계의
    문자열 값을 같은 이름의 환경변수로 넣는다. 이미 있는 환경변수는 덮어쓰지 않는다.
    secrets.toml이 없는 로컬 PC에서는 아무것도 하지 않는다. 값은 화면·로그에 쓰지 않는다.
    """
    import os

    try:
        items = dict(st.secrets)
    except Exception:  # secrets.toml 없음(로컬 .env 사용)
        return
    for name, value in items.items():
        if isinstance(value, (str, int, float)) and not isinstance(value, bool) and not os.environ.get(name):
            os.environ[name] = str(value)


# 다른 단계에 다녀와도 값이 남아야 하는 위젯 key. Streamlit은 이번 실행에 그리지 않은 위젯의 값을 지우므로
# 실행마다 맨 앞에서 다시 넣어 둔다(공식 해결책). 안내문 필터는 tab_letters._kept가 따로 보관한다.
KEEP_WIDGETS = ("letter-range", "g-sido", "g-sgg", "general.check-addr", "general.support_check-addr")  # 일반인용: 용도를 바꿨다 와도 지역·주소 유지


def keep_widgets() -> None:
    for k in KEEP_WIDGETS:
        if k in st.session_state:
            st.session_state[k] = st.session_state[k]


def init() -> None:
    for k, factory in KEYS.items():
        if k not in st.session_state:
            st.session_state[k] = factory()


def clear() -> None:
    for k in (*KEYS, "w3-run"):  # w3-run: 마지막 조회 안내(tab_region.RUN). 데이터가 없는데 안내만 남지 않게 함께 지운다
        st.session_state.pop(k, None)
    init()


@dataclass
class Ctx:
    sido: str
    sigungu_cd: str
    sigungu_name: str
    bjdong_cds: list[str]
    bjdong_names: dict[str, str]
    all_selected: bool
    eval_date: date
    notice: NoticeConditions | None
    notice_edited: bool
    test_mode: bool
    ordinance: OrdinanceConditions | None
    options: EvalOptions = field(default_factory=EvalOptions)

    @property
    def basis(self) -> str:
        """판정 근거: 'notice'(공고 적용) | 'ordinance'(조례·법정 기준). 상태 이름이 이것에 따라 바뀐다."""
        return "notice" if self.notice is not None else "ordinance"

    @property
    def region_label(self) -> str:
        return f"{self.sido} {self.sigungu_name}".replace(f"{self.sido} {self.sido}", self.sido)

    @property
    def dong_label(self) -> str:
        """고른 읍·면·동. 전체면 '모든 동'(읍·면이 있으면 '모든 읍·면·동'), 셋 이상이면 'OO동 외 N곳'."""
        if self.all_selected:
            rural = any(n.endswith(("읍", "면")) for n in self.bjdong_names.values())
            return "모든 읍·면·동" if rural else "모든 동"
        names = [self.bjdong_names.get(b, b) for b in self.bjdong_cds]
        if not names:
            return ""
        return "·".join(names) if len(names) <= 2 else f"{names[0]} 외 {len(names) - 1}곳"
