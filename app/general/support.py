"""일반인용 경로 2 '내 지역 지원 사업 찾기': 카드 「지역」 → 「공고 고르기」(검색·글 고르기·조건 추출) → 「공고 조건」 → 「내 건물」 → 「예비 확인 결과」.
한 번에 카드 하나만 연다. 단계가 진행되면 그 카드가 열리고 나머지는 접힌다. 지금 단계가 아닌 카드는 흐리다.
접힌 카드의 화살표(아래)나 단계 막대로 다시 연다. 열린 카드의 화살표는 위를 가리키고, 단계를 바꾸면 그 카드가 화면 가운데로 온다.

검색·추출은 실무용과 같은 core.notice_hunter(동명 지자체 교차 검증·광역 확장·전년도 참고용·지자체 공용 캐시)를 부른다.
실무용 상태(draft·region 등)는 건드리지 않는다. 세션 키: general.hunts({시군구: HuntResult}), general.notice({sgg, notice, sources}),
general.support_check(결과), g2-open(펼친 단계 1~4). 경로 1에서 오면 검색하지 않고 지역 단계로 연다. 정적 지자체 연락처는 아직 비워 둔다(사용자 결정 2026-12-03).
"""

from __future__ import annotations

from datetime import date

import streamlit as st

from app import llm_notice, motion, ui
from app.general import my_building, result
from app.shared import conditions_panel
from app.tab_hunt import MAX_PICK, SHOW_FIRST, cand_row, diagnostics
from core import notice_hunter as nh
from core import ordinances, regions
from core.llm import factory
from core.llm.base import LLMError
from core.store import usage

HUNTS, NOTICE, CHECK, AUTO = "general.hunts", "general.notice", "general.support_check", "general.autosearch"
OPEN = "g2-open"  # 펼쳐 둔 단계(1~4). 없으면 진행된 단계.
STEPS = ("지역", "공고 고르기", "공고 조건", "내 건물")  # 카드 이름과 같게
_LATER = "앞 단계를 마치면 이 단계가 열립니다."


def _prefill(force: bool = False) -> None:
    """앞 경로에서 넘어온 지역(shared.region)을 시·도/시·군·구 칸에 미리 넣는다. force: 사용자가 고른 값보다 앞선다."""
    ss = st.session_state
    pre = (ss.get("shared.region") or {}).get("sigungu_cd")
    if pre and ss.get("g-sgg") != pre and (force or ss.get("g-region-from") != pre):  # 넘어온 지역은 한 번만 채운다(그 뒤엔 사용자가 고른 값)
        loc = regions.locate(pre)
        if loc:
            ss["g-sido"], ss["g-sgg"], ss["g-region-from"] = loc[0], pre, pre


def _region() -> str | None:
    """시·도 → 시·군·구 기본 선택 상자(E2E가 이름을 쳐서 고른다)."""
    ss = st.session_state
    sidos = regions.list_sido()
    a, b = st.columns(2)
    sido = a.selectbox("시·도", sidos, index=None, key="g-sido", placeholder="시·도")
    if not sido:
        return None
    names = dict(regions.list_sigungu(sido))
    if ss.get("g-sgg") not in names:
        ss["g-sgg"] = next(iter(names)) if len(names) == 1 else None
    return b.selectbox("시·군·구", list(names), index=None, key="g-sgg", format_func=names.get, placeholder="시·군·구")


def _set_notice(sgg: str, n, sources: list[tuple[str, str]], pick: str | None = None) -> None:
    """pick: 검수된 공고 목록에서 고른 공고 ID(고친 뒤에도 같은 공고로 남게)."""
    st.session_state[NOTICE] = {"sgg": sgg, "notice": n, "sources": sources, "pick": pick}
    st.session_state.pop(CHECK, None)


def _from_auto(sgg: str, a: nh.AutoExtract | None) -> None:
    if a and a.merged is not None:
        _set_notice(sgg, a.merged.notice, [(s.title, s.url) for s in a.merged.sources])


