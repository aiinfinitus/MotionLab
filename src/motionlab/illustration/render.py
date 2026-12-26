"""Renderizador de cenas.

`render_scene` devolve o SVG estatico de uma cena (frame base) com fontes OFL
embutidas e fundo orientado por contexto de superficie.
`render_html` embrulha o SVG em um HTML com preview sintetico dos quatro intents
(`reveal`, `emphasize`, `count`, `highlight`) — nunca substitui sincronia medida.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import primitives as p
from .fonts import embedded_font_face_css
from .layouts import layout_ground, render_layout
from .tokens import theme

_INTENT_KEYFRAMES: dict[str, tuple[str, str]] = {
    "reveal": (
        "from{{opacity:0;transform:translateY(18px)}}to{{opacity:1;transform:none}}",
        "0.55s ease-out",
    ),
    "emphasize": (
        "0%{{opacity:0;transform:scale(0.94)}}60%{{opacity:1;transform:scale(1.03)}}100%{{opacity:1;transform:scale(1)}}",
        "0.60s cubic-bezier(0.22,1,0.36,1)",
    ),
    "count": (
        "0%{{opacity:0;transform:translateY(14px) scale(0.92)}}70%{{opacity:1;transform:translateY(-2px) scale(1.02)}}100%{{opacity:1;transform:none}}",
        "0.65s cubic-bezier(0.16,1,0.3,1)",
    ),
    "highlight": (
        "0%{{opacity:0;transform:translateX(-12px)}}55%{{opacity:1;transform:translateX(2px)}}100%{{opacity:1;transform:none}}",
        "0.50s ease-out",
    ),
}


def render_scene(plan: dict, index: int = 1, total: int = 1) -> str:
    """SVG completo (frame base) de uma cena."""
    tokens = theme(plan["theme"])
    p.set_theme(tokens)
    ground = layout_ground(plan, tokens)
    width, height = plan["width"], plan["height"]
    body = render_layout(plan, tokens, index, total)
    return p.svg_open(width, height, ground["bg"]) + body + "</svg>"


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
    """HTML de preview: fundo + fontes OFL inline + SVG + intents CSS diferenciados."""
    tokens = theme(plan["theme"])
    ground = layout_ground(plan, tokens)
    events = _events(plan)
    kf_parts: list[str] = []
    anim_specs: list[str] = []
    for i, ev in enumerate(events):
        intent = ev["intent"] if ev["intent"] in _INTENT_KEYFRAMES else "reveal"
        body_tpl, timing = _INTENT_KEYFRAMES[intent]
        kf_parts.append(f"@keyframes rev{i}{{{body_tpl.format()}}}")
        anim_specs.append(timing)
    events_json = json.dumps(events, ensure_ascii=False)
    anim_specs_json = json.dumps(anim_specs, ensure_ascii=False)
    font_css = embedded_font_face_css()
    html = """<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8">
<title>{title}</title>
<style>
  {font_css}
  html,body{{margin:0;height:100%;background:{bg};}}
  .stage{{display:grid;place-items:center;min-height:100vh;}}
  svg{{width:min(96vw,{width}px);height:auto;box-shadow:0 24px 60px rgba(0,0,0,.25);}}
  g[data-id]{{transform-box:fill-box;transform-origin:center;}}
  {keyframes}
</style></head>
<body><div class="stage">{svg}</div>
<script>
  const svg = document.querySelector('svg');
  const events = {events};
  const animSpecs = {anim_specs};
  events.forEach((ev, i) => {{
    const el = svg.querySelector(ev.selector);
    if (!el) return;
    el.style.opacity = '0';
    el.style.animation = `rev${{i}} ${{animSpecs[i]}} ${{ev.at_ms / 1000}}s forwards`;
  }});
</script></body></html>
""".format(title=plan["scene_id"], font_css=font_css, bg=ground["bg"],
           width=plan["width"], keyframes="".join(kf_parts),
           events=events_json, anim_specs=anim_specs_json, svg=svg)
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return out
