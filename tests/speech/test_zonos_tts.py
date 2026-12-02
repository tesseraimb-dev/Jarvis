"""Cloned voice through a local ZONOS3 server, with a Kokoro fallback."""

from __future__ import annotations

import io
import wave

import httpx

from openjarvis.core.registry import TTSRegistry
from openjarvis.speech.tts import TTSBackend, TTSResult
from openjarvis.speech.zonos_tts import ZonosTTSBackend


def _wav() -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(44100)
        wf.writeframes(b"\x00\x00" * 4410)
    return buf.getvalue()


def _backend(handler) -> ZonosTTSBackend:
    backend = ZonosTTSBackend(base_url="http://zonos")
    backend._client = httpx.Client(base_url="http://zonos", transport=httpx.MockTransport(handler))
    return backend


def test_speaks_with_the_cloned_voice_in_portuguese():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v2/speakers":
            return httpx.Response(200, json={"speakers": [{"id": "jarvis"}, {"id": "AmericanMale"}]})
        import json

        seen.update(json.loads(request.content))
        return httpx.Response(200, content=_wav())

    backend = _backend(handler)
    assert backend.health()
    result = backend.synthesize("Bom dia.", voice_id="pm_alex")
    assert result.metadata["backend"] == "zonos"
    assert seen["speaker_embedding_id"] == "jarvis"
    assert seen["language"] == "pt_br"
    assert abs(result.duration_seconds - 0.1) < 0.01


def test_falls_back_to_kokoro_when_the_server_is_down(monkeypatch):
    class FakeKokoro(TTSBackend):
        backend_id = "kokoro"

        def synthesize(self, text, *, voice_id="", speed=1.0, output_format="wav"):
            return TTSResult(audio=b"kokoro", format="wav", voice_id=voice_id, metadata={"backend": "kokoro"})

        def available_voices(self):
            return ["pm_alex"]

        def health(self):
            return True

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    monkeypatch.setattr(TTSRegistry, "get", classmethod(lambda cls, key: FakeKokoro))
    backend = _backend(handler)
    result = backend.synthesize("Olá.")
    assert result.audio == b"kokoro"
    assert result.voice_id == "pm_alex"
