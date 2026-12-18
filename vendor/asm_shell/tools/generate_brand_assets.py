"""
Gera assets de branding a partir de um logo fonte.

Uso padrao:
    python tools/generate_brand_assets.py

Entrada padrao:
    static/logo.png

Saida padrao:
    assets/app.ico
"""

from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image


ICO_SIZES = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (24, 24), (16, 16)]


def _fit_square_rgba(img: Image.Image, canvas_size: int = 1024, padding_ratio: float = 0.08) -> Image.Image:
    """Mantem proporcao do logo em um canvas quadrado transparente."""
    img = img.convert("RGBA")
    canvas = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))

    max_size = int(canvas_size * (1.0 - (padding_ratio * 2)))
    img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)

    x = (canvas_size - img.width) // 2
    y = (canvas_size - img.height) // 2
    canvas.paste(img, (x, y), img)
    return canvas


def generate_icon(source_logo: Path, icon_out: Path) -> None:
    if not source_logo.exists():
        raise FileNotFoundError(f"Logo nao encontrado: {source_logo}")

    icon_out.parent.mkdir(parents=True, exist_ok=True)

    logo = Image.open(source_logo)
    squared = _fit_square_rgba(logo)
    squared.save(icon_out, format="ICO", sizes=ICO_SIZES)


def main() -> None:
    parser = argparse.ArgumentParser(description="Gera assets oficiais de branding.")
    parser.add_argument(
        "--source",
        default="static/logo.png",
        help="Logo fonte em PNG (default: static/logo.png)",
    )
    parser.add_argument(
        "--icon-out",
        default="assets/app.ico",
        help="Destino do icone ICO (default: assets/app.ico)",
    )
    args = parser.parse_args()

    source = Path(args.source)
    icon_out = Path(args.icon_out)

    generate_icon(source_logo=source, icon_out=icon_out)
    print(f"OK: {icon_out}")


if __name__ == "__main__":
    main()
