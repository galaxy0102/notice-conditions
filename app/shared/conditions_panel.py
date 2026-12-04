"""공고 조건 보기(원문 근거·새 탭 링크·연락처) + 선택적으로 판정 조건 직접 고치기. 기본 위젯만 쓴다.

일반인용 카드 「공고 조건」에서 쓴다(allow_direct_edit=True면 '조건 직접 고치기'를 접어 둔다).
실무용 검수 편집기(app/tab_upload.editor)는 기존 화면을 그대로 두기로 해 아직 이것을 쓰지 않는다.
"""

from __future__ import annotations

import html
from datetime import date

import streamlit as st

from app.tab_upload import FIELD_LABELS
from core.conditions import NoticeConditions


def contact(n: NoticeConditions, sources: list[tuple[str, str]] = ()) -> None:
    """신청 안내: 접수기간·접수처·문의처·신청방법·제출서류·공고 원문 링크(새 탭)."""
    c = n.contact
    lines = [(k, v) for k, v in (("접수기간", n.application_period), ("접수처", c.reception), ("문의처", c.inquiry),
                                 ("신청방법", c.apply_method), ("제출서류", ", ".join(c.documents))) if v]
    st.markdown("**신청 안내**")
    st.caption("공고 원문에서 뽑은 내용입니다." if lines else "공고에서 연락처·신청방법을 찾지 못했습니다.")
    for k, v in lines:
        st.markdown(
            f'<div class="contact-row"><span>{html.escape(k)}</span><p>{html.escape(v)}</p></div>',
            unsafe_allow_html=True,
        )
    links = list(sources) or [(u, u) for u in (n.source_urls or ([n.source_url] if n.source_url else []))]
    if links:
        st.markdown("공고 원문: " + " · ".join(f"[{t[:40]}]({u.replace('(', '%28').replace(')', '%29')})" for t, u in links))


def render(n: NoticeConditions, sources: list[tuple[str, str]], *, allow_direct_edit: bool, key: str) -> NoticeConditions:
    """조건 요약·접수 상태·원문 근거·신청 안내. 고쳤으면 고친 조건을 돌려준다(아니면 그대로)."""
    today = date.today()
    st.markdown(f"**{n.program_name or n.notice_id}**" + (" :orange-badge[전년도 참고용]" if n.is_prev_year(today) else ""))
    state, msg = n.period_status(today)
    (st.success if state == "OPEN" else st.warning)(msg)
    st.write("판정 조건: " + (n.summary() or "공고에 건물 조건이 없어 조례(없으면 법정) 기준으로 봅니다."))
    contact(n, sources)
    if n.evidence:
        with st.expander("원문 근거"):
            for k, v in n.evidence.items():
                st.markdown(f"**{FIELD_LABELS.get(k, k)}** · {v}")
    if not allow_direct_edit:
        return n
    with st.expander("조건 직접 고치기"), st.form(f"{key}-edit"):
        st.caption("공고 원문과 다르게 뽑혔을 때만 고치세요. 0은 조건이 없다는 뜻입니다.")
        years = st.number_input("경과연수(년 이상)", 0, 100, n.min_years or 0)
        floors = st.number_input("층수(이하)", 0, 100, n.max_floors or 0)
        area = st.number_input("연면적(㎡ 이하)", 0.0, 100000.0, float(n.max_area or 0))
        if st.form_submit_button("고친 조건으로 확인"):
            return NoticeConditions.model_validate(n.model_copy(update={
                "min_years": int(years) or None, "max_floors": int(floors) or None, "max_area": float(area) or None,
            }).model_dump())
    return n
