"""실무용 처음 화면(W0): 소규모 노후건축물 검색(W2) | 사업 공고문 업로드(W1). 단계 카드 쌓기(app/ui.card).

W2: 카드 「조회 범위」(도 → 시·군 → 구·군 → 읍·면·동) → 「판정 기준」(조례 요약) → [후보 건물 찾기](공고 없이 조례 기준 W3).
W1: 카드 「공고 올리기」 → 「조건 확인·검수」(적용 시·군·구 포함) → [후보 건물로]. 읍·면·동은 후보 건물 화면에서 고른다.
공고 파일이 없으면 「공고 올리기」에서 조례 기준 검색을 켤 수 있다(W2와 같은 조회 범위·판정 기준).
끝난 카드는 요약 한 줄로 접는다. 웹 공고 검색은 일반인용 '내 지역 지원 사업 찾기'에만 둔다(2026-12-03 결정).
"""

from __future__ import annotations

import streamlit as st

from app import account, motion, region_picker, sidebar, state, tab_upload, ui
from core import ordinances
from core.store import saved
from core.conditions import bound_text
from core.ordinances import OrdinanceConditions

def _go(section: str) -> None:
    st.session_state[state.MODE] = "work"
    st.session_state["stage"] = "work"
    st.session_state["screen"] = section
    st.rerun()


def select_buildings(sgg: str, notice_id: str | None = None, dongs: list[str] | None = None, screen: str = "region") -> None:
    """저장된 공고(·건물 목록)로 검색·검수 없이 작업 화면(screen)에 갈 상태만 만든다(다시 실행은 부르는 쪽).

    읍·면·동은 건물 목록에 있던 것만(없으면 직접 고른다)."""
    region_picker.select(sgg, dongs=dongs)
    if notice_id:
        st.session_state["pending_notice"] = ([sgg], notice_id)
    st.session_state["seek_ordinance"] = not notice_id
    st.session_state.update({state.MODE: "work", "stage": "work", "screen": screen})


_bound = bound_text


def ordinance_card(o: OrdinanceConditions | None) -> None:
    """판정 기준 카드 안: 조례의 점검 대상 규모 한 줄과 출처."""
    if o is None:
        st.markdown("이 지역 조례 자료가 없습니다. 공고가 없으면 법정 기준(사용승인 후 30년 이상)으로 판정합니다.")
        return
    sc = o.effective_scale()
    parts = [f"사용승인 후 {o.min_years}년 이상" if o.min_years else "연수는 조례가 따로 정함"]
    if sc["max_floors"] is not None:
        parts.append(_bound(sc["max_floors"], sc["floors_bound"], "층"))
    if sc["max_area"] is not None:
        parts.append("연면적 " + _bound(sc["max_area"], sc["area_bound"], "㎡"))
    if o.scale_rule_type in ("DISCRETION", "NONE"):
        parts.append("규모 수치 없음(단체장 재량)" if o.scale_rule_type == "DISCRETION" else "점검대상 조문 없음")
    elif o.scale_rule_type in ("STRUCTURE_RULE_REF", "CONSTRUCTION_ACT_REF") and sc["max_floors"] is None and sc["max_area"] is None:
        parts.append("규모는 다른 법령 기준 참조(수치 확인 필요)")
    if o.use_filter:
        parts.append("용도 " + ", ".join(o.use_filter))
    if o.structure_filter:
        parts.append("구조 " + ", ".join(o.structure_filter))
    st.markdown("**조례 점검 대상** " + " · ".join(parts))
    st.caption(f"{o.ordinance_name}{' ' + o.source_article if o.source_article else ''}, 시행 {o.effective_date or '날짜 미상'}."
               + (" 분류를 다시 확인해야 하는 조례입니다." if o.review_needed else ""))


def _draft_for(sgg: str | None) -> dict | None:
    """이 지역에 걸린 미검수 초안(없으면 None). sgg=None이면 지역과 상관없이."""
    draft = st.session_state.get("draft")
    if not draft:
        return None
    n = draft["notice"]
    if sgg and n.sigungu_codes and sgg not in n.sigungu_codes:
        return None
    return draft


def _reviewed_for(sgg: str | None, origin: str | None = None):
    """이 지역에서 '검수 완료로 저장'한 공고(없으면 None)."""
    r = st.session_state.get("reviewed")
    if not r or (origin and r.get("origin") != origin):
        return None
    n = r["notice"]
    if sgg and sgg not in n.sigungu_codes:
        return None
    return n


