"""네이버 지도 컴포넌트(app/naver_map.py): 브라우저로 보내는 데이터, 사용 가능 여부."""

import json

import pandas as pd
import pytest

from app import map_style, naver_map


def _mapped() -> pd.DataFrame:
    rows = []
    for i in range(7):  # 동 두 곳(11110101 4필지, 11110102 3필지), 첫 필지에는 건물 두 동
        b = "10100" if i < 4 else "10200"
        rows.append({"parcel_key": f"p{i}", "lat": 37.58 + i * 1e-3, "lng": 126.97, "status": "NEEDS_CHECK" if i else "CANDIDATE",
                     "platPlc": f"서울특별시 종로구 {i}번지", "bjdongCd": b, "mgmBldrgstPk": f"pk{i}"})
    rows.append(dict(rows[0], status="NEEDS_CHECK", mgmBldrgstPk="pk0b"))
    return pd.DataFrame(rows)


def test_parcels_and_bubbles():
    items = naver_map.parcel_items(_mapped(), "11110", "notice")
    assert len(items) == 7 and items[0]["status"] == "CANDIDATE" and "외 1동" in items[0]["label"]
    bubbles = naver_map.dong_bubbles(items)
    assert {b["emd_cd"]: b["count"] for b in bubbles} == {"11110101": 4, "11110102": 3}
    assert sum(b["count"] for b in bubbles) == len(items)


def test_render_payload(monkeypatch):
    monkeypatch.setenv("NAVER_MAP_KEY_ID", "kid-123")
    monkeypatch.setenv("NAVER_MAP_KEY_SECRET", "very-secret-value")
    seen = {}
    monkeypatch.setattr(naver_map, "_component", lambda **kw: seen.update(kw) or None)
    items = naver_map.parcel_items(_mapped(), "11110", "ordinance")
    ev = naver_map.render(
        key="kid-123", sigungu={"type": "FeatureCollection", "features": []}, emd={"type": "FeatureCollection", "features": []},
        emd_style={"11110101": {"fill": "#4caf50", "queried": True, "tip": "청운동"}}, parcels=items,
        dongs=naver_map.dong_bubbles(items), focus=None, bbox=[[37.5, 126.9], [37.6, 127.0]], basis="ordinance", map_id="11110",
    )
    data = seen["data"]
    assert data["key"] == "kid-123" and "very-secret-value" not in json.dumps(data, ensure_ascii=False)
    assert data["svgs"]["CANDIDATE"] == map_style.pin_svg("CANDIDATE", 30, "소규모 노후 건축물")
    assert {p["status"] for p in data["parcels"]} <= set(data["svgs"])
    assert "소규모 노후 건축물" in data["legend"]
    assert ev == map_style.MapEvent(pick=None, dong=None)


def test_render_reports_clicks_and_auth_failure(monkeypatch):
    class R:
        pick, dong, auth_failed = "p3", None, True
    state = {}
    monkeypatch.setattr(naver_map, "_component", lambda **kw: R())
    monkeypatch.setattr(naver_map.st, "session_state", state)
    ev = naver_map.render(key="k", sigungu={}, emd={}, emd_style={}, parcels=[], dongs=[], focus=None, bbox=None,
                          basis="notice", map_id="x")
    assert ev == map_style.MapEvent(pick="p3", dong=None, auth_failed=True)
    assert state["naver_auth_failed"] is True  # 이 세션은 이제 Leaflet 폴백


@pytest.mark.parametrize("key, failed, want", [("kid", False, True), ("", False, False), ("kid", True, False)])
def test_available_needs_key_and_no_auth_failure(monkeypatch, key, failed, want):
    monkeypatch.setenv("NAVER_MAP_KEY_ID", key)
    monkeypatch.setattr(naver_map.st, "session_state", {"naver_auth_failed": True} if failed else {})
    assert naver_map.available() is want


def test_pin_address_is_plat_only():
    """핀 옆에 뜨는 글은 지번 주소만. 상태 이름·'외 N동'은 상세 창으로 보낸다."""
    items = naver_map.parcel_items(_mapped(), "11110", "notice")
    assert items[0]["address"] == "서울특별시 종로구 0번지"
    assert "외 1동" not in items[0]["address"] and "·" not in items[0]["address"]
    assert "InfoWindow" in naver_map.JS and "p.address" in naver_map.JS
    assert "title: p.address" in naver_map.JS
    assert "root._focusTok" in naver_map.JS and "map.setZoom(18)" in naver_map.JS  # 고른 핀이 가운데 오도록 확대


def test_unselected_pins_are_dim_when_a_selection_exists():
    items = naver_map.parcel_items(_mapped(), "11110", "notice", highlight={"p0", "p5"})
    dim = {p["key"] for p in items if p["dim"]}
    assert dim == {"p1", "p2", "p3", "p4", "p6"}
    assert all(not p["dim"] for p in naver_map.parcel_items(_mapped(), "11110", "notice"))
    assert "p.dim" in naver_map.JS and "svgs_dim" in naver_map.JS


def test_picked_parcels_are_marked_big():
    """대조표에서 체크한 건물(대장PK)이 있는 필지는 크게(picked), 그 필지의 다른 동이어도 같다."""
    items = naver_map.parcel_items(_mapped(), "11110", "notice", picks={"pk0b", "pk5"})
    picked = {p["key"] for p in items if p["picked"]}
    assert picked == {"p0", "p5"}
    assert not any(p["picked"] for p in naver_map.parcel_items(_mapped(), "11110", "notice"))
