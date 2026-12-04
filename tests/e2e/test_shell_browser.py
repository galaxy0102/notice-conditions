"""진입·허브 셸(실제 브라우저): C1 모달 확장·닫기·흐림, 인증 실패·성공 전환, S1 시트·2단계 삭제, G0/W0 라우팅, 헤더 제목으로 C2 복귀."""

import re
import sqlite3

import pytest
from playwright.sync_api import Page, expect

from core.store import saved
from tests.e2e.helpers import CARDS, WAIT, click, login, modal, open_s1, route, server_db, signup, to_hub

pytestmark = pytest.mark.e2e


def watch_morph(page: Page) -> None:
    """모달이 '버튼에서 출발하는 확장/축소(morphing)'를 거쳤는지 센다."""
    modal(page).evaluate("m => { window.__morph = 0; new MutationObserver(() => { if (m.classList.contains('morphing')) window.__morph++; })"
                         ".observe(m, {attributes: true, attributeFilter: ['class']}); }")


def test_c1_buttons_morph_into_modals_and_close_back(app_server, page: Page):
    url, _ = app_server
    page.goto(url)
    c1, scrim = page.locator(".ehs .c1"), page.locator(".ehs .scrim")
    expect(c1).to_be_visible(timeout=WAIT)
    expect(page.locator('[data-testid="stHeader"]')).to_be_hidden()  # 풀블리드: Streamlit 머리줄·Deploy 숨김
    watch_morph(page)
    for name, heading in (("로그인", "로그인"), ("계정 등록", "계정 등록"), ("게스트로 진행", "게스트로 진행")):
        origin = c1.get_by_role("button", name=name)
        origin.click()
        expect(modal(page)).to_be_visible()
        expect(modal(page).get_by_role("heading", name=heading)).to_be_visible()
        expect(scrim).to_be_visible()
        assert "blur(12px)" in scrim.evaluate("s => getComputedStyle(s).backdropFilter || getComputedStyle(s).webkitBackdropFilter")
        page.wait_for_timeout(400)
        if name == "계정 등록":
            modal(page).locator(".x").click()  # (X)
        else:
            page.mouse.click(10, 10)  # 흐린 배경
        expect(modal(page)).to_be_hidden(timeout=WAIT)
        expect(origin).to_be_focused()  # 닫히면 원래 버튼으로
    assert page.evaluate("window.__morph") >= 6  # 세 번 열고 세 번 닫을 때 모두 버튼 사각형에서/으로 움직였다


def test_login_failure_keeps_modal_then_success_collapses_to_c2(app_server, page: Page):
    url, _ = app_server
    signup(page, url, "shell01")
    click(page.locator(".ehs .who-act"))  # 로그아웃 → C1
    c1 = page.locator(".ehs .c1")
    click(c1.get_by_role("button", name="로그인"))
    m = modal(page)
    m.locator("input[name=id]").fill("shell01")
    m.locator("input[name=pw]").fill("wrong-password")
    m.get_by_role("button", name="로그인").click()
    expect(m.locator(".err")).to_have_text("ID 또는 비밀번호가 맞지 않습니다.", timeout=WAIT)
    expect(m).to_be_visible()
    expect(m.locator("input[name=pw]")).to_have_value("")  # 비밀번호는 제출 직후 비운다
    expect(m.locator("input[name=id]")).to_have_value("shell01")
    m.locator("input[name=pw]").fill("pw123456")
    watch_morph(page)
    m.get_by_role("button", name="로그인").click()
    expect(page.locator(".ehs .c2")).to_be_visible(timeout=WAIT)
    expect(m).to_be_hidden(timeout=WAIT)  # 모달은 제자리에서 줄며 사라진다
    expect(page.locator(".ehs .who-name")).to_have_text("shell01님")
    stored = page.evaluate("() => JSON.stringify([Object.entries(localStorage), Object.entries(sessionStorage), document.cookie])")
    assert "pw123456" not in stored and "wrong-password" not in stored  # 비밀번호를 브라우저 저장소에 남기지 않는다

    click(page.locator(".ehs .who-act"))  # 게스트로 진행도 C2로
    click(c1.get_by_role("button", name="게스트로 진행"))
    m.get_by_role("button", name="게스트로 진행").click()
    expect(page.locator(".ehs .c2")).to_be_visible(timeout=WAIT)
    expect(page.locator(".ehs .who-name")).to_have_text("게스트")