MODE_KEY = "home_mode"  # None | "region" | "upload"
TITLES = {"region": "소규모 노후 건축물 검색", "upload": "사업 공고 직접 업로드"}  # 셸 W0 모달 카드와 같은 이름
UPLOAD_EDIT = "w1-upload-edit"  # '공고 올리기' 카드를 다시 연 초안·공고 ID(새 공고를 추출하면 ID가 달라져 다시 접힌다)
REVIEW_FIRST = "먼저 위 '조건 확인·검수'에서 원문과 대조하고 '검수 완료로 저장'을 누르세요."


def _start(ready: bool, ready_msg: str, wait_msg: str, pending: bool = False, ordinance_sgg: str | None = None) -> None:
    """마지막 카드의 [후보 건물 찾기]. pending(미검수 초안)이면 잠근다(검수 → 대조 순서). ordinance_sgg: 그 지역을 공고 없이 조례 기준으로 연다."""
    row = st.container(horizontal=True, vertical_alignment="center")
    if row.button("후보 건물 찾기", type="primary", disabled=pending or not ready, key="home-start"):
        if ordinance_sgg:
            st.session_state.pop("pending_notice", None)
            st.session_state[f"notice-{ordinance_sgg}-False"] = sidebar.NO_NOTICE  # 작업 화면은 공고 없이 조례 기준
            st.session_state["seek_ordinance"] = True
        _go("region")
    row.caption(REVIEW_FIRST if pending else ready_msg if ready else wait_msg)


def _region_panel() -> None:
    """W2 소규모 노후건축물 검색: 조회 범위 → 판정 기준(조례) → 후보 건물(공고 없이)."""
    with ui.card("w2scope", "조회 범위"):
        reg = region_picker.render(st, "home", row=True)
    basis = ui.card("w2basis", "판정 기준", state="on" if reg.ready else "off")
    if not reg.ready:
        return
    with basis:
        ordinance_card(ordinances.get_ordinance(reg.sigungu_cd))
        _start(
            bool(reg.bjdong_cds),
            f"읍·면·동 {len(reg.bjdong_cds)}곳을 골랐습니다. 다음 화면에서 건축물대장을 조회해 조례 기준으로 판정합니다.",
            "읍·면·동을 하나 이상 고르거나 '전체'를 켜세요.",
            ordinance_sgg=reg.sigungu_cd,
        )


def _close_ordinance() -> None:
    st.session_state["home-ordinance-open"] = False


def _fold_upload() -> None:
    st.session_state.pop(UPLOAD_EDIT, None)


def _ordinance_from_upload() -> None:
    """공고 올리기를 접고 연 조례 검색. 이 카드를 접으면 공고 올리기로 돌아간다."""
    with ui.card("w2scope", "소규모 노후건축물 검색", chevron=True, on_fold=_close_ordinance):
        reg = region_picker.render(st, "home", row=True, split=True)  # 이름 검색과 휠을 다른 칸에
        with st.container(key="home-basis"):  # 조례는 지역을 고른 결과라 그 아래에 따로
            if not reg.ready:
                st.caption("시·군·구를 고르면 그 지역 조례의 점검 대상이 이 칸에 나옵니다.")
                return
            ordinance_card(ordinances.get_ordinance(reg.sigungu_cd))
            _start(
                bool(reg.bjdong_cds),
                f"읍·면·동 {len(reg.bjdong_cds)}곳을 골랐습니다. 다음 화면에서 건축물대장을 조회해 조례 기준으로 판정합니다.",
                "읍·면·동을 하나 이상 고르세요.",
                ordinance_sgg=reg.sigungu_cd,
            )


def _load_saved(s: saved.SavedNotice) -> None:
    """저장한 공고를 검수 초안으로 연다. 작업 화면으로 넘어가지 않는다."""
    ss = st.session_state
    codes = list(s.notice.sigungu_codes) or ([s.sigungu_cd] if s.sigungu_cd else [])
    region_msg = sidebar.apply_region(codes, s.notice.local_gov or "") if codes else ""
    ss.pop("reviewed", None)
    ss["home-ordinance-open"] = False
    ss["draft"] = {
        "origin": "upload",
        "saved_id": s.id,
        "region": region_msg,
        "notice": s.notice,
        "issues": [],
        "classify": {"repair": False},
        "provider": "저장한 공고",
        "usage": "",
    }


