"""계정: ID + 비밀번호(scrypt 해시), 약관 동의 이력.

- ID는 소문자·앞뒤 공백 제거 후 ^[a-z0-9_.-]{4,32}$. 'Admin'과 ' admin '은 같은 계정이다.
- 비밀번호는 8자 이상, scrypt$16384$8$1$<salt b64>$<hash b64>로만 저장한다.
- 동의는 지우지 않고 쌓는다. 약관 버전이 바뀌면 missing_consents가 그 약관을 돌려준다(다음 로그인 때 다시 동의).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
from dataclasses import dataclass

from dotenv import load_dotenv

from core.store import db
from core.store.terms import TERMS

LOGIN_ID_RE = re.compile(r"^[a-z0-9_.-]{4,32}$")
MIN_PASSWORD = 8
SCRYPT_N, SCRYPT_R, SCRYPT_P, DKLEN = 2**14, 8, 1, 32


class AccountError(ValueError):
    """화면에 그대로 보여 줄 수 있는 한국어 메시지."""


@dataclass(frozen=True)
class Account:
    id: int
    login_id: str
    created_at: str


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=DKLEN)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64(salt)}${_b64(h)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, want = stored.split("$")
        if algo != "scrypt":
            return False
        got = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                             dklen=len(base64.b64decode(want)))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, base64.b64decode(want))


def normalize_login_id(raw: str) -> str:
    login_id = (raw or "").strip().lower()
    if not LOGIN_ID_RE.fullmatch(login_id):
        raise AccountError("ID는 영문 소문자·숫자·밑줄(_)·마침표(.)·하이픈(-)으로 4~32자로 써 주세요.")
    return login_id


def _row(r: sqlite3.Row) -> Account:
    return Account(r["id"], r["login_id"], r["created_at"])


def _insert_consents(conn: sqlite3.Connection, account_id: int, keys: list[str]) -> None:
    conn.executemany(
        "INSERT INTO consents (account_id, terms_key, terms_version, agreed_at) VALUES (?, ?, ?, ?)",
        [(account_id, k, TERMS[k].version, db.now()) for k in keys],
    )


def _insert_account(conn: sqlite3.Connection, login_id: str, password: str) -> Account:
    try:
        new_id = conn.execute(
            "INSERT INTO accounts (login_id, password_hash, created_at) VALUES (?, ?, ?) RETURNING id",
            (login_id, hash_password(password), db.now()),
        ).fetchone()[0]
    except db.IntegrityError as e:
        raise AccountError("이미 있는 ID입니다. 다른 ID를 써 주세요.") from e
    return _row(conn.execute("SELECT * FROM accounts WHERE id = ?", (new_id,)).fetchone())


def create_account(login_id: str, password: str, agreed: dict[str, str]) -> Account:
    """agreed = {약관 키: 동의한 버전}. 필수 약관을 현재 버전으로 모두 동의해야 만든다."""
    login_id = normalize_login_id(login_id)
    if len(password or "") < MIN_PASSWORD:
        raise AccountError(f"비밀번호는 {MIN_PASSWORD}자 이상이어야 합니다.")
    if any(agreed.get(k) != t.version for k, t in TERMS.items()):
        raise AccountError("필수 약관에 동의해야 합니다.")
    with db.connect() as conn:
        account = _insert_account(conn, login_id, password)
        _insert_consents(conn, account.id, list(TERMS))
    return account


def authenticate(login_id: str, password: str) -> Account | None:
    try:
        login_id = normalize_login_id(login_id)
    except AccountError:
        return None
    with db.connect() as conn:
        r = conn.execute("SELECT * FROM accounts WHERE login_id = ? AND disabled = 0", (login_id,)).fetchone()
        if r is None or not verify_password(password or "", r["password_hash"]):
            return None
        conn.execute("UPDATE accounts SET last_login_at = ? WHERE id = ?", (db.now(), r["id"]))
    return _row(r)


def missing_consents(account_id: int) -> list[str]:
    """최신 동의 버전이 현재 약관 버전과 다른 약관 키(약관 순서대로)."""
    with db.connect() as conn:
        latest = {
            r["terms_key"]: r["terms_version"]
            for r in conn.execute(
                "SELECT terms_key, terms_version FROM consents WHERE account_id = ? ORDER BY id", (account_id,)
            )
        }  # 뒤에 쌓인 동의가 앞의 것을 덮는다
    return [k for k, t in TERMS.items() if latest.get(k) != t.version]


def record_consents(account_id: int, keys: list[str]) -> None:
    with db.connect() as conn:
        _insert_consents(conn, account_id, keys)


def change_password(account_id: int, current: str, new: str) -> None:
    """지금 비밀번호가 맞을 때만 해시를 바꾼다. 비밀번호 원문은 저장하지 않는다."""
    if len(new or "") < MIN_PASSWORD:
        raise AccountError(f"비밀번호는 {MIN_PASSWORD}자 이상이어야 합니다.")
    if (new or "") == (current or ""):
        raise AccountError("새 비밀번호가 현재 비밀번호와 같습니다.")
    with db.connect() as conn:
        r = conn.execute("SELECT password_hash FROM accounts WHERE id = ? AND disabled = 0", (account_id,)).fetchone()
        if r is None or not verify_password(current or "", r["password_hash"]):
            raise AccountError("현재 비밀번호가 맞지 않습니다.")
        conn.execute("UPDATE accounts SET password_hash = ? WHERE id = ?", (hash_password(new), account_id))


def delete_account(account_id: int, password: str) -> None:
    """비밀번호가 맞으면 이 계정과 딸린 저장(ON DELETE CASCADE)을 지운다."""
    with db.connect() as conn:
        r = conn.execute("SELECT password_hash FROM accounts WHERE id = ? AND disabled = 0", (account_id,)).fetchone()
        if r is None or not verify_password(password or "", r["password_hash"]):
            raise AccountError("비밀번호가 맞지 않습니다.")
        conn.execute("DELETE FROM accounts WHERE id = ?", (account_id,))


def bootstrap_from_env() -> Account | None:
    """APP_ID/APP_PASSWORD(예전 단일 로그인)를 계정 하나로 옮긴다. 이미 있으면 None. 동의는 첫 로그인 때 받는다."""
    load_dotenv(db.ROOT / ".env")
    raw_id, password = (os.environ.get("APP_ID") or "").strip(), os.environ.get("APP_PASSWORD") or ""
    if not raw_id or not password:
        return None
    try:
        login_id = normalize_login_id(raw_id)
    except AccountError:
        return None
    with db.connect() as conn:
        if conn.execute("SELECT 1 FROM accounts WHERE login_id = ?", (login_id,)).fetchone():
            return None
        return _insert_account(conn, login_id, password)
