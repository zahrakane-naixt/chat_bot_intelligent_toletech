import base64
import io
import os
import wave

os.environ.setdefault("MONGO_URL", "mongodb://localhost")
os.environ.setdefault("GEMINI_API_KEY", "test")
os.environ.setdefault("GEMINI_MODEL", "test-model")
os.environ.setdefault("JWT_SECRET", "test-secret-test-secret-test-secret")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.ai.audio import AudioError, pcm_to_wav, wav_to_pcm  # noqa: E402
from app.ai.tools import PROPRIETAIRE_TOOLS, to_gemini_declarations  # noqa: E402
from app.ai.voice_engine import _system_with_history  # noqa: E402
from app.main import app  # noqa: E402
from app.routers import chat as chat_module  # noqa: E402
from app.security import rate_limit  # noqa: E402


def _wav(rate=16000, channels=1, width=2, frames=1600):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(b"\x00" * frames * channels * width)
    return buf.getvalue()


def test_wav_roundtrip():
    pcm, rate = wav_to_pcm(_wav(rate=16000, frames=1600), max_seconds=10)
    assert rate == 16000 and len(pcm) == 3200
    out = pcm_to_wav(pcm, 24000)
    with wave.open(io.BytesIO(out)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 24000)


@pytest.mark.parametrize(
    "data",
    [b"pas un wav", _wav(channels=2), _wav(width=1), _wav(rate=4000), _wav(frames=0)],
)
def test_wav_rejects_invalid(data):
    with pytest.raises(AudioError):
        wav_to_pcm(data, max_seconds=10)


def test_wav_rejects_too_long():
    with pytest.raises(AudioError):
        wav_to_pcm(_wav(rate=8000, frames=8000 * 5), max_seconds=2)


def test_blocking_declarations_only_when_asked():
    assert all("behavior" not in d for d in to_gemini_declarations(PROPRIETAIRE_TOOLS))
    assert all(
        d["behavior"] == "BLOCKING"
        for d in to_gemini_declarations(PROPRIETAIRE_TOOLS, blocking=True)
    )


def test_system_with_history_appends_past_turns():
    hist = [{"role": "user", "content": "bonjour"}, {"role": "assistant", "content": "salut"}]
    out = _system_with_history("PROMPT", hist)
    assert out.startswith("PROMPT") and "Utilisateur : bonjour" in out and "Assistant : salut" in out
    assert _system_with_history("PROMPT", []) == "PROMPT"


# --- Route POST /chat/voice (Gemini et Mongo simulés) ------------------------
@pytest.fixture
def client(monkeypatch):
    saved = []
    seen_languages = []
    app.dependency_overrides[rate_limit] = lambda: "0" * 24
    app.dependency_overrides[chat_module.get_db] = lambda: object()
    monkeypatch.setattr(chat_module, "_load_user", lambda db, uid: {"roles": ["PROPRIETAIRE"]})
    monkeypatch.setattr(chat_module.session_service, "load_history", lambda *a: [])
    monkeypatch.setattr(
        chat_module.session_service, "save_history", lambda *a: saved.append(a)
    )

    async def fake_voice(db, uid, pcm, rate, tools, prompt, history, language):
        seen_languages.append(language)
        assert rate == 16000 and len(pcm) == 3200
        return {
            "response": "Vous avez 4 chambres froides.",
            "tools_used": [{"name": "count_storages", "input": {}}],
            "ok": True,
            "audio": pcm_to_wav(b"\x01\x00" * 100),
            "transcript": "combien de chambres froides ?",
        }

    monkeypatch.setattr(chat_module, "ask_ai_voice", fake_voice)
    monkeypatch.setattr(chat_module, "_seen_languages", seen_languages, raising=False)
    yield TestClient(app), saved
    app.dependency_overrides.clear()


def test_voice_route_returns_text_and_audio(client):
    c, saved = client
    r = c.post("/chat/voice", files={"file": ("q.wav", _wav(), "audio/wav")})
    assert r.status_code == 200
    body = r.json()
    assert body["response"] == "Vous avez 4 chambres froides."
    assert body["transcript"] == "combien de chambres froides ?"
    assert body["audio_mime"] == "audio/wav"
    assert base64.b64decode(body["audio_base64"])[:4] == b"RIFF"  # le fichier, en base64
    assert body["session_id"]
    # L'historique mémorise les transcriptions en texte.
    history = saved[0][3]
    assert history[0] == {"role": "user", "content": "combien de chambres froides ?"}
    assert history[1]["role"] == "assistant"


