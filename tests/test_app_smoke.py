"""Streamlit 화면 자동 점검(AppTest). 외부 API(건축물대장·브이월드·LLM)는 모두 가짜로 바꾼다.

화면을 사람이 눌러 보기 전에 '예외 없이 그려지는지', '조회 → 판정 → 안내문·지도'가 이어지는지를 잡는다.
"""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core import boundaries, building_api, regions

APP = str(Path(__file__).resolve().parents[1] / "app" / "main.py")


def fake_items(bjd: str) -> list[dict]:
    base = {
        "platPlc": "가상시 가상구 가상동 {n}번지", "newPlatPlc": "", "bldNm": "", "dongNm": "",
        "mainAtchGbCdNm": "주건축물", "regstrGbCdNm": "일반", "regstrKindCdNm": "일반건축물",
        "strctCdNm": "벽돌구조", "etcStrct": "", "mainPurpsCdNm": "단독주택", "etcPurps": "주택",
        "grndFlrCnt": 2, "ugrndFlrCnt": 0, "hhldCnt": 1, "fmlyCnt": 0,
        "sigunguCd": "11110", "bjdongCd": bjd, "platGbCd": "0", "ji": "0",
    }
    rows = []
    for n, (apr, area) in enumerate([("19800101", 120.0), ("", 90.0), ("20150101", 100.0), ("19750505", 900.0)], 1):
        rows.append(dict(base, platPlc=base["platPlc"].format(n=n), useAprDay=apr, totArea=area, bun=str(n),
                         mgmBldrgstPk=f"{bjd}{n:04d}"))
    return rows


@pytest.fixture
def fakes(monkeypatch):
    calls = []

    def fetch_dong(sgg, bjd, **kw):
        calls.append(bjd)
        df, missing = building_api.to_dataframe(fake_items(bjd))
        return building_api.DongResult(df, len(df), 1, 0.01, missing, [])

    square = {"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {"sig_cd": "11110", "emd_cd": "11110101", "full_nm": "가상동"},
        "geometry": {"type": "MultiPolygon", "coordinates": [[[[126.96, 37.58], [126.98, 37.58], [126.98, 37.60], [126.96, 37.58]]]]},
    }]}
    monkeypatch.setattr(building_api, "fetch_dong", fetch_dong)
    monkeypatch.setattr(building_api, "api_key", lambda: "TEST")
    monkeypatch.setattr(boundaries, "sigungu_boundary", lambda *a, **k: square)
    monkeypatch.setattr(boundaries, "emd_boundaries", lambda *a, **k: square)
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    from core import notice_hunter
    monkeypatch.setattr(notice_hunter, "search_candidates", lambda *a, **k: ([], 0))  # 네이버 검색 호출 없음
    monkeypatch.setattr(notice_hunter, "bojo_candidates", lambda *a, **k: [])  # 보조금 포털 호출 없음
    return calls


@pytest.fixture
def member():
    """로그인한 계정(임시 DB). '검수 완료로 저장'은 이 계정의 저장 내역(saved_notices)에 쌓인다."""
    from core.store import accounts, terms

    a = accounts.create_account("tester", "pw123456", {k: t.version for k, t in terms.TERMS.items()})
    return {"account_id": a.id, "login_id": a.login_id, "guest": False}


class FakeWheels:
    """처음 화면 휠 대신: 마지막으로 그린 휠(옵션·비활성)을 기록하고, pick()으로 고른 값을 다음 실행에 돌려준다."""

    def __init__(self):
        self.shown: dict[str, dict] = {}
        self.picks: dict[str, object] = {}

    def __call__(self, label, options, value, *, key, format_func=str, disabled=False, placeholder="", **_):
        from app import wheel_picker

        self.shown[key] = {"label": label, "options": list(options), "value": value, "disabled": disabled,
                           "reveal": _.get("reveal", False)}
        return self.picks.pop(key, wheel_picker.NOTHING)

    def pick(self, at, k: str, value):
        self.picks[f"home-{k}-wheel"] = value
        at.run()

    def hit(self, at, q: str, i: int = 0):
        """검색어 q의 결과 휠에서 i번째를 고른다."""
        self.picks[f"home-hit-wheel-{q}"] = i
        at.run()

    def opts(self, k: str) -> list:
        return self.shown[f"home-{k}-wheel"]["options"]

    def off(self, k: str) -> bool:
        return self.shown[f"home-{k}-wheel"]["disabled"]

    def reveal(self, k: str) -> bool:
        return self.shown[f"home-{k}-wheel"]["reveal"]

    def val(self, k: str):
        return self.shown[f"home-{k}-wheel"]["value"]


