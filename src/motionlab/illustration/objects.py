"""Objetos procedurais editoriais (14/14).

Cada objeto e um gerador vetorial SVG centrado em (0, 0) dentro de
[-size/2, +size/2], parametrizado pela paleta de superficie ativa para evitar
camuflagem sobre fundos claros, escuros ou de destaque.
Falha fechado para `kind` fora do vocabulario (DEFECT-CORE-004).
"""

from __future__ import annotations

import math

from . import primitives as p


def _object_palette(theme: dict[str, str], surface: dict[str, str] | None) -> dict[str, str]:
    """Resolve cores de contraste garantido para o objeto sobre a superficie."""
    if surface is not None:
        return {
            "primary": surface["obj_primary"],
            "secondary": surface["obj_secondary"],
            "detail": surface["obj_detail"],
            "ink": surface["ink"],
            "bg": surface["bg"],
        }
    return {
        "primary": theme["accent"],
        "secondary": theme["surface"],
        "detail": theme.get("on_accent", theme["ink"]),
        "ink": theme["ink"],
        "bg": theme["bg"],
    }


def _clock(pal: dict[str, str], size: float) -> str:
    """Cronometro editorial com coroa, marcacoes cardinais e ponteiros."""
    r = size * 0.39
    cy = size * 0.04
    ticks = []
    for i in range(4):
        ang = i * math.pi / 2
        x1 = (r * 0.72) * math.cos(ang)
        y1 = cy + (r * 0.72) * math.sin(ang)
        x2 = (r * 0.88) * math.cos(ang)
        y2 = cy + (r * 0.88) * math.sin(ang)
        ticks.append(p.line(x1, y1, x2, y2, stroke=pal["secondary"],
                            width=size * 0.036, linecap="round"))
    return p.group(
        # Coroa superior
        p.rect(-size * 0.09, -size * 0.45, size * 0.18, size * 0.08,
               fill=pal["primary"], radius=size * 0.025)
        + p.line(0, -size * 0.37, 0, cy - r, stroke=pal["primary"], width=size * 0.05)
        # Moldura e mostrador
        + p.circle(0, cy, r, fill=pal["bg"], stroke=pal["primary"], stroke_width=size * 0.068)
        + "".join(ticks)
        # Ponteiros
        + p.line(0, cy, 0, cy - r * 0.50, stroke=pal["secondary"],
                 width=size * 0.055, linecap="round")
        + p.line(0, cy, r * 0.40, cy + r * 0.22, stroke=pal["primary"],
                 width=size * 0.048, linecap="round")
        + p.circle(0, cy, size * 0.05, fill=pal["secondary"])
    )


def _coin(pal: dict[str, str], size: float) -> str:
    """Medalhao cunhado com anel interno e simbolo monetario serifado."""
    r = size * 0.43
    return p.group(
        p.circle(0, 0, r, fill=pal["primary"])
        + p.circle(0, 0, r * 0.80, fill="none", stroke=pal["detail"], stroke_width=size * 0.038)
        + p.path(
            f"M {-r * 0.48:.2f} {-r * 0.50:.2f} A {r * 0.68:.2f} {r * 0.68:.2f} 0 0 1 {r * 0.32:.2f} {-r * 0.60:.2f}",
            stroke=pal["detail"], stroke_width=size * 0.025, linecap="round", opacity=0.45,
        )
        + p.text(0, r * 0.27, "$", size=size * 0.52, family="serif",
                 fill=pal["detail"], weight="600", anchor="middle")
    )


def _chart(pal: dict[str, str], size: float) -> str:
    """Grafico de barras editorial estritamente centrado em (0, 0)."""
    w, h = size * 0.84, size * 0.68
    x0, y0 = -w / 2, h / 2
    sw = size * 0.036
    # Eixos e grade sutil (sem numeros inventados)
    parts = [
        p.line(x0, y0 - h * 0.48, x0 + w, y0 - h * 0.48, stroke=pal["secondary"],
               width=size * 0.016, dash=f"{size * 0.05:.1f},{size * 0.04:.1f}"),
        p.line(x0, y0 - h * 0.84, x0 + w, y0 - h * 0.84, stroke=pal["secondary"],
               width=size * 0.016, dash=f"{size * 0.05:.1f},{size * 0.04:.1f}"),
    ]
    bars = [(0.16, 0.42), (0.39, 0.66), (0.62, 0.94), (0.85, 0.56)]
    bar_w = w * 0.165
    for i, (rel_x, val) in enumerate(bars):
        bh = h * val * 0.86
        bx = x0 + w * rel_x - bar_w / 2
        parts.append(p.rect(
            bx, y0 - bh - sw * 0.6, bar_w, bh,
            fill=pal["primary"] if i == 2 else pal["secondary"],
            radius=w * 0.025,
        ))
    parts.append(p.line(x0 - size * 0.02, y0, x0 + w + size * 0.02, y0,
                        stroke=pal["ink"], width=sw, linecap="round"))
    return p.group("".join(parts))


