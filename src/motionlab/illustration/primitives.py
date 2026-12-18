"""Primitivas SVG (texto, formas, layout). Sao strings; nada e renderizado aqui."""

from __future__ import annotations

from xml.sax.saxutils import escape

# largura media de um caractere por familia (aproximado, tipografia tabular)
_CHAR_W = {"serif": 0.52, "mono": 0.60}


def esc(text: str) -> str:
    return escape(str(text))


def font_stack(theme: dict[str, str], family: str) -> str:
    return theme["serif"] if family == "serif" else theme["mono"]


def wrap(text: str, max_chars: int) -> list[str]:
    """Quebra por palavras respeitando o limite de caracteres."""
    words = str(text).split()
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


def text(x: float, y: float, content: str, *, size: float, family: str = "serif",
         fill: str = "#000", weight: str = "500", anchor: str = "start",
         spacing: float = 0.0, opacity: float | None = None,
         italic: bool = False, transform: str | None = None) -> str:
    family_stack = font_stack(theme_tokens, family)
    style = (
        f"font-family:{family_stack};font-size:{size}px;font-weight:{weight};"
        f"letter-spacing:{spacing}px;fill:{fill};"
    )
    if italic:
        style += "font-style:italic;"
    if opacity is not None:
        style += f"opacity:{opacity};"
    extra = f' text-anchor="{anchor}"' if anchor != "start" else ""
    if transform:
        extra += f' transform="{transform}"'
    return (f'<text x="{x}" y="{y}" style="{style}"{extra}>'
            f"{esc(content)}</text>")


def rect(x: float, y: float, w: float, h: float, *, fill: str,
         radius: float = 0.0, stroke: str | None = None,
         stroke_width: float = 0.0, opacity: float | None = None) -> str:
    style = f"fill:{fill};"
    if stroke:
        style += f"stroke:{stroke};stroke-width:{stroke_width};"
    if opacity is not None:
        style += f"opacity:{opacity};"
    rx = f' rx="{radius}"' if radius else ""
    return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}"{rx} '
            f'style="{style}"/>')


def line(x1: float, y1: float, x2: float, y2: float, *, stroke: str,
         width: float = 2.0, dash: str | None = None) -> str:
    extra = f' stroke-dasharray="{dash}"' if dash else ""
    return (f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" '
            f'style="stroke:{stroke};stroke-width:{width}"{extra}/>')


def circle(cx: float, cy: float, r: float, *, fill: str,
           stroke: str | None = None, stroke_width: float = 0.0) -> str:
    style = f"fill:{fill};"
    if stroke:
        style += f"stroke:{stroke};stroke-width:{stroke_width};"
    return f'<circle cx="{cx}" cy="{cy}" r="{r}" style="{style}"/>'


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


# Token de tema corrente usado pelas funcoes acima (injetado pelo renderizador).
theme_tokens: dict[str, str] = {}


def set_theme(tokens: dict[str, str]) -> None:
    global theme_tokens
    theme_tokens = tokens


def svg_open(width: int, height: int, bg: str) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" '
            f'height="{height}" viewBox="0 0 {width} {height}">'
            f'<rect x="0" y="0" width="{width}" height="{height}" '
            f'style="fill:{bg}"/>')
