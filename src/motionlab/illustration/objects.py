"""Objetos procedurais.

Cada objeto e um gerador SVG parametrizado pelo tema. Nenhuma imagem externa:
o app desenha o que precisa. Novos objetos entram aqui (e no vocabulario),
nunca como asset baixado.
"""

from __future__ import annotations

from . import primitives as p


def _clock(t: dict[str, str], size: float) -> str:
    r = size / 2
    return p.group(
        p.circle(0, 0, r, fill="none", stroke=t["accent"], stroke_width=size * 0.08)
        + p.line(0, 0, 0, -r * 0.6, stroke=t["ink"], width=size * 0.07)
        + p.line(0, 0, r * 0.45, r * 0.25, stroke=t["ink"], width=size * 0.07),
        transform=f"translate(0,0)")


def _coin(t: dict[str, str], size: float) -> str:
    r = size / 2
    return p.group(
        p.circle(0, 0, r, fill=t["accent"])
        + p.circle(0, 0, r * 0.78, fill="none", stroke=t["on_accent"],
                   stroke_width=size * 0.05)
        + p.text(0, r * 0.22, "$", size=size * 0.6, family="serif",
                 fill=t["on_accent"], weight="600", anchor="middle"),
        transform="translate(0,0)")


def _chart(t: dict[str, str], size: float) -> str:
    w, h = size, size * 0.8
    bars = [(0.22, 0.45), (0.45, 0.7), (0.7, 1.0), (0.92, 0.6)]
    parts = [p.line(0, h, w, h, stroke=t["ink"], width=size * 0.05)]
    for i, (x, v) in enumerate(bars):
        bh = h * v * 0.85
        parts.append(p.rect(w * x - w * 0.09, h - bh, w * 0.18, bh,
                            fill=t["accent"] if i == 2 else t["surface_2"],
                            radius=w * 0.02))
    return p.group("".join(parts))


def _people(t: dict[str, str], size: float) -> str:
    u = size / 4
    parts = []
    for i, dx in enumerate((-u * 0.9, 0, u * 0.9)):
        fill = t["accent"] if i == 1 else t["surface"]
        parts.append(p.circle(dx, -u * 0.55, u * 0.42, fill=fill))
        parts.append(p.rect(dx - u * 0.52, -u * 0.05, u * 1.04, u * 1.15,
                            fill=fill, radius=u * 0.35))
    return p.group("".join(parts))


def _scales(t: dict[str, str], size: float) -> str:
    u = size / 2
    parts = [
        p.line(0, -u * 0.6, 0, u * 0.8, stroke=t["ink"], width=size * 0.05),
        p.line(-u * 0.8, -u * 0.55, u * 0.8, -u * 0.55, stroke=t["ink"],
               width=size * 0.05),
        p.circle(0, u * 0.8, u * 0.12, fill=t["ink"]),
    ]
    for side in (-1, 1):
        parts.append(p.line(side * u * 0.8, -u * 0.55, side * u * 0.8, -u * 0.2,
                            stroke=t["ink"], width=size * 0.04))
        parts.append(p.rect(side * u * 0.8 - u * 0.28, -u * 0.2, u * 0.56,
                            u * 0.14, fill=t["accent"], radius=u * 0.05))
    return p.group("".join(parts))


def _document(t: dict[str, str], size: float) -> str:
    w, h = size * 0.78, size
    parts = [p.rect(-w / 2, -h / 2, w, h, fill=t["surface"], radius=size * 0.05)]
    for i in range(4):
        parts.append(p.rect(-w * 0.32, -h * 0.28 + i * h * 0.18, w * 0.64,
                            h * 0.05, fill=t["on_surface"], opacity=0.55))
    return p.group("".join(parts))


def _device(t: dict[str, str], size: float) -> str:
    w, h = size * 0.62, size
    parts = [p.rect(-w / 2, -h / 2, w, h, fill=t["surface"], radius=size * 0.08)]
    parts.append(p.rect(-w / 2 + size * 0.05, -h / 2 + size * 0.08,
                        w - size * 0.1, h - size * 0.2, fill=t["accent"],
                        radius=size * 0.04))
    return p.group("".join(parts))


