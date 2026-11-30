"""③ 안내문: 대상 좁히기 → 발송 방법(문자·이메일) 고르기 → 확인 → CSV 내려받기 → 상급자 보고서."""

from __future__ import annotations

import hashlib

import pandas as pd
import streamlit as st

from app.state import Ctx
from core import letters, report, targets
from core.evaluator import CANDIDATE, NEEDS_CHECK, REASON_TEXT, STATUS_LABEL
from core.llm import factory
from core.pipeline import RegionResult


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


def _rule(ctx: Ctx, base: pd.DataFrame, name: str) -> targets.Rule:
    kind = targets.FIELDS[name][1]
    r = targets.Rule(name)
    with st.container(border=True):
        left, right = st.columns([3, 1], vertical_alignment="bottom")
        with left:
            if kind == "choice":
                n = targets.counts(base, name)

                def shown(v: str) -> str:
                    if name == "읍·면·동":
                        label = ctx.bjdong_names.get(v, v)
                    elif name == "확인필요 사유":
                        label = REASON_TEXT.get(v, v)
                    else:
                        label = v
                    return f"{label} ({n.get(v, 0):,})"

                r.values = _kept(st.multiselect, name, f"v-{name}", [], options=list(n), format_func=shown)
            elif kind == "number":
                a, b = st.columns(2)
                with a:
                    r.low = _kept(st.number_input, f"{name} 최소", f"lo-{name}", None, min_value=0.0, placeholder="제한 없음")
                with b:
                    r.high = _kept(st.number_input, f"{name} 최대", f"hi-{name}", None, min_value=0.0, placeholder="제한 없음")
            else:
                r.text = _kept(st.text_input, f"{name}에 포함된 글자(쉼표로 여러 개)", f"t-{name}", "")
        with right:
            r.exclude = _kept(st.checkbox, "해당 건물 빼기", f"x-{name}", False)
    return r


def _filters(ctx: Ctx, df: pd.DataFrame) -> targets.Filters:
    status = _kept(
        st.multiselect, "판정 상태", "statuses", [CANDIDATE], options=list(targets.SENDABLE), format_func=STATUS_LABEL.get
    )
    f = targets.Filters(statuses=status)
    base = df[df["status"].isin(status)]
    names = _kept(
        st.multiselect, "필터할 항목 추가", "fields", [], options=list(targets.FIELDS),
        placeholder="엑셀의 열 필터처럼, 거를 항목을 고르세요",
    )
    f.rules = [_rule(ctx, base, name) for name in names]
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


def _set_template(method: str, text: str, source: str) -> None:
    """편집창 내용을 새 글로 바꾼다."""
    store: dict = st.session_state.setdefault("letter_templates", {})
    rev = store.get(method, {}).get("rev", 0) + 1
    store[method] = {"text": letters.editable(text), "source": source, "rev": rev}


def _load_builtin(method: str) -> None:
    tone = st.session_state[f"tone-{method}"]
    _set_template(method, letters.BUILTIN[tone], f"기본 틀 · {letters.TONES[tone]}")


def _load_file(method: str) -> None:
    up = st.session_state.get(f"upload-{method}")
    if up is None:
        return
    raw = up.getvalue()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp949", errors="replace")
    _set_template(method, text, f"불러온 파일 · {up.name}")


def _ask_ai(ctx: Ctx, method: str) -> None:
    tone = st.session_state[f"tone-{method}"]
    request = st.session_state.get(f"request-{method}", "")
    with st.spinner("AI가 문구를 만드는 중"):
        text, error, used = letters.draft_template_llm(ctx.notice, tone, factory.get_provider("write"), request)
    if error:
        st.error(f"AI 문구를 만들지 못했습니다: {error}")
    elif not used:
        st.info("지금은 샘플 모드라 AI를 부르지 않았습니다. 아래 키 설정을 확인하세요.")
    else:
        _set_template(method, text, "AI 초안")
        st.session_state.get("letter_templates")[method]["request"] = request


def _insert(method: str) -> None:
    item = st.session_state[f"insert-{method}"]
    cur = st.session_state["letter_templates"][method]["text"]
    _set_template(method, f"{cur} {{{item}}}", "직접 수정")


