"""진입·허브 셸(app/entry_shell.py)의 이벤트 처리: 컴포넌트가 보낸 JSON 이벤트 → core/ 호출 → 세션 상태.

AppTest로는 v2 컴포넌트에 이벤트를 넣을 수 없어, 이벤트 하나를 handle()에 넘기는 작은 스크립트를 실제 세션으로 돌린다.
"""

import pytest
from streamlit.testing.v1 import AppTest

from core.store import accounts, db, saved, terms
from tests.test_app_smoke import member  # noqa: F401

ALL = {k: t.version for k, t in terms.TERMS.items()}


@pytest.fixture(autouse=True)
def _db(monkeypatch):
    monkeypatch.setattr(accounts, "load_dotenv", lambda *a, **k: None)
    db.migrate()


def _script():
    import streamlit as st

    from app import entry_shell

    for ev in st.session_state.pop("_events", []):
        entry_shell.handle(ev)
    st.session_state["_props"] = entry_shell.props()


def send(*events, state: dict | None = None, at: AppTest | None = None) -> AppTest:
    """세션 상태(state)에서 이벤트를 차례로 처리한다(at을 주면 그 세션에 이어서). 각 이벤트의 seq는 그때의 셸 seq."""
    at = at or AppTest.from_function(_script, default_timeout=30)
    for k, v in (state or {}).items():
        at.session_state[k] = v
    for ev in events:
        seq = at.session_state["shell.seq"] if "shell.seq" in at.session_state else 0
        at.session_state["_events"] = [{"seq": seq, **ev}]
        at.run()
        assert not at.exception, at.exception
    return at


def ss(at: AppTest, key: str, default=None):
    return at.session_state[key] if key in at.session_state else default


def test_login_failure_keeps_c1_with_error():
    accounts.create_account("kim01", "pw123456", ALL)
    at = send({"type": "login", "id": "kim01", "pw": "wrong-pw"})
    p = ss(at, "_props")
    assert p["stage"] == "C1" and p["error"] == {"modal": "login", "text": "ID 또는 비밀번호가 맞지 않습니다."}
    assert ss(at, "account") is None


def test_login_success_goes_to_c2_and_password_is_not_kept():
    a = accounts.create_account("kim01", "pw123456", ALL)
    at = send({"type": "login", "id": "kim01", "pw": "pw123456"})
    p = ss(at, "_props")
    assert p["stage"] == "C2" and p["user"] == {"name": "kim01", "guest": False} and p["error"] is None
    assert ss(at, "account") == {"account_id": a.id, "login_id": "kim01", "guest": False}
    assert "pw123456" not in repr({k: at.session_state[k] for k in at.session_state})  # 비밀번호는 세션에 남지 않는다


def test_account_without_consent_must_agree_in_login_modal():
    with db.connect() as conn:  # 예전 APP_ID 관리자처럼 동의 기록이 없는 계정
        a = accounts._insert_account(conn, "admin1", "pw123456")
    at = send({"type": "login", "id": "admin1", "pw": "pw123456"})
    p = ss(at, "_props")
    assert p["stage"] == "C1" and [t["key"] for t in p["consent"]["terms"]] == list(terms.TERMS)
    send({"type": "consent", "agreed": list(terms.TERMS)[:1]}, at=at)
    assert ss(at, "_props")["error"]["modal"] == "login" and ss(at, "account") is None
    send({"type": "consent", "agreed": list(terms.TERMS)}, at=at)
    assert ss(at, "_props")["stage"] == "C2" and accounts.missing_consents(a.id) == []


def test_unfinished_consent_does_not_take_over_other_modals():
    """동의 단계를 닫고 다른 모달(가입·로그인 실패)로 가면 그 모달의 오류가 나오고 동의 단계는 사라진다."""
    with db.connect() as conn:
        accounts._insert_account(conn, "admin1", "pw123456")
    accounts.create_account("kim01", "pw123456", ALL)
    at = send({"type": "login", "id": "admin1", "pw": "pw123456"})
    assert ss(at, "_props")["consent"]
    send({"type": "signup", "id": "kim01", "pw": "pw123456", "pw2": "pw123456", "agreed": list(terms.TERMS)}, at=at)
    p = ss(at, "_props")
    assert p["consent"] is None and p["error"]["modal"] == "signup"
    send({"type": "login", "id": "admin1", "pw": "pw123456"}, {"type": "login", "id": "kim01", "pw": "wrong"}, at=at)
    p = ss(at, "_props")
    assert p["consent"] is None and p["error"]["modal"] == "login"

