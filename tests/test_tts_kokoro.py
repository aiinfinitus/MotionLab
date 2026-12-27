"""Testes unitarios deterministicos e fail-closed da integracao local Kokoro (T5).

Roda 100% offline na CI sem exigir kokoro-onnx ou modelos binarios instalados,
usando um backend dublê deterministico e o guarda de rede da fundacao.
"""

from __future__ import annotations

import math
from pathlib import Path
import unicodedata
import wave

import pytest

from motionlab.contracts.loaders import ContractError
from motionlab.director.rules import plan_with_rules
from motionlab.tts import (
    KOKORO_CAPABILITIES,
    KOKORO_VOICES,
    PINNED_KOKORO_ASSETS,
    KokoroAssetError,
    KokoroConfig,
    KokoroEngine,
    KokoroInputError,
    KokoroSynthesisError,
    KokoroUnavailableError,
    default_voice_for_language,
    inspect_wav_file,
    list_voices,
    normalize_voice,
    resolve_kokoro_assets,
    synthesize_brief_narrations,
    synthesize_narration,
)


class _DeterministicFakeBackend:
    """Dublê deterministico que produz senoide pura proporcional ao texto."""

    def __init__(self, sample_rate: int = 24000) -> None:
        self.sample_rate = sample_rate
        self.calls: list[dict] = []

    def create(self, text: str, *, voice: str, speed: float, lang: str):
        self.calls.append({"text": text, "voice": voice, "speed": speed, "lang": lang})
        frame_count = max(2400, int((len(text) * 400) / speed))
        samples = [
            0.25 * math.sin(2.0 * math.pi * 440.0 * i / self.sample_rate)
            for i in range(frame_count)
        ]
        return samples, self.sample_rate


def test_kokoro_capabilities_explicitly_declare_no_word_timestamps():
    assert KOKORO_CAPABILITIES.provider == "kokoro-onnx"
    assert KOKORO_CAPABILITIES.requires_network is False
    assert KOKORO_CAPABILITIES.supports_segment_duration is True
    assert KOKORO_CAPABILITIES.supports_word_timestamps is False
    assert KOKORO_CAPABILITIES.supports_phoneme_timestamps is False
    assert KOKORO_CAPABILITIES.timing_precision == "segment_global_only"
    assert "T6" in KOKORO_CAPABILITIES.word_alignment_handoff


@pytest.mark.parametrize(
    "raw,expected_id,expected_lang",
    [
        ("pf_dora", "pf_dora", "pt-br"),
        ("kokoro:pf_dora", "pf_dora", "pt-br"),
        ("KOKORO:pm_alex", "pm_alex", "pt-br"),
        ("af_heart", "af_heart", "en-us"),
        ("kokoro:am_michael", "am_michael", "en-us"),
        ("ef_dora", "ef_dora", "es"),
    ],
)
def test_normalize_voice_accepts_closed_vocabulary_with_or_without_prefix(raw, expected_id, expected_lang):
    spec = normalize_voice(raw)
    assert spec.voice_id == expected_id
    assert spec.lang == expected_lang


@pytest.mark.parametrize("bad_voice", ["", "   ", "kokoro:", "unknown_voice", "edge:pt-BR-AntonioNeural"])
def test_normalize_voice_rejects_unknown_voices_fail_closed(bad_voice):
    with pytest.raises(KokoroInputError):
        normalize_voice(bad_voice)


def test_default_voice_and_list_voices_cover_roadmap_languages():
    assert default_voice_for_language("pt-BR").voice_id == "pf_dora"
    assert default_voice_for_language("en-US").voice_id == "af_heart"
    assert default_voice_for_language("es-ES").voice_id == "ef_dora"
    assert len(list_voices("pt-BR")) == 3
    assert len(list_voices("en-US")) == 4
    assert len(list_voices("es-ES")) == 3
    assert len(list_voices()) == len(KOKORO_VOICES) == 13
    with pytest.raises(KokoroInputError):
        default_voice_for_language("fr-FR")


def test_synthesize_narration_writes_valid_wav_preserves_unicode_and_is_deterministic(tmp_path: Path):
    text = "Atenção: 80% das medições (R$ 12,50) preservam Unicode — NFD/NFC e pontuação!"
    nfd_text = unicodedata.normalize("NFD", text)
    backend = _DeterministicFakeBackend()

    out1 = tmp_path / "scene_a.wav"
    out2 = tmp_path / "scene_b.wav"
    res1 = synthesize_narration(nfd_text, out1, voice="kokoro:pf_dora", speed=1.0, backend=backend)
    res2 = synthesize_narration(nfd_text, out2, voice="pf_dora", speed=1.0, backend=backend)

    # Texto-fonte preservado literalmente (inclusive bytes NFD)
    assert res1.source_text == nfd_text
    assert res1.source_text.encode("utf-8") == nfd_text.encode("utf-8")
    # WAV valido, deterministico e medido
    assert out1.is_file()
    assert res1.audio.sample_rate_hz == 24000
    assert res1.audio.channels == 1
    assert res1.audio.sample_width_bytes == 2
    assert res1.audio.frame_count > 0
    assert res1.audio.duration_ms > 0
    assert res1.audio.sha256 == res2.audio.sha256
    assert res1.audio == inspect_wav_file(out1)
    # Sem timestamps por palavra estimados (PO-T5-12)
    assert res1.timing_precision == "segment_global_only"
    assert res1.word_timestamps_available is False
    assert res1.word_timestamps is None
    assert res1.phoneme_timestamps is None

    with wave.open(str(out1), "rb") as wf:
        assert wf.getframerate() == 24000
        assert wf.getnchannels() == 1
        assert wf.getnframes() == res1.audio.frame_count