def _saved_picker() -> None:
    """로그인한 계정에 저장된 공고가 있으면 파일을 다시 올리지 않고 불러온다."""
    if not account.is_member():
        return
    items = saved.list_notices(account.current()["account_id"])
    if not items:
        return
    labels = {s.id: (s.notice.program_name or s.title or s.notice.notice_id) for s in items}
    st.caption("이 계정에 저장한 공고")
    pick = st.selectbox("저장한 공고", list(labels), index=None, key="home-saved-notice",
                        format_func=lambda i: labels.get(i, ""), placeholder="저장한 공고를 고르세요",
                        label_visibility="collapsed")
    if st.button("불러오기", key="home-load-saved", disabled=pick is None):
        _load_saved(next(s for s in items if s.id == pick))
        st.rerun()


def _upload_panel() -> None:
    """W1 사업 공고문 업로드: 공고 올리기 → 조건 확인·검수 → 후보 건물. 적용 시·군·구는 검수 칸에 있다."""
    ss = st.session_state
    draft = ss.get("draft")
    uploaded = draft is not None and draft.get("origin") == "upload"
    n = draft["notice"] if uploaded else _reviewed_for(None, origin="upload")
    name = (n.program_name or n.notice_id) if n else ""
    if n is None and ss.get("home-ordinance-open"):
        with st.container(key="ordinance-open"):  # 검색 카드가 열린 동안 위 공고 올리기만 흐리게
            ui.card("w1file", "공고 올리기", state="done", summary="조례로 찾는 중",
                    on_edit=_close_ordinance, chevron=True)
            _ordinance_from_upload()
        return
    if n is None or ss.get(UPLOAD_EDIT) == n.notice_id:
        editing = n is not None  # 이미 고른 공고를 바꾸려고 다시 연 경우. 화살표로 다시 접는다
        with ui.card("w1file", "공고 올리기", chevron=editing, on_fold=_fold_upload if editing else None):
            st.caption("HWP·HWPX·PDF·DOCX·XLSX·이미지를 올리면 여러 파일도 한 공고로 묶어 조건을 추출합니다.")
            tab_upload.upload_box("home")
            _saved_picker()
            if n is None:
                st.button("공고 없이 지자체 조례상 소규모 노후건축물 찾기", key="home-ordinance-only",
                          type="secondary", on_click=lambda: ss.update({"home-ordinance-open": True}))
        if n is None:
            return
    else:
        ui.card("w1file", "공고 올리기", state="done", summary=name, chevron=True,
                on_edit=lambda nid=n.notice_id: ss.update({UPLOAD_EDIT: nid}))
    if uploaded:
        with ui.card("w1review", "조건 확인·검수"):
            tab_upload.editor(draft)
    else:
        ui.card("w1review", "조건 확인·검수", state="done", summary=f"검수 완료 · {name}")
    if _reviewed_for(None, origin="upload") and not ss.get("draft"):
        with st.container(key="next-step", horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
            st.markdown('<p class="next-hint">다음 단계 <b>2 후보 건물</b> · 읍·면·동을 고르고 건축물대장을 조회합니다</p>',
                        unsafe_allow_html=True)
            if st.button("후보 건물로", type="primary", key="home-to-work", icon=":material/arrow_forward:", icon_position="right"):
                st.session_state["seek_ordinance"] = False
                _go("region")


def render() -> None:
    ss = st.session_state
    mode = ss.get(MODE_KEY)
    if mode not in TITLES:  # 저장 작업을 연 뒤 ①·'처음 화면으로': 실무용은 공고 업로드만
        mode = ss[MODE_KEY] = "upload"
    # 검수 전에는 ②·③을 잠그지만, 이미 다녀온 작업 화면으로는 바로 돌아간다(조회 결과·선택은 세션에 남아 있다)
    nav = {2: lambda: ss.update(stage="work", screen="region"),
           3: lambda: ss.update(stage="work", screen="letters")} if ss.get("visited_work") else None
    title = "조례상 소규모 노후건축물 찾기" if mode == "upload" and ss.get("home-ordinance-open") else TITLES[mode]
    st.subheader(title)  # 제목 → 단계 막대: 작업 화면(지역 제목 → 막대)과 막대 자리가 같다
    motion.step_bar("home", nav=nav, steps=motion.STEPS_UPLOAD if mode == "upload" else motion.STEPS,
                    on_back=lambda: st.session_state.update({state.MODE: None}))
    if mode == "region":
        _region_panel()
    elif mode == "upload":
        _upload_panel()
