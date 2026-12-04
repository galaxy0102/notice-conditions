"""2단계 '후보 건물' 한 화면: 화면 나누기 없음, 좌표는 버튼으로만, 표 행 → 지도 이동, 조건별 비교 표."""

import pandas as pd

from app import tab_region
from core import building_api, geocode
from core.store import saved
from tests.test_app_smoke import fake_items, fakes, member, open_work, run_query  # noqa: F401 - fixture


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
    assert labels.index("Excel 내려받기") < labels.index("CSV 내려받기")
    assert any(b.key == "cand-list-save" for b in at.button)
    at.button(key="cand-list-save").click().run()
    assert not at.exception
    assert saved.list_building_lists(member["account_id"])
    at.button(key="step-3").click().run()
    assert all(b.key != "cand-list-save" for b in at.button)


def test_pick_shows_wrapping_comparison_table(fakes):  # noqa: F811
    at = run_query(open_work())
    df, _ = building_api.to_dataframe(fake_items("10100"))
    at.session_state["map_pick"] = geocode.parcel_key(df.iloc[0])
    at.run()
    assert not at.exception
    assert not any(e.label == "선택한 건물" for e in at.expander)  # 표 안이 아니라 지도 아래 패널
    assert any("선택한 건물" in h.value for h in at.subheader)
    # '조건별 비교'는 줄바꿈되는 st.table(st.dataframe은 칸 너비에서 글자가 잘린다)
    assert any("조건" in t.value.columns for t in at.table)
