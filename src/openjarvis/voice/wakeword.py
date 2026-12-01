"""Local wake-word detection for "JARVIS".

Two cheap stages keep the microphone loop light while staying fully local:

1. :class:`UtteranceDetector` — an energy voice-activity detector with an
   adaptive noise floor. It only collects short bursts of speech, so silence
   and background noise cost nothing but an RMS per frame.
2. :func:`match_wake_word` — the burst is transcribed by the local Whisper
   model and the text is checked for "Jarvis" (and how Whisper tends to spell
   it). It also splits off a command spoken in the same breath, as in
   "Jarvis, que horas são?".

No audio ever leaves the machine.
"""

from __future__ import annotations

import re
import unicodedata
from collections import deque
from dataclasses import dataclass
from typing import Deque, List, Optional

import numpy as np

WAKE_WORD = "jarvis"

# Spellings Whisper produces for "Jarvis" in Portuguese and English audio.
WAKE_VARIANTS = frozenset(
    {
        "jarvis",
        "jarvys",
        "jarves",
        "jarvas",
        "jarvi",
        "jarviz",
        "jarbis",
        "djarvis",
        "djarvys",
        "jervis",
        "jarvos",
        "yarvis",
        "charvis",
        "garvis",
    }
)

# At most this many words may come before the wake word ("ok jarvis",
# "ei jarvis", "bom dia jarvis"); otherwise the user is talking *about* Jarvis.
MAX_WORDS_BEFORE_WAKE = 2


