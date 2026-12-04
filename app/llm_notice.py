"""외부 LLM 전송 고지. LLM을 부르는 실행 버튼 바로 옆에 둔다(샘플 모드에서는 전송하지 않는다고 알린다)."""

from __future__ import annotations

import streamlit as st

TEXT = "외부 LLM으로 데이터가 전송됩니다. 개인정보·민감정보 포함 여부를 확인하세요."
FILE_TEXT = "외부 LLM으로 데이터가 전송됩니다. 첨부 파일에 개인정보, 비밀번호 등 민감한 정보를 포함하지 마세요."
MOCK_TEXT = "샘플 모드: 외부 LLM으로 전송하지 않습니다."


def note(container=st, mock: bool = False, text: str | None = None) -> None:
    body = text or TEXT
    container.caption(f":material/lock: {MOCK_TEXT}" if mock else f":material/warning: {body}")


def button(label: str, *, key: str, mock: bool = False, ratio: tuple[int, int] = (1, 2), container=st,
           text: str | None = None, **kwargs) -> bool:
    """버튼 + 오른쪽에 고지. 눌렸으면 True. text: 이 버튼만 다른 고지(파일 업로드 등)."""
    left, right = container.columns(list(ratio), vertical_alignment="center")
    clicked = left.button(label, key=key, use_container_width=True, **kwargs)
    note(right, mock, text)
    return clicked
