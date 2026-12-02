"""Piper TTS: a fast, light local voice (ONNX) for JARVIS.

The default JARVIS voice is Piper's ``pt_BR-faber-medium`` (Brazilian
Portuguese, dataset licensed CC0), downloaded from the official
``rhasspy/piper-voices`` repository into ``~/.openjarvis/voices/piper``.
"""

from __future__ import annotations

import io
import logging
import os
import threading
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional

from openjarvis.core.registry import TTSRegistry
from openjarvis.speech.tts import TTSBackend, TTSResult

logger = logging.getLogger(__name__)

DEFAULT_VOICE = "pt_BR-faber-medium"


def voices_dir() -> Path:
    return Path(os.environ.get("JARVIS_PIPER_VOICES") or Path.home() / ".openjarvis" / "voices" / "piper")


@TTSRegistry.register("piper")
class PiperTTSBackend(TTSBackend):
    """Local Piper voices (ONNX), loaded once and kept in memory."""

    backend_id = "piper"
    _voices: Dict[str, Any] = {}
    _lock = threading.Lock()

    def __init__(self, *, voices_path: Optional[str] = None) -> None:
        self._dir = Path(voices_path) if voices_path else voices_dir()

    def _model_path(self, voice_id: str) -> Path:
        return self._dir / f"{voice_id}.onnx"

    def _voice_name(self, voice_id: str) -> str:
        # Voice ids of other backends (e.g. Kokoro's pm_alex) are not Piper
        # voices: use the default one.
        if voice_id and self._model_path(voice_id).exists():
            return voice_id
        return DEFAULT_VOICE

    def _load(self, name: str) -> Any:
        with self._lock:
            voice = self._voices.get(name)
            if voice is None:
                from piper import PiperVoice

                voice = PiperVoice.load(str(self._model_path(name)))
                self._voices[name] = voice
            return voice

    def synthesize(
        self,
        text: str,
        *,
        voice_id: str = "",
        speed: float = 1.0,
        output_format: str = "wav",
    ) -> TTSResult:
        from piper import SynthesisConfig

        name = self._voice_name(voice_id)
        voice = self._load(name)
        syn = SynthesisConfig(length_scale=(1.0 / speed) if speed and speed > 0 else None)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            voice.synthesize_wav(text, wf, syn_config=syn)
        audio = buf.getvalue()
        rate = int(voice.config.sample_rate)
        with wave.open(io.BytesIO(audio)) as wf:
            duration = wf.getnframes() / float(wf.getframerate() or 1)
        return TTSResult(
            audio=audio,
            format="wav",
            duration_seconds=duration,
            voice_id=name,
            sample_rate=rate,
            metadata={"backend": "piper"},
        )

    def available_voices(self) -> List[str]:
        if not self._dir.exists():
            return []
        return sorted(p.stem for p in self._dir.glob("*.onnx"))

    def health(self) -> bool:
        try:
            import piper  # noqa: F401
        except ImportError:
            return False
        return self._model_path(DEFAULT_VOICE).exists()


__all__ = ["DEFAULT_VOICE", "PiperTTSBackend", "voices_dir"]