@pytest.fixture
def wheels(monkeypatch):
    from app import wheel_picker

    fake = FakeWheels()
    monkeypatch.setattr(wheel_picker, "wheel", fake)
    return fake


def new_app() -> AppTest:
    """로그인한 상태의 앱."""
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["account"] = {"account_id": None, "login_id": "test", "guest": False}
    at.session_state["shared.mode"] = "work"  # 셸 C2·W0 모달을 건너뛰고 실무용 '소규모 노후 건축물 검색'(W2-1)
    at.session_state["home_mode"] = "region"
    return at


def open_work(sgg: str = "11110", dongs: list[str] | None = None, all_dongs: bool = False) -> AppTest:
    """처음 화면을 건너뛰고 작업 화면을 연다(지역: 종로구 청운동)."""
    at = new_app()
    at.run()
    at.session_state["region"] = {"sgg": sgg, "all": all_dongs, "dongs": dongs if dongs is not None else ["10100"], "v": 1}
    at.session_state["stage"] = "work"
    at.run()
    assert not at.exception
    return at


def run_query(at: AppTest) -> AppTest:
    """조회 범위 카드의 '건축물대장 조회'. 조회 뒤 접힌 카드는 [바꾸기]로 다시 연다."""
    if not any(b.label == "건축물대장 조회" for b in at.button):
        at.button(key="card-w3scope-edit").click().run()
    next(b for b in at.button if b.label == "건축물대장 조회").click().run()
    assert not at.exception
    return at


def metric(at: AppTest, label: str) -> str:
    return next(m.value for m in at.metric if m.label == label)


def open_home(mode: str | None = "region") -> AppTest:
    """실무용 처음 화면. mode: 셸 W0 모달에서 고른 카드('region' = W2-1, 'upload' = W1-1). None이면 고른 적 없음(저장 작업에서 들어온 경우)."""
    at = new_app()
    at.session_state["home_mode"] = mode
    at.run()
    assert not at.exception
    return at


def test_home_opens_the_card_picked_in_w0(fakes, wheels):
    """시작 카드는 셸 W0 모달에서 고른다: 처음 화면에는 고른 칸만. 저장 작업을 열고 ①로 오면(고른 카드 없음) 공고 업로드 칸."""
    at = open_home("region")
    assert any(h.value == "소규모 노후 건축물 검색" for h in at.subheader) and list(wheels.shown) == ["home-sido-wheel"]
    assert not at.get("file_uploader") and not any(b.key.startswith("home-pick-") for b in at.button)
    at = open_home("upload")
    assert any(h.value == "사업 공고 직접 업로드" for h in at.subheader) and at.get("file_uploader")
    assert at.button(key="step-1-cur").label == "1 공고·조회 범위"  # 공고 업로드는 1단계가 공고 올리기·검수·조회 범위
    at = open_home(None)
    assert at.session_state["shared.mode"] == "work" and any(h.value == "사업 공고 직접 업로드" for h in at.subheader)


def test_upload_without_a_notice_can_search_by_ordinance(fakes, wheels):
    """공고가 없으면 작은 버튼으로 조례 검색 카드가 열리고, 그 카드를 접으면 공고 올리기로 돌아간다."""
    at = open_home("upload")
    assert at.get("file_uploader")
    assert at.button(key="home-ordinance-only").label == "공고 없이 지자체 조례상 소규모 노후건축물 찾기"
    assert not any(h.value == "소규모 노후건축물 검색" for h in at.subheader)
    at.button(key="home-ordinance-only").click().run()
    assert not at.exception and not at.get("file_uploader")
    assert any(h.value == "조례상 소규모 노후건축물 찾기" for h in at.subheader)
    assert not any(h.value == "사업 공고 직접 업로드" for h in at.subheader)
    assert any(h.value == "소규모 노후건축물 검색" for h in at.subheader)
    assert not any(h.value == "조회 범위" for h in at.subheader)
    assert any("공고 올리기" in m.value and "card-sum" in m.value for m in at.markdown)
    assert list(wheels.shown) == ["home-sido-wheel"]
    at.button(key="card-w2scope-fold").click().run()
    assert at.get("file_uploader") and not any(h.value == "소규모 노후건축물 검색" for h in at.subheader)
    assert any(h.value == "사업 공고 직접 업로드" for h in at.subheader)
    at.button(key="home-ordinance-only").click().run()
    wheels.pick(at, "sido", "서울특별시")
    wheels.pick(at, "gu", "종로구")
    assert at.session_state["region"]["sgg"] == "11110"
    assert any("점검 대상" in m.value for m in at.markdown)
    from core import regions

    dong = regions.list_bjdong("11110")[0][0]
    at.multiselect(key="home-dongs-11110").set_value([dong]).run()
    at.button(key="home-start").click().run()
    assert not at.exception and at.session_state["stage"] == "work"
    assert at.session_state["notice-11110-False"] == "__none__"
    assert "notice-11110-False" not in wheels.shown  # 조례만 고르고 들어오면 공고 휠은 없다