def normalize_text(text: str) -> str:
    """Lowercase, strip accents and punctuation, collapse spaces."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    without_marks = "".join(c for c in decomposed if not unicodedata.combining(c))
    letters = re.sub(r"[^a-z0-9]+", " ", without_marks)
    return re.sub(r"\s+", " ", letters).strip()


def _edit_distance(a: str, b: str, limit: int = 2) -> int:
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def is_wake_token(token: str, strict: bool = False) -> bool:
    """Whether one normalized word is the wake word (or a known mishearing)."""
    if token in WAKE_VARIANTS:
        return True
    if strict or not 5 <= len(token) <= 7:
        return False
    # One edit away from "jarvis", starting like it ("jarvus", "jarvis s").
    return token[:2] in {"ja", "dj", "ya"} and _edit_distance(token, WAKE_WORD, 1) <= 1


@dataclass(frozen=True)
class WakeMatch:
    matched: bool
    command: str = ""
    transcript: str = ""


def match_wake_word(transcript: str, *, strict: bool = False) -> WakeMatch:
    """Find the wake word at the start of an utterance and split off a command.

    The command keeps the original wording (accents, punctuation) of whatever
    follows the wake word, so it can be sent to the assistant as spoken.
    """
    original_words = transcript.strip().split()
    for index, word in enumerate(original_words):
        token = normalize_text(word)
        if not token:
            continue
        # A token may carry two words glued by punctuation: "jarvis," -> "jarvis"
        first = token.split(" ")[0]
        if is_wake_token(first, strict=strict):
            if index > MAX_WORDS_BEFORE_WAKE:
                return WakeMatch(False, transcript=transcript)
            rest = " ".join(original_words[index + 1 :])
            command = rest.lstrip(" ,.;:!?-–—").strip()
            if not any(ch.isalnum() for ch in command):
                command = ""
            return WakeMatch(True, command=command, transcript=transcript)
    return WakeMatch(False, transcript=transcript)


# ---------------------------------------------------------------------------
# Voice activity detection
# ---------------------------------------------------------------------------


def frame_rms(frame: np.ndarray) -> float:
    """RMS of int16 samples, as a float in sample units."""
    if frame.size == 0:
        return 0.0
    samples = frame.astype(np.float32)
    return float(np.sqrt(np.mean(samples * samples)))


def sensitivity_to_ratio(sensitivity: float) -> float:
    """Map 0 (strict) … 1 (sensitive) to a speech/noise energy ratio."""
    s = min(1.0, max(0.0, sensitivity))
    return 3.0 - 1.7 * s  # 3.0 → 1.3


@dataclass
class DetectorSettings:
    sample_rate: int = 16000
    frame_ms: int = 30
    sensitivity: float = 0.5
    min_speech_ms: int = 240
    max_speech_ms: int = 6000
    end_silence_ms: int = 450
    preroll_ms: int = 300
    # Absolute floor so a dead-quiet room is not "noisy". Built-in laptop
    # microphones capture normal speech at only ~100-300 RMS (int16), so this
    # must stay well below that.
    min_rms: float = 40.0


class UtteranceDetector:
    """Split a stream of int16 frames into short speech utterances."""

    def __init__(self, settings: Optional[DetectorSettings] = None) -> None:
        self.settings = settings or DetectorSettings()
        self.noise_floor = self.settings.min_rms
        self._preroll: Deque[np.ndarray] = deque(
            maxlen=max(1, self.settings.preroll_ms // self.settings.frame_ms)
        )
        self._speech: List[np.ndarray] = []
        self._in_speech = False
        self._speech_frames = 0
        self._silence_frames = 0
        self._onset_frames = 0
        self._speech_rms: List[float] = []
        # After an over-long segment, wait for silence before listening again,
        # so the tail of a long speech is never taken for a wake phrase.
        self._await_silence = False
        # The first second calibrates the noise floor.
        self._calibration_frames = max(1, 1000 // self.settings.frame_ms)

    @property
    def threshold(self) -> float:
        ratio = sensitivity_to_ratio(self.settings.sensitivity)
        return max(self.settings.min_rms, self.noise_floor * ratio)

    @property
    def in_speech(self) -> bool:
        return self._in_speech

    def skip_calibration(self, noise_floor: Optional[float] = None) -> None:
        """Start detecting at once, optionally with a known noise floor."""
        self._calibration_frames = 0
        if noise_floor is not None:
            self.noise_floor = max(self.settings.min_rms * 0.5, float(noise_floor))

    def set_sensitivity(self, sensitivity: float) -> None:
        self.settings.sensitivity = min(1.0, max(0.0, float(sensitivity)))

    def reset(self) -> None:
        self._preroll.clear()
        self._speech = []
        self._in_speech = False
        self._speech_frames = 0
        self._silence_frames = 0
        self._onset_frames = 0
        self._speech_rms = []

    def _update_noise(self, rms: float) -> None:
        # Fast to drop, slow to rise: speech must not drag the floor up.
        alpha = 0.05 if rms < self.noise_floor else 0.005
        self.noise_floor = max(
            self.settings.min_rms * 0.5, (1 - alpha) * self.noise_floor + alpha * rms
        )

    def feed(self, frame: np.ndarray) -> Optional[np.ndarray]:
        """Add one frame; return a finished utterance (int16 samples) or None."""
        s = self.settings
        rms = frame_rms(frame)
        loud = rms >= self.threshold
        min_frames = max(1, s.min_speech_ms // s.frame_ms)
        max_frames = max(min_frames, s.max_speech_ms // s.frame_ms)
        end_frames = max(1, s.end_silence_ms // s.frame_ms)

        if self._calibration_frames > 0:
            self._calibration_frames -= 1
            self.noise_floor = max(
                self.settings.min_rms * 0.5, 0.8 * self.noise_floor + 0.2 * rms
            )
            self._preroll.append(frame)
            return None

        if self._await_silence:
            if loud:
                self._silence_frames = 0
                self._update_noise(rms)
                return None
            self._silence_frames += 1
            if self._silence_frames >= end_frames:
                self._await_silence = False
                self._silence_frames = 0
            return None

        if not self._in_speech:
            self._update_noise(rms)
            self._preroll.append(frame)
            if loud:
                self._onset_frames += 1
                # Require a few loud frames in a row: clicks and taps are rejected.
                if self._onset_frames >= 3:
                    self._in_speech = True
                    self._speech = list(self._preroll)
                    self._speech_frames = self._onset_frames
                    self._silence_frames = 0
            else:
                self._onset_frames = 0
            return None

        self._speech.append(frame)
        self._speech_rms.append(rms)
        if loud:
            self._speech_frames += 1
            self._silence_frames = 0
        else:
            self._silence_frames += 1

        if len(self._speech) > max_frames + end_frames:
            # Too long to be a wake phrase (music, a conversation): drop it.
            levels = np.asarray(self._speech_rms, dtype=np.float32)
            if levels.size and float(levels.std()) < 0.25 * float(levels.mean()):
                # Steady energy is a new background noise (a fan, an AC), not
                # speech: adopt it as the noise floor.
                self.noise_floor = max(self.noise_floor, float(np.median(levels)))
            self.reset()
            self._await_silence = True
            return None

        if self._silence_frames >= end_frames:
            speech_frames = self._speech_frames
            utterance = (
                np.concatenate(self._speech)
                if self._speech
                else np.zeros(0, dtype=np.int16)
            )
            self.reset()
            if speech_frames >= min_frames:
                return utterance
        return None


def pcm_to_wav(samples: np.ndarray, sample_rate: int = 16000) -> bytes:
    """Encode int16 mono samples as WAV bytes."""
    import io
    import wave

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(samples.astype(np.int16).tobytes())
    return buf.getvalue()


__all__ = [
    "DetectorSettings",
    "UtteranceDetector",
    "WAKE_VARIANTS",
    "WAKE_WORD",
    "WakeMatch",
    "frame_rms",
    "is_wake_token",
    "match_wake_word",
    "normalize_text",
    "pcm_to_wav",
    "sensitivity_to_ratio",
]
