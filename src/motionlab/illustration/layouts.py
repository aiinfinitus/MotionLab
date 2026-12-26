"""Layouts de cena: receitas editoriais dedicadas por formato (16:9, 9:16, 1:1).

Todos os 7 layouts consomem apenas tokens e paletas de superficie verificadas.
Cada formato possui geometria propria (sem recorte ou esticamento horizontal) e
reserva ~18-20% da altura inferior para futuras legendas.
Falha fechado para `layout` desconhecido (DEFECT-CORE-013).
"""

from __future__ import annotations

from dataclasses import dataclass

from . import primitives as p
from .fonts import measure_text
from .objects import render_object
from .tokens import (
    LAYOUT_GROUND_ROLE,
    card_palette,
    ground_tokens,
    theme_name_from_tokens,
)


@dataclass(frozen=True)
class Grid:
    width: int
    height: int
    fmt: str
    margin_x: float
    top_bar_y: float
    top_text_y: float
    content_top: float
    content_bottom: float
    footer_text_y: float
    chrome_size: float
    footer_size: float
    rule_w: float

    @property
    def content_w(self) -> float:
        return self.width - self.margin_x * 2

    @property
    def content_h(self) -> float:
        return self.content_bottom - self.content_top


def _grid(width: int, height: int, fmt: str | None = None) -> Grid:
    resolved = fmt or (
        "9:16" if height > width else ("1:1" if height == width else "16:9")
    )
    if resolved == "9:16":
        return Grid(
            width=width, height=height, fmt=resolved,
            margin_x=width * 0.062,
            top_bar_y=124.0, top_text_y=90.0,
            content_top=168.0, content_bottom=height * 0.805,
            footer_text_y=height - 62.0,
            chrome_size=21.0, footer_size=19.0, rule_w=2.0,
        )
    if resolved == "1:1":
        return Grid(
            width=width, height=height, fmt=resolved,
            margin_x=width * 0.060,
            top_bar_y=94.0, top_text_y=64.0,
            content_top=128.0, content_bottom=height * 0.805,
            footer_text_y=height - 40.0,
            chrome_size=18.0, footer_size=16.0, rule_w=2.0,
        )
    return Grid(
        width=width, height=height, fmt="16:9",
        margin_x=width * 0.05,
        top_bar_y=88.0, top_text_y=62.0,
        content_top=124.0, content_bottom=height * 0.805,
        footer_text_y=height - 40.0,
        chrome_size=18.0, footer_size=15.0, rule_w=2.0,
    )


def layout_ground(plan: dict, theme_tokens: dict[str, str]) -> dict[str, str]:
    """Resolve a paleta de fundo editorial para a cena."""
    t_name = plan.get("theme") or theme_name_from_tokens(theme_tokens)
    role = LAYOUT_GROUND_ROLE.get(plan.get("layout", ""), "light")
    return ground_tokens(t_name, role)


def _frame(g: Grid, ground: dict[str, str], index: int, total: int,
           label: str, *, layout: str) -> str:
    """Cabecalho editorial sem colisao + rodape abaixo da zona de legendas."""
    left_x = g.margin_x
    right_x = g.width - g.margin_x
    counter = f"{index:02d} / {total:02d}"
    tracking_em = 0.14
    counter_w = measure_text(counter, g.chrome_size, "mono", tracking_em)
    is_title = layout == "title"
    badge_r = 42.0 if (is_title and g.fmt == "16:9") else (38.0 if is_title else 0.0)

    right_reserve = (badge_r * 2 + 28.0) if is_title else (counter_w + 28.0)
    avail_label_w = max(120.0, g.content_w - right_reserve)

    label_upper = label.upper()
    label_size, label_lines = p.fit_text(
        label_upper, avail_label_w, g.chrome_size * 2.5,
        family="mono", max_size=g.chrome_size, min_size=13.0,
        line_height=1.18, max_lines=2, letter_spacing_em=tracking_em,
    )
    parts: list[str] = []
    if len(label_lines) == 1:
        parts.append(p.text(
            left_x, g.top_text_y, label_lines[0],
            size=label_size, family="mono", fill=ground["rule"],
            weight="500", spacing_em=tracking_em,
        ))
    else:
        start_y = g.top_text_y - label_size * 0.55
        for i, ln in enumerate(label_lines[:2]):
            parts.append(p.text(
                left_x, start_y + i * label_size * 1.18, ln,
                size=label_size, family="mono", fill=ground["rule"],
                weight="500", spacing_em=tracking_em,
            ))

    if is_title:
        cx = right_x - badge_r
        cy = max(badge_r + 12.0, g.top_bar_y - badge_r - 12.0)
        parts.append(p.circle(cx, cy, badge_r, fill="none",
                              stroke=ground["rule"], stroke_width=2.0))
        parts.append(p.text(
            cx, cy + 8.0, f"{index:02d}",
            size=22.0, family="mono", fill=ground["rule"],
            weight="500", anchor="middle", spacing_em=0.10,
        ))
        rule_end_x = right_x - badge_r * 2 - 22.0
        parts.append(p.line(left_x, g.top_bar_y, rule_end_x, g.top_bar_y,
                            stroke=ground["rule"], width=g.rule_w))
    else:
        parts.append(p.text(
            right_x, g.top_text_y, counter,
            size=g.chrome_size, family="mono", fill=ground["rule"],
            weight="500", spacing_em=tracking_em, anchor="end",
        ))
        parts.append(p.line(left_x, g.top_bar_y, right_x, g.top_bar_y,
                            stroke=ground["rule"], width=g.rule_w))

    # Rodape discreto abaixo da area reservada para legendas (~19% inferiores)
    footer_label = label_upper
    f_counter_w = measure_text(counter, g.footer_size, "mono", 0.12)
    f_avail_w = max(100.0, g.content_w - f_counter_w - 28.0)
    f_size, f_lines = p.fit_text(
        footer_label, f_avail_w, g.footer_size * 1.5,
        family="mono", max_size=g.footer_size, min_size=12.0,
        line_height=1.1, max_lines=1, letter_spacing_em=0.12,
    )
    if f_lines:
        parts.append(p.text(
            left_x, g.footer_text_y, f_lines[0],
            size=f_size, family="mono", fill=ground["ink_soft"],
            weight="500", spacing_em=0.12,
        ))
    parts.append(p.text(
        right_x, g.footer_text_y, counter,
        size=g.footer_size, family="mono", fill=ground["ink_soft"],
        weight="500", spacing_em=0.12, anchor="end",
    ))
    return "".join(parts)


def _draw_wrapped_lines(x: float, y_top: float, lines: list[str], *,
                        size: float, line_height: float, family: str,
                        fill: str, weight: str = "500",
                        spacing_em: float = 0.0, anchor: str = "start") -> tuple[str, float]:
    """Desenha linhas medidas a partir do topo real da caixa. Devolve (svg, y_bottom)."""
    if not lines:
        return "", y_top
    parts: list[str] = []
    baseline0 = y_top + size * 0.80
    step = size * line_height
    for i, ln in enumerate(lines):
        parts.append(p.text(
            x, baseline0 + i * step, ln,
            size=size, family=family, fill=fill,
            weight=weight, spacing_em=spacing_em, anchor=anchor,
        ))
    return "".join(parts), y_top + len(lines) * step


def _section_headline(g: Grid, ground: dict[str, str], text: str, *,
                      max_size: float, max_height: float,
                      max_lines: int = 2, max_width: float | None = None) -> tuple[str, float]:
    w = max_width if max_width is not None else g.content_w
    size, lines = p.fit_text(
        text, w, max_height,
        family="serif", max_size=max_size, min_size=28.0,
        line_height=1.06, max_lines=max_lines, letter_spacing_em=-0.02,
    )
    return _draw_wrapped_lines(
        g.margin_x, g.content_top, lines,
        size=size, line_height=1.06, family="serif",
        fill=ground["ink"], weight="500", spacing_em=-0.02,
    )


def _object_panel_surface(ground: dict[str, str]) -> dict[str, str]:
    """Garante contraste do objeto quando desenhado dentro de um painel de ground."""
    return {
        "bg": ground["panel"],
        "ink": ground["ink"],
        "obj_primary": ground["obj_primary"],
        "obj_secondary": ground["obj_secondary"],
        "obj_detail": ground["panel"],
    }


