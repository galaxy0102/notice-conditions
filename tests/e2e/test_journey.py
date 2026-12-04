"""Phase 5 전 구간 흐름(실제 브라우저, 지시서 Phase 5).

회원가입·동의 → 로그인(관할 없음) → 게스트 카운터 → 지역 휠·같은 이름 지자체 검색 → 조례 폴백 → 후보 건물
(좌표 불러오기: 실제 네이버 Geocoding BCODE, 네이버 지도·정적 경계) → 안내문 출력(순수 함수와 같음) → 보고서 만들기(HWPX·HWP → Word)
→ 단계 왕복.

- 서버: E2E_PORT(8765, NCP 등록 주소), 모듈 범위. 페이지 하나를 단계들이 같이 쓴다. 앞 단계가 실패하면 뒤 단계는 건너뛴다.
- 대장은 서버 DB 캐시를 채워 API를 부르지 않는다(청운동의 실제 형식 지번 4건). LLM은 샘플(mock). 게스트 단계만 실제 공고 검색 1회.
"""

import csv
import io
import json
import re
import sqlite3
from datetime import date
from pathlib import Path

import pytest
from dotenv import dotenv_values
from playwright.sync_api import Page, expect

from core import doc_parse, ordinances, targets
from core.evaluator import CANDIDATE
from core.pipeline import run_region
from core.store import cache
from tests.e2e.helpers import WAIT, click, general_search, open_work, pick_dong, pick_region, run_judgement, seed_ledger, server_db, settle, signup_needs_all_terms_then_relogin, start_guest, step
from tests.test_app_smoke import fake_items
from tests.test_doc_parse import hwpx_bytes

pytestmark = pytest.mark.e2e
ROOT = Path(__file__).resolve().parents[2]
HWP_SAMPLE = ROOT / "tests" / "fixtures" / "report_template.hwp"
LOGIN_ID, PASSWORD = "journey01", "pw123456"
_failed: list[str] = []


@pytest.fixture(autouse=True)
def _stop_after_failure(request):
    if _failed:
        pytest.skip(f"앞 단계 실패: {_failed[0]}")
    yield
    rep = getattr(request.node, "rep_call", None)
    if rep is not None and rep.failed:
        _failed.append(request.node.name)


def ledger_items() -> list[dict]:
    """청운동 실제 지번(공개 토지 지번) 4건. 판정 결과는 fake_items와 같다(후보 2, 확인필요 1, 비해당 1)."""
    items = fake_items("10100")
    for it, bun in zip(items, ("1", "3", "56", "89")):
        it.update(platPlc=f"서울특별시 종로구 청운동 {bun}번지", bun=bun)
    return items


def db_rows(data, sql: str, *args) -> list:
    with sqlite3.connect(data / "app.db") as conn:
        return conn.execute(sql, args).fetchall()


def test_j1_signup_consent_login(journey_server, journey_page: Page):
    url, data = journey_server
    page = journey_page
    signup_needs_all_terms_then_relogin(page, url, LOGIN_ID, PASSWORD)
    open_work(page)  # 로그인 뒤 허브 → 실무용(다음 여정이 이어서 쓴다)
    consents = db_rows(data, "SELECT c.terms_key, c.terms_version FROM consents c JOIN accounts a ON a.id = c.account_id "
                             "WHERE a.login_id = ?", LOGIN_ID)
    assert sorted(consents) == [("privacy", "2026-12-01"), ("service", "2026-12-01")]


def test_j2_guest_counter(journey_server, browser):
    url, data = journey_server
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    try:
        page = ctx.new_page()
        start_guest(page, url)
        general_search(page, "세종특별자치시", "세종특별자치시")  # 실제 공고 검색 1회(일반인용 경로 2)
        expect(page.locator(".card-sum", has_text="세종").first).to_be_visible(timeout=WAIT)  # 찾고 나면 「지역」 카드가 요약으로 접힌다
        page.wait_for_timeout(1000)
    finally:
        ctx.close()
    guests = db_rows(data, "SELECT ip_hash FROM guests")
    used = db_rows(data, "SELECT COALESCE(SUM(amount), 0) FROM usage_daily WHERE subject LIKE 'guest:%' AND kind = 'search_api'")[0][0]
    assert guests and all("." not in ip and ":" not in ip for (ip,) in guests)  # IP 원문 없음
    assert used >= 1


