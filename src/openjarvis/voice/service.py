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
    is_wake_token,
    match_wake_word,
    normalize_text,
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
    "\n\n[Pedido feito por voz ao JARVIS; o texto vem do reconhecimento de voz e"
    " pode ter uma palavra trocada. Se o pedido não fizer sentido, peça para"
    " repetir. Se não tiver certeza de um fato, diga que não sabe; nunca"
    " invente. Responda em português do Brasil, natural para ser falado, em 1"
    " ou 2 frases curtas, salvo se pedirem detalhes (sem markdown, listas ou"
    " links). Conhecimento geral ou conversa: responda direto, sem"
    " ferramentas. Use uma ferramenta só para a ação pedida nesta frase.]"
)

CONTEXT_TTL_SECONDS = 600
MAX_CONTEXT_TURNS = 10
MAX_SPOKEN_CHARS = 900
# Conversation: after a reply JARVIS asks whether anything else is needed and
# listens without the wake word; "não" (or silence) ends it.
FOLLOW_UP_QUESTION = "Precisa de mais alguma coisa?"
FOLLOW_UP_GOODBYE = "Tudo bem, estarei aqui."
FOLLOW_UP_GO_AHEAD = "Pode falar."
FOLLOW_UP_PAUSE_SECONDS = 0.8
FOLLOW_UP_WAIT_SECONDS = 6.0

_FOLLOW_NO = re.compile(
    r"^(n[aã]o|nada|s[oó] isso|era s[oó] isso|por enquanto( n[aã]o)?|t[aá] bom|t[aá] [oó]timo|"
    r"t[aá] tudo( bem)?|pode parar|para por aqui|chega|obrigad[oa]|valeu|de nada|tchau|at[eé] mais|"
    r"n[aã]o preciso|n[aã]o,? obrigad[oa]|tudo certo|ok,? obrigad[oa]|no|nope|mais nada|nenhuma?|"
    r"(estou|t[oô]) bem|beleza|pode ir|dispensado)\b",
    re.IGNORECASE,
)
_FOLLOW_YES = re.compile(r"^(sim|quero|preciso|tem sim|claro|pode ser|aham|uhum)\b[\s,.!]*", re.IGNORECASE)


def classify_follow_up(text: str) -> "tuple[str, str]":
    """('silence'|'no'|'yes'|'request', the request to run)."""
    text = strip_wake_prefix((text or "").strip())
    if not text:
        return "silence", ""
    words = re.sub(r"[^\w\s]", " ", text).split()
    if _FOLLOW_NO.match(text) and len(words) <= 5:
        return "no", ""
    yes = _FOLLOW_YES.match(text)
    if yes:
        return "yes", text[yes.end():].strip(" ,.!")
    return "request", text


# Example sentences given to Whisper before every transcription. Measured on
# the Mac with base/int8: short Portuguese commands went from frequent
# misses ("Chega." -> "Jogos", "Abra o navegador" -> "Abrau o vécador") with
# the "Jarvis" hotword and greedy decoding to almost none, at ~0.45 s.
WHISPER_PROMPT = (
    "Olá, Jarvis. Abra o navegador. Feche o Safari. Que horas são? "
    "Qual a temperatura? Toque música. Ligue para o João. "
    "Sim. Não, obrigado. Chega."
)


def whisper_prompt() -> str:
    """WHISPER_PROMPT plus the addresses of the user's own sites
    (~/.openjarvis/sites.json), so "tessera.imb.br" is written as such."""
    try:
        from openjarvis.tools.mac_control import load_sites

        hosts = [re.sub(r"^https?://(?:www\.)?", "", u).split("/")[0] for u in load_sites().values()]
    except Exception:  # noqa: BLE001 - the base prompt still works
        hosts = []
    extra = " ".join(f"Abra o site {h}." for h in hosts[:5])
    return f"{WHISPER_PROMPT} {extra}".strip()


# Below this confidence a command is asked again instead of guessed.
MIN_COMMAND_CONFIDENCE = 0.45
NOT_HEARD = "Desculpe, não entendi. Pode repetir?"
# Short words that are complete answers on their own.
_SHORT_OK = re.compile(
    r"^(sim|n[aã]o|ok|okay|chega|nada|valeu|obrigad[oa]|tchau|claro|isso|piada|clima|horas?|oi|ol[aá]|opa|"
    r"tempo|data|m[uú]sica|pausa|pausar|pr[oó]xima|volume|mudo)$",
    re.IGNORECASE,
)


def unclear_command(text: str, confidence: float = 1.0) -> bool:
    """Whether a captured command is too unsure to act on: a low-confidence
    transcript, or one short fragment that is not a complete answer
    ("Jokes.", "o vegador.")."""
    words = re.sub(r"[^\w\s]", " ", text or "").split()
    if not words:
        return False
    if confidence < MIN_COMMAND_CONFIDENCE:
        return True
    if len(words) == 1:
        return not _SHORT_OK.match(words[0])
    return False


