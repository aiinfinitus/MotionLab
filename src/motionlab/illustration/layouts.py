"""Layouts de cena: receitas que compoem o plano em SVG.

Um layout = uma receita visual (title, cards_row, big_stat, process, quote,
summary, comparison). Todos consomem apenas tokens do tema, entao um novo
tema reestiliza o app inteiro sem tocar aqui.
"""

from __future__ import annotations

from . import primitives as p
from .objects import render_object


def _frame(t: dict[str, str], width: int, height: int, index: int,
           total: int, label: str) -> str:
    """Barra superior e inferior no estilo editorial."""
    margin = width * 0.05
    bar = height * 0.075
    parts = [
        p.text(margin, bar * 0.62, label.upper(), size=bar * 0.34,
               family="mono", fill=t["ink"], weight="500", spacing=2.4),
        p.text(width - margin, bar * 0.62, f"{index:02d} / {total:02d}",
               size=bar * 0.34, family="mono", fill=t["ink"], weight="500",
               spacing=2.4, anchor="end"),
        p.line(margin, bar, width - margin, bar, stroke=t["rule"],
               width=max(2.0, height * 0.0025)),
        p.line(margin, height - bar, width - margin, height - bar,
               stroke=t["rule"], width=max(2.0, height * 0.0025)),
    ]
    return "".join(parts)


def _headline(t: dict[str, str], width: int, height: int, text: str,
              size_ratio: float = 0.052, color: str | None = None,
              max_chars: int | None = None) -> tuple[str, float]:
    """Titulo serifado com quebra de linha. Devolve (svg, altura usada)."""
    size = height * size_ratio
    if max_chars is None:
        max_chars = max(12, int(width / (size * 0.5)))
    lines = p.wrap(text, max_chars)
    parts = []
    for i, line in enumerate(lines[:3]):
        parts.append(p.text(width * 0.05, height * 0.20 + i * size * 1.12,
                            line, size=size, family="serif",
                            fill=color or t["ink"], weight="500"))
    return "".join(parts), size * 1.12 * len(lines[:3])


def _layout_title(plan: dict, t: dict[str, str], width: int, height: int,
                  index: int, total: int) -> str:
    headline = plan.get("headline", "")
    size = height * 0.078
    lines = p.wrap(headline, max(10, int(width / (size * 0.48))))
    parts = []
    y = height * 0.34
    for line in lines[:3]:
        parts.append(p.text(width * 0.08, y, line, size=size, family="serif",
                            fill=t["ink"], weight="500"))
        y += size * 1.1
    sub = plan.get("subhead", "")
    if sub:
        parts.append(p.text(width * 0.08, y + height * 0.03, sub[:140],
                            size=height * 0.028, family="mono",
                            fill=t["ink_soft"], spacing=2.0))
    parts.append(p.rect(width * 0.08, height * 0.28, width * 0.08,
                         height * 0.008, fill=t["accent"]))
    objects = plan.get("objects", [])
    if objects:
        parts.append(render_object(objects[0]["kind"], t, width * 0.78,
                                    height * 0.46, height * 0.22,
                                    data_id=objects[0]["id"]))
    return "".join(parts)


def _layout_cards(plan: dict, t: dict[str, str], width: int, height: int,
                  index: int, total: int) -> str:
    blocks = plan.get("blocks", [])
    if not blocks:
        return _layout_summary(plan, t, width, height, index, total)
    head, _ = _headline(t, width, height, plan.get("headline", ""), 0.048)
    parts = [head]

    portrait = height > width
    top = height * 0.40
    margin = width * 0.05
    gap = width * 0.018
    count = len(blocks)
    if portrait:
        card_h = (height * 0.88 - top - gap * (count - 1)) / count
        card_w = width - margin * 2
        for i, block in enumerate(blocks):
            y = top + i * (card_h + gap)
            parts.append(_card(t, block, margin, y, card_w, card_h, portrait=False))
    else:
        card_w = (width - margin * 2 - gap * (count - 1)) / count
        card_h = height * 0.44
        for i, block in enumerate(blocks):
            x = margin + i * (card_w + gap)
            parts.append(_card(t, block, x, top, card_w, card_h, portrait=True))
    return "".join(parts)


