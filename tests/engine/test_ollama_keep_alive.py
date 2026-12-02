"""JARVIS keeps the Ollama model loaded between messages."""

from __future__ import annotations

from openjarvis.engine.ollama import _apply_keep_alive


def test_default_keeps_model_for_thirty_minutes(monkeypatch):
    monkeypatch.delenv("JARVIS_KEEP_ALIVE", raising=False)
    payload: dict = {}
    _apply_keep_alive(payload, {})
    assert payload["keep_alive"] == "30m"


def test_environment_override_and_numeric_values(monkeypatch):
    monkeypatch.setenv("JARVIS_KEEP_ALIVE", "-1")
    payload: dict = {}
    _apply_keep_alive(payload, {})
    assert payload["keep_alive"] == -1


def test_request_value_wins(monkeypatch):
    monkeypatch.setenv("JARVIS_KEEP_ALIVE", "-1")
    payload: dict = {}
    _apply_keep_alive(payload, {"keep_alive": "5m"})
    assert payload["keep_alive"] == "5m"


def test_warm_up_loads_the_chat_context_size(monkeypatch):
    from unittest.mock import MagicMock

    from openjarvis.engine.ollama import OllamaEngine

    monkeypatch.delenv("JARVIS_NUM_CTX", raising=False)
    engine = OllamaEngine.__new__(OllamaEngine)
    engine._client = MagicMock()
    engine._client.post.return_value.status_code = 200
    assert engine.warm_up("qwen3.5:9b")
    body = engine._client.post.call_args.kwargs["json"]
    assert body["options"]["num_ctx"] == 16384
    assert body["keep_alive"] == "30m"