# Seconds at the start of each utterance checked for the wake word.
WAKE_PROBE_SECONDS = 1.8
# Utterances shorter than this are transcribed once, whole: faster for
# "Jarvis, abra o navegador" said in one breath.
WAKE_PROBE_FROM_SECONDS = 4.0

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


_GREETINGS = frozenset({"ola", "oi", "ei", "ok", "hey", "e", "ai", "opa", "bom", "boa", "dia", "tarde", "noite"})


def strip_wake_prefix(text: str) -> str:
    """Drop a repeated wake word at the start of a command ("Olá, Jarvis"
    on its own leaves nothing) and a trailing one ("Obrigado, Jarvis")."""
    words = text.strip().split()
    tokens = [normalize_text(w).split(" ")[0] for w in words]
    if words and is_wake_token(tokens[-1], strict=True):
        # "Obrigado, Jarvis" / "Olá, Jarvis": drop the trailing wake word.
        words, tokens = words[:-1], tokens[:-1]
        if all(t in _GREETINGS for t in tokens if t):
            return ""
        return " ".join(words).rstrip(" ,;:-").strip()
    match = match_wake_word(" ".join(words), strict=True)
    if match.matched:
        return match.command
    return " ".join(words).strip()


# ---------------------------------------------------------------------------
# Configuration and conversation context
# ---------------------------------------------------------------------------


