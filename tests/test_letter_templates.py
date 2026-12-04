"""안내문 틀: 계정별 저장·불러오기·지우기, LLM에는 건물 데이터를 보내지 않음, 실제 안내문은 LLM 없이."""

import ast
from pathlib import Path

import pandas as pd
import pytest

from core import letters, targets
from core.llm import factory
from core.llm.base import Usage
from core.store import accounts, saved, terms
from tests.test_app_smoke import fakes, member, open_letter, open_work, run_query  # noqa: F401 - fixture

ROOT = Path(__file__).resolve().parents[1]
ALL = {k: t.version for k, t in terms.TERMS.items()}


def test_template_crud_per_account():
    a = accounts.create_account("writer1", "pw123456", ALL).id
    b = accounts.create_account("writer2", "pw123456", ALL).id
    tid = saved.save_template(a, "letter", "어르신용", "{{지번주소}} {{판정안내}}", {"method": "SMS"})
    assert [t.name for t in saved.list_templates(a, "letter")] == ["어르신용"]
    assert saved.list_templates(b, "letter") == []  # 다른 계정에는 보이지 않는다
    assert saved.save_template(a, "letter", "어르신용", "바꾼 글 {{판정안내}}", {"method": "SMS"}) == tid  # 같은 이름은 덮어쓴다
    assert saved.list_templates(a, "letter")[0].body == "바꾼 글 {{판정안내}}"
    saved.delete_template(b, tid)  # 남의 틀은 지워지지 않는다
    assert saved.list_templates(a, "letter")
    saved.delete_template(a, tid)
    assert saved.list_templates(a, "letter") == []


class Capture:
    name = "fake"

    def __init__(self):
        self.prompts = []

    def generate_text(self, system, prompt):
        self.prompts.append(system + "\n" + prompt)
        return "{{지번주소}} 건축물 소유자(관리자)께 {{판정안내}}\n" + letters.REVIEW_LINE, Usage("fake", "fake")


def test_llm_input_has_example_and_request_but_no_building_data():
    p = Capture()
    text, err, used = letters.draft_template_llm(None, "sms", p, request="세 문장 이내", example="기존 안내: 노후 건축물 점검 신청 안내")
    sent = p.prompts[0]
    assert not err and used and "{{판정안내}}" in text
    assert "세 문장 이내" in sent and "기존 안내: 노후 건축물 점검 신청 안내" in sent
    for leak in ("mgmBldrgstPk", "platPlc", "청운동"):  # 대장 값은 보내지 않는다
        assert leak not in sent


def test_letters_render_without_llm(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("실제 안내문 만들기에서 LLM을 불렀습니다")

    monkeypatch.setattr(factory, "get_provider", boom)
    row = {"status": "CANDIDATE", "platPlc": "가상시 1번지", "useAprDay": "19800101", "age_years": 45, "totArea": 100.0,
           "grndFlrCnt": 2, "mgmBldrgstPk": "PK1"}
    tpl = "{{지번주소}} {{판정안내}}"
    assert "가상시 1번지" in letters.fill(tpl, row, None)
    assert letters.letters_docx(pd.DataFrame([row]), tpl, None)[:2] == b"PK"
    assert targets.send_csv(pd.DataFrame([row]), tpl, None, None, targets.SMS)
    for mod in ("core/letters.py", "core/targets.py"):  # 모듈 맨 위에서 core.llm을 가져오지 않는다
        tree = ast.parse((ROOT / mod).read_text(encoding="utf-8"))
        top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
        names = [n.module or "" for n in top if isinstance(n, ast.ImportFrom)] + [a.name for n in top if isinstance(n, ast.Import) for a in n.names]
        assert not any(x.startswith("core.llm") for x in names), (mod, names)


def test_member_saves_and_loads_letter_template(fakes, member):  # noqa: F811
    at = open_work()
    at.session_state["account"] = member
    at.session_state["shared.mode"] = "work"  # 허브를 건너뛰고 실무용
    run_query(at)
    at.button(key="step-3").click().run()
    open_letter(at, 2)
    box = lambda: next(t for t in at.text_area if t.key.startswith("edit-SMS"))  # noqa: E731
    box().input("내가 쓴 틀 {{지번주소}} {{판정안내}}").run()
    at.text_input(key="tpl-name-SMS").input("내 문자 틀").run()
    at.button(key="tpl-save-SMS").click().run()
    assert [t.name for t in saved.list_templates(member["account_id"], "letter")] == ["내 문자 틀"]
    box().input("다른 글 {{판정안내}}").run()
    at.selectbox(key="tpl-pick-SMS").set_value(saved.list_templates(member["account_id"], "letter")[0].id).run()
    at.button(key="tpl-load-SMS").click().run()
    assert box().value == "내가 쓴 틀 {{지번주소}} {{판정안내}}" and not at.exception
    at.button(key="tpl-del-SMS").click().run()
    assert saved.list_templates(member["account_id"], "letter") == []


def test_guest_sees_login_hint_for_templates(fakes):  # noqa: F811
    at = run_query(open_work())
    at.session_state["account"] = {"account_id": None, "login_id": "guest", "guest": True}
    at.session_state["shared.mode"] = "work"  # 허브를 건너뛰고 실무용
    at.button(key="step-3").click().run()
    open_letter(at, 2)
    assert any("로그인하면" in c.value for c in at.caption)
    with pytest.raises(KeyError):
        at.text_input(key="tpl-name-SMS")