def _search(sgg: str, label: str, refresh: bool = False, *, spin: bool = True) -> None:
    today, ss = date.today(), st.session_state
    try:
        usage.guard("search_api")
    except usage.LimitExceeded as e:
        ss.setdefault(HUNTS, {})[sgg] = nh.HuntResult("none", message=str(e))
        return
    mock = factory.status("extract").is_mock
    provider = None if mock else factory.get_provider("extract")  # 찾으면 올해 글을 바로 추출(샘플 모드는 검색만)

    def _hunt() -> nh.HuntResult:
        try:
            return nh.hunt(sgg, label, today, ordinances.get_ordinance(sgg) is not None, auto_provider=provider,
                           cache=nh.ExtractCache(sgg, today.year) if provider else {}, refresh=refresh)
        except nh.HunterError as e:
            return nh.HuntResult("none", message=str(e))

    if spin:
        with st.spinner(f"{label} 지원 사업 공고 찾는 중"):  # '다시 찾기'는 버튼 자리에 스피너를 넣지 않는다
            res = _hunt()
    else:
        res = _hunt()  # 지역 카드는 '지원 사업 찾기' 버튼 안에서 로딩을 보여 준다
    ss.setdefault(HUNTS, {})[sgg] = res
    if ss.get(NOTICE, {}).get("sgg") == sgg:
        ss.pop(NOTICE)
    _from_auto(sgg, res.auto)


def _no_result(sgg: str, label: str, message: str) -> None:
    """결과 없음(「공고 고르기」 카드 안): 다시 찾기 / 조례 기준으로 확인. 다른 지역은 위 「지역」 카드의 [바꾸기]."""
    st.warning(f"{label} 지원 사업 공고를 찾지 못했습니다.")
    why = message.partition("이 지역 공고를 찾지 못했습니다.")[0].strip()  # 검색 실패·허용량 같은 까닭만 덧붙인다
    if why:
        st.caption(why)
    row = st.container(horizontal=True)
    if row.button("다시 찾기", key="g-none-retry"):
        _search(sgg, label, refresh=True)
        st.rerun()
    if row.button("조례 기준으로 확인", key="g-none-ordinance", type="primary"):
        st.session_state["general.step"] = "my_building"  # 경로 1(주소로 조례 기준 해당 여부)
        st.rerun()
    st.caption("시·군·구청 건축 부서에 문의해도 됩니다.")


def _pick_and_extract(sgg: str, res: nh.HuntResult) -> None:
    """검색 결과 글 고르기(원문 링크·출처·전년도 표시) → 조건 뽑기(LLM, 지자체 공용 캐시)."""
    today = date.today()
    used = {r.candidate.url for r in res.auto.used} if res.auto else set()
    rec = nh.recommended_notice(res.candidates)
    checked = used or ({rec.url} if rec else set())
    sig = hash(frozenset(checked)) & 0xFFFFFFFF
    picked = [c for i, c in enumerate(res.candidates[:SHOW_FIRST]) if cand_row(c, c.url in checked, f"g-cand-{sgg}-{sig:x}-{i}", today, c is rec)]
    if len(res.candidates) > SHOW_FIRST:
        with st.expander(f"나머지 {len(res.candidates) - SHOW_FIRST}건"):
            picked += [c for i, c in enumerate(res.candidates[SHOW_FIRST:], SHOW_FIRST)
                       if cand_row(c, c.url in checked, f"g-cand-{sgg}-{sig:x}-{i}", today, c is rec)]
    if not picked:
        return
    picked = picked[:MAX_PICK]
    stt = factory.status("extract")
    if llm_notice.button(f"고른 글 {len(picked)}건으로 조건 확인", key="g-extract", mock=stt.is_mock, ratio=(2, 3), type="primary"):
        try:
            usage.guard("llm_call")
            with st.spinner("공고 본문을 읽는 중"):
                a = nh.extract_sources(picked, factory.get_provider("extract"), sgg, max_sources=len(picked), max_tries=len(picked),
                                       cache={} if stt.is_mock else nh.ExtractCache(sgg, today.year))
        except (usage.LimitExceeded, LLMError) as e:
            st.error(str(e))
            return
        res.auto = a
        if a.merged is None:
            st.warning("고른 글에서 신청 조건을 찾지 못했습니다. 다른 글을 고르거나 원문을 직접 확인하세요.")
            return
        _from_auto(sgg, a)
        st.session_state[OPEN] = 3  # 조건을 뽑았으면 「공고 조건」만 연다
        st.rerun()


