"""③ 안내문: 대상 좁히기 → 발송 방법(문자·이메일) 고르기 → 확인 → CSV 내려받기."""

from __future__ import annotations

import hashlib

import pandas as pd
import streamlit as st

from app.state import Ctx
from core import letters, targets
from core.evaluator import CANDIDATE, NEEDS_CHECK, REASON_TEXT, STATUS_LABEL
from core.llm import factory
from core.pipeline import RegionResult

EMAIL_TONES = ["official", "elder"]


def _kept(widget, label: str, key: str, default, options=None, **kw):
    """다른 화면에 다녀와도 필터 값이 남게 따로 보관한다(Streamlit은 안 그린 위젯의 값을 지운다)."""
    saved: dict = st.session_state.setdefault("letter_filters", {})
    wkey = f"lf-{key}"
    if wkey not in st.session_state:
        st.session_state[wkey] = saved.get(key, default)
    if options is not None:  # 지역이 바뀌어 사라진 선택지는 뺀다
        st.session_state[wkey] = [v for v in st.session_state[wkey] if v in options]
        value = widget(label, options, key=wkey, **kw)
    else:
        value = widget(label, key=wkey, **kw)
    saved[key] = value
    return value


def _priority_card(ctx: Ctx) -> None:
    n = ctx.notice
    if n is None or not (n.priority_rules or n.selection_method):
        st.caption("공고에서 뽑은 우선순위 기준이 없습니다. 아래에서 담당자가 조건을 정해 좁히세요.")
        return
    with st.container(border=True):
        st.markdown("**공고의 우선순위 기준** (참고용 · 자동으로 거르지 않습니다)")
        if n.selection_method:
            st.markdown(f"선정방식: {n.selection_method}")
        for rule in n.priority_rules:
            st.markdown(f"- {rule}")
        st.caption("대장으로 확인되는 항목만 아래 조건으로 적용하세요. 나머지는 담당자 확인이 필요합니다.")


def _filters(ctx: Ctx, df: pd.DataFrame) -> targets.Filters:
    status = _kept(
        st.multiselect, "판정 상태", "statuses", [CANDIDATE], options=list(targets.SENDABLE), format_func=STATUS_LABEL.get
    )
    f = targets.Filters(statuses=status)
    base = df[df["status"].isin(status)]
    with st.expander("조건 더 좁히기"):
        if NEEDS_CHECK in status:
            codes = sorted({c for cs in base["check_reasons"] for c in (cs or [])})
            f.reasons = _kept(
                st.multiselect, "확인필요 사유(비우면 전부)", "reasons", [], options=codes,
                format_func=lambda c: REASON_TEXT.get(c, c),
            )
        a, b = st.columns(2)
        with a:
            dongs = sorted({d for d in targets.column(base, "bjdongCd") if d})
            f.dongs = _kept(
                st.multiselect, "읍·면·동", "dongs", [], options=dongs, format_func=lambda d: ctx.bjdong_names.get(d, d)
            )
            f.uses = _kept(
                st.multiselect, "주용도", "uses", [], options=sorted(set(targets.column(base, "mainPurpsCdNm")) - {""})
            )
            f.structures = _kept(
                st.multiselect, "주구조", "structures", [], options=sorted(set(targets.column(base, "strctCdNm")) - {""})
            )
            f.address = _kept(st.text_input, "주소·건물명에 포함된 글자", "address", "")
        with b:
            f.max_floors = _kept(st.number_input, "지상층수 이하 (0=제한 없음)", "max_floors", 0, min_value=0, max_value=100)
            f.min_area = _kept(st.number_input, "연면적 ㎡ 이상 (0=제한 없음)", "min_area", 0.0, min_value=0.0)
            f.max_area = _kept(st.number_input, "연면적 ㎡ 이하 (0=제한 없음)", "max_area", 0.0, min_value=0.0)
            f.exclude_collective = _kept(st.checkbox, "집합건물 제외", "collective", False)
            if f.max_floors or f.min_area or f.max_area:
                st.caption("층수·면적이 대장에 없는 건물은 해당 조건을 켜면 빠집니다.")
    # 지도에서 고른 건물 중 지금 조회 결과에 있는 것만(다른 지역에서 고른 것은 무시)
    pins = set(st.session_state.get("letter_pins", set())) & set(targets.column(df, targets.PK))
    if pins and _kept(st.checkbox, f"지도에서 추가한 건물만 ({len(pins)}건)", "pins", True):
        f.pins = pins
    return f