def _editor(ctx: Ctx, method: str) -> str | None:
    """틀 고르기 → (선택) AI 생성 → 직접 수정. 쓸 수 있으면 틀을, 문제가 있으면 None."""
    tones = letters.SMS_TONES if method == targets.SMS else letters.EMAIL_TONES
    store: dict = st.session_state.setdefault("letter_templates", {})
    if f"tone-{method}" not in st.session_state:
        st.session_state[f"tone-{method}"] = st.session_state.get(f"tone-saved-{method}", tones[0])
    st.selectbox(
        "기본 틀 고르기", tones, format_func=letters.TONES.get, key=f"tone-{method}", on_change=_load_builtin, args=(method,)
    )
    st.session_state[f"tone-saved-{method}"] = st.session_state[f"tone-{method}"]
    if method not in store:
        _load_builtin(method)

    stt = factory.status("write")
    with st.expander("AI로 문구 만들기"):
        st.text_area(
            "원하는 방향(선택)", key=f"request-{method}", height=80,
            placeholder="예: 어르신이 읽기 쉽게, 무료라는 점을 앞에, 세 문장 이내",
        )
        st.caption("AI에는 공고의 접수 정보와 위 요청만 보냅니다. 요청에 이름·연락처를 적지 마세요.")
        if stt.is_mock:
            st.warning(f"샘플 모드입니다({stt.reason}). .env에 AI 설정을 넣고 앱을 다시 켜면 쓸 수 있습니다.")
        if st.button("AI로 만들기", key=f"ai-{method}", disabled=stt.is_mock):
            _ask_ai(ctx, method)

    cur = store[method]
    st.caption(f"현재 문구: {cur['source']}")
    key = f"edit-{method}-{cur['rev']}"
    if key not in st.session_state:
        st.session_state[key] = cur["text"]
    text = st.text_area(
        "문구 직접 수정 (고친 뒤 Ctrl+Enter 또는 바깥 클릭)", key=key, height=120 if method == targets.SMS else 360
    )
    if text != cur["text"]:
        cur.update(text=text, source="직접 수정")
    a, b = st.columns([3, 1], vertical_alignment="bottom")
    a.selectbox(
        "건물마다 바뀌는 항목", [*letters.BUILDING_PLACEHOLDERS, *letters.NOTICE_PLACEHOLDERS, letters.STATUS_PLACEHOLDER],
        key=f"insert-{method}", help="{ } 로 감싼 항목은 건물·공고 값으로 바뀝니다.",
    )
    b.button("끝에 넣기", key=f"insert-run-{method}", on_click=_insert, args=(method,))
    with st.expander("내 틀 저장·불러오기"):
        st.download_button(
            "지금 문구를 파일로 저장", cur["text"].encode("utf-8-sig"),
            file_name=f"안내문틀_{targets.METHOD_LABEL[method]}.txt", mime="text/plain", on_click="ignore",
            key=f"save-{method}",
        )
        st.file_uploader("저장한 틀 불러오기(.txt)", type=["txt"], key=f"upload-{method}", on_change=_load_file, args=(method,))

    errors, notes = letters.check_edited(cur["text"])
    for n in notes:
        st.warning(n)
    for e in errors:
        st.error(e)
    return None if errors else cur["text"]


def _report(ctx: Ctx, res: RegionResult, filters: targets.Filters, filtered: int,
            chosen: pd.DataFrame, by: dict, ready: dict[str, str], ok: bool) -> None:
    """5. 상급자에게 올릴 Word 보고서."""
    st.markdown("##### 5. 상급자 보고서")
    skipped = [targets.METHOD_LABEL[m] for m, g in by.items() if not g.empty and m not in ready]
    if skipped:
        st.caption(f"{'·'.join(skipped)} 문구의 문제를 고치면 보고서를 만들 수 있습니다.")
        return
    title = _kept(st.text_input, "보고서 제목", "report-title", report.ReportInput.title)
    author = _kept(st.text_input, "작성 부서·작성자(선택)", "report-author", "")
    opinion = _kept(st.text_area, "담당자 의견(선택)", "report-opinion", "",
                    placeholder="예: 확인필요 건은 현장 확인 후 2차 발송 예정")
    include_list = _kept(st.checkbox, f"발송 대상 목록 붙이기(최대 {report.LIST_LIMIT}건)", "report-list", True)
    failed = st.session_state["failed"].get(ctx.sigungu_cd, {})
    codes = sorted(set(targets.column(res.df, "bjdongCd")) - {""})
    names = [ctx.bjdong_names.get(c, c) for c in codes]
    dongs = "" if not names else names[0] if len(names) == 1 else f"{names[0]} 외 {len(names) - 1}개 동"
    data = report.ReportInput(
        region=f"{ctx.region_label} {dongs}".strip(),
        eval_date=ctx.eval_date,
        all_df=res.df,
        filtered=filtered,
        chosen=chosen,
        by_method=by,
        filters=report.describe_filters(filters, ctx.bjdong_names),
        templates=ready,
        notice=ctx.notice,
        ordinance=ctx.ordinance,
        notice_edited=ctx.notice_edited,
        test_mode=ctx.test_mode,
        dong_names=ctx.bjdong_names,
        failed_dongs=[ctx.bjdong_names.get(c, c) for c in failed],
        title=title.strip() or report.ReportInput.title,
        author=author,
        opinion=opinion,
        include_list=include_list,
    )
    st.download_button(
        "보고서 내려받기 (Word)",
        lambda: report.build(data),
        file_name=f"{ctx.sigungu_name}_{ctx.eval_date.strftime('%Y%m%d')}_안내대상_보고.docx",
        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        on_click="ignore",
        disabled=not ok,
        key="download-report",
    )
    if not ok:
        st.caption("위의 '대상과 문구를 확인했습니다'를 체크하면 내려받을 수 있습니다.")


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
    filters = _filters(ctx, res.df)
    rows = targets.apply(res.df, filters)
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
            template = _editor(ctx, method)
            if template is None:
                st.caption("위 문제를 고치면 미리보기와 내려받기가 열립니다.")
                continue
            ready[method] = template
            i = 0
            if len(group) > 1:
                i = st.number_input(
                    f"미리 볼 건물 순번(1~{len(group):,})", 1, len(group), 1, key=f"preview-{method}-{len(group)}"
                ) - 1
            preview = targets.sendable_body(template, group.iloc[int(i)].to_dict(), ctx.notice, ctx.eval_date)
            st.caption("1건 미리보기")
            st.text(preview)
            if method == targets.SMS:
                bodies = [
                    targets.sendable_body(template, r, ctx.notice, ctx.eval_date) for r in group.to_dict("records")
                ]
                long = sum(letters.sms_kind(b) == "LMS" for b in bodies)
                st.caption(f"이 문자는 {letters.sms_bytes(preview):,}바이트 · {len(bodies):,}건 중 장문(LMS) {long:,}건")
            if letters.MISSING in preview:
                st.warning(f"'{letters.MISSING}' 항목이 있습니다. 공고 조건을 확인해 채운 뒤 보내세요.")

    if not ready:
        return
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
    _report(ctx, res, filters, len(rows), chosen.drop(columns=["_include", "_method"]), by, ready, ok)