def _shield(t: dict[str, str], size: float) -> str:
    w, h = size * 0.8, size
    parts = [p.rect(-w / 2, -h / 2, w, h, fill=t["accent"], radius=size * 0.18)]
    parts.append(p.line(-w * 0.2, 0, -w * 0.03, h * 0.16, stroke=t["on_accent"],
                         width=size * 0.07))
    parts.append(p.line(-w * 0.03, h * 0.16, w * 0.22, -h * 0.16,
                         stroke=t["on_accent"], width=size * 0.07))
    return p.group("".join(parts))


def _rocket(t: dict[str, str], size: float) -> str:
    parts = [
        p.rect(-size * 0.18, -size * 0.5, size * 0.36, size * 0.7,
               fill=t["surface"], radius=size * 0.18),
        p.rect(-size * 0.34, size * 0.05, size * 0.16, size * 0.3,
               fill=t["accent"], radius=size * 0.05),
        p.rect(size * 0.18, size * 0.05, size * 0.16, size * 0.3,
               fill=t["accent"], radius=size * 0.05),
        p.circle(0, -size * 0.22, size * 0.08, fill=t["accent"]),
    ]
    return p.group("".join(parts))


def _building(t: dict[str, str], size: float) -> str:
    parts = [p.rect(-size * 0.45, -size * 0.5, size * 0.9, size, fill=t["surface"])]
    for row in range(3):
        for col in range(3):
            parts.append(p.rect(-size * 0.32 + col * size * 0.24,
                                -size * 0.32 + row * size * 0.22,
                                size * 0.13, size * 0.13, fill=t["accent"]))
    return p.group("".join(parts))


def _bulb(t: dict[str, str], size: float) -> str:
    r = size * 0.3
    return p.group(
        p.circle(0, -size * 0.12, r, fill=t["accent"])
        + p.rect(-size * 0.09, size * 0.1, size * 0.18, size * 0.26,
                 fill=t["surface"], radius=size * 0.04)
        + p.line(-size * 0.16, -size * 0.12, size * 0.16, -size * 0.12,
                 stroke=t["ink"], width=size * 0.04))


def _gear(t: dict[str, str], size: float) -> str:
    r = size * 0.34
    parts = [p.circle(0, 0, r, fill=t["surface_2"])]
    for i in range(8):
        import math
        angle = i * math.pi / 4
        parts.append(p.rect(r * 0.92 * math.cos(angle) - size * 0.06,
                            r * 0.92 * math.sin(angle) - size * 0.06,
                            size * 0.12, size * 0.12, fill=t["accent"],
                            radius=size * 0.02))
    parts.append(p.circle(0, 0, r * 0.38, fill=t["bg"]))
    return p.group("".join(parts))


def _brain(t: dict[str, str], size: float) -> str:
    return p.group(
        p.circle(-size * 0.14, 0, size * 0.3, fill=t["surface"])
        + p.circle(size * 0.14, 0, size * 0.3, fill=t["surface_2"])
        + p.circle(0, size * 0.1, size * 0.26, fill=t["accent"])
        + p.circle(-size * 0.14, -size * 0.06, size * 0.08, fill=t["bg"])
        + p.circle(size * 0.14, -size * 0.06, size * 0.08, fill=t["bg"]))


def _map(t: dict[str, str], size: float) -> str:
    w, h = size * 0.9, size * 0.7
    parts = [p.rect(-w / 2, -h / 2, w, h, fill=t["surface"], radius=size * 0.05)]
    parts.append(p.line(-w / 2, h * 0.1, 0, -h * 0.2, stroke=t["accent"],
                        width=size * 0.06))
    parts.append(p.line(0, -h * 0.2, w / 2, h * 0.05, stroke=t["accent"],
                        width=size * 0.06))
    parts.append(p.circle(0, -h * 0.2, size * 0.07, fill=t["accent"]))
    return p.group("".join(parts))


GENERATORS = {
    "clock": _clock, "coin": _coin, "chart": _chart, "people": _people,
    "scales": _scales, "document": _document, "device": _device,
    "shield": _shield, "rocket": _rocket, "building": _building,
    "bulb": _bulb, "gear": _gear, "brain": _brain, "map": _map,
}


def render_object(kind: str, theme: dict[str, str], x: float, y: float,
                  size: float, data_id: str | None = None) -> str:
    """Desenha um objeto procedural centrado em (x, y)."""
    generator = GENERATORS.get(kind)
    if generator is None:
        return p.group(p.circle(x, y, size * 0.3, fill="none",
                                stroke=theme["ink"], stroke_width=2),
                       data_id=data_id)
    body = generator(theme, size)
    return p.group(body, transform=f"translate({x},{y})", data_id=data_id)
