"""Phase 4 실제 브라우저 검증: ③ 안내문 CSV 파일, 보고서 Word 파일."""

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.helpers import WAIT, settle, step
from tests.e2e.helpers import to_candidates

pytestmark = pytest.mark.e2e


def test_letters_csv_file_is_made(app_server, page: Page, monkeypatch):
    """③ 안내문: 확인 뒤 문자용 CSV가 만들어진다(조례 기준 소규모 노후 건축물 2건)."""
    import csv
    import io
    import re

    to_candidates(page, app_server, monkeypatch)
    step(page, "3 안내문")
    page.get_by_role("button", name="내려받기", exact=True).click(timeout=WAIT)
    settle(page)
    page.get_by_text(re.compile("대상과 문구를 확인했습니다")).click(timeout=WAIT)
    settle(page)
    with page.expect_download(timeout=WAIT) as dl:
        page.get_by_role("button", name=re.compile("문자용 CSV")).click(timeout=WAIT)
    rows = list(csv.reader(io.StringIO(dl.value.path().read_bytes().decode("utf-8-sig"))))
    assert len(rows) == 1 + 2 and rows[0]


def test_report_from_uploaded_docx(app_server, page: Page, monkeypatch, tmp_path):
    from core import doc_parse
    from tests.test_doc_parse import docx_bytes

    to_candidates(page, app_server, monkeypatch)
    page.get_by_role("button", name="3 안내문").click(timeout=WAIT)
    page.get_by_role("button", name="보고서 만들기").click(timeout=WAIT)
    settle(page)
    page.get_by_role("tab", name="보고서 틀로 만들기").click(timeout=WAIT)
    tpl = tmp_path / "틀.docx"
    tpl.write_bytes(docx_bytes())
    page.locator("[data-testid=stFileUploaderDropzoneInput]").last.set_input_files(str(tpl))
    expect(page.get_by_text("표 1개", exact=False)).to_be_visible(timeout=WAIT)
    page.get_by_role("button", name="AI로 보고서 쓰기").click(timeout=WAIT)  # E2E 서버는 샘플(mock) LLM
    settle(page)
    with page.expect_download(timeout=WAIT) as dl:
        page.get_by_role("button", name="보고서 내려받기 (Word)").click(timeout=WAIT)
    got = doc_parse.parse("결과.docx", dl.value.path().read_bytes())
    table = next(b for b in got.blocks if b.kind == "table")
    assert [len(r) for r in table.rows] == [3, 3, 3]
    assert any(b.kind == "para" and b.text.startswith("[샘플]") for b in got.blocks)