def _render_object_stage(objects: list[dict], t: dict[str, str],
                         surface: dict[str, str],
                         x: float, y: float, w: float, h: float, *,
                         fill: str | None = None,
                         border: str | None = None,
                         radius: float = 22.0,
                         single_scale: float = 0.72,
                         multi_cols: int = 2,
                         show_outer_ring: bool = False) -> str:
    """Desenha 1..4 objetos com proporcao equilibrada (CP-02 / CP-05)."""
    if not objects:
        return ""
    parts: list[str] = []
    if fill:
        parts.append(p.rect(
            x, y, w, h, fill=fill, radius=radius,
            stroke=border, stroke_width=2.0 if border else 0.0,
        ))
    items = objects[:4]
    if len(items) == 1:
        cx, cy = x + w / 2, y + h / 2
        obj_sz = min(w, h) * single_scale
        if show_outer_ring:
            parts.append(p.circle(cx, cy, min(w, h) * 0.44, fill="none",
                                  stroke=surface["obj_primary"], stroke_width=1.8))
        parts.append(render_object(
            items[0]["kind"], t, cx, cy, obj_sz,
            data_id=items[0]["id"], surface=surface,
        ))
    else:
        cols = min(multi_cols, len(items))
        rows = (len(items) + cols - 1) // cols
        cw, ch = w / cols, h / rows
        for idx_o, obj in enumerate(items):
            r, c = divmod(idx_o, cols)
            cx = x + c * cw + cw / 2
            cy = y + r * ch + ch / 2
            parts.append(render_object(
                obj["kind"], t, cx, cy, min(cw, ch) * 0.68,
                data_id=obj["id"], surface=surface,
            ))
    return "".join(parts)


# ---------------------------------------------------------------------------
# TITLE — Hero editorial com foco amplo e moldura proporcional (CP-05)
# ---------------------------------------------------------------------------
def _layout_title(plan: dict, t: dict[str, str], g: Grid,
                  ground: dict[str, str], index: int, total: int) -> str:
    headline = plan.get("headline", "")
    sub = plan.get("subhead", "")
    objects = plan.get("objects", [])
    kicker = (plan.get("footer") or "MotionLab").upper()
    parts: list[str] = []

    if g.fmt == "16:9":
        text_w = g.content_w * (0.62 if objects else 0.88)
        kicker_y = g.content_top + 52.0
        parts.append(p.line(g.margin_x, kicker_y, g.margin_x + 116.0, kicker_y,
                            stroke=ground["accent"], width=3.0))
        k_size, k_lines = p.fit_text(
            kicker, text_w, 40.0,
            family="mono", max_size=19.0, min_size=13.0,
            line_height=1.15, max_lines=1, letter_spacing_em=0.16,
        )
        parts.append(p.text(
            g.margin_x, kicker_y + 36.0, k_lines[0] if k_lines else "",
            size=k_size, family="mono", fill=ground["accent"],
            weight="500", spacing_em=0.16,
        ))
        h_top = kicker_y + 76.0
        h_size, h_lines = p.fit_text(
            headline, text_w, 350.0,
            family="serif", max_size=132.0, min_size=52.0,
            line_height=0.96, max_lines=3, letter_spacing_em=-0.025,
        )
        h_svg, h_bot = _draw_wrapped_lines(
            g.margin_x, h_top, h_lines,
            size=h_size, line_height=0.96, family="serif",
            fill=ground["accent"], weight="500", spacing_em=-0.025,
        )
        parts.append(h_svg)
        if sub:
            s_top = h_bot + 38.0
            s_max_h = max(70.0, g.content_bottom - s_top - 24.0)
            s_size, s_lines = p.fit_text(
                sub, min(text_w, g.content_w * 0.56), s_max_h,
                family="serif", max_size=38.0, min_size=22.0,
                line_height=1.34, max_lines=4,
            )
            s_svg, _ = _draw_wrapped_lines(
                g.margin_x, s_top, s_lines,
                size=s_size, line_height=1.34, family="serif",
                fill=ground["ink"], weight="400",
            )
            parts.append(s_svg)
        if objects:
            # Moldura editorial proporcional com halo circular (CP-05)
            stage_w = g.content_w * 0.30
            stage_h = min(g.content_h - 68.0, stage_w * 1.12)
            stage_x = g.width - g.margin_x - stage_w
            stage_y = g.content_top + (g.content_h - stage_h) / 2
            parts.append(_render_object_stage(
                objects, t, _object_panel_surface(ground),
                stage_x, stage_y, stage_w, stage_h,
                fill=ground["panel"], border=ground["border"],
                radius=26.0, single_scale=0.68, show_outer_ring=True,
            ))

    elif g.fmt == "9:16":
        kicker_y = g.content_top + 48.0
        parts.append(p.line(g.margin_x, kicker_y, g.margin_x + 104.0, kicker_y,
                            stroke=ground["accent"], width=3.0))
        k_size, k_lines = p.fit_text(
            kicker, g.content_w, 46.0,
            family="mono", max_size=21.0, min_size=16.0,
            line_height=1.2, max_lines=2, letter_spacing_em=0.14,
        )
        k_svg, k_bot = _draw_wrapped_lines(
            g.margin_x, kicker_y + 18.0, k_lines,
            size=k_size, line_height=1.2, family="mono",
            fill=ground["accent"], weight="500", spacing_em=0.14,
        )
        parts.append(k_svg)
        h_top = k_bot + 36.0
        h_size, h_lines = p.fit_text(
            headline, g.content_w, 460.0,
            family="serif", max_size=114.0, min_size=50.0,
            line_height=1.00, max_lines=4, letter_spacing_em=-0.025,
        )
        h_svg, h_bot = _draw_wrapped_lines(
            g.margin_x, h_top, h_lines,
            size=h_size, line_height=1.00, family="serif",
            fill=ground["accent"], weight="500", spacing_em=-0.025,
        )
        parts.append(h_svg)
        cursor_y = h_bot + 38.0
        if sub:
            s_size, s_lines = p.fit_text(
                sub, g.content_w, 220.0,
                family="serif", max_size=40.0, min_size=26.0,
                line_height=1.34, max_lines=4,
            )
            s_svg, cursor_y = _draw_wrapped_lines(
                g.margin_x, cursor_y, s_lines,
                size=s_size, line_height=1.34, family="serif",
                fill=ground["ink"], weight="400",
            )
            parts.append(s_svg)
            cursor_y += 42.0
        if objects:
            stage_h = min(560.0, max(300.0, g.content_bottom - cursor_y - 18.0))
            stage_y = g.content_bottom - stage_h - 10.0
            parts.append(_render_object_stage(
                objects, t, _object_panel_surface(ground),
                g.margin_x, stage_y, g.content_w, stage_h,
                fill=ground["panel"], border=ground["border"],
                radius=28.0, single_scale=0.68, multi_cols=min(4, len(objects)),
                show_outer_ring=True,
            ))

    else:  # 1:1
        kicker_y = g.content_top + 28.0
        parts.append(p.line(g.margin_x, kicker_y, g.margin_x + 90.0, kicker_y,
                            stroke=ground["accent"], width=3.0))
        k_size, k_lines = p.fit_text(
            kicker, g.content_w, 40.0,
            family="mono", max_size=18.0, min_size=13.0,
            line_height=1.18, max_lines=1, letter_spacing_em=0.14,
        )
        parts.append(p.text(
            g.margin_x, kicker_y + 34.0, k_lines[0] if k_lines else "",
            size=k_size, family="mono", fill=ground["accent"],
            weight="500", spacing_em=0.14,
        ))
        h_top = kicker_y + 68.0
        h_size, h_lines = p.fit_text(
            headline, g.content_w, 300.0,
            family="serif", max_size=94.0, min_size=46.0,
            line_height=1.00, max_lines=3, letter_spacing_em=-0.025,
        )
        h_svg, h_bot = _draw_wrapped_lines(
            g.margin_x, h_top, h_lines,
            size=h_size, line_height=1.00, family="serif",
            fill=ground["accent"], weight="500", spacing_em=-0.025,
        )
        parts.append(h_svg)
        lower_y = max(h_bot + 32.0, g.content_top + g.content_h * 0.50)
        lower_h = max(180.0, g.content_bottom - lower_y - 12.0)
        sub_w = g.content_w * (0.56 if objects else 0.96)
        if sub:
            s_size, s_lines = p.fit_text(
                sub, sub_w, lower_h,
                family="serif", max_size=34.0, min_size=22.0,
                line_height=1.34, max_lines=4,
            )
            s_svg, _ = _draw_wrapped_lines(
                g.margin_x, lower_y + 24.0, s_lines,
                size=s_size, line_height=1.34, family="serif",
                fill=ground["ink"], weight="400",
            )
            parts.append(s_svg)
        if objects:
            box_w = g.content_w * 0.38
            box_x = g.margin_x + g.content_w - box_w
            parts.append(_render_object_stage(
                objects, t, _object_panel_surface(ground),
                box_x, lower_y, box_w, lower_h,
                fill=ground["panel"], border=ground["border"],
                radius=24.0, single_scale=0.68, show_outer_ring=True,
            ))

    return "".join(parts)


