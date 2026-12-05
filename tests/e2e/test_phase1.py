"""Phase 1 실제 브라우저 검증: 회원가입·동의·로그인(관할 없음), 게스트 카운터, 휠 선택기와 단계 왕복.

대장·공고 검색은 서버 DB 캐시를 미리 채워 외부 API를 부르지 않는다. 게스트 카운터 테스트만 실제 공고 검색(네이버·보조금 포털)을 부른다.
"""

import json
import sqlite3
from datetime import date

import pytest
from playwright.sync_api import Page, expect

from core import building_api
from core.store import cache
from tests.e2e.helpers import WAIT, general_search, pick_region, server_db, signup_needs_all_terms_then_relogin, start_guest, step
from tests.test_app_smoke import fake_items

pytestmark = pytest.mark.e2e


def test_signup_consent_login(app_server, page: Page):
    url, _ = app_server
    signup_needs_all_terms_then_relogin(page, url, "e2euser", "pw123456")


def test_guest_counter_recorded(app_server, page: Page, monkeypatch):
    url, data = app_server
    start_guest(page, url)
    general_search(page, "세종특별자치시", "세종특별자치시")
    expect(page.locator(".card-sum", has_text="세종").first).to_be_visible(timeout=WAIT)  # 찾고 나면 「지역」 카드가 요약으로 접힌다
    page.wait_for_timeout(1000)
    with sqlite3.connect(data / "app.db") as conn:
        guests = conn.execute("SELECT guest_id, ip_hash FROM guests").fetchall()
        used = conn.execute("SELECT COALESCE(SUM(amount), 0) FROM usage_daily WHERE subject LIKE 'guest:%' AND kind = 'search_api'").fetchone()[0]
    assert guests and all("." not in ip and ":" not in ip for _, ip in guests)  # IP 원문 없음
    assert used >= 1


def test_wheel_picker_and_step_roundtrip(app_server, page: Page, monkeypatch):
    url, data = app_server
    server_db(monkeypatch, data)
    df, missing = building_api.to_dataframe(fake_items("10100"))
    cache.put("bldg_title", "11110:10100", json.dumps({"df": df.to_json(orient="split", force_ascii=False),
                                                       "missing_fields": missing, "warnings": []}, ensure_ascii=False))
    cache.put("hunt", f"11110:{date.today().year}", json.dumps({"cands": [], "bojo": 0}))

    start_guest(page, url)
    pick_region(page, "서울특별시", "종로구")
    dongs = page.get_by_role("combobox", name="읍·면·동(여러 개)")
    dongs.click()
    page.keyboard.type("청운동")
    page.keyboard.press("Enter")
    page.keyboard.press("Escape")
    page.get_by_role("button", name="후보 건물 찾기").click(timeout=WAIT)
    page.get_by_role("button", name="건축물대장 조회", exact=True).click(timeout=WAIT)
    expect(page.get_by_text("총 건물 수")).to_be_visible(timeout=WAIT)  # 저장된 대장 조회가 끝나면 건수가 나온다

    step(page, "3 안내문")
    expect(page.get_by_label("번호로 고르기")).to_be_visible(timeout=WAIT)
    page.get_by_label("번호로 고르기").fill("2")
    page.get_by_label("번호로 고르기").press("Enter")
    expect(page.get_by_text("선택 1건").first).to_be_visible(timeout=WAIT)

    # 단계 버튼은 화면이 다 바뀐 뒤 누른다(다시 그리는 중에 누른 클릭은 사라진 옛 버튼에 간다)
    step(page, "1 조회 범위")
    expect(page.get_by_role("heading", name="소규모 노후 건축물 검색")).to_be_visible(timeout=WAIT)
    step(page, "2 후보 건물")
    expect(page.get_by_text("총 건물 수")).to_be_visible(timeout=WAIT)  # 조회 범위 카드는 접혀 있고 결과가 남아 있다
    step(page, "3 안내문")
    expect(page.get_by_label("번호로 고르기")).to_have_value("2", timeout=WAIT)
    expect(page.get_by_text("선택 1건").first).to_be_visible()
