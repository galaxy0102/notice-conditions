"""보고서 만들기(app/report_view.py): 단계 밖 별도 보기, 기본 보고서(LLM 없음), 틀로 만들기(mock LLM), 회원 틀 저장."""

from core.store import saved
from tests.test_app_smoke import fakes, member, open_work, run_query  # noqa: F401 - fixture
from tests.test_doc_parse import docx_bytes


def open_report(at):
    """보고서 버튼은 안내문 단계 맨 아래에만 있다."""
    if not any(b.key == "open-report" for b in at.button):
        at.button(key="step-3").click().run()
    at.button(key="open-report").click().run()
    assert not at.exception
    return at


def test_report_view_is_outside_steps(fakes):  # noqa: F811
    at = run_query(open_work())
    at.button(key="step-3").click().run()
    assert not any("5. 상급자 보고서" in m.value for m in at.markdown)  # ③에서 빠졌다
    open_report(at)
    assert any(h.value == "보고서 만들기" for h in at.subheader)
    assert not any(b.key and b.key.endswith("-cur") for b in at.button)  # 단계 표시줄에 지금 단계 강조 없음
    at.button(key="report-back").click().run()
    assert at.session_state["screen"] == "letters" and not at.exception


def test_basic_report_downloads_without_llm(fakes, monkeypatch):  # noqa: F811
    from core.llm import factory

    monkeypatch.setattr(factory, "get_provider", lambda *a, **k: (_ for _ in ()).throw(AssertionError("LLM 호출")))
    at = open_report(run_query(open_work()))
    btn = next(d for d in at.download_button if d.label.startswith("기본 보고서 내려받기"))
    assert not btn.disabled and btn.proto.type == "primary"  # 보고서 카드의 파랑 버튼 하나


def test_template_report_flow_with_mock_llm(fakes, member):  # noqa: F811
    at = open_work()
    at.session_state["account"] = member
    at.session_state["shared.mode"] = "work"  # 허브를 건너뛰고 실무용
    run_query(at)
    open_report(at)
    at.session_state["rp_upload"] = ("틀.docx", docx_bytes())  # 파일 올리기 대신(AppTest는 file_uploader를 못 누른다)
    at.run()
    assert any("표 1개" in c.value for c in at.caption)  # 구조 미리보기
    assert not any(d.label.startswith("보고서 내려받기") for d in at.download_button)  # AI 작성 전
    at.button(key="rp-ai").click().run()
    assert not at.exception
    assert any(t.value.startswith("[샘플]") for t in at.text_area)  # 채운 문단을 고칠 수 있다
    assert any(d.label.startswith("보고서 내려받기") for d in at.download_button)
    at.text_input(key="rp-save-name").input("주간 보고 틀").run()
    at.button(key="rp-save").click().run()
    assert [t.name for t in saved.list_templates(member["account_id"], "report")] == ["주간 보고 틀"]