def _people(pal: dict[str, str], size: float) -> str:
    """Trio editorial com ombros organicos e hierarquia central."""
    def _bust(dx: float, scale: float, fill: str, outline: str | None = None) -> str:
        hr = size * 0.125 * scale
        hy = -size * 0.16 * scale + (1.0 - scale) * size * 0.12
        by = hy + hr * 1.25
        bw = size * 0.25 * scale
        bh = size * 0.34 * scale
        body = (
            f"M {dx - bw:.2f} {by + bh:.2f} "
            f"C {dx - bw:.2f} {by + bh * 0.12:.2f}, {dx - bw * 0.48:.2f} {by:.2f}, {dx:.2f} {by:.2f} "
            f"C {dx + bw * 0.48:.2f} {by:.2f}, {dx + bw:.2f} {by + bh * 0.12:.2f}, {dx + bw:.2f} {by + bh:.2f} Z"
        )
        return (
            p.path(body, fill=fill, stroke=outline, stroke_width=size * 0.024 if outline else 0.0,
                   linejoin="round")
            + p.circle(dx, hy, hr, fill=fill, stroke=outline,
                       stroke_width=size * 0.024 if outline else 0.0)
        )

    return p.group(
        _bust(-size * 0.24, 0.84, pal["secondary"])
        + _bust(size * 0.24, 0.84, pal["secondary"])
        + _bust(0.0, 1.0, pal["primary"], outline=pal["bg"])
    )


def _scales(pal: dict[str, str], size: float) -> str:
    """Balanca editorial classica com haste conica, base firme e pratos suspensos."""
    s = size
    base_y = s * 0.38
    top_y = -s * 0.33
    beam_w = s * 0.72
    parts = [
        # Pedestal / base
        p.path(
            f"M {-s * 0.20:.2f} {base_y:.2f} L {s * 0.20:.2f} {base_y:.2f} "
            f"L {s * 0.10:.2f} {base_y - s * 0.09:.2f} L {-s * 0.10:.2f} {base_y - s * 0.09:.2f} Z",
            fill=pal["secondary"], linejoin="round",
        ),
        # Coluna central
        p.line(0, top_y, 0, base_y - s * 0.08, stroke=pal["secondary"],
               width=s * 0.048, linecap="round"),
        # Travessa superior
        p.line(-beam_w / 2, top_y + s * 0.05, beam_w / 2, top_y + s * 0.05,
               stroke=pal["secondary"], width=s * 0.044, linecap="round"),
        p.circle(0, top_y + s * 0.05, s * 0.058, fill=pal["primary"]),
    ]
    for side in (-1, 1):
        ax = side * (beam_w / 2)
        ay = top_y + s * 0.05
        py = s * 0.10
        pw = s * 0.165
        parts.append(p.line(ax, ay, ax - pw * 0.78, py, stroke=pal["ink"], width=s * 0.022))
        parts.append(p.line(ax, ay, ax + pw * 0.78, py, stroke=pal["ink"], width=s * 0.022))
        parts.append(p.path(
            f"M {ax - pw:.2f} {py:.2f} Q {ax:.2f} {py + s * 0.14:.2f} {ax + pw:.2f} {py:.2f} Z",
            fill=pal["primary"], linejoin="round",
        ))
    return p.group("".join(parts))