def test_synthesize_brief_narrations_preserves_scene_order_and_source_text(tmp_path: Path):
    script = (
        "Introdução ao fluxo determinístico do MotionLab.\n\n"
        "1. Primeiro passo com 42% de ganho.\n"
        "2. Segundo passo com medição real."
    )
    brief = plan_with_rules(script, language="pt-BR")
    backend = _DeterministicFakeBackend()

    result = synthesize_brief_narrations(brief, tmp_path / "audio", backend=backend)
    assert result.language == "pt-BR"
    assert result.voice_id == "pf_dora"
    assert result.capabilities == KOKORO_CAPABILITIES
    assert [seg.scene_id for seg in result.segments] == [s["id"] for s in brief["scenes"]]
    assert [seg.source_text for seg in result.segments] == [s["narration"] for s in brief["scenes"]]
    assert result.total_duration_ms == sum(seg.audio.duration_ms for seg in result.segments)
    assert all(seg.wav_path.is_file() for seg in result.segments)
    assert all(seg.word_timestamps is None and not seg.word_timestamps_available for seg in result.segments)


@pytest.mark.parametrize(
    "bad_text",
    [
        "",
        "   \n\t  ",
        "Texto com\x00nul byte",
        "a" * 901,
    ],
)
def test_invalid_narration_text_fails_closed(tmp_path: Path, bad_text: str):
    backend = _DeterministicFakeBackend()
    with pytest.raises(KokoroInputError):
        synthesize_narration(bad_text, tmp_path / "bad.wav", voice="pf_dora", backend=backend)
    assert not (tmp_path / "bad.wav").exists()


@pytest.mark.parametrize("bad_speed", [0.0, 0.49, 2.01, -1.0, float("nan"), float("inf"), True])
def test_invalid_speed_fails_closed(tmp_path: Path, bad_speed):
    backend = _DeterministicFakeBackend()
    with pytest.raises(KokoroInputError):
        synthesize_narration("Texto valido.", tmp_path / "bad.wav", voice="pf_dora", speed=bad_speed, backend=backend)


def test_invalid_brief_fails_closed_before_synthesis(tmp_path: Path):
    backend = _DeterministicFakeBackend()
    with pytest.raises(ContractError):
        synthesize_brief_narrations({"version": "1", "scenes": []}, tmp_path, backend=backend)
    assert backend.calls == []


def test_missing_or_corrupted_assets_fail_closed_with_sanitized_errors(tmp_path: Path):
    missing_model = tmp_path / "kokoro-v1.0.onnx"
    missing_voices = tmp_path / "voices-v1.0.bin"
    cfg = KokoroConfig(model_path=missing_model, voices_path=missing_voices)

    with pytest.raises(KokoroAssetError) as exc_info:
        resolve_kokoro_assets(cfg)
    # Erro sanitizado nao vaza caminho absoluto do sistema
    assert str(tmp_path) not in str(exc_info.value)

    # Arquivo com tamanho incorreto falha fechado no hash/size check
    missing_model.write_bytes(b"corrupted-model")
    missing_voices.write_bytes(b"corrupted-voices")
    with pytest.raises(KokoroAssetError) as exc_info2:
        resolve_kokoro_assets(cfg)
    assert str(tmp_path) not in str(exc_info2.value)
    assert PINNED_KOKORO_ASSETS["model_fp32"].filename in str(exc_info2.value)


def test_backend_returning_non_finite_or_empty_samples_fails_closed(tmp_path: Path):
    class _NanBackend:
        def create(self, text: str, *, voice: str, speed: float, lang: str):
            return [0.0, float("nan"), 0.1], 24000

    class _EmptyBackend:
        def create(self, text: str, *, voice: str, speed: float, lang: str):
            return [], 24000

    with pytest.raises(KokoroSynthesisError):
        synthesize_narration("Teste.", tmp_path / "nan.wav", backend=_NanBackend())
    with pytest.raises(KokoroSynthesisError):
        synthesize_narration("Teste.", tmp_path / "empty.wav", backend=_EmptyBackend())
    assert not (tmp_path / "nan.wav").exists()
    assert not (tmp_path / "empty.wav").exists()


def test_unavailable_runtime_raises_sanitized_error(tmp_path: Path):
    model = tmp_path / "custom.onnx"
    voices = tmp_path / "custom.bin"
    model.write_bytes(b"fake-onnx")
    voices.write_bytes(b"fake-voices")

    def _raise_unavailable(_m: Path, _v: Path):
        raise KokoroUnavailableError("Runtime local kokoro-onnx indisponivel neste ambiente Python.")

    engine = KokoroEngine(
        KokoroConfig(model_path=model, voices_path=voices, verify_hashes=False),
        backend_factory=_raise_unavailable,
    )
    with pytest.raises(KokoroUnavailableError):
        engine.synthesize_segment("Ola mundo.", tmp_path / "u.wav", voice="pf_dora")