# ---------------------------------------------------------------------------
# CARDS_ROW — 1..8 blocos + objetos opcionais de bloco e cena
# ---------------------------------------------------------------------------
def _card_item(t: dict[str, str], t_name: str, block: dict, slot_index: int,
               x: float, y: float, w: float, h: float, *,
               horizontal: bool = False, fmt: str = "16:9") -> str:
    pal = card_palette(t_name, slot_index)
    pad_x = max(20.0, min(36.0, w * 0.085))
    pad_y = max(18.0, min(32.0, h * 0.09))
    radius = min(18.0, min(w, h) * 0.055)
    parts = [
        p.rect(x, y, w, h, fill=pal["bg"], radius=radius,
               stroke=pal["border"], stroke_width=2.0),
    ]

    idx_str = (block.get("index") or f"{slot_index + 1:02d}").upper()
    idx_min = 19.0 if fmt == "9:16" else 15.0
    idx_size = max(idx_min, min(22.0, h * 0.075))
    parts.append(p.text(
        x + pad_x, y + pad_y + idx_size * 0.85, idx_str,
        size=idx_size, family="mono", fill=pal["accent"],
        weight="500", spacing_em=0.14,
    ))

    has_obj = bool(block.get("object"))
    meta_min = 19.0 if fmt == "9:16" else 13.0
    meta_max = 24.0 if fmt == "9:16" else 19.0

    if horizontal:
        obj_area = min(h * 0.64, w * 0.19) if has_obj else 0.0
        text_w = w - pad_x * 2 - (obj_area + 24.0 if has_obj else 0.0)
        if has_obj:
            ocx = x + w - pad_x - obj_area / 2
            ocy = y + h / 2
            parts.append(render_object(
                block["object"], t, ocx, ocy, obj_area * 0.88, surface=pal,
            ))
        meta = (block.get("meta") or "").strip()
        meta_h = 0.0
        if meta:
            meta_size, meta_lines = p.fit_text(
                meta.upper(), text_w, h * 0.30,
                family="mono", max_size=min(meta_max, h * 0.12), min_size=meta_min,
                line_height=1.20, max_lines=2, letter_spacing_em=0.09,
            )
            meta_h = len(meta_lines) * meta_size * 1.20
            meta_svg, _ = _draw_wrapped_lines(
                x + pad_x, y + h - pad_y - meta_h, meta_lines,
                size=meta_size, line_height=1.20, family="mono",
                fill=pal["ink_soft"], weight="500", spacing_em=0.09,
            )
            parts.append(meta_svg)
        title_top = y + pad_y + idx_size * 1.32 + 6.0
        title_max_h = max(34.0, (y + h - pad_y - meta_h - 10.0) - title_top)
        t_size, t_lines = p.fit_text(
            block.get("title", ""), text_w, title_max_h,
            family="serif", max_size=min(50.0, h * 0.28), min_size=22.0,
            line_height=1.06, max_lines=2, letter_spacing_em=-0.015,
        )
        t_svg, _ = _draw_wrapped_lines(
            x + pad_x, title_top, t_lines,
            size=t_size, line_height=1.06, family="serif",
            fill=pal["ink"], weight="500", spacing_em=-0.015,
        )
        parts.append(t_svg)
    else:
        if has_obj:
            obj_size = min(w * 0.30, h * 0.24, 120.0)
            ocx = x + w - pad_x - obj_size * 0.50
            ocy = y + pad_y + obj_size * 0.50
            parts.append(render_object(
                block["object"], t, ocx, ocy, obj_size, surface=pal,
            ))
        meta = (block.get("meta") or "").strip()
        meta_y_top = y + h - pad_y
        if meta:
            m_size, m_lines = p.fit_text(
                meta.upper(), w - pad_x * 2, h * 0.24,
                family="mono", max_size=meta_max, min_size=meta_min,
                line_height=1.22, max_lines=2, letter_spacing_em=0.10,
            )
            m_h = len(m_lines) * m_size * 1.22
            meta_y_top = y + h - pad_y - m_h
            m_svg, _ = _draw_wrapped_lines(
                x + pad_x, meta_y_top, m_lines,
                size=m_size, line_height=1.22, family="mono",
                fill=pal["ink_soft"], weight="500", spacing_em=0.10,
            )
            parts.append(m_svg)
        title_max_h = max(48.0, h * 0.42)
        t_size, t_lines = p.fit_text(
            block.get("title", ""), w - pad_x * 2, title_max_h,
            family="serif", max_size=min(52.0, h * 0.145), min_size=22.0,
            line_height=1.04, max_lines=3, letter_spacing_em=-0.015,
        )
        t_h = len(t_lines) * t_size * 1.04
        min_title_top = y + pad_y + max(idx_size * 1.5, h * 0.28)
        t_top = max(min_title_top, meta_y_top - 16.0 - t_h)
        t_svg, _ = _draw_wrapped_lines(
            x + pad_x, t_top, t_lines,
            size=t_size, line_height=1.04, family="serif",
            fill=pal["ink"], weight="500", spacing_em=-0.015,
        )
        parts.append(t_svg)

    return p.group("".join(parts), id=block["id"], data_id=block["id"])


def _layout_scene_objects_strip(objects: list[dict], t: dict[str, str],
                                ground: dict[str, str], g: Grid,
                                right_align: bool = True,
                                y_center: float | None = None,
                                badge_side: float = 56.0) -> tuple[str, float]:
    """Desenha emblemas discretos para scene.objects[] (evita descarte silencioso)."""
    if not objects:
        return "", 0.0
    items = objects[:4]
    gap = 12.0
    total_w = len(items) * badge_side + (len(items) - 1) * gap
    if right_align:
        start_x = g.width - g.margin_x - total_w
    else:
        start_x = g.margin_x + (g.content_w - total_w) / 2
    cy = y_center if y_center is not None else (g.content_top + badge_side / 2 + 6.0)
    parts: list[str] = []
    badge_surface = _object_panel_surface(ground)
    for idx_o, obj in enumerate(items):
        cx = start_x + idx_o * (badge_side + gap) + badge_side / 2
        parts.append(p.group(
            p.rect(cx - badge_side / 2, cy - badge_side / 2,
                   badge_side, badge_side, fill=ground["panel"],
                   radius=badge_side * 0.22, stroke=ground["border"], stroke_width=1.8)
            + render_object(obj["kind"], t, cx, cy, badge_side * 0.68, surface=badge_surface),
            data_id=obj["id"],
        ))
    return "".join(parts), total_w


def _layout_cards(plan: dict, t: dict[str, str], g: Grid,
                  ground: dict[str, str], index: int, total: int) -> str:
    blocks = plan.get("blocks", [])
    objects = plan.get("objects", [])
    if not blocks:
        return _layout_summary(plan, t, g, ground, index, total)
    t_name = plan.get("theme") or theme_name_from_tokens(t)
    count = len(blocks)

    parts: list[str] = []
    obj_reserve = 0.0
    if objects and g.fmt != "9:16":
        obj_svg, obj_w = _layout_scene_objects_strip(objects, t, ground, g, right_align=True)
        parts.append(obj_svg)
        obj_reserve = obj_w + 24.0

    head_max_h = 150.0 if g.fmt != "9:16" else 190.0
    head_max_sz = 78.0 if g.fmt == "16:9" else (70.0 if g.fmt == "9:16" else 62.0)
    head_svg, head_bot = _section_headline(
        g, ground, plan.get("headline", ""),
        max_size=head_max_sz, max_height=head_max_h, max_lines=2,
        max_width=g.content_w - obj_reserve,
    )
    parts.insert(0, head_svg)

    top = head_bot + (38.0 if g.fmt == "16:9" else 40.0)
    bottom_limit = g.content_bottom
    if objects and g.fmt == "9:16":
        obj_bar_h = 84.0
        bottom_limit = g.content_bottom - obj_bar_h - 18.0
        obj_svg, _ = _layout_scene_objects_strip(
            objects, t, ground, g, right_align=False,
            y_center=g.content_bottom - obj_bar_h / 2, badge_side=64.0,
        )
        parts.append(obj_svg)

    avail_h = bottom_limit - top
    if g.fmt == "9:16":
        cols = 1 if count <= 4 else 2
        rows = (count + cols - 1) // cols
        gap_x, gap_y = 22.0, (22.0 if count <= 4 else 18.0)
        card_w = (g.content_w - gap_x * (cols - 1)) / cols
        card_h = (avail_h - gap_y * (rows - 1)) / rows
        for i, block in enumerate(blocks):
            r, c = divmod(i, cols)
            parts.append(_card_item(
                t, t_name, block, i,
                g.margin_x + c * (card_w + gap_x),
                top + r * (card_h + gap_y),
                card_w, card_h, horizontal=(cols == 1), fmt=g.fmt,
            ))
    elif g.fmt == "1:1":
        cols = 1 if count == 1 else 2
        rows = (count + cols - 1) // cols
        gap_x, gap_y = 24.0, 22.0
        card_w = (g.content_w - gap_x * (cols - 1)) / cols
        card_h = (avail_h - gap_y * (rows - 1)) / rows
        for i, block in enumerate(blocks):
            r, c = divmod(i, cols)
            parts.append(_card_item(
                t, t_name, block, i,
                g.margin_x + c * (card_w + gap_x),
                top + r * (card_h + gap_y),
                card_w, card_h, horizontal=(rows > 2), fmt=g.fmt,
            ))
    else:  # 16:9
        cols = count if count <= 4 else (count + 1) // 2
        rows = 1 if count <= 4 else 2
        gap_x, gap_y = 26.0, 24.0
        card_w = (g.content_w - gap_x * (cols - 1)) / cols
        card_h = (avail_h - gap_y * (rows - 1)) / rows
        for i, block in enumerate(blocks):
            r, c = divmod(i, cols)
            parts.append(_card_item(
                t, t_name, block, i,
                g.margin_x + c * (card_w + gap_x),
                top + r * (card_h + gap_y),
                card_w, card_h, horizontal=(rows == 2), fmt=g.fmt,
            ))
    return "".join(parts)


