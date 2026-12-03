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
AGENT_URL = "https://api.fish.audio/v1/agent/agents/{agent_id}"
# S1 is retired on 31/12/2026; S3 Pro is fish.audio's recommended model.
DEFAULT_MODEL = "s3-pro"
# Free under fair use, with any voice: used when the account has no API credit.
FREE_MODEL = "s2.1-pro-free"


def settings_path() -> Path:
    return Path.home() / ".openjarvis" / "fish_audio.json"


def cache_dir() -> Path:
    return Path.home() / ".openjarvis" / "voice_cache" / "fish"


def voice_cache_path() -> Path:
    """Where the voice found on the user's agent is remembered."""
    return Path.home() / ".openjarvis" / "fish_voice.json"


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _find_voice(node: Any) -> Optional[Dict[str, str]]:
    stack = [node]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            voice = item.get("voice")
            if isinstance(voice, dict) and voice.get("voice_id"):
                return {"reference_id": str(voice["voice_id"]), "model": str(voice.get("tts_model") or "")}
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return None


def agent_voice(api_key: str, agent_id: str, *, client: Any = None) -> Dict[str, str]:
    """The voice (config.voice.voice_id) and TTS model of the user's agent,
    from its live published version."""
    import httpx

    http = client or httpx.Client(timeout=10.0)
    headers = {"Authorization": f"Bearer {api_key}"}
    base = AGENT_URL.format(agent_id=agent_id)
    resp = http.get(f"{base}/versions", headers=headers)
    resp.raise_for_status()
    versions = resp.json().get("versions") or []
    if not versions:
        raise ValueError("o agente ainda não tem versão publicada")
    live = next((v for v in versions if v.get("is_live")), versions[0])
    detail = http.get(f"{base}/versions/{live['version_number']}", headers=headers)
    detail.raise_for_status()
    found = _find_voice(detail.json())
    if not found:
        raise ValueError("o agente não tem uma voz configurada")
    return found


def load_settings(path: Optional[Path] = None) -> Dict[str, str]:
    data = _read_json(path or settings_path())
    api_key = str(os.environ.get("FISH_API_KEY") or data.get("api_key") or "").strip()
    reference_id = str(os.environ.get("FISH_REFERENCE_ID") or data.get("reference_id") or "").strip()
    model = str(os.environ.get("FISH_MODEL") or data.get("model") or "").strip()
    agent_id = str(os.environ.get("FISH_AGENT_ID") or data.get("agent_id") or "").strip()
    if not reference_id and api_key and agent_id:
        # Speak with the same voice as the user's agent.
        cached = _read_json(voice_cache_path())
        if cached.get("agent_id") != agent_id:
            try:
                found = agent_voice(api_key, agent_id)
                cached = {"agent_id": agent_id, **found}
                voice_cache_path().write_text(json.dumps(cached), encoding="utf-8")
            except Exception as exc:
                logger.warning("Não consegui ler a voz do agente %s: %s", agent_id, exc)
                cached = {}
        reference_id = str(cached.get("reference_id") or "")
        model = model or str(cached.get("model") or "")
    return {"api_key": api_key, "reference_id": reference_id, "model": model or DEFAULT_MODEL}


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
        if resp.status_code == 402 and s["model"] != FREE_MODEL:
            # No API credit for this model (Agent credit does not cover TTS):
            # speak with the same voice on the free model.
            logger.info("Sem crédito de API para %s; usando %s", s["model"], FREE_MODEL)
            s["model"] = FREE_MODEL
            resp = self._client.post(
                API_URL,
                json=body,
                headers={"Authorization": f"Bearer {s['api_key']}", "model": FREE_MODEL},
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
