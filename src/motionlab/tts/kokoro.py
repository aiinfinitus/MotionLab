"""Motor local offline de narracao Kokoro ONNX para o MotionLab (T5).

Principios inviolaveis:
- 100% offline: nenhuma chamada de rede, API externa ou chave de nuvem.
- Fail-closed: entradas invalidas, vozes desconhecidas, modelos ausentes ou
  corrompidos (tamanho/SHA-256) abortam com erros sanitizados (sem vazar
  caminhos absolutos ou stacktraces).
- Texto-fonte soberano: a narracao original (Unicode, pontuacao, ordem) e
  preservada literalmente sem mutacao.
- Integridade temporal (PO-T5-12): kokoro-onnx 0.4.7 produz apenas forma de
  onda e taxa de amostragem, sem timestamps de palavra ou fonema. Nenhum
  tempo por palavra e estimado; alinhamento forcado local fica para T6.
- Dependencia opcional sob demanda (PO-T5-11): kokoro_onnx e importado apenas
  quando a sintese real e invocada; testes unitarios e CI permanecem stdlib.
"""

from __future__ import annotations

import array
from dataclasses import dataclass
import hashlib
import logging
import math
import os
from pathlib import Path
import threading
import time
from typing import Any, Callable, Iterable, Protocol
import wave

from ..contracts.loaders import validate_brief

logger = logging.getLogger(__name__)

KOKORO_PREFIX = "kokoro:"
MIN_SPEED = 0.5
MAX_SPEED = 2.0
MAX_SEGMENT_NARRATION_CHARS = 900
DEFAULT_SAMPLE_RATE_HZ = 24000
_WAV_CHANNELS = 1
_WAV_SAMPLE_WIDTH_BYTES = 2


class KokoroError(RuntimeError):
    """Erro base sanitizado do motor local Kokoro."""

    code: str = "KOKORO_ERROR"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code


class KokoroInputError(KokoroError, ValueError):
    """Entrada de narracao, voz, idioma ou velocidade invalida."""

    code = "KOKORO_INVALID_INPUT"


class KokoroAssetError(KokoroError):
    """Modelo ou arquivo de vozes Kokoro ausente, invalido ou com hash divergente."""

    code = "KOKORO_ASSET_ERROR"


class KokoroUnavailableError(KokoroError):
    """Runtime local opcional kokoro-onnx indisponivel neste ambiente Python."""

    code = "KOKORO_RUNTIME_UNAVAILABLE"


class KokoroSynthesisError(KokoroError):
    """Falha durante a sintese local ou geracao/validacao do WAV."""

    code = "KOKORO_SYNTHESIS_FAILED"


@dataclass(frozen=True)
class KokoroVoice:
    """Especificacao fechada de voz Kokoro suportada."""

    voice_id: str
    lang: str
    bcp47: str
    label: str


@dataclass(frozen=True)
class KokoroModelSpec:
    """Especificacao verificavel de artefato binario Kokoro."""

    filename: str
    size_bytes: int
    sha256: str


@dataclass(frozen=True)
class KokoroCapabilities:
    """Declaracao empirica e contratual de capacidades do backend Kokoro."""

    provider: str = "kokoro-onnx"
    requires_network: bool = False
    supports_segment_duration: bool = True
    supports_word_timestamps: bool = False
    supports_phoneme_timestamps: bool = False
    timing_precision: str = "segment_global_only"
    word_alignment_handoff: str = "T6_LOCAL_FORCED_ALIGNMENT_FASTER_WHISPER"


KOKORO_CAPABILITIES = KokoroCapabilities()

# Registro fechado alinhado ao doador vendor/asm_shell/engine/kokoro_tts.py
KOKORO_VOICES: dict[str, KokoroVoice] = {
    "pf_dora": KokoroVoice("pf_dora", "pt-br", "pt-BR", "Dora - PT-BR Feminina"),
    "pm_alex": KokoroVoice("pm_alex", "pt-br", "pt-BR", "Alex - PT-BR Masculina"),
    "pm_santa": KokoroVoice("pm_santa", "pt-br", "pt-BR", "Papai Noel - PT-BR Masculina"),
    "af_heart": KokoroVoice("af_heart", "en-us", "en-US", "Heart - Ingles US Feminina"),
    "af_bella": KokoroVoice("af_bella", "en-us", "en-US", "Bella - Ingles US Feminina"),
    "af_nicole": KokoroVoice("af_nicole", "en-us", "en-US", "Nicole - Ingles US Feminina"),
    "am_michael": KokoroVoice("am_michael", "en-us", "en-US", "Michael - Ingles US Masculina"),
    "bf_emma": KokoroVoice("bf_emma", "en-gb", "en-GB", "Emma - Ingles UK Feminina"),
    "ef_dora": KokoroVoice("ef_dora", "es", "es-ES", "Dora - Espanhol Feminina"),
    "em_alex": KokoroVoice("em_alex", "es", "es-ES", "Alex - Espanhol Masculina"),
    "em_santa": KokoroVoice("em_santa", "es", "es-ES", "Papai Noel - Espanhol Masculina"),
    "if_sara": KokoroVoice("if_sara", "it", "it-IT", "Sara - Italiano Feminina"),
    "im_nicola": KokoroVoice("im_nicola", "it", "it-IT", "Nicola - Italiano Masculina"),
}