# ---------------------------------------------------------------------------
# PROCESS — Etapas numeradas com divisoria interna e timeline vertical em 9:16
# ---------------------------------------------------------------------------
def _layout_process(plan: dict, t: dict[str, str], g: Grid,
                    ground: dict[str, str], index: int, total: int) -> str:
    steps = plan.get("steps", [])
    objects = plan.get("objects", [])
    head_max_h = 128.0 if g.fmt == "16:9" else 170.0
    head_max_sz = 76.0 if g.fmt == "16:9" else (68.0 if g.fmt == "9:16" else 58.0)

    parts: list[str] = []
    obj_reserve = 0.0
    if objects and g.fmt != "9:16":
        obj_svg, obj_w = _layout_scene_objects_strip(objects, t, ground, g, right_align=True)
        parts.append(obj_svg)
        obj_reserve = obj_w + 24.0

    head_svg, head_bot = _section_headline(
        g, ground, plan.get("headline", ""),
        max_size=head_max_sz, max_height=head_max_h, max_lines=2,
        max_width=g.content_w - obj_reserve,
    )
    parts.insert(0, head_svg)

    if not steps:
        return "".join(parts)

    count = len(steps)
    top = head_bot + (38.0 if g.fmt == "16:9" else 40.0)
    bottom_limit = g.content_bottom
    if objects and g.fmt == "9:16":
        obj_bar_h = 84.0
        bottom_limit = g.content_bottom - obj_bar_h - 18.0
        obj_svg, _ = _layout_scene_objects_strip(
            objects, t, ground, g, right_align=False,
            y_center=g.content_bottom - obj_bar_h / 2, badge_side=66.0,
        )
        parts.append(obj_svg)

    avail_h = bottom_limit - top
    card_bg = ground["panel"]
    card_border = ground["border"]
    card_ink = ground["obj_primary"] if ground["role"] == "accent" else ground["ink"]
    meta_min = 19.0 if g.fmt == "9:16" else 13.0
    meta_max = 24.0 if g.fmt == "9:16" else 19.0

    if g.fmt == "9:16":
        gap_y = 20.0 if count <= 4 else 16.0
        card_h = (avail_h - gap_y * (count - 1)) / count
        axis_x = g.margin_x + 34.0
        badge_r = 28.0 if count <= 5 else 24.0
        card_x = g.margin_x + 88.0
        card_w = g.width - g.margin_x - card_x

        if count > 1:
            y_first = top + card_h / 2
            y_last = top + (count - 1) * (card_h + gap_y) + card_h / 2
            parts.append(p.line(axis_x, y_first, axis_x, y_last,
                                stroke=card_border, width=2.5))

        for i, step in enumerate(steps):
            sy = top + i * (card_h + gap_y)
            cy = sy + card_h / 2
            step_parts = [
                p.circle(axis_x, cy, badge_r, fill=card_bg,
                         stroke=card_border, stroke_width=2.0),
                p.text(axis_x, cy + 7.0, f"{i + 1:02d}",
                       size=20.0 if count <= 5 else 17.0, family="mono",
                       fill=card_ink, weight="500", anchor="middle", spacing_em=0.06),
                p.rect(card_x, sy, card_w, card_h, fill=card_bg,
                       radius=18.0, stroke=card_border, stroke_width=2.0),
            ]
            pad_x, pad_y = 28.0, 20.0
            meta = (step.get("meta") or "").strip()
            meta_h = 0.0
            if meta:
                m_size, m_lines = p.fit_text(
                    meta.upper(), card_w - pad_x * 2, card_h * 0.36,
                    family="mono", max_size=meta_max, min_size=meta_min,
                    line_height=1.20, max_lines=2, letter_spacing_em=0.09,
                )
                meta_h = len(m_lines) * m_size * 1.20
                m_svg, _ = _draw_wrapped_lines(
                    card_x + pad_x, sy + card_h - pad_y - meta_h, m_lines,
                    size=m_size, line_height=1.20, family="mono",
                    fill=card_ink, weight="500", spacing_em=0.09,
                )
                step_parts.append(m_svg)
            t_max_h = max(36.0, card_h - pad_y * 2 - meta_h - 10.0)
            t_size, t_lines = p.fit_text(
                step.get("title", ""), card_w - pad_x * 2, t_max_h,
                family="serif", max_size=40.0, min_size=22.0,
                line_height=1.08, max_lines=2, letter_spacing_em=-0.015,
            )
            t_svg, _ = _draw_wrapped_lines(
                card_x + pad_x, sy + pad_y, t_lines,
                size=t_size, line_height=1.08, family="serif",
                fill=card_ink, weight="500", spacing_em=-0.015,
            )
            step_parts.append(t_svg)
            parts.append(p.group("".join(step_parts), id=step["id"], data_id=step["id"]))
    else:
        if g.fmt == "16:9":
            cols = count if count <= 4 else (count + 1) // 2
            rows = 1 if count <= 4 else 2
        else:
            cols = 1 if count == 1 else 2
            rows = (count + cols - 1) // cols
        gap_x, gap_y = 24.0, 22.0
        box_w = (g.content_w - gap_x * (cols - 1)) / cols
        box_h = (avail_h - gap_y * (rows - 1)) / rows
        pad_x = max(20.0, min(32.0, box_w * 0.08))
        pad_y = max(18.0, min(30.0, box_h * 0.09))

        for i, step in enumerate(steps):
            r, c = divmod(i, cols)
            x = g.margin_x + c * (box_w + gap_x)
            y = top + r * (box_h + gap_y)
            idx_size = max(15.0, min(20.0, box_h * 0.06))
            div_y = y + pad_y + idx_size * 1.45 + 8.0
            step_parts = [
                p.rect(x, y, box_w, box_h, fill=card_bg,
                       radius=16.0, stroke=card_border, stroke_width=2.0),
                p.text(x + pad_x, y + pad_y + idx_size * 0.85,
                       f"{i + 1:02d}", size=idx_size, family="mono",
                       fill=card_ink, weight="500", spacing_em=0.14),
                p.line(x + pad_x, div_y, x + box_w - pad_x, div_y,
                       stroke=card_border, width=1.8),
            ]
            if c < cols - 1 and i < count - 1:
                mid_y = y + box_h / 2
                step_parts.append(p.line(
                    x + box_w + 4.0, mid_y, x + box_w + gap_x - 4.0, mid_y,
                    stroke=card_border, width=2.5,
                ))
            meta = (step.get("meta") or "").strip()
            meta_top = y + box_h - pad_y
            if meta:
                m_size, m_lines = p.fit_text(
                    meta.upper(), box_w - pad_x * 2, box_h * 0.28,
                    family="mono", max_size=meta_max, min_size=meta_min,
                    line_height=1.22, max_lines=3, letter_spacing_em=0.09,
                )
                m_h = len(m_lines) * m_size * 1.22
                meta_top = y + box_h - pad_y - m_h
                m_svg, _ = _draw_wrapped_lines(
                    x + pad_x, meta_top, m_lines,
                    size=m_size, line_height=1.22, family="mono",
                    fill=card_ink, weight="500", spacing_em=0.09,
                )
                step_parts.append(m_svg)
            t_top = div_y + 20.0
            t_max_h = max(38.0, meta_top - t_top - 12.0)
            t_size, t_lines = p.fit_text(
                step.get("title", ""), box_w - pad_x * 2, t_max_h,
                family="serif", max_size=min(48.0, box_h * 0.16), min_size=22.0,
                line_height=1.06, max_lines=3, letter_spacing_em=-0.015,
            )
            t_svg, _ = _draw_wrapped_lines(
                x + pad_x, t_top, t_lines,
                size=t_size, line_height=1.06, family="serif",
                fill=card_ink, weight="500", spacing_em=-0.015,
            )
            step_parts.append(t_svg)
            parts.append(p.group("".join(step_parts), id=step["id"], data_id=step["id"]))
    return "".join(parts)


