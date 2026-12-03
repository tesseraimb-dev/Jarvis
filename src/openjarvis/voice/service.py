"""JARVIS voice service: wake word, spoken command, spoken reply.

Runs on its own, independent of any window::

    jarvis voice run

Flow for one interaction:

1. Passive listening: the microphone feeds :class:`UtteranceDetector`; only
   short bursts of speech are transcribed (locally) and checked for "Jarvis".
2. On the wake word the core lights up (``listening``), a short system sound
   plays and JARVIS says "À disposição." — unless a command already followed
   the wake word ("Jarvis, que horas são?").
3. The command is recorded until silence and transcribed locally.
4. It goes to the existing backend (``/v1/chat/completions``) with the
   configured model; the presence hub shows thinking/searching from the real
   tool events. When a search starts, JARVIS says so.
5. The reply is synthesized by the backend's TTS (Kokoro, pt-BR voice), played
   while its loudness envelope drives the core, and the service returns to
   standby.

States are reported to ``/v1/jarvis/state``; a heartbeat to
``/v1/jarvis/voice/heartbeat`` returns the user's settings (mute,
sensitivity, spoken replies), so the toggle in the interface takes effect
within seconds.
"""

from __future__ import annotations

import io
import json
import logging
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional

import numpy as np

from openjarvis.voice.wakeword import (
    DetectorSettings,
    UtteranceDetector,
    match_wake_word,
    pcm_to_wav,
)

logger = logging.getLogger("openjarvis.voice")

SAMPLE_RATE = 16000
FRAME_MS = 30
FRAME_SAMPLES = SAMPLE_RATE * FRAME_MS // 1000

GREETING = "À disposição."
SEARCHING_NOTICE = "Um momento, estou pesquisando."
NOT_UNDERSTOOD = "Desculpe, não entendi."
BACKEND_DOWN = "Não consigo falar com o servidor agora."

# Appended to the spoken command so the configured model answers in a way that
# works out loud. The user's own system prompt (language, persona) is untouched.
VOICE_HINT = (
    "\n\n[Pedido feito por voz ao JARVIS. Responda em português do Brasil, de forma"
    " objetiva e natural para ser falada (até 4 frases, sem markdown, sem listas,"
    " sem links). Se fizer uma pesquisa ou tarefa, diga claramente o resultado e"
    " confirme quando terminar.]"
)

CONTEXT_TTL_SECONDS = 600
MAX_CONTEXT_TURNS = 10
MAX_SPOKEN_CHARS = 900
# After handing "Jarvis" to the voice agent, stay quiet this long while the
# app opens the conversation (the heartbeat then reports it as active).
AGENT_HOLD_SECONDS = 15.0
# Seconds at the start of each utterance checked for the wake word.
WAKE_PROBE_SECONDS = 1.8

MAC_CHIME = "/System/Library/Sounds/Tink.aiff"
MAC_ERROR_SOUND = "/System/Library/Sounds/Basso.aiff"


# ---------------------------------------------------------------------------
# Text and audio helpers (pure, unit-tested)
# ---------------------------------------------------------------------------


def text_for_speech(text: str, limit: int = MAX_SPOKEN_CHARS) -> str:
    """Strip markdown, code and links so the reply reads well out loud."""
    t = re.sub(r"```.*?```", " ", text, flags=re.S)
    t = re.sub(r"<think>.*?</think>", " ", t, flags=re.S | re.I)
    t = re.sub(r"`([^`]*)`", r"\1", t)
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"^\s{0,3}#{1,6}\s*", "", t, flags=re.M)
    t = re.sub(r"^\s*[-*+•]\s+", "", t, flags=re.M)
    t = re.sub(r"^\s*\d+[.)]\s+", "", t, flags=re.M)
    t = re.sub(r"[*_~]{1,3}", "", t)
    t = re.sub(r"\|", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) <= limit:
        return t
    cut = t[:limit]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return (cut[: end + 1] if end > limit * 0.5 else cut.rstrip() + "…").strip()


