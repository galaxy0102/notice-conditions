"""조회 조건: 읍·면·동, 공고, 판정 설정. '2 후보 건물' 화면의 조회 범위 카드 안에 둔다(좌측 사이드바는 쓰지 않는다. 다른 화면은 여기서 고른 값을 그대로 쓴다)."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import date

import streamlit as st

from app import account, region_picker, wheel_picker
from app.state import Ctx, clear
from core import ordinances, regions
from core.evaluator import EvalOptions
from core.notices import load_notices, notice_label, notices_for

NO_NOTICE = "__none__"


def _name(code: str) -> str:
    loc = regions.locate(code)
    return " ".join(x for x in loc if x) if loc else code


def apply_region(codes: list[str], label: str = "", current: str | None = None) -> str:
    """공고 지역을 지역 선택(도·시·구)에 적용한다. 읍·면·동은 고르지 않는다(사용자가 직접 고른다).

    일반구를 둔 시(예: 수원시 4개 구)는 첫 구를 열고 나머지 구 이름을 안내한다.
    current(지금 고른 시군구)가 공고 지역에 있으면 그 구를 연다. 반환: 화면 안내문.
    """
    codes = [c for c in codes if regions.locate(c)]
    if not codes:
        return ""
    if current in codes:
        codes = [current] + [c for c in codes if c != current]
    region_picker.select(codes[0])
    st.session_state["notice_region_codes"] = codes  # 목록에 '공고 지역' 표시용
    names = [_name(c) for c in codes]
    head = f"공고 지역({label or names[0]})을 지역 선택에 적용했습니다: {names[0]}. 읍·면·동을 고르세요."
    if len(codes) > 1:
        rest = [n.rsplit(" ", 1)[-1] for n in names[1:6]]
        head += f" 같은 공고 지역의 나머지 {len(codes) - 1}곳({', '.join(rest)}" + (" 등" if len(codes) > 6 else "") + ")은 구·군에서 바꿔 고르세요."
    return head


def take_pending_notice() -> None:
    """추출 직후 작업 화면 '공고'에서 그 초안을 고른 상태로(위젯을 만들기 전에 불러야 한다)."""
    pick = st.session_state.pop("pending_notice", None)
    if pick:
        for code in pick[0]:
            st.session_state[f"notice-{code}-False"] = pick[1]


def _option(show: bool, name: str, default, widget_name: str, label: str, **kw):
    """판정 설정 하나. 다른 화면에서는 위젯을 그리지 않으므로 값을 judge_opts에 따로 둔다."""
    ss = st.session_state
    saved: dict = ss.setdefault("judge_opts", {})
    if not show:
        return saved.get(name, default)
    key = f"opt-{name}"
    if key not in ss:
        ss[key] = saved.get(name, default)
    value = getattr(st, widget_name)(label, key=key, **kw)
    if value == default:  # 판정 기준일의 '오늘'처럼 바뀌는 기본값은 보관하지 않는다
        saved.pop(name, None)
    else:
        saved[name] = value
    return value


def render(show: bool) -> Ctx | None:
    """조회 조건(읍·면·동, 공고, 판정 설정)을 읽어 돌려준다. 지역(구·군)이 정해지지 않았으면 None.

    show=True(지역 일괄 대조)일 때만 조건 칸을 그린다. 지도·안내문은 여기서 고른 값을 그대로 쓴다.
    지역(구·군)은 처음 화면에서 바꾼다.
    """
    take_pending_notice()
    reg = region_picker.current()
    if not reg.ready:
        return None
    panel = st.container(key="query-panel") if show else None  # 카드 안이라 테두리 없음
    hide_notice = bool(st.session_state.get("seek_ordinance"))  # 앞 단계에서 조례만 골랐으면 공고 휠은 그리지 않는다
    if show:
        if hide_notice:
            reg = region_picker.render_dongs(panel, "work")
            notice_col = None
        else:
            dong_col, notice_col = panel.columns(2, gap="large")
            reg = region_picker.render_dongs(dong_col, "work")
    sgg, sido, sgg_name = reg.sigungu_cd, reg.sido, reg.sigungu_name

    ss = st.session_state
    settings = panel.expander("판정 설정") if show else nullcontext()
    with settings:
        eval_date = _option(show, "date", date.today(), "date_input", "판정 기준일", format="YYYY-MM-DD")
        include_annex = _option(show, "annex", False, "checkbox", "부속건축물도 판정")
        excl_coll = _option(show, "collective", False, "checkbox", "집합건물 제외(공고·조례 공통)")
        test_mode = False  # '다른 지역 공고 적용(시험용)' 선택지는 화면에서 뺐다(내부 처리는 그대로)
        if show and st.button("조회 결과 모두 지우기", help="조회한 건축물대장과 판정 결과를 모두 지웁니다."):
            clear()
            st.rerun()

    bad: list[str] = []
    by_id: dict = {}
    for n in account.own_notices() + load_notices(skipped=bad):  # 같은 공고 ID면 내 것(계정·세션)이 먼저
        by_id.setdefault(n.notice_id, n)
    all_notices = list(by_id.values())
    local = notices_for(sgg, all_notices)
    pool = all_notices if test_mode else local
    # 방금 추출한 초안(미검수)도 고를 수 있게: 저장 전에 바로 판정해 볼 수 있다
    draft = (ss.get("draft") or {}).get("notice")
    is_draft = bool(draft and not test_mode and sgg in draft.sigungu_codes and draft.notice_id not in {n.notice_id for n in pool})
    if is_draft:
        pool = [draft] + pool
    labels = {NO_NOTICE: "공고 없이 조례 기준"} | {n.notice_id: notice_label(n, eval_date) for n in pool}
    if is_draft:
        labels[draft.notice_id] = "추출 초안 · " + labels[draft.notice_id]
    order = [n.notice_id for n in pool] + [NO_NOTICE]  # 접수 시작일이 최신인 공고가 기본
    key = f"notice-{sgg}-{test_mode}"
    if hide_notice:
        chosen = NO_NOTICE
    elif show:
        for b in bad:
            notice_col.warning(f"읽지 못한 공고 파일을 건너뜁니다: {b}")
        chosen = wheel_picker.wheel_select(notice_col, "공고", order, format_func=labels.get, key=key, font_size=".9rem")
    else:
        chosen = ss.get(key) if ss.get(key) in order else order[0]
    notice = next((n for n in pool if n.notice_id == chosen), None)
    is_test = bool(test_mode and notice and sgg not in notice.sigungu_codes)

    edited = False  # 조회 범위 카드의 조건 편집기는 뺐다(조건은 공고 검수·전체 관리에서 고친다)

    return Ctx(
        sido=sido,
        sigungu_cd=sgg,
        sigungu_name=sgg_name,
        bjdong_cds=reg.bjdong_cds,
        bjdong_names=reg.bjdong_names,
        all_selected=reg.all_selected,
        eval_date=eval_date,
        notice=notice,
        notice_edited=edited,
        test_mode=is_test,
        ordinance=ordinances.get_ordinance(sgg),
        options=EvalOptions(include_annex=include_annex, exclude_collective=excl_coll or None),
    )