def _go(step: int) -> None:
    st.session_state[OPEN] = step


def _closed(key: str, title: str, step: int, summary: str | None) -> None:
    """접힌 카드. 화살표(아래)를 누르면 연다. 요약이 있으면 한 줄로 보인다."""
    if summary:
        ui.card(key, title, state="done", summary=summary, chevron=True, on_edit=lambda s=step: _go(s))
    else:
        ui.card(key, title, state="off", chevron=True, on_open=lambda s=step: _go(s))


def _center(ss, step: int) -> None:
    """단계가 바뀐 뒤에만, 그 카드가 화면 가운데로 오게 스크롤한다. 같은 단계에서 칸을 고쳐도 움직이지 않는다."""
    last = ss.get("g2-seen")
    ss["g2-seen"] = step
    if last is None or last == step:
        return
    key = ("g2region", "g2pick", "g2cond", "g2addr")[step - 1]
    with st.container(key="g2-center"):
        st.html(
            f"""<script>
            const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
            const go = () => {{
              const el = document.querySelector('[class*="st-key-card-on-{key}"], [class*="st-key-card-done-{key}"], [class*="st-key-card-off-{key}"]');
              if (el) el.scrollIntoView({{behavior: reduce ? 'auto' : 'smooth', block: 'center'}});
            }};
            requestAnimationFrame(go);
            </script>""",
            unsafe_allow_javascript=True,
        )


def render() -> None:
    ss = st.session_state
    st.subheader("내 지역 지원 사업 찾기")
    bar = st.container()  # 단계 막대는 지금 카드가 정해진 뒤에 채운다
    cur = _cards(ss)
    _center(ss, cur)
    with bar:
        def _back() -> None:
            open_ = st.session_state.get(OPEN) or 1
            if open_ <= 1:
                st.session_state["shared.mode"] = None
            else:
                st.session_state[OPEN] = open_ - 1

        motion.step_bar(cur, nav={i: (lambda i=i: _go(i)) for i in range(1, 5)},
                        steps=STEPS, of={i: i for i in range(1, 5)}, scope="g2", on_back=_back)