def test_member_loads_a_saved_notice_on_the_upload_card(fakes, member):
    """로그인한 계정에 저장된 공고가 있으면 파일을 다시 올리지 않고 검수 화면으로 불러온다."""
    from core.conditions import NoticeConditions
    from core.store import saved

    sid = saved.save_notice(member["account_id"], NoticeConditions(
        notice_id="saved-one", local_gov="서울특별시 종로구", sigungu_codes=["11110"],
        program_name="저장한 점검 공고", min_years=30))
    at = new_app()
    at.session_state["account"] = member
    at.session_state["home_mode"] = "upload"
    at.run()
    assert at.selectbox(key="home-saved-notice") and at.button(key="home-load-saved").disabled
    at.selectbox(key="home-saved-notice").set_value(sid).run()
    at.button(key="home-load-saved").click().run()
    assert not at.exception and at.session_state["draft"]["saved_id"] == sid
    assert at.session_state["draft"]["notice"].program_name == "저장한 점검 공고"
    assert any(h.value == "조건 확인·검수" for h in at.subheader)


def test_home_cascade_doe_si_gu_dong_then_start(fakes, wheels):
    at = open_home()
    wheels.pick(at, "sido", "경기도")
    assert "수원시" in wheels.opts("city") and not wheels.off("city")
    wheels.pick(at, "city", "수원시")
    assert wheels.opts("gu") == ["장안구", "권선구", "팔달구", "영통구"]
    wheels.pick(at, "gu", "장안구")
    assert not at.exception and at.session_state["region"]["sgg"] == "41111"
    assert any("점검 대상" in m.value for m in at.markdown)  # 조례 카드(조례 기준만)
    assert not any(b.key == "home-search" for b in at.button) and fakes == []  # 실무용에는 웹 공고 검색이 없다
    start = at.button(key="home-start")
    assert start.disabled  # 동을 아직 안 고름
    from core import regions

    two = [c for c, _ in regions.list_bjdong("41111")[:2]]
    at.multiselect(key="home-dongs-41111").set_value(two).run()
    assert at.session_state["region"]["dongs"] == two
    at.button(key="home-start").click().run()
    assert not at.exception and at.session_state["stage"] == "work"
    at.button(key="card-w3scope-edit").click().run()  # 동이 있으면 조회 범위는 접혀 있다
    assert at.session_state["region"]["sgg"] == "41111" and len(at.multiselect(key="work-dongs-41111").value) == 2
    assert at.session_state["notice-41111-False"] == "__none__"  # 작업 화면은 공고 없이 조례 기준으로 연다
    assert "notice-41111-False" not in wheels.shown


def test_home_wheel_change_resets_lower_levels(fakes, wheels):
    """도를 바꾸면 시·군·구·군은 비고(자리 표시), 고른 지역도 풀린다."""
    at = open_home()
    wheels.pick(at, "sido", "경기도")
    wheels.pick(at, "city", "수원시")
    wheels.pick(at, "gu", "장안구")
    wheels.shown.clear()
    wheels.pick(at, "sido", "강원특별자치도")
    assert wheels.val("city") is None and "home-gu-wheel" not in wheels.shown
    assert at.session_state["region"]["sgg"] is None and not at.exception


def test_home_search_picks_dongs_one_after_another(fakes, wheels):
    at = open_home()
    at.text_input(key="home-q").input("청운동").run()
    wheels.hit(at, "청운동")
    assert at.session_state["region"]["sgg"] == "11110" and at.session_state["region"]["dongs"] == ["10100"]
    assert wheels.val("sido") == "서울특별시" and wheels.val("gu") == "종로구"  # 휠이 검색 결과로 굴러간다
    at.text_input(key="home-q").input("종로 신교동").run()
    wheels.hit(at, "종로 신교동")
    assert at.session_state["region"]["dongs"] == ["10100", "10200"]  # 같은 구 동은 쌓인다
    assert not at.exception


