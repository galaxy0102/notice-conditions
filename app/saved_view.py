"""전체 관리(회원 전용, 셸 S1 맨 아래 '전체 관리'): saved_works 한 표의 내역을 모아 보인다. 행은 S1 행과 같은 문법(제목·종류 배지·메타·칩 버튼).

공고·건물 목록은 시·도 › 시·군·구로 묶고, 안내문·보고서 틀은 따로 묶는다. 불러오면 그 종류의 화면(실무용)으로 간다.
공고: 불러오기(바로 작업 화면) · 공고 파일 내려받기 · 조건 편집 · 삭제.
모든 동작은 core/store/saved의 account_id 조건을 거친다(다른 계정의 행 id를 넘겨도 아무 일도 일어나지 않는다).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date

import streamlit as st

from app import account, home, state, tab_upload
from core import regions
from core.store import saved
from core.targets import SMS

EDIT_KEY = "sv-editing"  # 조건 편집 중인 저장 공고 id


def _group(sgg: str) -> tuple[str, str]:
    loc = regions.locate(sgg) if sgg else None
    if not loc:
        return ("지역 미상", "")
    return (loc[0], " ".join(x for x in loc[1:] if x) or loc[0])


def load_notice(s: saved.SavedNotice, screen: str = "region") -> None:
    """저장 공고로 작업 화면 상태를 만든다(다시 실행은 부르는 쪽). 셸 S1과 이 화면이 같이 쓴다."""
    st.session_state["reviewed"] = {"notice": s.notice, "origin": "saved"}
    home.select_buildings(s.sigungu_cd, s.notice.notice_id, screen=screen)


def load_list(item: saved.SavedList, screen: str = "region") -> None:
    """건물 목록: 지역·동을 고르고, 안내문에서 이 목록의 건물만 골라 둔다(건축물대장 조회는 저장된 대장으로 API 없이)."""
    st.session_state["letter_choices"] = {pk: {"include": True, "method": SMS} for pk in item.pks}
    st.session_state["letter_default_include"] = False  # 목록 밖 건물은 빼 둔다
    st.session_state["letter_list_label"] = item.label
    home.select_buildings(item.sigungu_cd, item.notice_id, item.bjdong_cds, screen=screen)


def load_template(kind: str) -> None:
    """틀을 쓰는 실무 화면으로. 지역을 아직 안 골랐으면 그 화면이 처음 화면으로 안내한다. 틀은 그 화면의 목록에 있다."""
    screen = "letters" if kind == "letter" else "report"
    st.session_state.update({state.MODE: "work", "stage": "work", "screen": screen, "report_from": "region"})


def load_general(w: saved.SavedWork) -> None:
    st.session_state.update({state.MODE: "general", "general.step": "result", "general.loaded": w.payload})


def _notice_row(aid: int, s: saved.SavedNotice) -> None:
    n = s.notice
    with st.container(key=f"sv-notice-{s.id}"):  # 행: 테두리 대신 구분선(ui.css)
        old = " :orange-badge[전년도 참고용]" if n.is_prev_year(date.today()) else ""
        st.markdown(f"**{s.title}** :blue-badge[공고]{old}")
        st.caption(f"{n.summary() or '판정 조건 없음(법정 기준)'} · 저장 {s.updated_at[:10]}")
        with st.container(horizontal=True):
            if st.button("불러오기", key=f"sv-load-{s.id}", icon=":material/play_arrow:"):
                load_notice(s)
                st.rerun()
            file = saved.notice_file(aid, s.id) if s.file_name else None
            if file:
                st.download_button("공고 파일", file[1], file_name=file[0], key=f"sv-file-{s.id}", icon=":material/download:",
                                   on_click="ignore")
            if st.button("조건 편집", key=f"sv-edit-{s.id}", icon=":material/edit:"):
                st.session_state[EDIT_KEY] = None if st.session_state.get(EDIT_KEY) == s.id else s.id
            with st.popover("삭제", icon=":material/delete:"):
                st.caption("저장한 공고와 올린 파일을 지웁니다. 되돌릴 수 없습니다.")
                if st.container(key=f"danger-del-{s.id}").button("삭제", key=f"sv-del-{s.id}", type="primary"):
                    saved.delete_notice(aid, s.id)
                    st.session_state.pop(EDIT_KEY, None)
                    st.rerun()
        if st.session_state.get(EDIT_KEY) == s.id:
            tab_upload.editor({"origin": "saved", "saved_id": s.id, "notice": n, "issues": [], "classify": {"repair": False},
                               "provider": "저장한 공고", "usage": "", "region": ""})


def _list_row(aid: int, item: saved.SavedList) -> None:
    basis = ":blue-badge[공고 기준]" if item.basis == "notice" else ":gray-badge[조례 기준]"
    with st.container(key=f"sv-list-{item.id}"):  # 행: 테두리 대신 구분선(ui.css)
        st.markdown(f"**{item.label}** :violet-badge[건물 목록] {basis}")
        st.caption(f"건물 {len(item.pks):,}건 · 읍·면·동 {len(item.bjdong_cds)}곳 · 저장 {item.updated_at[:10]}")
        with st.container(horizontal=True):
            if st.button("불러오기", key=f"sv-lload-{item.id}", icon=":material/play_arrow:",
                         help="지역·동을 고르고, 안내문에서 이 목록의 건물만 골라 둡니다. 건축물대장은 저장된 것을 써 API를 부르지 않습니다."):
                load_list(item)
                st.rerun()
            with st.popover("삭제", icon=":material/delete:"):
                st.caption("저장한 건물 목록을 지웁니다. 되돌릴 수 없습니다.")
                if st.container(key=f"danger-ldel-{item.id}").button("삭제", key=f"sv-ldel-{item.id}", type="primary"):
                    saved.delete_building_list(aid, item.id)
                    st.rerun()


def _template_row(aid: int, t: saved.SavedTemplate) -> None:
    with st.container(key=f"sv-tpl-{t.id}"):  # 행: 테두리 대신 구분선(ui.css)
        st.markdown(f"**{t.name}** :green-badge[{'안내문 틀' if t.kind == 'letter' else '보고서 틀'}]")
        st.caption(f"저장 {t.updated_at[:10]}")
        with st.container(horizontal=True):
            if st.button("불러오기", key=f"sv-tload-{t.id}", icon=":material/play_arrow:"):
                load_template(t.kind)
                st.rerun()
            with st.popover("삭제", icon=":material/delete:"):
                st.caption("저장한 틀을 지웁니다. 되돌릴 수 없습니다.")
                if st.container(key=f"danger-tdel-{t.id}").button("삭제", key=f"sv-tdel-{t.id}", type="primary"):
                    saved.delete_template(aid, t.id)
                    st.rerun()


def _general_row(aid: int, w: saved.SavedWork) -> None:
    with st.container(key=f"sv-gen-{w.id}"):  # 행: 테두리 대신 구분선(ui.css)
        st.markdown(f"**{w.title}** :blue-badge[일반인용 확인 결과]")
        st.caption(f"저장 {w.updated_at[:10]}")
        with st.container(horizontal=True):
            if st.button("불러오기", key=f"sv-gload-{w.id}", icon=":material/play_arrow:"):
                load_general(w)
                st.rerun()
            with st.popover("삭제", icon=":material/delete:"):
                st.caption("저장한 결과를 지웁니다. 되돌릴 수 없습니다.")
                if st.container(key=f"danger-gdel-{w.id}").button("삭제", key=f"sv-gdel-{w.id}", type="primary"):
                    saved.delete_work(aid, w.id)
                    st.rerun()


def render() -> None:
    """전체 관리(셸 S1 맨 아래 '전체 관리'): 조건 편집·공고 파일 내려받기까지."""
    st.button("뒤로", key="saved-back", icon=":material/arrow_back:", type="tertiary",
              on_click=lambda: st.session_state.update({state.MODE: None}))
    st.subheader("전체 관리")
    if not account.is_member():
        st.info("게스트는 작업을 저장하지 않습니다. 저장·불러오기는 로그인하거나 회원가입한 뒤에 쓸 수 있습니다.")
        return
    aid = account.current()["account_id"]
    notices, lists = saved.list_notices(aid), saved.list_building_lists(aid)
    templates = saved.list_templates(aid, "letter") + saved.list_templates(aid, "report")
    checks = [w for w in saved.list_works(aid, mode="general") if w.kind == "general_check"]
    if not notices and not lists and not templates and not checks:
        st.caption("저장한 작업이 아직 없습니다. 맨 위 제목을 눌러 실무용이나 일반인용을 골라 시작하세요.")
        return
    groups: dict[tuple[str, str], list] = defaultdict(list)
    for s in notices:
        groups[_group(s.sigungu_cd)].append(("notice", s))
    for item in lists:
        groups[_group(item.sigungu_cd)].append(("list", item))
    st.markdown(f"저장한 내역 · {len(notices)}개 공고 · {len(lists)}개 건물 목록 · {len(templates)}개 틀 · {len(checks)}개 확인 결과")
    if flash := st.session_state.pop("sv-flash", None):
        st.success(flash)
    for (sido, name), items in sorted(groups.items()):
        with st.expander(f"{sido} › {name} · {len(items)}건" if name != sido else f"{sido} · {len(items)}건", expanded=len(groups) <= 2):
            for kind, it in items:
                (_notice_row if kind == "notice" else _list_row)(aid, it)
    if templates:
        with st.expander(f"안내문·보고서 틀 · {len(templates)}건", expanded=not groups):
            for t in templates:
                _template_row(aid, t)
    if checks:
        with st.expander(f"일반인용 확인 결과 · {len(checks)}건", expanded=not groups):
            for w in checks:
                _general_row(aid, w)
