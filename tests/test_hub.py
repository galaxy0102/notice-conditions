"""셸 단계(C1 랜딩 · C2 허브 · 본 작업 헤더)와 셸이 정한 상태로 본 작업 화면이 열리는지(app/entry_shell.py, app/main.py)."""

from streamlit.testing.v1 import AppTest

from core.store import saved
from tests.test_app_smoke import APP, fakes, member  # noqa: F401

GUEST = {"account_id": None, "login_id": None, "guest": True}


def started(acc: dict) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["account"] = acc
    at.run()
    assert not at.exception
    return at


def test_hub_and_header_stages_draw_no_old_switch(fakes):  # noqa: F811
    """C2(허브)에서는 셸만 그리고 멈춘다. 본 작업 화면에는 예전 위쪽 라디오·허브 버튼이 없다."""
    at = started(GUEST)
    assert "shared.mode" not in at.session_state or at.session_state["shared.mode"] is None
    assert not at.radio and not at.button
    at.session_state["shared.mode"] = "work"
    at.session_state["home_mode"] = "region"
    at.run()
    assert not at.exception and not at.radio and not any(b.key.startswith("hub-") for b in at.button)


def test_guest_cannot_stay_on_manage_page(fakes):  # noqa: F811
    at = started(GUEST)
    at.session_state["shared.mode"] = "saved"  # 게스트가 직접 넣어도 허브로
    at.run()
    assert "shared.mode" not in at.session_state or at.session_state["shared.mode"] is None


def test_general_without_path_goes_back_to_hub(fakes):  # noqa: F811
    at = started(GUEST)
    at.session_state["shared.mode"] = "general"
    at.run()
    assert "shared.mode" not in at.session_state or at.session_state["shared.mode"] is None


def test_member_template_opens_letters_screen(fakes, member):  # noqa: F811
    tid = saved.save_template(member["account_id"], "letter", "어르신용", "{{지번주소}} 안내")
    at = started(member)
    at.session_state["shared.mode"] = "saved"  # 셸 S1 '전체 관리'
    at.run()
    assert any("1개 틀" in m.value for m in at.markdown)
    at.button(key=f"sv-tload-{tid}").click().run()
    ss = at.session_state
    assert not at.exception and (ss["shared.mode"], ss["stage"], ss["screen"]) == ("work", "work", "letters")
    assert any("시·군·구를 고르세요" in i.value for i in at.info)  # 지역을 아직 안 골랐으면 처음 화면으로 안내


def test_my_building_checks_one_lot_then_goes_to_support(fakes, monkeypatch):  # noqa: F811
    """경로 1: 지번 입력 → 필지 대장(테스트 대장) → 법정·조례 기준 결과(상태 배지) → '이 지역 지원 사업 찾기'(지역·주소 넘김)."""
    from core import building_api
    from tests.test_general_core import _ledger, _row

    calls = []
    monkeypatch.setattr(building_api, "fetch_dong", lambda s, b, extra=None, **k: calls.append(extra) or _ledger([_row("p1", "0012", "0003")]))
    at = started(GUEST)
    at.session_state["shared.mode"] = "general"  # 셸 G0 '내 건물 확인하기'(G1-1)
    at.session_state["general.step"] = "my_building"
    at.run()
    at.text_input(key="general.check-addr").input("서울 종로구 청운동 12-3").run()
    at.button(key="general.check-go").click().run()
    assert not at.exception and calls == [{"platGbCd": "0", "bun": "0012", "ji": "0003"}]
    assert any("st-badge" in m.value and "해당 가능" in m.value for m in at.markdown) and any("지자체 심사" in c.value for c in at.caption)  # 심사 안내는 조용한 문단
    assert at.button(key="g-to-support").proto.type == "primary"  # 파랑은 결과 카드의 다음 동작 하나
    assert at.button(key="card-g1addr-edit") and not any(b.key == "general.check-go" for b in at.button)  # 주소 카드는 접힌다
    shown = " ".join(m.value for m in at.markdown)
    assert "충족" in shown and "PASS" not in shown and "cmp" in shown and not at.dataframe  # 조건별 비교. 엔진 값(PASS)은 보이지 않는다
    assert at.session_state["shared.region"] == {"sigungu_cd": "11110"}
    at.button(key="g-to-support").click().run()
    assert at.session_state["general.step"] == "support" and at.session_state["shared.address"]["bun"] == 12


def test_my_building_explains_bad_address(fakes):  # noqa: F811
    at = started(GUEST)
    at.session_state["shared.mode"] = "general"
    at.session_state["general.step"] = "my_building"
    at.run()
    at.text_input(key="general.check-addr").input("대흥동 10").run()
    at.button(key="general.check-go").click().run()
    assert not at.exception and any("여러 곳" in e.value for e in at.error)
    at.text_input(key="general.check-addr").input("서울 종로구 자하문로 1").run()  # 도로명, 네이버 지도 키 없음(테스트)
    at.button(key="general.check-go").click().run()
    assert any("네이버 지도 키" in e.value for e in at.error) and "general.check" not in at.session_state
