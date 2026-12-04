"""③ 안내문 필터: 판정 상태·항목 추가는 펼침 창 없는 pills, '해당 건물 빼기'는 토글, 값이 많은 목록은 고르면 닫힘."""

from app import close_on_pick
from tests.test_app_smoke import fakes, open_work, run_query  # noqa: F401 - fixture


def open_letters(fakes):  # noqa: F811
    at = run_query(open_work())
    at.button(key="step-3").click().run()
    assert not at.exception
    return at


def test_filters_are_pills(fakes):  # noqa: F811
    at = open_letters(fakes)
    labels = [p.label for p in at.pills]
    assert "판정 상태" in labels and "필터할 항목 추가" in labels
    at.pills(key="lf-fields").set_value(["주용도"]).run()
    assert any(m.label == "주용도" for m in at.multiselect)
    at.button(key="step-2").click().run()  # 다른 단계에 다녀와도 남는다
    at.button(key="step-3").click().run()
    assert at.pills(key="lf-fields").value == ["주용도"]


def test_exclude_is_toggle(fakes):  # noqa: F811
    at = open_letters(fakes)
    at.pills(key="lf-statuses").set_value(["CANDIDATE", "NEEDS_CHECK"]).run()
    at.pills(key="lf-fields").set_value(["연면적(㎡)"]).run()
    at.number_input(key="lf-lo-연면적(㎡)").set_value(500.0).run()
    before = next(m.value for m in at.markdown if "조건 적용" in m.value)
    tog = at.toggle(key="lf-x-연면적(㎡)")
    assert tog.label == "해당 건물 빼기"
    tog.set_value(True).run()
    after = next(m.value for m in at.markdown if "조건 적용" in m.value)
    assert before != after and not at.exception


def test_floor_and_age_filters_are_whole_numbers(fakes):  # noqa: F811
    at = open_letters(fakes)
    at.pills(key="lf-fields").set_value(["경과연수", "지상층수", "연면적(㎡)"]).run()
    for key in ("lf-lo-경과연수", "lf-hi-경과연수", "lf-lo-지상층수", "lf-hi-지상층수"):
        assert at.number_input(key=key).step == 1
    assert at.number_input(key="lf-lo-연면적(㎡)").step == 0.01
    at.number_input(key="lf-hi-경과연수").set_value(30).run()
    assert at.number_input(key="lf-hi-경과연수").value == 30 and not at.exception


def test_closed_letter_cards_can_open(fakes):  # noqa: F811
    at = open_letters(fakes)
    at.pills(key="lf-fields").set_value(["연면적(㎡)"]).run()
    at.number_input(key="lf-hi-연면적(㎡)").set_value(1.0).run()
    assert any(b.key == "card-letters1-open" for b in at.button)
    at.button(key="card-letters1-open").click().run()
    assert any("앞 단계를 마치면" in c.value for c in at.caption) and not at.exception


def test_close_on_pick_is_rendered_on_letters(fakes):  # noqa: F811
    assert "blur" in close_on_pick.JS and "role=\"option\"" in close_on_pick.JS
