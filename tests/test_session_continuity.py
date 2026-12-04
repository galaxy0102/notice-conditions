"""단계를 오가도 작업 상태가 남는다: 3단계 → 1단계 → 2·3단계로 돌아와도 조회 결과·필터·선택이 그대로."""

from tests.test_app_smoke import fakes, open_letter, open_work, run_query  # noqa: F401


def selected(at) -> str:
    return next(m.value for m in at.markdown if "선택 **" in m.value)


def test_step_roundtrip_keeps_results_filters_and_picks(fakes):
    at = run_query(open_work())
    at.button(key="step-3").click().run()
    at.pills(key="lf-statuses").set_value(["CANDIDATE", "NEEDS_CHECK"]).run()
    open_letter(at, 1)
    at.text_input(key="letter-range").set_value("2").run()
    picked = selected(at)
    assert "선택 **1**건" in picked

    at.button(key="step-1").click().run()  # 처음 화면으로
    assert not at.exception and at.session_state["stage"] == "home"
    assert not at.button(key="step-2").disabled and not at.button(key="step-3").disabled  # 이미 다녀온 단계는 열려 있다

    at.button(key="step-2").click().run()
    assert not at.exception and at.session_state["stage"] == "work" and fakes == ["10100"]  # 대장을 다시 부르지 않는다
    at.button(key="step-3").click().run()
    assert not at.exception
    open_letter(at, 0)
    assert at.pills(key="lf-statuses").value == ["CANDIDATE", "NEEDS_CHECK"]
    open_letter(at, 1)
    assert at.text_input(key="letter-range").value == "2" and selected(at) == picked


def test_home_steps_still_locked_before_first_visit():
    from tests.test_app_smoke import new_app

    at = new_app()
    at.run()
    assert at.button(key="step-2").disabled and at.button(key="step-3").disabled