def speech_chunks(text: str, target: int = 160) -> List[str]:
    """Split ``text`` into sentence groups of about ``target`` characters,
    the first one short so speech starts quickly."""
    sentences = [part.strip() for part in re.split(r"(?<=[.!?…;:])\s+", text or "") if part.strip()]
    chunks: List[str] = []
    current = ""
    for sentence in sentences:
        limit = 80 if not chunks else target
        if current and len(current) + 1 + len(sentence) > limit:
            chunks.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        chunks.append(current)
    return chunks


def wav_envelope(wav: bytes, step_seconds: float = 0.05) -> List[float]:
    """Normalized RMS loudness per window of a WAV file (for the core pulse)."""
    samples: Optional[np.ndarray] = None
    sr = 0
    try:
        import wave

        with wave.open(io.BytesIO(wav)) as wf:
            if wf.getsampwidth() == 2:
                sr = wf.getframerate()
                raw = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16)
                samples = raw[:: wf.getnchannels()].astype(np.float32) / 32768.0
    except Exception:  # noqa: BLE001 - not plain PCM; try soundfile below
        samples = None
    if samples is None:
        try:
            import soundfile as sf

            data, sr = sf.read(io.BytesIO(wav), dtype="float32", always_2d=True)
            samples = data[:, 0]
        except Exception:  # noqa: BLE001 - best effort, the pulse just stays flat
            return []
    step = max(1, int(sr * step_seconds))
    count = int(np.ceil(len(samples) / step))
    if count == 0:
        return []
    padded = np.zeros(count * step, dtype=np.float32)
    padded[: len(samples)] = samples
    rms = np.sqrt(np.mean(padded.reshape(count, step) ** 2, axis=1))
    peak = float(rms.max()) or 1.0
    return [round(float(v) / peak, 3) for v in rms]


def strip_wake_prefix(text: str) -> str:
    """Drop a repeated wake word at the start of a command."""
    match = match_wake_word(text, strict=True)
    if match.matched and match.command:
        return match.command
    return text.strip()


# ---------------------------------------------------------------------------
# Configuration and conversation context
# ---------------------------------------------------------------------------


@dataclass
class VoiceSettings:
    listening_enabled: bool = True
    sensitivity: float = 0.5
    speak_replies: bool = True
    # fish.audio voice agent: "Jarvis" opens a conversation with it, and the
    # local listener stays quiet while that conversation is open.
    agent_mode: bool = False
    agent_active: bool = False

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "VoiceSettings":
        data = data or {}
        try:
            sensitivity = min(1.0, max(0.0, float(data.get("sensitivity", 0.5))))
        except (TypeError, ValueError):
            sensitivity = 0.5
        return cls(
            listening_enabled=bool(data.get("listening_enabled", True)),
            sensitivity=sensitivity,
            speak_replies=bool(data.get("speak_replies", True)),
            agent_mode=bool(data.get("agent_mode", False)),
            agent_active=bool(data.get("agent_active", False)),
        )


@dataclass
class ConversationContext:
    """Rolling voice conversation, forgotten after a pause."""

    ttl: float = CONTEXT_TTL_SECONDS
    max_turns: int = MAX_CONTEXT_TURNS
    clock: Callable[[], float] = time.monotonic
    turns: Deque[Dict[str, str]] = field(default_factory=deque)
    last: float = 0.0

    def messages(self) -> List[Dict[str, str]]:
        if self.turns and self.clock() - self.last > self.ttl:
            self.turns.clear()
        return list(self.turns)

    def add(self, user: str, assistant: str) -> None:
        self.turns.append({"role": "user", "content": user})
        self.turns.append({"role": "assistant", "content": assistant})
        while len(self.turns) > self.max_turns * 2:
            self.turns.popleft()
        self.last = self.clock()


# ---------------------------------------------------------------------------
# Backend client
# ---------------------------------------------------------------------------