@dataclass
class VoiceSettings:
    listening_enabled: bool = True
    sensitivity: float = 0.5
    speak_replies: bool = True
    # Keep talking after a reply ("Precisa de mais alguma coisa?").
    follow_up: bool = True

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
            follow_up=bool(data.get("follow_up", True)),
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
            return VoiceSettings.from_dict(resp.json().get("config"))
        except (self._httpx.HTTPError, ValueError) as exc:
            logger.debug("heartbeat failed: %s", exc)
            return None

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
        # Spoken replies are short: capping the length keeps them quick.
        payload = {"model": model, "messages": messages, "stream": True, "max_tokens": 250}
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
        self._prompt = whisper_prompt() if (language or "") == "pt" else None
        self._probe_backend = None
        self._probe_failed = False

    def probe(self, wav: bytes) -> str:
        """Cheap transcript to look for the wake word in every sound heard:
        Whisper tiny, greedy decoding. Measured on the M4: 0.4 s of CPU per
        phrase against 1.0 s with the full model. Falls back to the full
        model if tiny cannot be loaded."""
        if self._probe_backend is None and not self._probe_failed:
            try:
                from openjarvis.speech.faster_whisper import FasterWhisperBackend

                self._probe_backend = FasterWhisperBackend(
                    model_size="tiny", device="auto", compute_type="int8", cpu_threads=2
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Whisper tiny indisponível (%s); usando o modelo completo.", exc)
                self._probe_failed = True
        if self._probe_backend is None:
            return self.transcribe(wav)
        result = self._probe_backend.transcribe(
            wav, format="wav", language=self.language, initial_prompt="Jarvis.", beam_size=1
        )
        return (result.text or "").strip()

    def warm_up(self) -> None:
        # A faint noise instead of digital silence, which makes Whisper's
        # feature extractor divide by zero (harmless, but noisy in the log).
        rng = np.random.default_rng(0)
        noise = (rng.standard_normal(SAMPLE_RATE // 2) * 30).astype(np.int16)
        self.transcribe(pcm_to_wav(noise))
        self.probe(pcm_to_wav(noise))

    def transcribe(self, wav: bytes) -> str:
        return self.transcribe_scored(wav)[0]

    def transcribe_scored(self, wav: bytes) -> "tuple[str, float]":
        """Text and confidence (0..1, the weakest segment's mean token
        probability; 1.0 when nothing was said)."""
        result = self._backend.transcribe(
            wav,
            format="wav",
            language=self.language,
            initial_prompt=getattr(self, "_prompt", None) or (WHISPER_PROMPT if self.language == "pt" else None),
            hotwords=None if self.language == "pt" else "Jarvis",
            beam_size=5,
        )
        scores = [s.confidence for s in (result.segments or []) if s.confidence is not None]
        return (result.text or "").strip(), (min(scores) if scores else 1.0)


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
        self._last_confidence = 1.0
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
                if text.strip():
                    logger.info("Ouvido sem ativação: %r", text[:80])
                continue
            now = time.monotonic()
            if now - self._last_activation < 1.5:
                continue
            logger.info("Ativado: %r (transcrição em %.2f s)", text, time.monotonic() - t0)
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

    def _wake_transcript(self, utterance: np.ndarray) -> str:
        """Transcript of ``utterance`` if it starts with the wake word, else
        the transcript of its start (which then does not match).

        "Jarvis" comes first, so only the first WAKE_PROBE_SECONDS of every
        sound the microphone picks up go through the cheap probe (Whisper
        tiny). The full model transcribes the whole utterance only when the
        probe heard the wake word, and its transcript decides: a probe that
        mistook "Jardim" for "Jarvis" costs a transcription, never an action.
        """
        if not self.transcriber:
            return ""
        head = self.transcriber.probe(pcm_to_wav(utterance[: int(SAMPLE_RATE * WAKE_PROBE_SECONDS)]))
        if not match_wake_word(head).matched:
            return head
        return self.transcriber.transcribe(pcm_to_wav(utterance))

    # -- one interaction ------------------------------------------------------------

    def _capture_command(self, noise_floor: float, wait: float = 7.0) -> str:
        detector = UtteranceDetector(
            DetectorSettings(
                sample_rate=SAMPLE_RATE,
                frame_ms=FRAME_MS,
                sensitivity=self.settings.sensitivity,
                min_speech_ms=200,
                max_speech_ms=30_000,
                end_silence_ms=700,
            )
        )
        detector.skip_calibration(noise_floor)
        deadline = time.monotonic() + wait
        while not self._stop.is_set():
            if not detector.in_speech and time.monotonic() > deadline:
                return ""
            frame = self.mic.read(timeout=0.5)
            if frame is None:
                continue
            utterance = detector.feed(frame)
            if utterance is not None and self.transcriber:
                t0 = time.monotonic()
                raw, confidence = self.transcriber.transcribe_scored(pcm_to_wav(utterance))
                text = strip_wake_prefix(raw)
                logger.info(
                    "Comando: %r (confiança %.2f, transcrição em %.2f s)",
                    raw, confidence, time.monotonic() - t0,
                )
                if not raw.strip():
                    # A noise or the echo of JARVIS's own voice, not words:
                    # keep listening until the time is up.
                    detector.reset()
                    detector.skip_calibration(noise_floor)
                    continue
                if not text:
                    # Only the wake word again ("Olá, Jarvis"): keep listening
                    # for the request itself.
                    detector.reset()
                    detector.skip_calibration(noise_floor)
                    deadline = time.monotonic() + wait
                    continue
                self._last_confidence = confidence
                return text
        return ""

    def _listen_for_request(self, noise_floor: float, wait: float = 7.0) -> str:
        """Capture a request; when it was not understood, ask once to repeat
        instead of acting on a guess. Returns "" when nothing usable came."""
        for attempt in range(2):
            self._last_confidence = 1.0
            text = self._capture_command(noise_floor, wait=wait)
            if not unclear_command(text, self._last_confidence):
                return text
            logger.info("Não entendido: %r (confiança %.2f)", text, self._last_confidence)
            if attempt == 0 and self.client:
                self._say(NOT_HEARD)
                self.client.report("listening")
                self.mic.flush()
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

        if command and unclear_command(command):
            # "Jarvis, <fragment>": ask again rather than act on a guess.
            logger.info("Não entendido: %r", command)
            self._say(NOT_HEARD)
            command = ""
        if not command:
            # "Jarvis" on its own: the chime already played; listen at once
            # for the request instead of saying "À disposição." first.
            client.report("listening")
            self.mic.flush()
            command = self._listen_for_request(wake_detector.noise_floor)
            if not command:
                client.report("standby")
                return

        noise = wake_detector.noise_floor
        while command and not self._stop.is_set():
            self._answer(command)
            if not self.settings.follow_up or not self.settings.speak_replies:
                return
            command = self._follow_up(noise)
        client.report("standby")

    def _answer(self, command: str) -> None:
        """Send one request to the model (with the conversation so far) and
        speak the reply."""
        client = self.client
        assert client is not None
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

    def _follow_up(self, noise_floor: float) -> str:
        """After a reply: ask whether anything else is needed and listen
        without the wake word. Returns the next request, or "" to stop."""
        client = self.client
        assert client is not None
        if self._stop.wait(FOLLOW_UP_PAUSE_SECONDS):
            return ""
        self._say(FOLLOW_UP_QUESTION)
        client.report("listening")
        self.mic.flush()
        kind, rest = "silence", ""
        for attempt in range(2):
            self._last_confidence = 1.0
            answer = self._capture_command(noise_floor, wait=FOLLOW_UP_WAIT_SECONDS)
            kind, rest = classify_follow_up(answer)
            if kind == "request" and unclear_command(rest, self._last_confidence):
                kind = "unclear"
            logger.info("Continuação: %r -> %s", answer, kind)
            if kind != "unclear":
                break
            if attempt == 0:
                self._say(NOT_HEARD)
                client.report("listening")
                self.mic.flush()
        if kind == "unclear":
            return ""
        if kind == "silence":
            return ""
        if kind == "no":
            self._say(FOLLOW_UP_GOODBYE)
            return ""
        if kind == "yes" and not rest:
            self._say(FOLLOW_UP_GO_AHEAD)
            client.report("listening")
            self.mic.flush()
            return self._listen_for_request(noise_floor, wait=FOLLOW_UP_WAIT_SECONDS)
        return rest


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