# ---------------------------------------------------------------------------
# COMPARISON — Split editorial dual (VS central seguro, sem cruzar rodape!)
# ---------------------------------------------------------------------------
def _layout_comparison(plan: dict, t: dict[str, str], g: Grid,
                       ground: dict[str, str], index: int, total: int) -> str:
    blocks = plan.get("blocks", [])
    objects = plan.get("objects", [])
    t_name = plan.get("theme") or theme_name_from_tokens(t)
    head_max_h = 132.0 if g.fmt != "9:16" else 172.0
    head_max_sz = 74.0 if g.fmt == "16:9" else (66.0 if g.fmt == "9:16" else 56.0)
    head_svg, head_bot = _section_headline(
        g, ground, plan.get("headline", ""),
        max_size=head_max_sz, max_height=head_max_h, max_lines=2,
    )
    parts = [head_svg]

    top = head_bot + 38.0
    avail_h = g.content_bottom - top
    main_blocks = blocks[:2]
    extra_blocks = blocks[2:]
    extra_h = 0.0
    if extra_blocks:
        extra_h = 130.0 if g.fmt != "9:16" else 170.0
        avail_h -= extra_h + 22.0

    meta_min = 20.0 if g.fmt == "9:16" else 14.0
    meta_max = 24.0 if g.fmt == "9:16" else 20.0

    def _comp_panel(block: dict | None, i: int, x: float, y: float,
                    w: float, h: float, stacked: bool) -> str:
        pal = card_palette(t_name, i)
        pad_x = max(26.0, min(46.0, w * 0.08))
        pad_y = max(24.0, min(42.0, h * 0.085))
        p_parts = [p.rect(x, y, w, h, fill=pal["bg"], radius=22.0,
                          stroke=pal["border"], stroke_width=2.2)]
        if block is None:
            return "".join(p_parts)

        idx_str = (block.get("index") or f"{i + 1:02d}").upper()
        idx_sz = 20.0 if g.fmt == "9:16" else 18.0
        p_parts.append(p.text(
            x + pad_x, y + pad_y + idx_sz * 0.85, idx_str,
            size=idx_sz, family="mono", fill=pal["accent"],
            weight="500", spacing_em=0.14,
        ))
        p_parts.append(p.line(
            x + pad_x, y + pad_y + idx_sz * 1.45,
            x + pad_x + 76.0, y + pad_y + idx_sz * 1.45,
            stroke=pal["accent"], width=2.4,
        ))

        has_obj = bool(block.get("object"))
        if stacked:
            obj_area = min(h * 0.56, 175.0) if has_obj else 0.0
            tw = w - pad_x * 2 - (obj_area + 28.0 if has_obj else 0.0)
            if has_obj:
                p_parts.append(render_object(
                    block["object"], t,
                    x + w - pad_x - obj_area / 2, y + h / 2,
                    obj_area * 0.84, surface=pal,
                ))
        else:
            tw = w - pad_x * 2
            if has_obj:
                obj_sz = min(w * 0.28, h * 0.28, 160.0)
                p_parts.append(render_object(
                    block["object"], t,
                    x + w - pad_x - obj_sz * 0.54,
                    y + pad_y + obj_sz * 0.50,
                    obj_sz, surface=pal,
                ))

        meta = (block.get("meta") or "").strip()
        meta_y_top = y + h - pad_y
        if meta:
            m_sz, m_lines = p.fit_text(
                meta.upper(), tw, h * 0.24,
                family="mono", max_size=meta_max, min_size=meta_min,
                line_height=1.22, max_lines=2, letter_spacing_em=0.10,
            )
            m_h = len(m_lines) * m_sz * 1.22
            meta_y_top = y + h - pad_y - m_h
            m_svg, _ = _draw_wrapped_lines(
                x + pad_x, meta_y_top, m_lines,
                size=m_sz, line_height=1.22, family="mono",
                fill=pal["ink_soft"], weight="500", spacing_em=0.10,
            )
            p_parts.append(m_svg)

        t_max_h = max(56.0, meta_y_top - (y + pad_y + idx_sz * 2.1) - 18.0)
        t_sz, t_lines = p.fit_text(
            block.get("title", ""), tw, t_max_h,
            family="serif", max_size=min(74.0, h * 0.19), min_size=26.0,
            line_height=1.02, max_lines=3, letter_spacing_em=-0.02,
        )
        t_h = len(t_lines) * t_sz * 1.02
        t_top = max(y + pad_y + idx_sz * 2.2, meta_y_top - 18.0 - t_h)
        t_svg, _ = _draw_wrapped_lines(
            x + pad_x, t_top, t_lines,
            size=t_sz, line_height=1.02, family="serif",
            fill=pal["ink"], weight="500", spacing_em=-0.02,
        )
        p_parts.append(t_svg)
        return p.group("".join(p_parts), id=block["id"], data_id=block["id"])

    if g.fmt == "9:16":
        gap_y = 66.0
        panel_h = (avail_h - gap_y) / 2
        for i in range(2):
            blk = main_blocks[i] if i < len(main_blocks) else None
            parts.append(_comp_panel(
                blk, i, g.margin_x, top + i * (panel_h + gap_y),
                g.content_w, panel_h, stacked=True,
            ))
        # Badge central seguro entre os dois paineis empilhados
        mid_y = top + panel_h + gap_y / 2
        if objects:
            parts.append(p.circle(g.width / 2, mid_y, 50.0, fill=ground["bg"],
                                  stroke=ground["rule"], stroke_width=2.5))
            parts.append(render_object(
                objects[0]["kind"], t, g.width / 2, mid_y, 64.0,
                data_id=objects[0]["id"], surface=ground,
            ))
        else:
            parts.append(p.circle(g.width / 2, mid_y, 38.0, fill=ground["bg"],
                                  stroke=ground["rule"], stroke_width=2.5))
            parts.append(p.text(g.width / 2, mid_y + 8.0, "VS", size=22.0,
                                family="mono", fill=ground["rule"],
                                weight="500", anchor="middle", spacing_em=0.12))
    else:
        gap_x = 84.0 if g.fmt == "16:9" else 64.0
        panel_w = (g.content_w - gap_x) / 2
        for i in range(2):
            blk = main_blocks[i] if i < len(main_blocks) else None
            parts.append(_comp_panel(
                blk, i, g.margin_x + i * (panel_w + gap_x), top,
                panel_w, avail_h, stacked=False,
            ))
        mid_x = g.width / 2
        mid_y = top + avail_h / 2
        if objects:
            parts.append(p.circle(mid_x, mid_y, 54.0, fill=ground["bg"],
                                  stroke=ground["rule"], stroke_width=2.5))
            parts.append(render_object(
                objects[0]["kind"], t, mid_x, mid_y, 68.0,
                data_id=objects[0]["id"], surface=ground,
            ))
        else:
            parts.append(p.circle(mid_x, mid_y, 40.0, fill=ground["bg"],
                                  stroke=ground["rule"], stroke_width=2.5))
            parts.append(p.text(mid_x, mid_y + 8.0, "VS", size=22.0,
                                family="mono", fill=ground["rule"],
                                weight="500", anchor="middle", spacing_em=0.12))

    # Objetos adicionais (objects[1..3]) sem descarte silencioso
    if len(objects) > 1:
        extra_objs = objects[1:4]
        badge_sz = 46.0
        bx = g.width - g.margin_x - (len(extra_objs) * (badge_sz + 10.0) - 10.0)
        by = g.content_top + badge_sz / 2
        bsurf = _object_panel_surface(ground)
        for k, obj in enumerate(extra_objs):
            cx = bx + k * (badge_sz + 10.0) + badge_sz / 2
            parts.append(p.group(
                p.rect(cx - badge_sz / 2, by - badge_sz / 2, badge_sz, badge_sz,
                       fill=ground["panel"], radius=10.0, stroke=ground["border"], stroke_width=1.6)
                + render_object(obj["kind"], t, cx, by, badge_sz * 0.66, surface=bsurf),
                data_id=obj["id"],
            ))

    # Blocos extras (blocks[2..7]) quando presentes — zero descarte silencioso
    if extra_blocks:
        ey = top + avail_h + 22.0
        ecols = min(3, len(extra_blocks)) if g.fmt != "9:16" else min(2, len(extra_blocks))
        erows = (len(extra_blocks) + ecols - 1) // ecols
        egap = 16.0
        ew = (g.content_w - egap * (ecols - 1)) / ecols
        eh = (extra_h - egap * (erows - 1)) / erows
        for idx_e, blk in enumerate(extra_blocks):
            r, c = divmod(idx_e, ecols)
            parts.append(_card_item(
                t, t_name, blk, idx_e + 2,
                g.margin_x + c * (ew + egap), ey + r * (eh + egap),
                ew, eh, horizontal=True, fmt=g.fmt,
            ))

    return "".join(parts)


