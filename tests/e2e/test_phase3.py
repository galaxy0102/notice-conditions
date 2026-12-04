"""Phase 3 실제 브라우저 검증: '후보 건물' 한 화면에 수동 좌표 버튼·대조표·지도 안내가 있고 단건 조회는 없다.

대장은 서버 DB 캐시를 미리 채워 API를 부르지 않는다. 네이버 지도는 이 E2E 포트가 NCP에 등록돼 있지 않으면 인증 실패 → Leaflet으로 바뀐다.
"""

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.helpers import WAIT, to_candidates

pytestmark = pytest.mark.e2e


def test_list_and_map_screen_has_its_functions(app_server, page: Page, monkeypatch):
    to_candidates(page, app_server, monkeypatch)
    expect(page.get_by_role("button", name="지도에 건물 표시")).to_be_visible(timeout=WAIT)  # 좌표는 버튼으로만
    expect(page.get_by_text("지도 바로 아래", exact=False)).to_be_visible()
    expect(page.locator("[data-testid=stDataFrame]").filter(has_text="지도").last).to_be_visible()  # 대조표('지도에 표시' 체크)
    expect(page.get_by_text("단건 조회")).to_have_count(0)  # 실무용에는 단건 조회가 없다