def _document(pal: dict[str, str], size: float) -> str:
    """Folha editorial com dobra no canto superior direito e linhas hierarquicas."""
    w, h = size * 0.68, size * 0.86
    x0, y0 = -w / 2, -h / 2
    fold = w * 0.28
    outline = (
        f"M {x0:.2f} {y0:.2f} L {x0 + w - fold:.2f} {y0:.2f} "
        f"L {x0 + w:.2f} {y0 + fold:.2f} L {x0 + w:.2f} {y0 + h:.2f} "
        f"L {x0:.2f} {y0 + h:.2f} Z"
    )
    crease = (
        f"M {x0 + w - fold:.2f} {y0:.2f} L {x0 + w - fold:.2f} {y0 + fold:.2f} "
        f"L {x0 + w:.2f} {y0 + fold:.2f} Z"
    )
    line_fg = pal["detail"] if pal["detail"] != pal["secondary"] else pal["primary"]
    parts = [
        p.path(outline, fill=pal["secondary"], stroke=pal["primary"],
               stroke_width=size * 0.028, linejoin="round"),
        p.path(crease, fill=pal["primary"], linejoin="round"),
        p.rect(x0 + w * 0.16, y0 + h * 0.20, w * 0.34, h * 0.065,
               fill=pal["primary"], radius=size * 0.015),
    ]
    for i, frac in enumerate((0.68, 0.68, 0.56, 0.42)):
        parts.append(p.rect(
            x0 + w * 0.16, y0 + h * (0.37 + i * 0.135),
            w * frac, h * 0.048, fill=line_fg, radius=size * 0.015,
        ))
    return p.group("".join(parts))


def _device(pal: dict[str, str], size: float) -> str:
    """Dispositivo editorial com moldura fina, tela limpa, alto-falante e barra."""
    w, h = size * 0.56, size * 0.88
    x0, y0 = -w / 2, -h / 2
    screen_pad_x = w * 0.09
    screen_pad_top = h * 0.12
    screen_pad_bot = h * 0.15
    return p.group(
        p.rect(x0, y0, w, h, fill=pal["secondary"], radius=size * 0.09,
               stroke=pal["primary"], stroke_width=size * 0.026)
        # Alto-falante superior
        + p.rect(-w * 0.16, y0 + h * 0.048, w * 0.32, h * 0.022,
                 fill=pal["detail"], radius=size * 0.012)
        # Tela
        + p.rect(x0 + screen_pad_x, y0 + screen_pad_top,
                 w - screen_pad_x * 2, h - screen_pad_top - screen_pad_bot,
                 fill=pal["primary"], radius=size * 0.032)
        # Detalhe editorial sutil na tela (card + barras geometricas, sem texto)
        + p.rect(x0 + screen_pad_x + w * 0.09, y0 + screen_pad_top + h * 0.10,
                 w * 0.44, h * 0.075, fill=pal["secondary"], radius=size * 0.015, opacity=0.85)
        + p.rect(x0 + screen_pad_x + w * 0.09, y0 + screen_pad_top + h * 0.24,
                 w * 0.64, h * 0.22, fill=pal["detail"], radius=size * 0.02, opacity=0.35)
        + p.rect(x0 + screen_pad_x + w * 0.09, y0 + screen_pad_top + h * 0.52,
                 w * 0.52, h * 0.045, fill=pal["secondary"], radius=size * 0.015, opacity=0.75)
        # Barra inferior / botao
        + p.circle(0, y0 + h - h * 0.075, size * 0.034, fill=pal["detail"])
    )


def _shield(pal: dict[str, str], size: float) -> str:
    """Escudo heraldico verdadeiro com moldura interna e visto de verificacao."""
    s = size
    outer = (
        f"M 0 {-s * 0.44:.2f} "
        f"L {s * 0.37:.2f} {-s * 0.30:.2f} "
        f"L {s * 0.35:.2f} {s * 0.04:.2f} "
        f"C {s * 0.32:.2f} {s * 0.26:.2f}, {s * 0.16:.2f} {s * 0.38:.2f}, 0 {s * 0.45:.2f} "
        f"C {-s * 0.16:.2f} {s * 0.38:.2f}, {-s * 0.32:.2f} {s * 0.26:.2f}, {-s * 0.35:.2f} {s * 0.04:.2f} "
        f"L {-s * 0.37:.2f} {-s * 0.30:.2f} Z"
    )
    inner = (
        f"M 0 {-s * 0.35:.2f} "
        f"L {s * 0.28:.2f} {-s * 0.24:.2f} "
        f"L {s * 0.27:.2f} {s * 0.03:.2f} "
        f"C {s * 0.24:.2f} {s * 0.20:.2f}, {s * 0.12:.2f} {s * 0.30:.2f}, 0 {s * 0.36:.2f} "
        f"C {-s * 0.12:.2f} {s * 0.30:.2f}, {-s * 0.24:.2f} {s * 0.20:.2f}, {-s * 0.27:.2f} {s * 0.03:.2f} "
        f"L {-s * 0.28:.2f} {-s * 0.24:.2f} Z"
    )
    check = f"{-s * 0.14:.2f},{s * 0.01:.2f} {-s * 0.03:.2f},{s * 0.13:.2f} {s * 0.16:.2f},{-s * 0.10:.2f}"
    return p.group(
        p.path(outer, fill=pal["primary"], stroke=pal["detail"],
               stroke_width=s * 0.028, linejoin="round")
        + p.path(inner, fill="none", stroke=pal["detail"],
                 stroke_width=s * 0.018, linejoin="round", opacity=0.55)
        + p.polyline(check, stroke=pal["detail"], stroke_width=s * 0.068,
                     linecap="round", linejoin="round")
    )


