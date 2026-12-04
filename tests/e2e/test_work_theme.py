"""작업 화면 테마(실제 브라우저): 셸과 같은 파랑·회색 바탕·움직임 문법, 움직임 줄이기면 움직임 없음."""

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.helpers import WAIT, route, settle, start_guest

pytestmark = pytest.mark.e2e


def test_work_screen_uses_shell_tokens(app_server, page: Page):
    url, _ = app_server
    start_guest(page, url)
    route(page, "사업 공고 직접 업로드")
    expect(page.get_by_role("heading", name="사업 공고 직접 업로드")).to_be_visible(timeout=WAIT)
    assert page.evaluate("getComputedStyle(document.querySelector('[data-testid=stApp]')).backgroundColor") == "rgb(244, 245, 247)"
    assert "Apple SD Gothic Neo" in page.evaluate("getComputedStyle(document.body).fontFamily")
    assert page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--ease').trim()") == "cubic-bezier(0.22, 1, 0.36, 1)"


def test_reduced_motion_turns_screen_motion_off(app_server, page: Page):
    url, _ = app_server
    page.emulate_media(reduced_motion="reduce")
    start_guest(page, url)
    route(page, "사업 공고 직접 업로드")
    view = page.locator('[class*="st-key-view-stage-home"]')
    expect(view).to_be_attached(timeout=WAIT)
    assert view.evaluate("v => getComputedStyle(v).animationName") == "none"


WHITE = "rgb(255, 255, 255)"
CSS_OF = "(sel) => { const e = document.querySelector(sel); const c = getComputedStyle(e); return [c.backgroundColor, c.borderTopColor, c.borderTopWidth]; }"


def test_inputs_and_uploader_follow_the_theme(app_server, page: Page):
    """Streamlit 1.67은 data-baseweb을 붙이지 않는다: 선택 상자·고른 항목 칩·글 상자·파일 올리기가 기본(회색·파랑 채움·영어) 그대로가 아니다."""
    url, _ = app_server
    start_guest(page, url)
    route(page, "내 지역 지원 사업 찾기")
    expect(page.locator('[data-testid="stSelectbox"]').first).to_be_visible(timeout=WAIT)
    assert page.evaluate(CSS_OF, '[data-testid="stSelectbox"] > div > div')[0] == WHITE
    for _ in range(4):  # 다시 그리는 중에 누른 클릭은 목록을 열지 못한다: 열릴 때까지 다시 누른다
        settle(page)
        page.get_by_role("combobox", name="시·도").click(timeout=WAIT)
        if page.get_by_role("listbox").count():
            break
        page.wait_for_timeout(400)
    drop = page.locator('div:has(> [data-testid="stSelectboxVirtualDropdown"])').first  # 펼친 목록은 누른 자리에서 커진다(pop-in)
    expect(drop).to_be_attached(timeout=WAIT)
    assert drop.evaluate("d => getComputedStyle(d).animationName") == "pop-in"
    page.keyboard.press("Escape")
    route(page, "사업 공고 직접 업로드")
    expect(page.locator('[data-testid="stFileUploaderDropzone"] button').first).to_be_visible(timeout=WAIT)
    zone = page.locator('[data-testid="stFileUploaderDropzone"]').first
    expect(zone.get_by_role("button", name="파일 고르기", exact=True)).to_be_visible(timeout=WAIT)  # 화면 글자와 낭독 이름이 같다(WCAG 2.5.3)
    expect(zone.get_by_text("파일을 여기에 끌어다 놓으세요")).to_be_visible()
    assert "Upload" not in zone.inner_text() and "Drag and drop" not in zone.inner_text()  # 접근성 트리에도 영어가 남지 않는다
    assert page.locator('[data-testid="stFileUploaderDropzone"] button').first.evaluate("b => getComputedStyle(b).backgroundColor") == WHITE


def test_page_language_is_korean(app_server, page: Page):
    """화면 낭독기가 한국어 규칙으로 읽도록 문서 언어는 ko(WCAG 3.1.1). 셸이 처음 그릴 때 정한다."""
    url, _ = app_server
    start_guest(page, url)
    assert page.evaluate("document.documentElement.lang") == "ko"