def test_metro_has_no_city_level(fakes, wheels):
    at = open_home()
    wheels.pick(at, "sido", "대구광역시")
    assert "home-city-wheel" not in wheels.shown  # 광역시는 시·군 단계 없이
    assert "달성군" in wheels.opts("gu")          # 바로 구·군 휠


def test_query_judge_and_rerun_without_refetch(fakes):
    at = run_query(open_work())
    assert fakes == ["10100"]
    assert metric(at, "총 건물 수") == "4"
    # 조례(종로구, 규모 수치 없음) 기준: 30년 이상 2건 후보, 사용승인일 공란 1건 확인필요, 2015년 1건 비해당
    assert (metric(at, "소규모 노후 건축물"), metric(at, "확인필요"), metric(at, "비해당")) == ("2", "1", "1")  # 조례 기준이라 '1차 후보' 대신
    at.run()  # 다시 그려도 재조회하지 않음
    assert fakes == ["10100"] and not at.exception
    assert any(d.label == ".xlsx 내려받기" for d in at.download_button)


def test_letters_and_map_sections_use_session_result(fakes):
    at = run_query(open_work())
    at.button(key="step-3").click().run()  # ③ 안내문은 위 단계 표시줄에서
    assert not at.exception and not at.segmented_control
    open_letter(at, 2)
    assert any("1건 미리보기" in c.value for c in at.caption)
    open_letter(at, 3)
    assert any("문자용 CSV" in d.label for d in at.download_button)
    assert all(d.disabled for d in csvs(at))  # 확인 체크 전에는 내려받기 잠김
    at.button(key="step-2").click().run()
    assert not at.exception and not at.segmented_control  # ②는 후보 목록과 지도가 한 화면
    assert any(b.label == "지도에 건물 표시" for b in at.button)  # 좌표는 버튼을 눌러야 가져온다
    assert fakes == ["10100"]


def test_scope_card_folds_after_query(fakes):
    """동이 정해지면 조회 범위는 접히고, 그 아래 '건축물대장 조회'가 파랑. 조회 뒤에는 버튼이 사라지고 '안내문 만들기'만 파랑."""
    at = open_work()
    assert any("card-sum" in m.value and "읍·면·동" in m.value and "조례 기준" in m.value for m in at.markdown)
    assert not any(m.key == "work-dongs-11110" for m in at.multiselect)
    assert next(b for b in at.button if b.label == "건축물대장 조회").proto.type == "primary"
    assert "arrow_forward" in next(b for b in at.button if b.label == "건축물대장 조회").proto.icon
    at.button(key="card-w3scope-edit").click().run()
    assert at.multiselect(key="work-dongs-11110").label == "읍·면·동(여러 개)"
    assert not any(c.key == "work-all-11110" for c in at.checkbox)
    run_query(at)
    assert not any(b.label == "건축물대장 조회" for b in at.button)
    assert any("card-sum" in m.value and "읍·면·동" in m.value and "조례 기준" in m.value for m in at.markdown)
    assert at.button(key="to-letters").proto.type == "primary"
    assert "arrow_forward" in at.button(key="to-letters").proto.icon  # 다음 단계로 넘어가는 버튼: 오른쪽 화살표
    assert any("다음 단계" in m.value and "안내문" in m.value for m in at.markdown)
    assert any(h.value == "후보 건물" for h in at.subheader)
    at.button(key="card-w3scope-edit").click().run()  # 바꾸기: 다시 열면 조회 버튼이 파랑, 안내문 만들기는 흰 버튼
    assert next(b for b in at.button if b.label == "건축물대장 조회").proto.type == "primary"
    assert at.button(key="to-letters").proto.type == "secondary"
    at.button(key="to-letters").click().run()
    assert at.session_state["screen"] == "letters" and not at.exception


def test_candidates_screen_does_not_draw_the_report_screen(fakes):
    """보고서는 안내문 단계 맨 아래에서만 연다. 후보 건물 화면에는 버튼이 없다."""
    at = run_query(open_work())
    assert not any(b.key == "open-report" for b in at.button)
    assert not any(b.key == "report-back" for b in at.button) and not any(h.value == "보고서 만들기" for h in at.subheader)
    at.button(key="step-3").click().run()
    keys = [b.key for b in at.button]
    assert keys.index("open-report") > keys.index("step-3-cur")  # 단계 막대보다 아래, 안내문 내용 뒤
    at.button(key="open-report").click().run()
    assert at.button(key="report-back") and any(h.value == "보고서 만들기" for h in at.subheader)


