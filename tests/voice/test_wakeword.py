"""Tests for the JARVIS wake word and voice activity detection."""

from __future__ import annotations

import numpy as np
import pytest

from openjarvis.voice.wakeword import (
    DetectorSettings,
    UtteranceDetector,
    is_wake_token,
    match_wake_word,
    normalize_text,
    pcm_to_wav,
    sensitivity_to_ratio,
)

SR = 16000
FRAME = SR * 30 // 1000


@pytest.mark.parametrize(
    ("transcript", "command"),
    [
        ("Jarvis", ""),
        ("Jarvis.", ""),
        ("JARVIS!", ""),
        ("Jarvis, que horas são?", "que horas são?"),
        ("ok jarvis abra o calendário", "abra o calendário"),
        ("Ei, Jarvis, qual a previsão do tempo", "qual a previsão do tempo"),
        ("Djarvis", ""),
        ("Járvis", ""),
        ("Jarves, tudo bem?", "tudo bem?"),
    ],
)
def test_wake_word_matches_and_splits_command(transcript, command):
    match = match_wake_word(transcript)
    assert match.matched
    assert match.command == command


@pytest.mark.parametrize(
    "transcript",
    [
        "",
        "que horas são",
        "Charles",
        "Davis",
        "eu estava falando com o jarvis ontem",
        "o filme do homem de ferro tem o jarvis",
        "service",
    ],
)
def test_wake_word_rejects_other_speech(transcript):
    assert not match_wake_word(transcript).matched


def test_strict_mode_only_accepts_known_spellings():
    assert is_wake_token("jarvus")
    assert not is_wake_token("jarvus", strict=True)
    assert is_wake_token("jarvis", strict=True)


def test_normalize_text():
    assert normalize_text("  Járvis, à DISPOSIÇÃO! ") == "jarvis a disposicao"


def test_sensitivity_mapping_is_monotonic():
    assert (
        sensitivity_to_ratio(0.0)
        > sensitivity_to_ratio(0.5)
        > sensitivity_to_ratio(1.0)
    )
    assert sensitivity_to_ratio(-3) == sensitivity_to_ratio(0.0)


# ---------------------------------------------------------------------------
# Utterance detector
# ---------------------------------------------------------------------------


def _frames(signal: np.ndarray):
    for i in range(0, len(signal) - FRAME + 1, FRAME):
        yield signal[i : i + FRAME]


def _noise(seconds: float, level: float = 80.0, seed: int = 1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return (rng.standard_normal(int(SR * seconds)) * level).astype(np.int16)


def _voice(seconds: float, level: float = 4000.0) -> np.ndarray:
    t = np.arange(int(SR * seconds)) / SR
    # a voiced sound with a slow amplitude contour
    wave = np.sin(2 * np.pi * 180 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * t))
    return (wave * level).astype(np.int16)


def _run(detector: UtteranceDetector, signal: np.ndarray):
    out = []
    for frame in _frames(signal):
        utt = detector.feed(frame)
        if utt is not None:
            out.append(utt)
    return out


def test_detector_emits_one_short_utterance():
    detector = UtteranceDetector(DetectorSettings())
    signal = np.concatenate([_noise(1.0), _voice(0.8), _noise(1.0, seed=2)])
    utterances = _run(detector, signal)
    assert len(utterances) == 1
    duration = len(utterances[0]) / SR
    assert 0.8 <= duration <= 1.8  # speech + preroll + end silence


def test_detector_ignores_background_noise_and_clicks():
    detector = UtteranceDetector(DetectorSettings())
    click = np.zeros(FRAME, dtype=np.int16)
    click[:40] = 12000
    signal = np.concatenate([_noise(1.5), click, _noise(1.5, seed=3)])
    assert _run(detector, signal) == []


def test_detector_drops_long_speech():
    detector = UtteranceDetector(DetectorSettings(max_speech_ms=2000))
    signal = np.concatenate([_noise(0.5), _voice(5.0), _noise(1.0, seed=4)])
    assert _run(detector, signal) == []


def test_detector_adapts_to_a_noisy_room():
    detector = UtteranceDetector(DetectorSettings())
    _run(detector, _noise(3.0, level=900))
    assert detector.noise_floor > 500
    loud_room = np.concatenate(
        [
            _noise(0.5, level=900, seed=5),
            _voice(0.8, level=9000),
            _noise(1.0, level=900, seed=6),
        ]
    )
    assert len(_run(detector, loud_room)) == 1


def test_lower_sensitivity_needs_louder_speech():
    quiet_speech = np.concatenate(
        [_noise(1.0, level=200), _voice(0.8, level=500), _noise(1.0, level=200, seed=7)]
    )
    sensitive = UtteranceDetector(DetectorSettings(sensitivity=1.0))
    strict = UtteranceDetector(DetectorSettings(sensitivity=0.0))
    assert len(_run(sensitive, quiet_speech)) == 1
    assert _run(strict, quiet_speech) == []


def test_pcm_to_wav_round_trip():
    import io
    import wave

    wav = pcm_to_wav(_voice(0.1))
    with wave.open(io.BytesIO(wav)) as wf:
        assert wf.getframerate() == SR
        assert wf.getnchannels() == 1
        assert wf.getnframes() == int(SR * 0.1)


def test_detector_hears_a_quiet_laptop_microphone():
    # Levels measured on a MacBook Air built-in microphone: room noise around
    # 60 RMS, speech peaking at ~300 RMS. The default settings must catch it.
    detector = UtteranceDetector(DetectorSettings())
    signal = np.concatenate(
        [_noise(1.5, level=60), _voice(1.2, level=420), _noise(1.0, level=60, seed=8)]
    )
    assert len(_run(detector, signal)) == 1
