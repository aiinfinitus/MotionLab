"""Testes offline do boundary Edge TTS usando dobra deterministica."""

from __future__ import annotations

import asyncio
import wave

import pytest

from motionlab.testing.network_guard import edge_tts_real_allowed
from motionlab.testing.tts_fixtures import (
    EDGE_TTS_PROVIDER_KIND,
    SyntheticTtsBoundary,
    TtsCancelledError,
    TtsProviderError,
    TtsTimeoutError,
)


def test_edge_tts_is_explicitly_online_optional_provider():
    assert EDGE_TTS_PROVIDER_KIND == "online-optional"
    assert edge_tts_real_allowed() is False


def test_synthetic_tts_success_generates_measurable_wav(tmp_path):
    boundary = SyntheticTtsBoundary()
    out = tmp_path / "tts.wav"
    asyncio.run(boundary.generate("Teste.", "pt-BR-FranciscaNeural", str(out)))
    assert out.exists() and out.stat().st_size > 44
    with wave.open(str(out), "rb") as wav:
        duration = wav.getnframes() / wav.getframerate()
    assert duration == pytest.approx(1.2, abs=0.02)
    assert boundary.calls == [{"text": "Teste.", "voice": "pt-BR-FranciscaNeural"}]
    assert boundary.uses_edge_tts is False


def test_synthetic_tts_failure_is_specific(tmp_path):
    boundary = SyntheticTtsBoundary()
    with pytest.raises(TtsProviderError, match="texto vazio"):
        asyncio.run(boundary.generate(" ", "voice", str(tmp_path / "out.wav")))


def test_synthetic_tts_timeout_is_specific(tmp_path):
    boundary = SyntheticTtsBoundary(delay_sec=0.05)
    with pytest.raises(TtsTimeoutError):
        asyncio.run(boundary.generate_with_timeout(
            "Teste.", "voice", str(tmp_path / "out.wav"), timeout_sec=0.001
        ))


def test_synthetic_tts_cancellation_is_not_generic_network_failure(tmp_path):
    boundary = SyntheticTtsBoundary()
    out = tmp_path / "cancelled.wav"
    with pytest.raises(TtsCancelledError):
        asyncio.run(boundary.generate_cancellable(
            "Teste.", "voice", str(out), cancelled_check=lambda: True
        ))
    assert not out.exists()
