"""진입·허브 셸: 랜딩(C1) · 용도 허브(C2) · 저장된 이전 작업 시트(S1) · 일반인/실무 시작 모달(G0/W0) · 본 작업 화면 헤더.

고정 key 하나의 st.components.v2 컴포넌트(app/components/entry_hub_shell/, 빌드 없음)를 늘 페이지 맨 위에 그린다.
모달·시트 열고 닫기는 JS 안에서만 하고, 확정 동작만 JSON 이벤트 하나(setTriggerValue "event")로 Python에 온다.
handle()은 core/ 함수(계정·동의·저장 작업)를 부르고 세션 상태만 바꾼다. props()가 다음 실행의 화면 값을 만든다.

비밀번호는 이벤트로 한 번 받아 core에 넘기고 어디에도 두지 않는다. 컴포넌트는 사용자 값을 textContent로만 넣는다.
세션 키(app/state.py 계약): shell.seq(이벤트 순번, 늦게 온·겹친 이벤트 거르기) · shell.error · shell.open · shell.flash.
"""

from __future__ import annotations

import logging
from pathlib import Path

import streamlit as st

from app import account, home, saved_view, state
from core import regions
from core.store import accounts, saved
from core.store.terms import TERMS

log = logging.getLogger(__name__)

SEQ, ERROR, OPEN, FLASH, ACCT = "shell.seq", "shell.error", "shell.open", "shell.flash", "shell.acct"
KEY = "entry-hub-shell"
_DIR = Path(__file__).resolve().parent / "components" / "entry_hub_shell"
CSS = (_DIR.parent / "tokens.css").read_text(encoding="utf-8") + (_DIR / "shell.css").read_text(encoding="utf-8")  # 토큰은 작업 화면과 공용
_shell = st.components.v2.component(
    "entry_hub_shell",
    html=(_DIR / "shell.html").read_text(encoding="utf-8"),
    css=CSS,
    js=(_DIR / "shell.js").read_text(encoding="utf-8"),
)

KIND = {"notice": "공고", "list": "건물 목록", "letter_template": "안내문 틀", "report_template": "보고서 틀",
        "general_check": "일반인 확인 결과"}
ACTIONS = {  # S1 행 안 빠른 이동(행 본문 클릭은 늘 'load')
    "notice": [("requery", "다시 조회"), ("doc", "문서")],
    "list": [("requery", "다시 조회"), ("list", "목록")],
    "letter_template": [("doc", "문서 틀")],
    "report_template": [("doc", "문서 틀")],
    "general_check": [],
}
ROUTES = {
    "G1-1": {state.MODE: "general", "general.step": "my_building"},
    "G2-1": {state.MODE: "general", "general.step": "support"},
    "W1-1": {state.MODE: "work", "stage": "home", "home_mode": "upload"},
}


def stage() -> str:
    if account.current() is None:
        return "C1"
    return "C2" if st.session_state.get(state.MODE) is None else "header"


def _terms(keys) -> list[dict]:
    return [{"key": k, "title": TERMS[k].title, "version": TERMS[k].version, "body": TERMS[k].body} for k in keys]


def _rows(aid: int) -> list[dict]:
    return [{"id": w.id, "mode": w.mode, "kind": KIND.get(w.kind, w.kind), "title": w.title, "when": w.updated_at[:16].replace("T", " "),
             "region": (regions.name_of(w.sigungu_cd) or w.sigungu_cd) if w.sigungu_cd else "지역 없음",
             "actions": [{"id": a, "label": label} for a, label in ACTIONS.get(w.kind, [])]}
            for w in saved.list_works(aid)]


def props() -> dict:
    ss, acc, now = st.session_state, account.current(), stage()
    prev = ss.get("shell.seen")
    ss["shell.seen"] = now  # 직전 화면. C2에서 작업 화면으로 들어올 때만 막대 이동을 알린다
    pending = ss.get(account.PENDING_KEY)
    user = None if acc is None else {"name": "게스트" if acc.get("guest") else acc.get("login_id"), "guest": bool(acc.get("guest"))}
    return {
        "stage": now, "arrive": prev == "C2" and now == "header",
        "seq": ss.get(SEQ, 0), "user": user, "error": ss.get(ERROR), "open": ss.get(OPEN), "flash": ss.get(FLASH),
        "acct": ss.get(ACCT),
        "consent": {"login_id": pending["login_id"], "terms": _terms(pending["missing"])} if pending else None,
        "terms": _terms(TERMS),
        "saved": _rows(acc["account_id"]) if now == "C2" and account.is_member() else None,
    }


# ---------------------------------------------------------------- 이벤트
def _error(modal: str, text: str) -> None:
    st.session_state[ERROR] = {"modal": modal, "text": text}


def _login(ev: dict) -> None:
    a = accounts.authenticate(str(ev.get("id") or ""), str(ev.get("pw") or ""))
    if a is None:
        _error("login", "ID 또는 비밀번호가 맞지 않습니다.")
        return
    missing = accounts.missing_consents(a.id)
    if missing:  # 약관이 바뀌었거나 동의 기록이 없는 계정: 로그인 모달 안에서 동의
        st.session_state[account.PENDING_KEY] = {"account_id": a.id, "login_id": a.login_id, "missing": missing}
    else:
        account._enter(a.id, a.login_id)


