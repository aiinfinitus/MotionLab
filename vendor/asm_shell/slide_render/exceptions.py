"""
Exceções do motor de cenas de vídeo.
"""


class SlideRenderError(Exception):
    """Erro genérico do motor slide_render."""


class ProbeError(SlideRenderError):
    """Falha ao inspecionar arquivo de mídia."""


class FFmpegError(SlideRenderError):
    """Falha em comando FFmpeg."""


class InvalidMediaError(SlideRenderError):
    """Arquivo de mídia inválido ou corrompido."""