def _rocket(pal: dict[str, str], size: float) -> str:
    """Foguete orbital com ogiva, aletas varridas, escotilha e chama geometrica."""
    s = size
    fuselage = (
        f"M 0 {-s * 0.45:.2f} "
        f"C {s * 0.18:.2f} {-s * 0.28:.2f}, {s * 0.20:.2f} {-s * 0.04:.2f}, {s * 0.16:.2f} {s * 0.20:.2f} "
        f"L {-s * 0.16:.2f} {s * 0.20:.2f} "
        f"C {-s * 0.20:.2f} {-s * 0.04:.2f}, {-s * 0.18:.2f} {-s * 0.28:.2f}, 0 {-s * 0.45:.2f} Z"
    )
    fin_l = f"{-s * 0.17:.2f},{s * 0.00:.2f} {-s * 0.34:.2f},{s * 0.22:.2f} {-s * 0.16:.2f},{s * 0.19:.2f}"
    fin_r = f"{s * 0.17:.2f},{s * 0.00:.2f} {s * 0.34:.2f},{s * 0.22:.2f} {s * 0.16:.2f},{s * 0.19:.2f}"
    flame = (
        f"M {-s * 0.09:.2f} {s * 0.24:.2f} L 0 {s * 0.44:.2f} L {s * 0.09:.2f} {s * 0.24:.2f} Z"
    )
    return p.group(
        p.polygon(fin_l, fill=pal["primary"], linejoin="round")
        + p.polygon(fin_r, fill=pal["primary"], linejoin="round")
        + p.path(flame, fill=pal["primary"], linejoin="round")
        + p.path(fuselage, fill=pal["secondary"], stroke=pal["primary"],
                 stroke_width=s * 0.022, linejoin="round")
        # Escotilha
        + p.circle(0, -s * 0.10, s * 0.088, fill=pal["primary"],
                   stroke=pal["detail"], stroke_width=s * 0.024)
        # Bocal
        + p.rect(-s * 0.10, s * 0.20, s * 0.20, s * 0.055,
                 fill=pal["secondary"], radius=s * 0.015)
    )


def _building(pal: dict[str, str], size: float) -> str:
    """Edificio editorial com coroamento, janelas proporcionais, portal e base."""
    s = size
    parts = [
        # Coroamento superior
        p.rect(-s * 0.20, -s * 0.44, s * 0.40, s * 0.09, fill=pal["primary"], radius=s * 0.015),
        # Torre principal
        p.rect(-s * 0.34, -s * 0.36, s * 0.68, s * 0.76, fill=pal["secondary"], radius=s * 0.022),
        # Base / calçada
        p.line(-s * 0.44, s * 0.40, s * 0.44, s * 0.40, stroke=pal["ink"],
               width=s * 0.04, linecap="round"),
    ]
    for row in range(3):
        for col in range(3):
            parts.append(p.rect(
                -s * 0.24 + col * s * 0.19,
                -s * 0.26 + row * s * 0.16,
                s * 0.10, s * 0.10, fill=pal["primary"], radius=s * 0.014,
            ))
    # Entrada
    parts.append(p.rect(-s * 0.09, s * 0.22, s * 0.18, s * 0.18,
                        fill=pal["detail"], radius=s * 0.018))
    return p.group("".join(parts))


