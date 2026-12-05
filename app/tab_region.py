"""2단계 '후보 건물': 조회 범위 카드의 조회 버튼(query_controls), 후보 건물 카드의 현황(results_head)·필터·건물 목록·내보내기(result_list).
지도는 map_view, 카드 묶음은 candidates_view."""

from __future__ import annotations

import hashlib
import html
from datetime import date

import pandas as pd
import streamlit as st

from app import account
from app.state import Ctx
from core.store import cache, saved, usage
from core import building_api, geocode
from core.ordinances import SCALE_RULE_LABEL
from core.evaluator import REASON_TEXT, label_of, status_labels
from core.export import ExportSummary, export_filename, result_table, to_csv_bytes, to_excel_bytes
from core.pipeline import RegionResult, run_region

STATUS_ORDER = ["CANDIDATE", "NEEDS_CHECK", "ORDINANCE_ONLY", "NOT_ELIGIBLE"]
RESULT_KO = {"PASS": "충족", "FAIL": "미충족", "UNKNOWN": "확인 필요"}
RESULT_CLASS = {"충족": "cmp-pass", "미충족": "cmp-fail", "확인 필요": "cmp-check"}


def _ko(value) -> str:
    """비교표에 그대로 나오는 엔진 코드만 한글로 바꾼다. 판정 값 자체는 건드리지 않는다."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    text = str(value).strip()
    return RESULT_KO.get(text, REASON_TEXT.get(text, text))


def _td(text: str, *, result: bool = False) -> str:
    cls = RESULT_CLASS.get(text, "") if result and text else ""
    attr = f' class="{cls}"' if cls else ""
    return f"<td{attr}>{html.escape(text)}</td>"


def _comparison_table(names: list, nd: dict, od: dict) -> str:
    """조건별 비교. 공고가 없으면 공고 열을 빼고, 결과 칸은 충족·미충족·확인 필요에 따라 색을 입힌다."""
    show_notice = bool(nd)
    heads = ["조건"]
    if show_notice:
        heads.append("공고 기준")
    heads.append("조례 기준")
    heads.append("대장 값")
    if show_notice:
        heads.append("공고 결과")
    heads.append("조례 결과")
    body = []
    for k in names:
        ledger = (nd.get(k) or od.get(k) or {}).get("대장값", "")
        cells = [_td(str(k))]
        if show_notice:
            cells.append(_td(_ko(nd.get(k, {}).get("기준", ""))))
        cells.append(_td(_ko(od.get(k, {}).get("기준", ""))))
        cells.append(_td(_ko(ledger)))
        if show_notice:
            cells.append(_td(_ko(nd.get(k, {}).get("결과", "")), result=True))
        cells.append(_td(_ko(od.get(k, {}).get("결과", "")), result=True))
        body.append("<tr>" + "".join(cells) + "</tr>")
    head = "".join(f"<th>{html.escape(h)}</th>" for h in heads)
    return (
        '<div class="cmp-wrap"><p class="cmp-title">조건별 비교</p>'
        f'<table class="cmp-table"><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div>'
    )


def banners(ctx: Ctx) -> None:
    n, o = ctx.notice, ctx.ordinance
    if n is None:
        st.caption("공고가 없어 조례 기준으로 판정합니다." if o else "공고와 조례가 없어 법정 기준(사용승인 후 30년 이상)으로 판정합니다.")
    else:
        badges = []
        if not n.reviewed:
            badges.append(":orange-badge[미검수]")
        if ctx.notice_edited:
            badges.append(":blue-badge[수정됨]")
        if ctx.test_mode:
            badges.append(":red-badge[시험용 · 다른 지역 공고]")
        link = f" · [원문]({n.source_url})" if n.source_url else ""
        st.markdown(f"**공고** {n.program_name or n.notice_id}{link} " + " ".join(badges))
        state, msg = n.period_status(ctx.eval_date)
        if state == "CLOSED":
            st.warning(f"지금은 사업 기간이 아닙니다. {msg} 안내문은 만들 수 없습니다.")
        elif state == "NOT_STARTED":
            st.warning(f"지금은 사업 기간이 아닙니다. {msg}")
        elif state == "UNKNOWN":
            st.warning(f"접수 기간을 확인하지 못했습니다. {msg}")
    if o:
        extra = " · 조례 분류 검토 필요" if o.review_needed else ""
        st.caption(f"조례: {o.ordinance_name} ({o.effective_date}) · 규모 기준 {SCALE_RULE_LABEL.get(o.scale_rule_type, o.scale_rule_type)}{extra}"
                   + (f" · {o.note}" if o.note else ""))


def _run(ctx: Ctx, dongs: list[str], fetch: bool, refresh: bool = False) -> RegionResult:
    bar = st.progress(0.0, "준비 중") if fetch else None
    res = run_region(
        ctx.sigungu_cd,
        dongs,
        ctx.notice,
        ctx.ordinance,
        ctx.eval_date,
        st.session_state["raw"],
        (lambda f, t: bar.progress(min(1.0, f), t)) if bar else None,
        results_cache=st.session_state["results"],
        options=ctx.options,
        test_mode=ctx.test_mode,
        fetch=(lambda sgg, b: cache.fetch_dong_cached(sgg, b, refresh=refresh)) if fetch else _no_fetch,
    )
    if bar:
        bar.empty()
    return res


def _no_fetch(*_a, **_k):  # 보기 전용 재판정에서는 조회하지 않는다
    raise RuntimeError("조회하지 않은 동")


def detail_panel(row: pd.Series, compact: bool = False, key_prefix: str = "") -> None:
    """건물 상세. 제목 '선택한 건물'은 부르는 쪽 탭이 단다. compact=True면 좁은 칸용으로 세로 배치."""
    if compact:
        c1, c2 = st.container(), st.container()
    else:
        c1, c2 = st.columns([1, 1])
    with c1:
        st.markdown(f"**{row.get('platPlc') or ''}**  \n{row.get('newPlatPlc') or ''}")
        spec = {
            "상태": label_of(row),
            "사용승인일": row.get("useAprDay") or "(없음)",
            "경과연수": "확인 필요" if pd.isna(row.get("age_years")) else f"{int(row.get('age_years'))}년",
            "지상/지하층수": f"{row.get('grndFlrCnt')} / {row.get('ugrndFlrCnt')}",
            "연면적(㎡)": row.get("totArea"),
            "주구조": f"{row.get('strctCdNm') or row.get('etcStrct')} → {row.get('structure_std') or '분류 못 함'}",
            "주용도": f"{row.get('mainPurpsCdNm')} / {row.get('etcPurps') or '-'}",
            "대장 구분": f"{row.get('regstrGbCdNm')} · {row.get('mainAtchGbCdNm')}",
            "대장PK": row.get("mgmBldrgstPk"),
        }
        st.table(pd.DataFrame({"항목": list(spec), "값": [str(v) for v in spec.values()]}), hide_index=True)
    with c2:
        checks = [REASON_TEXT.get(c, c) for c in (row.get("check_reasons") or [])]
        reason = str(row.get("reason_text") or "").strip()
        if checks:
            items = "".join(f"<li>{html.escape(t)}</li>" for t in checks)
            st.markdown(
                f'<div class="pick-note"><p class="pick-k">확인 필요 사유</p><ul>{items}</ul></div>',
                unsafe_allow_html=True,
            )
        elif reason:
            st.markdown(
                f'<div class="pick-note"><p class="pick-k">사유</p><p class="pick-v">{html.escape(reason)}</p></div>',
                unsafe_allow_html=True,
            )
        if row["field_checklist"]:
            st.markdown(
                '<div class="pick-note"><p class="pick-k">현장 확인 항목</p>'
                '<p class="pick-sub">이 화면에서만 체크됩니다.</p></div>',
                unsafe_allow_html=True,
            )
            for item in row["field_checklist"]:
                key = f"{key_prefix}chk-{row['mgmBldrgstPk']}-{item}"
                st.checkbox(item, key=key)
        for note in row.get("notes") or []:
            st.caption(note)
    nd = {d["조건"]: d for d in row["notice_detail"] or []}
    od = {d["조건"]: d for d in row["ordinance_detail"] or []}
    names = list(dict.fromkeys(list(nd) + list(od)))
    if names:
        st.markdown(_comparison_table(names, nd, od), unsafe_allow_html=True)


def current_view(ctx: Ctx) -> tuple[RegionResult | None, list[str]]:
    """지금 보여 줄 판정 결과(조회는 하지 않음). 다른 화면(안내문·지도)도 이걸 쓴다.

    조건이 바뀌면 여기서 재조회 없이 재판정한다(세션의 대장 원본 + 조건별 판정 캐시).
    """
    queried: set = st.session_state["queried"].get(ctx.sigungu_cd, set())
    if not queried:
        return None, []
    view = sorted(queried)  # 이 시·군·구에서 조회한 동을 모두 보여 준다
    if not view:
        return None, []
    return _run(ctx, view, fetch=False), view


EDIT = "w3-edit"  # 조회 범위 카드를 다시 연 상태(결과가 있어도 범위를 바꾸는 중)
RUN = "w3-run"  # 마지막 조회 결과 안내(카드를 접으려 다시 실행한 뒤에 보여 준다)


def query_controls(ctx: Ctx) -> None:
    """조회 범위 카드 안: 건축물대장 조회 버튼(·새로 조회). 조회가 끝나면 안내를 남기고 카드를 접어 다시 그린다."""
    if not ctx.bjdong_cds:
        st.info("읍·면·동을 하나 이상 고르세요.")
        return
    try:
        building_api.api_key()
    except building_api.BuildingApiAuthError as e:
        st.error(str(e))
        return

    queried: set = st.session_state["queried"].setdefault(ctx.sigungu_cd, set())
    new = [b for b in ctx.bjdong_cds if (ctx.sigungu_cd, b) not in st.session_state["raw"]]
    stored = {b: cache.fetched_at_dong(ctx.sigungu_cd, b) for b in ctx.bjdong_cds}
    new = [b for b in new if not stored[b]]  # 저장된 대장은 API를 부르지 않으니 허용량 확인에서 뺀다
    ready = True
    if ctx.all_selected and new:
        key = (ctx.sigungu_cd, tuple(new))
        est = st.session_state["estimate"].get(key)
        if est is None:
            if st.button(f"조회 전 건물 수 확인 (읍·면·동 {len(new)}곳)"):
                with st.spinner("읍·면·동별 건물 수를 세는 중"):
                    st.session_state["estimate"][key] = building_api.estimate_calls(ctx.sigungu_cd, new)
                st.rerun()
            ready = False
        else:
            st.warning(f"읍·면·동 {len(new)}곳, 건물 약 {est['buildings']:,}건입니다. 건축물대장을 약 {est['calls']:,}회 조회하며 하루 허용량에서 빠집니다.")
            ready = st.checkbox("확인했습니다. 조회를 진행합니다.")

    saved = sorted(v for v in stored.values() if v)
    if saved:
        st.caption(f"저장된 대장 {len(saved)}개 동은 API를 부르지 않고 씁니다(가장 오래된 조회 {saved[0][:10]}). "
                   "최신 대장이 필요하면 '새로 조회'를 누르세요.")
    with st.container(key="scope-run"):
        st.markdown(
            '<p class="next-hint">다음으로 <b>건축물대장 조회</b>를 누르면 고른 동의 건물을 조건과 대조합니다.</p>',
            unsafe_allow_html=True,
        )
        run_col, refresh_col = st.columns([3, 1], vertical_alignment="center")
        run = run_col.button(
            "건축물대장 조회", type="primary", disabled=not ready, width="stretch",
            icon=":material/arrow_forward:", icon_position="right",
        )
        refresh = refresh_col.button(
            "새로 조회", key="region-refresh", disabled=not saved, width="stretch",
            help="저장된 대장을 새로 받아 덮어씁니다. 실패하면 저장된 대장을 그대로 둡니다.",
        )
    if not (run or refresh):
        return
    if refresh:  # 고른 동을 새로 받는다: 세션의 대장·판정 결과를 비운다
        for b in ctx.bjdong_cds:
            st.session_state["raw"].pop((ctx.sigungu_cd, b), None)
        for k in [k for k in st.session_state["results"] if k[:2] in {(ctx.sigungu_cd, b) for b in ctx.bjdong_cds}]:
            st.session_state["results"].pop(k)
    try:
        usage.guard("building_api")
        res = _run(ctx, ctx.bjdong_cds, fetch=True, refresh=refresh)
    except (building_api.BuildingApiAuthError, usage.LimitExceeded) as e:
        st.error(str(e))
        return
    queried.update(b for b in ctx.bjdong_cds if (ctx.sigungu_cd, b) in st.session_state["raw"])
    st.session_state["failed"].setdefault(ctx.sigungu_cd, {}).update(res.failed_dongs)
    for b in queried:
        st.session_state["failed"][ctx.sigungu_cd].pop(b, None)
    st.session_state[RUN] = {"sgg": ctx.sigungu_cd, "calls": res.api_calls, "quota": res.quota_stopped,
                             "failed": {b: (ctx.bjdong_names.get(b, b), why) for b, why in res.failed_dongs.items()}}
    st.session_state[EDIT] = False
    st.rerun()


def results_head(ctx: Ctx) -> tuple[RegionResult | None, list[str]]:
    """후보 건물 카드 맨 위: 마지막 조회 안내, 조회한 동 범위, 상태별 건수. 보여 줄 판정 결과와 그 동 목록을 돌려준다."""
    last = st.session_state.get(RUN)
    if last and last["sgg"] == ctx.sigungu_cd:
        if last["quota"]:
            st.error("건축물대장 하루 조회 허용량을 넘어 조회를 멈췄습니다. 받은 동까지만 판정했습니다. 나머지 동은 내일 다시 조회하세요.")
        elif still := {n: why for b, (n, why) in last["failed"].items() if b in st.session_state["failed"].get(ctx.sigungu_cd, {})}:  # 지금도 실패로 남은 동만
            st.error(f"조회하지 못한 동이 있습니다: {', '.join(still)}. 잠시 뒤 다시 '건축물대장 조회'를 누르세요. 받은 동은 다시 조회하지 않습니다.")
            with st.expander("실패 사유"):
                for name, why in still.items():
                    st.caption(f"{name}: {why}")
                st.caption("공공데이터포털 건축물대장 서비스가 잠시 응답하지 않을 때가 있습니다.")
    queried: set = st.session_state["queried"].get(ctx.sigungu_cd, set())
    if not queried:
        return None, []
    res, view = current_view(ctx)
    if res is None or res.df.empty:
        st.info("판정할 건물이 없습니다.")
        return res, view

    s = res.stats
    codes = [c for c in STATUS_ORDER if c in status_options(ctx.basis)]  # 조례만으로 찾으면 '조례만 충족'은 겹쳐 빼 둔다
    cols = st.container(key="w3-counts").columns(1 + len(codes))
    cols[0].metric("총 건물 수", f"{s['TOTAL']:,}")
    labels = status_labels(ctx.basis)
    for c, code in zip(cols[1:], codes):
        c.metric(labels[code], f"{s[code]:,}")
    if ctx.test_mode:
        st.caption("시험용: 다른 지역 공고를 적용한 결과입니다.")
    return res, view


def _building_ids(df: pd.DataFrame) -> list[str]:
    """표 행과 1:1인 대장PK(한 필지에 동이 여러 개여도 건물마다 다르다)."""
    if df.empty or "mgmBldrgstPk" not in df.columns:
        return []
    return df["mgmBldrgstPk"].fillna("").astype(str).tolist()


def _with_map_checks(table: pd.DataFrame, picks: set) -> pd.DataFrame:
    """건물 목록 맨 앞에 행 수와 같은 길이의 '지도에 표시' 열을 붙인다(인덱스를 다시 매겨 행 수가 어긋나지 않게)."""
    out = table.reset_index(drop=True)
    pks = out["대장PK"].fillna("").astype(str).tolist() if "대장PK" in out.columns else [""] * len(out)
    return pd.concat([pd.DataFrame({"지도에 표시": [p in picks for p in pks]}), out], axis=1)


def _bulk_picks(pks: list[str], on: bool) -> None:
    picks: set = st.session_state.setdefault("map_picks", set())
    picks.update(pks) if on else picks.difference_update(pks)
    st.session_state["map_picks_rev"] = st.session_state.get("map_picks_rev", 0) + 1  # 체크 위젯을 새 값으로 다시 그린다
    if not on:  # 전체 해제면 행 상세·핀 강조도 거둔다
        st.session_state["map_focus_pk"] = st.session_state["map_pick"] = st.session_state["map_focus"] = None
        st.session_state["map_table_sel"] = None


def focus_row(df: pd.DataFrame, rows: list[int]) -> bool:
    """표에서 고른 행의 필지로 지도 선택·이동. 선택이 '바뀌었을 때'만 덮어쓴다(표 선택은 남아 있으므로, 핀 클릭이 우선)."""
    ss = st.session_state
    key = pk = None
    if rows:
        r = df.iloc[rows[0]]
        key = r["parcel_key"] if "parcel_key" in df.columns else geocode.parcel_key(r)
        if "mgmBldrgstPk" in df.columns and pd.notna(r["mgmBldrgstPk"]):
            pk = str(r["mgmBldrgstPk"])
    token = (key, pk)
    if token == ss.get("map_table_sel"):
        return False
    ss["map_table_sel"] = token
    if pk:
        ss["map_focus_pk"] = pk
    if key is None or key == ss.get("map_pick"):
        return False
    ss["map_pick"] = ss["map_focus"] = key
    return True


def _letter_buttons(row: pd.Series) -> None:
    pk = str(row["mgmBldrgstPk"])
    pins: set = st.session_state.setdefault("letter_pins", set())
    if pk in pins:
        if st.button("안내문 대상에서 빼기", key=f"letter-drop-{pk}"):
            pins.discard(pk)
            st.rerun()
    elif row["status"] in ("CANDIDATE", "NEEDS_CHECK") and st.button("안내문 대상에 넣기", key=f"letter-add-{pk}"):
        pins.add(pk)
        st.rerun()
    if pins:
        st.caption(f"지도에서 고른 안내문 대상은 {len(pins)}건이며 '3 안내문' 단계에서 씁니다.")


def _editor(part: pd.DataFrame, key: str):
    return st.data_editor(
        part, hide_index=True, use_container_width=True, key=key,
        disabled=[c for c in part.columns if c != "지도에 표시"],
        column_config={"지도에 표시": st.column_config.CheckboxColumn("지도", width="small", help="지도에서 이 건물 핀을 골라 표시")},
    )


def status_options(basis: str) -> list[str]:
    """상태 필터 선택지. 공고 없이 조례·법정 기준이면 '조례만 충족'은 후보(소규모 노후 건축물)와 겹쳐 빼 둔다."""
    if basis == "ordinance":
        return [s for s in STATUS_ORDER if s != "ORDINANCE_ONLY"]
    return list(STATUS_ORDER)


def _bound(key: str) -> float | None:
    v = st.session_state.get(key)
    if v is None or v == "":
        return None
    return float(v)


def apply_list_filters(df: pd.DataFrame, basis: str) -> pd.DataFrame:
    """건물 목록과 지도 핀이 같이 쓰는 필터.

    지번(본번)·경과연수·사용승인일은 비우면 거르지 않고, 범위를 주면 이상·이하(경계 포함)로 남긴다.
    범위가 있는데 대장 값이 없는 행은 빠진다.
    """
    if df is None or df.empty:
        return df
    options = status_options(basis)
    default = [s for s in STATUS_ORDER[:3] if s in options]
    picked = [s for s in st.session_state.get("status-filter", default) if s in options] or default
    out = df[df["status"].isin(picked)]
    lo, hi = _bound("flt-bun-lo"), _bound("flt-bun-hi")
    if lo is not None or hi is not None:
        bun = pd.to_numeric(out["bun"], errors="coerce") if "bun" in out.columns else pd.Series(float("nan"), index=out.index)
        hit = bun.notna()
        if lo is not None:
            hit &= bun >= lo
        if hi is not None:
            hit &= bun <= hi
        out = out[hit]
    start, end = st.session_state.get("flt-apr-from"), st.session_state.get("flt-apr-to")
    if start or end:
        raw = out["useAprDay"] if "useAprDay" in out.columns else pd.Series("", index=out.index)
        days = pd.to_datetime(raw.fillna("").astype(str).str.replace(r"\.0$", "", regex=True), format="%Y%m%d", errors="coerce")
        hit = days.notna()
        if start:
            hit &= days >= pd.Timestamp(start)
        if end:
            hit &= days <= pd.Timestamp(end)
        out = out[hit]
    alo, ahi = _bound("flt-age-lo"), _bound("flt-age-hi")
    if alo is not None or ahi is not None:
        age = pd.to_numeric(out["age_years"], errors="coerce") if "age_years" in out.columns else pd.Series(float("nan"), index=out.index)
        hit = age.notna()
        if alo is not None:
            hit &= age >= alo
        if ahi is not None:
            hit &= age <= ahi
        out = out[hit]
    return out.reset_index(drop=True)


def _list_filter_widgets(ctx: Ctx) -> None:
    """상태·지번(본번)·사용승인일·경과연수. 값은 세션에 남고 지도 핀도 같은 값을 읽는다."""
    options = status_options(ctx.basis)
    default = [s for s in STATUS_ORDER[:3] if s in options]
    if "status-filter" in st.session_state:
        kept = [s for s in st.session_state["status-filter"] if s in options]
        st.session_state["status-filter"] = kept or default
    st.multiselect("상태 필터", options, default=default, format_func=status_labels(ctx.basis).get, key="status-filter")
    c1, c2, c3 = st.columns(3)
    with c1:
        a, b = st.columns(2)
        a.number_input("지번(본번) 부터", min_value=0, max_value=9999, value=None, step=1, placeholder="제한 없음", key="flt-bun-lo")
        b.number_input("지번(본번) 까지", min_value=0, max_value=9999, value=None, step=1, placeholder="제한 없음", key="flt-bun-hi")
    with c2:
        a, b = st.columns(2)
        a.date_input("사용승인일 부터", value=None, format="YYYY.MM.DD", key="flt-apr-from")
        b.date_input("사용승인일 까지", value=None, format="YYYY.MM.DD", key="flt-apr-to")
    with c3:
        a, b = st.columns(2)
        a.number_input("경과연수 최소", min_value=0, max_value=200, value=None, step=1, placeholder="제한 없음", key="flt-age-lo")
        b.number_input("경과연수 최대", min_value=0, max_value=200, value=None, step=1, placeholder="제한 없음", key="flt-age-hi")


def result_list(ctx: Ctx, res: RegionResult, view: list[str]) -> None:
    """필터(지도 핀에도 같이 적용)와 건물 목록, 경고, 내보내기."""
    _list_filter_widgets(ctx)
    df = apply_list_filters(res.df, ctx.basis)
    pks = _building_ids(df)
    picks: set = st.session_state.setdefault("map_picks", set())  # 지도에서 크게 보일 건물(대장PK)
    b1, b2, cap = st.columns([1, 1, 4], vertical_alignment="center")
    b1.button("전체 선택", key="map-select-all", on_click=_bulk_picks, args=(pks, True), disabled=not pks)
    b2.button("전체 해제", key="map-clear-all", on_click=_bulk_picks, args=(pks, False), disabled=not picks)
    cap.caption(f"지도에 표시 {len(picks & set(pks))}건. 건물을 하나 고르면 그 핀이 가운데 오도록 확대됩니다. "
                "고르지 않은 핀은 회색이고, 상세는 지도 아래 '선택한 건물' 탭에서 화살표로 옮겨 봅니다.")
    _save_building_list(ctx, pks)
    st.markdown("**건물 목록**")
    table = _with_map_checks(result_table(df), picks)
    sig = hashlib.md5("|".join(pks).encode()).hexdigest()[:8]  # 행이 바뀌면(필터·재조회) 체크 위젯을 새로
    rev = st.session_state.get("map_picks_rev", 0)
    flags = _editor(table, f"table-{ctx.sigungu_cd}-{sig}-{rev}")["지도에 표시"].tolist()
    now = {pk for pk, on in zip(pks, flags) if on}
    before = picks & set(pks)
    if now != before:
        added = [pk for pk in pks if pk in now - before]
        picks.difference_update(before - now)
        picks.update(now)
        if len(added) == 1:
            focus_row(df, [pks.index(added[0])])  # 하나 고르면 그 핀으로 확대·상세
            st.session_state["map_zoom_seq"] = st.session_state.get("map_zoom_seq", 0) + 1
        else:
            st.session_state["map_zoom_seq"] = 0  # 한꺼번에 여러 건이면 그 핀이 모두 들어오게
            st.session_state["map_focus"] = None
        st.rerun()  # 지도는 위에 이미 그려졌으므로, 바뀐 강조·이동을 보이려면 한 번 더 그린다

    with st.expander("분류하지 못한 구조·용도와 경고"):
        st.write("분류하지 못한 구조(대장 값: 건수)", dict(res.unmapped_structures) or "없음")
        st.write("분류하지 못한 용도(대장 값: 건수)", dict(res.unmapped_uses) or "없음")
        failed = st.session_state["failed"].get(ctx.sigungu_cd, {})
        st.write("실패한 동", {ctx.bjdong_names.get(k, k): v for k, v in failed.items()} or "없음")
        for w in res.warnings:
            st.caption(w)

    names = [ctx.bjdong_names.get(b, b) for b in view]
    summary = ExportSummary(
        region=f"{ctx.region_label} " + (names[0] if len(names) == 1 else f"{names[0]} 외 {len(names) - 1}개 동"),
        eval_date=ctx.eval_date,
        notice=ctx.notice,
        ordinance=ctx.ordinance,
        notice_edited=ctx.notice_edited,
        test_mode=ctx.test_mode,
        unmapped_structures=res.unmapped_structures,
        unmapped_uses=res.unmapped_uses,
        failed_dongs=st.session_state["failed"].get(ctx.sigungu_cd, {}),
    )
    df_all = res.df
    # 파일은 버튼을 누를 때만 만든다(매번 다시 그릴 때 Excel을 만들지 않도록). 디스크에는 쓰지 않는다.
    with st.popover("내려받기", icon=":material/download:"):
        st.toggle("엑셀에 '비해당' 시트도 넣기", value=True, key="excel-include-ne")
        st.download_button(
            ".xlsx 내려받기",
            lambda: to_excel_bytes(
                df_all, summary, include_not_eligible=bool(st.session_state.get("excel-include-ne", True))
            ),
            file_name=export_filename(ctx.sigungu_name, names, ctx.eval_date),
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            on_click="ignore",
            key="dl-xlsx",
        )
        st.download_button(
            "CSV 내려받기",
            lambda: to_csv_bytes(df_all),
            file_name=export_filename(ctx.sigungu_name, names, ctx.eval_date, "csv"),
            mime="text/csv",
            on_click="ignore",
            key="dl-csv",
        )


def _save_building_list(ctx: Ctx, pks: list[str]) -> None:
    """건물 목록에 있는 건물을 계정에 목록으로 저장(처음 화면 '저장한 내역'에서 다시 불러온다)."""
    if not account.is_member() or not pks:
        return
    with st.popover("이 건물 목록 저장", icon=":material/bookmark_add:"):
        label = st.text_input("목록 이름", value=f"{ctx.region_label} {date.today():%Y-%m-%d}", key="cand-list-name")
        if st.button("저장", key="cand-list-save", type="primary"):
            saved.save_building_list(
                account.current()["account_id"], ctx.sigungu_cd, label.strip() or "건물 목록", ctx.basis,
                ctx.notice.notice_id if ctx.notice else None, ctx.bjdong_cds, pks,
            )
            st.toast("건물 목록을 저장했습니다. 처음 화면 '저장한 내역'에서 불러올 수 있습니다.")