def test_s1_sheet_opens_and_deletes_in_two_steps(app_server, page: Page, monkeypatch):
    url, data = app_server
    server_db(monkeypatch, data)
    signup(page, url, "shell02")
    with sqlite3.connect(data / "app.db") as conn:
        (aid,) = conn.execute("SELECT id FROM accounts WHERE login_id = 'shell02'").fetchone()
    keep = saved.save_general(aid, "11110", "종로구 청운동 1 · 해당 가능", {"x": 1})
    gone = saved.save_template(aid, "letter", "어르신용", "{{지번주소}} 안내")
    page.reload()
    login(page, "shell02")

    sheet = open_s1(page)
    expect(sheet).to_have_class("s1 open")
    expect(page.locator(".ehs .scrim")).to_be_visible()
    assert sheet.locator(".chev").evaluate("c => getComputedStyle(c).transform") != "none"  # ^ → v
    rows = sheet.locator(".row")
    expect(rows).to_have_count(2)
    expect(rows.filter(has_text="종로구 청운동 1")).to_contain_text("서울특별시 종로구")
    tpl = rows.filter(has_text="어르신용")
    expect(tpl).to_contain_text("지역 없음")
    expect(tpl.get_by_role("button", name="문서 틀")).to_be_visible()

    tpl.locator(".del").click()  # X → 행 안에서 한 번 더 묻는다
    expect(tpl.get_by_text("삭제할까요?")).to_be_visible()
    expect(tpl.locator(".r-title")).to_be_visible()  # 무엇을 지우는지 보인 채로 묻는다
    tpl.get_by_role("button", name="취소").click()
    expect(tpl.locator(".main")).to_be_visible()
    tpl.locator(".del").click()
    tpl.get_by_role("button", name="삭제", exact=True).click()
    expect(rows).to_have_count(1, timeout=WAIT)
    expect(sheet.locator(".s1-flash")).to_have_text("삭제했습니다.")
    assert [w.id for w in saved.list_works(aid)] == [keep] and gone != keep

    sheet.locator(".s1-bar").click()  # v → 다시 배너로
    expect(sheet.locator(".s1-body")).to_be_hidden()
    expect(page.locator(".ehs .scrim")).to_be_hidden(timeout=WAIT)

    click(page.locator(".ehs .who-act"))  # 게스트는 잠금
    click(page.locator(".ehs .c1").get_by_role("button", name="게스트로 진행"))
    modal(page).get_by_role("button", name="게스트로 진행").click()
    expect(sheet.locator(".s1-lock")).to_have_text("로그인 후 이용 가능", timeout=WAIT)
    sheet.locator(".s1-bar").click()
    expect(sheet.locator(".s1-hint")).to_be_visible()
    expect(sheet.locator(".s1-body")).to_be_hidden()


@pytest.mark.parametrize("card, heading", [
    ("내 건물 확인하기", "내 건물 확인하기"),
    ("내 지역 지원 사업 찾기", "내 지역 지원 사업 찾기"),
])
def test_g0_modal_routes_to_its_screen(app_server, page: Page, card, heading):
    url, _ = app_server
    page.goto(url)
    click(page.locator(".ehs .c1").get_by_role("button", name="게스트로 진행"))
    modal(page).get_by_role("button", name="게스트로 진행").click()
    to_hub(page)
    watch_morph(page)
    click(page.locator(".ehs .c2").get_by_role("button", name=CARDS[card]))
    expect(modal(page).locator(".route")).to_have_count(2)
    assert page.evaluate("window.__morph") >= 1  # 카드에서 모달로 확장
    modal(page).get_by_role("button", name=card).click()
    expect(page.get_by_role("heading", name=heading)).to_be_visible(timeout=WAIT)
    expect(page.locator('[data-testid="stHeader"]')).to_be_attached()  # 본 작업 화면은 Streamlit 머리줄 그대로


def test_header_title_returns_to_c2_keeping_session(app_server, page: Page):
    url, _ = app_server
    page.goto(url)
    click(page.locator(".ehs .c1").get_by_role("button", name="게스트로 진행"))
    modal(page).get_by_role("button", name="게스트로 진행").click()
    route(page, "사업 공고 직접 업로드")
    expect(page.get_by_role("heading", name="사업 공고 직접 업로드")).to_be_visible(timeout=WAIT)
    click(page.locator(".ehs .brand"))  # 헤더 제목
    expect(page.locator(".ehs .c2")).to_be_visible(timeout=WAIT)
    route(page, "사업 공고 직접 업로드")
    expect(page.get_by_role("heading", name="사업 공고 직접 업로드")).to_be_visible(timeout=WAIT)


