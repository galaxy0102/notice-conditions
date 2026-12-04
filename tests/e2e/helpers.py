"""E2E 공용 도우미: 다시 그리기 기다리기, 단계 이동, 셸(가입·로그인·게스트·허브·시작 카드·S1), 지역 고르기, 서버 DB·대장 캐시 채우기."""

from __future__ import annotations

import json
from datetime import date

from playwright.sync_api import Locator, Page, expect

from core import building_api
from core.store import cache, db

WAIT = 30_000


def server_db(monkeypatch, data) -> None:
    """테스트 프로세스가 E2E 서버와 같은 DB 파일을 쓰게(캐시를 미리 채우거나 결과를 읽을 때)."""
    monkeypatch.setenv("APP_DB_PATH", str(data / "app.db"))
    db.migrate()


def settle(page: Page) -> None:
    """앱이 다시 그리기를 마칠 때까지(옛 요소에 붙는 data-stale 표시가 사라질 때까지) 기다린다."""
    page.wait_for_timeout(150)
    page.wait_for_function("() => !document.querySelector('[data-stale=true]')", timeout=WAIT)


def click(target: Locator) -> None:
    """다시 그리기를 마친 뒤 누른다(다시 그리는 중의 클릭은 사라진 옛 요소에 간다)."""
    settle(target.page)
    target.click(timeout=WAIT)
    settle(target.page)


def step(page: Page, name: str) -> None:
    """단계 표시줄 버튼. 전환 중에는 옛 단계 표시줄이 잠깐 남으므로 다 그린 뒤 누른다."""
    click(page.get_by_role("button", name=name, exact=True).last)


CARDS = {  # 시작 화면 → 그 화면을 여는 C2 카드. 실무용은 모달 없이 공고 업로드로 간다.
    "내 건물 확인하기": "일반인", "내 지역 지원 사업 찾기": "일반인",
    "사업 공고 직접 업로드": "실무용",
}


def modal(page: Page) -> Locator:
    return page.locator(".ehs .modal")


def to_hub(page: Page) -> None:
    """본 작업 화면 위 셸 헤더의 제목 → C2 허브(세션은 그대로). 이미 C2면 그대로."""
    if page.locator('.ehs[data-stage="header"]').count():
        click(page.locator(".ehs .brand"))
    expect(page.locator(".ehs .c2")).to_be_visible(timeout=WAIT)


def route(page: Page, card: str) -> None:
    """C2에서 실무용(공고 업로드) 또는 일반인 카드 → G0 모달 → 시작 카드."""
    to_hub(page)
    click(page.locator(".ehs .c2").get_by_role("button", name=CARDS[card]))
    if card != "사업 공고 직접 업로드":  # 일반인만 시작 창을 연다
        modal(page).get_by_role("button", name=card).click(timeout=WAIT)
    expect(page.locator('.ehs[data-stage="header"]')).to_be_attached(timeout=WAIT)
    settle(page)


def open_work(page: Page) -> None:
    """허브에서 실무용 → 공고 업로드."""
    route(page, "사업 공고 직접 업로드")
    expect(page.get_by_role("heading", name="사업 공고 직접 업로드")).to_be_visible(timeout=WAIT)


def open_s1(page: Page) -> Locator:
    """C2 아래 '저장된 이전 작업' 배너를 펼친 시트."""
    to_hub(page)
    sheet = page.locator(".ehs .s1")
    if "open" not in (sheet.get_attribute("class") or ""):
        sheet.locator(".s1-bar").click(timeout=WAIT)
    expect(sheet.locator(".s1-body")).to_be_visible(timeout=WAIT)
    return sheet


def manage(page: Page) -> None:
    """S1 맨 아래 '전체 관리'(저장한 공고·목록·틀: 조건 편집·파일 내려받기)."""
    open_s1(page).locator(".s1-manage").click(timeout=WAIT)
    expect(page.get_by_role("heading", name="전체 관리")).to_be_visible(timeout=WAIT)


def signup(page: Page, url: str, login_id: str, pw: str = "pw123456") -> None:
    """C1 '계정 등록' 모달로 가입(약관 모두 동의) → C2."""
    page.goto(url)
    click(page.locator(".ehs .c1").get_by_role("button", name="계정 등록"))
    m = modal(page)
    m.locator("input[name=id]").fill(login_id)
    m.locator("input[name=pw]").fill(pw)
    m.locator("input[name=pw2]").fill(pw)
    for cb in m.locator("input[name=agree]").all():
        cb.check()
    m.get_by_role("button", name="계정 등록").click()
    expect(page.locator(".ehs .c2")).to_be_visible(timeout=WAIT)


def login(page: Page, login_id: str, pw: str = "pw123456") -> None:
    """C1 '로그인' 모달 → C2."""
    click(page.locator(".ehs .c1").get_by_role("button", name="로그인"))
    m = modal(page)
    m.locator("input[name=id]").fill(login_id)
    m.locator("input[name=pw]").fill(pw)
    m.get_by_role("button", name="로그인").click()
    expect(page.locator(".ehs .c2")).to_be_visible(timeout=WAIT)


