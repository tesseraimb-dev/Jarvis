"""Tests for the JARVIS voice service flow (devices and backend faked)."""

from __future__ import annotations

import io
import json
import wave
from typing import Any, Dict, List, Optional

import numpy as np
import pytest

from openjarvis.voice import service as svc
from openjarvis.voice.service import (
    GREETING,
    SEARCHING_NOTICE,
    VOICE_HINT,
    BackendClient,
    ConversationContext,
    VoiceService,
    VoiceSettings,
    strip_wake_prefix,
    text_for_speech,
    wav_envelope,
)
from openjarvis.voice.wakeword import UtteranceDetector


def _wav(samples: np.ndarray, sr: int = 24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(samples.astype(np.int16).tobytes())
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def test_text_for_speech_strips_markdown_and_links():
    text = (
        "# Previsão\n\n**Amanhã**: 27 °C em *São Paulo*.\n"
        "- chuva à tarde\n1. leve um guarda-chuva\n"
        "Fonte: [Clima](https://example.org) https://x.y/z\n```py\nprint(1)\n```"
    )
    assert text_for_speech(text) == (
        "Previsão Amanhã: 27 °C em São Paulo. chuva à tarde leve um guarda-chuva"
        " Fonte: Clima"
    )


def test_text_for_speech_drops_thinking_and_trims_at_a_sentence():
    assert text_for_speech("<think>hmm</think>Pronto.") == "Pronto."
    long = "Frase um. " * 200
    spoken = text_for_speech(long, limit=100)
    assert len(spoken) <= 100
    assert spoken.endswith(".")


def test_wav_envelope_is_normalized():
    quiet = np.full(1200, 1000, dtype=np.int16)
    loud = np.full(1200, 8000, dtype=np.int16)
    env = wav_envelope(_wav(np.concatenate([quiet, loud])))
    assert env == [0.125, 1.0]
    assert wav_envelope(b"not audio") == []


def test_strip_wake_prefix():
    assert strip_wake_prefix("Jarvis, abra o Safari") == "abra o Safari"
    assert strip_wake_prefix("abra o Safari") == "abra o Safari"


def test_voice_settings_from_dict():
    s = VoiceSettings.from_dict(
        {"listening_enabled": False, "sensitivity": "9", "speak_replies": 0}
    )
    assert s == VoiceSettings(
        listening_enabled=False, sensitivity=1.0, speak_replies=False
    )
    assert VoiceSettings.from_dict(None) == VoiceSettings()


def test_conversation_context_expires_and_caps():
    now = [0.0]
    ctx = ConversationContext(ttl=60, max_turns=2, clock=lambda: now[0])
    for i in range(3):
        ctx.add(f"q{i}", f"a{i}")
    assert [m["content"] for m in ctx.messages()] == ["q1", "a1", "q2", "a2"]
    now[0] = 120
    assert ctx.messages() == []


# ---------------------------------------------------------------------------
# Backend client: streaming chat parsing
# ---------------------------------------------------------------------------


def _sse(*blocks: str) -> bytes:
    return "".join(blocks).encode()


def test_backend_chat_collects_text_and_flags_search():
    httpx = pytest.importorskip("httpx")
    body = _sse(
        "event: agent_turn_start\ndata: {}\n\n",
        'event: tool_call_start\ndata: {"tool": "web_search"}\n\n',
        'event: tool_call_end\ndata: {"tool": "web_search", "success": true}\n\n',
        'data: {"choices":[{"delta":{"content":"Amanhã "}}]}\n\n',
        'data: {"choices":[{"delta":{"content":"faz sol."},'
        '"finish_reason":"stop"}]}\n\n',
        "data: [DONE]\n\n",
    )
    seen: Dict[str, Any] = {}

    def handler(request):
        seen["payload"] = json.loads(request.content)
        return httpx.Response(
            200, content=body, headers={"content-type": "text/event-stream"}
        )

    client = BackendClient("http://jarvis.test")
    client._client = httpx.Client(
        base_url="http://jarvis.test", transport=httpx.MockTransport(handler)
    )
    searches: List[int] = []
    reply = client.chat(
        "qwen3.5:9b",
        [{"role": "user", "content": "tempo?"}],
        on_search=lambda: searches.append(1),
    )
    assert reply == "Amanhã faz sol."
    assert searches == [1]
    assert seen["payload"]["model"] == "qwen3.5:9b"
    assert seen["payload"]["stream"] is True


def test_backend_heartbeat_returns_settings_or_none():
    httpx = pytest.importorskip("httpx")

    def ok(request):
        return httpx.Response(
            200, json={"config": {"listening_enabled": False, "sensitivity": 0.3}}
        )

    client = BackendClient("http://jarvis.test")
    client._client = httpx.Client(
        base_url="http://jarvis.test", transport=httpx.MockTransport(ok)
    )
    assert client.heartbeat({}) == VoiceSettings(
        listening_enabled=False, sensitivity=0.3
    )

    def down(request):
        raise httpx.ConnectError("refused")

    client._client = httpx.Client(
        base_url="http://jarvis.test", transport=httpx.MockTransport(down)
    )
    assert client.heartbeat({}) is None


# ---------------------------------------------------------------------------
# One interaction, end to end, with fakes
# ---------------------------------------------------------------------------


class FakeClient:
    def __init__(
        self, reply: str = "Amanhã faz 27 graus.", search: bool = False
    ) -> None:
        self.reports: List[Dict[str, Any]] = []
        self.synth: List[str] = []
        self.chats: List[List[Dict[str, str]]] = []
        self.reply = reply
        self.search = search

    def report(self, state: str, **fields: Any) -> None:
        self.reports.append({"state": state, **fields})

    def synthesize(self, text: str) -> Optional[bytes]:
        self.synth.append(text)
        return _wav(np.full(2400, 3000, dtype=np.int16))

    def model(self) -> str:
        return "qwen3.5:9b"

    def chat(self, model, messages, on_search=None):
        self.chats.append(messages)
        if self.search and on_search:
            on_search()
        return self.reply


class FakeSpeaker:
    def __init__(self) -> None:
        self.played: List[bytes] = []
        self.chimes = 0
        self.errors = 0

    def play_wav(self, wav: bytes) -> None:
        self.played.append(wav)

    def chime(self) -> None:
        self.chimes += 1

    def error_sound(self) -> None:
        self.errors += 1

    def stop(self) -> None:
        pass


@pytest.fixture
def service(monkeypatch):
    s = VoiceService("http://jarvis.test")
    s.client = FakeClient()
    s.speaker = FakeSpeaker()
    s._server_ok = True
    # Single-exchange tests; the conversation tests turn it back on.
    s.settings.follow_up = False
    monkeypatch.setattr(svc.threading, "Thread", _InlineThread)
    return s


class _InlineThread:
    """Run 'background' announcements inline so tests are deterministic."""

    def __init__(self, target=None, args=(), **_kw):
        self._target, self._args = target, args

    def start(self):
        self._target(*self._args)


def _states(client: FakeClient) -> List[str]:
    return [r["state"] for r in client.reports]


def test_wake_word_with_command_answers_directly(service):
    service._interaction("qual a previsão do tempo?", UtteranceDetector())
    client = service.client
    assert service.speaker.chimes == 1
    assert GREETING not in client.synth  # the command came with the wake word
    assert _states(client) == ["listening", "thinking", "speaking", "standby"]
    sent = client.chats[0][-1]["content"]
    assert sent.startswith("qual a previsão do tempo?")
    assert sent.endswith(VOICE_HINT)
    assert client.reports[1]["transcript"] == "qual a previsão do tempo?"
    speaking = client.reports[2]
    assert speaking["response"] == "Amanhã faz 27 graus."
    assert speaking["envelope"]
    assert client.reports[-1]["response"] == "Amanhã faz 27 graus."
    # context keeps the turn exactly as sent, so the next request extends the
    # prompt the model already processed
    assert service.context.messages()[0]["content"] == sent


def test_wake_word_alone_listens_at_once(service, monkeypatch):
    monkeypatch.setattr(service, "_capture_command", lambda noise, wait=7.0: "que horas são?")
    service._interaction("", UtteranceDetector())
    client = service.client
    # No spoken greeting: the chime, then straight to listening.
    assert GREETING not in client.synth
    assert _states(client)[:2] == ["listening", "listening"]
    assert client.chats[0][-1]["content"].startswith("que horas são?")


def test_silence_after_greeting_returns_to_standby(service, monkeypatch):
    monkeypatch.setattr(service, "_capture_command", lambda noise, wait=7.0: "")
    service._interaction("", UtteranceDetector())
    assert service.client.chats == []
    assert _states(service.client)[-1] == "standby"


def test_search_is_announced(service):
    service.client.search = True
    service._interaction("pesquise o dólar hoje", UtteranceDetector())
    assert SEARCHING_NOTICE in service.client.synth


def test_muted_replies_are_not_spoken(service):
    service.settings = VoiceSettings(speak_replies=False)
    service._interaction("oi", UtteranceDetector())
    assert service.client.synth == []
    assert _states(service.client) == ["listening", "thinking", "standby"]


def test_offline_server_plays_error_sound(service):
    service._server_ok = False
    service._interaction("oi", UtteranceDetector())
    assert service.speaker.errors == 1
    assert service.client.chats == []
    assert _states(service.client) == ["listening", "standby"]


def test_instance_lock_is_exclusive(tmp_path):
    first = svc.InstanceLock(tmp_path / "voice.lock")
    second = svc.InstanceLock(tmp_path / "voice.lock")
    assert first.acquire()
    assert not second.acquire()
    first.release()
    assert second.acquire()
    second.release()


def test_speech_chunks_start_short_and_keep_all_text():
    from openjarvis.voice.service import speech_chunks

    text = (
        "Claro. Hoje você tem três compromissos. O primeiro é às nove horas, "
        "com a equipe de vendas. O segundo é o almoço com o João, ao meio-dia. "
        "O último é uma ligação às dezesseis horas."
    )
    chunks = speech_chunks(text)
    assert len(chunks) >= 2
    assert len(chunks[0]) <= 80
    assert " ".join(chunks) == text
    assert speech_chunks("") == []
    assert speech_chunks("Pronto.") == ["Pronto."]


@pytest.mark.parametrize(
    ("said", "kind", "rest"),
    [
        ("", "silence", ""),
        ("Não.", "no", ""),
        ("não, obrigado", "no", ""),
        ("Só isso.", "no", ""),
        ("Sim.", "yes", ""),
        ("sim, abra o Chrome", "yes", "abra o Chrome"),
        ("para a música", "request", "para a música"),
        ("e amanhã?", "request", "e amanhã?"),
        ("Jarvis, que horas são?", "request", "que horas são?"),
    ],
)
def test_classify_follow_up(said, kind, rest):
    from openjarvis.voice.service import classify_follow_up

    assert classify_follow_up(said) == (kind, rest)


def test_conversation_continues_until_no(service, monkeypatch):
    import openjarvis.voice.service as svc

    service.settings.follow_up = True
    monkeypatch.setattr(svc, "FOLLOW_UP_PAUSE_SECONDS", 0)
    answers = iter(["abra o Chrome", "não"])
    monkeypatch.setattr(service, "_capture_command", lambda noise, wait=7.0: next(answers))
    service._interaction("que horas são?", UtteranceDetector())
    client = service.client
    assert [c[-1]["content"].split("\n")[0] for c in client.chats] == ["que horas são?", "abra o Chrome"]
    assert client.synth.count(svc.FOLLOW_UP_QUESTION) == 2
    assert svc.FOLLOW_UP_GOODBYE in client.synth
    # The second request carries the first exchange (a real conversation).
    assert len(client.chats[1]) == 3
    assert _states(client)[-1] == "standby"


def test_silence_after_the_question_ends_quietly(service, monkeypatch):
    import openjarvis.voice.service as svc

    service.settings.follow_up = True
    monkeypatch.setattr(svc, "FOLLOW_UP_PAUSE_SECONDS", 0)
    monkeypatch.setattr(service, "_capture_command", lambda noise, wait=7.0: "")
    service._interaction("que horas são?", UtteranceDetector())
    assert len(service.client.chats) == 1
    assert svc.FOLLOW_UP_GOODBYE not in service.client.synth


def test_yes_then_request(service, monkeypatch):
    import openjarvis.voice.service as svc

    service.settings.follow_up = True
    monkeypatch.setattr(svc, "FOLLOW_UP_PAUSE_SECONDS", 0)
    answers = iter(["sim", "toca uma música", ""])
    monkeypatch.setattr(service, "_capture_command", lambda noise, wait=7.0: next(answers))
    service._interaction("bom dia", UtteranceDetector())
    assert svc.FOLLOW_UP_GO_AHEAD in service.client.synth
    assert service.client.chats[1][-1]["content"].startswith("toca uma música")


@pytest.mark.parametrize(
    ("text", "confidence", "unclear"),
    [
        ("Jokes.", 0.9, True),
        ("vegador.", 0.9, True),
        ("Não.", 0.9, False),
        ("Chega.", 0.9, False),
        ("abra o navegador", 0.9, False),
        ("abra o navegador", 0.3, True),
        ("", 0.1, False),
    ],
)
def test_unclear_command(text, confidence, unclear):
    from openjarvis.voice.service import unclear_command

    assert unclear_command(text, confidence) is unclear


@pytest.mark.parametrize(
    ("said", "left"),
    [
        ("Olá, Jarvis.", ""),
        ("Ola Jarvis.", ""),
        ("Jarvis, que horas são?", "que horas são?"),
        ("Obrigado, Jarvis.", "Obrigado"),
        ("abra o Chrome", "abra o Chrome"),
    ],
)
def test_strip_wake_prefix(said, left):
    from openjarvis.voice.service import strip_wake_prefix

    assert strip_wake_prefix(said) == left


def test_unclear_follow_up_asks_to_repeat(service, monkeypatch):
    import openjarvis.voice.service as svc

    service.settings.follow_up = True
    monkeypatch.setattr(svc, "FOLLOW_UP_PAUSE_SECONDS", 0)
    answers = iter(["Jokes.", "não"])
    monkeypatch.setattr(service, "_capture_command", lambda noise, wait=7.0: next(answers))
    service._interaction("que horas são?", UtteranceDetector())
    # "Jokes." is not sent to the model: JARVIS asks again, then "não" ends.
    assert len(service.client.chats) == 1
    assert svc.NOT_HEARD in service.client.synth
    assert svc.FOLLOW_UP_GOODBYE in service.client.synth


def test_unclear_twice_stops_without_guessing(service, monkeypatch):
    import openjarvis.voice.service as svc

    service.settings.follow_up = True
    monkeypatch.setattr(svc, "FOLLOW_UP_PAUSE_SECONDS", 0)
    answers = iter(["Jokes.", "vegador."])
    monkeypatch.setattr(service, "_capture_command", lambda noise, wait=7.0: next(answers))
    service._interaction("que horas são?", UtteranceDetector())
    assert len(service.client.chats) == 1
    assert service.client.synth.count(svc.NOT_HEARD) == 1


def test_one_breath_fragment_is_asked_again(service, monkeypatch):
    import openjarvis.voice.service as svc

    monkeypatch.setattr(service, "_capture_command", lambda noise, wait=7.0: "abra o navegador")
    service._interaction("vegador.", UtteranceDetector())
    assert svc.NOT_HEARD in service.client.synth
    assert service.client.chats[0][-1]["content"].startswith("abra o navegador")


def test_whisper_prompt_includes_my_sites(monkeypatch, tmp_path):
    import json

    from openjarvis.tools import mac_control
    from openjarvis.voice.service import WHISPER_PROMPT, whisper_prompt

    path = tmp_path / "sites.json"
    path.write_text(json.dumps({"tessera": "https://tessera.imb.br/"}), encoding="utf-8")
    monkeypatch.setattr(mac_control, "sites_path", lambda: path)
    prompt = whisper_prompt()
    assert prompt.startswith(WHISPER_PROMPT)
    assert "tessera.imb.br." in prompt


class _FakeTranscriber:
    def __init__(self, probe_text, full_text):
        self.probe_text, self.full_text, self.calls = probe_text, full_text, []

    def probe(self, wav):
        self.calls.append("probe")
        return self.probe_text

    def transcribe(self, wav):
        self.calls.append("full")
        return self.full_text


def _service_with(transcriber):
    import numpy as np

    from openjarvis.voice.service import VoiceService

    service = VoiceService.__new__(VoiceService)
    service.transcriber = transcriber
    return service, np.zeros(16000 * 3, dtype=np.int16)


def test_sound_without_wake_word_only_runs_the_cheap_probe():
    t = _FakeTranscriber("Se tiver alguma coisa na ca...", "unused")
    service, audio = _service_with(t)
    assert service._wake_transcript(audio) == "Se tiver alguma coisa na ca..."
    assert t.calls == ["probe"]


def test_wake_word_is_confirmed_by_the_full_model():
    t = _FakeTranscriber("Jarvis, quais são os meus.", "Jarvis, quais são os meus compromissos?")
    service, audio = _service_with(t)
    assert service._wake_transcript(audio) == "Jarvis, quais são os meus compromissos?"
    assert t.calls == ["probe", "full"]