# ---------------------------------------------------------------------------
# QUOTE — Pull-quote editorial monumental com barra lateral e medalhao
# ---------------------------------------------------------------------------
def _layout_quote(plan: dict, t: dict[str, str], g: Grid,
                  ground: dict[str, str], index: int, total: int) -> str:
    quote_text = plan.get("headline", "")
    attr = (plan.get("subhead") or "").strip()
    objects = plan.get("objects", [])
    parts: list[str] = []

    rail_x = g.margin_x
    text_x = g.margin_x + (54.0 if g.fmt == "16:9" else 42.0)

    if g.fmt == "16:9":
        text_w = g.content_w * (0.68 if objects else 0.88)
        rail_top = g.content_top + 66.0
        rail_bot = g.content_bottom - 66.0
        parts.append(p.rect(rail_x, rail_top, 10.0, rail_bot - rail_top,
                            fill=ground["accent"], radius=5.0))
        parts.append(p.text(
            text_x, rail_top + 116.0, "“",
            size=190.0, family="serif", fill=ground["accent"], weight="600",
        ))
        q_top = rail_top + 128.0
        q_max_h = max(180.0, rail_bot - q_top - (110.0 if attr else 20.0))
        q_size, q_lines = p.fit_text(
            quote_text, text_w, q_max_h,
            family="serif", max_size=72.0, min_size=30.0,
            line_height=1.18, max_lines=5, letter_spacing_em=-0.02,
        )
        q_svg, q_bot = _draw_wrapped_lines(
            text_x, q_top, q_lines,
            size=q_size, line_height=1.18, family="serif",
            fill=ground["ink"], weight="500", spacing_em=-0.02,
        )
        parts.append(q_svg)
        if attr:
            div_y = min(rail_bot - 66.0, q_bot + 38.0)
            parts.append(p.line(text_x, div_y, text_x + 112.0, div_y,
                                stroke=ground["accent"], width=2.4))
            a_size, a_lines = p.fit_text(
                attr.upper(), text_w, 64.0,
                family="mono", max_size=20.0, min_size=14.0,
                line_height=1.24, max_lines=2, letter_spacing_em=0.12,
            )
            a_svg, _ = _draw_wrapped_lines(
                text_x, div_y + 18.0, a_lines,
                size=a_size, line_height=1.24, family="mono",
                fill=ground["ink_soft"], weight="500", spacing_em=0.12,
            )
            parts.append(a_svg)
        if objects:
            stage_w = g.content_w * 0.24
            stage_h = min(stage_w * 1.15, g.content_h * 0.64)
            stage_x = g.width - g.margin_x - stage_w
            stage_y = g.content_top + (g.content_h - stage_h) / 2
            parts.append(_render_object_stage(
                objects, t, _object_panel_surface(ground),
                stage_x, stage_y, stage_w, stage_h,
                fill=ground["panel"], border=ground["border"],
                radius=24.0, single_scale=0.66, show_outer_ring=True,
            ))

    elif g.fmt == "9:16":
        rail_top = g.content_top + 76.0
        parts.append(p.rect(rail_x, rail_top, 10.0, 620.0,
                            fill=ground["accent"], radius=5.0))
        text_w = g.content_w - 50.0
        parts.append(p.text(
            text_x, rail_top + 118.0, "“",
            size=196.0, family="serif", fill=ground["accent"], weight="600",
        ))
        q_size, q_lines = p.fit_text(
            quote_text, text_w, 600.0,
            family="serif", max_size=68.0, min_size=34.0,
            line_height=1.20, max_lines=7, letter_spacing_em=-0.02,
        )
        q_svg, q_bot = _draw_wrapped_lines(
            text_x, rail_top + 136.0, q_lines,
            size=q_size, line_height=1.20, family="serif",
            fill=ground["ink"], weight="500", spacing_em=-0.02,
        )
        parts.append(q_svg)
        cursor_y = q_bot + 44.0
        if attr:
            parts.append(p.line(text_x, cursor_y, text_x + 112.0, cursor_y,
                                stroke=ground["accent"], width=2.4))
            a_size, a_lines = p.fit_text(
                attr.upper(), text_w, 110.0,
                family="mono", max_size=24.0, min_size=19.0,
                line_height=1.28, max_lines=3, letter_spacing_em=0.10,
            )
            a_svg, cursor_y = _draw_wrapped_lines(
                text_x, cursor_y + 22.0, a_lines,
                size=a_size, line_height=1.28, family="mono",
                fill=ground["ink_soft"], weight="500", spacing_em=0.10,
            )
            parts.append(a_svg)
        if objects:
            stage_h = min(290.0, max(190.0, g.content_bottom - cursor_y - 44.0))
            stage_y = g.content_bottom - stage_h - 14.0
            parts.append(_render_object_stage(
                objects, t, _object_panel_surface(ground),
                g.margin_x, stage_y, g.content_w, stage_h,
                fill=ground["panel"], border=ground["border"],
                radius=24.0, single_scale=0.66, multi_cols=min(4, len(objects)),
                show_outer_ring=True,
            ))

    else:  # 1:1
        rail_top = g.content_top + 48.0
        rail_bot = g.content_bottom - 48.0
        parts.append(p.rect(rail_x, rail_top, 9.0, rail_bot - rail_top,
                            fill=ground["accent"], radius=4.5))
        text_w = g.content_w - 50.0
        parts.append(p.text(
            text_x, rail_top + 104.0, "“",
            size=172.0, family="serif", fill=ground["accent"], weight="600",
        ))
        q_size, q_lines = p.fit_text(
            quote_text, text_w, 340.0,
            family="serif", max_size=58.0, min_size=28.0,
            line_height=1.20, max_lines=6, letter_spacing_em=-0.02,
        )
        q_svg, q_bot = _draw_wrapped_lines(
            text_x, rail_top + 114.0, q_lines,
            size=q_size, line_height=1.20, family="serif",
            fill=ground["ink"], weight="500", spacing_em=-0.02,
        )
        parts.append(q_svg)
        bot_y = max(q_bot + 36.0, rail_bot - 148.0)
        attr_w = text_w * (0.68 if objects else 1.0)
        if attr:
            parts.append(p.line(text_x, bot_y, text_x + 96.0, bot_y,
                                stroke=ground["accent"], width=2.2))
            a_size, a_lines = p.fit_text(
                attr.upper(), attr_w, 96.0,
                family="mono", max_size=19.0, min_size=14.0,
                line_height=1.26, max_lines=3, letter_spacing_em=0.10,
            )
            a_svg, _ = _draw_wrapped_lines(
                text_x, bot_y + 18.0, a_lines,
                size=a_size, line_height=1.26, family="mono",
                fill=ground["ink_soft"], weight="500", spacing_em=0.10,
            )
            parts.append(a_svg)
        if objects:
            sz = 152.0
            parts.append(_render_object_stage(
                objects, t, _object_panel_surface(ground),
                g.width - g.margin_x - sz, rail_bot - sz, sz, sz,
                fill=ground["panel"], border=ground["border"],
                radius=22.0, single_scale=0.66, show_outer_ring=True,
            ))

    return "".join(parts)