def _failing_fetch(monkeypatch):
    def fetch_dong(sgg, bjd, **kw):
        raise building_api.BuildingApiServerError("서버 점검 중")
    monkeypatch.setattr(building_api, "fetch_dong", fetch_dong)


def test_failed_query_notice_goes_away_with_the_data(fakes, monkeypatch):
    """조회에 실패한 동의 안내('조회하지 못한 동')는 결과를 모두 지운 뒤에도 남아 있으면 안 된다."""
    _failing_fetch(monkeypatch)
    at = run_query(open_work())
    assert any("조회하지 못한 동이 있습니다" in e.value for e in at.error)
    sgg = at.session_state["w3-run"]["sgg"]
    at.session_state["failed"][sgg] = {}  # 지도에서 이 동을 다시 받아 성공하면 이렇게 비워진다
    at.run()
    assert not any("조회하지 못한 동이 있습니다" in e.value for e in at.error)
    at = run_query(open_work())
    assert any("조회하지 못한 동이 있습니다" in e.value for e in at.error)
    if not any(b.label == "조회 결과 모두 지우기" for b in at.button):  # 조회 범위는 접혀 있다
        at.button(key="card-w3scope-edit").click().run()
    next(b for b in at.button if b.label == "조회 결과 모두 지우기").click().run()
    assert not any("조회하지 못한 동이 있습니다" in e.value for e in at.error)


def csvs(at):
    return [d for d in at.download_button if "용 CSV" in d.label]


def open_letter(at, n: int):
    """안내문 카드 n(0 보낼 건물, 1 보낼 방법, 2 문구, 3 내려받기)을 연다. 이미 열려 있으면 그대로."""
    for key in (f"card-letters{n}-edit", f"card-letters{n}-open"):
        if any(b.key == key for b in at.button):
            at.button(key=key).click().run()
            return at
    return at


def test_letters_send_method_and_confirm(fakes):
    at = run_query(open_work())
    at.button(key="step-3").click().run()
    open_letter(at, 1)
    next(b for b in at.button if b.label == "모두 이메일").click().run()
    open_letter(at, 3)
    assert [d.label for d in csvs(at)] == ["이메일용 CSV (2건)"]
    next(c for c in at.checkbox if c.label.startswith("대상과 문구")).check().run()
    assert not csvs(at)[0].disabled
    open_letter(at, 0)
    at.pills(key="lf-statuses").set_value(["CANDIDATE", "NEEDS_CHECK"]).run()
    # 앞에서 고른 방법은 유지, 새로 들어온 건물은 문자. 대상이 바뀌면 다시 확인받는다
    open_letter(at, 3)
    assert [d.label for d in csvs(at)] == ["문자용 CSV (1건)", "이메일용 CSV (2건)"]
    assert all(d.disabled for d in csvs(at))
    at.button(key="step-2").click().run()
    at.button(key="step-3").click().run()
    open_letter(at, 0)
    assert at.pills(key="lf-statuses").value == ["CANDIDATE", "NEEDS_CHECK"]
    open_letter(at, 3)
    assert [d.label for d in csvs(at)] == ["문자용 CSV (1건)", "이메일용 CSV (2건)"]
    open_letter(at, 1)
    next(b for b in at.button if b.label == "모두 해제").click().run()
    assert not csvs(at) and not at.exception
    open_letter(at, 0)
    at.pills(key="lf-fields").set_value(["연면적(㎡)"]).run()
    at.number_input(key="lf-hi-연면적(㎡)").set_value(1.0).run()
    assert any("조건에 맞는 건물이 없습니다" in i.value for i in at.info) and not at.exception
    assert fakes == ["10100"]


def test_letters_edit_template(fakes):
    at = run_query(open_work())
    at.button(key="step-3").click().run()
    open_letter(at, 2)
    box = lambda: next(t for t in at.text_area if t.key.startswith("edit-SMS"))
    box().input("직접 쓴 안내 {지번주소} {판정안내}").run()
    assert any(t.value.startswith("직접 쓴 안내 가상시") for t in at.text) and at.download_button and not at.exception
    at.button(key="step-2").click().run()
    at.button(key="step-3").click().run()
    assert box().value == "직접 쓴 안내 {지번주소} {판정안내}"  # 다른 화면에 다녀와도 남는다
    box().input("{없는항목}").run()
    assert at.error and not any("용 CSV" in d.label for d in at.download_button)
    at.selectbox(key="tone-SMS").set_value("sms_short").run()
    assert "{문의처}" in box().value and not at.error and not at.exception


