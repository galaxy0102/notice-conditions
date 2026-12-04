"""개편 구조 핵심 흐름(실제 브라우저, 기능만): 가입 → C2 → 일반인 경로 1 → 저장 → 경로 2(지역 이어 받기) → 실무용 왕복 → S1에서 불러오기.

모양·위치는 보지 않는다(UI 전면 개편 예정). 대장·공고 검색은 서버 DB 캐시를 채워 외부 API를 부르지 않는다. LLM은 샘플(mock).
"""

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.helpers import WAIT, click, open_s1, route, seed_ledger, server_db, signup, to_hub
from tests.test_app_smoke import fake_items

pytestmark = pytest.mark.e2e


def test_general_paths_save_switch_and_load(app_server, page: Page, monkeypatch):
    url, data = app_server
    server_db(monkeypatch, data)
    seed_ledger("11110", "10100", fake_items("10100"))  # 청운동 1~4번지, 지원 사업 검색 결과는 비어 있음

    signup(page, url, "general01")
    route(page, "내 건물 확인하기")
    page.get_by_label("주소").fill("서울 종로구 청운동 1")
    click(page.get_by_role("button", name="확인하기", exact=True))
    expect(page.locator(".st-badge", has_text="해당 가능")).to_be_visible(timeout=WAIT)  # 1980년 사용승인 → 조례 기준 해당
    click(page.get_by_role("button", name="결과 저장", exact=True))
    expect(page.get_by_text("저장했습니다")).to_be_visible(timeout=WAIT)

    click(page.get_by_role("button", name="이 지역 지원 사업 찾기", exact=True))
    expect(page.get_by_role("heading", name="내 지역 지원 사업 찾기")).to_be_visible(timeout=WAIT)
    expect(page.get_by_role("button", name="지원 사업 찾기", exact=True)).to_be_visible(timeout=WAIT)  # G2-1 지역 단계. 검색은 여기서 누른다
    click(page.get_by_role("button", name="지원 사업 찾기", exact=True))
    expect(page.locator(".card-sum", has_text="종로구").first).to_be_visible(timeout=WAIT)  # 검색한 「지역」 카드는 요약 한 줄로 접힌다
    expect(page.get_by_text("지원 사업 공고를 찾지 못했습니다", exact=False)).to_be_visible(timeout=WAIT)

    route(page, "사업 공고 직접 업로드")  # 용도를 바꿨다 돌아와도 일반인용 화면·결과가 남아 있다
    expect(page.get_by_role("button", name="1 공고·조회 범위")).to_be_visible(timeout=WAIT)
    route(page, "내 지역 지원 사업 찾기")
    expect(page.get_by_text("지원 사업 공고를 찾지 못했습니다", exact=False)).to_be_visible(timeout=WAIT)

    click(page.get_by_role("button", name="조례 기준으로 확인"))
    expect(page.locator(".card-sum", has_text="청운동 1").first).to_be_visible(timeout=WAIT)  # 확인한 주소는 「주소」 카드 요약으로 남는다  # 앞에서 넣은 주소가 그대로 있다

    sheet = open_s1(page)  # 저장된 이전 작업: 행을 누르면 그 결과(G2-5)로
    expect(sheet.locator(".row")).to_have_count(1, timeout=WAIT)
    sheet.locator(".row .main").click()
    expect(page.get_by_role("heading", name="저장한 확인 결과")).to_be_visible(timeout=WAIT)
    expect(page.locator(".st-badge", has_text="해당 가능")).to_be_visible()


def test_guest_has_no_saved_works(app_server, page: Page):
    url, _ = app_server
    page.goto(url)
    page.locator(".ehs .c1").get_by_role("button", name="게스트로 진행").click(timeout=WAIT)
    page.locator(".ehs .modal").get_by_role("button", name="게스트로 진행").click()
    to_hub(page)
    sheet = page.locator(".ehs .s1")
    expect(sheet.locator(".s1-lock")).to_have_text("로그인 후 이용 가능")
    sheet.locator(".s1-bar").click()
    expect(sheet.locator(".s1-hint")).to_be_visible()  # 시트 대신 로그인 안내
    expect(sheet.locator(".s1-body")).to_be_hidden()
