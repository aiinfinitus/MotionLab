"""Primitivas SVG com medicao tipografica real (Source Serif 4 / JetBrains Mono)."""

from __future__ import annotations

import unicodedata
from xml.sax.saxutils import escape

from .fonts import embedded_font_face_css, measure_text

# Largura media de reserva (mantida por compatibilidade).
_CHAR_W = {"serif": 0.52, "mono": 0.60}

# Token de tema corrente usado pelas funcoes acima (injetado pelo renderizador).
theme_tokens: dict[str, str] = {}


def esc(text: str) -> str:
    return escape(str(text))


def set_theme(tokens: dict[str, str]) -> None:
    global theme_tokens
    theme_tokens = tokens


def font_stack(theme: dict[str, str], family: str) -> str:
    return theme["serif"] if family == "serif" else theme["mono"]


def wrap(text: str, max_chars: int) -> list[str]:
    """Quebra por palavras respeitando o limite de caracteres (legado)."""
    words = unicodedata.normalize("NFC", str(text)).split()
    if not words:
        return [""]
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        if len(current) + 1 + len(word) <= max_chars:
            current = f"{current} {word}"
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def _break_long_word(word: str, max_width: float, size: float, family: str,
                     letter_spacing_em: float) -> list[str]:
    """Quebra deterministica de palavra unica maior que a largura disponivel."""
    if measure_text(word, size, family, letter_spacing_em) <= max_width or len(word) <= 1:
        return [word]
    chunks: list[str] = []
    current = ""
    for ch in word:
        candidate = current + ch
        if current and measure_text(candidate, size, family, letter_spacing_em) > max_width:
            chunks.append(current)
            current = ch
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def wrap_measured(text: str, max_width: float, *, size: float,
                  family: str = "serif", letter_spacing_em: float = 0.0) -> list[str]:
    """Quebra deterministica usando metricas hmtx reais, NFC-normalizada."""
    normalized = unicodedata.normalize("NFC", str(text)).strip()
    if not normalized:
        return []
    safe_width = max(size, max_width)
    words: list[str] = []
    for raw_word in normalized.split():
        words.extend(_break_long_word(raw_word, safe_width, size, family, letter_spacing_em))
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if measure_text(candidate, size, family, letter_spacing_em) <= safe_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def fit_text(text: str, max_width: float, max_height: float, *,
             family: str = "serif", max_size: float, min_size: float = 14.0,
             line_height: float = 1.12, max_lines: int = 4,
             letter_spacing_em: float = 0.0) -> tuple[float, list[str]]:
    """Encontra o maior tamanho de fonte que cabe sem overflow nem truncamento."""
    normalized = unicodedata.normalize("NFC", str(text)).strip()
    if not normalized:
        return max_size, []
    size = float(max_size)
    step = max(1.0, (max_size - min_size) / 28.0)
    best_lines = wrap_measured(
        normalized, max_width, size=min_size, family=family,
        letter_spacing_em=letter_spacing_em,
    )
    while size >= min_size:
        lines = wrap_measured(
            normalized, max_width, size=size, family=family,
            letter_spacing_em=letter_spacing_em,
        )
        total_h = len(lines) * size * line_height
        widest = max(
            (measure_text(ln, size, family, letter_spacing_em) for ln in lines),
            default=0.0,
        )
        if len(lines) <= max_lines and total_h <= max_height and widest <= max_width * 1.005:
            return round(size, 2), lines
        best_lines = lines
        size -= step
    # Ultimo recurso dentro do piso: nunca trunca texto silenciosamente.
    return round(min_size, 2), best_lines


def text(x: float, y: float, content: str, *, size: float, family: str = "serif",
         fill: str = "#000", weight: str = "500", anchor: str = "start",
         spacing: float = 0.0, spacing_em: float | None = None,
         opacity: float | None = None, italic: bool = False,
         transform: str | None = None) -> str:
    family_stack = font_stack(theme_tokens, family)
    # Converte tracking em px para 'em' para paridade entre navegadores e ImageMagick MSVG.
    if spacing_em is None and spacing:
        spacing_em = spacing / max(1.0, size)
    style = (
        f"font-family:{family_stack};font-size:{size:.2f}px;font-weight:{weight};"
        f"fill:{fill};"
    )
    if italic:
        style += "font-style:italic;"
    if opacity is not None:
        style += f"opacity:{opacity};"
    extra = ""
    if spacing_em:
        extra += f' letter-spacing="{spacing_em:.4f}em"'
    if anchor != "start":
        extra += f' text-anchor="{anchor}"'
    if transform:
        extra += f' transform="{transform}"'
    return (
        f'<text x="{x:.2f}" y="{y:.2f}" fill="{fill}" style="{style}"{extra}>'
        f"{esc(unicodedata.normalize('NFC', str(content)))}</text>"
    )