def test_work_sections_have_no_notice_tab(fakes):
    at = open_work()
    assert not at.segmented_control  # '지역 일괄 대조 | 지도' 나누기 없음(한 화면)
    assert at.button(key="step-2-cur").proto.type == "primary" and not at.button(key="step-3").disabled


def test_missing_building_key_shows_error(fakes, monkeypatch):
    def no_key():
        raise building_api.BuildingApiAuthError("NO_KEY", ".env에 BUILDING_API_KEY가 없습니다.")

    monkeypatch.setattr(building_api, "api_key", no_key)
    at = open_work()
    assert any("BUILDING_API_KEY" in e.value for e in at.error)


def test_notice_region_applied_to_region_picker(fakes, wheels):
    """공고 지역(수원시 = 구 4개) 적용: 도·시·구와 읍·면·동 전체가 바뀌고 같은 공고 지역에 표시가 붙는다."""
    at = open_home()
    at.session_state["region"] = {"sgg": "41111", "all": True, "dongs": [], "v": 7}
    at.session_state["notice_region_codes"] = ["41111", "41113", "41115", "41117"]
    at.run()
    assert not at.exception
    assert wheels.val("sido") == "경기도" and wheels.val("city") == "수원시"
    assert wheels.val("gu") == "장안구" and len(at.multiselect(key="home-dongs-41111").value) == 11  # 전체는 목록에 모두 고른 것으로


def test_home_review_editor_shows_period_warning_and_sources(fakes):
    """처음 화면에서 바로 조건 검수·수정: 접수기간 경고, 합친 글 주소, 저장 버튼."""
    from datetime import date

    from core.conditions import NoticeConditions

    n = NoticeConditions(notice_id="daejeon-test", local_gov="대전광역시 중구", sigungu_codes=["30140"],
                         apply_start=date(2026, 9, 1), apply_end=date(2026, 9, 30), min_years=30)
    at = open_home("upload")
    at.session_state["draft"] = {"origin": "upload", "notice": n, "issues": [], "classify": {"repair": False},
                                 "provider": "mock:mock", "usage": "", "region": "공고 지역(대전광역시 중구)을 지역 선택에 적용했습니다",
                                 "sources": [(1, "2026년 안전점검 신청 안내", "https://www.djjunggu.go.kr/1", "공고")]}
    at.session_state["region"] = {"sgg": "30140", "all": True, "dongs": [], "v": 4}
    at.run()
    assert not at.exception
    assert any(h.value == "조건 확인·검수" for h in at.subheader)
    warnings = " ".join(w.value for w in at.warning)
    if date.today() > date(2026, 9, 30):
        assert "지금은 사업 기간이 아닙니다" in warnings
    assert any("[출처 1]" in m.value and "djjunggu" in m.value for m in at.markdown)
    assert any(b.label == "검수 완료로 저장" for b in at.button)


def test_upload_review_then_start(fakes, member):
    """공고 업로드 → 검수 저장(계정) → 후보 건물로. 조회 범위 카드는 없다. 새 초안이 오면 다음 단계가 잠긴다."""
    from core.conditions import NoticeConditions

    n = NoticeConditions(notice_id="uploaded-review", local_gov="서울특별시 종로구", sigungu_codes=["11110"], min_years=30)
    draft = {"origin": "upload", "notice": n, "issues": [], "classify": {"repair": False}, "provider": "mock:mock", "usage": "", "region": ""}
    at = open_home("upload")
    at.session_state["account"] = member
    at.session_state["draft"] = draft
    at.session_state["region"] = {"sgg": "11110", "all": True, "dongs": [], "v": 3}
    at.run()
    assert not any(h.value == "조회 범위" for h in at.subheader)
    assert not any(b.key == "home-to-work" for b in at.button)
    next(b for b in at.button if b.label == "검수 완료로 저장").click().run()
    assert not at.exception
    assert "draft" not in at.session_state
    from core.store import saved

    assert [s.notice.notice_id for s in saved.list_notices(member["account_id"])] == ["uploaded-review"]  # 계정에 저장
    assert at.button(key="home-to-work").label == "후보 건물로"
    at.run()
    assert any("card-sum" in m.value and "검수 완료" in m.value for m in at.markdown)  # 검수 카드는 요약 한 줄로 접힌다
    at.button(key="card-w1file-edit").click().run()  # 접힌 공고 올리기를 다시 열면 다른 공고로 바꿀 수 있다
    assert at.get("file_uploader") and at.button(key="card-w1file-fold")
    at.button(key="home-to-work").click().run()
    assert at.session_state["stage"] == "work"
    at.session_state["stage"] = "home"
    at.session_state["draft"] = dict(draft, notice=n.model_copy(update={"notice_id": "second"}))
    at.session_state["reviewed"] = None
    at.run()
    assert not any(b.key == "home-to-work" for b in at.button)