DEFAULT_VOICES_BY_LANGUAGE: dict[str, str] = {
    "pt-BR": "pf_dora",
    "pt-br": "pf_dora",
    "en-US": "af_heart",
    "en-us": "af_heart",
    "en-GB": "bf_emma",
    "en-gb": "bf_emma",
    "es-ES": "ef_dora",
    "es": "ef_dora",
    "it-IT": "if_sara",
    "it": "if_sara",
}

SUPPORTED_LANGUAGES: tuple[str, ...] = ("pt-BR", "en-US", "es-ES", "en-GB", "it-IT")

# Hashes oficiais verificados da release thewh1teagle/kokoro-onnx model-files-v1.0 (PO-T5-09)
PINNED_KOKORO_ASSETS: dict[str, KokoroModelSpec] = {
    "model_fp32": KokoroModelSpec(
        filename="kokoro-v1.0.onnx",
        size_bytes=325_532_387,
        sha256="7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5",
    ),
    "voices": KokoroModelSpec(
        filename="voices-v1.0.bin",
        size_bytes=28_214_398,
        sha256="bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
    ),
}


@dataclass(frozen=True)
class KokoroConfig:
    """Configuracao imutavel do motor local Kokoro."""

    model_path: Path | None = None
    voices_path: Path | None = None
    verify_hashes: bool = True


@dataclass(frozen=True)
class MeasuredAudioProperties:
    """Propriedades medidas diretamente do arquivo WAV produzido."""

    sample_rate_hz: int
    channels: int
    sample_width_bytes: int
    frame_count: int
    duration_ms: int
    duration_seconds: float
    size_bytes: int
    sha256: str


@dataclass(frozen=True)
class NarrationSegmentResult:
    """Resultado medido da sintese de um segmento/cena de narracao."""

    scene_id: str
    source_text: str
    voice_id: str
    lang: str
    speed: float
    wav_path: Path
    audio: MeasuredAudioProperties
    timing_precision: str
    word_timestamps_available: bool
    word_timestamps: None
    phoneme_timestamps: None
    elapsed_ms: int


@dataclass(frozen=True)
class NarrationSynthesisResult:
    """Resultado consolidado da sintese de um VisualBrief completo."""

    language: str
    voice_id: str
    speed: float
    capabilities: KokoroCapabilities
    segments: tuple[NarrationSegmentResult, ...]
    total_duration_ms: int
    total_elapsed_ms: int


class KokoroBackendProtocol(Protocol):
    """Protocolo minimo do backend de sintese (real ou dublê deterministico)."""

    def create(
        self,
        text: str,
        *,
        voice: str,
        speed: float,
        lang: str,
    ) -> tuple[Iterable[float], int]: ...


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def list_voices(language: str | None = None) -> list[KokoroVoice]:
    """Lista vozes suportadas, opcionalmente filtradas por idioma BCP-47 ou Kokoro."""
    voices = list(KOKORO_VOICES.values())
    if language is None:
        return voices
    key = language.strip().lower()
    return [v for v in voices if v.bcp47.lower() == key or v.lang.lower() == key]


def normalize_voice(voice: str) -> KokoroVoice:
    """Valida e resolve um identificador de voz Kokoro no vocabulario fechado."""
    if not isinstance(voice, str):
        raise KokoroInputError("Identificador de voz Kokoro deve ser texto.")
    raw = voice.strip()
    if raw.lower().startswith(KOKORO_PREFIX):
        raw = raw[len(KOKORO_PREFIX) :].strip()
    if raw not in KOKORO_VOICES:
        raise KokoroInputError(f"Voz Kokoro desconhecida: {raw or '<vazia>'}.")
    return KOKORO_VOICES[raw]


