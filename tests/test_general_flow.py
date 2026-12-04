"""일반인용 경로 2 '내 지역 지원 사업 찾기'(app/general/support.py): 결과 있음·없음, 공고 기준 예비 확인, 저장 후 불러오기."""

import pytest
from streamlit.testing.v1 import AppTest

from core import building_api
from core import notice_hunter as nh
from core.conditions import BusinessType, NoticeConditions
from core.llm.base import Usage
from core.llm.extractor import ClassifyResult, ExtractResult
from core.store import saved
from tests.test_app_smoke import APP, fakes, member  # noqa: F401
from tests.test_general_core import _ledger, _row

GUEST = {"account_id": None, "login_id": None, "guest": True}
CAND = nh.Candidate("종로구 소규모 노후 건축물 안전점검 지원 신청 안내", "https://www.jongno.go.kr/notice/1", "www.jongno.go.kr",
                    "2026-03-01", "web", score=9, year=2026)


def support(acc: dict) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["account"] = acc
    at.session_state["shared.mode"] = "general"
    at.session_state["general.step"] = "support"
    at.session_state["shared.region"] = {"sigungu_cd": "11110"}  # 경로 1에서 넘어온 지역
    at.run()
    assert not at.exception
    return at


@pytest.fixture
def found(monkeypatch, fakes):  # noqa: F811
    """검색하면 종로구청 글 1건, 그 글을 읽으면 경과연수 30년 공고(외부 호출 없음)."""
    monkeypatch.setattr(nh, "search_candidates", lambda *a, **k: ([CAND], 1))
    read = []

    def fake_process(cand, provider, sigungu_cd=None, session=None):
        read.append(cand.url)
        n = NoticeConditions(notice_id="jongno-2026", program_name="2026 종로구 소규모 노후건축물 안전점검", local_gov="서울특별시 종로구",
                             sigungu_codes=["11110"], business_type=BusinessType.APPLY_INSPECTION, min_years=30,
                             contact={"문의처": "건축과 02-000-0000", "신청방법": "방문 접수"}, evidence={"min_years": "준공 후 30년 이상"})
        cls = ClassifyResult(BusinessType.APPLY_INSPECTION, "근거", "high", False, Usage("mock", "mock"))
        return nh.SourceResult(cand, nh.PageContent(cand.url, "본문", []), cls, ExtractResult(n, []), status="used")

    monkeypatch.setattr(nh, "process_source", fake_process)
    monkeypatch.setattr(building_api, "fetch_dong", lambda s, b, extra=None, **k: _ledger([_row("p1", "0012", "0003")]))
    return read


def _search_and_extract(at: AppTest) -> None:
    assert at.selectbox(key="g-sido").value == "서울특별시" and at.selectbox(key="g-sgg").value == "11110"  # 넘어온 지역
    at.button(key="g-search").click().run()
    box = next(c for c in at.checkbox if c.key.startswith("g-cand-11110"))
    if not box.value:
        box.check().run()
    at.button(key="g-extract").click().run()
    assert not at.exception


def test_found_notice_then_address_gives_notice_based_check(found):
    at = support(GUEST)
    _search_and_extract(at)
    assert found == [CAND.url]
    assert any("2026 종로구" in m.value for m in at.markdown) and any("건축과 02-000-0000" in m.value for m in at.markdown)
    assert any(e.label == "조건 직접 고치기" for e in at.expander)
    at.button(key="step-4").click().run()  # 「내 건물」은 공고 조건이 열린 동안 접혀 있다
    at.text_input(key="general.support_check-addr").input("종로구 청운동 12-3").run()
    at.button(key="general.support_check-go").click().run()
    res = at.session_state["general.support_check"]
    assert res.basis == "notice" and res.label == "해당 가능" and res.basis_name.startswith("공고 · 2026 종로구")
    assert any("로그인하면 이 결과를 저장" in c.value for c in at.caption)  # 게스트는 저장 없음

    at.button(key="step-3").click().run()
    at.number_input[0].set_value(50)  # 조건 직접 고치기: 경과연수 50년으로 고치면 다시 확인해야 한다
    next(b for b in at.button if b.label == "고친 조건으로 확인").click().run()
    assert at.session_state["general.notice"]["notice"].min_years == 50 and "general.support_check" not in at.session_state
    at.button(key="step-4").click().run()
    at.button(key="general.support_check-go").click().run()
    assert at.session_state["general.support_check"].label == "해당 없음"


