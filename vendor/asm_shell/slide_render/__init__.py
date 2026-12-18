"""
slide_render — Motor de cenas de vídeo MP4 do AnimatedSlidesMaker.

Importa clipes MP4 produzidos externamente, associa narração, ajusta duração,
normaliza e une em um vídeo final.
"""

from slide_render.models import VideoScene, SlideVideoRenderSettings
from slide_render.media_probe import probe_media
from slide_render.video_normalizer import normalize_video
from slide_render.scene_renderer import render_scene
from slide_render.project_renderer import render_project
from slide_render.exceptions import SlideRenderError, ProbeError, FFmpegError

__all__ = [
    "VideoScene",
    "SlideVideoRenderSettings",
    "probe_media",
    "normalize_video",
    "render_scene",
    "render_project",
    "SlideRenderError",
    "ProbeError",
    "FFmpegError",
]
