"""
background_music — Subsistema de música de fundo e mixagem global.

A música é sempre GLOBAL ao projeto: aplicada uma única vez sobre o
merged_temp.mp4 (pós-concatenação de todas as cenas), nunca por cena.

Pipeline da etapa de música:

    probe do vídeo (duração D, has_audio)
    probe da música (stream de áudio, duração)
    normalização loudnorm 2-pass → WAV intermediário no job dir
        (fallback: arquivo original + warning — nunca falha silencioso)
    passada única de mix:
        [1:a]atrim=0:D,afade_in,afade_out,volume  → música preparada
        (ducking ON)  [prepared][foreground]sidechaincompress → ducked
        [foreground][ducked|prepared]amix=inputs=2:duration=first:normalize=0
        → alimiter (teto ~-1 dBFS, sem auto-level)
    -c:v copy · AAC 48 kHz estéreo · -movflags +faststart · -t D

Sem áudio no vídeo (caso defensivo): a música preparada vira a trilha
única, passando por volume, fades e limiter — sem sidechain.
"""

import json
import logging
import os
import subprocess
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from slide_render.exceptions import FFmpegError
from slide_render.ffmpeg_runner import FFmpegCancelledError, run_ffmpeg
from slide_render.media_probe import probe_media
from utils.ffmpeg_resolver import get_ffmpeg_path

logger = logging.getLogger(__name__)

# ── Constantes de mixagem (dev — não expostas na UI nesta fase) ──

# Normalização da música: alvo próprio, abaixo da voz (-16 LUFS)
MUSIC_TARGET_I = -23.0
MUSIC_TARGET_TP = -3.0
MUSIC_TARGET_LRA = 11.0

# Ducking via sidechaincompress — parâmetros validados no gate da Fase 6
DUCK_THRESHOLD = 0.02       # linear (~-34 dBFS)
DUCK_RATIO = 6.0
DUCK_ATTACK_MS = 20.0
DUCK_RELEASE_MS = 500.0
DUCK_DETECTION = "rms"

# Limiter final: teto ~-1 dBFS, sem auto-level (não altera o balanço do mix)
LIMITER_LIMIT = 0.891251
LIMITER_ATTACK_MS = 5.0
LIMITER_RELEASE_MS = 50.0

MUSIC_SOURCES = {"none", "library", "imported"}

DEFAULT_MUSIC_VOLUME = 0.50
DEFAULT_FADE_IN_SEC = 1.0
DEFAULT_FADE_OUT_SEC = 2.0
MAX_FADE_SEC = 10.0


class MusicError(FFmpegError):
    """Erro específico do subsistema de música de fundo."""


@dataclass
class BackgroundMusicConfig:
    """Configuração de runtime da música — distinta do modelo persistido."""

    path: str
    volume: float = DEFAULT_MUSIC_VOLUME
    ducking_enabled: bool = True
    fade_in_sec: float = DEFAULT_FADE_IN_SEC
    fade_out_sec: float = DEFAULT_FADE_OUT_SEC


# ── Biblioteca interna ──

def library_manifest_path() -> str:
    """Caminho do manifesto da biblioteca interna (static/audio/library.json)."""
    from config.settings import BASE_DIR
    return os.path.join(BASE_DIR, "static", "audio", "library.json")


def load_music_library() -> List[Dict[str, Any]]:
    """
    Carrega e valida o manifesto da biblioteca interna.

    Levanta MusicError se o manifesto estiver ausente ou malformado.
    Faixas cujo arquivo não existe são omitidas da lista retornada.
    """
    path = library_manifest_path()
    if not os.path.isfile(path):
        raise MusicError(f"Biblioteca de música não encontrada: {path}")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        raise MusicError(f"Manifesto de biblioteca inválido: {exc}") from exc

    tracks = data.get("tracks")
    if not isinstance(tracks, list):
        raise MusicError("Manifesto de biblioteca sem lista 'tracks'.")

    audio_dir = os.path.dirname(path)
    out = []
    for t in tracks:
        if not isinstance(t, dict):
            continue
        tid, filename, label = t.get("id"), t.get("filename"), t.get("label")
        if not all(isinstance(x, str) and x for x in (tid, filename, label)):
            continue
        track_path = os.path.join(audio_dir, os.path.basename(filename))
        if not os.path.isfile(track_path):
            logger.warning("Faixa da biblioteca sem arquivo: %s", filename)
            continue
        out.append({
            "id": tid,
            "label": label,
            "filename": os.path.basename(filename),
            "license_status": t.get("license_status") or "unconfirmed",
        })
    return out