def signup_needs_all_terms_then_relogin(page: Page, url: str, login_id: str, pw: str) -> None:
    """가입 모달: 관할 지자체 선택 없음, 약관 하나만 체크하면 막힘 → 모두 체크하면 C2(헤더 'OO님') → 로그아웃 → 로그인."""
    page.goto(url)
    click(page.locator(".ehs .c1").get_by_role("button", name="계정 등록"))
    m = modal(page)
    expect(page.get_by_text("관할")).to_have_count(0)
    m.locator("input[name=id]").fill(login_id)
    m.locator("input[name=pw]").fill(pw)
    m.locator("input[name=pw2]").fill(pw)
    m.locator("input[name=agree]").first.check()
    m.get_by_role("button", name="계정 등록").click()
    expect(m.get_by_text("필수 약관에 동의해야 합니다")).to_be_visible(timeout=WAIT)
    for cb in m.locator("input[name=agree]").all():
        cb.check()
    m.locator("input[name=pw]").fill(pw)
    m.locator("input[name=pw2]").fill(pw)
    m.get_by_role("button", name="계정 등록").click()
    expect(page.locator(".ehs .who-name")).to_have_text(f"{login_id}님", timeout=WAIT)
    click(page.locator(".ehs .who-act"))  # 로그아웃
    expect(page.locator(".ehs .c1")).to_be_visible(timeout=WAIT)
    login(page, login_id, pw)
    expect(page.locator(".ehs .who-name")).to_have_text(f"{login_id}님")


def start_guest(page: Page, url: str) -> None:
    page.goto(url)
    click(page.locator(".ehs .c1").get_by_role("button", name="게스트로 진행"))
    modal(page).get_by_role("button", name="게스트로 진행").click(timeout=WAIT)
    expect(page.locator(".ehs .c2")).to_be_visible(timeout=WAIT)


def pick_region(page: Page, sido: str, gu: str) -> None:
    expect(page.get_by_role("listbox", name="도·특별시·광역시").first).to_be_visible(timeout=WAIT)  # W2-1 화면은 지역 칸이 늘 펼쳐져 있다
    click(page.get_by_role("listbox", name="도·특별시·광역시").first.get_by_role("option", name=sido, exact=True))
    click(page.get_by_role("option", name=gu, exact=True).first)


def general_search(page: Page, sido: str, sgg: str) -> None:
    """위쪽 전환 → 일반인용 '내 지역 지원 사업 찾기' → 시·도/시·군·구 → 지원 사업 찾기(웹 공고 검색은 여기에만 있다)."""
    route(page, "내 지역 지원 사업 찾기")
    for label, name in (("시·도", sido), ("시·군·구", sgg)):
        page.get_by_role("combobox", name=label).click(timeout=WAIT)
        page.keyboard.type(name)
        page.keyboard.press("Enter")
        settle(page)
    click(page.get_by_role("button", name="지원 사업 찾기", exact=True))


def seed_ledger(sgg: str, bjdong: str, items: list[dict]) -> None:
    """저장된 대장으로 넣어 '조회·판정'이 API를 부르지 않게. 올해 공고 검색 결과도 빈 것으로 넣는다."""
    df, missing = building_api.to_dataframe(items)
    cache.put("bldg_title", f"{sgg}:{bjdong}", json.dumps({"df": df.to_json(orient="split", force_ascii=False),
                                                         "missing_fields": missing, "warnings": []}, ensure_ascii=False))
    cache.put("hunt", f"{sgg}:{date.today().year}", json.dumps({"cands": [], "bojo": 0}))


def pick_dong(page: Page, name: str) -> None:
    """읍·면·동 칸에 이름을 쳐서 펼친 목록의 그 동을 누른다.

    휠을 막 고른 뒤에는 휠이 포커스를 잠깐 되가져가 펼친 목록이 닫힐 수 있다 → 목록이 열릴 때까지 다시 누른다.
    """
    box = page.get_by_role("combobox", name="읍·면·동(여러 개)")
    menu = page.locator('[data-testid="stMultiSelectDropdown"]')
    for _ in range(5):
        settle(page)
        box.click(timeout=WAIT)
        page.wait_for_timeout(300)
        if menu.count():
            break
    page.keyboard.type(name)
    menu.get_by_role("option", name=name, exact=True).first.click(timeout=WAIT)
    page.keyboard.press("Escape")
    settle(page)
    expect(page.locator("[data-testid=stMultiSelect]").first).to_contain_text(name, timeout=WAIT)


def run_judgement(page: Page) -> None:
    """처음 화면(조례 기준)에서 후보 건물 찾기 → 건축물대장 조회(저장된 대장이라 API 0회)."""
    page.get_by_role("button", name="후보 건물 찾기").click(timeout=WAIT)
    page.get_by_role("button", name="건축물대장 조회", exact=True).click(timeout=WAIT)
    expect(page.get_by_text("건축물대장 조회 0회")).to_be_visible(timeout=WAIT)
    settle(page)


def to_candidates(page: Page, app_server, monkeypatch) -> None:
    """종로구 청운동(가짜 대장 4건)을 건축물대장을 조회한 '2 후보 건물'까지."""
    from tests.test_app_smoke import fake_items

    url, data = app_server
    server_db(monkeypatch, data)
    seed_ledger("11110", "10100", fake_items("10100"))
    page.set_viewport_size({"width": 1280, "height": 900})
    start_guest(page, url)
    pick_region(page, "서울특별시", "종로구")
    pick_dong(page, "청운동")
    run_judgement(page)