def default_voice_for_language(language: str) -> KokoroVoice:
    """Seleciona a voz padrao deterministica para um idioma suportado."""
    if not isinstance(language, str) or not language.strip():
        raise KokoroInputError("Idioma de narracao nao informado.")
    key = language.strip()
    voice_id = DEFAULT_VOICES_BY_LANGUAGE.get(key) or DEFAULT_VOICES_BY_LANGUAGE.get(key.lower())
    if not voice_id:
        raise KokoroInputError(f"Idioma sem voz Kokoro padrao configurada: {key}.")
    return KOKORO_VOICES[voice_id]


def _validate_narration_text(text: str, *, max_chars: int = MAX_SEGMENT_NARRATION_CHARS) -> str:
    if not isinstance(text, str):
        raise KokoroInputError("Texto de narracao deve ser string.")
    if "\x00" in text:
        raise KokoroInputError("Texto de narracao contem caractere NUL invalido.")
    if not text.strip():
        raise KokoroInputError("Texto de narracao vazio nao pode ser sintetizado.")
    if len(text) > max_chars:
        raise KokoroInputError(
            f"Texto de narracao excede o limite de {max_chars} caracteres por segmento."
        )
    return text


def _validate_speed(speed: float) -> float:
    if isinstance(speed, bool) or not isinstance(speed, (int, float)):
        raise KokoroInputError("Velocidade de fala deve ser numerica.")
    value = float(speed)
    if not math.isfinite(value) or value < MIN_SPEED or value > MAX_SPEED:
        raise KokoroInputError(
            f"Velocidade de fala fora do intervalo permitido ({MIN_SPEED} a {MAX_SPEED})."
        )
    return value


def _verify_asset_file(path: Path, spec: KokoroModelSpec | None, *, label: str) -> Path:
    if not path.exists():
        raise KokoroAssetError(f"Artefato local Kokoro ausente: {label}.")
    if path.is_symlink() or not path.is_file():
        raise KokoroAssetError(f"Artefato local Kokoro invalido (nao e arquivo regular): {label}.")
    size = path.stat().st_size
    if size <= 0:
        raise KokoroAssetError(f"Artefato local Kokoro vazio: {label}.")
    if spec is not None:
        if size != spec.size_bytes:
            raise KokoroAssetError(
                f"Tamanho divergente no artefato Kokoro {spec.filename} ({size} != {spec.size_bytes})."
            )
        digest = _sha256_file(path)
        if digest != spec.sha256:
            raise KokoroAssetError(f"SHA-256 divergente no artefato Kokoro {spec.filename}.")
    return path


def resolve_kokoro_assets(config: KokoroConfig | None = None) -> tuple[Path, Path]:
    """Resolve e valida (fail-closed) os binarios locais do Kokoro sem acesso a rede."""
    cfg = config or KokoroConfig()
    default_dir = _repo_root() / "assets" / "kokoro"

    model_env = os.environ.get("KOKORO_MODEL_PATH", "").strip()
    voices_env = os.environ.get("KOKORO_VOICES_PATH", "").strip()

    model_path = (
        Path(cfg.model_path)
        if cfg.model_path is not None
        else (Path(model_env) if model_env else default_dir / PINNED_KOKORO_ASSETS["model_fp32"].filename)
    )
    voices_path = (
        Path(cfg.voices_path)
        if cfg.voices_path is not None
        else (Path(voices_env) if voices_env else default_dir / PINNED_KOKORO_ASSETS["voices"].filename)
    )

    model_spec = (
        PINNED_KOKORO_ASSETS["model_fp32"]
        if cfg.verify_hashes and model_path.name == PINNED_KOKORO_ASSETS["model_fp32"].filename
        else None
    )
    voices_spec = (
        PINNED_KOKORO_ASSETS["voices"]
        if cfg.verify_hashes and voices_path.name == PINNED_KOKORO_ASSETS["voices"].filename
        else None
    )

    verified_model = _verify_asset_file(model_path, model_spec, label="model")
    verified_voices = _verify_asset_file(voices_path, voices_spec, label="voices")
    return verified_model, verified_voices


