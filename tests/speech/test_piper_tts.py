"""Piper voice backend: voice resolution and health without the model."""

from __future__ import annotations

from openjarvis.speech.piper_tts import DEFAULT_VOICE, PiperTTSBackend


def test_unknown_voice_ids_use_the_default(tmp_path):
    (tmp_path / f"{DEFAULT_VOICE}.onnx").write_bytes(b"x")
    (tmp_path / "pt_BR-outra-low.onnx").write_bytes(b"x")
    backend = PiperTTSBackend(voices_path=str(tmp_path))
    assert backend._voice_name("pm_alex") == DEFAULT_VOICE
    assert backend._voice_name("pt_BR-outra-low") == "pt_BR-outra-low"
    assert backend.available_voices() == [DEFAULT_VOICE, "pt_BR-outra-low"]


def test_not_healthy_without_the_voice_file(tmp_path):
    assert not PiperTTSBackend(voices_path=str(tmp_path)).health()