def test_j3_wheel_and_same_name_search(journey_page: Page):
    page = journey_page
    page.get_by_label("지역 이름으로 찾기").first.fill("중구")
    page.keyboard.press("Enter")
    hits = page.get_by_role("listbox", name=re.compile("찾은 지역"))
    for name in ("서울특별시 중구", "부산광역시 중구", "대전광역시 중구"):  # 같은 이름의 구가 시·도별로 따로 나온다
        expect(hits.get_by_role("option", name=name, exact=True)).to_have_count(1, timeout=WAIT)
    click(hits.get_by_role("option", name="대전광역시 중구", exact=True))
    sido = page.get_by_role("listbox", name="도·특별시·광역시").first
    expect(sido.locator('[aria-selected="true"]')).to_have_text("대전광역시", timeout=WAIT)
    pick_region(page, "서울특별시", "종로구")
    expect(page.get_by_role("listbox", name="도·특별시·광역시").first.locator('[aria-selected="true"]')).to_have_text("서울특별시")


def test_j4_ordinance_fallback(journey_server, journey_page: Page, monkeypatch):
    url, data = journey_server
    server_db(monkeypatch, data)
    seed_ledger("11110", "10100", ledger_items())
    pick_dong(journey_page, "청운동")
    run_judgement(journey_page)
    expect(journey_page.get_by_text("소규모 노후 건축물").first).to_be_visible()  # 공고 없음 → 조례 기준 이름
    expect(journey_page.get_by_text("1차 후보")).to_have_count(0)


def test_j5_candidates_and_map(journey_page: Page):
    page = journey_page
    if not (dotenv_values(ROOT / ".env").get("NAVER_MAP_KEY_ID") and dotenv_values(ROOT / ".env").get("NAVER_MAP_KEY_SECRET")):
        pytest.skip("네이버 지도·지오코딩 키 없음(.env)")  # 테스트 프로세스는 키를 비워 두므로 .env를 직접 본다(서버는 .env를 읽는다)
    click(page.get_by_role("button", name=re.compile("지도에 건물 표시")))
    expect(page.get_by_text(re.compile(r"좌표 조회 네이버 \d+회"))).to_be_visible(timeout=WAIT)
    found = int(re.search(r"좌표 (\d+)개", page.get_by_text(re.compile("좌표 조회 네이버")).inner_text()).group(1))
    assert found >= 1
    page.wait_for_function("() => document.querySelector('.nm-wrap') && document.querySelector('.nm-wrap')._map", timeout=WAIT)
    page.wait_for_timeout(2000)  # 인증 실패는 지도를 그린 뒤 비동기로 온다
    assert not page.evaluate("() => !!window.__ncaNaverAuthFailed"), "네이버 지도 인증 실패(웹 서비스 URL 등록 확인)"
    n_feats = len(json.loads((ROOT / "data" / "boundaries" / "11110.geojson").read_text(encoding="utf-8"))["features"])
    assert page.evaluate("() => document.querySelector('.nm-wrap')._map.data.getAllFeature().length") == n_feats
    # 조회한 동에 맞추면 줌 16 이상이라 핀이 바로 보일 수 있다. 거품이 있을 때만 한 번 더 확대한다.
    page.wait_for_function(
        "() => { const r = document.querySelector('.nm-wrap'); return r && ((r._bubbles && r._bubbles.length) || (r._markers && r._markers.size)); }",
        timeout=WAIT,
    )
    if page.locator(".nm-bubble").count():
        click(page.locator(".nm-bubble").first)
    page.wait_for_function("() => document.querySelector('.nm-wrap')._markers.size > 0", timeout=WAIT)
    page.locator(".nm-map svg[role=img]").first.click(force=True)
    expect(page.get_by_role("heading", name="선택한 건물")).to_be_visible(timeout=WAIT)
    settle(page)
    box = page.locator(".nm-map").bounding_box()
    page.mouse.click(box["x"] + box["width"] * 0.08, box["y"] + box["height"] * 0.15)  # 핀이 없는 왼쪽 위 → 동 경계
    expect(page.get_by_text("선택한 법정동")).to_be_visible(timeout=WAIT)