def _float_samples_to_pcm16_bytes(samples: Iterable[float]) -> bytes:
    """Converte amostras float [-1.0, 1.0] para PCM 16-bit little-endian usando stdlib."""
    pcm = array.array("h")
    for raw in samples:
        value = float(raw)
        if not math.isfinite(value):
            raise KokoroSynthesisError("Forma de onda sintetizada contem amostra nao finita.")
        if value > 1.0:
            value = 1.0
        elif value < -1.0:
            value = -1.0
        pcm.append(int(round(value * 32767.0)))
    if not pcm:
        raise KokoroSynthesisError("Sintese Kokoro produziu audio sem amostras.")
    if array.array("h", [1]).tobytes() != b"\x01\x00":
        pcm.byteswap()
    return pcm.tobytes()


def _write_pcm16_wav_atomic(output_path: Path, pcm_bytes: bytes, sample_rate_hz: int) -> None:
    if not isinstance(sample_rate_hz, int) or sample_rate_hz <= 0:
        raise KokoroSynthesisError("Taxa de amostragem invalida retornada pelo sintetizador.")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_name(f".{output_path.name}.tmp")
    try:
        with wave.open(str(tmp_path), "wb") as wav_file:
            wav_file.setnchannels(_WAV_CHANNELS)
            wav_file.setsampwidth(_WAV_SAMPLE_WIDTH_BYTES)
            wav_file.setframerate(sample_rate_hz)
            wav_file.writeframes(pcm_bytes)
        os.replace(tmp_path, output_path)
    except KokoroError:
        raise
    except Exception as exc:
        logger.debug("Falha interna ao gravar WAV: %s", type(exc).__name__)
        raise KokoroSynthesisError("Falha ao gravar arquivo WAV local.") from None
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def inspect_wav_file(wav_path: Path | str) -> MeasuredAudioProperties:
    """Mede propriedades reais de um arquivo WAV diretamente do cabeçalho e frames."""
    path = Path(wav_path)
    if not path.is_file():
        raise KokoroSynthesisError("Arquivo WAV esperado nao existe apos a sintese.")
    size_bytes = path.stat().st_size
    if size_bytes <= 44:
        raise KokoroSynthesisError("Arquivo WAV gerado e invalido ou vazio.")
    try:
        with wave.open(str(path), "rb") as wav_file:
            channels = wav_file.getnchannels()
            sample_width = wav_file.getsampwidth()
            sample_rate = wav_file.getframerate()
            frame_count = wav_file.getnframes()
    except wave.Error:
        raise KokoroSynthesisError("Arquivo gerado nao possui cabecalho RIFF/WAVE valido.") from None
    if channels <= 0 or sample_width <= 0 or sample_rate <= 0 or frame_count <= 0:
        raise KokoroSynthesisError("Arquivo WAV possui parametros de audio invalidos.")
    duration_seconds = frame_count / float(sample_rate)
    duration_ms = max(1, int(round(duration_seconds * 1000.0)))
    return MeasuredAudioProperties(
        sample_rate_hz=sample_rate,
        channels=channels,
        sample_width_bytes=sample_width,
        frame_count=frame_count,
        duration_ms=duration_ms,
        duration_seconds=round(duration_seconds, 6),
        size_bytes=size_bytes,
        sha256=_sha256_file(path),
    )


def _create_real_kokoro_backend(model_path: Path, voices_path: Path) -> KokoroBackendProtocol:
    """Carrega kokoro-onnx sob demanda em modo estritamente offline."""
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    try:
        from kokoro_onnx import Kokoro  # type: ignore[import-not-found]
    except Exception:
        raise KokoroUnavailableError(
            "Runtime local kokoro-onnx indisponivel neste ambiente Python."
        ) from None
    try:
        return Kokoro(str(model_path), str(voices_path))
    except Exception as exc:
        logger.debug("Falha ao inicializar Kokoro: %s", type(exc).__name__)
        raise KokoroAssetError(
            "Nao foi possivel inicializar o modelo local Kokoro com os artefatos informados."
        ) from None


