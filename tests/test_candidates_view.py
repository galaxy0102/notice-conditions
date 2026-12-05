"""2단계 '후보 건물' 한 화면: 화면 나누기 없음, 좌표는 버튼으로만, 표 행 → 지도 이동, 조건별 비교 표."""

from datetime import date

import pandas as pd

from app import tab_region
from core import building_api, geocode
from core.store import saved
from tests.test_app_smoke import _map_table, fake_items, fakes, member, open_work, run_query  # noqa: F401 - fixture


def test_single_screen_no_section_switch(fakes):  # noqa: F811
    at = run_query(open_work())
    assert not at.segmented_control  # '지역 일괄 대조 | 지도' 나누기 없음
    assert any("지도 바로 아래" in c.value for c in at.caption)  # 상세는 지도 바로 아래 패널
    assert any("경계는 브이월드" in c.value for c in at.caption)  # 지도 자리
    assert at.get("data_editor")  # 후보 표(대조표, 맨 앞에 지도 표시 체크)
    assert any(b.label == "지도에 건물 표시" for b in at.button)


def test_geocode_only_on_button(fakes, monkeypatch):  # noqa: F811
    calls = []

    def fake_geo(df, cache, **kw):
        calls.append(kw.get("statuses"))
        return geocode.GeocodeResult(calls=3, found=3, calls_by={"vworld": 3})

    monkeypatch.setattr(geocode, "provider", lambda: "vworld")
    monkeypatch.setattr(geocode, "geocode_buildings", fake_geo)
    at = run_query(open_work())
    assert calls == []  # 건축물대장 조회만으로는 좌표를 받지 않는다
    btn = next(b for b in at.button if b.label == "지도에 건물 표시")
    assert any("브이월드에서 받습니다" in c.value for c in at.caption)  # 어디서 몇 번 부르는지는 버튼 옆 안내로
    btn.click().run()
    assert len(calls) == 1 and not at.exception


def test_row_select_focuses_map(monkeypatch):
    state = {"map_pick": None, "map_focus": None}
    monkeypatch.setattr(tab_region.st, "session_state", state)
    df = pd.DataFrame({"parcel_key": ["a", "b"], "mgmBldrgstPk": ["pa", "pb"]})
    assert tab_region.focus_row(df, [1]) is True
    assert state["map_focus"] == state["map_pick"] == "b"
    assert state["map_focus_pk"] == "pb"
    assert tab_region.focus_row(df, [1]) is False  # 같은 선택이 남아 있어도 다시 옮기지 않는다(핀 클릭이 우선)


def test_save_building_list_sits_under_the_map_panel(fakes, member):  # noqa: F811
    """목록 저장은 후보 화면(지도 패널 아래)에만 있고, 안내문 화면에는 없다."""
    at = open_work()
    at.session_state["account"] = member
    run_query(at)
    labels = [d.label for d in at.download_button]
    assert labels.index(".xlsx 내려받기") < labels.index("CSV 내려받기")
    assert any(t.label == "엑셀에 '비해당' 시트도 넣기" for t in at.toggle)
    assert not any("비해당" in c.label for c in at.checkbox)
    assert any(b.key == "cand-list-save" for b in at.button)
    at.button(key="cand-list-save").click().run()
    assert not at.exception
    assert saved.list_building_lists(member["account_id"])
    at.button(key="step-3").click().run()
    assert all(b.key != "cand-list-save" for b in at.button)


def test_comparison_table_drops_notice_columns_and_colors_results():
    from app.tab_region import _comparison_table

    only = _comparison_table(
        ["경과연수"], {}, {"경과연수": {"기준": "30년", "대장값": "40", "결과": "PASS"}},
    )
    assert "공고 기준" not in only and "조례 결과" in only and "cmp-pass" in only
    both = _comparison_table(
        ["경과연수"],
        {"경과연수": {"기준": "30년", "결과": "FAIL"}},
        {"경과연수": {"기준": "30년", "결과": "UNKNOWN"}},
    )
    assert "공고 기준" in both and "cmp-fail" in both and "cmp-check" in both