def resolve_library_track(library_id: str) -> str:
    """
    Resolve um library_id para o caminho absoluto da faixa.

    Apenas IDs presentes no manifesto são aceitos — o backend é a única
    autoridade sobre qual arquivo tocar; o cliente nunca envia filename.
    """
    if not isinstance(library_id, str) or not library_id:
        raise MusicError("library_id inválido.")
    audio_dir = os.path.dirname(library_manifest_path())
    for track in load_music_library():
        if track["id"] == library_id:
            return os.path.join(audio_dir, track["filename"])
    raise MusicError(f"Faixa de biblioteca desconhecida: {library_id}")


# ── Validação e probe ──

def validate_music_file(path: str) -> Dict[str, Any]:
    """
    Valida um arquivo de música para mixagem.

    Erros claros — nunca cai silenciosamente em "sem música":
    arquivo inexistente, sem stream de áudio, duração inválida ou
    arquivo corrompido (ffprobe falha) levantam MusicError.
    """
    if not path or not os.path.isfile(path):
        raise MusicError(f"Arquivo de música não encontrado: {path}")
    try:
        probe = probe_media(path)
    except Exception as exc:
        raise MusicError(f"Arquivo de música inválido ou corrompido: {exc}") from exc
    if not probe.get("has_audio"):
        raise MusicError(f"Arquivo de música não contém stream de áudio: {path}")
    duration = probe.get("duration_sec") or 0.0
    if duration <= 0:
        raise MusicError(f"Arquivo de música com duração inválida: {path}")
    return probe


def _parse_loudnorm_json(stderr_output: str) -> Optional[Dict[str, Any]]:
    """Extrai o bloco JSON do loudnorm print_format=json do stderr."""
    import re
    match = re.search(r"\{[^{}]*\}", stderr_output or "", re.DOTALL)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    required = ["input_i", "input_tp", "input_lra", "input_thresh", "target_offset"]
    return data if all(k in data for k in required) else None


def normalize_music(
    music_path: str,
    output_path: str,
    job_id: Optional[str] = None,
    cancelled_check: Optional[Callable[[], bool]] = None,
) -> str:
    """
    Normaliza a música para MUSIC_TARGET_I/TP/LRA em duas passagens.

    Retorna o caminho do WAV normalizado. Em falha (medição ou aplicação),
    registra warning e retorna o ARQUIVO ORIGINAL — nunca falha
    silenciosamente nem produz arquivo vazio.
    """
    ffmpeg = get_ffmpeg_path()

    if cancelled_check and cancelled_check():
        raise FFmpegCancelledError("Cancelado antes da normalização da música.")

    # Passada 1: medição
    measure_cmd = [
        ffmpeg, "-y",
        "-i", music_path,
        "-af", f"loudnorm=I={MUSIC_TARGET_I}:TP={MUSIC_TARGET_TP}:"
               f"LRA={MUSIC_TARGET_LRA}:print_format=json",
        "-f", "null", "-",
    ]
    try:
        creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        proc = subprocess.run(
            measure_cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=120,
            creationflags=creation_flags,
        )
        if cancelled_check and cancelled_check():
            raise FFmpegCancelledError("Cancelado durante medição loudnorm.")
        if proc.returncode != 0:
            logger.warning("loudnorm (música) medição falhou; usando original.")
            return music_path
        measured = _parse_loudnorm_json(proc.stderr or "")
    except FFmpegCancelledError:
        raise
    except Exception as exc:
        logger.warning("loudnorm (música) medição erro: %s", exc)
        return music_path

    if not measured:
        logger.warning("loudnorm (música): medição ilegível; usando original.")
        return music_path

    # Passada 2: aplicação (linear)
    loudnorm_filter = (
        f"loudnorm=I={MUSIC_TARGET_I}:TP={MUSIC_TARGET_TP}:LRA={MUSIC_TARGET_LRA}:"
        f"measured_I={measured['input_i']}:"
        f"measured_TP={measured['input_tp']}:"
        f"measured_LRA={measured['input_lra']}:"
        f"measured_thresh={measured['input_thresh']}:"
        f"offset={measured['target_offset']}:"
        f"linear=true:print_format=summary"
    )
    cmd = [
        "ffmpeg", "-y",
        "-i", music_path,
        "-af", loudnorm_filter,
        "-ar", "48000",
        "-ac", "2",
        output_path,
    ]
    try:
        run_ffmpeg(cmd, output_path, job_id=job_id, cancelled_check=cancelled_check)
    except FFmpegCancelledError:
        raise
    except Exception as exc:
        logger.warning("loudnorm (música) aplicação falhou: %s", exc)
        return music_path

    logger.info(
        "Música normalizada: input_i=%s → alvo %s LUFS",
        measured.get("input_i"), MUSIC_TARGET_I,
    )
    return output_path


# ── Mixagem ──

def _clamp_fades(
    duration: float,
    fade_in: float,
    fade_out: float,
) -> tuple:
    """
    Garante fade_in/fade_out >= 0 e fade_in + fade_out <= duration.

    Regra determinística: se a soma exceder a duração, ambos são reduzidos
    proporcionalmente (preserva a razão entre os dois).
    """
    fade_in = max(0.0, min(float(fade_in), MAX_FADE_SEC))
    fade_out = max(0.0, min(float(fade_out), MAX_FADE_SEC))
    total = fade_in + fade_out
    if total > duration > 0:
        scale = duration / total
        fade_in *= scale
        fade_out *= scale
    return fade_in, fade_out


