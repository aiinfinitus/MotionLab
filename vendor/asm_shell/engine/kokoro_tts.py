"""
Optional local Kokoro TTS backend.

This module is intentionally isolated from Edge TTS. Kokoro voices use the
``kokoro:<voice_id>`` value prefix, so the feature can be removed or disabled
without changing the existing Edge voice flow.
"""

from __future__ import annotations

import os
import subprocess
import threading
from dataclasses import dataclass

import soundfile as sf

from config.settings import KOKORO_MODEL_PATH, KOKORO_VOICES_PATH
from utils.ffmpeg_resolver import get_ffmpeg_path

KOKORO_PREFIX = "kokoro:"


@dataclass(frozen=True)
class KokoroVoice:
    voice_id: str
    lang: str
    label: str


KOKORO_VOICES: dict[str, KokoroVoice] = {
    "pf_dora": KokoroVoice("pf_dora", "pt-br", "Dora - PT-BR Feminina"),
    "pm_alex": KokoroVoice("pm_alex", "pt-br", "Alex - PT-BR Masculina"),
    "pm_santa": KokoroVoice("pm_santa", "pt-br", "Papai Noel - PT-BR Masculina"),
    "af_heart": KokoroVoice("af_heart", "en-us", "Heart - Ingles US Feminina"),
    "af_bella": KokoroVoice("af_bella", "en-us", "Bella - Ingles US Feminina"),
    "af_nicole": KokoroVoice("af_nicole", "en-us", "Nicole - Ingles US Feminina"),
    "am_michael": KokoroVoice("am_michael", "en-us", "Michael - Ingles US Masculina"),
    "bf_emma": KokoroVoice("bf_emma", "en-gb", "Emma - Ingles UK Feminina"),
    "ef_dora": KokoroVoice("ef_dora", "es", "Dora - Espanhol Feminina"),
    "em_alex": KokoroVoice("em_alex", "es", "Alex - Espanhol Masculina"),
    "em_santa": KokoroVoice("em_santa", "es", "Papai Noel - Espanhol Masculina"),
    "if_sara": KokoroVoice("if_sara", "it", "Sara - Italiano Feminina"),
    "im_nicola": KokoroVoice("im_nicola", "it", "Nicola - Italiano Masculina"),
}

_kokoro_instance = None
_kokoro_lock = threading.Lock()


def is_kokoro_voice(voice: str | None) -> bool:
    return str(voice or "").strip().lower().startswith(KOKORO_PREFIX)


def normalize_kokoro_voice(voice: str) -> KokoroVoice:
    raw = str(voice or "").strip()
    voice_id = raw[len(KOKORO_PREFIX) :] if raw.lower().startswith(KOKORO_PREFIX) else raw
    voice_id = voice_id.strip()
    if voice_id not in KOKORO_VOICES:
        available = ", ".join(sorted(KOKORO_VOICES))
        raise ValueError(f"Voz Kokoro desconhecida: {voice_id}. Disponiveis: {available}")
    return KOKORO_VOICES[voice_id]


def _get_kokoro():
    global _kokoro_instance
    if _kokoro_instance is not None:
        return _kokoro_instance

    with _kokoro_lock:
        if _kokoro_instance is not None:
            return _kokoro_instance

        if not os.path.exists(KOKORO_MODEL_PATH) or not os.path.exists(KOKORO_VOICES_PATH):
            raise FileNotFoundError(
                "Modelos Kokoro nao encontrados. Configure KOKORO_MODEL_PATH e "
                "KOKORO_VOICES_PATH ou coloque kokoro-v1.0.fp16.onnx e "
                "voices-v1.0.bin em assets/kokoro."
            )

        try:
            from kokoro_onnx import Kokoro
        except Exception as exc:
            raise RuntimeError(
                "Dependencia kokoro-onnx nao instalada. Instale kokoro-onnx, "
                f"onnxruntime e soundfile para usar vozes Kokoro. Detalhe: {exc}"
            ) from exc

        _kokoro_instance = Kokoro(KOKORO_MODEL_PATH, KOKORO_VOICES_PATH)
        return _kokoro_instance


def _convert_wav_to_mp3(wav_path: str, output_path: str) -> None:
    ffmpeg_exe = get_ffmpeg_path()
    tmp_out = output_path + ".tmp.mp3"
    creation_flags = 0
    if os.name == "nt":
        creation_flags = 0x08000000

    cmd = [
        ffmpeg_exe,
        "-y",
        "-i",
        wav_path,
        "-ar",
        "44100",
        "-ac",
        "2",
        "-ab",
        "192k",
        "-acodec",
        "libmp3lame",
        tmp_out,
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=180, creationflags=creation_flags)
    if proc.returncode != 0 or not os.path.exists(tmp_out):
        err = proc.stderr.decode("utf-8", errors="replace")
        raise RuntimeError(f"FFmpeg falhou ao converter Kokoro para MP3: {err}")

    if os.path.exists(output_path):
        os.remove(output_path)
    os.replace(tmp_out, output_path)


def generate_kokoro_tts_audio(text: str, voice: str, output_path: str, speed: float = 1.0) -> str:
    clean_text = str(text or "").strip()
    if not clean_text:
        raise ValueError("Texto vazio para Kokoro TTS.")

    voice_spec = normalize_kokoro_voice(voice)
    kokoro = _get_kokoro()

    wav_path = output_path + ".kokoro.wav"
    try:
        audio, sample_rate = kokoro.create(
            clean_text,
            voice=voice_spec.voice_id,
            lang=voice_spec.lang,
            speed=speed,
        )
        sf.write(wav_path, audio, sample_rate)
        _convert_wav_to_mp3(wav_path, output_path)
    finally:
        for path in (wav_path, output_path + ".tmp.mp3"):
            if os.path.exists(path):
                try:
                    os.remove(path)
                except Exception:
                    pass

    if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
        raise FileNotFoundError(f"Arquivo Kokoro nao gerado: {output_path}")
    return output_path