def test_support_cards_fold_as_steps_finish(found):
    """G2 단계 카드: 검색하면 「지역」이 요약 한 줄로 접히고, 조건을 뽑으면 「공고 고르기」도 접힌다. 화살표로 다시 연다."""
    at = support(GUEST)
    assert at.button(key="step-1-cur") and at.button(key="g-search").proto.type == "primary"
    _search_and_extract(at)
    sums = [m.value for m in at.markdown if "card-sum" in m.value]
    assert any("종로구" in v for v in sums) and any("고른 글 1건" in v for v in sums)
    assert not any(s.key == "g-sgg" for s in at.selectbox) and at.button(key="step-3-cur")  # 공고 조건만 열림
    assert at.button(key="card-g2region-edit").label == "펼치기" and at.button(key="card-g2cond-fold").label == "접기"
    at.button(key="step-4").click().run()
    assert at.button(key="step-4-cur") and at.text_input(key="general.support_check-addr")
    assert not any(e.label == "조건 직접 고치기" for e in at.expander)  # 연 카드가 아니면 접힌다
    at.button(key="step-2").click().run()
    assert at.button(key="step-2-cur") and any(c.key.startswith("g-cand-11110") for c in at.checkbox)
    assert at.button(key="card-g2pick-fold").label == "접기"
    at.button(key="card-g2region-edit").click().run()
    assert at.selectbox(key="g-sgg").value == "11110" and at.button(key="step-1-cur")


def test_no_result_offers_retry_region_and_ordinance(fakes):  # noqa: F811
    at = support(GUEST)
    at.button(key="g-search").click().run()
    assert any("지원 사업 공고를 찾지 못했습니다" in w.value for w in at.warning)
    at.button(key="g-none-ordinance").click().run()
    assert at.session_state["general.step"] == "my_building"


def test_member_saves_and_loads_from_saved_works(found, member):  # noqa: F811
    at = support(member)
    _search_and_extract(at)
    at.button(key="step-4").click().run()
    at.text_input(key="general.support_check-addr").input("종로구 청운동 12-3").run()
    at.button(key="general.support_check-go").click().run()
    at.button(key="g-s-save").click().run()
    (w,) = saved.list_works(member["account_id"], mode="general")
    assert w.kind == "general_check" and w.sigungu_cd == "11110" and "해당 가능" in w.title

    at.session_state["shared.mode"] = "saved"  # 셸 S1 '전체 관리'
    at.run()
    at.button(key=f"sv-gload-{w.id}").click().run()
    assert not at.exception and at.session_state["shared.mode"] == "general" and at.session_state["general.step"] == "result"
    assert any("저장한 확인 결과" in h.value for h in at.subheader)
    assert any("st-badge" in m.value and "해당 가능" in m.value for m in at.markdown) and any("건축과 02-000-0000" in m.value for m in at.markdown)


def test_region_and_address_survive_mode_switch(fakes):  # noqa: F811
    """실무용에 다녀와도(일반인용 위젯을 그리지 않은 실행이 있어도) 고른 지역·입력한 주소가 남는다."""
    at = support(GUEST)
    assert at.selectbox(key="g-sgg").value == "11110"
    at.session_state["general.step"] = "my_building"
    at.run()
    at.text_input(key="general.check-addr").input("종로구 청운동 1").run()
    at.session_state["shared.mode"] = None  # 셸 제목 → C2(일반인 위젯을 그리지 않는 실행)
    at.run()
    at.session_state["shared.mode"] = "work"
    at.session_state["home_mode"] = "region"
    at.run()
    at.session_state["shared.mode"] = "general"
    at.run()
    assert at.text_input(key="general.check-addr").value == "종로구 청운동 1"
    at.session_state["general.step"] = "support"
    at.run()
    assert at.selectbox(key="g-sgg").value == "11110"


def test_support_opens_before_a_region_is_chosen(fakes):  # noqa: F811
    """지역을 고르기 전에도 G2-1이 열리고, 뒤 단계를 눌러 펼칠 수 있다."""
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["account"] = GUEST
    at.session_state["shared.mode"] = "general"
    at.session_state["general.step"] = "support"
    at.run()
    assert not at.exception and at.button(key="step-1-cur") and at.selectbox(key="g-sido")
    assert at.button(key="card-g2region-fold").label == "접기" and at.button(key="card-g2pick-open").label == "펼치기"
    assert not any("scrollIntoView" in (getattr(h, "body", "") or "") for h in at.html)  # 처음 열 때는 스크롤하지 않는다
    at.button(key="step-4").click().run()
    assert any("scrollIntoView" in (h.body or "") and "g2addr" in (h.body or "") for h in at.html)
    assert not at.exception and at.button(key="step-4-cur")
    assert any("앞 단계를 마치면" in c.value for c in at.caption)


