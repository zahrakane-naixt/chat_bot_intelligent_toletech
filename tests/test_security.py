import os
import time

os.environ.setdefault("MONGO_URL", "mongodb://localhost")
os.environ.setdefault("GEMINI_API_KEY", "test")
os.environ.setdefault("GEMINI_MODEL", "test-model")
os.environ.setdefault("JWT_SECRET", "test-secret-test-secret-test-secret")

import jwt  # noqa: E402
import pytest  # noqa: E402
from bson import ObjectId  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import security  # noqa: E402
from app.config import settings  # noqa: E402
from app.database import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.routers import chat as chat_module  # noqa: E402

USER_ID = str(ObjectId())
OTHER_ID = str(ObjectId())


def make_token(claims=None, secret=None, algorithm="HS256", exp=True):
    payload = {"id": USER_ID}
    if exp:
        payload["exp"] = int(time.time()) + 300
    payload.update(claims or {})
    return jwt.encode(payload, secret or settings.jwt_secret, algorithm=algorithm)


@pytest.fixture
def client(monkeypatch):
    calls = {}
    sessions = {}

    monkeypatch.setattr(
        chat_module, "get_user", lambda db, uid: {"_id": uid, "roles": ["PROPRIETAIRE"]}
    )

    def fake_ask_ai(db, user_id, message, tools, system_prompt, history=None, language="fr"):
        calls["user_id"] = user_id
        calls["history"] = history
        return {"response": "ok", "tools_used": [], "ok": True}

    monkeypatch.setattr(chat_module, "ask_ai", fake_ask_ai)
    monkeypatch.setattr(
        chat_module.session_service,
        "load_history",
        lambda db, sid, uid: sessions.get((sid, uid), []),
    )
    monkeypatch.setattr(
        chat_module.session_service,
        "save_history",
        lambda db, sid, uid, msgs: sessions.__setitem__((sid, uid), msgs),
    )
    app.dependency_overrides[get_db] = lambda: None
    security.reset_rate_limits()
    c = TestClient(app)
    c.calls = calls
    c.sessions = sessions
    yield c
    app.dependency_overrides.clear()
    security.reset_rate_limits()


def post(client, token=None, body=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return client.post("/chat", json=body or {"message": "salut"}, headers=headers)


def test_no_header_is_401(client):
    assert post(client).status_code == 401


def test_wrong_secret_is_401(client):
    assert post(client, make_token(secret="x" * 40)).status_code == 401


def test_expired_token_is_401(client):
    assert post(client, make_token({"exp": int(time.time()) - 3600})).status_code == 401


def test_token_without_exp_is_401(client):
    assert post(client, make_token(exp=False)).status_code == 401


def test_alg_none_is_401(client):
    token = jwt.encode(
        {"id": USER_ID, "exp": int(time.time()) + 300}, key=None, algorithm="none"
    )
    assert post(client, token).status_code == 401


def test_missing_or_invalid_id_claim_is_401(client):
    assert post(client, make_token({"id": None})).status_code == 401
    assert post(client, make_token({"id": "pas-un-objectid"})).status_code == 401


def test_valid_token_uses_token_user_id_not_body(client):
    body = {"message": "salut", "user_id": OTHER_ID}
    r = post(client, make_token(), body)
    assert r.status_code == 200
    assert client.calls["user_id"] == USER_ID


def test_unknown_user_is_401(client, monkeypatch):
    monkeypatch.setattr(chat_module, "get_user", lambda db, uid: None)
    assert post(client, make_token()).status_code == 401


def test_rate_limit_returns_429(client):
    token = make_token()
    for _ in range(settings.rate_limit_per_minute):
        assert post(client, token).status_code == 200
    r = post(client, token)
    assert r.status_code == 429
    assert "Retry-After" in r.headers


def test_session_of_other_user_is_ignored(client):
    r1 = post(client, make_token())
    sid = r1.json()["session_id"]
    assert (sid, USER_ID) in client.sessions

    other = make_token({"id": OTHER_ID})
    r2 = post(client, other, {"message": "salut", "session_id": sid})
    assert r2.status_code == 200
    assert client.calls["history"] == []
    assert r2.json()["session_id"] != sid


def test_own_session_is_reused(client):
    token = make_token()
    sid = post(client, token).json()["session_id"]
    r = post(client, token, {"message": "suite", "session_id": sid})
    assert r.json()["session_id"] == sid
    assert client.calls["history"]
