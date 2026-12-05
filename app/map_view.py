"""2단계 '후보 건물'의 지도 부분(candidates_view가 부른다).

Level 1  시군구 경계 + 법정동 폴리곤(조회한 동은 후보 수로 채색, 미조회 동은 회색). 동을 누르면 그 동 선택
Level 2  법정동 단위 대상 핀(MarkerCluster, 물방울 SVG 핀 하나에 색·기호로 상태 구분: 후보 ✓, 확인 필요 !, 조례만 ○, 상태 토글)
Level 3  핀·표에서 건물을 고르면 지도 바로 아래 '선택한 건물' 탭(접을 수 있음). 여러 건물이면 화살표로 이동. 고른 핀만 색, 나머지는 회색. 핀 옆에는 주소만

지도 엔진: 네이버 지도(app/naver_map.py, Client ID와 NCP 웹 서비스 URL 등록이 있을 때) → 아니면 Leaflet(이 파일).
두 엔진은 같은 입력을 받아 MapEvent(누른 필지·동)를 돌려준다.
좌표는 st.session_state에만 둔다(지오코딩 응답 저장 금지). Leaflet 배경지도는 VWORLD_MAP_KEY가 있으면 브이월드, 없으면 OSM.
"""

from __future__ import annotations

import os

import folium
import pandas as pd
import streamlit as st
from folium.plugins import MarkerCluster
from streamlit_folium import st_folium

from app import naver_map
from app.map_style import UNQUERIED, MapEvent, dong_fill, legend_html, pin_svg
from app.state import Ctx
from app.tab_region import STATUS_ORDER, apply_list_filters
from core.store import cache
from core import boundaries, geocode, regions
from core.evaluator import CANDIDATE, status_labels
from core.export import result_table
from core.pipeline import RegionResult, run_region