def _bulb(pal: dict[str, str], size: float) -> str:
    """Lampada editorial classica com bulbo organico, filamento e rosca."""
    s = size
    dome = (
        f"M {-s * 0.12:.2f} {s * 0.17:.2f} "
        f"C {-s * 0.12:.2f} {s * 0.06:.2f}, {-s * 0.28:.2f} {-s * 0.02:.2f}, {-s * 0.28:.2f} {-s * 0.16:.2f} "
        f"A {s * 0.28:.2f} {s * 0.28:.2f} 0 1 1 {s * 0.28:.2f} {-s * 0.16:.2f} "
        f"C {s * 0.28:.2f} {-s * 0.02:.2f}, {s * 0.12:.2f} {s * 0.06:.2f}, {s * 0.12:.2f} {s * 0.17:.2f} Z"
    )
    filament = (
        f"M {-s * 0.07:.2f} {s * 0.16:.2f} L {-s * 0.07:.2f} {-s * 0.08:.2f} "
        f"Q 0 {-s * 0.16:.2f} {s * 0.07:.2f} {-s * 0.08:.2f} L {s * 0.07:.2f} {s * 0.16:.2f}"
    )
    return p.group(
        p.path(dome, fill=pal["primary"], stroke=pal["secondary"],
               stroke_width=s * 0.022, linejoin="round")
        + p.path(filament, stroke=pal["detail"], stroke_width=s * 0.032,
                 linecap="round", linejoin="round")
        + p.rect(-s * 0.13, s * 0.18, s * 0.26, s * 0.07, fill=pal["secondary"], radius=s * 0.025)
        + p.rect(-s * 0.11, s * 0.27, s * 0.22, s * 0.065, fill=pal["secondary"], radius=s * 0.025)
        + p.rect(-s * 0.06, s * 0.35, s * 0.12, s * 0.055, fill=pal["secondary"], radius=s * 0.028)
    )


def _gear(pal: dict[str, str], size: float) -> str:
    """Engrenagem de precisao com 8 dentes rotacionados radialmente."""
    n = 8
    r_outer = size * 0.43
    r_root = size * 0.31
    r_inner = size * 0.145
    pts: list[str] = []
    step = (2 * math.pi) / n
    for i in range(n):
        base = i * step
        for frac, rad in ((0.00, r_root), (0.16, r_root), (0.28, r_outer),
                          (0.54, r_outer), (0.66, r_root), (0.88, r_root)):
            ang = base + frac * step
            pts.append(f"{rad * math.cos(ang):.2f},{rad * math.sin(ang):.2f}")
    return p.group(
        p.polygon(" ".join(pts), fill=pal["secondary"], linejoin="round")
        + p.circle(0, 0, r_root * 0.80, fill="none", stroke=pal["primary"],
                   stroke_width=size * 0.042)
        + p.circle(0, 0, r_inner, fill=pal["bg"], stroke=pal["primary"],
                   stroke_width=size * 0.028)
    )


def _brain(pal: dict[str, str], size: float) -> str:
    """Cerebro editorial simetrico com dois hemisferios e sulcos corticais."""
    s = size
    left_hemi = (
        f"M {-s * 0.02:.2f} {-s * 0.34:.2f} "
        f"C {-s * 0.24:.2f} {-s * 0.38:.2f}, {-s * 0.36:.2f} {-s * 0.20:.2f}, {-s * 0.32:.2f} {-s * 0.04:.2f} "
        f"C {-s * 0.40:.2f} {s * 0.08:.2f}, {-s * 0.32:.2f} {s * 0.26:.2f}, {-s * 0.18:.2f} {s * 0.28:.2f} "
        f"C {-s * 0.14:.2f} {s * 0.37:.2f}, {-s * 0.02:.2f} {s * 0.36:.2f}, {-s * 0.02:.2f} {s * 0.24:.2f} Z"
    )
    right_hemi = (
        f"M {s * 0.02:.2f} {-s * 0.34:.2f} "
        f"C {s * 0.24:.2f} {-s * 0.38:.2f}, {s * 0.36:.2f} {-s * 0.20:.2f}, {s * 0.32:.2f} {-s * 0.04:.2f} "
        f"C {s * 0.40:.2f} {s * 0.08:.2f}, {s * 0.32:.2f} {s * 0.26:.2f}, {s * 0.18:.2f} {s * 0.28:.2f} "
        f"C {s * 0.14:.2f} {s * 0.37:.2f}, {s * 0.02:.2f} {s * 0.36:.2f}, {s * 0.02:.2f} {s * 0.24:.2f} Z"
    )
    sulci_l = (
        f"M {-s * 0.24:.2f} {-s * 0.14:.2f} Q {-s * 0.14:.2f} {-s * 0.04:.2f} {-s * 0.08:.2f} {-s * 0.12:.2f} "
        f"M {-s * 0.26:.2f} {s * 0.09:.2f} Q {-s * 0.15:.2f} {s * 0.04:.2f} {-s * 0.10:.2f} {s * 0.16:.2f}"
    )
    sulci_r = (
        f"M {s * 0.24:.2f} {-s * 0.14:.2f} Q {s * 0.14:.2f} {-s * 0.04:.2f} {s * 0.08:.2f} {-s * 0.12:.2f} "
        f"M {s * 0.26:.2f} {s * 0.09:.2f} Q {s * 0.15:.2f} {s * 0.04:.2f} {s * 0.10:.2f} {s * 0.16:.2f}"
    )
    return p.group(
        p.path(left_hemi, fill=pal["secondary"], linejoin="round")
        + p.path(right_hemi, fill=pal["primary"], linejoin="round")
        + p.path(sulci_l, stroke=pal["bg"], stroke_width=s * 0.032, linecap="round")
        + p.path(sulci_r, stroke=pal["detail"], stroke_width=s * 0.032, linecap="round")
    )