def test_voice_route_rejects_bad_audio(client):
    c, _ = client
    r = c.post("/chat/voice", files={"file": ("q.wav", b"pas du wav", "audio/wav")})
    assert r.status_code == 422


# --- Routeur /dev (génération de JWT, dev uniquement) ------------------------
def test_dev_router_not_mounted_by_default():
    assert not any(r.path.startswith("/dev") for r in app.routes)


def test_dev_token_is_accepted_by_auth():
    from bson import ObjectId
    from fastapi import FastAPI

    from app.routers import dev
    from app.security import get_current_user_id

    uid = ObjectId("000000000000000000000002")

    class FakeUsers:
        def find_one(self, q):
            return {"_id": uid, "roles": ["PROPRIETAIRE"]} if q.get("email") == "a@b.c" else None

    class FakeDb:
        users = FakeUsers()

    dev_app = FastAPI()
    dev_app.include_router(dev.router)
    dev_app.dependency_overrides[dev.get_db] = lambda: FakeDb()
    c = TestClient(dev_app)

    assert c.post("/dev/token", json={"email": "inconnu@x.y"}).status_code == 404
    assert c.post("/dev/token", json={}).status_code == 422
    r = c.post("/dev/token", json={"email": "a@b.c"})
    assert r.status_code == 200 and r.json()["roles"] == ["PROPRIETAIRE"]

    from fastapi.security import HTTPAuthorizationCredentials

    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=r.json()["access_token"])
    assert get_current_user_id(creds) == str(uid)


# --- Authentification : plus aucun contournement ------------------------------
def test_auth_required_and_dev_header_ignored():
    from fastapi import HTTPException

    from app import security

    with pytest.raises(HTTPException) as exc:
        security.get_current_user_id(None)
    assert exc.value.status_code == 401
    assert not hasattr(security.settings, "disable_auth")


def test_no_dev_user_header_in_openapi_and_jwt_required():
    spec = app.openapi()
    params = spec["paths"]["/chat"]["post"].get("parameters", [])
    assert not any(p["name"].lower() == "x-dev-user-id" for p in params)
    assert spec["paths"]["/chat"]["post"]["security"]  # le cadenas Bearer est exigé
    app.dependency_overrides.clear()
    r = TestClient(app).post("/chat", json={"message": "hi"}, headers={"X-Dev-User-Id": "0" * 24})
    assert r.status_code == 401


def test_voice_route_documents_file_upload():
    spec = app.openapi()
    body_ref = spec["paths"]["/chat/voice"]["post"]["requestBody"]["content"][
        "multipart/form-data"
    ]["schema"]["$ref"]
    schema = spec["components"]["schemas"][body_ref.split("/")[-1]]
    assert schema["properties"]["file"]["format"] == "binary"
    assert "session_id" in schema["properties"]


# --- Conversion de formats (PyAV) --------------------------------------------
def test_to_pcm_converts_stereo_44k_wav_to_16k_mono():
    from app.ai.audio import to_pcm

    pcm, rate = to_pcm(_wav(rate=44100, channels=2, frames=44100), max_seconds=10)
    assert rate == 16000
    assert abs(len(pcm) / 2 / rate - 1.0) < 0.05  # ~1 s


def test_to_pcm_keeps_simple_wav_untouched():
    from app.ai.audio import to_pcm

    pcm, rate = to_pcm(_wav(rate=16000, frames=1600), max_seconds=10)
    assert (rate, len(pcm)) == (16000, 3200)


def test_to_pcm_rejects_garbage_and_too_long():
    from app.ai.audio import to_pcm

    with pytest.raises(AudioError):
        to_pcm(b"pas de l'audio" * 50, max_seconds=10)
    with pytest.raises(AudioError):
        to_pcm(_wav(rate=44100, channels=2, frames=44100 * 3), max_seconds=1)