def test_signup_password_mismatch_and_missing_terms_show_errors():
    at = send({"type": "signup", "id": "new01", "pw": "pw123456", "pw2": "pw654321", "agreed": list(terms.TERMS)})
    assert ss(at, "_props")["error"] == {"modal": "signup", "text": "비밀번호가 서로 다릅니다. 두 칸에 다시 입력해 주세요."}
    at = send({"type": "signup", "id": "new01", "pw": "pw123456", "pw2": "pw123456", "agreed": []})
    assert ss(at, "_props")["error"] == {"modal": "signup", "text": "필수 약관에 동의해야 합니다."}
    assert ss(at, "account") is None


def test_signup_records_consents_and_enters_c2():
    at = send({"type": "signup", "id": "new01", "pw": "pw123456", "pw2": "pw123456", "agreed": list(terms.TERMS)})
    assert ss(at, "_props")["stage"] == "C2"
    assert accounts.missing_consents(ss(at, "account")["account_id"]) == []


def test_guest_enters_c2_without_saved_works():
    at = send({"type": "guest"})
    p = ss(at, "_props")
    assert p["stage"] == "C2" and p["user"] == {"name": "게스트", "guest": True} and p["saved"] is None


def test_stale_or_repeated_event_is_ignored():
    accounts.create_account("kim01", "pw123456", ALL)
    at = send({"type": "login", "id": "kim01", "pw": "wrong"})
    seq = ss(at, "shell.seq")
    at.session_state["_events"] = [{"seq": seq - 1, "type": "login", "id": "kim01", "pw": "pw123456"}]  # 앞 화면에서 보낸 것
    at.run()
    assert ss(at, "account") is None and ss(at, "shell.seq") == seq


@pytest.mark.parametrize("to, expect", [
    ("G1-1", {"shared.mode": "general", "general.step": "my_building"}),
    ("G2-1", {"shared.mode": "general", "general.step": "support"}),
    ("W1-1", {"shared.mode": "work", "stage": "home", "home_mode": "upload"}),
])
def test_route_cards_open_their_screen(to, expect):
    at = send({"type": "guest"}, {"type": "route", "to": to})
    assert {k: ss(at, k) for k in expect} == expect and ss(at, "_props")["stage"] == "header"


def test_title_returns_to_c2_keeping_session(member):  # noqa: F811
    at = send({"type": "route", "to": "W1-1"}, {"type": "home"}, state={"account": member, "region": {"sgg": "11110", "all": True, "dongs": [], "v": 1}})
    assert ss(at, "_props")["stage"] == "C2" and ss(at, "region")["sgg"] == "11110" and ss(at, "home_mode") == "upload"


def test_logout_and_guest_login_link():
    at = send({"type": "guest"}, {"type": "to_login"})
    p = ss(at, "_props")
    assert p["stage"] == "C1" and p["open"] == "login" and ss(at, "account") is None
    at = send({"type": "guest"}, {"type": "logout"})
    assert ss(at, "_props")["stage"] == "C1" and ss(at, "_props")["open"] is None


def test_saved_rows_and_delete_with_owner_check(member):  # noqa: F811
    aid = member["account_id"]
    gid = saved.save_general(aid, "11110", "종로구 청운동 1 · 해당 가능", {"x": 1})
    tid = saved.save_template(aid, "letter", "어르신용", "{{지번주소}} 안내")
    other = accounts.create_account("other1", "pw123456", ALL)
    oid = saved.save_general(other.id, "11110", "남의 것", {})
    at = send({"type": "home"}, state={"account": member})
    rows = {r["id"]: r for r in ss(at, "_props")["saved"]}
    assert set(rows) == {gid, tid}
    assert rows[gid]["region"] == "서울특별시 종로구" and rows[gid]["kind"] == "일반인 확인 결과" and rows[gid]["mode"] == "general"
    assert rows[tid]["region"] == "지역 없음" and [a["id"] for a in rows[tid]["actions"]] == ["doc"]
    assert "payload" not in rows[gid]
    at = send({"type": "delete", "id": oid}, {"type": "delete", "id": gid}, state={"account": member})
    assert [w.id for w in saved.list_works(aid)] == [tid] and [w.id for w in saved.list_works(other.id)] == [oid]
    assert ss(at, "_props")["flash"] == "삭제했습니다."


