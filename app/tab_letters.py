"""3단계 안내문: 카드 「보낼 건물」 → 「보낼 방법」(문자·이메일) → 「문구」 → 「내려받기」(CSV). 보고서는 단계 밖 보기(report_view)."""

from __future__ import annotations

import hashlib
import re

import pandas as pd
import streamlit as st

from app import account, close_on_pick, llm_notice, template_editor, ui
from app.state import Ctx
from core.store import saved, usage
from core import doc_parse, letters, report, targets
from core.evaluator import CANDIDATE, NEEDS_CHECK, REASON_TEXT, label_of, status_labels
from core.llm import factory
from core.pipeline import RegionResult

TPL_KEY = "letter-tpl"  # 블록 편집기 글: session_state[f"{TPL_KEY}-{method}-{rev}-text"]


def pick_numbers(text: str, n: int) -> set[int]:
    """'1-30, 45, 50~60' → 0부터 센 번호 집합. 비우면 모두. 범위를 벗어나거나 읽을 수 없으면 ValueError."""
    if not text.strip():
        return set(range(n))
    out: set[int] = set()
    for part in re.split(r"[,\s]+", re.sub(r"\s*[-~]\s*", "-", text.strip())):
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
        if not m:
            raise ValueError(f"'{part}'를 읽지 못했습니다. 예: 1-30, 45")
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        a, b = min(a, b), max(a, b)
        if a < 1 or b > n:
            raise ValueError(f"번호는 1~{n} 사이로 쓰세요('{part}').")
        out.update(range(a - 1, b))
    return out


def _kept(widget, label: str, key: str, default, options=None, **kw):
    """다른 화면에 다녀와도 필터 값이 남게 따로 보관한다(Streamlit은 안 그린 위젯의 값을 지운다)."""
    saved: dict = st.session_state.setdefault("letter_filters", {})
    wkey = f"lf-{key}"
    if wkey not in st.session_state:
        st.session_state[wkey] = saved.get(key, default)
    if kw.get("step") == 1 and isinstance(st.session_state.get(wkey), float):  # 층수·연수는 자연수
        st.session_state[wkey] = int(st.session_state[wkey])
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
    with st.container(key="letter-priority"):
        st.markdown("**공고의 우선순위 기준** (참고용이며 자동으로 거르지 않습니다)")
        if n.selection_method:
            st.markdown(f"선정방식: {n.selection_method}")
        for rule in n.priority_rules:
            st.markdown(f"- {rule}")
        st.caption("대장으로 확인되는 항목만 아래 조건으로 적용하세요. 나머지는 담당자 확인이 필요합니다.")


def _rule(ctx: Ctx, base: pd.DataFrame, name: str) -> targets.Rule:
    kind = targets.FIELDS[name][1]
    r = targets.Rule(name)
    with st.container(key=f"letter-rule-{name}"):  # 카드 안이라 테두리 대신 구분선(ui.css)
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
                whole = name in {"지상층수", "경과연수"}  # 연면적만 소수. 층·연수는 자연수
                bound = {"min_value": 0, "step": 1} if whole else {"min_value": 0.0, "step": 0.01}
                a, b = st.columns(2)
                with a:
                    r.low = _kept(st.number_input, f"{name} 최소", f"lo-{name}", None, placeholder="제한 없음", **bound)
                with b:
                    r.high = _kept(st.number_input, f"{name} 최대", f"hi-{name}", None, placeholder="제한 없음", **bound)
            else:
                r.text = _kept(st.text_input, f"{name}에 포함된 글자(쉼표로 여러 개)", f"t-{name}", "")
        with right:
            r.exclude = _kept(st.toggle, "해당 건물 빼기", f"x-{name}", False)
    return r