def _consent(ev: dict) -> None:
    pending = st.session_state.get(account.PENDING_KEY)
    if not pending:
        return
    agreed = [k for k in pending["missing"] if k in set(ev.get("agreed") or [])]
    if len(agreed) < len(pending["missing"]):
        _error("login", "필수 약관에 모두 동의해야 합니다.")
        return
    accounts.record_consents(pending["account_id"], agreed)
    account._enter(pending["account_id"], pending["login_id"])


def _signup(ev: dict) -> None:
    if ev.get("pw") != ev.get("pw2"):
        _error("signup", "비밀번호가 서로 다릅니다. 두 칸에 다시 입력해 주세요.")
        return
    agreed = {k: TERMS[k].version for k in (ev.get("agreed") or []) if k in TERMS}
    try:
        a = accounts.create_account(str(ev.get("id") or ""), str(ev.get("pw") or ""), agreed)
    except accounts.AccountError as e:
        _error("signup", str(e))
        return
    account._enter(a.id, a.login_id)


def _clear(open_modal: str | None = None) -> None:
    ss = st.session_state
    seq = ss.get(SEQ, 0)
    ss.clear()  # 조회 결과·선택 내용까지 지운다
    ss[SEQ] = seq
    if open_modal:
        ss[OPEN] = open_modal


def _route(ev: dict) -> None:
    if account.current() is not None and ev.get("to") in ROUTES:
        st.session_state.update(ROUTES[ev["to"]])


def _work(ev: dict) -> saved.SavedWork | None:
    if not account.is_member():
        return None
    try:
        wid = int(ev.get("id"))
    except (TypeError, ValueError):
        return None
    return next((w for w in saved.list_works(account.current()["account_id"]) if w.id == wid), None)  # 이 계정 것만


def _password(ev: dict) -> None:
    if not account.is_member():
        return
    try:
        accounts.change_password(account.current()["account_id"], str(ev.get("cur") or ""), str(ev.get("next") or ""))
    except accounts.AccountError as e:
        st.session_state[ACCT] = {"error": str(e)}
        return
    st.session_state[ACCT] = {"ok": "비밀번호를 바꿨습니다."}


def _delete_account(ev: dict) -> None:
    if not account.is_member():
        return
    try:
        accounts.delete_account(account.current()["account_id"], str(ev.get("pw") or ""))
    except accounts.AccountError as e:
        st.session_state[ACCT] = {"error": str(e), "delete": True}
        return
    _clear()


def _delete(ev: dict) -> None:
    w = _work(ev)
    if w is not None:
        saved.delete_work(account.current()["account_id"], w.id)
        st.session_state[FLASH] = "삭제했습니다."


def _open(ev: dict) -> None:
    w, action = _work(ev), ev.get("action")
    if w is None:
        return
    aid = account.current()["account_id"]
    screen = "letters" if action in ("doc", "list") else "region"
    if w.kind == "general_check":
        saved_view.load_general(w)
    elif w.kind in ("letter_template", "report_template"):
        saved_view.load_template(w.kind.removesuffix("_template"))
    elif w.kind == "notice":
        saved_view.load_notice(next(s for s in saved.list_notices(aid) if s.id == w.id), screen)
    elif w.kind == "list":
        saved_view.load_list(next(s for s in saved.list_building_lists(aid) if s.id == w.id), screen)


HANDLERS = {
    "login": _login, "consent": _consent, "signup": _signup,
    "guest": lambda ev: account._enter(None, None, guest=True),
    "logout": lambda ev: _clear(), "to_login": lambda ev: _clear("login"),
    "home": lambda ev: st.session_state.update({state.MODE: None}),
    "manage": lambda ev: account.is_member() and st.session_state.update({state.MODE: "saved"}),
    "route": _route, "delete": _delete, "open": _open,
    "password": _password, "delete_account": _delete_account,
}


def handle(ev) -> None:
    """컴포넌트 이벤트 하나. 화면이 보낸 seq가 지금 seq와 다르면(늦게 온·두 번 온 이벤트) 버린다."""
    ss = st.session_state
    if not isinstance(ev, dict) or ev.get("seq") != ss.get(SEQ, 0) or ev.get("type") not in HANDLERS:
        return
    ss[SEQ] = ss.get(SEQ, 0) + 1
    for k in (ERROR, OPEN, FLASH, ACCT):
        ss.pop(k, None)
    if ev["type"] != "consent":  # 동의 단계를 닫고 다른 일을 하면 그 단계는 끝난 것(남으면 다른 모달을 동의 창으로 바꾼다)
        ss.pop(account.PENDING_KEY, None)
    HANDLERS[ev["type"]](ev)


def render() -> str:
    """페이지 맨 위(늘 같은 자리·같은 key)에 셸을 그리고, 온 이벤트가 있으면 처리해 다시 실행한다. 지금 단계를 돌려준다."""
    res = _shell(key=KEY, data=props(), on_event_change=lambda: None)
    ev = getattr(res, "event", None) if res is not None else None
    if ev:
        handle(ev)
        st.rerun()
    ss = st.session_state
    ss.pop(ACCT, None)  # 계정 창 안내 문구는 한 번만 보낸다
    return stage()