def test_pick_shows_wrapping_comparison_table(fakes):  # noqa: F811
    at = run_query(open_work())
    df, _ = building_api.to_dataframe(fake_items("10100"))
    at.session_state["map_pick"] = geocode.parcel_key(df.iloc[0])
    at.run()
    assert not at.exception
    assert not any(e.label == "선택한 건물" for e in at.expander)  # 표 안이 아니라 지도 아래 패널
    assert any("선택한 건물" in h.value for h in at.subheader)
    # 조건별 비교는 줄바꿈되는 표다. 결과 칸은 충족·미충족·확인 필요 색 클래스를 가진다.
    cmp = next(m.value for m in at.markdown if 'class="cmp-title"' in m.value)
    assert "조례 기준" in cmp and any(c in cmp for c in ("cmp-pass", "cmp-fail", "cmp-check"))


def test_picked_building_tab_folds_and_steps_through_selection(fakes):  # noqa: F811
    """고른 건물은 접는 탭이고, 표를 여러 개 고르면 이전·다음으로 옮겨 본다."""
    at = run_query(open_work())
    df, _ = building_api.to_dataframe(fake_items("10100"))
    at.session_state["map_pick"] = geocode.parcel_key(df.iloc[0])
    at.session_state["map_focus_pk"] = str(df.iloc[0]["mgmBldrgstPk"])
    at.run()
    assert any(b.key == "card-picked-fold" for b in at.button)
    at.button(key="card-picked-fold").click().run()
    assert any(b.key == "card-picked-edit" for b in at.button)  # 접으면 상세는 숨고 다시 펼칠 수 있다
    assert not any("선택한 건물" in h.value for h in at.subheader)
    at.button(key="card-picked-edit").click().run()
    assert any("선택한 건물" in h.value for h in at.subheader)
    at.button(key="map-select-all").click().run()
    assert any(b.key == "picked-next" for b in at.button)
    at.button(key="picked-next").click().run()
    moved = at.session_state["map_focus_pk"]
    at.button(key="picked-next").click().run()
    assert at.session_state["map_focus_pk"] != moved
    at.button(key="picked-prev").click().run()
    assert at.session_state["map_focus_pk"] == moved


def test_ordinance_status_filter_and_bun_range(fakes):  # noqa: F811
    """조례만으로 찾으면 상태 필터에 '조례만 충족'이 없고, 본번 범위는 목록 행을 줄인다."""
    at = run_query(open_work())
    opts = list(at.multiselect(key="status-filter").options)
    assert "조례만 충족" not in opts and "소규모 노후 건축물" in opts and "확인필요" in opts
    assert "ORDINANCE_ONLY" in tab_region.status_options("notice")
    before = len(_map_table(at))
    at.number_input(key="flt-bun-lo").set_value(4).run()
    got = _map_table(at)
    assert got is not None and 1 <= len(got) < before


def test_list_filters_keep_bounds_and_drop_blanks(monkeypatch):
    """지번·사용승인일·경과연수는 이상·이하(경계 포함). 범위가 있으면 값이 없는 행은 빠진다."""
    df = pd.DataFrame({
        "status": ["CANDIDATE", "CANDIDATE", "CANDIDATE", "CANDIDATE", "NEEDS_CHECK"],
        "bun": ["1", "2", "3", "4", "2"],
        "useAprDay": ["19791231", "19800101", "19800102", "19800101", ""],
        "age_years": [29, 30, 31, 30, pd.NA],
        "mgmBldrgstPk": ["a", "b", "c", "d", "e"],
    })
    state = {"status-filter": ["CANDIDATE", "NEEDS_CHECK"]}
    monkeypatch.setattr(tab_region.st, "session_state", state)
    assert list(tab_region.apply_list_filters(df, "notice")["mgmBldrgstPk"]) == ["a", "b", "c", "d", "e"]
    state["flt-age-lo"], state["flt-age-hi"] = 30, 30
    assert list(tab_region.apply_list_filters(df, "notice")["mgmBldrgstPk"]) == ["b", "d"]
    state["flt-age-lo"] = state["flt-age-hi"] = None
    state["flt-bun-lo"], state["flt-bun-hi"] = 2, 3
    assert list(tab_region.apply_list_filters(df, "notice")["mgmBldrgstPk"]) == ["b", "c", "e"]
    state["flt-bun-lo"] = state["flt-bun-hi"] = None
    state["flt-apr-from"] = state["flt-apr-to"] = date(1980, 1, 1)
    assert list(tab_region.apply_list_filters(df, "notice")["mgmBldrgstPk"]) == ["b", "d"]
