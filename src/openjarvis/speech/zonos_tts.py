"""ZONOS3 TTS: a local voice-cloning server (Zyphra ZONOS3-Mini, MIT).

JARVIS talks to a ZONOS3 server running on this machine (the MLX server on
Apple Silicon) and speaks with a voice cloned from a reference recording made
with the speaker's consent. The server lists that recording as a voice, by
default ``jarvis``, from its voices folder (``~/.openjarvis/voices``).

Settings (environment):
    JARVIS_ZONOS_URL       server address (default http://127.0.0.1:1919)
    JARVIS_ZONOS_VOICE     voice id (default jarvis)
    JARVIS_ZONOS_LANGUAGE  language code (default pt_br)
"""

from __future__ import annotations

import io
import logging
import os
import wave
from typing import List, Optional

from openjarvis.core.registry import TTSRegistry
from openjarvis.speech.tts import TTSBackend, TTSResult

logger = logging.getLogger(__name__)

DEFAULT_URL = "http://127.0.0.1:1919"
DEFAULT_VOICE = "jarvis"
DEFAULT_LANGUAGE = "pt_br"


def _env(name: str, default: str) -> str:
    return (os.environ.get(name) or default).strip() or default


def wav_duration(data: bytes) -> float:
    try:
        with wave.open(io.BytesIO(data)) as wf:
            return wf.getnframes() / float(wf.getframerate() or 1)
    except Exception:
        return 0.0


@TTSRegistry.register("zonos")
class ZonosTTSBackend(TTSBackend):
    """Cloned voice served by a local ZONOS3 server."""

    backend_id = "zonos"

    def __init__(
        self,
        *,
        base_url: str = "",
        voice_id: str = "",
        language: str = "",
        timeout: float = 60.0,
    ) -> None:
        import httpx

        self._base_url = (base_url or _env("JARVIS_ZONOS_URL", DEFAULT_URL)).rstrip("/")
        self._voice = voice_id or _env("JARVIS_ZONOS_VOICE", DEFAULT_VOICE)
        self._language = language or _env("JARVIS_ZONOS_LANGUAGE", DEFAULT_LANGUAGE)
        self._client = httpx.Client(base_url=self._base_url, timeout=timeout)
        self._fallback: Optional[TTSBackend] = None

    def _speaker_ids(self) -> List[str]:
        resp = self._client.get("/v2/speakers", timeout=3.0)
        resp.raise_for_status()
        return [str(s.get("id")) for s in resp.json().get("speakers", []) if s.get("id")]

    def _resolve_voice(self, voice_id: str) -> str:
        # The configured voice of other backends (e.g. Kokoro's pm_alex) is
        # not a ZONOS voice: fall back to the cloned voice.
        wanted = voice_id or self._voice
        try:
            ids = self._speaker_ids()
        except Exception:
            return wanted
        if wanted in ids:
            return wanted
        for sid in ids:  # ids may carry a prefix, e.g. "default:jarvis"
            if sid.split(":")[-1] == wanted or sid.split(":")[-1] == self._voice:
                return sid
        return self._voice

    def synthesize(
        self,
        text: str,
        *,
        voice_id: str = "",
        speed: float = 1.0,
        output_format: str = "wav",
    ) -> TTSResult:
        try:
            return self._synthesize_cloned(text, voice_id)
        except Exception as exc:
            # Never leave JARVIS mute: speak with the local Kokoro voice while
            # the cloning server is starting or down.
            logger.warning("ZONOS3 unavailable (%s); using the Kokoro voice", exc)
            return self._fallback_backend().synthesize(
                text, voice_id=_env("JARVIS_FALLBACK_VOICE", "pm_alex"), speed=speed, output_format="wav"
            )

    def _synthesize_cloned(self, text: str, voice_id: str) -> TTSResult:
        voice = self._resolve_voice(voice_id)
        payload = {
            "text": text,
            "language": self._language,
            "stream": False,
            "format": "wav",
            "speaker_embedding_id": voice,
        }
        resp = self._client.post("/v2/generate", json=payload)
        if resp.status_code >= 400:
            raise RuntimeError(f"ZONOS3 {resp.status_code}: {resp.text[:200]}")
        audio = resp.content
        return TTSResult(
            audio=audio,
            format="wav",
            duration_seconds=wav_duration(audio),
            voice_id=voice,
            sample_rate=44100,
            metadata={"backend": "zonos", "language": self._language},
        )

    def _fallback_backend(self) -> TTSBackend:
        if self._fallback is None:
            self._fallback = TTSRegistry.get("kokoro")()
        return self._fallback

    def available_voices(self) -> List[str]:
        try:
            return self._speaker_ids()
        except Exception:
            return []

    def health(self) -> bool:
        """Ready when the cloned voice is served, or its recording exists
        (synthesis then falls back to Kokoro until the server is up)."""
        try:
            ids = self._speaker_ids()
            if any(sid == self._voice or sid.split(":")[-1] == self._voice for sid in ids):
                return True
        except Exception as exc:
            logger.debug("ZONOS3 server unavailable at %s: %s", self._base_url, exc)
        return voice_present(voice=self._voice) and TTSRegistry.contains("kokoro")

    def close(self) -> None:
        self._client.close()


def voice_present(voices_dir: Optional[str] = None, voice: str = DEFAULT_VOICE) -> bool:
    """Whether the reference recording for ``voice`` is in the voices folder."""
    from pathlib import Path

    folder = Path(voices_dir or Path.home() / ".openjarvis" / "voices")
    return any((folder / f"{voice}{ext}").exists() for ext in (".wav", ".mp3", ".m4a", ".flac"))


__all__ = ["ZonosTTSBackend", "voice_present", "wav_duration"]
