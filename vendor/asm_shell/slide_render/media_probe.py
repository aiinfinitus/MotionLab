"""
media_probe — Inspeção de arquivos de mídia via FFprobe.
"""

import json
import math
import os
import subprocess
from typing import Any, Dict, Optional

from utils.ffmpeg_resolver import get_ffprobe_path
from slide_render.exceptions import ProbeError


def _ffprobe_bin() -> str:
    """Delega ao resolver central (autoridade única ffmpeg/ffprobe)."""
    return get_ffprobe_path()


def _run_ffprobe(path: str, *extra_args: str) -> Dict[str, Any]:
    """Executa FFprobe e retorna o JSON parseado."""
    ffprobe = _ffprobe_bin()
    cmd = [
        ffprobe,
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        *extra_args,
        path,
    ]
    try:
        creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=60,
            creationflags=creation_flags,
        )
        if proc.returncode != 0:
            raise ProbeError(f"FFprobe falhou para {path}: {proc.stderr}")
        return json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise ProbeError(f"FFprobe retornou JSON inválido para {path}: {exc}")
    except Exception as exc:
        raise ProbeError(f"Não foi possível inspecionar {path}: {exc}")


def probe_media(path: str) -> Dict[str, Any]:
    """
    Retorna dicionário normalizado com informações essenciais do arquivo de mídia.
    """
    if not os.path.exists(path):
        raise ProbeError(f"Arquivo não encontrado: {path}")
    if os.path.getsize(path) == 0:
        raise ProbeError(f"Arquivo vazio: {path}")

    data = _run_ffprobe(path)
    format_info = data.get("format") or {}
    streams = data.get("streams") or []

    video_stream: Dict[str, Any] = next((s for s in streams if s.get("codec_type") == "video"), {})
    audio_stream: Dict[str, Any] = next((s for s in streams if s.get("codec_type") == "audio"), {})

    duration = _parse_float(format_info.get("duration"))
    if duration is None or duration <= 0:
        duration = _parse_float(video_stream.get("duration"))
    if duration is None or duration <= 0:
        # Fallback: duração via nb_frames / r_frame_rate
        nb_frames = _parse_int(video_stream.get("nb_frames"))
        fps = _parse_fps(video_stream.get("r_frame_rate"))
        if nb_frames and fps:
            duration = nb_frames / fps

    width = _parse_int(video_stream.get("width"))
    height = _parse_int(video_stream.get("height"))
    rotation = _parse_int(video_stream.get("tags", {}).get("rotate") or video_stream.get("side_data_list", [{}])[0].get("rotation"))

    if rotation in (90, 270, -90, -270) and width and height:
        width, height = height, width

    # Duração VISUAL do stream de vídeo (diferente de duration_sec, que é a
    # duração do container — pode ser dominada pela faixa de áudio).
    # stream.duration > duration_ts*time_base > nb_frames/fps > duration_sec.
    video_duration_sec = 0.0
    if video_stream:
        video_duration_sec = _stream_duration_sec(video_stream)
        if video_duration_sec <= 0:
            nb_frames = _parse_int(video_stream.get("nb_frames"))
            fps = _parse_fps(video_stream.get("r_frame_rate"))
            if nb_frames and fps:
                video_duration_sec = nb_frames / fps
        if video_duration_sec <= 0:
            video_duration_sec = duration or 0.0

    # Duração da faixa de áudio: stream.duration > duration_ts*time_base >
    # format.duration/duration_sec. Sem stream de áudio → 0.0.
    audio_duration_sec = 0.0
    if audio_stream:
        audio_duration_sec = _stream_duration_sec(audio_stream)
        if audio_duration_sec <= 0:
            audio_duration_sec = duration or 0.0

    return {
        "path": path,
        "format_name": format_info.get("format_name", ""),
        "duration_sec": duration or 0.0,
        "video_duration_sec": video_duration_sec,
        "audio_duration_sec": audio_duration_sec,
        "width": width,
        "height": height,
        "fps": _parse_fps(video_stream.get("r_frame_rate")) or 30.0,
        "video_codec": video_stream.get("codec_name", ""),
        "audio_codec": audio_stream.get("codec_name", ""),
        "audio_sample_rate_hz": _parse_int(audio_stream.get("sample_rate")) or 0,
        "audio_channels": _parse_int(audio_stream.get("channels")) or 0,
        "has_audio": bool(audio_stream),
        "rotation": rotation or 0,
        "nb_streams": len(streams),
        "bit_rate": _parse_int(format_info.get("bit_rate")),
    }


def _stream_duration_sec(stream: Dict[str, Any]) -> float:
    """Duração de um stream: `duration` ou `duration_ts * time_base`."""
    duration = _parse_float(stream.get("duration"))
    if duration is not None and math.isfinite(duration) and duration > 0:
        return duration
    duration_ts = _parse_float(stream.get("duration_ts"))
    time_base = _parse_fps(stream.get("time_base"))
    if (duration_ts is not None and math.isfinite(duration_ts) and duration_ts > 0
            and time_base is not None and math.isfinite(time_base) and time_base > 0):
        return duration_ts * time_base
    return 0.0


def _parse_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(value)
    except (ValueError, TypeError):
        return None


def _parse_int(value: Any) -> Optional[int]:
    if value is None:
        return None
    try:
        return int(value)
    except (ValueError, TypeError):
        return None


def _parse_fps(value: Any) -> Optional[float]:
    """Converte string 'num/den' ou float para FPS."""
    if not value:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        if "/" in value:
            try:
                num, den_str = value.split("/", 1)
                den = float(den_str)
                return float(num) / den if den else 0.0
            except (ValueError, ZeroDivisionError):
                return None
        try:
            return float(value)
        except ValueError:
            return None
    return None
