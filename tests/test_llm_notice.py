"""외부 LLM 전송 고지(app/llm_notice.py): LLM을 부르는 버튼 바로 옆에 정확한 문구."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app import llm_notice

APP = str(Path(__file__).resolve().parents[1] / "app" / "main.py")


def test_text_is_exact():
    assert llm_notice.TEXT == "외부 LLM으로 데이터가 전송됩니다. 개인정보·민감정보 포함 여부를 확인하세요."


def _one_button(mock: bool = False):
    import streamlit as st

    from app import llm_notice as n

    st.session_state["clicked"] = n.button("실행", key="go", mock=mock)


def test_button_and_notice_side_by_side():
    at = AppTest.from_function(_one_button).run()
    left, right = at.columns[0], at.columns[1]
    assert left.button(key="go").label == "실행" and llm_notice.TEXT in right.caption[0].value
    at.button(key="go").click().run()
    assert at.session_state["clicked"] is True


def test_mock_mode_says_nothing_is_sent():
    at = AppTest.from_function(_one_button, kwargs={"mock": True}).run()
    assert llm_notice.MOCK_TEXT in at.columns[1].caption[0].value and llm_notice.TEXT not in at.columns[1].caption[0].value


@pytest.fixture
def real_llm(monkeypatch):
    """샘플 모드가 아니면(실제 전송) 고지를 보인다. 키는 가짜라 버튼은 누르지 않는다."""
    monkeypatch.setenv("LLM_PROVIDER", "claude")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-used")


def home(mode: str) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["account"] = {"account_id": None, "login_id": "t", "guest": True}
    at.session_state["shared.mode"] = "work"  # 허브를 건너뛰고 실무용
    at.session_state["home_mode"] = mode
    at.run()
    assert not at.exception
    return at


def test_upload_screen_shows_notice(real_llm):
    at = home("upload")
    assert any(llm_notice.FILE_TEXT in c.value for c in at.caption)


def test_region_search_shows_notice(real_llm):
    """웹 공고 검색은 일반인용 경로 2에만 있고, 검색 버튼 옆에 LLM 고지가 있다."""
    from tests.test_general_flow import GUEST, support

    at = support(GUEST)
    assert at.button(key="g-search") and any(llm_notice.TEXT in c.value for c in at.caption)
