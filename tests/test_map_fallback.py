"""Leaflet 폴백(app/map_view.py): 부드러운 줌, SVG 핀, 범례 위치, 배경지도 선택, 조회 동 맞춤."""

import re

import pandas as pd

from app import map_style, map_view


def _sq(key, code, s, w, n, e):
    return {"type": "Feature", "properties": {key: code, "full_nm": code},
            "geometry": {"type": "Polygon", "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]]}}


def _map():
    sig = {"type": "FeatureCollection", "features": [_sq("sig_cd", "11110", 37.57, 126.95, 37.60, 127.0)]}
    emd = {"type": "FeatureCollection", "features": [_sq("emd_cd", "11110101", 37.57, 126.95, 37.60, 126.975)]}
    parcels = [{"key": "p1", "lat": 37.58, "lng": 126.96, "status": "CANDIDATE", "label": "1번지 · 1차 후보", "emd_cd": "11110101"}]
    return map_view.leaflet_map(sigungu=sig, emd=emd, emd_style={"11110101": {"fill": "#4caf50", "queried": True, "tip": "청운동"}},
                                parcels=parcels, bbox=[[37.57, 126.95], [37.60, 127.0]], basis="notice")


def test_leaflet_options(monkeypatch):
    monkeypatch.delenv("VWORLD_MAP_KEY", raising=False)
    html = _map().get_root().render()
    assert '"zoomSnap": 0.25' in html and '"zoomDelta": 0.5' in html and "fitBounds" in html
    assert "BeautifyIcon" not in html and "0 0 30 40" in html
    legend = re.search(r'<div style="(position:fixed[^"]*)">', html).group(1)
    assert "right:" in legend and "left:" not in legend


def test_tiles_choice(monkeypatch):
    monkeypatch.delenv("VWORLD_MAP_KEY", raising=False)
    assert map_view.tiles()[0] == "OpenStreetMap"
    monkeypatch.setenv("VWORLD_MAP_KEY", "VK")
    url, attr = map_view.tiles()
    assert url == "https://api.vworld.kr/req/wmts/1.0.0/VK/Base/{z}/{y}/{x}.png" and "브이월드" in attr


def test_leaflet_click_events(monkeypatch):
    state = {}
    monkeypatch.setattr(map_view.st, "session_state", state)
    outs = iter([
        {"last_object_clicked": {"lat": 37.58, "lng": 126.96}, "last_active_drawing": None},
        {"last_object_clicked": {"lat": 37.58, "lng": 126.96}, "last_active_drawing": {"properties": {"emd_cd": "11110101"}}},
    ])
    monkeypatch.setattr(map_view, "st_folium", lambda *a, **k: next(outs))
    kw = dict(sigungu={"type": "FeatureCollection", "features": []}, emd={"type": "FeatureCollection", "features": []}, emd_style={},
              parcels=[{"key": "p1", "lat": 37.58, "lng": 126.96, "status": "CANDIDATE", "label": "x", "emd_cd": "11110101"}],
              focus=None, bbox=None, basis="notice", map_id="11110")
    assert map_view.render_leaflet(**kw) == map_style.MapEvent(pick="p1", dong=None)
    assert map_view.render_leaflet(**kw) == map_style.MapEvent(pick=None, dong="11110101")  # 같은 클릭은 다시 알리지 않는다


def test_leaflet_pin_popup_is_address_only():
    sig = {"type": "FeatureCollection", "features": [_sq("sig_cd", "11110", 37.57, 126.95, 37.60, 127.0)]}
    emd = {"type": "FeatureCollection", "features": [_sq("emd_cd", "11110101", 37.57, 126.95, 37.60, 126.975)]}
    parcels = [{"key": "p1", "lat": 37.58, "lng": 126.96, "status": "CANDIDATE", "label": "1번지 · 1차 후보",
                "address": "서울특별시 종로구 1번지", "emd_cd": "11110101"}]
    html = map_view.leaflet_map(
        sigungu=sig, emd=emd, emd_style={"11110101": {"fill": "#4caf50", "queried": True, "tip": "청운동"}},
        parcels=parcels, bbox=[[37.57, 126.95], [37.60, 127.0]], basis="notice",
    ).get_root().render()
    assert "서울특별시 종로구 1번지" in html and "bindPopup" in html
    assert "1번지 · 1차 후보" not in html  # 핀 옆 글은 주소만. 상태는 범례·상세에만


def test_geocoded_view_fits_queried_dongs_not_sigungu():
    """좌표를 받은 뒤에는 방금 연 동(zoom_to)이나 시·군·구 전체가 아니라 조회한 동 경계로 맞춘다."""
    sig = {"type": "FeatureCollection", "features": [_sq("sig_cd", "11110", 37.50, 126.90, 37.70, 127.10)]}
    emd = {"type": "FeatureCollection", "features": [
        _sq("emd_cd", "11110101", 37.57, 126.95, 37.60, 126.975),
        _sq("emd_cd", "11110102", 37.61, 126.98, 37.63, 127.00),
    ]}
    mapped = pd.DataFrame([{"lat": 37.58, "lng": 126.96}])
    box = map_view.view_bbox(emd=emd, queried_emd={"11110101"}, mapped=mapped, zoom_to="11110102", sigungu=sig)
    assert box == [[37.57, 126.95], [37.60, 126.975]]


def test_before_geocode_zoom_to_dong_else_sigungu():
    sig = {"type": "FeatureCollection", "features": [_sq("sig_cd", "11110", 37.50, 126.90, 37.70, 127.10)]}
    emd = {"type": "FeatureCollection", "features": [
        _sq("emd_cd", "11110101", 37.57, 126.95, 37.60, 126.975),
        _sq("emd_cd", "11110102", 37.61, 126.98, 37.63, 127.00),
    ]}
    empty = pd.DataFrame(columns=["lat", "lng"])
    assert map_view.view_bbox(emd=emd, queried_emd={"11110101"}, mapped=empty, zoom_to="11110102", sigungu=sig) == [
        [37.61, 126.98], [37.63, 127.00]]
    assert map_view.view_bbox(emd=emd, queried_emd=set(), mapped=empty, zoom_to=None, sigungu=sig) == [
        [37.50, 126.90], [37.70, 127.10]]


def test_geocoded_without_dong_polygon_fits_pins():
    sig = {"type": "FeatureCollection", "features": [_sq("sig_cd", "11110", 37.50, 126.90, 37.70, 127.10)]}
    mapped = pd.DataFrame({"lat": [37.58, 37.581], "lng": [126.96, 126.961]})
    box = map_view.view_bbox(
        emd={"type": "FeatureCollection", "features": []}, queried_emd={"11110101"}, mapped=mapped, zoom_to=None, sigungu=sig,
    )
    assert box[0][0] <= 37.58 and box[1][0] >= 37.581
    assert box[0][1] <= 126.96 and box[1][1] >= 126.961
    assert box[1][0] - box[0][0] < 0.05  # 시·군·구 전체(0.2도)가 아니다


def test_selection_bbox_covers_every_chosen_pin():
    mapped = pd.DataFrame({
        "parcel_key": ["a", "b", "c"],
        "lat": [37.50, 37.62, 37.70],
        "lng": [126.90, 127.00, 127.20],
        "geo_status": ["OK", "OK", "OK"],
    })
    box = map_view.selection_bbox(mapped, {"a", "c"})
    assert box[0][0] <= 37.50 and box[1][0] >= 37.70
    assert box[0][1] <= 126.90 and box[1][1] >= 127.20
    assert map_view.selection_bbox(mapped, {"b"}) is None  # 핀 하나는 그 핀으로 확대한다


def test_list_pick_zooms_to_that_pin_not_the_whole_selection():
    mapped = pd.DataFrame({
        "parcel_key": ["a", "b"], "lat": [37.50, 37.70], "lng": [126.90, 127.20], "geo_status": ["OK", "OK"],
    })
    wide = [[37.4, 126.8], [37.8, 127.3]]
    focus, box = map_view._camera({"a", "b"}, "b", 1, mapped, wide)
    assert focus == "b"
    assert box[0][0] > 37.60 and box[1][0] < 37.80  # b 핀 근처. a까지 벌리지 않는다
    many, fit = map_view._camera({"a", "b"}, None, 0, mapped, wide)
    assert many is None and fit[0][0] <= 37.50 and fit[1][0] >= 37.70


def test_leaflet_picked_pin_is_bigger():
    small, big = map_view.pin_icon("CANDIDATE", "x"), map_view.pin_icon("CANDIDATE", "x", big=True)
    assert small.options["icon_size"][0] < big.options["icon_size"][0]