def pin_icon(status: str, label: str, big: bool = False, dim: bool = False) -> folium.DivIcon:
    """물방울 SVG 핀(30×40, 체크한 건물은 더 크게, 선택 밖은 회색). 끝점이 좌표에 오도록 anchor를 아래 가운데에."""
    w = 30 if dim else (naver_map.BIG if big else 30)
    h = w * 4 // 3
    return folium.DivIcon(html=pin_svg(status, w, label, dim=dim), icon_size=(w, h), icon_anchor=(w // 2, h), class_name="nca-pin")
CLUSTER_WARN = 2000


def _init() -> None:
    for k in ("geo", "bounds"):
        st.session_state.setdefault(k, {})
    st.session_state.setdefault("map_pick", None)  # 선택한 필지 키
    st.session_state.setdefault("map_focus", None)  # 지도를 옮겨 보여 줄 필지(표에서 고른 것만. 핀은 이미 보이므로 옮기지 않는다)
    st.session_state.setdefault("letter_pins", set())  # 지도에서 안내문 대상에 추가한 대장PK


def _emd_counts(res: RegionResult | None, sgg: str) -> dict[str, dict[str, int]]:
    """읍면동 경계 코드(8자리) → 상태별 건수."""
    out: dict[str, dict[str, int]] = {}
    if res is None or res.df.empty:
        return out
    for b, s in zip(res.df["bjdongCd"], res.df["status"]):
        e = boundaries.emd_code(sgg, str(b))
        out.setdefault(e, {}).setdefault(s, 0)
        out[e][s] += 1
    return out


MAP_HEIGHT = 720  # 상세를 아래로 뺀 뒤 지도를 가로·세로로 더 크게


def render(ctx: Ctx, res: RegionResult | None) -> None:
    """[지도에 건물 표시] → 전체 너비 지도, 그 바로 아래 선택한 동·건물. 표는 이어서 후보 목록(tab_region.result_list)."""
    _init()
    sgg = ctx.sigungu_cd
    visible = apply_list_filters(res.df, ctx.basis) if res is not None and not res.df.empty else pd.DataFrame()
    parcels = geocode.attach_coords(visible, st.session_state["geo"]) if not visible.empty else pd.DataFrame()
    mapped = parcels[parcels["geo_status"] == "OK"] if not parcels.empty else parcels
    if not parcels.empty:
        _geocode_button(visible, sgg)

    try:
        sig = boundaries.sigungu_boundary(sgg, cache=st.session_state["bounds"])
        emd = boundaries.emd_boundaries(sgg, cache=st.session_state["bounds"])
    except boundaries.BoundaryError as e:
        st.error(str(e))
        sig = emd = None
    queried: set = st.session_state["queried"].get(sgg, set())

    ev = MapEvent(pick=None, dong=None)
    if sig:
        queried_emd = {boundaries.emd_code(sgg, b) for b in queried}
        counts = _emd_counts(res, sgg)
        mx = max((c.get("CANDIDATE", 0) for c in counts.values()), default=0)
        labels = status_labels(ctx.basis)
        emd_style = {}
        for f in emd["features"]:
            code = f["properties"]["emd_cd"]
            c, q = counts.get(code, {}), code in queried_emd
            detail = f"{labels[CANDIDATE]} {c.get('CANDIDATE', 0)} · 확인필요 {c.get('NEEDS_CHECK', 0)}" if q else "미조회"
            emd_style[code] = {"fill": dong_fill(c.get("CANDIDATE", 0), mx, q), "queried": q,
                               "tip": f"{f['properties'].get('full_nm', code)} · {detail}"}
        picks = st.session_state.get("map_picks") or set()
        hi = highlight_parcels(mapped, picks, st.session_state.get("map_pick"))
        items = naver_map.parcel_items(mapped, sgg, ctx.basis, picks, hi or None) if not mapped.empty else []
        box = view_bbox(emd=emd, queried_emd=queried_emd, mapped=mapped,
                        zoom_to=st.session_state.get("map_zoom_to"), sigungu=sig)
        zoom_to, box = _camera(hi, st.session_state.get("map_focus"), st.session_state.get("map_zoom_seq") or 0, mapped, box)
        kw = dict(sigungu=sig, emd=emd, emd_style=emd_style, parcels=items, focus=zoom_to,
                  zoom_seq=st.session_state.get("map_zoom_seq") or 0, bbox=box,
                  basis=ctx.basis, map_id=sgg, height=MAP_HEIGHT)
        if naver_map.available():
            names = {f["properties"]["emd_cd"]: f["properties"].get("full_nm", "") for f in emd["features"]}
            ev = naver_map.render(key=naver_map.key_id(), dongs=naver_map.dong_bubbles(items, names), **kw)
            if ev.auth_failed:
                st.rerun()  # 이 세션은 이제 Leaflet으로 그린다
        else:
            if st.session_state.get("naver_auth_failed"):
                st.caption("네이버 지도 인증에 실패해 기본 지도로 표시합니다(NCP 웹 서비스 URL 등록 확인).")
            ev = render_leaflet(**kw)
        st.caption("경계는 브이월드(국토교통부) 자료이고, 좌표는 이 세션에만 둡니다.")
    if ev.pick and ev.pick != st.session_state.get("map_pin_evt"):
        # 지도는 이미 그려졌으므로, 회색 핀·확대를 반영하려면 한 번 더 그린다.
        st.session_state["map_pin_evt"] = ev.pick
        st.session_state["map_pick"] = st.session_state["map_focus"] = ev.pick
        if not parcels.empty:
            sub = parcels[parcels["parcel_key"].astype(str) == str(ev.pick)]
            if not sub.empty and "mgmBldrgstPk" in sub.columns:
                chosen = [pk for pk in sub["mgmBldrgstPk"].astype(str) if pk in (st.session_state.get("map_picks") or set())]
                st.session_state["map_focus_pk"] = chosen[-1] if chosen else str(sub.iloc[0]["mgmBldrgstPk"])
        st.rerun()
    if ev.dong:
        st.session_state["map_dong"] = ev.dong
    clicked_emd = st.session_state.get("map_dong")
    clicked_emd = clicked_emd if clicked_emd and clicked_emd.startswith(sgg) else None

    pick = st.session_state.get("map_pick")
    panel = _panel_rows(parcels, pick)
    if panel is not None:
        _building_card(panel)
    elif clicked_emd:
        _dong_panel(ctx, clicked_emd, queried)
    else:
        st.caption("핀이나 표에서 건물을 고르면 '선택한 건물' 탭이 지도 바로 아래에 열립니다. "
                   "탭은 접을 수 있고, 여러 건물을 고르면 화살표로 옮겨 봅니다. "
                   "고르지 않은 핀은 회색이 되고, 읍·면·동 경계를 누르면 그 동 정보가 지도 아래에 나옵니다.")

    if parcels.empty:
        if res is None or res.df.empty:
            st.caption("'건축물대장 조회'를 누르거나 지도에서 읍·면·동 경계를 눌러 조회하세요.")
        else:
            st.caption("필터에 맞는 건물이 없습니다.")
        return
    missing = parcels[parcels["geo_status"] == "좌표 없음"]
    if not missing.empty:
        with st.expander(f"지도에 없는 건물 {len(missing)}건(위치를 찾지 못함)"):
            st.dataframe(result_table(missing)[["지번주소", "도로명주소", "상태", "대장PK"]], hide_index=True)


PROVIDER_NAME = {"naver": "네이버", "vworld": "브이월드", "none": "지오코딩 키 없음"}


def _geocode_button(df: pd.DataFrame, sgg: str) -> None:
    """좌표는 이 버튼을 눌러야 받는다(건축물대장 조회만으로는 지오코딩하지 않음). df는 이미 목록 필터를 거친 것."""
    show = tuple(STATUS_ORDER)
    pending = geocode.pending_parcels(df, st.session_state["geo"], show)
    if not pending:
        st.caption(st.session_state.get("geo_msg", {}).get(sgg) or "표시할 건물의 좌표를 모두 받았습니다.")
        return
    prov = geocode.provider()
    row = st.container(horizontal=True, vertical_alignment="center")
    clicked = row.button("지도에 건물 표시", icon=":material/location_on:")
    row.caption(f"필지 {len(pending)}곳의 위치를 {PROVIDER_NAME[prov]}에서 받습니다(약 {len(pending)}회 호출)." if prov != "none"
                else "지오코딩 키가 없어 건물 위치를 받을 수 없습니다.")
    if not clicked:
        return
    bar = st.progress(0.0, "좌표 조회 중")
    try:
        g = geocode.geocode_buildings(df, st.session_state["geo"], statuses=show,
                                      progress=lambda d, t: bar.progress(d / t, f"좌표 조회 {d}/{t}"))
    except geocode.GeocodeAuthError as e:
        st.error(str(e))
        g = None
    bar.empty()
    if g and g.stopped:
        st.error(g.stopped)
    elif g:
        by = " · ".join(f"{PROVIDER_NAME.get(k, k)} {v}회" for k, v in g.calls_by.items()) or f"{g.calls}회"
        st.session_state.setdefault("geo_msg", {})[sgg] = (
            f"좌표 조회 {by} · 좌표 {g.found}개 · 못 찾음 {len(g.not_found)}개" + (f" · 오류 {len(g.errors)}개" if g.errors else "")
        )
        st.rerun()


def _panel_rows(parcels: pd.DataFrame, pick: str | None) -> pd.DataFrame | None:
    """탭에 보여줄 행. 표에서 둘 이상 골랐고 지금 보는 건물이 그 안에 있으면 그 목록, 아니면 고른 필지."""
    if parcels.empty or "mgmBldrgstPk" not in parcels.columns:
        return None
    picks = {str(p) for p in (st.session_state.get("map_picks") or set())}
    focus = str(st.session_state.get("map_focus_pk") or "")
    multi = parcels[parcels["mgmBldrgstPk"].astype(str).isin(picks)].reset_index(drop=True) if len(picks) >= 2 else parcels.iloc[0:0]
    parcel = parcels[parcels["parcel_key"].astype(str) == str(pick)].reset_index(drop=True) if pick is not None else parcels.iloc[0:0]
    if len(multi) >= 2 and (not focus or focus in set(multi["mgmBldrgstPk"].astype(str))):
        return multi
    if not parcel.empty:
        return parcel
    if len(multi) >= 2:
        return multi
    return None


def _parcel_of(row: pd.Series) -> str:
    if "parcel_key" in row.index and pd.notna(row["parcel_key"]):
        return str(row["parcel_key"])
    return geocode.parcel_key(row)


def _show_building(pk: str, parcel: str) -> None:
    ss = st.session_state
    ss["map_focus_pk"] = pk
    ss["map_pick"] = ss["map_focus"] = parcel
    ss["map_table_sel"] = (parcel, pk)


def _building_card(rows: pd.DataFrame) -> None:
    """지도 바로 아래. 접을 수 있는 '선택한 건물' 탭. 표에서 여러 건물을 고르면 좌우 화살표로 옮긴다."""
    from app import ui, wheel_picker
    from app.tab_region import _letter_buttons, detail_panel
    from core.evaluator import label_of

    ss = st.session_state
    pks = [str(rows.iloc[j]["mgmBldrgstPk"]) for j in range(len(rows))]
    focus = str(ss.get("map_focus_pk") or "")
    if focus not in pks:
        _show_building(pks[0], _parcel_of(rows.iloc[0]))
        focus = pks[0]
    i = pks.index(focus)
    row = rows.iloc[i]
    addr = str(row.get("platPlc") or "주소 없음")
    token = (str(ss.get("map_pick")), focus, tuple(pks))
    if token != ss.get("picked-token"):
        ss["picked-token"] = token
        ss["picked-open"] = True
    arrows = len(pks) >= 2 and len({str(p) for p in (ss.get("map_picks") or set())} & set(pks)) >= 2
    if not ss.get("picked-open", True):
        ui.card("picked", "선택한 건물", state="done", summary=addr, chevron=True,
                on_edit=lambda: ss.update({"picked-open": True}))
        return
    with ui.card("picked", "선택한 건물", chevron=True, on_fold=lambda: ss.update({"picked-open": False})):
        if arrows:
            prev, nxt = rows.iloc[(i - 1) % len(pks)], rows.iloc[(i + 1) % len(pks)]
            nav = st.container(key="picked-nav", horizontal=True, vertical_alignment="center")
            nav.button("이전", key="picked-prev", type="tertiary", icon=":material/chevron_left:",
                       on_click=_show_building, args=(str(prev["mgmBldrgstPk"]), _parcel_of(prev)))
            nav.markdown(
                f'<p class="picked-count"><b>{i + 1}</b><span> / {len(pks)}</span></p>',
                unsafe_allow_html=True,
            )
            nav.button("다음", key="picked-next", type="tertiary", icon=":material/chevron_right:",
                       icon_position="right",
                       on_click=_show_building, args=(str(nxt["mgmBldrgstPk"]), _parcel_of(nxt)))
        elif len(rows) > 1:
            pick = _parcel_of(row)
            key = f"map-bldg-{pick}"
            ss[key] = focus  # 핀·표에서 고른 동을 휠에 맞춘다
            chosen = wheel_picker.wheel_select(
                st, f"이 필지의 건물 {len(rows)}동", pks, key=key,
                format_func=lambda pk: _row_label(rows, pk, label_of),
            )
            i = pks.index(chosen)
            row = rows.iloc[i]
            if chosen != focus:
                _show_building(chosen, pick)
        detail_panel(row, compact=False, key_prefix="map-")
        _letter_buttons(row)


def _row_label(rows: pd.DataFrame, pk: str, label_of) -> str:
    row = rows[rows["mgmBldrgstPk"].astype(str) == pk].iloc[0]
    return f"{row['dongNm'] or '동명 없음'} · {label_of(row)}"


def tiles() -> tuple[str, str | None]:
    """배경지도: VWORLD_MAP_KEY(브이월드 2D 지도, 도메인 제한 키)가 있으면 브이월드, 없으면 OpenStreetMap."""
    key = (os.environ.get("VWORLD_MAP_KEY") or "").strip()
    if key:
        return f"https://api.vworld.kr/req/wmts/1.0.0/{key}/Base/{{z}}/{{y}}/{{x}}.png", "배경지도 © 브이월드(국토교통부)"
    return "OpenStreetMap", None


def leaflet_map(*, sigungu: dict, emd: dict, emd_style: dict[str, dict], parcels: list[dict], bbox: list | None, basis: str) -> folium.Map:
    home = ((bbox[0][0] + bbox[1][0]) / 2, (bbox[0][1] + bbox[1][1]) / 2) if bbox else (36.5, 127.8)
    url, attr = tiles()
    m = folium.Map(location=home, zoom_start=_zoom_for(bbox) if bbox else 7, tiles=url, attr=attr, control_scale=True,
                   zoom_snap=0.25, zoom_delta=0.5)
    if bbox:
        m.fit_bounds(bbox)
    folium.GeoJson(sigungu, name="시군구 경계", style_function=lambda f: {"color": "#1e2124", "weight": 2, "fill": False}).add_to(m)
    feats = [dict(f, properties=dict(f["properties"], tip=emd_style.get(f["properties"]["emd_cd"], {}).get("tip") or f["properties"].get("full_nm", "")))
             for f in emd.get("features", [])]
    if feats:
        folium.GeoJson(
            {"type": "FeatureCollection", "features": feats}, name="법정동",
            style_function=lambda f: {"color": "#58616a", "weight": 1, "fillOpacity": 0.45,
                                      "fillColor": emd_style.get(f["properties"]["emd_cd"], {}).get("fill", UNQUERIED)},
            highlight_function=lambda f: {"weight": 3, "color": "#1d56bc"},
            tooltip=folium.GeoJsonTooltip(fields=["tip"], labels=False),
        ).add_to(m)
    if parcels:
        if len(parcels) >= CLUSTER_WARN:
            st.warning(f"표시할 필지가 {len(parcels):,}곳입니다. 클러스터로 묶어 표시합니다.")
        cluster = MarkerCluster(name="대상 건물", options={"disableClusteringAtZoom": 18}).add_to(m)
        for p in parcels:
            addr = p["address"] if p.get("address") else p["label"]
            dim = bool(p.get("dim"))
            folium.Marker([p["lat"], p["lng"]], icon=pin_icon(p["status"], addr, p.get("picked", False) and not dim, dim),
                          tooltip=addr, popup=folium.Popup(addr, max_width=320),
                          z_index_offset=0 if dim else (1000 if p.get("picked") else 0)).add_to(cluster)
    # 범례는 오른쪽 아래(왼쪽 아래 축척과 겹치지 않게, 출처 표기 위로)
    m.get_root().html.add_child(folium.Element(
        '<div style="position:fixed;bottom:28px;right:10px;max-width:calc(100% - 150px);z-index:9999;background:#fff;padding:8px 12px;'
        f'border-radius:10px;border:1px solid #d6dae0;box-shadow:0 8px 24px -12px rgba(30,33,36,.22)">{legend_html(basis)}</div>'
    ))
    return m


def render_leaflet(*, sigungu: dict, emd: dict, emd_style: dict[str, dict], parcels: list[dict], focus: str | None,
                   bbox: list | None, basis: str, map_id: str, height: int = MAP_HEIGHT, zoom_seq: int = 0) -> MapEvent:
    """네이버 지도와 같은 입력·출력(MapEvent). st_folium은 마지막 클릭을 계속 돌려주므로 바뀐 것만 알린다."""
    m = leaflet_map(sigungu=sigungu, emd=emd, emd_style=emd_style, parcels=parcels, bbox=bbox, basis=basis)
    hit = next((p for p in parcels if p["key"] == focus), None) if focus else None
    out = st_folium(
        m, height=height, use_container_width=True, center=(hit["lat"], hit["lng"]) if hit else None, zoom=18 if hit else None,
        returned_objects=["last_object_clicked", "last_active_drawing"], key=f"map-{map_id}",
    ) or {}
    ss = st.session_state
    pick = dong = None
    clicked = out.get("last_object_clicked")
    if clicked and clicked != ss.get(f"lf-click-{map_id}"):
        ss[f"lf-click-{map_id}"] = clicked
        near = (p for p in parcels if abs(p["lat"] - clicked["lat"]) < 1e-7 and abs(p["lng"] - clicked["lng"]) < 1e-7)
        pick = next((p["key"] for p in near), None)
    code = ((out.get("last_active_drawing") or {}).get("properties") or {}).get("emd_cd")
    if code and code != ss.get(f"lf-dong-{map_id}"):
        ss[f"lf-dong-{map_id}"] = dong = code
    return MapEvent(pick=pick, dong=dong)


def _dong_panel(ctx: Ctx, emd_cd: str, queried: set) -> None:
    sgg = ctx.sigungu_cd
    dongs = [(b, n) for b, n in regions.list_bjdong(sgg) if boundaries.emd_code(sgg, b) == emd_cd]
    if not dongs:
        return
    names = ", ".join(n for _, n in dongs[:5]) + (f" 외 {len(dongs) - 5}개" if len(dongs) > 5 else "")
    st.markdown(f"**선택한 법정동**: {names}")
    todo = [b for b, _ in dongs if b not in queried]
    if not todo:
        st.caption("이 동은 건축물대장을 조회했습니다.")
        return
    if st.button(f"이 동 건축물대장 조회 ({len(todo)}곳)", key=f"map-run-{emd_cd}"):
        bar = st.progress(0.0, "대장 조회")
        r = run_region(
            sgg, todo, ctx.notice, ctx.ordinance, ctx.eval_date, st.session_state["raw"],
            lambda f, t: bar.progress(min(1.0, f), t),
            results_cache=st.session_state["results"], options=ctx.options, test_mode=ctx.test_mode,
            fetch=lambda s, b: cache.fetch_dong_cached(s, b),  # 저장된 대장이면 API를 부르지 않는다
        )
        bar.empty()
        got = [b for b in todo if (sgg, b) in st.session_state["raw"]]
        st.session_state["queried"].setdefault(sgg, set()).update(got)
        for b in got:  # 받았으면 앞서 실패로 남긴 표시를 지운다(위 조회 안내가 낡지 않게)
            st.session_state["failed"].get(sgg, {}).pop(b, None)
        if r.failed_dongs:
            st.error("조회하지 못한 동이 있습니다: " + ", ".join(r.failed_dongs))
        else:
            st.session_state["map_zoom_to"] = emd_cd  # 다시 그릴 때 이 동 경계로 줌
            st.rerun()


def view_bbox(*, emd: dict, queried_emd: set[str], mapped: pd.DataFrame, zoom_to: str | None,
              sigungu: dict) -> list[list[float]] | None:
    """좌표가 있으면 조회한 동 경계(경계가 없으면 핀 범위). 좌표 전에는 zoom_to 동, 없으면 시·군·구."""
    has_coords = mapped is not None and not mapped.empty and "lat" in mapped.columns and mapped["lat"].notna().any()
    if has_coords:
        feats = [f for f in (emd or {}).get("features", []) if (f.get("properties") or {}).get("emd_cd") in queried_emd]
        box = _bbox({"features": feats}) if feats else None
        return box or _pin_bbox(mapped)
    if zoom_to:
        target = next((f for f in (emd or {}).get("features", []) if (f.get("properties") or {}).get("emd_cd") == zoom_to), None)
        if target is not None:
            return _bbox({"features": [target]})
    return _bbox(sigungu)


def highlight_parcels(mapped: pd.DataFrame, picks: set | None, focus: str | None) -> set[str]:
    """색을 유지할 필지. 체크한 건물의 필지와, 핀·행으로 연 필지."""
    keys: set[str] = set()
    if mapped is not None and not mapped.empty and picks and "parcel_key" in mapped.columns and "mgmBldrgstPk" in mapped.columns:
        hit = mapped[mapped["mgmBldrgstPk"].astype(str).isin({str(p) for p in picks})]
        keys.update(hit["parcel_key"].astype(str))
    if focus:
        keys.add(str(focus))
    return keys


def _camera(hi: set[str], focus: str | None, zoom_seq: int, mapped: pd.DataFrame, box):
    """목록에서 방금 고른 건물이 있으면 그 핀으로 확대한다. 한꺼번에 여러 건이면 그 핀이 모두 들어오게."""
    if zoom_seq and focus:
        sub = mapped
        if mapped is not None and not getattr(mapped, "empty", True) and "parcel_key" in mapped.columns:
            sub = mapped[mapped["parcel_key"].astype(str) == str(focus)]
        return str(focus), _pin_bbox(sub) or box
    if len(hi) >= 2:
        return None, selection_bbox(mapped, hi) or box
    if len(hi) == 1:
        return next(iter(hi)), box
    return (str(focus) if focus else None), box


def selection_bbox(mapped: pd.DataFrame, keys: set[str]) -> list[list[float]] | None:
    """고른 핀이 둘 이상일 때 그 핀들이 모두 들어오는 범위. 하나면 None(그 핀으로 확대)."""
    if mapped is None or mapped.empty or len(keys) < 2 or "parcel_key" not in mapped.columns:
        return None
    sub = mapped[mapped["parcel_key"].astype(str).isin({str(k) for k in keys})]
    if "geo_status" in sub.columns:
        sub = sub[sub["geo_status"] == "OK"]
    if len(sub) < 2:
        return None
    return _pin_bbox(sub)


def _pin_bbox(df: pd.DataFrame) -> list[list[float]] | None:
    """핀들이 가운데 들어오게. 점이 하나여도 폭이 0이 되지 않게 여백을 둔다."""
    ok = df.dropna(subset=["lat", "lng"])
    if ok.empty:
        return None
    lat0, lat1 = float(ok["lat"].min()), float(ok["lat"].max())
    lng0, lng1 = float(ok["lng"].min()), float(ok["lng"].max())
    pad_lat = max(0.002, (lat1 - lat0) * 0.15)
    pad_lng = max(0.002, (lng1 - lng0) * 0.15)
    return [[lat0 - pad_lat, lng0 - pad_lng], [lat1 + pad_lat, lng1 + pad_lng]]


def _zoom_for(bbox: list[list[float]]) -> int:
    """경계 크기에 맞는 대략의 확대 수준(지도 폭 약 800px 기준)."""
    import math

    span = max(bbox[1][0] - bbox[0][0], bbox[1][1] - bbox[0][1], 1e-4)
    return max(7, min(17, int(math.log2(360 / span)) + 1))


def _bbox(fc: dict) -> list[list[float]] | None:
    xs, ys = [], []

    def walk(c):
        if isinstance(c[0], (int, float)):
            xs.append(c[0]), ys.append(c[1])
        else:
            for x in c:
                walk(x)

    for f in fc.get("features", []):
        walk(f["geometry"]["coordinates"])
    return [[min(ys), min(xs)], [max(ys), max(xs)]] if xs else None