SEARCH_TOOLS = frozenset(
    {
        "web_search",
        "http_request",
        "knowledge_search",
        "knowledge_sql",
        "memory_search",
        "memory_retrieve",
        "retrieval",
        "browser_navigate",
        "browser_extract",
    }
)


class BackendClient:
    """Talks to the local JARVIS server (presence hub, chat, TTS)."""

    def __init__(self, base_url: str, api_key: str = "", timeout: float = 10.0) -> None:
        import httpx

        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"), headers=headers, timeout=timeout
        )
        self._httpx = httpx

    def close(self) -> None:
        self._client.close()

    def report(self, state: str, **fields: Any) -> None:
        body = {"state": state, **{k: v for k, v in fields.items() if v is not None}}
        try:
            self._client.post("/v1/jarvis/state", json=body)
        except self._httpx.HTTPError as exc:
            logger.debug("state report failed: %s", exc)

    def heartbeat(self, info: Dict[str, Any]) -> Optional[VoiceSettings]:
        try:
            resp = self._client.post("/v1/jarvis/voice/heartbeat", json=info)
            resp.raise_for_status()
            body = resp.json()
            config = dict(body.get("config") or {})
            config["agent_mode"] = body.get("agent_mode", False)
            config["agent_active"] = body.get("agent_active", False)
            return VoiceSettings.from_dict(config)
        except (self._httpx.HTTPError, ValueError) as exc:
            logger.debug("heartbeat failed: %s", exc)
            return None

    def request_agent(self, text: str = "") -> bool:
        """Ask the app to open a conversation with the fish.audio agent."""
        try:
            resp = self._client.post("/v1/jarvis/agent/request", json={"text": text})
            resp.raise_for_status()
            return True
        except self._httpx.HTTPError as exc:
            logger.warning("Não consegui chamar o agente: %s", exc)
            return False

    def model(self) -> str:
        resp = self._client.get("/v1/jarvis/status")
        resp.raise_for_status()
        return str(resp.json().get("model") or "")

    def synthesize(self, text: str) -> Optional[bytes]:
        try:
            resp = self._client.post(
                "/v1/speech/synthesize", json={"text": text}, timeout=120.0
            )
            resp.raise_for_status()
            return resp.content
        except self._httpx.HTTPError as exc:
            logger.warning("speech synthesis failed: %s", exc)
            return None

    def chat(
        self,
        model: str,
        messages: List[Dict[str, str]],
        on_search: Optional[Callable[[], None]] = None,
    ) -> str:
        """Stream one reply; call ``on_search`` once when a search tool starts."""
        payload = {"model": model, "messages": messages, "stream": True}
        reply: List[str] = []
        notified = False
        with self._client.stream(
            "POST", "/v1/chat/completions", json=payload, timeout=None
        ) as resp:
            resp.raise_for_status()
            event = ""
            for line in resp.iter_lines():
                if line.startswith("event: "):
                    event = line[7:].strip()
                    continue
                if not line.startswith("data: "):
                    if not line.strip():
                        event = ""
                    continue
                data = line[6:]
                if data == "[DONE]":
                    break
                if event == "tool_call_start":
                    try:
                        tool = str(json.loads(data).get("tool") or "")
                    except ValueError:
                        tool = ""
                    if not notified and (
                        tool in SEARCH_TOOLS or tool.startswith("browser_")
                    ):
                        notified = True
                        if on_search:
                            on_search()
                elif not event:
                    try:
                        choice = json.loads(data)["choices"][0]
                    except (ValueError, KeyError, IndexError, TypeError):
                        continue
                    piece = (choice.get("delta") or {}).get("content")
                    if piece:
                        reply.append(piece)
                    if choice.get("finish_reason") == "stop":
                        break
                event = ""
        return "".join(reply).strip()


# ---------------------------------------------------------------------------
# Audio I/O
# ---------------------------------------------------------------------------