def _bulk(choices: dict, pks: list[str], field: str, value) -> None:
    for pk in pks:
        choices.setdefault(pk, {"include": True, "method": targets.SMS})[field] = value
    st.session_state["letter_rev"] = st.session_state.get("letter_rev", 0) + 1  # 표를 새로 그린다


def _picker(rows: pd.DataFrame) -> pd.DataFrame:
    """발송 여부와 방법을 고르는 표. 선택은 대장PK별로 보관해 필터를 바꿔도 섞이지 않는다."""
    choices: dict = st.session_state.setdefault("letter_choices", {})
    pks = targets.column(rows, targets.PK).tolist()
    st.caption("아래 버튼은 지금 조건에 맞는 건물 전체에 적용됩니다.")
    with st.container(horizontal=True):
        st.button("모두 선택", on_click=_bulk, args=(choices, pks, "include", True))
        st.button("모두 해제", on_click=_bulk, args=(choices, pks, "include", False))
        st.button("모두 문자", on_click=_bulk, args=(choices, pks, "method", targets.SMS))
        st.button("모두 이메일", on_click=_bulk, args=(choices, pks, "method", targets.EMAIL))

    sig = hashlib.md5("|".join(pks).encode()).hexdigest()[:10]
    key = f"targets-{sig}-{st.session_state.get('letter_rev', 0)}"
    # 편집 중에는 표의 원본을 바꾸지 않는다(바꾸면 표가 처음 위치로 돌아간다)
    if key not in st.session_state or st.session_state.get("letter_base", (None,))[0] != key:
        picked = [choices.get(pk, {"include": True, "method": targets.SMS}) for pk in pks]
        base = pd.DataFrame(
            {
                "발송": [c["include"] for c in picked],
                "방법": [targets.METHOD_LABEL[c["method"]] for c in picked],
                "지번주소": rows["platPlc"],
                "상태": rows["status"].map(STATUS_LABEL),
                "주용도": targets.column(rows, "mainPurpsCdNm"),
                "지상층수": rows["grndFlrCnt"],
                "연면적(㎡)": rows["totArea"],
            }
        )
        st.session_state["letter_base"] = (key, base)
    edited = st.data_editor(
        st.session_state["letter_base"][1],
        hide_index=True,
        use_container_width=True,
        disabled=["지번주소", "상태", "주용도", "지상층수", "연면적(㎡)"],
        column_config={
            "발송": st.column_config.CheckboxColumn("발송"),
            "방법": st.column_config.SelectboxColumn("방법", options=list(targets.METHOD_LABEL.values()), required=True),
        },
        key=key,
    )
    code = {v: k for k, v in targets.METHOD_LABEL.items()}
    for pk, include, method in zip(pks, edited["발송"], edited["방법"]):
        choices[pk] = {"include": bool(include), "method": code[method]}
    return rows.assign(
        _include=[choices[p]["include"] for p in pks], _method=[choices[p]["method"] for p in pks]
    )


def _template(ctx: Ctx, tone: str) -> str:
    """공고·말투별 1회만 LLM을 부르고 세션에 캐시. 입력은 공고 조건과 말투뿐(건물 데이터 없음)."""
    stt = factory.status("write")
    cache: dict = st.session_state.setdefault("templates", {})
    key = (ctx.notice.notice_id if ctx.notice else "-", ctx.notice_edited, tone, stt.name, stt.model)
    regen = st.button(
        "문구 재생성", key=f"regen-{tone}",
        help=f"같은 공고·말투로 틀만 다시 만듭니다({stt.label})." + (" 샘플 모드에서는 내장 틀입니다." if stt.is_mock else ""),
    )
    if regen or key not in cache:
        with st.spinner("안내문 틀 만드는 중"):
            cache[key] = letters.make_template_llm(ctx.notice, tone, factory.get_provider("write"))
    template, warns, from_llm = cache[key]
    for w in warns:
        st.warning(w)
    st.caption("안내문 틀: " + ("AI가 만든 틀(빠진 항목 검사 통과)" if from_llm else "기본 틀"))
    return template