def test_heading_shows_gu_and_dong(fakes):
    at = open_work(all_dongs=True)
    head = next(m.value for m in at.markdown if m.value.startswith("### "))
    assert "›" in head and "모든 동" in head and 'class="crumb-dong"' in head
    assert "소규모 노후건축물" in head and "후보 건물" in head  # 공고 없이 조례로 찾는 화면임을 제목에 붙인다
    n = at.session_state["_motion"]["crumb"]["n"]
    at.button(key="card-w3scope-edit").click().run()
    at.multiselect(key="work-dongs-11110").set_value(["10100"]).run()
    head = next(m.value for m in at.markdown if m.value.startswith("### "))
    assert "청운동" in head and at.session_state["_motion"]["crumb"]["n"] == n + 1  # 전체를 풀면 고른 동으로


def test_dong_picker_has_no_all_checkbox_and_warns_on_many(fakes):
    """읍·면·동은 다중선택 하나(전체 체크박스 없음). 여러 곳(목록의 모두 선택 포함)이면 대장 조회가 오래 걸린다고 알린다."""
    at = open_work()
    if not any(m.key == "work-dongs-11110" for m in at.multiselect):
        at.button(key="card-w3scope-edit").click().run()
    assert not any(c.key and "-all-" in c.key for c in at.checkbox)
    pick = at.multiselect(key="work-dongs-11110")
    codes = [c for c, _ in regions.list_bjdong("11110")]
    pick.set_value(codes[:5]).run()
    assert not any("다수의 지역" in i.value for i in at.info)
    at.multiselect(key="work-dongs-11110").set_value(codes[:6]).run()
    assert any("다수의 지역" in i.value for i in at.info)
    at.multiselect(key="work-dongs-11110").set_value(codes).run()  # 모두 고르면 '전체'와 같다(조회 전 건물 수 확인 등)
    assert at.session_state["region"]["all"] is True and any("다수의 지역" in i.value for i in at.info)


def test_scope_card_has_no_condition_editor(fakes):
    """조회 범위 카드에는 조건 편집기가 없다(조건은 공고 검수·전체 관리에서 고친다)."""
    from core.conditions import NoticeConditions

    at = new_app()
    at.run()
    at.session_state["draft"] = {"notice": NoticeConditions(notice_id="editor-check", local_gov="서울특별시 종로구",
                                                            sigungu_codes=["11110"], min_years=30)}
    at.session_state["region"] = {"sgg": "11110", "all": False, "dongs": ["10100"], "v": 1}
    at.session_state["stage"] = "work"
    at.run()
    at.button(key="card-w3scope-edit").click().run()  # 동이 있으면 조회 범위는 접혀 있다
    assert not at.exception and at.session_state["notice-11110-False"] == "editor-check"  # 공고(초안)가 골라져 있어도
    assert not any("조건 편집" in e.label for e in at.expander)
    assert not any(b.label == "고친 조건 적용" for b in at.button)


def test_home_step_bar_locks_later_steps():
    at = new_app()
    at.run()
    assert at.button(key="step-1-cur").proto.type == "primary"
    assert at.button(key="step-back-steps").label == "뒤로"
    assert at.button(key="step-2").disabled and at.button(key="step-3").disabled  # 검수 전에는 못 간다


