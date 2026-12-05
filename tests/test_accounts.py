"""계정·비밀번호 해시·약관 동의(core/store/accounts.py, terms.py)."""

import pytest

from core.store import accounts, db, terms

ALL = {k: t.version for k, t in terms.TERMS.items()}


@pytest.fixture(autouse=True)
def _db(monkeypatch):
    db.migrate()
    monkeypatch.setattr(accounts, "load_dotenv", lambda *a, **k: None)  # 실제 .env의 APP_ID를 읽지 않게


def test_password_hash_roundtrip_and_format():
    h = accounts.hash_password("pw123456")
    assert h.startswith("scrypt$16384$8$1$")
    assert accounts.verify_password("pw123456", h) and not accounts.verify_password("pw123457", h)
    assert accounts.hash_password("pw123456") != h  # salt
    assert not accounts.verify_password("pw123456", "garbage")


def test_login_id_is_normalized_and_unique():
    a = accounts.create_account(" Admin ", "pw123456", ALL)
    assert a.login_id == "admin"
    with pytest.raises(accounts.AccountError, match="이미 있는 ID"):
        accounts.create_account("admin", "pw999999", ALL)


@pytest.mark.parametrize("login_id, pw", [("ab", "pw123456"), ("한글아이디", "pw123456"), ("gooduser", "short")])
def test_invalid_id_or_short_password_rejected(login_id, pw):
    with pytest.raises(accounts.AccountError):
        accounts.create_account(login_id, pw, ALL)


def test_signup_requires_both_terms_at_current_version():
    with pytest.raises(accounts.AccountError, match="필수 약관"):
        accounts.create_account("user1", "pw123456", {"privacy": terms.TERMS["privacy"].version})
    with pytest.raises(accounts.AccountError, match="필수 약관"):
        accounts.create_account("user1", "pw123456", {"privacy": "old", "service": terms.TERMS["service"].version})
    a = accounts.create_account("user1", "pw123456", ALL)
    with db.connect() as conn:
        rows = conn.execute("SELECT terms_key, terms_version FROM consents WHERE account_id = ?", (a.id,)).fetchall()
    assert sorted(tuple(r) for r in rows) == sorted(ALL.items())


def test_terms_version_bump_asks_again(monkeypatch):
    a = accounts.create_account("user2", "pw123456", ALL)
    assert accounts.missing_consents(a.id) == []
    bumped = terms.Terms("service", "2027-01-01", terms.TERMS["service"].title, "새 본문")
    monkeypatch.setitem(terms.TERMS, "service", bumped)
    assert accounts.missing_consents(a.id) == ["service"]
    accounts.record_consents(a.id, ["service"])
    assert accounts.missing_consents(a.id) == []


def test_authenticate():
    a = accounts.create_account("user3", "pw123456", ALL)
    got = accounts.authenticate(" USER3 ", "pw123456")
    assert got is not None and got.id == a.id
    with db.connect() as conn:
        assert conn.execute("SELECT last_login_at FROM accounts WHERE id = ?", (a.id,)).fetchone()[0]
    assert accounts.authenticate("user3", "wrong-pass") is None
    assert accounts.authenticate("nobody", "pw123456") is None
    assert accounts.authenticate("한글", "pw123456") is None  # 규칙에 안 맞는 ID도 오류 없이 None
    with db.connect() as conn:
        conn.execute("UPDATE accounts SET disabled = 1 WHERE id = ?", (a.id,))
    assert accounts.authenticate("user3", "pw123456") is None


def test_change_password_and_delete_account():
    a = accounts.create_account("user4", "pw123456", ALL)
    with pytest.raises(accounts.AccountError, match="맞지 않습니다"):
        accounts.change_password(a.id, "wrong-pass", "newpass99")
    with pytest.raises(accounts.AccountError, match="8자 이상"):
        accounts.change_password(a.id, "pw123456", "short")
    accounts.change_password(a.id, "pw123456", "newpass99")
    assert accounts.authenticate("user4", "newpass99") is not None
    assert accounts.authenticate("user4", "pw123456") is None
    with pytest.raises(accounts.AccountError, match="맞지 않습니다"):
        accounts.delete_account(a.id, "pw123456")
    accounts.delete_account(a.id, "newpass99")
    assert accounts.authenticate("user4", "newpass99") is None


def test_bootstrap_from_env_creates_admin_once(monkeypatch):
    monkeypatch.setenv("APP_ID", "admin")
    monkeypatch.setenv("APP_PASSWORD", "pw123456")
    first = accounts.bootstrap_from_env()
    assert first is not None and accounts.bootstrap_from_env() is None
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 1
    assert accounts.missing_consents(first.id) == ["privacy", "service"]
    assert accounts.authenticate("admin", "pw123456") is not None


def test_bootstrap_without_env_does_nothing(monkeypatch):
    monkeypatch.setenv("APP_ID", "")
    monkeypatch.setenv("APP_PASSWORD", "")
    assert accounts.bootstrap_from_env() is None


def test_terms_cover_required_items():
    p, s = terms.TERMS["privacy"].body, terms.TERMS["service"].body
    for word in ("로그인 ID", "비밀번호", "동의", "사용량", "IP", "보유", "거부"):
        assert word in p
    assert "외부 LLM" in s and "개인정보" in s and "자격 후보" in s