def test_signup_password_mismatch_is_caught_before_sending(app_server, page: Page):
    url, _ = app_server
    page.goto(url)
    click(page.locator(".ehs .c1").get_by_role("button", name="계정 등록"))
    m = modal(page)
    m.locator("input[name=id]").fill("shell03")
    m.locator("input[name=pw]").fill("pw123456")
    m.locator("input[name=pw2]").fill("pw654321")
    for cb in m.locator("input[name=agree]").all():
        cb.check()
    m.get_by_role("button", name="계정 등록").click()
    expect(m.locator(".err")).to_contain_text("비밀번호 확인이 다릅니다")
    expect(m.locator("input[name=pw2]")).to_have_value("")
    expect(m.locator("input[name=pw2]")).to_be_focused()  # 다시 입력할 칸으로
    expect(m.locator("input[name=pw]")).to_have_value("pw123456")


def test_double_click_sends_one_event(app_server, page: Page):
    url, _ = app_server
    page.goto(url)
    click(page.locator(".ehs .c1").get_by_role("button", name="게스트로 진행"))
    root = page.locator(".ehs")
    before = root.evaluate("r => r._seq")
    modal(page).get_by_role("button", name="게스트로 진행").dblclick()
    expect(page.locator(".ehs .c2")).to_be_visible(timeout=WAIT)
    page.wait_for_timeout(1500)  # 두 번째 이벤트가 있었다면 한 번 더 그려질 시간
    assert root.evaluate("r => r._seq") == before + 1


def test_phone_width_fits_c1_and_signup_modal(app_server, page: Page):
    url, _ = app_server
    page.set_viewport_size({"width": 375, "height": 667})
    page.goto(url)
    c1 = page.locator(".ehs .c1")
    expect(c1).to_be_visible(timeout=WAIT)
    login_btn, signup_btn = c1.get_by_role("button", name="로그인"), c1.get_by_role("button", name="계정 등록")
    assert signup_btn.bounding_box()["y"] > login_btn.bounding_box()["y"]  # 2열 → 1열
    click(signup_btn)
    page.wait_for_timeout(400)
    box = modal(page).bounding_box()
    assert box["x"] >= 0 and box["y"] >= 0 and box["x"] + box["width"] <= 375 and box["y"] + box["height"] <= 667
    expect(modal(page).get_by_role("button", name="계정 등록")).to_be_in_viewport()  # 제출 버튼은 늘 보인다


def test_c1_blueprint_grid_scroll_and_contrast(app_server, page: Page):
    """① C1 스크롤 시 3D 격자 transform 갱신, ③ 라이트 배경 위 타이틀·버튼 대비(WCAG AA >= 4.5) 검증."""
    url, _ = app_server
    page.goto(url)
    root = page.locator(".ehs")
    c1 = page.locator(".ehs .c1")
    expect(c1).to_be_visible(timeout=WAIT)

    grid = page.locator(".ehs .bp-grid")
    expect(page.locator(".ehs .bp-bg")).to_be_visible()
    before_tf = grid.evaluate("g => g.style.transform")

    scroll_h = root.evaluate("r => r.scrollHeight")
    vp_h = page.viewport_size["height"]
    assert scroll_h >= vp_h * 1.75  # 180vh 이상 스크롤 영역 확보

    root.evaluate("r => { r.scrollTop = 420; r.dispatchEvent(new Event('scroll')); }")
    page.wait_for_timeout(350)
    after_tf = grid.evaluate("g => g.style.transform")
    assert after_tf != before_tf and "translate3d(0px," in after_tf or "translate3d(0," in after_tf

    ratios = root.evaluate("""r => {
      const parseRgb = (s) => {
        const m = s.match(/rgba?\\((\\d+),\\s*(\\d+),\\s*(\\d+)(?:,\\s*([\\d.]+))?\\)/);
        return m ? [Number(m[1]), Number(m[2]), Number(m[3]), m[4] === undefined ? 1 : Number(m[4])] : [255,255,255,1];
      };
      const lum = ([r, g, b]) => {
        const f = (c) => { c /= 255; return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); };
        return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
      };
      const cr = (fg, bg) => {
        const l1 = lum(fg), l2 = lum(bg);
        return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
      };
      const blend = (fg, bg) => [
        fg[0] * fg[3] + bg[0] * (1 - fg[3]),
        fg[1] * fg[3] + bg[1] * (1 - fg[3]),
        fg[2] * fg[3] + bg[2] * (1 - fg[3]),
        1,
      ];
      const canvas = parseRgb(getComputedStyle(r).backgroundColor);
      const heroBg = blend(parseRgb(getComputedStyle(r.querySelector('.hero')).backgroundColor), canvas);
      const title = parseRgb(getComputedStyle(r.querySelector('#ehs-c1-title')).color);
      const out = { title: cr(title, heroBg) };
      for (const [key, sel] of [['login', '[data-open="login"]'], ['signup', '[data-open="signup"]'], ['guest', '[data-open="guest"]']]) {
        const el = r.querySelector(sel);
        const fg = parseRgb(getComputedStyle(el).color);
        const bg = blend(parseRgb(getComputedStyle(el).backgroundColor), heroBg);
        out[key] = cr(fg, bg);
      }
      return out;
    }""")
    for name, ratio in ratios.items():
        assert ratio >= 4.5, f"{name} contrast ratio {ratio:.2f} < 4.5"


