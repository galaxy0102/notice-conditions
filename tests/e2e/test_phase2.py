"""Phase 2 실제 브라우저 검증: 저장 내역 우선 동선, 조례 기준 명칭."""

import json
from datetime import date

import pymupdf
import pytest
from playwright.sync_api import Page, expect

from core import building_api
from core.store import cache
from tests.e2e.helpers import WAIT, login, manage, open_s1, pick_region, route, server_db, settle, signup, start_guest, step
from tests.test_app_smoke import fake_items

pytestmark = pytest.mark.e2e


def test_saved_first_flow(app_server, page: Page, tmp_path):
    url, _ = app_server
    pdf = tmp_path / "공고문.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Notice sample text for upload test")
    doc.save(pdf)

    signup(page, url, "saveflow")
    expect(open_s1(page).get_by_text("저장한 작업이 아직 없습니다")).to_be_visible(timeout=WAIT)
    page.locator(".ehs .s1-bar").click()  # 시트를 접고
    route(page, "사업 공고 직접 업로드")
    page.locator('input[type="file"]').set_input_files(str(pdf))
    page.get_by_role("button", name="공고문에서 조건 추출").click(timeout=WAIT)   # 샘플 AI(외부 전송 없음)
    page.get_by_role("button", name="검수 완료로 저장").click(timeout=WAIT)
    expect(page.get_by_text("내 계정에 저장했습니다").first).to_be_visible(timeout=WAIT)

    page.reload()  # 새로 열어도(세션이 바뀌어도) 저장된 작업에 남는다
    login(page, "saveflow")
    expect(open_s1(page).locator(".row")).to_have_count(1, timeout=WAIT)  # S1에 저장한 공고 한 줄
    manage(page)
    group = page.get_by_text("대전광역시 › 중구 · 1건")
    expect(group).to_be_visible(timeout=WAIT)
    expect(page.get_by_role("button", name="공고 파일", exact=True)).to_be_visible()

    page.get_by_role("button", name="조건 편집").click()
    years = page.get_by_label("경과연수", exact=False).first
    years.fill("40")
    page.get_by_role("button", name="검수 완료로 저장").click()
    expect(page.get_by_text("사용승인 후 40년 이상").first).to_be_visible(timeout=WAIT)

    page.get_by_role("button", name="불러오기").first.click()
    expect(page.get_by_role("button", name="2 후보 건물")).to_be_visible(timeout=WAIT)  # 작업 화면으로 돌아왔다
    manage(page)
    expect(group).to_be_visible(timeout=WAIT)
    page.get_by_role("button", name="삭제").first.click()
    page.get_by_role("button", name="삭제").last.click()
    expect(page.locator("p:visible", has_text="저장한 작업이 아직 없습니다")).to_be_visible(timeout=WAIT)


def test_ordinance_fallback_naming(app_server, page: Page, monkeypatch):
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
    expect(page.get_by_text("소규모 노후 건축물").first).to_be_visible(timeout=WAIT)
    main = page.locator('[data-testid="stMain"]')
    assert "1차 후보" not in main.inner_text()
