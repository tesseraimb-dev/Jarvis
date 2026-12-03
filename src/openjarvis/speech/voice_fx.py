"""JARVIS voice style: deeper, slightly metallic, subtly robotic.

Applied locally to the synthesized speech (no voice is copied):

* pitch: the voice is synthesized faster and stretched back to its normal
  length, which lowers the pitch (and the formants) like a larger voice;
* metallic: a very short comb delay (a few ms) adds a "machine" resonance;
* robot: a light ring modulation adds an electronic edge;
* bass: a low-pass blend adds body; echo: one faint early reflection.

Settings live in ``~/.openjarvis/jarvis_voice_style.json``; any key can be
omitted. ``{"enabled": false}`` returns the plain voice.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Optional

import numpy as np


@dataclass
class VoiceStyle:
    enabled: bool = True
    pitch: float = 0.86  # < 1 is deeper (0.86 ≈ 2.6 semitones down)
    metallic: float = 0.3  # comb delay mix, 0–1
    robot: float = 0.1  # ring modulation depth, 0–1
    bass: float = 0.35  # low-pass blend, 0–1
    echo: float = 0.1  # early reflection level, 0–1

    @classmethod
    def load(cls, path: Optional[Path] = None) -> "VoiceStyle":
        try:
            data = json.loads((path or style_path()).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        known = {f.name for f in fields(cls)}
        style = cls(**{k: v for k, v in data.items() if k in known})
        style.pitch = float(min(1.0, max(0.6, style.pitch)))
        for name in ("metallic", "robot", "bass", "echo"):
            setattr(style, name, float(min(1.0, max(0.0, getattr(style, name)))))
        return style

    def save(self, path: Optional[Path] = None) -> None:
        path = path or style_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")


def style_path() -> Path:
    return Path.home() / ".openjarvis" / "jarvis_voice_style.json"


def _resample(x: np.ndarray, factor: float) -> np.ndarray:
    """Stretch ``x`` to ``len(x) * factor`` samples (linear interpolation)."""
    n = max(1, int(round(len(x) * factor)))
    src = np.linspace(0.0, len(x) - 1, n)
    return np.interp(src, np.arange(len(x)), x).astype(np.float32)


def _delay(x: np.ndarray, samples: int) -> np.ndarray:
    out = np.zeros_like(x)
    if 0 < samples < len(x):
        out[samples:] = x[:-samples]
    return out


def _lowpass(x: np.ndarray, rate: int, cutoff: float) -> np.ndarray:
    """Short windowed-sinc FIR low-pass (vectorised, no SciPy needed)."""
    taps = int(rate / cutoff) | 1
    n = np.arange(taps) - taps // 2
    kernel = np.sinc(2 * cutoff / rate * n) * np.hanning(taps)
    kernel /= kernel.sum()
    return np.convolve(x, kernel.astype(np.float32), mode="same").astype(np.float32)


def apply_style(samples: np.ndarray, rate: int, style: VoiceStyle) -> np.ndarray:
    """Apply the JARVIS colouring to mono float samples in [-1, 1].

    ``samples`` must already be synthesized ``style.pitch`` times faster
    than normal; it is stretched back here, which lowers the pitch.
    """
    x = samples.astype(np.float32)
    if style.pitch < 0.999:
        x = _resample(x, 1.0 / style.pitch)
    if style.bass > 0:
        x = x + style.bass * _lowpass(x, rate, 260.0)
    if style.metallic > 0:
        x = x + style.metallic * _delay(x, int(rate * 0.0042))
    if style.robot > 0:
        t = np.arange(len(x), dtype=np.float32) / rate
        x = x * (1.0 - style.robot + style.robot * np.sin(2 * np.pi * 34.0 * t))
    if style.echo > 0:
        x = x + style.echo * _delay(x, int(rate * 0.055))
    peak = float(np.max(np.abs(x))) if len(x) else 0.0
    if peak > 0:
        x = x * (0.89 / peak)  # about -1 dBFS
    return x.astype(np.float32)


__all__ = ["VoiceStyle", "apply_style", "style_path"]