# ---------------------------------------------------------------------------
# BIG_STAT — KPI editorial hero com badge de delta e pedestal de objeto
# ---------------------------------------------------------------------------
def _delta_pill(x: float, y_top: float, text_str: str, ground: dict[str, str],
                max_w: float, *, size: float = 20.0) -> tuple[str, float]:
    """Desenha badge pill para stat.delta com contraste garantido."""
    label = text_str.upper()
    f_sz, f_lines = p.fit_text(
        label, max_w - 40.0, size * 1.5,
        family="mono", max_size=size, min_size=14.0,
        line_height=1.1, max_lines=1, letter_spacing_em=0.12,
    )
    disp = f_lines[0] if f_lines else label
    pill_w = min(max_w, measure_text(disp, f_sz, "mono", 0.12) + 42.0)
    pill_h = f_sz * 2.1
    svg = (
        p.rect(x, y_top, pill_w, pill_h, fill=ground["panel"],
               radius=pill_h / 2, stroke=ground["accent"], stroke_width=2.0)
        + p.text(x + pill_w / 2, y_top + pill_h / 2 + f_sz * 0.34, disp,
                 size=f_sz, family="mono", fill=ground["accent"],
                 weight="500", anchor="middle", spacing_em=0.12)
    )
    return svg, y_top + pill_h


def _layout_big_stat(plan: dict, t: dict[str, str], g: Grid,
                     ground: dict[str, str], index: int, total: int) -> str:
    stat = plan.get("stat", {"value": "—", "label": ""})
    objects = plan.get("objects", [])
    headline = (plan.get("headline") or "").strip()
    delta = (stat.get("delta") or "").strip()
    parts: list[str] = []

    if g.fmt == "16:9":
        main_w = g.content_w * (0.64 if objects else 0.90)
        cursor_y = g.content_top + 48.0
        parts.append(p.line(g.margin_x, cursor_y, g.margin_x + 96.0, cursor_y,
                            stroke=ground["accent"], width=3.0))
        cursor_y += 22.0
        if headline:
            h_sz, h_lines = p.fit_text(
                headline, main_w, 96.0,
                family="mono", max_size=22.0, min_size=15.0,
                line_height=1.24, max_lines=2, letter_spacing_em=0.12,
            )
            h_svg, cursor_y = _draw_wrapped_lines(
                g.margin_x, cursor_y, h_lines,
                size=h_sz, line_height=1.24, family="mono",
                fill=ground["ink_soft"], weight="500", spacing_em=0.12,
            )
            parts.append(h_svg)
            cursor_y += 24.0
        v_sz, v_lines = p.fit_text(
            stat["value"], main_w, 300.0,
            family="serif", max_size=280.0, min_size=90.0,
            line_height=0.90, max_lines=1, letter_spacing_em=-0.035,
        )
        v_svg, v_bot = _draw_wrapped_lines(
            g.margin_x, cursor_y, v_lines,
            size=v_sz, line_height=0.90, family="serif",
            fill=ground["accent"], weight="600", spacing_em=-0.035,
        )
        parts.append(p.group(v_svg, data_id="stat"))
        cursor_y = v_bot + 26.0
        if delta:
            d_svg, cursor_y = _delta_pill(g.margin_x, cursor_y, delta, ground, main_w, size=19.0)
            parts.append(d_svg)
            cursor_y += 24.0
        if stat.get("label"):
            l_sz, l_lines = p.fit_text(
                stat["label"], main_w * 0.92, max(60.0, g.content_bottom - cursor_y - 12.0),
                family="serif", max_size=38.0, min_size=22.0,
                line_height=1.30, max_lines=3,
            )
            l_svg, _ = _draw_wrapped_lines(
                g.margin_x, cursor_y, l_lines,
                size=l_sz, line_height=1.30, family="serif",
                fill=ground["ink"], weight="400",
            )
            parts.append(l_svg)
        if objects:
            stage_w = g.content_w * 0.28
            stage_h = min(g.content_h - 90.0, stage_w * 1.15)
            stage_x = g.width - g.margin_x - stage_w
            stage_y = g.content_top + (g.content_h - stage_h) / 2
            parts.append(_render_object_stage(
                objects, t, _object_panel_surface(ground),
                stage_x, stage_y, stage_w, stage_h,
                fill=ground["panel"], border=ground["border"],
                radius=26.0, single_scale=0.68, show_outer_ring=True,
            ))

    elif g.fmt == "9:16":
        cursor_y = g.content_top + 46.0
        parts.append(p.line(g.margin_x, cursor_y, g.margin_x + 96.0, cursor_y,
                            stroke=ground["accent"], width=3.0))
        cursor_y += 24.0
        if headline:
            h_sz, h_lines = p.fit_text(
                headline.upper(), g.content_w, 100.0,
                family="mono", max_size=24.0, min_size=19.0,
                line_height=1.28, max_lines=3, letter_spacing_em=0.10,
            )
            h_svg, cursor_y = _draw_wrapped_lines(
                g.margin_x, cursor_y, h_lines,
                size=h_sz, line_height=1.28, family="mono",
                fill=ground["ink_soft"], weight="500", spacing_em=0.10,
            )
            parts.append(h_svg)
            cursor_y += 34.0
        v_sz, v_lines = p.fit_text(
            stat["value"], g.content_w, 300.0,
            family="serif", max_size=250.0, min_size=88.0,
            line_height=0.92, max_lines=1, letter_spacing_em=-0.035,
        )
        v_svg, v_bot = _draw_wrapped_lines(
            g.margin_x, cursor_y, v_lines,
            size=v_sz, line_height=0.92, family="serif",
            fill=ground["accent"], weight="600", spacing_em=-0.035,
        )
        parts.append(p.group(v_svg, data_id="stat"))
        cursor_y = v_bot + 32.0
        if delta:
            d_svg, cursor_y = _delta_pill(g.margin_x, cursor_y, delta, ground, g.content_w, size=22.0)
            parts.append(d_svg)
            cursor_y += 28.0
        if stat.get("label"):
            l_sz, l_lines = p.fit_text(
                stat["label"], g.content_w, 190.0,
                family="serif", max_size=42.0, min_size=26.0,
                line_height=1.30, max_lines=4,
            )
            l_svg, cursor_y = _draw_wrapped_lines(
                g.margin_x, cursor_y, l_lines,
                size=l_sz, line_height=1.30, family="serif",
                fill=ground["ink"], weight="400",
            )
            parts.append(l_svg)
            cursor_y += 38.0
        if objects:
            stage_h = min(440.0, max(250.0, g.content_bottom - cursor_y - 16.0))
            stage_y = g.content_bottom - stage_h - 10.0
            parts.append(_render_object_stage(
                objects, t, _object_panel_surface(ground),
                g.margin_x, stage_y, g.content_w, stage_h,
                fill=ground["panel"], border=ground["border"],
                radius=26.0, single_scale=0.68, multi_cols=min(4, len(objects)),
                show_outer_ring=True,
            ))

    else:  # 1:1
        cursor_y = g.content_top + 28.0
        parts.append(p.line(g.margin_x, cursor_y, g.margin_x + 88.0, cursor_y,
                            stroke=ground["accent"], width=3.0))
        cursor_y += 20.0
        if headline:
            h_sz, h_lines = p.fit_text(
                headline.upper(), g.content_w, 72.0,
                family="mono", max_size=19.0, min_size=14.0,
                line_height=1.22, max_lines=2, letter_spacing_em=0.10,
            )
            h_svg, cursor_y = _draw_wrapped_lines(
                g.margin_x, cursor_y, h_lines,
                size=h_sz, line_height=1.22, family="mono",
                fill=ground["ink_soft"], weight="500", spacing_em=0.10,
            )
            parts.append(h_svg)
            cursor_y += 20.0
        v_sz, v_lines = p.fit_text(
            stat["value"], g.content_w, 240.0,
            family="serif", max_size=220.0, min_size=80.0,
            line_height=0.90, max_lines=1, letter_spacing_em=-0.035,
        )
        v_svg, v_bot = _draw_wrapped_lines(
            g.margin_x, cursor_y, v_lines,
            size=v_sz, line_height=0.90, family="serif",
            fill=ground["accent"], weight="600", spacing_em=-0.035,
        )
        parts.append(p.group(v_svg, data_id="stat"))
        lower_y = max(v_bot + 26.0, g.content_top + g.content_h * 0.56)
        lower_h = max(170.0, g.content_bottom - lower_y - 10.0)
        left_w = g.content_w * (0.60 if objects else 0.96)
        ly = lower_y
        if delta:
            d_svg, ly = _delta_pill(g.margin_x, ly, delta, ground, left_w, size=18.0)
            parts.append(d_svg)
            ly += 18.0
        if stat.get("label"):
            l_sz, l_lines = p.fit_text(
                stat["label"], left_w, max(60.0, g.content_bottom - ly - 8.0),
                family="serif", max_size=34.0, min_size=22.0,
                line_height=1.28, max_lines=3,
            )
            l_svg, _ = _draw_wrapped_lines(
                g.margin_x, ly, l_lines,
                size=l_sz, line_height=1.28, family="serif",
                fill=ground["ink"], weight="400",
            )
            parts.append(l_svg)
        if objects:
            box_w = g.content_w * 0.34
            box_x = g.width - g.margin_x - box_w
            parts.append(_render_object_stage(
                objects, t, _object_panel_surface(ground),
                box_x, lower_y, box_w, lower_h,
                fill=ground["panel"], border=ground["border"],
                radius=24.0, single_scale=0.68, show_outer_ring=True,
            ))

    return "".join(parts)


