"""
video_normalizer — Normaliza clipes MP4 para parâmetros compatíveis antes da união.
"""

import os
from typing import Callable, Optional

from slide_render.exceptions import FFmpegError
from slide_render.ffmpeg_runner import run_ffmpeg
from slide_render.models import SlideVideoRenderSettings


def normalize_video(
    input_path: str,
    output_path: str,
    settings: Optional[SlideVideoRenderSettings] = None,
    progress_callback: Optional[Callable[[int], None]] = None,
    job_id: Optional[str] = None,
    cancelled_check: Optional[Callable[[], bool]] = None,
) -> str:
    """
    Normaliza um vídeo para a configuração padrão do projeto.
    - resolução 1920x1080
    - proporção 16:9
    - 30fps
    - codec H.264, pixel yuv420p
    - áudio AAC, 48kHz, estéreo
    - modo 'contain' com fundo preto ou configurado
    """
    settings = settings or SlideVideoRenderSettings()

    width = settings.width
    height = settings.height
    bg = settings.bg_color if settings.bg_color else "black"

    video_filter = (
        f"fps={settings.fps},"
        f"scale={width}:{height}:force_original_aspect_ratio=decrease:in_range=auto:out_range=tv,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:{bg},"
        f"format=yuv420p"
    )

    # -map explícito: alinha com probe_media(), que considera o PRIMEIRO
    # stream de vídeo e o PRIMEIRO stream de áudio. A seleção automática do
    # FFmpeg poderia escolher outra faixa por disposition=default/canais
    # (R2D). O '?' mantém vídeos sem áudio válidos.
    cmd = [
        "ffmpeg",
        "-y",
        "-i", input_path,
        "-map", "0:v:0",
        "-map", "0:a:0?",
        "-vf", video_filter,
        "-r", str(settings.fps),
        "-c:v", settings.video_codec,
        "-pix_fmt", settings.pixel_format,
        "-color_range", "tv",
        "-colorspace", "bt709",
        "-color_primaries", "bt709",
        "-color_trc", "bt709",
        "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
        "-vsync", "cfr",
        "-preset", "fast",
        "-crf", "22",
        "-c:a", settings.audio_codec,
        "-ar", str(settings.audio_sample_rate),
        "-ac", str(settings.audio_channels),
        "-movflags", settings.movflags,
        output_path,
    ]

    run_ffmpeg(cmd, output_path, job_id=job_id, cancelled_check=cancelled_check)

    if progress_callback:
        progress_callback(100)

    return output_path