def _card(t: dict[str, str], block: dict, x: float, y: float, w: float,
          h: float, portrait: bool) -> str:
    surfaces = [t["surface"], t["accent"], t["bg_alt"], t["surface_2"]]
    surface = surfaces[int(block["id"][-1]) % len(surfaces)]
    fg = t["on_accent"] if surface == t["accent"] else t["on_surface"]
    parts = [p.rect(x, y, w, h, fill=surface, radius=min(w, h) * 0.04)]
    parts.append(p.text(x + w * 0.08, y + h * 0.16,
                        block.get("index", "") or "", size=h * 0.075,
                        family="mono", fill=t["accent"] if surface != t["accent"]
                        else t["surface"], weight="500", spacing=2.0))
    title_size = h * (0.12 if portrait else 0.16)
    lines = p.wrap(block.get("title", ""), max(8, int(w / (title_size * 0.52))))
    ty = y + h * (0.45 if portrait else 0.5)
    for line in lines[:3]:
        parts.append(p.text(x + w * 0.08, ty, line, size=title_size,
                            family="serif", fill=fg, weight="500"))
        ty += title_size * 1.12
    if block.get("meta"):
        parts.append(p.text(x + w * 0.08, y + h * 0.9, block["meta"][:60],
                            size=h * 0.065, family="mono", fill=fg,
                            spacing=1.8))
    if block.get("object"):
        parts.append(render_object(block["object"], t, x + w * 0.78,
                                    y + h * 0.78, min(w, h) * 0.22))
    return p.group("".join(parts), id=block["id"], data_id=block["id"])


def _layout_big_stat(plan: dict, t: dict[str, str], width: int, height: int,
                     index: int, total: int) -> str:
    stat = plan.get("stat", {"value": "—", "label": ""})
    parts = []
    value_size = height * 0.30
    parts.append(p.group(
        p.text(width * 0.08, height * 0.52, stat["value"],
               size=value_size, family="serif", fill=t["accent"], weight="600"),
        data_id="stat"))
    label_size = height * 0.038
    for i, line in enumerate(p.wrap(stat["label"], max(14, int(width / (label_size * 0.5))))[:3]):
        parts.append(p.text(width * 0.08, height * 0.62 + i * label_size * 1.25,
                            line, size=label_size, family="mono",
                            fill=t["ink_soft"], spacing=1.6))
    if plan.get("headline"):
        parts.append(p.text(width * 0.08, height * 0.24, plan["headline"][:90],
                            size=height * 0.042, family="serif", fill=t["ink"]))
    objects = plan.get("objects", [])
    if objects:
        parts.append(render_object(objects[0]["kind"], t, width * 0.76,
                                    height * 0.45, height * 0.2,
                                    data_id=objects[0]["id"]))
    return "".join(parts)


def _layout_process(plan: dict, t: dict[str, str], width: int, height: int,
                    index: int, total: int) -> str:
    steps = plan.get("steps", [])
    head, _ = _headline(t, width, height, plan.get("headline", ""), 0.044)
    parts = [head]
    top = height * 0.42
    margin = width * 0.05
    gap = width * 0.02
    count = max(1, len(steps))
    box_w = (width - margin * 2 - gap * (count - 1)) / count
    box_h = height * 0.34
    for i, step in enumerate(steps):
        x = margin + i * (box_w + gap)
        parts.append(p.circle(x + box_w / 2, top - height * 0.03,
                              box_w * 0.11, fill=t["accent"]))
        parts.append(p.text(x + box_w / 2, top - height * 0.03 + box_w * 0.045,
                            str(i + 1), size=box_w * 0.13, family="mono",
                            fill=t["on_accent"], weight="600", anchor="middle"))
        parts.append(p.rect(x, top, box_w, box_h, fill=t["bg_alt"],
                            radius=box_w * 0.05))
        size = box_h * 0.15
        for j, line in enumerate(p.wrap(step.get("title", ""),
                                        max(8, int(box_w / (size * 0.52))))[:3]):
            parts.append(p.text(x + box_w * 0.08, top + box_h * 0.35 + j * size * 1.2,
                                line, size=size, family="serif", fill=t["ink"]))
        if i < count - 1:
            parts.append(p.line(x + box_w + gap * 0.2, top + box_h / 2,
                                x + box_w + gap * 0.8, top + box_h / 2,
                                stroke=t["accent"], width=3))
    return "".join(parts)


