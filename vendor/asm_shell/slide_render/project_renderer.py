"""
project_renderer — Une cenas individuais em um vídeo final.
"""

import os
from typing import Callable, List, Optional

from slide_render.background_music import (
    BackgroundMusicConfig,
    mix_background_music,
)
from slide_render.exceptions import FFmpegError
from slide_render.ffmpeg_runner import FFmpegCancelledError, run_ffmpeg
from slide_render.models import SlideVideoRenderSettings, VideoScene
from slide_render.transitions import (
    merge_scenes_with_transitions,
    needs_transition_path,
)


def render_project(
    scenes: List[VideoScene],
    output_dir: str,
    settings: SlideVideoRenderSettings,
    progress_callback: Optional[Callable[[int], None]] = None,
    music_config: Optional[BackgroundMusicConfig] = None,
    cancelled_check: Optional[Callable[[], bool]] = None,
    job_id: Optional[str] = None,
) -> str:
    """
    Une todas as cenas renderizadas em um vídeo final.

    Retorna o caminho do vídeo final.
    """
    if not scenes:
        raise FFmpegError("Nenhuma cena para renderizar.")

    if cancelled_check and cancelled_check():
        raise FFmpegCancelledError("Renderização cancelada.")

    if progress_callback:
        progress_callback(80)

    # Ordena cenas e valida que todas foram renderizadas
    sorted_scenes = sorted(scenes, key=lambda s: s.order)
    rendered_paths = []
    for scene in sorted_scenes:
        if not scene.rendered_video_path or not os.path.exists(scene.rendered_video_path):
            raise FFmpegError(f"Cena {scene.id} não foi renderizada.")
        rendered_paths.append(scene.rendered_video_path)

    # FAST PATH: todas as boundaries cut/0 → concat demuxer estável.
    # TRANSITION PATH: alguma transição real → mixed filter graph (Fase 8).
    os.makedirs(output_dir, exist_ok=True)
    temp_merged = os.path.join(output_dir, "merged_temp.mp4")

    if needs_transition_path(sorted_scenes):
        merge_scenes_with_transitions(
            sorted_scenes,
            rendered_paths,
            temp_merged,
            settings,
            job_id=job_id,
            cancelled_check=cancelled_check,
        )
    else:
        concat_file = os.path.join(output_dir, "concat.txt")
        _write_concat_file(rendered_paths, concat_file)

        # Re-encode para garantir padrão uniforme (H.264, yuv420p, 30fps, faststart, bt709)
        concat_cmd = [
            "ffmpeg",
            "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", concat_file,
            "-c:v", settings.video_codec,
            "-pix_fmt", settings.pixel_format,
            "-color_range", "tv",
            "-colorspace", "bt709",
            "-color_primaries", "bt709",
            "-color_trc", "bt709",
            "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
            "-r", str(settings.fps),
            "-vsync", "cfr",
            "-c:a", settings.audio_codec,
            "-ar", str(settings.audio_sample_rate),
            "-ac", str(settings.audio_channels),
            "-movflags", settings.movflags,
            temp_merged,
        ]
        run_ffmpeg(concat_cmd, temp_merged, job_id=job_id, cancelled_check=cancelled_check)

    if cancelled_check and cancelled_check():
        raise FFmpegCancelledError("Renderização cancelada.")

    if progress_callback:
        progress_callback(90)

    # Aplica música de fundo se configurada — arquivo ausente é erro
    # explícito, nunca fallback silencioso para "sem música"
    final_output = os.path.join(output_dir, "final.mp4")
    if music_config and music_config.path:
        mix_background_music(
            temp_merged,
            music_config.path,
            final_output,
            settings,
            music_config,
            work_dir=output_dir,
            job_id=job_id,
            cancelled_check=cancelled_check,
        )
    else:
        os.replace(temp_merged, final_output)

    if cancelled_check and cancelled_check():
        # Limpa saída parcial em cancelamento
        if os.path.exists(final_output):
            try:
                os.remove(final_output)
            except Exception:
                pass
        raise FFmpegCancelledError("Renderização cancelada.")

    if progress_callback:
        progress_callback(100)

    return final_output


def _write_concat_file(paths: List[str], output_path: str) -> None:
    """Escreve arquivo de lista para concat demuxer do FFmpeg usando paths relativos."""
    concat_dir = os.path.dirname(output_path)
    with open(output_path, "w", encoding="utf-8") as f:
        for p in paths:
            # Paths relativos ao diretório do concat.txt evitam escaping do drive letter no Windows
            rel = os.path.relpath(p, concat_dir)
            rel = rel.replace(os.sep, "/")
            f.write(f"file '{rel}'\n")