def rect(x: float, y: float, w: float, h: float, *, fill: str,
         radius: float = 0.0, stroke: str | None = None,
         stroke_width: float = 0.0, opacity: float | None = None) -> str:
    attrs = [
        f'x="{x:.2f}"', f'y="{y:.2f}"', f'width="{w:.2f}"', f'height="{h:.2f}"',
    ]
    if radius:
        attrs.append(f'rx="{radius:.2f}" ry="{radius:.2f}"')
    attrs.append(f'fill="{fill}"')
    if stroke:
        attrs.append(f'stroke="{stroke}" stroke-width="{stroke_width:.2f}"')
    if opacity is not None:
        attrs.append(f'opacity="{opacity}"')
    return f"<rect {' '.join(attrs)}/>"


def line(x1: float, y1: float, x2: float, y2: float, *, stroke: str,
         width: float = 2.0, dash: str | None = None,
         linecap: str | None = None) -> str:
    attrs = [
        f'x1="{x1:.2f}"', f'y1="{y1:.2f}"', f'x2="{x2:.2f}"', f'y2="{y2:.2f}"',
        f'stroke="{stroke}"', f'stroke-width="{width:.2f}"',
    ]
    if dash:
        attrs.append(f'stroke-dasharray="{dash}"')
    if linecap:
        attrs.append(f'stroke-linecap="{linecap}"')
    return f"<line {' '.join(attrs)}/>"


def circle(cx: float, cy: float, r: float, *, fill: str,
           stroke: str | None = None, stroke_width: float = 0.0) -> str:
    attrs = [f'cx="{cx:.2f}"', f'cy="{cy:.2f}"', f'r="{r:.2f}"', f'fill="{fill}"']
    if stroke:
        attrs.append(f'stroke="{stroke}" stroke-width="{stroke_width:.2f}"')
    return f"<circle {' '.join(attrs)}/>"


def ellipse(cx: float, cy: float, rx: float, ry: float, *, fill: str,
            stroke: str | None = None, stroke_width: float = 0.0) -> str:
    attrs = [
        f'cx="{cx:.2f}"', f'cy="{cy:.2f}"', f'rx="{rx:.2f}"', f'ry="{ry:.2f}"',
        f'fill="{fill}"',
    ]
    if stroke:
        attrs.append(f'stroke="{stroke}" stroke-width="{stroke_width:.2f}"')
    return f"<ellipse {' '.join(attrs)}/>"


def path(d: str, *, fill: str = "none", stroke: str | None = None,
         stroke_width: float = 0.0, linecap: str | None = None,
         linejoin: str | None = None, opacity: float | None = None) -> str:
    attrs = [f'd="{d}"', f'fill="{fill}"']
    if stroke:
        attrs.append(f'stroke="{stroke}" stroke-width="{stroke_width:.2f}"')
    if linecap:
        attrs.append(f'stroke-linecap="{linecap}"')
    if linejoin:
        attrs.append(f'stroke-linejoin="{linejoin}"')
    if opacity is not None:
        attrs.append(f'opacity="{opacity}"')
    return f"<path {' '.join(attrs)}/>"


def polygon(points: str, *, fill: str, stroke: str | None = None,
            stroke_width: float = 0.0, linejoin: str | None = None) -> str:
    attrs = [f'points="{points}"', f'fill="{fill}"']
    if stroke:
        attrs.append(f'stroke="{stroke}" stroke-width="{stroke_width:.2f}"')
    if linejoin:
        attrs.append(f'stroke-linejoin="{linejoin}"')
    return f"<polygon {' '.join(attrs)}/>"


def polyline(points: str, *, fill: str = "none", stroke: str,
             stroke_width: float = 2.0, linecap: str | None = None,
             linejoin: str | None = None) -> str:
    attrs = [
        f'points="{points}"', f'fill="{fill}"',
        f'stroke="{stroke}" stroke-width="{stroke_width:.2f}"',
    ]
    if linecap:
        attrs.append(f'stroke-linecap="{linecap}"')
    if linejoin:
        attrs.append(f'stroke-linejoin="{linejoin}"')
    return f"<polyline {' '.join(attrs)}/>"


def group(content: str, *, id: str | None = None,
          transform: str | None = None, opacity: float | None = None,
          data_id: str | None = None) -> str:
    attrs = []
    if id:
        attrs.append(f'id="{id}"')
    if data_id:
        attrs.append(f'data-id="{data_id}"')
    if transform:
        attrs.append(f'transform="{transform}"')
    if opacity is not None:
        attrs.append(f'opacity="{opacity}"')
    a = (" " + " ".join(attrs)) if attrs else ""
    return f"<g{a}>{content}</g>"


def svg_open(width: int, height: int, bg: str, *, embed_fonts: bool = True) -> str:
    defs = ""
    if embed_fonts:
        css = embedded_font_face_css()
        defs = f'<defs><style type="text/css">{css}</style></defs>'
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" '
        f'height="{height}" viewBox="0 0 {width} {height}">'
        f"{defs}"
        f'<rect x="0" y="0" width="{width}" height="{height}" '
        f'style="fill:{bg}"/>'
    )
