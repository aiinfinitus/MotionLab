"""
Modelos de dados provisórios para cenas de vídeo do AnimatedSlidesMaker.
"""

from dataclasses import dataclass, field
from typing import Optional

from slide_project.models import (
    DEFAULT_SILENCE_AFTER_SEC,
    DEFAULT_SILENCE_BEFORE_SEC,
)


@dataclass
class VideoScene:
    """Representa uma cena composta por um clipe MP4 e sua narração."""

    id: str
    order: int
    source_video_path: str
    narration_text: Optional[str] = None
    narration_voice: Optional[str] = "pt-BR-FranciscaNeural"
    narration_audio_path: Optional[str] = None
    source_duration_sec: Optional[float] = None
    narration_duration_sec: Optional[float] = None
    output_duration_sec: Optional[float] = None
    rendered_video_path: Optional[str] = None
    # Fase 8: transição desta cena PARA a próxima + efeitos internos.
    transition_type: str = "cut"
    transition_duration_sec: float = 0.0
    motion_effect: str = "none"
    color_effect: str = "none"
    keep_original_audio: bool = False
    use_imported_audio: bool = False
    playback_mode: str = "loop"  # loop | freeze_last | trim
    subtitle_mode: str = "inherit"  # inherit | auto | custom | none
    subtitle_text: Optional[str] = None
    # Fase 9B2: bloco narration v5 validado ({scene_id, lead_in_ms,
    # tail_hold_ms, timing, attachment}). Quando presente, o áudio da
    # cena é a narração do pacote (autoridade temporal), posicionada em
    # lead_in_ms; o vídeo dita a duração da cena.
    narration: Optional[dict] = None

    def __post_init__(self):
        if not self.narration_voice:
            self.narration_voice = "pt-BR-FranciscaNeural"


@dataclass
class SlideVideoRenderSettings:
    """Configurações de renderização de vídeo de slides."""

    width: int = 1920
    height: int = 1080
    fps: int = 30
    video_fit_mode: str = "contain"  # contain | cover | stretch
    short_video_mode: str = "loop"  # loop | freeze
    long_video_mode: str = "cut"  # cut | speed
    silence_before_sec: float = DEFAULT_SILENCE_BEFORE_SEC
    silence_after_sec: float = DEFAULT_SILENCE_AFTER_SEC
    bg_color: str = "black"
    min_scene_duration_sec: float = 2.0
    output_format: str = "mp4"
    video_codec: str = "libx264"
    audio_codec: str = "aac"
    audio_sample_rate: int = 48000
    audio_channels: int = 2
    pixel_format: str = "yuv420p"
    movflags: str = "+faststart"
    normalize_narration: bool = True
    trim_trailing_silence: bool = True
    trailing_silence_keep_sec: float = 0.35
    trailing_silence_threshold_db: float = -45.0
    subtitles_enabled: bool = False
    subtitle_position: str = "bottom"  # bottom
    subtitle_size: str = "medium"  # small | medium | large
    subtitle_background: bool = True
