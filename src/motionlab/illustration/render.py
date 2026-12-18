"""Renderizador de cenas.

`render_scene` devolve o SVG estatico de uma cena (frame base).
`render_html` embrulha o SVG em um HTML com animacoes simples de preview —
o suficiente para revisao visual no navegador antes do pipeline de frames.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import primitives as p
from .layouts import render_layout
from .tokens import theme


def render_scene(plan: dict, index: int = 1, total: int = 1) -> str:
    """SVG completo (frame base) de uma cena."""
    tokens = theme(plan["theme"])
    p.set_theme(tokens)
    width, height = plan["width"], plan["height"]
    body = render_layout(plan, tokens, index, total)
    return p.svg_open(width, height, tokens["bg"]) + body + "</svg>"


def _events(plan: dict) -> list[dict]:
    events = []
    for reveal in plan.get("reveals", []):
        events.append({
            "selector": '[data-id="%s"]' % reveal["target"],
            "at_ms": int(reveal.get("at_ms", 0)),
            "intent": reveal.get("intent", "reveal"),
        })
    return events


def render_html(plan: dict, svg: str, path: str | Path,
                index: int = 1, total: int = 1) -> Path:
    """HTML de preview: fundo + SVG + reveal por CSS (usa os reveals do plano)."""
    tokens = theme(plan["theme"])
    events = _events(plan)
    keyframes = "".join(
        "@keyframes rev%d{from{opacity:0;transform:translateY(18px)}"
        "to{opacity:1;transform:none}}" % i
        for i in range(len(events))
    )
    events_json = json.dumps(events, ensure_ascii=False)
    html = """<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8">
<title>{title}</title>
<style>
  html,body{{margin:0;height:100%;background:{bg};}}
  .stage{{display:grid;place-items:center;min-height:100vh;}}
  svg{{width:min(96vw,{width}px);height:auto;box-shadow:0 24px 60px rgba(0,0,0,.25);}}
  {keyframes}
</style></head>
<body><div class="stage">{svg}</div>
<script>
  const svg = document.querySelector('svg');
  const events = {events};
  document.querySelectorAll('g[data-id]').forEach(el => {{ el.style.opacity = '0'; }});
  events.forEach((ev, i) => {{
    const el = svg.querySelector(ev.selector);
    if (!el) return;
    el.style.animation = `rev${{i}} 0.55s ease-out ${{ev.at_ms / 1000}}s forwards`;
  }});
</script></body></html>
""".format(title=plan["scene_id"], bg=tokens["bg"], width=plan["width"],
           keyframes=keyframes, events=events_json, svg=svg)
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return out
