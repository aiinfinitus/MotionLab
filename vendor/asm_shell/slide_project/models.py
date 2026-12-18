"""
Modelos do formato de projeto .asmproj.

Os campos marcados como "transient" (video_missing, expected_*, etc.) são
estado derivado calculado na abertura do projeto — nunca persistidos no arquivo.
"""

from dataclasses import dataclass, field
from typing import List, Optional

ASSET_PATH_TYPES = {"relative", "absolute"}
AUDIO_SOURCES = {"tts", "imported", "original", "silent"}
PLAYBACK_MODES = {"loop", "freeze_last", "trim"}
SUBTITLE_MODES = {"inherit", "auto", "custom", "none"}
MUSIC_SOURCES = {"none", "library", "imported"}

# Fase 8 — enums visuais canônicos por cena (manifesto v4).
# "cut" nunca é enviado ao xfade; "ken_burns" é efeito de cena, não transição.
TRANSITION_TYPES = {"cut", "fade", "slide_left", "slide_right", "zoom"}
MOTION_EFFECTS = {"none", "zoom_in", "zoom_out", "pan_left", "pan_right", "ken_burns"}
COLOR_EFFECTS = {"none", "grayscale", "warm", "cool"}

# Defaults únicos de silêncio de fronteira — compartilhados pelo runtime de
# render (SlideVideoRenderSettings) e pela validação de segurança de áudio.
DEFAULT_SILENCE_BEFORE_SEC = 0.3
DEFAULT_SILENCE_AFTER_SEC = 0.7
# Cap global de transição (gate Fase 8): limita overlap temporal entre cenas.
MAX_TRANSITION_DURATION_SEC = 0.5


@dataclass
class AssetRef:
    """Referência a um arquivo de mídia usado pelo projeto."""

    path: str
    path_type: str = "absolute"  # relative | absolute
    filename: str = ""

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "path_type": self.path_type,
            "filename": self.filename,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "AssetRef":
        return cls(
            path=data["path"],
            path_type=data.get("path_type", "absolute"),
            filename=data.get("filename") or "",
        )


@dataclass
class ProjectScene:
    """Cena do projeto conforme persistida no manifesto .asmproj."""

    id: str
    order: int
    video: Optional[AssetRef] = None
    playback_mode: str = "loop"
    audio_source: str = "tts"  # tts | imported | original | silent
    narration_text: Optional[str] = None
    narration_voice: Optional[str] = "pt-BR-FranciscaNeural"
    audio: Optional[AssetRef] = None
    subtitle_mode: str = "inherit"  # inherit | auto | custom | none
    subtitle_text: Optional[str] = None

    # Fase 8 (v4): transição desta cena PARA a próxima + efeitos internos.
    # A última cena é sempre canonicalizada para cut/0 (sem cena seguinte).
    transition_type: str = "cut"
    transition_duration_sec: float = 0.0
    motion_effect: str = "none"
    color_effect: str = "none"

    # Fase 9B1 (v5): metadados de narração importada via pacote v2 —
    # {scene_id, lead_in_ms, tail_hold_ms, timing, attachment} ou None.
    # Contratos JSON validados (ASMNarrationTiming/Attachment v1);
    # nenhum path de arquivo é persistido aqui.
    narration: Optional[dict] = None

    # Estado derivado na abertura — nunca serializado
    video_missing: bool = False
    audio_missing: bool = False
    expected_video_path: Optional[str] = None
    expected_audio_path: Optional[str] = None
    resolved_video_path: Optional[str] = None
    resolved_audio_path: Optional[str] = None

    def to_dict(self) -> dict:
        d = {
            "id": self.id,
            "order": self.order,
            "video": self.video.to_dict() if self.video else None,
            "playback_mode": self.playback_mode,
            "audio_source": self.audio_source,
            "narration_text": self.narration_text,
            "narration_voice": self.narration_voice,
            "audio": self.audio.to_dict() if self.audio else None,
            "subtitle_mode": self.subtitle_mode,
            "subtitle_text": self.subtitle_text,
            "transition_type": self.transition_type,
            "transition_duration_sec": self.transition_duration_sec,
            "motion_effect": self.motion_effect,
            "color_effect": self.color_effect,
        }
        if self.narration is not None:
            d["narration"] = self.narration
        return d

    @classmethod
    def from_dict(cls, data: dict) -> "ProjectScene":
        video = data.get("video")
        audio = data.get("audio")
        return cls(
            id=data["id"],
            order=data["order"],
            video=AssetRef.from_dict(video) if isinstance(video, dict) else None,
            playback_mode=data.get("playback_mode", "loop"),
            audio_source=data.get("audio_source", "tts"),
            narration_text=data.get("narration_text"),
            narration_voice=data.get("narration_voice") or "pt-BR-FranciscaNeural",
            audio=AssetRef.from_dict(audio) if isinstance(audio, dict) else None,
            subtitle_mode=data.get("subtitle_mode", "inherit"),
            subtitle_text=data.get("subtitle_text"),
            transition_type=data.get("transition_type", "cut"),
            transition_duration_sec=data.get("transition_duration_sec", 0.0),
            motion_effect=data.get("motion_effect", "none"),
            color_effect=data.get("color_effect", "none"),
            narration=data.get("narration"),
        )


@dataclass
class ProjectMusic:
    """Configuração global de música de fundo do projeto (manifesto v3)."""

    source: str = "none"  # none | library | imported
    library_id: Optional[str] = None
    asset: Optional[AssetRef] = None
    volume: float = 0.50
    ducking_enabled: bool = True
    fade_in_sec: float = 1.0
    fade_out_sec: float = 2.0

    # Estado derivado na abertura — nunca serializado
    music_missing: bool = False
    expected_music_path: Optional[str] = None
    resolved_music_path: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "library_id": self.library_id,
            "asset": self.asset.to_dict() if self.asset else None,
            "volume": self.volume,
            "ducking_enabled": self.ducking_enabled,
            "fade_in_sec": self.fade_in_sec,
            "fade_out_sec": self.fade_out_sec,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ProjectMusic":
        asset = data.get("asset")
        return cls(
            source=data.get("source", "none"),
            library_id=data.get("library_id"),
            asset=AssetRef.from_dict(asset) if isinstance(asset, dict) else None,
            volume=data.get("volume", 0.50),
            ducking_enabled=data.get("ducking_enabled", True),
            fade_in_sec=data.get("fade_in_sec", 1.0),
            fade_out_sec=data.get("fade_out_sec", 2.0),
        )


@dataclass
class SlideProject:
    """Projeto de vídeo de slides persistível como .asmproj."""

    id: str
    name: str
    created_at: str
    updated_at: str
    settings: dict = field(default_factory=dict)
    scenes: List[ProjectScene] = field(default_factory=list)
    music: ProjectMusic = field(default_factory=ProjectMusic)

    # Diretório do manifesto — preenchido ao abrir/salvar, nunca serializado
    project_dir: Optional[str] = None
