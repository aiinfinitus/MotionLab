"""Integracao local offline de narracao por voz (Kokoro ONNX) do MotionLab.

Fornece sintese local fail-closed de narracoes para arquivos WAV validos,
com medicao real de propriedades de audio e declaracao explicita de
capacidades temporais (sem estimar timestamps por palavra).
"""

from __future__ import annotations

from .kokoro import (
    DEFAULT_VOICES_BY_LANGUAGE,
    KOKORO_CAPABILITIES,
    KOKORO_PREFIX,
    KOKORO_VOICES,
    PINNED_KOKORO_ASSETS,
    SUPPORTED_LANGUAGES,
    KokoroAssetError,
    KokoroCapabilities,
    KokoroConfig,
    KokoroEngine,
    KokoroError,
    KokoroInputError,
    KokoroModelSpec,
    KokoroSynthesisError,
    KokoroUnavailableError,
    KokoroVoice,
    MeasuredAudioProperties,
    NarrationSegmentResult,
    NarrationSynthesisResult,
    default_voice_for_language,
    inspect_wav_file,
    list_voices,
    normalize_voice,
    resolve_kokoro_assets,
    synthesize_brief_narrations,
    synthesize_narration,
)

__all__ = [
    "DEFAULT_VOICES_BY_LANGUAGE",
    "KOKORO_CAPABILITIES",
    "KOKORO_PREFIX",
    "KOKORO_VOICES",
    "PINNED_KOKORO_ASSETS",
    "SUPPORTED_LANGUAGES",
    "KokoroAssetError",
    "KokoroCapabilities",
    "KokoroConfig",
    "KokoroEngine",
    "KokoroError",
    "KokoroInputError",
    "KokoroModelSpec",
    "KokoroSynthesisError",
    "KokoroUnavailableError",
    "KokoroVoice",
    "MeasuredAudioProperties",
    "NarrationSegmentResult",
    "NarrationSynthesisResult",
    "default_voice_for_language",
    "inspect_wav_file",
    "list_voices",
    "normalize_voice",
    "resolve_kokoro_assets",
    "synthesize_brief_narrations",
    "synthesize_narration",
]
