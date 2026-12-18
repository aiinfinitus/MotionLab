"""
effects — Efeitos visuais por cena (Fase 8).

Os efeitos são aplicados DENTRO de uma cena, sobre a timeline final
(após fit/playback/setpts e ANTES das legendas). Nunca recebem strings
arbitrárias: enum canônico → template interno de filtro.

Motion:
    none, zoom_in, zoom_out, pan_left, pan_right, ken_burns

Color:
    none, grayscale, warm, cool

Provas no FFmpeg 7.1 (gate 8A):
    - zoompan com d=1 mantém vídeo animado e não reinicia em loops;
    - scale ~110% + crop dinâmico produz pan sem revelar bordas;
    - colortemperature produz warm/cool; colorbalance ficou inerte
      nesta build e não é usado.
"""

from typing import Optional

from slide_project.models import COLOR_EFFECTS, MOTION_EFFECTS
from slide_render.exceptions import FFmpegError

# Zoom sutil determinístico: 100% → ~108% (ou inverso) na timeline final.
_ZOOM_RANGE = 0.08
# Overscan para pan: vídeo escalado ~10% acima do canvas antes do crop.
_PAN_OVERSCAN = 1.10

# Temperaturas calibradas no FFmpeg 7.1 sobre cinza neutro 128:
#   4500K → RGB (128, 109, 94)  — warm claro
#   8500K → RGB (105, 111, 128) — cool claro
# colorbalance/huesaturation mostraram-se inertes nesta build (gate 8A).
_WARM_TEMPERATURE = 4500
_COOL_TEMPERATURE = 8500


def _even(value: float) -> int:
    """Dimensão par — exigida por yuv420p."""
    return max(2, int(round(value / 2)) * 2)


def build_motion_filter(
    effect: str,
    width: int,
    height: int,
    fps: int,
    duration_sec: float,
) -> Optional[str]:
    """
    Retorna o filtro de movimento para a cena, ou None para 'none'.

    O efeito opera sobre a timeline FINAL da cena (frame 'on'/'t' globais):
    loop não reinicia o efeito; freeze_last continua movendo a câmera
    sobre o frame congelado; trim termina junto com target_duration.
    """
    if effect not in MOTION_EFFECTS:
        raise FFmpegError(f"motion_effect inválido: {effect!r}")
    if effect == "none":
        return None

    frames = max(1, int(round(duration_sec * fps)))
    dur = f"{duration_sec:.6f}"

    if effect == "zoom_in":
        return (
            f"zoompan=z='min(1+{_ZOOM_RANGE}*on/{frames},{1 + _ZOOM_RANGE})':"
            f"d=1:s={width}x{height}:fps={fps}"
        )
    if effect == "zoom_out":
        return (
            f"zoompan=z='max({1 + _ZOOM_RANGE}-{_ZOOM_RANGE}*on/{frames},1.0)':"
            f"d=1:s={width}x{height}:fps={fps}"
        )
    if effect in ("pan_left", "pan_right"):
        ow, oh = _even(width * _PAN_OVERSCAN), _even(height * _PAN_OVERSCAN)
        # pan_left: janela desliza da direita para a esquerda (x decresce);
        # pan_right: da esquerda para a direita (x cresce). y centrado.
        x = f"(in_w-out_w)*(1-t/{dur})" if effect == "pan_left" \
            else f"(in_w-out_w)*t/{dur}"
        return (
            f"scale={ow}:{oh},"
            f"crop={width}:{height}:x='{x}':y='(in_h-out_h)/2'"
        )
    # ken_burns: zoom suave 100→108% + drift horizontal determinístico
    # sobre o vídeo inteiro (nunca congela o primeiro frame).
    return (
        f"zoompan=z='min(1+{_ZOOM_RANGE}*on/{frames},{1 + _ZOOM_RANGE})':"
        f"x='(iw-iw/zoom)*(0.3+0.4*on/{frames})':"
        f"y='(ih-ih/zoom)*0.5':"
        f"d=1:s={width}x{height}:fps={fps}"
    )


def build_color_filter(effect: str) -> Optional[str]:
    """Retorna o filtro de cor para a cena, ou None para 'none'."""
    if effect not in COLOR_EFFECTS:
        raise FFmpegError(f"color_effect inválido: {effect!r}")
    if effect == "none":
        return None
    if effect == "grayscale":
        return "eq=saturation=0"
    if effect == "warm":
        return f"colortemperature=temperature={_WARM_TEMPERATURE}"
    # cool
    return f"colortemperature=temperature={_COOL_TEMPERATURE}"


def build_scene_effect_filters(
    motion_effect: str,
    color_effect: str,
    width: int,
    height: int,
    fps: int,
    duration_sec: float,
) -> str:
    """
    Retorna a cadeia 'motion,color' para concatenar ao -vf da cena
    (antes das legendas), ou '' quando ambos são 'none'.
    """
    parts = []
    motion = build_motion_filter(motion_effect, width, height, fps, duration_sec)
    if motion:
        parts.append(motion)
    color = build_color_filter(color_effect)
    if color:
        parts.append(color)
    return ",".join(parts)
