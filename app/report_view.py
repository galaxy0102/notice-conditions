"""보고서 만들기(단계 밖 별도 보기, 카드 하나). 안내문 단계 맨 아래 '보고서 만들기'로 열고 '작업 화면으로'로 닫는다.

- 자료: 3 안내문에서 고른 대상(report_basis)이 있으면 그것, 없으면 2 후보 건물의 조회 결과만.
- 틀 없이 기본 보고서: core.report.build(LLM 없음).
- 보고서 틀로 만들기: 틀 올리기(DOCX·PDF·HWP·HWPX) → 구조 미리보기 → 방향 서술 → AI 작성(고지) → 고치기 → Word.
  Word 파일은 render_docx(순수)로 만든다. 회원은 틀(구조)을 계정에 저장한다(templates, kind='report').
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from app import account, llm_notice, tab_region, ui
from app.state import Ctx
from core import doc_parse, report, targets
from core.llm import factory
from core.store import saved, usage


def basis(ctx: Ctx) -> tuple[report.ReportInput | None, str]:
    """보고서 자료와 그 출처 설명."""
    kept = st.session_state.get("report_basis")
    if kept and kept[0] == ctx.sigungu_cd:
        return kept[1], "3 안내문 단계에서 고른 발송 대상 기준"
    res, view = tab_region.current_view(ctx)
    if res is None or res.df.empty:
        return None, ""
    names = [ctx.bjdong_names.get(b, b) for b in view]
    dongs = "" if not names else names[0] if len(names) == 1 else f"{names[0]} 외 {len(names) - 1}개 동"
    data = report.ReportInput(
        region=f"{ctx.region_label} {dongs}".strip(), eval_date=ctx.eval_date, all_df=res.df,
        filtered=int(res.df["status"].isin(targets.SENDABLE).sum()), chosen=res.df.iloc[:0],
        by_method={}, filters=["발송 대상을 아직 고르지 않았습니다(3 안내문 단계)"], templates={},
        notice=ctx.notice, ordinance=ctx.ordinance, notice_edited=ctx.notice_edited, test_mode=ctx.test_mode,
        dong_names=ctx.bjdong_names, include_list=False,
    )
    return data, "건축물대장 조회 결과 전체(안내문 대상은 아직 고르지 않음)"


def _basic(ctx: Ctx, data: report.ReportInput) -> None:
    title = st.text_input("보고서 제목", value=report.ReportInput.title, key="rp-basic-title")
    author = st.text_input("작성 부서·작성자(선택)", key="rp-basic-author")
    opinion = st.text_area("담당자 의견(선택)", key="rp-basic-opinion", placeholder="예: 확인필요 건은 현장 확인 후 2차 발송 예정")
    include = st.checkbox(f"발송 대상 목록 붙이기(최대 {report.LIST_LIMIT}건)", value=data.include_list, key="rp-basic-list",
                          disabled=data.chosen.empty)
    s = report.ReportInput(**{**data.__dict__, "title": title.strip() or report.ReportInput.title, "author": author,
                              "opinion": opinion, "include_list": include and not data.chosen.empty})
    st.download_button(
        "기본 보고서 내려받기 (Word)", lambda: report.build(s),
        file_name=f"{ctx.sigungu_name}_{ctx.eval_date:%Y%m%d}_안내대상_보고.docx",
        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document", on_click="ignore", key="rp-basic-dl", type="primary", icon=":material/download:",
    )


def _summary(doc: doc_parse.Doc) -> str:
    kinds = [b.kind for b in doc.blocks]
    tables = [f"{len(b.rows)}×{max(map(len, b.rows), default=0)}" for b in doc.blocks if b.kind == "table"]
    return (f"제목 {kinds.count('heading')}개 · 문단 {kinds.count('para')}개 · 표 {len(tables)}개"
            + (f"({', '.join(tables)})" if tables else ""))


def _pick_template(ss) -> None:
    """올린 파일 또는 저장한 틀 → ss['rp_doc'] = (이름, Doc)."""
    up = st.file_uploader("보고서 틀 올리기 (8MB 이하)", type=["docx", "hwpx", "hwp", "pdf"], key="rp-file",
                          help="HWP는 LibreOffice로 바꿔 읽습니다. 표 구조가 깨지면 HWPX·DOCX로 저장해 올려 주세요.")
    if up is not None and ss.get("rp_upload", (None,))[0] != up.name:
        ss["rp_upload"] = (up.name, up.getvalue())
    if account.is_member():
        mine = {t.id: t for t in saved.list_templates(account.current()["account_id"], "report")}
        if mine:
            c, d, e = st.columns([3, 1, 1], vertical_alignment="bottom")
            pick = c.selectbox("저장한 보고서 틀", list(mine), format_func=lambda i: mine[i].name, key="rp-pick")
            if d.button("불러오기", key="rp-load"):
                ss["rp_doc"] = (mine[pick].name, doc_parse.from_json(mine[pick].body))
                ss.pop("rp_filled", None)
            if e.button("지우기", key="rp-del"):
                saved.delete_template(account.current()["account_id"], pick)
                st.rerun()
    upload = ss.get("rp_upload")
    if upload and ss.get("rp_parsed") != upload[0]:
        ss["rp_parsed"] = upload[0]
        try:
            ss["rp_doc"] = (upload[0], doc_parse.parse(*upload))
            ss.pop("rp_filled", None)
        except doc_parse.DocError as e:
            st.error(str(e))
            ss.pop("rp_doc", None)


def _edit(filled: doc_parse.Doc, rev: int) -> doc_parse.Doc:
    """AI가 채운 블록을 화면에서 고친다(고친 값으로 Word를 만든다)."""
    out = []
    for i, b in enumerate(filled.blocks):
        key = f"rp-b{rev}-{i}"
        if b.kind == "heading":
            out.append(doc_parse.Heading(st.text_input(f"제목 {i + 1}", b.text, key=key), b.level))
        elif b.kind == "para":
            out.append(doc_parse.Para(st.text_area(f"문단 {i + 1}", b.text, key=key, height=90)))
        else:
            st.caption(f"표 {i + 1}")
            df = st.data_editor(pd.DataFrame(b.rows, dtype=str), hide_index=True, use_container_width=True, key=key)
            out.append(doc_parse.Table(df.fillna("").astype(str).values.tolist()))
    return doc_parse.Doc(out)


def _from_template(ctx: Ctx, data: report.ReportInput) -> None:
    ss = st.session_state
    _pick_template(ss)
    got = ss.get("rp_doc")
    if not got:
        st.caption("틀을 올리면 구조(제목·문단·표)를 읽어 보여 줍니다.")
        return
    name, doc = got
    st.caption(f"틀 '{name}': {_summary(doc)}")
    for w in doc.warnings:
        st.warning(w)
    if account.is_member():
        a, b = st.columns([3, 1], vertical_alignment="bottom")
        tname = a.text_input("이 틀을 계정에 저장(이름)", key="rp-save-name").strip()
        if b.button("틀 저장", key="rp-save", disabled=not tname):
            saved.save_template(account.current()["account_id"], "report", tname, doc_parse.to_json(doc), {"file": name})
            st.toast(f"'{tname}' 보고서 틀을 저장했습니다.")
    else:
        st.caption("로그인하면 보고서 틀을 계정에 저장해 두고 다시 쓸 수 있습니다.")

    direction = st.text_area("작성 방향", key="rp-direction", height=90,
                             placeholder="예: 과장님 보고용, 확인필요 건의 현장 확인 계획을 강조, 한 쪽 분량")
    st.caption("AI에는 틀의 글과 구조, 위 방향, 집계(건수·조건·유의사항)만 보냅니다. 주소·대장 번호 같은 건물 정보는 보내지 않습니다.")
    stt = factory.status("write")
    if stt.is_mock:
        st.info(f"샘플 모드입니다({stt.reason}). AI 대신 '[샘플]' 글로 채웁니다.")
    if llm_notice.button("AI로 보고서 쓰기", key="rp-ai", mock=stt.is_mock):
        try:
            usage.guard("llm_call")
        except usage.LimitExceeded as e:
            st.error(str(e))
        else:
            with st.spinner("AI가 틀에 맞춰 쓰는 중"):
                filled, warns, _ = report.plan_llm(doc, report.facts(data), direction, factory.get_provider("write"))
            ss["rp_filled"], ss["rp_warn"] = filled, warns
            ss["rp_rev"] = ss.get("rp_rev", 0) + 1
    if "rp_filled" not in ss:
        return
    for w in ss.get("rp_warn", []):
        st.warning(w)
    st.markdown("**고치기** (고친 내용으로 Word를 만듭니다)")
    edited = _edit(ss["rp_filled"], ss.get("rp_rev", 0))
    title = st.text_input("보고서 제목", value=report.ReportInput.title, key="rp-title")
    st.download_button(
        "보고서 내려받기 (Word)", lambda: report.render_docx(edited, title.strip() or report.ReportInput.title),
        file_name=f"{ctx.sigungu_name}_{ctx.eval_date:%Y%m%d}_보고서.docx",
        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document", on_click="ignore", key="rp-dl",
    )


def render(ctx: Ctx) -> None:
    ss = st.session_state
    if st.button("작업 화면으로", key="report-back", type="tertiary", icon=":material/arrow_back:"):
        ss["screen"] = ss.get("report_from", "region")
        st.rerun()
    with ui.card("report", "보고서 만들기"):
        data, source = basis(ctx)
        if data is None:
            st.info("먼저 '2 후보 건물' 단계에서 건축물대장을 조회하세요.")
            return
        st.caption(f"자료: {source}. 보고서는 Word(.docx)로만 만듭니다.")
        basic, tpl = st.tabs(["틀 없이 기본 보고서", "보고서 틀로 만들기"])
        with basic:
            _basic(ctx, data)
        with tpl:
            _from_template(ctx, data)
