import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost")
os.environ.setdefault("GEMINI_API_KEY", "test")
os.environ.setdefault("GEMINI_MODEL", "test-model")
os.environ.setdefault("JWT_SECRET", "test-secret-test-secret-test-secret")

from app.ai.engine import _history_to_contents, _truncate, trim_history  # noqa: E402
from app.ai.tools import AGENT_TOOLS, PROPRIETAIRE_TOOLS, to_gemini_declarations  # noqa: E402


def _conv(n):
    out = []
    for i in range(n):
        out.append({"role": "user", "content": f"q{i}"})
        out.append({"role": "assistant", "content": f"a{i}"})
    return out


def test_trim_history_keeps_last_turns_starting_with_user():
    trimmed = trim_history(_conv(10), max_turns=3)
    assert len(trimmed) == 6
    assert trimmed[0] == {"role": "user", "content": "q7"}


def test_trim_history_drops_leading_assistant():
    history = [{"role": "assistant", "content": "x"}] + _conv(1)
    assert trim_history(history, max_turns=5)[0]["role"] == "user"


def test_trim_history_zero_turns():
    assert trim_history(_conv(3), max_turns=0) == []


def test_truncate():
    assert _truncate("abc", 10) == "abc"
    out = _truncate("x" * 100, 10)
    assert out.startswith("x" * 10) and "tronqué" in out


def test_history_to_contents_maps_roles():
    contents = _history_to_contents(_conv(1))
    assert [c.role for c in contents] == ["user", "model"]
    assert contents[1].parts[0].text == "a0"


def test_gemini_declarations_omit_empty_parameters():
    decls = to_gemini_declarations(PROPRIETAIRE_TOOLS)
    by_name = {d["name"]: d for d in decls}
    assert "parameters" not in by_name["count_storages"]
    assert by_name["get_accepted_products"]["parameters"]["properties"]["storage_name"]
    assert "input_schema" not in by_name["count_storages"]


def test_gemini_declarations_cover_all_tools():
    for tools in (PROPRIETAIRE_TOOLS, AGENT_TOOLS):
        assert [d["name"] for d in to_gemini_declarations(tools)] == [t["name"] for t in tools]


# --- Réessais et modèle de secours -------------------------------------------
def _server_error(code=503):
    from google.genai import errors

    cls = errors.ServerError if code >= 500 else errors.ClientError
    return cls(code, {"error": {"message": "high demand", "status": "UNAVAILABLE"}})


def _setup_fake(monkeypatch, behaviours):
    """behaviours : {modèle: [résultat ou exception, ...]} consommés dans l'ordre."""
    from app.ai import engine

    calls = []

    def fake_generate(model, contents, config):
        calls.append(model)
        item = behaviours[model].pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(engine._client.models, "generate_content", fake_generate)
    monkeypatch.setattr(engine.time, "sleep", lambda s: None)
    monkeypatch.setattr(engine.settings, "gemini_model", "main")
    monkeypatch.setattr(engine.settings, "gemini_fallback_models", "backup")
    monkeypatch.setattr(engine.settings, "gemini_retries", 2)
    return engine, calls


def test_generate_retries_then_succeeds(monkeypatch):
    engine, calls = _setup_fake(monkeypatch, {"main": [_server_error(), "OK"], "backup": []})
    assert engine._generate([], None) == "OK"
    assert calls == ["main", "main"]


def test_generate_falls_back_after_retries(monkeypatch):
    engine, calls = _setup_fake(
        monkeypatch, {"main": [_server_error()] * 3, "backup": ["FROM_BACKUP"]}
    )
    assert engine._generate([], None) == "FROM_BACKUP"
    assert calls == ["main", "main", "main", "backup"]


def test_generate_raises_when_everything_is_down(monkeypatch):
    from google.genai import errors

    engine, calls = _setup_fake(
        monkeypatch, {"main": [_server_error()] * 3, "backup": [_server_error()]}
    )
    with pytest.raises(errors.APIError):
        engine._generate([], None)
    assert calls == ["main", "main", "main", "backup"]


def test_generate_does_not_retry_permanent_errors(monkeypatch):
    from google.genai import errors

    engine, calls = _setup_fake(monkeypatch, {"main": [_server_error(400)], "backup": []})
    with pytest.raises(errors.ClientError):
        engine._generate([], None)
    assert calls == ["main"]


def test_generate_tries_fallback_models_in_order(monkeypatch):
    engine, calls = _setup_fake(
        monkeypatch,
        {"main": [_server_error()] * 3, "backup": [_server_error()], "backup2": ["OK2"]},
    )
    monkeypatch.setattr(engine.settings, "gemini_fallback_models", "backup, backup2")
    assert engine._generate([], None) == "OK2"
    assert calls == ["main", "main", "main", "backup", "backup2"]