def test_letters_pick_range_and_block_editor(fakes):
    at = run_query(open_work())
    at.button(key="step-3").click().run()
    open_letter(at, 1)
    assert any("선택 **2**건" in m.value for m in at.markdown)
    at.text_input(key="letter-range").set_value("2").run()  # 번호로 고르기
    assert any("선택 **1**건" in m.value for m in at.markdown) and not at.error
    at.text_input(key="letter-range").set_value("3").run()
    assert any("1~2 사이" in e.value for e in at.error)
    at.text_input(key="letter-range").set_value("").run()

    open_letter(at, 2)
    at.toggle(key="blocks-SMS").set_value(True).run()  # 글 상자 대신 블록 편집기
    assert not at.exception and not any(t.key.startswith("edit-SMS") for t in at.text_area)
    rev = at.session_state["letter_templates"]["SMS"]["rev"]
    at.session_state[f"letter-tpl-SMS-{rev}-text"] = "{발신기관}\n{지번주소} 건물 {판정안내}."
    at.run()
    assert any("1건 미리보기" in c.value for c in at.caption) and not at.error
    at.session_state[f"letter-tpl-SMS-{rev}-text"] = "{소유자} 안내"
    at.run()
    assert any("허용되지 않은" in e.value for e in at.error)
    at.toggle(key="blocks-SMS").set_value(False).run()  # 글 상자로 돌아와도 쓴 글이 이어진다
    assert next(t for t in at.text_area if t.key.startswith("edit-SMS")).value == "{{소유자}} 안내"  # 옛 {이름}은 {{이름}}으로 바뀐다


def test_registry_cache_reused_across_sessions_and_refresh(fakes):
    """다른 세션에서 같은 동을 조회하면 저장된 대장을 쓴다(API 0회). '새로 조회'는 새로 받는다."""
    run_query(open_work())
    assert fakes == ["10100"]
    at = run_query(open_work())  # 새 세션(세션의 대장 없음)
    assert fakes == ["10100"]
    at.button(key="card-w3scope-edit").click().run()  # 조회 뒤 접힌 조회 범위 카드를 다시 연다
    assert any("저장된 대장 1개 동" in c.value for c in at.caption)
    at.button(key="region-refresh").click().run()
    assert not at.exception and fakes == ["10100", "10100"]


def test_query_conditions_live_in_region_screen_and_persist(fakes):
    """좌측 사이드바 없이: 조건 칸은 '2 후보 건물'의 조회 범위 카드에만 있고, 고른 값은 다른 화면에 다녀와도 남아 판정에 쓰인다."""
    at = run_query(open_work())
    assert not at.sidebar.children
    at.button(key="card-w3scope-edit").click().run()
    at.checkbox(key="opt-annex").check().run()
    at.button(key="step-3").click().run()
    assert not at.exception and not any(c.key == "opt-annex" for c in at.checkbox)
    assert not any(m.key == "work-dongs-11110" for m in at.multiselect)
    at.button(key="step-1").click().run()  # 처음 화면에 다녀오기
    at.session_state["stage"], at.session_state["screen"] = "work", "region"
    at.run()
    assert at.multiselect(key="work-dongs-11110").value == ["10100"]  # 고른 동이 지워지지 않는다
    assert at.checkbox(key="opt-annex").value is True
    assert metric(at, "총 건물 수") == "4" and fakes == ["10100"]


def _map_table(at):
    """건물 목록('지도에 표시' 열이 있는 data_editor)의 값."""
    for d in at.get("data_editor"):
        val = getattr(d, "value", None)
        if val is not None and "지도에 표시" in getattr(val, "columns", []):
            return val
    return None


def test_map_select_all_and_clear(fakes):
    """건물 목록 '전체 선택/전체 해제'로 지도에서 강조할 건물을 한꺼번에 고르고 푼다(처음에는 아무것도 강조하지 않음)."""
    at = run_query(open_work())
    assert any("건물 목록" in m.value for m in at.markdown) and _map_table(at) is not None
    assert not at.session_state["map_picks"] and not any(_map_table(at)["지도에 표시"].tolist())
    next(b for b in at.button if b.label == "전체 선택").click().run()
    assert not at.exception and len(at.session_state["map_picks"]) == len(_map_table(at)) >= 2
    assert all(_map_table(at)["지도에 표시"].tolist())
    next(b for b in at.button if b.label == "전체 해제").click().run()
    assert not at.exception and at.session_state["map_picks"] == set()
    assert not any(_map_table(at)["지도에 표시"].tolist())


def test_map_requery_does_not_raise_on_row_count_change(fakes):
    """조회를 두 번 해도 표 행 수 불일치로 죽지 않는다."""
    at = run_query(open_work())
    run_query(at)
    assert not at.exception and _map_table(at) is not None
    assert len(_map_table(at)) == len(_map_table(at)["지도에 표시"])