# ---------------------------------------------------------------------------
# SUMMARY — Indice editorial estruturado (suporta 1..8 blocos + objetos)
# ---------------------------------------------------------------------------
def _layout_summary(plan: dict, t: dict[str, str], g: Grid,
                    ground: dict[str, str], index: int, total: int) -> str:
    blocks = plan.get("blocks", [])
    objects = plan.get("objects", [])
    t_name = plan.get("theme") or theme_name_from_tokens(t)
    head_max_h = 132.0 if g.fmt != "9:16" else 172.0
    head_max_sz = 72.0 if g.fmt == "16:9" else (64.0 if g.fmt == "9:16" else 56.0)

    parts: list[str] = []
    obj_reserve = 0.0
    if objects and g.fmt != "9:16" and len(blocks) > 4:
        obj_svg, obj_w = _layout_scene_objects_strip(objects, t, ground, g, right_align=True)
        parts.append(obj_svg)
        obj_reserve = obj_w + 24.0

    head_svg, head_bot = _section_headline(
        g, ground, plan.get("headline", ""),
        max_size=head_max_sz, max_height=head_max_h, max_lines=2,
        max_width=g.content_w - obj_reserve,
    )
    parts.insert(0, head_svg)
    if not blocks:
        if objects:
            parts.append(_render_object_stage(
                objects, t, _object_panel_surface(ground),
                g.margin_x, head_bot + 40.0, g.content_w, 280.0,
                fill=ground["panel"], border=ground["border"],
            ))
        return "".join(parts)

    top = head_bot + 36.0
    bottom_limit = g.content_bottom
    count = len(blocks)
    meta_min = 19.0 if g.fmt == "9:16" else 13.0
    meta_max = 22.0 if g.fmt == "9:16" else 18.0

    use_right_stage = (g.fmt == "16:9" and count <= 4 and bool(objects))
    if g.fmt == "9:16" and objects:
        obj_bar_h = 84.0
        bottom_limit = g.content_bottom - obj_bar_h - 18.0
        obj_svg, _ = _layout_scene_objects_strip(
            objects, t, ground, g, right_align=False,
            y_center=g.content_bottom - obj_bar_h / 2, badge_side=64.0,
        )
        parts.append(obj_svg)
    elif g.fmt == "1:1" and objects and count <= 4:
        obj_bar_h = 80.0
        bottom_limit = g.content_bottom - obj_bar_h - 16.0
        obj_svg, _ = _layout_scene_objects_strip(
            objects, t, ground, g, right_align=False,
            y_center=g.content_bottom - obj_bar_h / 2, badge_side=60.0,
        )
        parts.append(obj_svg)

    avail_h = bottom_limit - top
    list_w = g.content_w * 0.68 if use_right_stage else g.content_w

    if use_right_stage:
        stage_x = g.margin_x + list_w + g.content_w * 0.04
        stage_w = g.content_w * 0.28
        stage_h = min(avail_h, stage_w * 1.15)
        stage_y = top + (avail_h - stage_h) / 2
        parts.append(_render_object_stage(
            objects, t, _object_panel_surface(ground),
            stage_x, stage_y, stage_w, stage_h,
            fill=ground["panel"], border=ground["border"],
            radius=24.0, single_scale=0.66, show_outer_ring=True,
        ))

    def _row(block: dict, i: int, x: float, y: float, w: float, h: float) -> str:
        idx_str = (block.get("index") or f"{i + 1:02d}").upper()
        badge_w = 54.0 if h >= 92.0 else 44.0
        badge_h = 40.0 if h >= 92.0 else 34.0
        r_parts = [
            p.line(x, y, x + w, y, stroke=ground["rule"], width=1.4),
            p.rect(x, y + (h - badge_h) / 2, badge_w, badge_h,
                   fill=ground["badge_bg"], radius=8.0),
            p.text(x + badge_w / 2, y + h / 2 + 6.5, idx_str,
                   size=18.0 if g.fmt != "9:16" else 19.0, family="mono",
                   fill=ground["badge_fg"], weight="500", anchor="middle", spacing_em=0.06),
        ]
        has_obj = bool(block.get("object"))
        obj_area = min(h * 0.64, 62.0) if has_obj else 0.0
        if has_obj:
            r_parts.append(render_object(
                block["object"], t,
                x + w - obj_area / 2 - 4.0, y + h / 2,
                obj_area * 0.88, surface=ground,
            ))
        tx = x + badge_w + 22.0
        tw = w - badge_w - 28.0 - (obj_area + 16.0 if has_obj else 0.0)
        meta = (block.get("meta") or "").strip()
        if meta:
            t_sz, t_lines = p.fit_text(
                block.get("title", ""), tw, h * 0.52,
                family="serif", max_size=min(38.0, h * 0.34), min_size=19.0,
                line_height=1.08, max_lines=2, letter_spacing_em=-0.015,
            )
            m_sz, m_lines = p.fit_text(
                meta.upper(), tw, h * 0.34,
                family="mono", max_size=meta_max, min_size=meta_min,
                line_height=1.18, max_lines=1, letter_spacing_em=0.09,
            )
            total_th = len(t_lines) * t_sz * 1.08 + 6.0 + len(m_lines) * m_sz * 1.18
            start_y = y + (h - total_th) / 2
            t_svg, t_bot = _draw_wrapped_lines(
                tx, start_y, t_lines,
                size=t_sz, line_height=1.08, family="serif",
                fill=ground["ink"], weight="500", spacing_em=-0.015,
            )
            m_svg, _ = _draw_wrapped_lines(
                tx, t_bot + 6.0, m_lines,
                size=m_sz, line_height=1.18, family="mono",
                fill=ground["ink_soft"], weight="500", spacing_em=0.09,
            )
            r_parts.extend([t_svg, m_svg])
        else:
            t_sz, t_lines = p.fit_text(
                block.get("title", ""), tw, h * 0.72,
                family="serif", max_size=min(40.0, h * 0.36), min_size=20.0,
                line_height=1.08, max_lines=2, letter_spacing_em=-0.015,
            )
            total_th = len(t_lines) * t_sz * 1.08
            t_svg, _ = _draw_wrapped_lines(
                tx, y + (h - total_th) / 2, t_lines,
                size=t_sz, line_height=1.08, family="serif",
                fill=ground["ink"], weight="500", spacing_em=-0.015,
            )
            r_parts.append(t_svg)
        return p.group("".join(r_parts), id=block["id"], data_id=block["id"])

    if g.fmt != "9:16" and count > 4:
        cols = 2
        rows = (count + 1) // 2
        gap_x = 34.0
        col_w = (list_w - gap_x) / 2
        row_h = avail_h / rows
        for i, blk in enumerate(blocks):
            r, c = divmod(i, cols)
            parts.append(_row(blk, i, g.margin_x + c * (col_w + gap_x),
                              top + r * row_h, col_w, row_h))
        for c in range(cols):
            cx = g.margin_x + c * (col_w + gap_x)
            parts.append(p.line(cx, bottom_limit, cx + col_w, bottom_limit,
                                stroke=ground["rule"], width=1.4))
    else:
        row_h = avail_h / count
        for i, blk in enumerate(blocks):
            parts.append(_row(blk, i, g.margin_x, top + i * row_h, list_w, row_h))
        parts.append(p.line(g.margin_x, bottom_limit, g.margin_x + list_w, bottom_limit,
                            stroke=ground["rule"], width=1.4))

    return "".join(parts)


LAYOUTS = {
    "title": _layout_title,
    "cards_row": _layout_cards,
    "big_stat": _layout_big_stat,
    "process": _layout_process,
    "quote": _layout_quote,
    "summary": _layout_summary,
    "comparison": _layout_comparison,
}


def render_layout(plan: dict, t: dict[str, str], index: int, total: int) -> str:
    """Desenha o layout solicitado. Falha fechado para layout desconhecido (DEFECT-CORE-013)."""
    layout_name = plan["layout"]
    renderer = LAYOUTS.get(layout_name)
    if renderer is None:
        raise ValueError(f"layout desconhecido: {layout_name!r}")
    width, height = plan["width"], plan["height"]
    g = _grid(width, height, plan.get("format"))
    ground = layout_ground(plan, t)
    body = renderer(plan, t, g, ground, index, total)
    label = plan.get("footer", "") or layout_name.replace("_", " ")
    return _frame(g, ground, index, total, label, layout=layout_name) + body
