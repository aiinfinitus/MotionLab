"""Dobras deterministicas de TTS para homologacao offline.

Estas fixtures produzem WAV sintetico para testar mecanica de audio/render.
Elas nao medem voz real, nao sao sincronizacao valida de produto e nunca
substituem timestamps medidos do TTS/alinhamento.
"""

from __future__ import annotations

import asyncio
import math
import wave
from dataclasses import dataclass, field
from pathlib import Path
from struct import pack

EDGE_TTS_PROVIDER_KIND = "online-optional"
EDGE_TTS_PROVIDER_NAME = "Microsoft Edge TTS"

# Duracoes estaveis usadas ao substituir o boundary nos testes legados.
EDGE_CASE_DURATIONS: dict[str, float] = {
    "Olá, esta é uma narração de teste.": 4.0,
    "Teste.": 1.2,
    "Narração da cena 1.": 1.5,
    "Narração da cena 2.": 2.0,
    "Texto de narração da cena número 1.": 1.5,
    "Texto de narração da cena número 2.": 3.0,
    "Teste de narração.": 1.5,
    "Texto de narração longo o suficiente para termos tempo de cancelar o processamento.": 4.0,
}


class TtsProviderError(RuntimeError):
    """Falha controlada da dobra de TTS."""


class TtsTimeoutError(TtsProviderError):
    """Timeout explicito na dobra de TTS."""


class TtsCancelledError(TtsProviderError):
    """Cancelamento explicito, distinguivel de falha de rede/provider."""


def write_sine_wav(path: str | Path, duration_sec: float, *, frequency: float = 440.0,
                   sample_rate: int = 44100) -> Path:
    """Escreve WAV PCM pequeno e valido, suficiente para ffprobe/medicao."""
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    frames = max(1, int(duration_sec * sample_rate))
    amplitude = 9000
    with wave.open(str(output), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        for index in range(frames):
            value = int(amplitude * math.sin(2 * math.pi * frequency * index / sample_rate))
            wav.writeframesraw(pack("<h", value))
    return output


@dataclass
class SyntheticTtsBoundary:
    """Boundary fake com o mesmo shape async de ``generate_tts_audio``."""

    default_duration_sec: float = 1.5
    delay_sec: float = 0.0
    calls: list[dict[str, str]] = field(default_factory=list)
    uses_edge_tts: bool = False

    def duration_for(self, text: str) -> float:
        return EDGE_CASE_DURATIONS.get(text, self.default_duration_sec)

    async def generate(self, text: str, voice: str, output_path: str) -> str:
        if not text.strip():
            raise TtsProviderError("texto vazio para TTS sintetico")
        self.calls.append({"text": text, "voice": voice})
        if self.delay_sec:
            await asyncio.sleep(self.delay_sec)
        write_sine_wav(output_path, self.duration_for(text))
        return output_path

    async def generate_with_timeout(self, text: str, voice: str, output_path: str,
                                    timeout_sec: float) -> str:
        try:
            return await asyncio.wait_for(
                self.generate(text, voice, output_path), timeout=timeout_sec
            )
        except asyncio.TimeoutError as exc:
            raise TtsTimeoutError("timeout controlado na dobra de TTS") from exc

    async def generate_cancellable(self, text: str, voice: str, output_path: str,
                                   cancelled_check) -> str:
        if cancelled_check():
            raise TtsCancelledError("cancelamento controlado antes da sintese")
        result = await self.generate(text, voice, output_path)
        if cancelled_check():
            raise TtsCancelledError("cancelamento controlado durante a sintese")
        return result


async def generate_tts_audio_fixture(text: str, voice: str, output_path: str) -> str:
    """Funcao solta compativel com a assinatura usada pelo shell legado."""
    return await SyntheticTtsBoundary().generate(text, voice, output_path)
