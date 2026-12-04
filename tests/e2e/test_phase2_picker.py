"""Phase 2 지역 선택: 더미 항목 없음, 읍·면·동은 다중선택 하나(전체 체크박스 없음)."""

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.helpers import WAIT, start_guest

pytestmark = pytest.mark.e2e
DUMMY = ("고르세요", "골라 주세요")


def open_region(page: Page) -> None:
    expect(page.get_by_role("listbox", name="도·특별시·광역시")).to_be_visible(timeout=WAIT)


def option_texts(page: Page) -> list[str]:
    return [o.inner_text().strip() for o in page.get_by_role("option").all()]


def test_no_dummy_option_in_any_listbox(app_server, page: Page):
    url, _ = app_server
    start_guest(page, url)
    open_region(page)
    page.get_by_label("지역 이름으로 찾기").fill("중구")
    page.get_by_label("지역 이름으로 찾기").press("Enter")
    expect(page.get_by_role("listbox", name="찾은 지역", exact=False)).to_be_visible(timeout=WAIT)
    assert option_texts(page) and not any(t in DUMMY for t in option_texts(page))


def test_dongs_are_one_multiselect(app_server, page: Page):
    url, _ = app_server
    start_guest(page, url)
    open_region(page)
    page.get_by_role("listbox", name="도·특별시·광역시").get_by_role("option", name="서울특별시", exact=True).click()
    page.get_by_role("option", name="종로구", exact=True).first.click(timeout=WAIT)
    dongs = page.get_by_role("combobox", name="읍·면·동(여러 개)")
    expect(dongs).to_be_visible(timeout=WAIT)
    expect(page.get_by_text("읍·면·동 전체", exact=False)).to_have_count(0)  # 모두 고르기는 목록의 Select all로