def test_dev_voice_page_served():
    from fastapi import FastAPI

    from app.routers import dev

    page_app = FastAPI()
    page_app.include_router(dev.ui_router)
    r = TestClient(page_app).get("/dev/voice")
    assert r.status_code == 200 and "<audio" in r.text and "/chat/voice" in r.text


def test_clip_masks_when_disabled(monkeypatch):
    from app import logging_config

    monkeypatch.setattr(logging_config.settings, "log_messages", False)
    assert logging_config.clip("secret") == "<masqué>"
    monkeypatch.setattr(logging_config.settings, "log_messages", True)
    assert logging_config.clip("a\nb" + "x" * 500, 10) == "a b" + "x" * 7 + "…"


# --- Langues (fr / en / wo) ---------------------------------------------------
def test_language_directive_and_codes():
    from app.ai.languages import LANGUAGES, language_directive, live_language_code

    assert set(LANGUAGES) == {"fr", "en", "wo"}
    assert "français" in language_directive("fr")
    assert "ONLY in English" in language_directive("en")
    assert "wolof" in language_directive("wo")
    assert [live_language_code(x) for x in ("fr", "en", "wo")] == ["fr-FR", "en-US", "wo"]


def test_live_config_uses_chosen_language():
    from app.ai.voice_engine import _build_config

    for lang, code in (("fr", "fr-FR"), ("en", "en-US"), ("wo", "wo")):
        cfg = _build_config([], "PROMPT", [], lang)
        assert cfg.speech_config.language_code == code
        assert "LANGUE DE RÉPONSE" in cfg.system_instruction


def test_voice_route_passes_language_and_defaults_to_fr(client):
    c, _ = client
    seen = chat_module._seen_languages
    c.post("/chat/voice", files={"file": ("q.wav", _wav(), "audio/wav")}, data={"language": "wo"})
    c.post("/chat/voice", files={"file": ("q.wav", _wav(), "audio/wav")})
    assert seen == ["wo", "fr"]


def test_voice_route_rejects_unknown_language(client):
    c, _ = client
    r = c.post("/chat/voice", files={"file": ("q.wav", _wav(), "audio/wav")}, data={"language": "es"})
    assert r.status_code == 422


def test_text_route_validates_language_and_passes_it(client, monkeypatch):
    c, _ = client
    got = []

    def fake_ask(db, uid, message, tools, prompt, history, language):
        got.append(language)
        return {"response": "ok", "tools_used": [], "ok": True}

    monkeypatch.setattr(chat_module, "ask_ai", fake_ask)
    assert c.post("/chat", json={"message": "hi"}).status_code == 200
    assert c.post("/chat", json={"message": "hi", "language": "wo"}).status_code == 200
    assert c.post("/chat", json={"message": "hi", "language": "de"}).status_code == 422
    assert got == ["fr", "wo"]


# --- 503 quand Gemini est indisponible ---------------------------------------
def test_text_route_returns_503_with_retry_after_when_ai_down(client, monkeypatch):
    c, saved = client
    monkeypatch.setattr(
        chat_module,
        "ask_ai",
        lambda *a, **k: {"response": "surchargé", "tools_used": [], "ok": False, "unavailable": True},
    )
    r = c.post("/chat", json={"message": "hi"})
    assert r.status_code == 503
    assert r.headers["retry-after"] == "30"
    assert r.json()["detail"] == "surchargé"
    assert not saved  # rien n'est mémorisé


def test_voice_route_returns_503_when_ai_down(client, monkeypatch):
    c, saved = client

    async def down(*a, **k):
        return {"response": "surchargé", "tools_used": [], "ok": False, "unavailable": True}

    monkeypatch.setattr(chat_module, "ask_ai_voice", down)
    r = c.post("/chat/voice", files={"file": ("q.wav", _wav(), "audio/wav")})
    assert r.status_code == 503 and r.headers["retry-after"] == "30"
    assert not saved


def test_voice_route_keeps_502_when_model_did_not_answer(client, monkeypatch):
    c, _ = client

    async def silent(*a, **k):
        return {"response": "pas compris", "tools_used": [], "ok": False}

    monkeypatch.setattr(chat_module, "ask_ai_voice", silent)
    assert c.post("/chat/voice", files={"file": ("q.wav", _wav(), "audio/wav")}).status_code == 502
