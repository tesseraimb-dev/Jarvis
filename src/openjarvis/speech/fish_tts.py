"""Fish Audio TTS: the user's own (or authorized) voice from fish.audio.

The voice is a fish.audio voice model the user owns or is authorized to
use, addressed by its ``reference_id``. Requests go to the official API
(https://api.fish.audio/v1/tts) with the user's API key, so this backend
needs internet and fish.audio credits.

To keep JARVIS fast and never mute:
* phrases already spoken are cached on disk (``~/.openjarvis/voice_cache/fish``),
  so repeated replies play at once and cost nothing;
* if fish.audio is unreachable or fails, the local Piper voice speaks instead.

Settings: ``~/.openjarvis/fish_audio.json`` (keep it private, mode 600):
    {"api_key": "...", "reference_id": "...", "model": "s1"}
or the environment variables FISH_API_KEY, FISH_REFERENCE_ID, FISH_MODEL.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import threading
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional

from openjarvis.core.registry import TTSRegistry
from openjarvis.speech.tts import TTSBackend, TTSResult

logger = logging.getLogger(__name__)

API_URL = "https://api.fish.audio/v1/tts"
DEFAULT_MODEL = "s1"


def settings_path() -> Path:
    return Path.home() / ".openjarvis" / "fish_audio.json"


def cache_dir() -> Path:
    return Path.home() / ".openjarvis" / "voice_cache" / "fish"


def load_settings(path: Optional[Path] = None) -> Dict[str, str]:
    data: Dict[str, Any] = {}
    try:
        data = json.loads((path or settings_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return {
        "api_key": str(os.environ.get("FISH_API_KEY") or data.get("api_key") or "").strip(),
        "reference_id": str(os.environ.get("FISH_REFERENCE_ID") or data.get("reference_id") or "").strip(),
        "model": str(os.environ.get("FISH_MODEL") or data.get("model") or DEFAULT_MODEL).strip(),
    }


def wav_duration(data: bytes) -> float:
    try:
        with wave.open(io.BytesIO(data)) as wf:
            return wf.getnframes() / float(wf.getframerate() or 1)
    except Exception:
        return 0.0


@TTSRegistry.register("fish")
class FishTTSBackend(TTSBackend):
    """Speech in the user's fish.audio voice, cached, with a Piper fallback."""

    backend_id = "fish"
    _lock = threading.Lock()

    def __init__(self, *, settings: Optional[Dict[str, str]] = None, cache: Optional[Path] = None) -> None:
        import httpx

        self._settings = settings or load_settings()
        self._cache = cache or cache_dir()
        self._client = httpx.Client(timeout=30.0)
        self._fallback: Optional[TTSBackend] = None

    def _cache_file(self, text: str, speed: float) -> Path:
        key = f"{self._settings['reference_id']}|{self._settings['model']}|{speed:.2f}|{text}"
        return self._cache / f"{hashlib.sha256(key.encode('utf-8')).hexdigest()[:32]}.wav"

    def synthesize(
        self,
        text: str,
        *,
        voice_id: str = "",
        speed: float = 1.0,
        output_format: str = "wav",
    ) -> TTSResult:
        cached = self._cache_file(text, speed)
        if cached.exists():
            audio = cached.read_bytes()
            return self._result(audio, cached=True)
        try:
            audio = self._request(text, speed)
        except Exception as exc:
            logger.warning("fish.audio indisponível (%s); usando a voz local", exc)
            return self._fallback_backend().synthesize(text, speed=speed, output_format="wav")
        try:
            self._cache.mkdir(parents=True, exist_ok=True)
            tmp = cached.with_suffix(".tmp")
            tmp.write_bytes(audio)
            tmp.replace(cached)
        except OSError:
            pass
        return self._result(audio, cached=False)

    def _request(self, text: str, speed: float) -> bytes:
        s = self._settings
        if not s["api_key"] or not s["reference_id"]:
            raise RuntimeError("chave ou voz do fish.audio não configurada")
        body: Dict[str, Any] = {
            "text": text,
            "reference_id": s["reference_id"],
            "format": "wav",
            "latency": "balanced",
            "normalize": True,
        }
        if speed and abs(speed - 1.0) > 0.01:
            body["prosody"] = {"speed": max(0.5, min(2.0, speed))}
        resp = self._client.post(
            API_URL,
            json=body,
            headers={"Authorization": f"Bearer {s['api_key']}", "model": s["model"]},
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:160]}")
        return resp.content

    def _result(self, audio: bytes, *, cached: bool) -> TTSResult:
        rate = 44100
        try:
            with wave.open(io.BytesIO(audio)) as wf:
                rate = wf.getframerate()
        except Exception:
            pass
        return TTSResult(
            audio=audio,
            format="wav",
            duration_seconds=wav_duration(audio),
            voice_id=self._settings["reference_id"],
            sample_rate=rate,
            metadata={"backend": "fish", "cached": cached},
        )

    def _fallback_backend(self) -> TTSBackend:
        if self._fallback is None:
            self._fallback = TTSRegistry.get("piper")()
        return self._fallback

    def available_voices(self) -> List[str]:
        ref = self._settings["reference_id"]
        return [ref] if ref else []

    def health(self) -> bool:
        """Ready when configured; synthesis falls back to Piper when offline."""
        return bool(self._settings["api_key"] and self._settings["reference_id"])


__all__ = ["FishTTSBackend", "load_settings", "settings_path"]