def test_j6_letters_output_matches_pure_function(journey_server, journey_page: Page, monkeypatch):
    url, data = journey_server
    page = journey_page
    step(page, "3 안내문")
    click(page.get_by_role("button", name="문구", exact=True))
    box = page.get_by_label(re.compile("문구 직접 수정")).first
    expect(box).to_have_value(re.compile(r"\S"), timeout=WAIT)  # 편집창이 채워진 뒤에 읽는다
    template = box.input_value()
    click(page.get_by_role("button", name="내려받기", exact=True))
    click(page.get_by_text(re.compile("대상과 문구를 확인했습니다")))
    with page.expect_download(timeout=WAIT) as dl:
        page.get_by_role("button", name=re.compile("문자용 CSV")).click(timeout=WAIT)
    got = Path(dl.value.path()).read_bytes()

    server_db(monkeypatch, data)
    res = run_region("11110", ["10100"], None, ordinances.get_ordinance("11110"), date.today(), {},
                     fetch=lambda s, b: cache.fetch_dong_cached(s, b))
    rows = targets.apply(res.df, targets.Filters(statuses=[CANDIDATE]))
    want = targets.send_csv(rows, template, None, date.today(), targets.SMS)
    if got != want:  # 어느 칸이 다른지 보여 준다(드물게 한 번 어긋난 적이 있어 원인 추적용)
        g, w = (list(csv.reader(io.StringIO(x.decode("utf-8-sig")))) for x in (got, want))
        diffs = [(g[0][i], a[i], b[i]) for a, b in zip(g, w) for i in range(min(len(a), len(b))) if a[i] != b[i]]
        pytest.fail(f"화면 파일과 순수 함수 출력이 다릅니다(행 {len(g)} vs {len(w)}): {diffs[:3]} · 틀: {template!r}")


def _report_from(page: Page, tmp_path: Path, name: str, data: bytes) -> doc_parse.Doc:
    f = tmp_path / name
    f.write_bytes(data)
    page.locator("[data-testid=stFileUploaderDropzoneInput]").last.set_input_files(str(f))
    expect(page.get_by_text(f"틀 '{name}'", exact=False)).to_be_visible(timeout=60_000)
    click(page.get_by_role("button", name="AI로 보고서 쓰기"))
    with page.expect_download(timeout=WAIT) as dl:
        page.get_by_role("button", name="보고서 내려받기 (Word)").click(timeout=WAIT)
    return doc_parse.parse("결과.docx", Path(dl.value.path()).read_bytes())


def test_j7_report_hwpx(journey_page: Page, tmp_path):
    page = journey_page
    click(page.get_by_role("button", name="보고서 만들기"))
    click(page.get_by_role("tab", name="보고서 틀로 만들기"))
    got = _report_from(page, tmp_path, "보고틀.hwpx", hwpx_bytes())
    expect(page.get_by_text("표 1개(2×3)", exact=False)).to_be_visible()
    table = next(b for b in got.blocks if b.kind == "table")
    assert [len(r) for r in table.rows] == [3, 3]


def test_j7b_report_hwp(journey_page: Page, tmp_path):
    if not HWP_SAMPLE.exists():
        pytest.skip("HWP 견본 없음(tests/fixtures/report_template.hwp, tests/fixtures/README.md 참고)")
    if not doc_parse.soffice_path():
        pytest.skip("LibreOffice(soffice) 없음")
    template = doc_parse.parse(HWP_SAMPLE.name, HWP_SAMPLE.read_bytes())
    got = _report_from(journey_page, tmp_path, HWP_SAMPLE.name, HWP_SAMPLE.read_bytes())
    want = [(len(b.rows), max(map(len, b.rows), default=0)) for b in template.blocks if b.kind == "table"]
    have = [(len(b.rows), max(map(len, b.rows), default=0)) for b in got.blocks if b.kind == "table"]
    assert have == want and not template.warnings


def test_j8_step_roundtrip_keeps_state(journey_page: Page):
    page = journey_page
    click(page.get_by_role("button", name="작업 화면으로"))
    step(page, "1 조회 범위")
    step(page, "2 후보 건물")
    expect(page.get_by_text("총 건물 수")).to_be_visible(timeout=WAIT)
    expect(page.get_by_role("button", name=re.compile("지도에 건물 표시"))).to_have_count(0)  # 받은 좌표가 남아 있다
    step(page, "3 안내문")
    expect(page.get_by_role("button", name=re.compile("문자용 CSV"))).to_be_visible(timeout=WAIT)