class Microphone:
    """Default input device as a queue of int16 frames."""

    def __init__(self) -> None:
        self._stream = None
        self._queue: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=400)
        self.device_name = ""
        self.error: Optional[str] = None

    @property
    def is_open(self) -> bool:
        return self._stream is not None

    def open(self) -> None:
        import sounddevice as sd

        def _callback(indata, frames, time_info, status):  # noqa: ANN001
            if status and status.input_overflow:
                logger.debug("input overflow")
            try:
                self._queue.put_nowait(
                    np.frombuffer(bytes(indata), dtype=np.int16).copy()
                )
            except queue.Full:
                pass  # the consumer is busy (transcribing); drop old audio

        self._stream = sd.RawInputStream(
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="int16",
            blocksize=FRAME_SAMPLES,
            callback=_callback,
        )
        self._stream.start()
        try:
            info = sd.query_devices(kind="input")
            self.device_name = str(info.get("name", ""))
        except Exception:  # noqa: BLE001
            self.device_name = ""
        self.error = None

    def close(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:  # noqa: BLE001
                pass
        self.flush()

    def read(self, timeout: float = 0.5) -> Optional[np.ndarray]:
        try:
            return self._queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def flush(self) -> None:
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                return


class Speaker:
    """Plays WAV bytes and system sounds; playback can be interrupted."""

    def __init__(self) -> None:
        self._afplay = shutil.which("afplay") if sys.platform == "darwin" else None
        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()

    def play_file(self, path: str, wait: bool = True) -> None:
        if not os.path.exists(path):
            return
        if self._afplay:
            proc = subprocess.Popen(
                [self._afplay, path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            with self._lock:
                self._proc = proc
            if wait:
                proc.wait()
        else:
            from openjarvis.speech.voice_io import play_audio_file

            play_audio_file(path)

    def play_wav(self, wav: bytes) -> None:
        if self._afplay:
            fd, path = tempfile.mkstemp(suffix=".wav", prefix="jarvis-")
            try:
                with os.fdopen(fd, "wb") as fh:
                    fh.write(wav)
                self.play_file(path)
            finally:
                try:
                    os.unlink(path)
                except OSError:
                    pass
        else:
            from openjarvis.speech.voice_io import play_wav

            play_wav(wav)

    def stop(self) -> None:
        with self._lock:
            proc, self._proc = self._proc, None
        if proc and proc.poll() is None:
            proc.terminate()

    def chime(self) -> None:
        self.play_file(MAC_CHIME, wait=False)

    def error_sound(self) -> None:
        self.play_file(MAC_ERROR_SOUND, wait=False)


class Transcriber:
    """Local Whisper transcription (faster-whisper)."""

    def __init__(self, model_size: str = "base", language: str = "pt") -> None:
        from openjarvis.speech.faster_whisper import FasterWhisperBackend

        self.model_size = model_size
        self.language = language or None
        self._backend = FasterWhisperBackend(
            model_size=model_size, device="auto", compute_type="int8", cpu_threads=2
        )

    def warm_up(self) -> None:
        # A faint noise instead of digital silence, which makes Whisper's
        # feature extractor divide by zero (harmless, but noisy in the log).
        rng = np.random.default_rng(0)
        noise = (rng.standard_normal(SAMPLE_RATE // 2) * 30).astype(np.int16)
        self.transcribe(pcm_to_wav(noise))

    def transcribe(self, wav: bytes) -> str:
        result = self._backend.transcribe(
            wav, format="wav", language=self.language, hotwords="Jarvis", beam_size=1
        )
        return (result.text or "").strip()


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class InstanceLock:
    """Single running voice service per user (advisory file lock)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._fh = None

    def acquire(self) -> bool:
        import fcntl

        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.path, "a+")
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return False
        fh.seek(0)
        fh.truncate()
        fh.write(str(os.getpid()))
        fh.flush()
        self._fh = fh
        return True

    def release(self) -> None:
        if self._fh is not None:
            try:
                import fcntl

                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
            finally:
                self._fh.close()
                self._fh = None


class VoiceService:
    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8000",
        *,
        api_key: str = "",
        stt_model: str = "base",
        language: str = "pt",
        cache_dir: Optional[Path] = None,
    ) -> None:
        self.base_url = base_url
        self.api_key = api_key
        self.stt_model = stt_model
        self.language = language
        self.cache_dir = cache_dir
        self.settings = VoiceSettings()
        self.context = ConversationContext()
        self._stop = threading.Event()
        self._server_ok = False
        self._last_activation = 0.0
        self._agent_hold_until = 0.0
        self.mic = Microphone()
        self.speaker = Speaker()
        self.client: Optional[BackendClient] = None
        self.transcriber: Optional[Transcriber] = None
        self._greeting: Optional[bytes] = None

    # -- lifecycle -------------------------------------------------------------

    def stop(self, *_args: Any) -> None:
        self._stop.set()

    def _heartbeat_loop(self) -> None:
        while not self._stop.is_set():
            info = {
                "listening": self.mic.is_open and self.settings.listening_enabled,
                "muted": not self.settings.listening_enabled,
                "wake_word": "jarvis",
                "stt_model": self.stt_model,
                "device": self.mic.device_name,
                "detail": self.mic.error or "",
                "pid": os.getpid(),
            }
            settings = self.client.heartbeat(info) if self.client else None
            self._server_ok = settings is not None
            if settings is not None:
                self.settings = settings
            self._stop.wait(4.0)

    def _greeting_audio(self) -> Optional[bytes]:
        if self._greeting:
            return self._greeting
        cache = (self.cache_dir / "a_disposicao.wav") if self.cache_dir else None
        if cache and cache.exists():
            self._greeting = cache.read_bytes()
            return self._greeting
        audio = self.client.synthesize(GREETING) if self.client else None
        if audio:
            self._greeting = audio
            if cache:
                try:
                    cache.parent.mkdir(parents=True, exist_ok=True)
                    cache.write_bytes(audio)
                except OSError:
                    pass
        return audio

    def run(self) -> int:
        # Background service: lower priority so transcriptions never compete
        # with the app, the model or whatever the user is doing.
        try:
            os.nice(10)
        except (AttributeError, OSError):
            pass
        signal.signal(signal.SIGTERM, self.stop)
        signal.signal(signal.SIGINT, self.stop)
        self.client = BackendClient(self.base_url, self.api_key)
        logger.info(
            "Carregando o reconhecimento de voz local (Whisper %s)...", self.stt_model
        )
        self.transcriber = Transcriber(self.stt_model, self.language)
        try:
            self.transcriber.warm_up()
        except Exception as exc:  # noqa: BLE001
            logger.error("Não foi possível carregar o Whisper: %s", exc)
            self.client.report(
                "error", message=f"Reconhecimento de voz indisponível: {exc}"
            )
            return 1
        heartbeat = threading.Thread(
            target=self._heartbeat_loop, name="jarvis-heartbeat", daemon=True
        )
        heartbeat.start()
        threading.Thread(
            target=self._greeting_audio, name="jarvis-greeting", daemon=True
        ).start()
        logger.info('JARVIS ouvindo. Diga "Jarvis" para começar.')
        try:
            self._listen_loop()
        finally:
            self.mic.close()
            self.speaker.stop()
            if self.client:
                self.client.report("standby")
                self.client.close()
        return 0

    # -- passive listening --------------------------------------------------------

    def _ensure_mic(self, backoff: List[float]) -> bool:
        if self.mic.is_open:
            return True
        try:
            self.mic.open()
            backoff[0] = 1.0
            logger.info("Microfone: %s", self.mic.device_name or "padrão")
            return True
        except Exception as exc:  # noqa: BLE001
            self.mic.error = f"Microfone indisponível: {exc}"
            logger.warning("%s (nova tentativa em %.0fs)", self.mic.error, backoff[0])
            if self.client:
                self.client.report("error", message=self.mic.error)
            self._stop.wait(backoff[0])
            backoff[0] = min(30.0, backoff[0] * 2)
            return False

    def _listen_loop(self) -> None:
        detector = UtteranceDetector(
            DetectorSettings(sample_rate=SAMPLE_RATE, frame_ms=FRAME_MS)
        )
        backoff = [1.0]
        while not self._stop.is_set():
            if not self.settings.listening_enabled:
                if self.mic.is_open:
                    self.mic.close()
                    detector.reset()
                    logger.info("Escuta pausada pelo usuário.")
                self._stop.wait(0.5)
                continue
            if not self._ensure_mic(backoff):
                continue
            frame = self.mic.read(timeout=0.5)
            if frame is None:
                continue
            if self.settings.agent_active or time.monotonic() < self._agent_hold_until:
                # A conversation with the voice agent is open: it has the
                # microphone; do not answer on top of it.
                detector.reset()
                continue
            detector.set_sensitivity(self.settings.sensitivity)
            utterance = detector.feed(frame)
            if utterance is None:
                continue
            t0 = time.monotonic()
            try:
                text = self._wake_transcript(utterance)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Falha na transcrição: %s", exc)
                continue
            match = match_wake_word(text)
            if not match.matched:
                continue
            now = time.monotonic()
            if now - self._last_activation < 1.5:
                continue
            logger.info("Ativado: %r (transcrição em %.2f s)", text, time.monotonic() - t0)
            if self._hand_to_agent(match.command):
                self._last_activation = time.monotonic()
                self.mic.flush()
                detector.reset()
                continue
            try:
                self._interaction(match.command, detector)
            except Exception as exc:  # noqa: BLE001
                logger.exception("Falha na interação: %s", exc)
                if self.client:
                    self.client.report("error", message=str(exc))
                self.speaker.error_sound()
            finally:
                self._last_activation = time.monotonic()
                self.mic.flush()
                detector.reset()

    def _hand_to_agent(self, command: str) -> bool:
        """Open a conversation with the fish.audio agent instead of answering
        locally. Short Mac commands ("abra o navegador") stay local: they run
        at once without the network."""
        if not (self.settings.agent_mode and self.client and self._server_ok):
            return False
        if command:
            from openjarvis.server.quick_actions import match_quick_action

            if match_quick_action(command) is not None:
                return False
        self.speaker.chime()
        if not self.client.request_agent(command):
            return False
        # Stay quiet until the heartbeat confirms the conversation is open.
        self._agent_hold_until = time.monotonic() + AGENT_HOLD_SECONDS
        logger.info("Conversa entregue ao agente do fish.audio.")
        return True

    def _wake_transcript(self, utterance: np.ndarray) -> str:
        """Transcript of ``utterance`` if it starts with the wake word, else
        the transcript of its start (which then does not match).

        "Jarvis" comes first, so only the first WAKE_PROBE_SECONDS are
        transcribed for every sound the microphone picks up; the whole
        utterance is transcribed only when the wake word is there.
        """
        if not self.transcriber:
            return ""
        probe_len = int(SAMPLE_RATE * WAKE_PROBE_SECONDS)
        if len(utterance) <= probe_len + SAMPLE_RATE // 2:
            return self.transcriber.transcribe(pcm_to_wav(utterance))
        head = self.transcriber.transcribe(pcm_to_wav(utterance[:probe_len]))
        if not match_wake_word(head).matched:
            return head
        return self.transcriber.transcribe(pcm_to_wav(utterance))

    # -- one interaction ------------------------------------------------------------

    def _capture_command(self, noise_floor: float) -> str:
        detector = UtteranceDetector(
            DetectorSettings(
                sample_rate=SAMPLE_RATE,
                frame_ms=FRAME_MS,
                sensitivity=self.settings.sensitivity,
                min_speech_ms=200,
                max_speech_ms=30_000,
                end_silence_ms=800,
            )
        )
        detector.skip_calibration(noise_floor)
        deadline = time.monotonic() + 7.0
        while not self._stop.is_set():
            if not detector.in_speech and time.monotonic() > deadline:
                return ""
            frame = self.mic.read(timeout=0.5)
            if frame is None:
                continue
            utterance = detector.feed(frame)
            if utterance is not None and self.transcriber:
                t0 = time.monotonic()
                text = strip_wake_prefix(self.transcriber.transcribe(pcm_to_wav(utterance)))
                logger.info("Comando: %r (transcrição em %.2f s)", text, time.monotonic() - t0)
                return text
        return ""

    def _say(self, text: str, *, response: Optional[str] = None) -> None:
        """Speak ``text``. Long replies are synthesized sentence by sentence
        and the first sentence plays while the next ones are generated."""
        if not self.client:
            return
        if text == GREETING:
            audio = self._greeting_audio()
            if audio:
                self._play(audio, response)
            return
        chunks = speech_chunks(text)
        if not chunks:
            return
        started = time.monotonic()
        ready: "queue.Queue[Optional[bytes]]" = queue.Queue()

        def produce() -> None:
            for chunk in chunks:
                ready.put(self.client.synthesize(chunk) if self.client else None)
            ready.put(None)

        threading.Thread(target=produce, name="jarvis-tts", daemon=True).start()
        first = True
        while True:
            audio = ready.get()
            if audio is None:
                break
            if first:
                logger.info("Voz: primeira frase pronta em %.2f s", time.monotonic() - started)
                first = False
            self._play(audio, response)

    def _play(self, audio: bytes, response: Optional[str]) -> None:
        assert self.client is not None
        self.client.report(
            "speaking",
            response=response,
            envelope=wav_envelope(audio),
            envelope_interval_ms=50,
        )
        self.speaker.play_wav(audio)

    def _interaction(self, command: str, wake_detector: UtteranceDetector) -> None:
        client = self.client
        assert client is not None
        client.report("listening")
        self.speaker.chime()
        if not self._server_ok:
            # The core is offline: nothing can answer, say so with a sound.
            self.speaker.error_sound()
            client.report("standby")
            return

        if not command:
            self._say(GREETING)
            client.report("listening")
            self.mic.flush()
            command = self._capture_command(wake_detector.noise_floor)
            if not command:
                client.report("standby")
                return

        client.report("thinking", transcript=command, response="")
        model = client.model()
        messages = self.context.messages() + [
            {"role": "user", "content": command + VOICE_HINT}
        ]

        def announce_search() -> None:
            if self.settings.speak_replies:
                threading.Thread(
                    target=self._say, args=(SEARCHING_NOTICE,), daemon=True
                ).start()

        t0 = time.monotonic()
        reply = client.chat(model, messages, on_search=announce_search)
        logger.info("Resposta do modelo em %.2f s", time.monotonic() - t0)
        reply = reply or NOT_UNDERSTOOD
        # Keep the turn exactly as it was sent, so the next request extends
        # the prompt the model already processed (no full re-read).
        self.context.add(command + VOICE_HINT, reply)
        spoken = text_for_speech(reply)
        if self.settings.speak_replies and spoken:
            self._say(spoken, response=reply)
        client.report("standby", transcript=command, response=reply)


def default_cache_dir() -> Path:
    from openjarvis.core.config import DEFAULT_CONFIG_DIR

    return Path(DEFAULT_CONFIG_DIR) / "voice_cache"


__all__ = [
    "BACKEND_DOWN",
    "BackendClient",
    "ConversationContext",
    "GREETING",
    "InstanceLock",
    "VoiceService",
    "VoiceSettings",
    "default_cache_dir",
    "strip_wake_prefix",
    "text_for_speech",
    "wav_envelope",
]
