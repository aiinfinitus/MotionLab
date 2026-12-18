"""Gera assets first-party originais do AnimatedSlidesMaker.

R3C-5 / Phase 11: substitui arte herdada de proveniência incerta
(marca "WhiteboardMaker" embutida) por geometria original desenhada
programaticamente. Saída determinística — sem randomness, sem assets
externos; cada execução produz bytes idênticos para a mesma revisão
deste script.

Uso:
    python tools/generate_first_party_assets.py

Saídas:
    static/logo.png                       marca ASM (RGBA 500x500)
    static/hands/hand-default-preview.png preview da mão padrão
    assets/hands/drawing-hand.png         mão whiteboard (RGBA)
    assets/hands/hand-mask.png            máscara L alinhada à mão
    assets/app.ico                        derivado do logo
    assets/icon.ico                       derivado do logo
"""

from __future__ import annotations

import os
from pathlib import Path

from PIL import Image, ImageDraw

_ROOT = Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

LOGO_PATH = _ROOT / "static" / "logo.png"
HAND_PREVIEW_PATH = _ROOT / "static" / "hands" / "hand-default-preview.png"
HAND_PATH = _ROOT / "assets" / "hands" / "drawing-hand.png"
HAND_MASK_PATH = _ROOT / "assets" / "hands" / "hand-mask.png"
ICON_PATHS = (_ROOT / "assets" / "app.ico", _ROOT / "assets" / "icon.ico")

# Paleta first-party
BLUE = (30, 90, 168, 255)
BLUE_DARK = (18, 56, 110, 255)
ORANGE = (245, 148, 30, 255)
WHITE = (255, 255, 255, 255)
SKIN = (240, 201, 160, 255)
SKIN_LINE = (140, 95, 55, 255)
MARKER_BODY = (242, 242, 242, 255)
MARKER_CAP = (30, 90, 168, 255)
INK = (51, 51, 51, 255)

ICO_SIZES = [(256, 256), (128, 128), (64, 64),
             (48, 48), (32, 32), (24, 24), (16, 16)]


def draw_logo(size: int = 500) -> Image.Image:
    """Marca original ASM: tile arredondado azul, triângulo play e
    réguas de "slides" em laranja — geometria vetorial própria."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = size / 500.0

    def sc(v):
        return v * s

    # tile
    d.rounded_rectangle([sc(80), sc(80), sc(420), sc(420)],
                        radius=sc(72), fill=BLUE)
    d.rounded_rectangle([sc(80), sc(80), sc(420), sc(420)],
                        radius=sc(72), outline=BLUE_DARK, width=int(sc(10)))
    # triângulo play (slide central)
    d.polygon([(sc(200), sc(155)), (sc(200), sc(310)), (sc(335), sc(232))],
              fill=WHITE)
    # réguas de slides (duas barras laranja sob o play)
    d.rounded_rectangle([sc(165), sc(335), sc(285), sc(355)],
                        radius=sc(10), fill=ORANGE)
    d.rounded_rectangle([sc(165), sc(365), sc(335), sc(385)],
                        radius=sc(10), fill=ORANGE)
    return img


def _hand_shapes(d: ImageDraw.ImageDraw, skin, skin_line, body, cap, ink):
    """Desenha mão + marcador. Coordenadas fixas — determinístico.

    Orientação: ponta do marcador no canto superior esquerdo,
    punho fechado no centro, antebraço descendo para a direita.
    """
    # marcador (atrás da mão): haste diagonal
    d.polygon([(62, 62), (96, 34), (256, 292), (222, 320)], fill=body,
              outline=ink)
    # ponta (nib) do marcador
    d.polygon([(62, 62), (96, 34), (82, 20), (48, 48)], fill=cap)
    d.polygon([(48, 48), (82, 20), (72, 14), (40, 40)], fill=ink)
    # cap do marcador (extremo inferior da haste)
    d.polygon([(222, 320), (256, 292), (282, 330), (248, 358)],
              fill=cap, outline=ink)

    # antebraço (para canto inferior direito)
    d.polygon([(215, 300), (300, 262), (345, 493), (215, 493)],
              fill=skin, outline=skin_line)

    # punho principal
    d.ellipse([118, 128, 300, 322], fill=skin, outline=skin_line, width=3)
    # dedos sobre o marcador (3 falanges)
    d.ellipse([150, 138, 208, 196], fill=skin, outline=skin_line, width=3)
    d.ellipse([182, 122, 240, 182], fill=skin, outline=skin_line, width=3)
    d.ellipse([212, 112, 268, 172], fill=skin, outline=skin_line, width=3)
    # polegar (arco suave sobre o lado esquerdo do punho)
    d.pieslice([96, 196, 200, 330], start=90, end=300,
               fill=skin, outline=skin_line, width=3)
    d.line([(122, 264), (148, 226)], fill=skin_line, width=3)


def draw_hand(size=(361, 493)):
    """Retorna (imagem RGBA, máscara L) — mão original estilizada
    segurando marcador, para o pipeline whiteboard legado."""
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    _hand_shapes(ImageDraw.Draw(img), SKIN, SKIN_LINE,
                 MARKER_BODY, MARKER_CAP, INK)

    mask = Image.new("L", size, 0)
    _hand_shapes(ImageDraw.Draw(mask), 255, 255, 255, 255, 255)
    return img, mask


def _fit_square_rgba(img: Image.Image, canvas_size: int = 1024,
                     padding_ratio: float = 0.08) -> Image.Image:
    img = img.convert("RGBA")
    canvas = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
    max_size = int(canvas_size * (1.0 - (padding_ratio * 2)))
    img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
    x = (canvas_size - img.width) // 2
    y = (canvas_size - img.height) // 2
    canvas.paste(img, (x, y), img)
    return canvas


def _save(img: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    print(f"OK: {path.relative_to(_ROOT)} ({img.size[0]}x{img.size[1]})")


def main() -> None:
    logo = draw_logo()
    _save(logo, LOGO_PATH)

    hand, hand_mask = draw_hand()
    _save(hand, HAND_PATH)
    _save(hand_mask, HAND_MASK_PATH)

    preview = Image.new("RGBA", (256, 256), (255, 255, 255, 255))
    thumb = hand.copy()
    thumb.thumbnail((220, 220), Image.Resampling.LANCZOS)
    preview.paste(thumb, ((256 - thumb.width) // 2,
                          (256 - thumb.height) // 2), thumb)
    _save(preview, HAND_PREVIEW_PATH)

    squared = _fit_square_rgba(logo)
    for ico in ICON_PATHS:
        ico.parent.mkdir(parents=True, exist_ok=True)
        squared.save(ico, format="ICO", sizes=ICO_SIZES)
        print(f"OK: {ico.relative_to(_ROOT)}")


if __name__ == "__main__":
    main()