def _layout_quote(plan: dict, t: dict[str, str], width: int, height: int,
                  index: int, total: int) -> str:
    text = plan.get("headline", "")
    parts = [p.text(width * 0.08, height * 0.30, "“", size=height * 0.26,
                    family="serif", fill=t["accent"], weight="600")]
    size = height * 0.052
    for i, line in enumerate(p.wrap(text, max(12, int(width * 0.7 / (size * 0.5))))[:5]):
        parts.append(p.text(width * 0.12, height * 0.42 + i * size * 1.25, line,
                            size=size, family="serif", fill=t["ink"],
                            weight="500"))
    if plan.get("subhead"):
        parts.append(p.text(width * 0.12, height * 0.82, plan["subhead"][:140],
                            size=height * 0.026, family="mono",
                            fill=t["ink_soft"], spacing=2.0))
    return "".join(parts)


def _layout_summary(plan: dict, t: dict[str, str], width: int, height: int,
                    index: int, total: int) -> str:
    blocks = plan.get("blocks", [])
    head, _ = _headline(t, width, height, plan.get("headline", ""), 0.048)
    parts = [head]
    top = height * 0.42
    row_h = min(height * 0.11, (height * 0.86 - top) / max(1, len(blocks)))
    for i, block in enumerate(blocks[:5]):
        y = top + i * row_h
        parts.append(p.rect(width * 0.05, y, width * 0.016, row_h * 0.62,
                            fill=t["accent"]))
        parts.append(p.text(width * 0.09, y + row_h * 0.32, block.get("title", ""),
                            size=row_h * 0.32, family="serif", fill=t["ink"]))
        if block.get("meta"):
            parts.append(p.text(width * 0.09, y + row_h * 0.56, block["meta"],
                                size=row_h * 0.18, family="mono",
                                fill=t["ink_soft"], spacing=1.6))
    return "".join(parts)


def _layout_comparison(plan: dict, t: dict[str, str], width: int, height: int,
                       index: int, total: int) -> str:
    blocks = plan.get("blocks", [])
    head, _ = _headline(t, width, height, plan.get("headline", ""), 0.046)
    parts = [head]
    margin = width * 0.05
    top = height * 0.40
    gap = width * 0.02
    panel_h = height * 0.42
    left_w = (width - margin * 2 - gap) / 2
    surfaces = [t["surface"], t["accent"]]
    for i in range(2):
        x = margin + i * (left_w + gap)
        surface = surfaces[i]
        fg = t["on_accent"] if surface == t["accent"] else t["on_surface"]
        parts.append(p.rect(x, top, left_w, panel_h, fill=surface,
                            radius=left_w * 0.03))
        block = blocks[i] if i < len(blocks) else {"title": "", "meta": ""}
        size = panel_h * 0.14
        for j, line in enumerate(p.wrap(block.get("title", ""),
                                        max(8, int(left_w / (size * 0.52))))[:3]):
            parts.append(p.text(x + left_w * 0.07, top + panel_h * 0.42 + j * size * 1.2,
                                line, size=size, family="serif", fill=fg))
        if block.get("meta"):
            parts.append(p.text(x + left_w * 0.07, top + panel_h * 0.82,
                                block["meta"][:60], size=panel_h * 0.08,
                                family="mono", fill=fg, spacing=1.8))
    objects = plan.get("objects", [])
    if objects:
        parts.append(render_object(objects[0]["kind"], t, width / 2,
                                    top + panel_h + height * 0.08, height * 0.11,
                                    data_id=objects[0]["id"]))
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
    width, height = plan["width"], plan["height"]
    renderer = LAYOUTS.get(plan["layout"])
    if renderer is None:
        renderer = _layout_summary
    body = renderer(plan, t, width, height, index, total)
    label = plan.get("footer", "") or plan["layout"].replace("_", " ")
    return _frame(t, width, height, index, total, label) + body