def _map(pal: dict[str, str], size: float) -> str:
    """Mapa dobrado em tres paineis com rota tracada e marcador de localizacao."""
    s = size
    # 3 paineis em ziguezague
    p1 = f"{-s * 0.42:.2f},{-s * 0.24:.2f} {-s * 0.14:.2f},{-s * 0.34:.2f} {-s * 0.14:.2f},{s * 0.26:.2f} {-s * 0.42:.2f},{s * 0.36:.2f}"
    p2 = f"{-s * 0.14:.2f},{-s * 0.34:.2f} {s * 0.14:.2f},{-s * 0.22:.2f} {s * 0.14:.2f},{s * 0.38:.2f} {-s * 0.14:.2f},{s * 0.26:.2f}"
    p3 = f"{s * 0.14:.2f},{-s * 0.22:.2f} {s * 0.42:.2f},{-s * 0.32:.2f} {s * 0.42:.2f},{s * 0.28:.2f} {s * 0.14:.2f},{s * 0.38:.2f}"
    route = (
        f"M {-s * 0.28:.2f} {s * 0.16:.2f} "
        f"Q {-s * 0.06:.2f} {s * 0.04:.2f} {s * 0.10:.2f} {-s * 0.02:.2f}"
    )
    pin = (
        f"M {s * 0.16:.2f} {-s * 0.02:.2f} "
        f"C {s * 0.16:.2f} {-s * 0.14:.2f}, {s * 0.02:.2f} {-s * 0.20:.2f}, {s * 0.02:.2f} {-s * 0.32:.2f} "
        f"A {s * 0.14:.2f} {s * 0.14:.2f} 0 1 1 {s * 0.30:.2f} {-s * 0.32:.2f} "
        f"C {s * 0.30:.2f} {-s * 0.20:.2f}, {s * 0.16:.2f} {-s * 0.14:.2f}, {s * 0.16:.2f} {-s * 0.02:.2f} Z"
    )
    return p.group(
        p.polygon(p1, fill=pal["secondary"], stroke=pal["bg"], stroke_width=s * 0.02, linejoin="round")
        + p.polygon(p2, fill=pal["secondary"], stroke=pal["bg"], stroke_width=s * 0.02, linejoin="round")
        + p.polygon(p3, fill=pal["secondary"], stroke=pal["bg"], stroke_width=s * 0.02, linejoin="round")
        + p.path(route, stroke=pal["primary"], stroke_width=s * 0.044, linecap="round")
        + p.circle(-s * 0.28, s * 0.16, s * 0.052, fill=pal["primary"])
        + p.path(pin, fill=pal["primary"], stroke=pal["bg"], stroke_width=s * 0.022, linejoin="round")
        + p.circle(s * 0.16, -s * 0.32, s * 0.048, fill=pal["detail"])
    )


GENERATORS = {
    "clock": _clock, "coin": _coin, "chart": _chart, "people": _people,
    "scales": _scales, "document": _document, "device": _device,
    "shield": _shield, "rocket": _rocket, "building": _building,
    "bulb": _bulb, "gear": _gear, "brain": _brain, "map": _map,
}


def render_object(kind: str, theme: dict[str, str], x: float, y: float,
                  size: float, data_id: str | None = None, *,
                  surface: dict[str, str] | None = None) -> str:
    """Desenha um objeto procedural centrado em (x, y). Falha fechado se desconhecido."""
    generator = GENERATORS.get(kind)
    if generator is None:
        raise ValueError(f"objeto procedural desconhecido: {kind!r}")
    pal = _object_palette(theme, surface)
    body = generator(pal, size)
    return p.group(body, transform=f"translate({x:.2f},{y:.2f})", data_id=data_id)