def _build_music_chain(
    duration: float,
    volume: float,
    fade_in: float,
    fade_out: float,
) -> str:
    """
    Monta a cadeia de filtros da música preparada (input [1:a]):
    trim na duração → fade-in → fade-out → ganho do usuário.
    """
    parts = [f"atrim=0:{duration:.6f}"]
    if fade_in > 0:
        parts.append(f"afade=t=in:st=0:d={fade_in:.6f}")
    if fade_out > 0:
        parts.append(f"afade=t=out:st={max(0.0, duration - fade_out):.6f}:d={fade_out:.6f}")
    parts.append(f"volume={volume:.6f}")
    return ",".join(parts)


def mix_background_music(
    video_path: str,
    music_path: str,
    output_path: str,
    settings,
    config: BackgroundMusicConfig,
    work_dir: str,
    job_id: Optional[str] = None,
    cancelled_check: Optional[Callable[[], bool]] = None,
) -> str:
    """
    Aplica música de fundo sobre o vídeo concatenado do projeto.

    video_path: merged_temp.mp4 (vídeo final sem música).
    music_path: arquivo de música já validado (library ou imported).
    work_dir: diretório temporário do job para o WAV normalizado.
    """
    if cancelled_check and cancelled_check():
        raise FFmpegCancelledError("Cancelado antes da mixagem de música.")

    # Erros explícitos — música configurada nunca é ignorada silenciosamente
    video_probe = probe_media(video_path)
    duration = video_probe.get("duration_sec") or 0.0
    if duration <= 0:
        raise MusicError(f"Vídeo de entrada com duração inválida: {video_path}")
    has_video_audio = bool(video_probe.get("has_audio"))

    music_probe = validate_music_file(music_path)
    music_duration = music_probe.get("duration_sec") or 0.0

    # Normalização em WAV intermediário dentro do job dir
    os.makedirs(work_dir, exist_ok=True)
    normalized_path = os.path.join(work_dir, "music_normalized.wav")
    prepared_src = normalize_music(
        music_path, normalized_path,
        job_id=job_id, cancelled_check=cancelled_check,
    )

    fade_in, fade_out = _clamp_fades(duration, config.fade_in_sec, config.fade_out_sec)
    music_chain = _build_music_chain(duration, config.volume, fade_in, fade_out)

    # Loop via demuxer apenas quando a música é mais curta que o vídeo —
    # sem aloop: stream_loop já entrega input infinito; atrim limita a saída.
    needs_loop = music_duration < duration
    music_input = (
        ["-stream_loop", "-1", "-i", prepared_src]
        if needs_loop else ["-i", prepared_src]
    )

    if has_video_audio:
        if config.ducking_enabled:
            filter_complex = (
                f"[0:a]asplit[voice][sc];"
                f"[1:a]{music_chain}[mus];"
                f"[mus][sc]sidechaincompress="
                f"threshold={DUCK_THRESHOLD}:ratio={DUCK_RATIO}:"
                f"attack={DUCK_ATTACK_MS}:release={DUCK_RELEASE_MS}:"
                f"detection={DUCK_DETECTION}[ducked];"
                f"[voice][ducked]amix=inputs=2:duration=first:normalize=0[mix]"
            )
        else:
            filter_complex = (
                f"[1:a]{music_chain}[mus];"
                f"[0:a][mus]amix=inputs=2:duration=first:normalize=0[mix]"
            )
        filter_complex += (
            f";[mix]alimiter=limit={LIMITER_LIMIT}:attack={LIMITER_ATTACK_MS}:"
            f"release={LIMITER_RELEASE_MS}:level=false[aout]"
        )
    else:
        # Sem áudio no vídeo: música preparada vira a trilha (sem sidechain)
        filter_complex = (
            f"[1:a]{music_chain},"
            f"alimiter=limit={LIMITER_LIMIT}:attack={LIMITER_ATTACK_MS}:"
            f"release={LIMITER_RELEASE_MS}:level=false[aout]"
        )

    cmd = [
        "ffmpeg", "-y",
        "-i", video_path,
        *music_input,
        "-filter_complex", filter_complex,
        "-map", "0:v",
        "-map", "[aout]",
        "-c:v", "copy",
        "-c:a", settings.audio_codec,
        "-ar", str(settings.audio_sample_rate),
        "-ac", str(settings.audio_channels),
        "-movflags", settings.movflags,
        "-t", f"{duration:.6f}",
        output_path,
    ]

    run_ffmpeg(cmd, output_path, job_id=job_id, cancelled_check=cancelled_check)
    return output_path