def test_building_result_opens_region_step(fakes, monkeypatch):  # noqa: F811
    """G1-2 '이 지역 지원 사업 찾기' → 지역을 이어 받아 G2-1(지역 단계). 검색은 '지원 사업 찾기'를 누를 때."""
    calls = []
    monkeypatch.setattr(nh, "hunt", lambda *a, **k: calls.append(a[0]) or nh.HuntResult("search", candidates=[CAND], message="검색 후보 1건."))
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["account"] = GUEST
    at.session_state["shared.mode"] = "general"
    at.session_state["general.step"] = "my_building"
    at.run()
    at.text_input(key="general.check-addr").input("종로구 청운동 1").run()
    at.button(key="general.check-go").click().run()
    at.button(key="g-to-support").click().run()
    assert not at.exception and calls == [] and at.session_state["general.step"] == "support"
    assert at.session_state["g-sgg"] == "11110" and at.button(key="step-1-cur") and at.button(key="g-search")
    assert not any(c.key.startswith("g-cand-11110") for c in at.checkbox)
    assert "general.autosearch" not in at.session_state
    at.button(key="step-3").click().run()  # 아직 아닌 단계도 눌러 펼친다
    assert at.button(key="step-3-cur") and any("앞 단계를 마치면" in c.value for c in at.caption)
    at.button(key="card-g2region-open").click().run()
    assert at.button(key="step-1-cur") and at.button(key="g-search") and calls == []


def test_search_results_are_a_checkable_list(fakes, monkeypatch):  # noqa: F811
    """검색 결과는 표가 아니라 목록: 제목 링크·구분·출처·배지, 관련도 숫자 없음. 공식 사이트 신청 안내는 '추천'으로 미리 체크."""
    cands = [nh.Candidate("소규모 노후건축물 안전점검 [2026]", f"{nh.BOJO}/bojo.do?x=1", "www.bojo.go.kr", "2026-06-10", "bojo",
                          snippet="사용승인 30년 이상 연면적 660m2 이하", score=6, year=2026, body="x"),
             nh.Candidate("종로구 노후 건축물 안전점검 신청 안내", "https://www.jongno.go.kr/n/1", "www.jongno.go.kr", "", "web",
                          score=9, year=2026),
             nh.Candidate("2025 노후 건축물 점검 소식", "https://news.example.com/a", "news.example.com", "2025-03-01", "news",
                          score=4, year=2025),
             nh.Candidate("서울 소규모 노후건축물 안전점검", "https://news.example.com/b", "news.example.com", "2026-03-01", "news",
                          score=5, year=2026, scope="sido")]
    monkeypatch.setattr(nh, "hunt", lambda *a, **k: nh.HuntResult("search", candidates=cands, message="검색 후보 4건."))
    at = support(GUEST)
    at.button(key="g-search").click().run()
    assert not at.exception and not at.dataframe
    text = " ".join(m.value for m in at.markdown)
    assert "소규모 노후건축물 안전점검 \\[2026\\]" in text and ":violet-badge[보조사업]" in text and "관련도" not in text
    assert "추천 · 공식 사이트 신청 안내" in text and text.count("전년도 참고용") == 1 and text.count("시·도 단위") == 1
    captions = " ".join(c.value for c in at.caption)
    assert all(s in captions for s in nh.SOURCES) and "보조금24" not in captions
    assert next(c for c in at.checkbox if "종로구 노후 건축물" in c.label).value is True
    assert any(b.label == "고른 글 1건으로 조건 확인" for b in at.button)
    next(c for c in at.checkbox if "[2026]" in c.label).check().run()
    assert any(b.label == "고른 글 2건으로 조건 확인" for b in at.button)


def test_reviewed_notice_shows_its_conditions(fakes, monkeypatch):  # noqa: F811
    """검수된 공고가 있으면 검색 대신 그 공고를 고르고, 판정 조건이 한 줄로 보인다."""
    n = NoticeConditions(notice_id="gj", program_name="소규모노후건축물안전점검지원 (종로)", sigungu_codes=["11110"],
                         business_type=BusinessType.APPLY_INSPECTION, reviewed=True, min_years=40, max_area=200.0, area_bound="LT",
                         use_filter=["주택"])
    monkeypatch.setattr(nh, "hunt", lambda *a, **k: nh.HuntResult("reviewed", notices=[n], message="검수된 공고 1건이 있습니다."))
    at = support(GUEST)
    at.button(key="g-search").click().run()
    assert not at.exception and at.session_state["general.notice"]["notice"].notice_id == "gj"
    assert any("사용승인 후 40년 이상 · 연면적 200㎡ 미만 · 용도 주택" in m.value for m in at.markdown)


def test_check_reason_codes_are_shown_in_plain_words():
    """대조표 '사유' 칸에 엔진 코드(ORD_YEARS_YEARLY)가 아니라 쉬운 말이 보인다."""
    from app.general import result

    rows = result._checks([{"조건": "경과연수", "결과": "UNKNOWN", "사유": "ORD_YEARS_YEARLY"}])
    assert rows[0]["사유"] == "조례가 점검 대상 경과연수를 매년 따로 정함" and rows[0]["결과"] == "확인 필요"