def test_open_restores_each_kind(member):  # noqa: F811
    from core.conditions import NoticeConditions

    aid = member["account_id"]
    gid = saved.save_general(aid, "11110", "결과", {"k": 1})
    lid = saved.save_building_list(aid, "11110", "청운동 1건", "ordinance", None, ["10100"], ["pk1"])
    nid = saved.save_notice(aid, NoticeConditions(notice_id="jongno", sigungu_codes=["11110"], min_years=30))
    rid = saved.save_template(aid, "report", "월간", "구조")
    base = {"account": member}
    at = send({"type": "open", "id": gid, "action": "load"}, state=base)
    assert (ss(at, "shared.mode"), ss(at, "general.step"), ss(at, "general.loaded")) == ("general", "result", {"k": 1})
    at = send({"type": "open", "id": lid, "action": "load"}, state=base)
    assert (ss(at, "shared.mode"), ss(at, "stage"), ss(at, "screen")) == ("work", "work", "region")
    assert ss(at, "region")["dongs"] == ["10100"] and list(ss(at, "letter_choices")) == ["pk1"]
    at = send({"type": "open", "id": lid, "action": "list"}, state=base)
    assert ss(at, "screen") == "letters"
    at = send({"type": "open", "id": nid, "action": "requery"}, state=base)
    assert ss(at, "screen") == "region" and ss(at, "pending_notice") == (["11110"], "jongno") and ss(at, "reviewed")["notice"].notice_id == "jongno"
    at = send({"type": "open", "id": rid, "action": "load"}, state=base)
    assert (ss(at, "stage"), ss(at, "screen")) == ("work", "report")
    at = send({"type": "manage"}, state=base)
    assert ss(at, "shared.mode") == "saved" and ss(at, "_props")["stage"] == "header"


def test_guest_cannot_open_or_delete(member):  # noqa: F811
    gid = saved.save_general(member["account_id"], "11110", "결과", {})
    at = send({"type": "guest"}, {"type": "delete", "id": gid}, {"type": "open", "id": gid, "action": "load"})
    assert [w.id for w in saved.list_works(member["account_id"])] == [gid] and ss(at, "shared.mode") is None


def test_member_changes_password_and_deletes_account(member):  # noqa: F811
    at = send({"type": "password", "cur": "wrong", "next": "newpass99"}, state={"account": member})
    assert ss(at, "_props")["acct"]["error"] == "현재 비밀번호가 맞지 않습니다."
    at = send({"type": "password", "cur": "pw123456", "next": "newpass99"}, state={"account": member})
    assert ss(at, "_props")["acct"] == {"ok": "비밀번호를 바꿨습니다."}
    assert accounts.authenticate("tester", "newpass99") is not None
    blob = repr({k: at.session_state[k] for k in at.session_state})
    assert "newpass99" not in blob and "pw123456" not in blob
    at = send({"type": "delete_account", "pw": "nope"}, state={"account": member})
    assert ss(at, "_props")["acct"]["delete"] is True and ss(at, "account")["login_id"] == "tester"
    at = send({"type": "delete_account", "pw": "newpass99"}, state={"account": member})
    assert ss(at, "account") is None and ss(at, "_props")["stage"] == "C1"
    assert accounts.authenticate("tester", "newpass99") is None


def test_guest_cannot_change_password(member):  # noqa: F811
    at = send({"type": "guest"}, {"type": "password", "cur": "pw123456", "next": "newpass99"})
    assert ss(at, "_props")["acct"] is None
    assert accounts.authenticate("tester", "pw123456") is not None