def render(ctx: Ctx, res: RegionResult | None) -> None:
    st.caption(
        "발송용 CSV 파일을 만듭니다. 실제 발송은 하지 않습니다. "
        "전화번호·이메일 주소는 이 시스템에 없어, 파일의 빈칸에 내부 자료를 연결해 쓰세요."
    )
    if res is None or res.df.empty:
        st.info("'지역 일괄 대조' 화면에서 먼저 '조회·판정'을 누르세요.")
        return
    closed = letters.closed_line(ctx.notice, ctx.eval_date)
    if closed:
        st.warning(
            f"접수가 마감된 공고입니다(마감 {ctx.notice.apply_end}). 안내문은 만들 수 있으며, "
            "안내문마다 맨 위에 마감된 공고라고 적습니다."
        )
    if ctx.notice is None:
        st.info("공고가 없어 접수기간·신청방법 등은 '(공고 확인 필요)'로 표시됩니다.")
    if ctx.test_mode:
        st.warning("시험용(다른 지역 공고) 결과입니다. 실제 발송용으로 쓰지 마세요.")

    st.markdown("##### 1. 대상 좁히기")
    _priority_card(ctx)
    rows = targets.apply(res.df, _filters(ctx, res.df))
    sendable = int(res.df["status"].isin(targets.SENDABLE).sum())
    st.markdown(f"조회 **{len(res.df):,}** → 안내 가능 **{sendable:,}** → 조건 적용 **{len(rows):,}**건")
    if rows.empty:
        st.info("조건에 맞는 건물이 없습니다. 판정 상태나 조건을 바꿔 보세요.")
        return

    st.markdown("##### 2. 발송 방법 고르기")
    picked = _picker(rows)
    chosen = picked[picked["_include"]]
    by = {m: chosen[chosen["_method"] == m].drop(columns=["_include", "_method"]) for m in targets.METHOD_LABEL}
    st.markdown(
        f"선택 **{len(chosen):,}**건 · 문자 **{len(by[targets.SMS]):,}**건 · 이메일 **{len(by[targets.EMAIL]):,}**건"
    )
    if chosen.empty:
        st.info("발송할 건물을 하나 이상 고르세요.")
        return
    dup = int(targets.column(chosen, "platPlc").duplicated().sum())
    if dup:
        st.warning(f"같은 지번주소가 겹치는 건물이 {dup}건 있습니다. 같은 사람에게 두 번 보내지 않는지 확인하세요.")

    st.markdown("##### 3. 문구 확인")
    ready: dict[str, str] = {}
    for method, label in targets.METHOD_LABEL.items():
        group = by[method]
        if group.empty:
            continue
        with st.container(border=True):
            st.markdown(f"**{label} 안내문**")
            if method == targets.SMS:
                tone = "sms"
            else:
                tone = st.radio("말투", EMAIL_TONES, format_func=letters.TONES.get, horizontal=True, key="email-tone")
            template = _template(ctx, tone)
            ready[method] = template
            with st.expander("틀 보기(자리표시자 포함)"):
                st.code(template, language=None)
            preview = targets.sendable_body(template, group.iloc[0].to_dict(), ctx.notice, ctx.eval_date)
            st.caption("1건 미리보기")
            st.text(preview)
            if method == targets.SMS:
                bodies = [
                    targets.sendable_body(template, r, ctx.notice, ctx.eval_date) for r in group.to_dict("records")
                ]
                long = sum(letters.sms_kind(b) == "LMS" for b in bodies)
                if long:
                    st.caption(f"{len(bodies):,}건 중 {long:,}건은 90바이트를 넘어 장문(LMS)입니다.")
            if letters.MISSING in preview:
                st.warning(f"'{letters.MISSING}' 항목이 있습니다. 공고 조건을 확인해 채운 뒤 보내세요.")

    st.markdown("##### 4. 내려받기")
    # 선택·문구가 바뀌면 다시 확인받는다
    seen = "|".join(f"{m}:{t}:{','.join(targets.column(by[m], targets.PK))}" for m, t in ready.items())
    ok = st.checkbox(
        "대상과 문구를 확인했습니다. (파일에는 '발송 전 담당자 검토' 문구가 들어가지 않습니다)",
        key=f"letter-ok-{hashlib.md5(seen.encode()).hexdigest()[:10]}",
    )
    notice, today = ctx.notice, ctx.eval_date
    tag = "_마감공고" if closed else ""
    cols = st.columns(len(ready))
    for col, (method, template) in zip(cols, ready.items()):
        label, group = targets.METHOD_LABEL[method], by[method]
        # 파일은 버튼을 누를 때만 만든다. 디스크에는 쓰지 않는다.
        col.download_button(
            f"{label}용 CSV ({len(group):,}건)",
            lambda g=group, t=template, m=method: targets.send_csv(g, t, notice, today, m),
            file_name=f"{ctx.sigungu_name}_{today.strftime('%Y%m%d')}_{label}안내{tag}.csv",
            mime="text/csv",
            on_click="ignore",
            disabled=not ok,
            key=f"download-{method}",
        )