def test_c1_to_c2_blueprint_grid_expand_dissolve_and_reset(app_server, page: Page):
    """② C1 → C2 → header 전 단계에서 격자 배경 유지 및 C1 복귀 시 초기 상태 리셋."""
    url, _ = app_server
    page.goto(url)
    root = page.locator(".ehs")
    expect(page.locator(".ehs .c1")).to_be_visible(timeout=WAIT)

    root.evaluate("""r => {
      window.__bpStages = [];
      new MutationObserver(() => {
        if (r.classList.contains('bp-leaving')) window.__bpStages.push('leaving');
        if (r.classList.contains('bp-leaving-active')) window.__bpStages.push('active');
      }).observe(r, { attributes: true, attributeFilter: ['class'] });
    }""")

    click(page.locator(".ehs .c1").get_by_role("button", name="게스트로 진행"))
    modal(page).get_by_role("button", name="게스트로 진행").click()

    expect(page.locator(".ehs .c2")).to_be_visible(timeout=WAIT)
    expect(page.locator(".ehs .s1")).to_be_visible(timeout=WAIT)
    expect(page.locator(".ehs .bp-bg")).to_be_visible()
    expect(page.locator("#ehs-global-bp")).to_be_hidden()
    expect(root).to_have_class(re.compile(r"bp-leaving-active"), timeout=WAIT)
    stages = page.evaluate("window.__bpStages")
    assert "leaving" in stages and "active" in stages

    c2_before = page.locator(".ehs .bp-grid").evaluate("g => g.style.transform")
    root.evaluate("r => r.dispatchEvent(new WheelEvent('wheel', { deltaY: 260, bubbles: true }))")
    page.wait_for_timeout(300)
    c2_after = page.locator(".ehs .bp-grid").evaluate("g => g.style.transform")
    assert c2_after != c2_before

    route(page, "사업 공고 직접 업로드")
    expect(page.get_by_role("heading", name="사업 공고 직접 업로드")).to_be_visible(timeout=WAIT)
    expect(page.locator(".ehs .bp-bg")).to_be_hidden()
    expect(page.locator("#ehs-global-bp")).to_be_visible()
    z_bp, z_app = page.evaluate("""() => [
      Number(getComputedStyle(document.getElementById('ehs-global-bp')).zIndex),
      Number(getComputedStyle(document.querySelector('[data-testid="stAppViewContainer"]')).zIndex),
    ]""")
    assert z_app > z_bp  # Streamlit 카드·콘텐츠는 항상 격자 배경 위에 위치

    hdr_grid = page.locator("#ehs-global-bp .ehs-bp-grid")
    hdr_before = hdr_grid.evaluate("g => g.style.transform")
    page.evaluate("""() => {
      const m = document.querySelector('[data-testid="stMain"]');
      if (m && m.scrollHeight > m.clientHeight + 2) {
        m.scrollTop = 260;
        m.dispatchEvent(new Event('scroll'));
      } else {
        window.dispatchEvent(new WheelEvent('wheel', { deltaY: 260, bubbles: true }));
      }
    }""")
    page.wait_for_timeout(300)
    hdr_after = hdr_grid.evaluate("g => g.style.transform")
    assert hdr_after != hdr_before

    click(page.locator(".ehs .brand"))
    expect(page.locator(".ehs .c2")).to_be_visible(timeout=WAIT)
    click(page.locator(".ehs .who-act"))  # 게스트 '로그인' → C1 복귀
    expect(page.locator(".ehs .c1")).to_be_visible(timeout=WAIT)
    expect(page.locator(".ehs .bp-bg")).to_be_visible()
    expect(page.locator("#ehs-global-bp")).to_be_hidden()
    assert root.evaluate("r => r.scrollTop") == 0
