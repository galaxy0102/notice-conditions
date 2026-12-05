"""일반인용 경로 1 '내 건물 확인하기': 카드 「주소」 → 필지 대장(캐시)·조례 기준 판정 → 카드 「예비 확인 결과」 → '이 지역 지원 사업 찾기'.

로직은 core/address.py·core/store/cache.lot_cached·core/general.py. 여기는 기본 위젯 바인딩만.
세션 키(app/state.py 계약): general.check(경로 1 결과), shared.address(Lot), shared.region({sigungu_cd}), shared.geo(지오코딩, 세션만).
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import date

import streamlit as st

from app import motion, ui
from app.general import result
from core import address, building_api, general, geocode, ordinances
from core.conditions import NoticeConditions, NotJudgeableNoticeError
from core.store import cache, usage

CHECK = "general.check"


def _jibun_of(text: str) -> list[str]:
    """도로명 → 지번(네이버). 같은 주소는 이 세션 동안만 기억한다(지오코딩 결과는 DB에 두지 않는다)."""
    memo = st.session_state.setdefault("shared.geo", {})
    if text not in memo:
        memo[text] = geocode.naver_jibun(text)
    return memo[text]


def lookup(text: str, key: str, notice: NoticeConditions | None = None, refresh: bool = False) -> None:
    """주소 확인 → GeneralResult를 session_state[key]에. notice가 있으면 공고 기준. 실패는 화면에 알리고 이전 결과는 지운다.
    결과에 붙는 주의(공고 지역 밖 등)는 session_state[key-note]에 두어 다시 그린 화면에도 남긴다."""
    ss = st.session_state
    ss.pop(key, None)
    ss.pop(f"{key}-note", None)
    try:
        lot = address.resolve(text, _jibun_of)
        usage.guard("building_api")
        with st.spinner("건축물대장 조회 중"):
            r = cache.lot_cached(lot.sigungu_cd, lot.bjdong_cd, lot.plat_gb, lot.bun, lot.ji, refresh=refresh)
    except (address.AddressError, geocode.GeocodeError, usage.LimitExceeded) as e:
        st.error(str(e))
        return
    except building_api.BuildingApiError as e:
        st.error(f"건축물대장 조회에 실패했습니다: {e}")
        return
    ss["shared.address"] = asdict(lot)
    ss["shared.region"] = {"sigungu_cd": lot.sigungu_cd}  # 다른 경로가 이어 받는다
    if notice is not None and notice.sigungu_codes and lot.sigungu_cd not in notice.sigungu_codes:
        ss[f"{key}-note"] = "입력한 주소가 이 공고의 지역 밖입니다. 조례(없으면 법정) 기준으로만 봅니다."
        notice = None
    ordinance = ordinances.get_ordinance(lot.sigungu_cd)
    try:
        ss[key] = general.check_building(lot, r.df, notice, ordinance, date.today())
    except NotJudgeableNoticeError:
        ss[f"{key}-note"] = "이 공고는 신청형 안전점검 지원 공고가 아니라 건물 조건으로 판정하지 않습니다. 조례(없으면 법정) 기준으로 봅니다."
        ss[key] = general.check_building(lot, r.df, None, ordinance, date.today())


def address_box(key: str, notice: NoticeConditions | None = None) -> general.GeneralResult | None:
    """「주소」 카드 안: 주소 칸(앞에서 확인한 주소를 채워 둔다) + 확인하기 · 대장 다시 조회. 결과(없으면 None).
    [바꾸기]로 다시 열었을 때만 결과가 남아 있다: 그때는 확인하기가 흰 버튼이고 대장 다시 조회가 보인다."""
    ss = st.session_state
    prev = ss.get("shared.address")
    if prev and not ss.get(f"{key}-addr"):
        ss[f"{key}-addr"] = address.Lot(**prev).address
    st.caption(address.HELP)
    text = st.text_input("지번 또는 도로명 주소", key=f"{key}-addr")  # 카드 제목 '주소'와 같은 말을 되풀이하지 않는다
    row = st.container(horizontal=True)
    # 비활성으로 두지 않는다: 글자는 칸을 벗어날 때 확정돼서, 치자마자 누르면 비활성 버튼이 클릭을 먹는다(빈 칸은 resolve가 알린다)
    go = row.button("확인하기", key=f"{key}-go", type="secondary" if ss.get(key) is not None else "primary")
    again = ss.get(key) is not None and row.button("대장 다시 조회", key=f"{key}-refresh", type="tertiary")
    if go or again:
        lookup(text, key, notice, refresh=bool(again))
        if ss.get(key) is not None:
            ss.pop(f"{key}-edit", None)
            st.rerun()  # 주소 카드를 요약 한 줄로 접어 다시 그린다(파랑은 결과 카드의 다음 동작 하나)
    return ss.get(key)


def address_card(key: str, card: str, title: str, notice: NoticeConditions | None = None, *,
                 chevron: bool = False) -> general.GeneralResult | None:
    """「주소」 카드: 결과가 있으면 '주소 [바꾸기]' 한 줄로 접고, 없거나 [바꾸기]를 누르면 연다. chevron이면 화살표."""
    ss = st.session_state
    res = ss.get(key)
    if res is not None and not ss.get(f"{key}-edit"):
        ui.card(card, title, state="done", summary=res.address, chevron=chevron,
                on_edit=lambda: ss.update({f"{key}-edit": True}))
        return res
    with ui.card(card, title, chevron=chevron):
        return address_box(key, notice)


STEPS = ("주소", "예비 확인 결과")  # 카드 이름과 같게


def render() -> None:
    ss = st.session_state
    st.subheader("내 건물 확인하기")
    bar = st.container()  # 단계 막대는 확인 결과가 정해진 뒤에 채운다
    res = address_card(CHECK, "g1addr", "주소")
    def _back() -> None:
        if ss.get(CHECK) is not None and not ss.get(f"{CHECK}-edit"):
            ss[f"{CHECK}-edit"] = True  # 결과에서 주소 단계로
        else:
            ss["shared.mode"] = None

    with bar:
        motion.step_bar(2 if res is not None else 1, steps=STEPS, of={1: 1, 2: 2}, scope="g1", on_back=_back)
    if res is None:
        ui.card("g1res", "예비 확인 결과", state="off")
        return
    row = result.render(res, key="g-b", note=ss.get(f"{CHECK}-note"))
    if row.button("이 지역 지원 사업 찾기", key="g-to-support", type="primary"):
        # 지역·주소는 shared.*로 넘어가고, 지원 사업 찾기의 첫 단계(지역)로 간다. 검색은 거기서 누른다.
        ss.update({"general.step": "support", "g2-open": 1})
        ss.pop("general.autosearch", None)
        ss.pop("g-region-from", None)  # 이 건물의 지역을 지역 칸에 다시 채운다
        st.rerun()