def _cards(ss) -> int:
    """카드 네 장을 그리고, 펼친 단계(1~4)를 돌려준다. 한 장만 연다."""
    ss.pop(AUTO, None)  # 예전 자동 검색 표시는 버린다. 경로 1은 지역 단계로만 온다.
    _prefill()
    sgg = ss.get("g-sgg")
    hunts = ss.get(HUNTS, {})
    searched = bool(sgg and sgg in hunts)
    chosen = ss.get(NOTICE) if searched and (ss.get(NOTICE) or {}).get("sgg") == sgg else None
    check = ss.get(CHECK) if chosen else None
    stage = 1 if not searched else 2 if chosen is None else 3 if check is None else 4
    open_ = ss.get(OPEN) or stage
    if open_ not in (1, 2, 3, 4):
        open_ = stage

    if open_ != 1:
        _closed("g2region", "지역", 1, (regions.name_of(sgg) or sgg) if searched else None)
    else:
        with ui.card("g2region", "지역", chevron=True):
            sgg = _region()
            if sgg:
                row = st.container(horizontal=True, vertical_alignment="center", key="g-search-row")
                slot = row.empty()
                go = slot.button("지원 사업 찾기", key="g-search", type="primary", icon=":material/search:")
                llm_notice.note(row, factory.status("extract").is_mock)  # 찾으면 올해 글을 바로 AI로 읽는다
                if go:
                    if sgg not in hunts:
                        label = regions.name_of(sgg) or sgg
                        slot.html(
                            '<button type="button" class="g-search-busy" disabled aria-busy="true">'
                            '<span class="g-search-spin" aria-hidden="true"></span>'
                            "<span>지원 사업 찾는 중…</span>"
                            "</button>",
                            width="content",
                        )
                        _search(sgg, label, spin=False)
                    ss[OPEN] = 2
                    st.rerun()

    res = hunts.get(sgg) if sgg else None
    label = (regions.name_of(sgg) or sgg) if sgg else ""
    if open_ != 2:
        pick_sum = None
        if chosen is not None:
            pick_sum = f"고른 글 {max(len(chosen['sources']), 1)}건에서 조건을 뽑았습니다"
        elif searched:
            pick_sum = "검색했습니다"
        _closed("g2pick", "공고 고르기", 2, pick_sum)
    else:
        with ui.card("g2pick", "공고 고르기", chevron=True):
            _pick_body(sgg, label, res, chosen)

    chosen = ss.get(NOTICE) if sgg and (ss.get(NOTICE) or {}).get("sgg") == sgg else None
    if open_ != 3:
        _closed("g2cond", "공고 조건", 3, (chosen["notice"].program_name or "공고 조건") if chosen else None)
    else:
        with ui.card("g2cond", "공고 조건", chevron=True):
            if chosen is None:
                st.caption(_LATER)
            else:
                edited = conditions_panel.render(chosen["notice"], chosen["sources"], allow_direct_edit=True, key="g-cond")
                if edited is not chosen["notice"]:
                    _set_notice(sgg, edited, chosen["sources"], chosen.get("pick"))
                    st.rerun()
                with st.container(key="g2-next", horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
                    st.markdown('<p class="next-hint">다음 단계 <b>내 건물</b> · 주소의 대장과 이 공고 조건을 비교합니다</p>',
                                unsafe_allow_html=True)
                    if st.button("내 건물과 비교하기", type="primary", key="g-to-building",
                                 icon=":material/arrow_forward:", icon_position="right"):
                        _go(4)
                        st.rerun()

    if open_ != 4:
        _closed("g2addr", "내 건물", 4, check.address if check is not None else None)
    elif chosen is None:
        with ui.card("g2addr", "내 건물", chevron=True):
            st.caption(_LATER)
    else:
        shown = my_building.address_card(CHECK, "g2addr", "내 건물", chosen["notice"], chevron=True)
        if shown is not None:
            result.render(shown, chosen["notice"], chosen["sources"], key="g-s", note=ss.get(f"{CHECK}-note"))
    return open_


def _pick_body(sgg: str | None, label: str, res: nh.HuntResult | None, chosen) -> None:
    if res is None or not sgg:
        st.caption(_LATER)
        return
    reviewed = res.stage == "reviewed" and bool(res.notices)
    diagnostics(res)
    if reviewed:  # 검수된 공고가 이미 있다: 고르기만 하면 된다
        ids = [n.notice_id for n in res.notices]
        was = (chosen or {}).get("pick", "").removeprefix(f"{sgg}:")
        n = st.radio("공고", res.notices, key=f"g-reviewed-{sgg}", index=ids.index(was) if was in ids else 0,
                     format_func=lambda x: x.program_name or x.notice_id)
        if (chosen or {}).get("pick") != f"{sgg}:{n.notice_id}":
            _set_notice(sgg, n, [], pick=f"{sgg}:{n.notice_id}")
            st.session_state[OPEN] = 3
            st.rerun()
        return
    if res.stage != "search" or not res.candidates:
        _no_result(sgg, label, res.message)
        return
    st.caption(f"{res.message} 검색 출처는 {', '.join(nh.SOURCES)}입니다.")
    if res.followup_message:
        st.info(res.followup_message)
    _pick_and_extract(sgg, res)
    if st.button("다시 찾기", key="g-refresh", type="tertiary", icon=":material/refresh:"):
        _search(sgg, label, refresh=True)
        st.rerun()
    if chosen is None:
        st.caption("글을 골라 '조건 확인'을 누르면 공고에서 신청 조건을 뽑습니다.")