def _filters(ctx: Ctx, df: pd.DataFrame) -> targets.Filters:
    # 선택지가 적은 것은 펼침 창 없는 pills로(고르면 바로 반영). 값이 많은 목록은 close_on_pick이 고를 때 닫는다
    status = _kept(
        st.pills, "판정 상태", "statuses", [CANDIDATE], options=list(targets.SENDABLE), selection_mode="multi",
        format_func=status_labels(ctx.basis).get,
    )
    f = targets.Filters(statuses=status)
    base = df[df["status"].isin(status)]
    names = _kept(
        st.pills, "필터할 항목 추가", "fields", [], options=list(targets.FIELDS), selection_mode="multi",
        help="엑셀의 열 필터처럼, 거를 항목을 고르세요",
    )
    f.rules = [_rule(ctx, base, name) for name in names]
    # 지도에서 고른 건물 중 지금 조회 결과에 있는 것만(다른 지역에서 고른 것은 무시)
    pins = set(st.session_state.get("letter_pins", set())) & set(targets.column(df, targets.PK))
    if pins and _kept(st.checkbox, f"지도에서 추가한 건물만 ({len(pins)}건)", "pins", True):
        f.pins = pins
    return f


def _default() -> dict:
    """아직 손대지 않은 건물의 선택. 저장한 건물 목록을 불러왔으면 목록 밖 건물은 빼 둔다."""
    return {"include": st.session_state.get("letter_default_include", True), "method": targets.SMS}


def _bulk(choices: dict, pks: list[str], field: str, value) -> None:
    for pk in pks:
        choices.setdefault(pk, _default())[field] = value
    st.session_state["letter_rev"] = st.session_state.get("letter_rev", 0) + 1  # 표를 새로 그린다


