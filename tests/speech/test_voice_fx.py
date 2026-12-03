"""JARVIS voice style: deeper pitch keeps the length, stays in range."""

from __future__ import annotations

import json
import time

import numpy as np

from openjarvis.speech.voice_fx import VoiceStyle, apply_style

RATE = 22050


def _tone(seconds: float, freq: float) -> np.ndarray:
    t = np.arange(int(RATE * seconds)) / RATE
    return (0.5 * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def _dominant(x: np.ndarray) -> float:
    spectrum = np.abs(np.fft.rfft(x))
    return float(np.fft.rfftfreq(len(x), 1 / RATE)[np.argmax(spectrum)])


def test_pitch_goes_down_and_length_is_restored():
    style = VoiceStyle(pitch=0.86, metallic=0, robot=0, bass=0, echo=0)
    # Synthesized 0.86x as long (faster); stretched back to 1 s.
    fast = _tone(0.86, 200.0 / 0.86)
    out = apply_style(fast, RATE, style)
    assert abs(len(out) / RATE - 1.0) < 0.01
    assert abs(_dominant(out) - 200.0) < 5


def test_output_is_normalised_and_fast():
    x = _tone(3.0, 180.0)
    t0 = time.perf_counter()
    out = apply_style(x, RATE, VoiceStyle())
    assert time.perf_counter() - t0 < 0.5
    assert np.max(np.abs(out)) <= 0.9
    assert out.dtype == np.float32


def test_style_file_is_clamped(tmp_path):
    path = tmp_path / "style.json"
    path.write_text(json.dumps({"pitch": 0.2, "robot": 5, "unknown": 1}))
    style = VoiceStyle.load(path)
    assert style.pitch == 0.6 and style.robot == 1.0
    assert VoiceStyle.load(tmp_path / "missing.json") == VoiceStyle()