class KokoroEngine:
    """Motor local de narracao Kokoro com carregamento preguiçoso e thread-safe."""

    capabilities: KokoroCapabilities = KOKORO_CAPABILITIES

    def __init__(
        self,
        config: KokoroConfig | None = None,
        *,
        backend: KokoroBackendProtocol | None = None,
        backend_factory: Callable[[Path, Path], KokoroBackendProtocol] | None = None,
    ) -> None:
        self._config = config or KokoroConfig()
        self._backend = backend
        self._backend_factory = backend_factory or _create_real_kokoro_backend
        self._lock = threading.Lock()

    def _get_backend(self) -> KokoroBackendProtocol:
        if self._backend is not None:
            return self._backend
        with self._lock:
            if self._backend is not None:
                return self._backend
            model_path, voices_path = resolve_kokoro_assets(self._config)
            self._backend = self._backend_factory(model_path, voices_path)
            return self._backend

    def synthesize_segment(
        self,
        text: str,
        output_path: Path | str,
        *,
        voice: str,
        speed: float = 1.0,
        scene_id: str = "s01",
        max_chars: int = MAX_SEGMENT_NARRATION_CHARS,
    ) -> NarrationSegmentResult:
        """Sintetiza uma narracao em WAV local e mede suas propriedades reais."""
        source_text = _validate_narration_text(text, max_chars=max_chars)
        voice_spec = normalize_voice(voice)
        valid_speed = _validate_speed(speed)
        dest = Path(output_path)

        backend = self._get_backend()
        t0 = time.perf_counter()
        try:
            samples, sample_rate = backend.create(
                source_text.strip(),
                voice=voice_spec.voice_id,
                speed=valid_speed,
                lang=voice_spec.lang,
            )
        except KokoroError:
            raise
        except Exception as exc:
            logger.debug("Falha interna na sintese Kokoro (%s)", type(exc).__name__)
            raise KokoroSynthesisError("Falha na sintese local Kokoro.") from None

        pcm_bytes = _float_samples_to_pcm16_bytes(samples)
        _write_pcm16_wav_atomic(dest, pcm_bytes, int(sample_rate))
        measured = inspect_wav_file(dest)
        elapsed_ms = int(round((time.perf_counter() - t0) * 1000.0))

        return NarrationSegmentResult(
            scene_id=scene_id,
            source_text=source_text,
            voice_id=voice_spec.voice_id,
            lang=voice_spec.lang,
            speed=valid_speed,
            wav_path=dest,
            audio=measured,
            timing_precision=self.capabilities.timing_precision,
            word_timestamps_available=False,
            word_timestamps=None,
            phoneme_timestamps=None,
            elapsed_ms=elapsed_ms,
        )

    def synthesize_brief(
        self,
        brief: dict[str, Any],
        output_dir: Path | str,
        *,
        voice: str | None = None,
        speed: float = 1.0,
    ) -> NarrationSynthesisResult:
        """Valida um VisualBrief v1 e sintetiza todas as cenas em ordem narrativa exata."""
        validate_brief(brief)
        language = str(brief["language"])
        voice_spec = normalize_voice(voice) if voice is not None else default_voice_for_language(language)
        valid_speed = _validate_speed(speed)
        out_root = Path(output_dir)
        out_root.mkdir(parents=True, exist_ok=True)

        t0 = time.perf_counter()
        segments: list[NarrationSegmentResult] = []
        for scene in brief["scenes"]:
            scene_id = str(scene["id"])
            narration = str(scene["narration"])
            wav_path = out_root / f"{scene_id}.wav"
            seg = self.synthesize_segment(
                narration,
                wav_path,
                voice=voice_spec.voice_id,
                speed=valid_speed,
                scene_id=scene_id,
            )
            segments.append(seg)
        total_elapsed_ms = int(round((time.perf_counter() - t0) * 1000.0))
        total_duration_ms = sum(seg.audio.duration_ms for seg in segments)
        return NarrationSynthesisResult(
            language=language,
            voice_id=voice_spec.voice_id,
            speed=valid_speed,
            capabilities=self.capabilities,
            segments=tuple(segments),
            total_duration_ms=total_duration_ms,
            total_elapsed_ms=total_elapsed_ms,
        )


def synthesize_narration(
    text: str,
    output_path: Path | str,
    *,
    voice: str = "pf_dora",
    speed: float = 1.0,
    scene_id: str = "s01",
    config: KokoroConfig | None = None,
    backend: KokoroBackendProtocol | None = None,
) -> NarrationSegmentResult:
    """Atalho funcional para sintetizar uma narracao unica em WAV local."""
    engine = KokoroEngine(config=config, backend=backend)
    return engine.synthesize_segment(
        text,
        output_path,
        voice=voice,
        speed=speed,
        scene_id=scene_id,
    )


def synthesize_brief_narrations(
    brief: dict[str, Any],
    output_dir: Path | str,
    *,
    voice: str | None = None,
    speed: float = 1.0,
    config: KokoroConfig | None = None,
    backend: KokoroBackendProtocol | None = None,
) -> NarrationSynthesisResult:
    """Atalho funcional para sintetizar todas as cenas de um VisualBrief v1 validado."""
    engine = KokoroEngine(config=config, backend=backend)
    return engine.synthesize_brief(brief, output_dir, voice=voice, speed=speed)