def _picker(rows: pd.DataFrame) -> pd.DataFrame:
    """발송 여부와 방법을 고르는 표. 선택은 대장PK별로 보관해 필터를 바꿔도 섞이지 않는다."""
    choices: dict = st.session_state.setdefault("letter_choices", {})
    pks = targets.column(rows, targets.PK).tolist()
    st.caption("아래 버튼은 지금 조건에 맞는 건물 전체에 적용됩니다.")
    pick, send = st.columns(2, gap="large")
    with pick:
        st.caption("보낼 건물")
        with st.container(horizontal=True):
            st.button("모두 선택", on_click=_bulk, args=(choices, pks, "include", True))
            st.button("모두 해제", on_click=_bulk, args=(choices, pks, "include", False))
    with send:
        st.caption("보내는 방법")
        with st.container(horizontal=True):
            st.button("모두 문자", on_click=_bulk, args=(choices, pks, "method", targets.SMS))
            st.button("모두 이메일", on_click=_bulk, args=(choices, pks, "method", targets.EMAIL))

    sig = hashlib.md5("|".join(pks).encode()).hexdigest()[:10]
    rng = st.text_input(
        "번호로 고르기", key="letter-range", placeholder="예: 1-30, 45, 50-60 · 표의 번호만 발송으로 표시합니다"
    )
    if rng.strip():
        try:
            on = pick_numbers(rng, len(pks))
        except ValueError as e:
            st.error(str(e))
        else:  # 번호나 대상이 바뀔 때만 적용한다(그 뒤 표에서 하나씩 고친 것은 남긴다)
            if st.session_state.get("letter-range-done") != (rng, sig):
                st.session_state["letter-range-done"] = (rng, sig)
                for i, pk in enumerate(pks):
                    choices.setdefault(pk, _default())["include"] = i in on
                st.session_state["letter_rev"] = st.session_state.get("letter_rev", 0) + 1
    key = f"targets-{sig}-{st.session_state.get('letter_rev', 0)}"
    # 편집 중에는 표의 원본을 바꾸지 않는다(바꾸면 표가 처음 위치로 돌아간다)
    if key not in st.session_state or st.session_state.get("letter_base", (None,))[0] != key:
        picked = [choices.get(pk, _default()) for pk in pks]
        base = pd.DataFrame(
            {
                "번호": range(1, len(pks) + 1),
                "발송": [c["include"] for c in picked],
                "방법": [targets.METHOD_LABEL[c["method"]] for c in picked],
                "지번주소": rows["platPlc"],
                "상태": [label_of(r) for _, r in rows.iterrows()],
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
        disabled=["번호", "지번주소", "상태", "주용도", "지상층수", "연면적(㎡)"],
        column_config={
            "번호": st.column_config.NumberColumn(width="small"),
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


def _decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp949", errors="replace")


def _load_file(method: str) -> None:
    up = st.session_state.get(f"upload-{method}")
    if up is None:
        return
    _set_template(method, _decode(up.getvalue()), f"불러온 파일 · {up.name}")


def _example(method: str) -> str:
    """AI에 형식·말투 참고로 보낼, 담당자가 올린 기존 안내문의 글."""
    up = st.session_state.get(f"example-{method}")
    if up is None:
        return ""
    if up.name.lower().endswith(".txt"):
        return _decode(up.getvalue())
    return doc_parse.text(doc_parse.parse(up.name, up.getvalue()))


def _ask_ai(ctx: Ctx, method: str) -> None:
    try:
        usage.guard("llm_call")
    except usage.LimitExceeded as e:
        st.error(str(e))
        return
    tone = st.session_state[f"tone-{method}"]
    request = st.session_state.get(f"request-{method}", "")
    try:
        example = _example(method)
    except doc_parse.DocError as e:
        st.error(f"올린 안내문을 읽지 못했습니다: {e}")
        return
    with st.spinner("AI가 문구를 만드는 중"):
        text, error, used = letters.draft_template_llm(ctx.notice, tone, factory.get_provider("write"), request, example)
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
    _set_template(method, f"{cur} {{{{{item}}}}}", "직접 수정")


def _switch_editor(method: str) -> None:
    """글 상자 ↔ 블록 편집기를 바꿀 때, 떠나는 쪽의 지금 글로 두 편집기를 새로 그린다."""
    cur = st.session_state["letter_templates"][method]
    leaving_blocks = not st.session_state[f"blocks-{method}"]
    key = f"{TPL_KEY}-{method}-{cur['rev']}-text" if leaving_blocks else f"edit-{method}-{cur['rev']}"
    text = st.session_state.get(key, cur["text"])
    _set_template(method, text, "직접 수정" if text != cur["text"] else cur["source"])


def _block_overrides() -> dict[str, str]:
    """공고·판정 블록에서 고친 문구. 비우면 공고·판정 원문을 쓴다. 건물 블록은 넣지 않는다."""
    raw = st.session_state.get("letter_block_text") or {}
    allowed = set(letters.NOTICE_PLACEHOLDERS) | {letters.STATUS_PLACEHOLDER}
    return {k: str(v).strip() for k, v in raw.items() if k in allowed and str(v).strip()}


def _blocks(ctx: Ctx, method: str, cur: dict, sample: dict) -> str:
    """블록(주소·접수기간 …)을 눌러 커서 자리에 넣는 편집기. 공고·판정 내용은 옆 칸에서 고친다."""
    values = letters.notice_values(ctx.notice) | letters.building_values(sample) | {
        letters.STATUS_PLACEHOLDER: letters.STATUS_PHRASE.get(sample.get("status"), letters.STATUS_PHRASE[CANDIDATE])
    }
    over = _block_overrides()
    groups = [("건물", letters.BUILDING_PLACEHOLDERS, False), ("공고", letters.NOTICE_PLACEHOLDERS, True),
              ("판정", (letters.STATUS_PLACEHOLDER,), True)]
    key = f"{TPL_KEY}-{method}-{cur['rev']}"
    st.session_state.setdefault(f"{key}-text", cur["text"])
    return template_editor.editor(key, [
        {"name": name, "items": [{"k": k, "s": over.get(k) or values[k], "e": edit} for k in keys]}
        for name, keys, edit in groups
    ])


def _editor(ctx: Ctx, method: str, sample: dict) -> str | None:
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
        st.file_uploader("전에 쓰던 안내문 올리기(선택 · 형식과 말투 참고 · 8MB 이하)", type=["txt", "docx", "hwp", "hwpx", "pdf"],
                         key=f"example-{method}")
        st.caption("AI에는 공고의 접수 정보, 위 요청, 올린 안내문의 글만 보냅니다. 건물 정보는 보내지 않습니다. "
                   "요청이나 올린 글에 이름·연락처가 있으면 지우고 보내세요.")
        if stt.is_mock:
            st.warning(f"샘플 모드입니다({stt.reason}). .env에 AI 설정을 넣고 앱을 다시 켜면 쓸 수 있습니다.")
        if llm_notice.button("AI로 만들기", key=f"ai-{method}", mock=stt.is_mock, disabled=stt.is_mock):
            _ask_ai(ctx, method)

    cur = store[method]
    st.caption(f"현재 문구: {cur['source']}")
    blocks = st.toggle(
        "블록 편집기로 쓰기", key=f"blocks-{method}", on_change=_switch_editor, args=(method,),
        help="주소·접수기간 같은 블록을 눌러 커서 자리에 넣습니다. 끌어다 놓아도 됩니다.",
    )
    if blocks:
        text = _blocks(ctx, method, cur, sample)
    else:
        key = f"edit-{method}-{cur['rev']}"
        if key not in st.session_state:
            st.session_state[key] = cur["text"]
        text = st.text_area(
            "문구 직접 수정 (고친 뒤 Ctrl+Enter 또는 바깥 클릭)", key=key, height=120 if method == targets.SMS else 360
        )
    if text != cur["text"]:
        cur.update(text=text, source="직접 수정")
    if not blocks:
        a, b = st.columns([3, 1], vertical_alignment="bottom")
        a.selectbox(
            "건물마다 바뀌는 항목", [*letters.BUILDING_PLACEHOLDERS, *letters.NOTICE_PLACEHOLDERS, letters.STATUS_PLACEHOLDER],
            key=f"insert-{method}", help="{{ }} 로 감싼 항목은 건물·공고 값으로 바뀝니다.",
        )
        b.button("끝에 넣기", key=f"insert-run-{method}", on_click=_insert, args=(method,))
    with st.expander("내 틀 저장·불러오기"):
        if account.is_member():
            _saved_templates(method, cur)
        else:
            st.caption("로그인하면 틀을 계정에 저장해 두고 다시 불러올 수 있습니다. 지금은 파일로만 저장·불러오기 됩니다.")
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


def _saved_templates(method: str, cur: dict) -> None:
    """계정에 저장한 안내문 틀(templates, kind='letter'). 문자·이메일 틀은 meta의 method로 나눈다."""
    aid = account.current()["account_id"]
    a, b = st.columns([3, 1], vertical_alignment="bottom")
    name = a.text_input("틀 이름", key=f"tpl-name-{method}", placeholder="예: 어르신용 문자").strip()
    if b.button("지금 문구 저장", key=f"tpl-save-{method}", disabled=not name):
        other = next((t for t in saved.list_templates(aid, "letter") if t.name == name and t.meta.get("method") != method), None)
        if other:  # 같은 이름이면 덮어쓰므로, 다른 방법의 틀을 지우지 않게 막는다
            st.error(f"{targets.METHOD_LABEL.get(other.meta.get('method'), '다른')} 틀에 같은 이름이 있습니다. 다른 이름을 쓰세요.")
        else:
            saved.save_template(aid, "letter", name, cur["text"], {"method": method})
            st.toast(f"'{name}' 틀을 저장했습니다.")
    mine = {t.id: t for t in saved.list_templates(aid, "letter") if t.meta.get("method") == method}
    if not mine:
        st.caption("저장한 틀이 없습니다.")
        return
    c, d, e = st.columns([3, 1, 1], vertical_alignment="bottom")
    pick = c.selectbox("저장한 틀", list(mine), format_func=lambda i: f"{mine[i].name} ({mine[i].updated_at[:10]})",
                       key=f"tpl-pick-{method}")
    if d.button("불러오기", key=f"tpl-load-{method}"):
        _set_template(method, mine[pick].body, f"저장한 틀 · {mine[pick].name}")
        st.rerun()  # 편집창은 위에 이미 그려졌다
    if e.button("지우기", key=f"tpl-del-{method}"):
        saved.delete_template(aid, pick)
        st.rerun()


def _keep_report_basis(ctx: Ctx, res: RegionResult, filters: targets.Filters, filtered: int,
                       chosen: pd.DataFrame, by: dict, ready: dict[str, str]) -> None:
    """보고서 만들기(app/report_view.py)가 쓸 자료: 지금 고른 대상과 문구."""
    failed = st.session_state["failed"].get(ctx.sigungu_cd, {})
    codes = sorted(set(targets.column(res.df, "bjdongCd")) - {""})
    names = [ctx.bjdong_names.get(c, c) for c in codes]
    dongs = "" if not names else names[0] if len(names) == 1 else f"{names[0]} 외 {len(names) - 1}개 동"
    st.session_state["report_basis"] = (ctx.sigungu_cd, report.ReportInput(
        region=f"{ctx.region_label} {dongs}".strip(), eval_date=ctx.eval_date, all_df=res.df, filtered=filtered,
        chosen=chosen, by_method=by, filters=report.describe_filters(filters, ctx.bjdong_names, basis=ctx.basis),
        templates=ready, notice=ctx.notice, ordinance=ctx.ordinance, notice_edited=ctx.notice_edited,
        test_mode=ctx.test_mode, dong_names=ctx.bjdong_names, failed_dongs=[ctx.bjdong_names.get(c, c) for c in failed],
    ))
    st.caption("보고서는 이 화면 아래 '보고서 만들기'에서 지금 고른 대상과 문구로 만듭니다.")


CARDS = ("보낼 건물", "보낼 방법", "문구", "내려받기")  # 안내문 화면의 단계 카드. 지금 단계 하나만 연다.


def _go_card(i: int) -> None:
    st.session_state["letters-card"] = i


def _fold_card() -> None:
    st.session_state["letters-card"] = None


def _is_open(i: int) -> bool:
    return st.session_state.get("letters-card", 0) == i


def _shut(i: int, summary: str, *, reached: bool) -> None:
    """지금 단계가 아닌 카드. 앞 단계가 끝나면 요약과 함께 접고, 아니면 제목만. 둘 다 펼칠 수 있다."""
    if _is_open(i) and not reached:
        with ui.card(f"letters{i}", CARDS[i], chevron=True, on_fold=_fold_card):
            st.caption("앞 단계를 마치면 이 단계가 열립니다.")
        return
    if reached:
        ui.card(f"letters{i}", CARDS[i], state="done", summary=summary, chevron=True,
                on_edit=lambda i=i: _go_card(i))
    else:
        ui.card(f"letters{i}", CARDS[i], state="off", chevron=True, on_open=lambda i=i: _go_card(i))


def _open_card(i: int):
    return ui.card(f"letters{i}", CARDS[i], chevron=True, on_fold=_fold_card)


def _filters_saved(df: pd.DataFrame) -> targets.Filters:
    """보낼 건물 카드가 접혀 있을 때, 마지막으로 고른 필터로 대상을 다시 거른다."""
    saved: dict = st.session_state.get("letter_filters") or {}
    f = targets.Filters(statuses=list(saved.get("statuses") or [CANDIDATE]))
    rules = []
    for name in saved.get("fields") or []:
        if name not in targets.FIELDS:
            continue
        kind = targets.FIELDS[name][1]
        r = targets.Rule(name, exclude=bool(saved.get(f"x-{name}", False)))
        if kind == "choice":
            r.values = list(saved.get(f"v-{name}") or [])
        elif kind == "number":
            r.low = saved.get(f"lo-{name}")
            r.high = saved.get(f"hi-{name}")
        else:
            r.text = saved.get(f"t-{name}") or ""
        rules.append(r)
    f.rules = rules
    pins = set(st.session_state.get("letter_pins", set())) & set(targets.column(df, targets.PK))
    if pins and saved.get("pins", True):
        f.pins = pins
    return f


def _chosen_from_state(rows: pd.DataFrame) -> pd.DataFrame:
    """보낼 방법 카드가 접혀 있을 때, 저장해 둔 선택으로 발송 대상을 만든다."""
    choices: dict = st.session_state.get("letter_choices") or {}
    pks = targets.column(rows, targets.PK).tolist()
    inc, meth = [], []
    for pk in pks:
        c = choices.get(pk) or _default()
        inc.append(c["include"])
        meth.append(c["method"])
    return rows.assign(_include=inc, _method=meth)


def _split_chosen(picked: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    chosen = picked[picked["_include"]]
    by = {m: chosen[chosen["_method"] == m].drop(columns=["_include", "_method"]) for m in targets.METHOD_LABEL}
    return chosen, by


def _ensure_templates(methods: list[str]) -> None:
    store: dict = st.session_state.setdefault("letter_templates", {})
    for method in methods:
        if method in store:
            continue
        tones = letters.SMS_TONES if method == targets.SMS else letters.EMAIL_TONES
        st.session_state.setdefault(f"tone-{method}", tones[0])
        _load_builtin(method)


def _ready_from(by: dict) -> dict[str, str]:
    methods = [m for m, g in by.items() if not g.empty]
    _ensure_templates(methods)
    store = st.session_state["letter_templates"]
    ready = {}
    for method in methods:
        text = store[method]["text"]
        if not letters.check_edited(text)[0]:
            ready[method] = text
    return ready


def _report_button() -> None:
    """안내문 단계 맨 아래. 단계 막대에는 두지 않는다."""
    st.button("보고서 만들기", icon=":material/summarize:", key="open-report", type="tertiary",
              on_click=lambda: st.session_state.update(report_from="letters", screen="report"))


def render(ctx: Ctx, res: RegionResult | None) -> None:
    st.caption(
        "발송용 CSV 파일을 만들고, 실제 발송은 하지 않습니다. "
        "전화번호·이메일 주소는 이 시스템에 없으니 파일의 빈칸에 내부 자료를 연결해 쓰세요."
    )
    if res is None or res.df.empty:
        st.info("'2 후보 건물' 단계에서 먼저 '건축물대장 조회'를 누르세요.")
        _report_button()
        return
    closed = letters.closed_line(ctx.notice, ctx.eval_date)
    if closed:
        st.warning(
            f"접수가 마감된 공고입니다(마감 {ctx.notice.apply_end}). 안내문은 만들 수 있고, "
            "안내문마다 맨 위에 마감된 공고라고 적습니다."
        )
    if ctx.notice is None:
        st.caption("공고가 없어 접수기간·신청방법 등은 '(공고 확인 필요)'로 표시됩니다.")
    if ctx.test_mode:
        st.warning("시험용(다른 지역 공고) 결과입니다. 실제 발송용으로 쓰지 마세요.")

    sendable = int(res.df["status"].isin(targets.SENDABLE).sum())
    if _is_open(0):
        with _open_card(0):
            close_on_pick.render()
            _priority_card(ctx)
            filters = _filters(ctx, res.df)
            rows = targets.apply(res.df, filters)
            st.markdown(f"조회 **{len(res.df):,}**건 중 안내 가능 **{sendable:,}**건, 조건 적용 **{len(rows):,}**건")
            if rows.empty:
                st.info("조건에 맞는 건물이 없습니다. 판정 상태나 조건을 바꿔 보세요.")
    else:
        filters = _filters_saved(res.df)
        rows = targets.apply(res.df, filters)
        _shut(0, f"조건 적용 {len(rows):,}건", reached=True)
    if rows.empty:
        for i in range(1, len(CARDS)):
            _shut(i, "", reached=False)
        _report_button()
        return

    if _is_open(1):
        with _open_card(1):
            picked = _picker(rows)
            chosen, by = _split_chosen(picked)
            st.markdown(
                f"선택 **{len(chosen):,}**건 · 문자 **{len(by[targets.SMS]):,}**건 · 이메일 **{len(by[targets.EMAIL]):,}**건"
            )
            if st.session_state.get("letter_list_label"):
                st.caption(f"저장한 건물 목록 '{st.session_state['letter_list_label']}'을 불러왔고, 목록 밖 건물은 빼 두었습니다.")
            if chosen.empty:
                st.info("발송할 건물을 하나 이상 고르세요.")
            else:
                dup = int(targets.column(chosen, "platPlc").duplicated().sum())
                if dup:
                    st.warning(f"같은 지번주소가 겹치는 건물이 {dup}건 있습니다. 같은 사람에게 두 번 보내지 않는지 확인하세요.")
    else:
        chosen, by = _split_chosen(_chosen_from_state(rows))
        _shut(1, f"선택 {len(chosen):,}건", reached=True)
    if chosen.empty:
        _shut(2, "", reached=False)
        _shut(3, "", reached=False)
        _report_button()
        return

    over = _block_overrides()
    if _is_open(2):
        ready: dict[str, str] = {}
        with _open_card(2):
            for method, label in targets.METHOD_LABEL.items():
                group = by[method]
                if group.empty:
                    continue
                with st.container(key=f"letter-tpl-{method}"):  # 카드 안이라 테두리 없이 구분선만
                    st.markdown(f"**{label} 안내문**")
                    template = _editor(ctx, method, group.iloc[0].to_dict())
                    if template is None:
                        st.caption("위 문제를 고치면 미리보기와 내려받기가 열립니다.")
                        continue
                    ready[method] = template
                    i = 0
                    if len(group) > 1:
                        i = st.number_input(
                            f"미리 볼 건물 순번(1~{len(group):,})", 1, len(group), 1, key=f"preview-{method}-{len(group)}"
                        ) - 1
                    preview = targets.sendable_body(
                        template, group.iloc[int(i)].to_dict(), ctx.notice, ctx.eval_date, over
                    )
                    with st.container(key=f"letter-preview-{method}"):
                        st.caption("1건 미리보기")
                        st.text(preview)
                        if method == targets.SMS:
                            bodies = [
                                targets.sendable_body(template, r, ctx.notice, ctx.eval_date, over)
                                for r in group.to_dict("records")
                            ]
                            long = sum(letters.sms_kind(b) == "LMS" for b in bodies)
                            st.caption(
                                f"이 문자는 {letters.sms_bytes(preview):,}바이트이고, {len(bodies):,}건 중 장문(LMS)은 {long:,}건입니다."
                            )
                        if letters.MISSING in preview:
                            st.warning(f"'{letters.MISSING}' 항목이 있습니다. 공고 조건을 확인해 채운 뒤 보내세요.")
    else:
        ready = _ready_from(by)
        _shut(2, "문구 확인", reached=bool(ready))
    if not ready:
        _shut(3, "", reached=False)
        _report_button()
        return

    _keep_report_basis(ctx, res, filters, len(rows), chosen.drop(columns=["_include", "_method"]), by, ready)
    if _is_open(3):
        with _open_card(3):
            # 선택·문구가 바뀌면 다시 확인받는다
            seen = "|".join(f"{m}:{t}:{','.join(targets.column(by[m], targets.PK))}" for m, t in ready.items())
            ok = st.checkbox(
                "대상과 문구를 확인했습니다. 파일에는 '발송 전 담당자 검토' 문구가 들어가지 않습니다.",
                key=f"letter-ok-{hashlib.md5(seen.encode()).hexdigest()[:10]}",
            )
            notice, today = ctx.notice, ctx.eval_date
            tag = "_마감공고" if closed else ""
            row = st.container(horizontal=True)
            for method, template in ready.items():
                label, group = targets.METHOD_LABEL[method], by[method]
                # 파일은 버튼을 누를 때만 만든다. 디스크에는 쓰지 않는다.
                row.download_button(
                    f"{label}용 CSV ({len(group):,}건)",
                    lambda g=group, t=template, m=method, o=over: targets.send_csv(g, t, notice, today, m, o),
                    file_name=f"{ctx.sigungu_name}_{today.strftime('%Y%m%d')}_{label}안내{tag}.csv",
                    mime="text/csv",
                    on_click="ignore",
                    disabled=not ok,
                    type="primary",
                    icon=":material/download:",
                    key=f"download-{method}",
                )
    else:
        _shut(3, "CSV", reached=True)
    _report_button()
