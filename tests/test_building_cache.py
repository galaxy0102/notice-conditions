"""SQLite building_cache + cache-aside 조회."""

from datetime import date

import pandas as pd
import pytest

from core import building_api
from core.building_cache import (
    BuildingSearchResult,
    connect,
    get,
    list_by_lawd,
    mock_row,
    search_building,
    upsert,
    upsert_from_title_df,
)
from core.pipeline import run_region


def title_df(address: str = "서울특별시 종로구 청운동 12-3", bjd: str = "10100") -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "platPlc": address,
                "newPlatPlc": "",
                "grndFlrCnt": 2,
                "totArea": 120.5,
                "mainPurpsCdNm": "단독주택",
                "etcPurps": "",
                "strctCdNm": "벽돌구조",
                "etcStrct": "",
                "useAprDay": "19850301",
                "sigunguCd": "11110",
                "bjdongCd": bjd,
            }
        ]
    )


def fake_fetch(df: pd.DataFrame, calls: list | None = None):
    def fetch(sgg, bjd, **_k):
        if calls is not None:
            calls.append(bjd)
        return building_api.DongResult(df, len(df), 1, 0.01, [], [])

    return fetch


def test_schema_and_unique(tmp_path):
    db = tmp_path / "c.db"
    with connect(db) as conn:
        cols = {r[1] for r in conn.execute("pragma table_info(building_cache)")}
    assert cols >= {
        "lawd_cd",
        "address",
        "building_age",
        "total_floors",
        "total_area",
        "main_purpose",
        "structure",
        "created_at",
    }
    row = mock_row("11110", "서울특별시 종로구 청운동 1")
    upsert(row, path=db)
    upsert(row, path=db)
    with connect(db) as conn:
        n = conn.execute("select count(*) from building_cache").fetchone()[0]
    assert n == 1


def test_list_by_lawd_recent_first(tmp_path):
    db = tmp_path / "c.db"
    upsert(mock_row("11110", "서울특별시 종로구 청운동 1"), path=db)
    upsert(mock_row("11110", "서울특별시 종로구 청운동 2"), path=db)
    upsert(mock_row("11680", "서울특별시 강남구 역삼동 1"), path=db)
    rows = list_by_lawd("11110", path=db)
    assert [r.address for r in rows] == [
        "서울특별시 종로구 청운동 2",
        "서울특별시 종로구 청운동 1",
    ]


def test_cache_hit_skips_api(tmp_path):
    db = tmp_path / "c.db"
    calls: list = []
    addr = "서울특별시 종로구 청운동 12-3"
    first = search_building("11110", addr, path=db, fetch_dong=fake_fetch(title_df(addr), calls))
    assert first.source == "live" and first.api_calls == 1 and not first.mocked
    assert first.row.main_purpose == "단독주택"
    second = search_building("11110", addr, path=db, fetch_dong=fake_fetch(title_df(addr), calls))
    assert second.source == "cache" and second.api_calls == 0
    assert calls == ["10100"]  # 두 번째는 fetch를 안 탐


def test_unmatched_address_does_not_use_first_dong_row(tmp_path):
    db = tmp_path / "c.db"
    q = "서울특별시 종로구 청운동 99-1"
    r = search_building("11110", q, path=db, fetch_dong=fake_fetch(title_df("서울특별시 종로구 청운동 12-3")))
    assert r.row.address == q
    assert r.mocked
    assert r.row.main_purpose == "단독주택"  # 모의 값. 대장 12-3 건물의 용도를 쓰지 않음


def test_api_failure_caches_mock(tmp_path):
    db = tmp_path / "c.db"

    def boom(sgg, bjd, **_k):
        raise building_api.BuildingApiServerError("503", "down")

    r = search_building("11110", "서울특별시 종로구 청운동 99", path=db, fetch_dong=boom)
    assert r.source == "live" and r.mocked and r.row.building_age == 35
    again = search_building("11110", "서울특별시 종로구 청운동 99", path=db, fetch_dong=boom)
    assert again.source == "cache" and again.api_calls == 0


def test_upsert_from_dong_lookup_then_address_hit(tmp_path):
    db = tmp_path / "c.db"
    addr = "서울특별시 종로구 청운동 12-3"
    n = upsert_from_title_df("11110", title_df(addr), path=db, ref=date(2026, 11, 15))
    assert n == 1
    row = get("11110", addr, path=db)
    assert row and row.building_age == 41 and row.total_area == 120.5


def test_pipeline_persist_writes_cache(tmp_path):
    db = tmp_path / "c.db"
    df = title_df()
    fetch = fake_fetch(df)
    cache: dict = {}
    run_region(
        "11110",
        ["10100"],
        None,
        None,
        date(2026, 11, 15),
        cache,
        fetch=fetch,
        persist=lambda sgg, _b, frame: upsert_from_title_df(sgg, frame, path=db),
    )
    assert get("11110", "서울특별시 종로구 청운동 12-3", path=db)


def test_search_rejects_bad_input(tmp_path):
    db = tmp_path / "c.db"
    with pytest.raises(ValueError, match="5자리"):
        search_building("11", "서울", path=db)
    with pytest.raises(ValueError, match="주소"):
        search_building("11110", "  ", path=db)


def test_result_dict_roundtrip():
    r = BuildingSearchResult("cache", 0, mock_row("11110", "x"))
    d = r.as_dict()
    assert d["source"] == "cache" and d["row"]["lawd_cd"] == "11110"
