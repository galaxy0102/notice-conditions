"""작업 화면 부품(app/ui.py): 단계 카드 세 상태, 판정 상태 배지, 단계 막대의 다른 단계 목록."""

from streamlit.testing.v1 import AppTest


def _cards():
    import streamlit as st

    from app import ui

    ui.card("addr", "주소", state="done", summary="서울 종로구 청운동 12-3",
            on_edit=lambda: st.session_state.update(edited=True))
    with ui.card("result", "예비 확인 결과"):
        st.button("결과 저장", key="save")
    ui.card("next", "내 건물", state="off")


def test_card_states_open_folded_and_locked():
    at = AppTest.from_function(_cards).run()
    assert not at.exception
    md = " ".join(m.value for m in at.markdown)
    assert "서울 종로구 청운동 12-3" in md  # 끝난 카드는 요약 한 줄 + [바꾸기]
    assert [h.value for h in at.subheader] == ["예비 확인 결과", "내 건물"]  # 열린 카드·잠긴 카드는 제목
    assert at.button(key="save") and at.button(key="card-addr-edit").label == "바꾸기"
    assert not any(b.key == "card-next-edit" for b in at.button)
    at.button(key="card-addr-edit").click().run()
    assert at.session_state["edited"] is True


def test_status_badge_uses_status_colour_class_and_escapes():
    from app import ui

    html = ui.status_badge("ORDINANCE_ONLY", "조례 <기준>만", big=True)
    assert 'class="st-badge ord big"' in html and "조례 &lt;기준&gt;만" in html
    assert 'class="st-badge ok"' in ui.status_badge("CANDIDATE", "해당 가능")


def _steps():
    from app import motion

    motion.step_bar("result", steps=("주소", "결과"), of={"addr": 1, "result": 2}, scope="g1")


def test_step_bar_takes_its_own_steps():
    at = AppTest.from_function(_steps).run()
    assert [b.label for b in at.button] == ["1 주소", "2 결과"]
    assert at.button(key="step-2-cur").proto.type == "primary" and at.button(key="step-1").disabled


def test_card_state_classes_match_the_css():
    """카드 key의 상태 조각 뒤에 '-'가 와야 ui.css의 [class*="st-key-card-done-"] 같은 선택자가 맞는다(리뷰 지적: 접힘·흐림·올라옴이 안 보였다)."""
    from pathlib import Path

    from app import ui

    css = (Path(ui.__file__).parent / "ui.css").read_text(encoding="utf-8")
    for state in ("on", "done", "off"):
        sel = f'[class*="st-key-card-{state}-"]'
        assert sel in css and f"st-key-{ui.card_key('addr', state)}".startswith(sel[9:-2])
    assert ui.card_key("addr", "done") != ui.card_key("addr", "on")  # 상태가 바뀌면 새로 그려진다(열릴 때 한 번 올라옴)
    assert '[data-testid="stVerticalBlock"][class*="st-key-card-"]' in css  # 카드 모양은 컨테이너에만([바꾸기] 버튼 key가 card-…-edit)
    assert "filter: blur(2px)" in css and "chev-up" in css and "chev-down" in css  # 지원 사업 찾기: 다른 단계는 흐리고 화살표는 위아래로 돈다
    assert ".st-key-ordinance-open [class*=\"st-key-card-done-w1file\"]" in css  # 조례 검색이 열리면 위 공고 올리기만 흐리다
