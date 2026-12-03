"""fish.audio voice: request shape, disk cache and the local fallback."""

from __future__ import annotations

import io
import json
import wave

import httpx

from openjarvis.core.registry import TTSRegistry
from openjarvis.speech.fish_tts import FishTTSBackend
from openjarvis.speech.tts import TTSBackend, TTSResult

SETTINGS = {"api_key": "k", "reference_id": "voz123", "model": "s1"}


def _wav() -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(44100)
        wf.writeframes(b"\x00\x00" * 4410)
    return buf.getvalue()


def _backend(tmp_path, handler) -> FishTTSBackend:
    b = FishTTSBackend(settings=dict(SETTINGS), cache=tmp_path)
    b._client = httpx.Client(transport=httpx.MockTransport(handler))
    return b


def test_request_and_cache(tmp_path):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, content=_wav())

    b = _backend(tmp_path, handler)
    assert b.health()
    first = b.synthesize("Pronto, abri a calculadora.")
    second = b.synthesize("Pronto, abri a calculadora.")
    assert len(calls) == 1  # the second time comes from the cache
    body = json.loads(calls[0].content)
    assert body["reference_id"] == "voz123" and body["format"] == "wav"
    assert calls[0].headers["authorization"] == "Bearer k"
    assert calls[0].headers["model"] == "s1"
    assert first.metadata["cached"] is False and second.metadata["cached"] is True
    assert abs(second.duration_seconds - 0.1) < 0.01


def test_falls_back_to_piper_when_offline(tmp_path, monkeypatch):
    class FakePiper(TTSBackend):
        backend_id = "piper"

        def synthesize(self, text, *, voice_id="", speed=1.0, output_format="wav"):
            return TTSResult(audio=b"local", format="wav", metadata={"backend": "piper"})

        def available_voices(self):
            return []

        def health(self):
            return True

    def offline(request):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(TTSRegistry, "get", classmethod(lambda cls, key: FakePiper))
    assert _backend(tmp_path, offline).synthesize("Olá.").audio == b"local"


def test_not_ready_without_key(tmp_path):
    b = FishTTSBackend(settings={"api_key": "", "reference_id": "", "model": "s1"}, cache=tmp_path)
    assert not b.health()


def test_voice_is_read_from_the_users_agent():
    from openjarvis.speech.fish_tts import agent_voice

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer k"
        if request.url.path == "/v1/agent/agents/ag1/versions":
            return httpx.Response(200, json={"versions": [{"version_number": 1, "is_live": False}, {"version_number": 2, "is_live": True}]})
        assert request.url.path == "/v1/agent/agents/ag1/versions/2"
        return httpx.Response(200, json={"config": {"voice": {"voice_id": "v9", "tts_model": "drama-3"}}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert agent_voice("k", "ag1", client=client) == {"reference_id": "v9", "model": "drama-3"}


def test_no_api_credit_switches_to_the_free_model(tmp_path):
    models = []

    def handler(request: httpx.Request) -> httpx.Response:
        models.append(request.headers["model"])
        if request.headers["model"] == "drama-3":
            return httpx.Response(402, json={"status": 402, "message": "Insufficient API credit"})
        return httpx.Response(200, content=_wav())

    b = FishTTSBackend(settings={"api_key": "k", "reference_id": "v", "model": "drama-3"}, cache=tmp_path)
    b._client = httpx.Client(transport=httpx.MockTransport(handler))
    assert b.synthesize("Olá.").metadata["backend"] == "fish"
    b.synthesize("Tudo bem?")
    assert models == ["drama-3", "s2.1-pro-free", "s2.1-pro-free"]
