"""Compilador determinístico: ASMStoryboardPlan v1 → contratos do engine.

Para cada cena do plano emite:

  - SceneSpec v1 (dict)        — layouts slot-driven do engine
  - NarrationScript (dict)     — {language, segments:[{id,text}]}
  - NarrationSyncPlan v1|None  — bindings beat → ações de efeito

Regras de propriedade (§34): o compilador decide IDs concretos, layout,
efeitos, durações e ordenação. Nenhuma chamada de LLM aqui. Mesma
entrada → mesma saída canônica (byte-equivalente via stable_json).
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

from . import vocabulary as V
from .errors import PlannerError
from .validate import validate_plan

CANVAS = {"width": 1920, "height": 1080}
FPS = 30

# Paletas dos temas registrados (themes/*.json no engine — SceneSpec
# exige cores literais #hex; nomes de token não passam no schema).
_THEME_PALETTE = {
    "educational_cartoon_white": {
        "background": "#FFFFFF", "surface": "#F2F2F2", "ink": "#111111",
        "accent1": "#FF6B35", "accent2": "#2D9CDB", "muted": "#666666"},
    "professional_light": {
        "background": "#FAFBFC", "surface": "#FFFFFF", "ink": "#1F2937",
        "accent1": "#2563EB", "accent2": "#0E7490", "muted": "#5B6B7E"},
    "dark_tech": {
        "background": "#0B1220", "surface": "#131C2E", "ink": "#E8F0F2",
        "accent1": "#22D3EE", "accent2": "#818CF8", "muted": "#8EA3B8"},
}

# Pads padrão de narração (consistentes com o fluxo 9C2 validado).
LEAD_IN_MS = 300
TAIL_HOLD_MS = 400

# Mapa intenção semântica → (efeito primário, efeito de filhos
# expandidos). O engine exige (target, effect) ÚNICO por plano
# (boundKeys plan-wide, src/sync/compiler.ts); por isso cada intent
# usa um PAR distinto — "mesmo elemento, intents distintos" produz
# pares disjuntos. "reveal"/"highlight" diferem: reveal entra de
# baixo (fade_up + filhos fade_in), highlight aparece flat
# (fade_in + filhos reveal-wipe). emphasize = pop (scale_in).
_INTENT_EFFECT = {
    "reveal":    ("fade_up", "fade_in"),
    "highlight": ("fade_in", "reveal"),
    "emphasize": ("scale_in", "scale_in"),
    "draw":      ("draw", "fade_up"),
    "count":     ("count_up", "fade_in"),
}

_NUM_RE = re.compile(r"-?\d+(?:[.,]\d+)?")


@dataclass
class CompiledScene:
    scene_id: str
    title: str
    visual_type: str
    purpose: str
    scene_spec: dict
    narration: dict            # {scene_id, language, segments:[{id,text}]}
    sync_plan: dict | None     # None quando nenhum beat tem targets
    spec_sha256: str = ""
    sync_sha256: str = ""


# ── elementos ──────────────────────────────────────────────────

def _card(el_id: str, text: str, pal: dict) -> list[dict]:
    """Card: rounded_rect + label interno (a regra de inlining do flow
    slot coloca o texto DENTRO do shape quando ele vem em seguida)."""
    return [
        {"id": el_id, "type": "shape", "shape": "rounded_rect",
         "fill": pal["surface"], "stroke": pal["ink"], "stroke_width": 4},
        {"id": f"{el_id}__t", "type": "text", "role": "label",
         "content": text, "align": "center"},
    ]


def _icon_el(el_id: str, icon: str, pal: dict) -> tuple[dict, dict]:
    el = {"id": el_id, "type": "icon", "asset_id": f"ic-{el_id}",
          "color": pal["accent2"]}
    asset = {"asset_id": f"ic-{el_id}", "type": "builtin_icon",
             "ref": icon, "mime": "image/svg+xml"}
    return el, asset


def _stat_el(el_id: str, text: str) -> dict:
    return {"id": el_id, "type": "text", "role": "number",
            "content": text, "align": "center"}


def _label_el(el_id: str, text: str) -> dict:
    return {"id": el_id, "type": "text", "role": "label",
            "content": text, "align": "center"}


def _title_el(el_id: str, text: str) -> dict:
    return {"id": el_id, "type": "text", "role": "title",
            "content": text, "align": "center"}


def _conn(el_id: str, fr: str, to: str, *, marker="arrow",
          kind="straight") -> dict:
    return {"id": el_id, "type": "connector",
            "from": {"element": fr, "anchor": "auto"},
            "to": {"element": to, "anchor": "auto"},
            "kind": kind, "marker": marker, "stroke_width": 3}


class _SceneBuilder:
    """Acumula elementos/assets/slots de uma cena compilada."""

    def __init__(self, plan_scene: dict, scene_id: str, pal: dict):
        self.scene = plan_scene
        self.scene_id = scene_id
        self.pal = pal
        self.elements: list[dict] = []
        self.assets: list[dict] = []
        self.slots: dict[str, list[str]] = {}
        # id do plano → ids concretos gerados (para expansão de targets)
        self.emitted: dict[str, list[str]] = {}
        # spec-id gatilho → connector ids (draw bound à revelação)
        self.conn_trigger: dict[str, str] = {}
        self._drawn: set[str] = set()

    def add(self, slot: str, *els: dict):
        for el in els:
            self.elements.append(el)
            self.slots.setdefault(slot, []).append(el["id"])

    def register(self, plan_id: str, spec_ids: list[str]):
        self.emitted[plan_id] = spec_ids

    def unit(self, slot: str, el: dict):
        """Unidade visual para slots em STACK (three_column/split/
        comparison/title visual/diagram): icon + label agrupados em
        `group` quando o elemento traz âncora visual; senão apenas o
        label.

        NUNCA emite card nestes slots: texto só é inlined dentro de
        container nos FLOW_SLOTS do engine (steps/events) — um shape
        aqui renderizaria uma caixa gigante vazia com o label solto
        abaixo (problema observado no baseline 10A).
        """
        text = (el.get("text") or "").strip()
        icon = el.get("icon")
        if not icon:
            self.label(slot, el)
            return
        if not text:
            self.icon(slot, el)
            return
        gid = el["id"]
        icon_el, asset = _icon_el(f"{gid}__i", icon, self.pal)
        text_el = _label_el(f"{gid}__t", text)
        grp = {"id": gid, "type": "group", "layout": "stack",
               "gap": 16,
               "children": [icon_el["id"], text_el["id"]]}
        self.elements.extend([grp, icon_el, text_el])
        self.assets.append(asset)
        self.slots.setdefault(slot, []).append(gid)
        # o ÍCONE é o alvo primário (draw/reveal/emphasize legais em
        # icon; group não aceita draw) e o label segue como filho
        self.register(gid, [icon_el["id"], text_el["id"]])

    def card(self, slot: str, el: dict):
        text = (el.get("text") or "").strip()
        ids = [el["id"], f"{el['id']}__t"]
        self.add(slot, *_card(el["id"], text, self.pal))
        self.register(el["id"], ids)

    def label(self, slot: str, el: dict, role="label"):
        node = {"id": el["id"], "type": "text", "role": role,
                "content": (el.get("text") or "").strip(),
                "align": "center"}
        self.add(slot, node)
        self.register(el["id"], [el["id"]])

    def icon(self, slot: str, el: dict):
        node, asset = _icon_el(el["id"], el.get("icon") or "info",
                               self.pal)
        self.add(slot, node)
        self.assets.append(asset)
        self.register(el["id"], [el["id"]])

    def connector(self, fr: str, to: str, kind="sequence") -> dict:
        # Ids derivados no sync plan ("sync__{beat}__{cid}__{n}") exigem
        # cid <= 45 chars ou o spec merged falha SCHEMA_INVALID — visto
        # na cena comparison do heart (cn-relaxamento-... = 47).
        # Forma curta preserva legibilidade; pares longos ganham sufixo
        # hash determinístico e truncam.
        raw = f"{fr}-{to}"
        cid = f"cn-{raw}" if len(raw) <= 40 else \
            f"cn-{raw[:34]}-{hashlib.sha1(raw.encode()).hexdigest()[:6]}"
        c = _conn(cid, fr, to,
                  marker="arrow" if kind in ("sequence", "cause")
                  else "none",
                  kind="elbow" if kind == "cause" else "straight")
        self.elements.append(c)
        # O conector "nasce" quando a extremidade nova aparece: fluxo
        # (sequence/cause) desenha na chegada ao destino; part_of desenha
        # quando o callout (origem) é revelado — linha trilha do rótulo
        # ao focal. Ação bound ao beat que revela o elemento-gatilho.
        trigger = to if kind in ("sequence", "cause") else fr
        self.conn_trigger[cid] = trigger
        return c


def _primary_id(emitted_ids: list[str]) -> str:
    return emitted_ids[0]


# ── builders por visual_type ───────────────────────────────────

def _build_title(b: _SceneBuilder):
    icons = [e for e in b.scene["visual_elements"]
             if e["kind"] == "icon_ref"]
    texts = [e for e in b.scene["visual_elements"]
             if e["kind"] != "icon_ref"]
    t = _title_el("t_title", b.scene["title"])
    if icons:
        b.add("title", t)
        if b.scene.get("subtitle"):
            b.add("title", _label_el("t_sub", b.scene["subtitle"]))
        b.register("__scene_title__", ["t_title"])
        for e in icons:
            b.icon("visual", e)
        for e in texts:
            b.unit("visual", e)
        b.layout_type = "title_visual"
    else:
        b.add("title", t)
        if b.scene.get("subtitle"):
            b.add("title", _label_el("t_sub", b.scene["subtitle"]))
        for e in texts:
            b.label("title", e)
        for e in icons:  # inalcançável — mantém determinismo defensivo
            b.icon("title", e)
        b.layout_type = "title_center"


def _scene_title(b: _SceneBuilder):
    """Título da cena em slot próprio — layouts que aceitam "title"
    opcional (process/timeline/diagram/three_column/split)."""
    if b.scene.get("title"):
        b.add("title", _title_el("t_title", b.scene["title"]))
        b.register("__scene_title__", ["t_title"])


def _build_three_column(b: _SceneBuilder):
    # slots left/center/right são STACK (sem inlining): cada elemento
    # vira uma unidade icon+label — nunca um card vazio com o label
    # solto abaixo (baseline 10A tinha 3 caixas gigantes vazias).
    _scene_title(b)
    for slot, el in zip(("left", "center", "right"),
                        b.scene["visual_elements"]):
        b.unit(slot, el)


def _build_process(b: _SceneBuilder):
    if b.scene.get("title"):
        b.add("title", _title_el("t_title", b.scene["title"]))
        b.register("__scene_title__", ["t_title"])
    els = b.scene["visual_elements"]
    for el in els:
        if el["kind"] == "icon_ref" or el.get("icon"):
            # âncora visual preservada: grupo icon+label (sem card/
            # badge — badge exige texto inlined, engine-owned)
            b.unit("steps", el)
        else:
            b.card("steps", el)
    rels = b.scene.get("relationships") or []
    emitted = set()
    for rel in rels:
        fr, to = rel["from"], rel["to"]
        if rel["kind"] in ("sequence", "cause") and \
                fr in b.emitted and to in b.emitted:
            c = b.connector(_primary_id(b.emitted[fr]),
                            _primary_id(b.emitted[to]), rel["kind"])
            b.slots.setdefault("steps", []).append(c["id"])
            emitted.add((fr, to))
    # cadeia default: sem relações explícitas, liga passos em ordem
    if not emitted:
        ids = [_primary_id(b.emitted[e["id"]]) for e in els]
        for fr, to in zip(ids, ids[1:]):
            c = b.connector(fr, to, "sequence")
            b.slots.setdefault("steps", []).append(c["id"])
            emitted.add((fr, to))
    b.rel_links = emitted


def _build_timeline(b: _SceneBuilder):
    if b.scene.get("title"):
        b.add("title", _title_el("t_title", b.scene["title"]))
        b.register("__scene_title__", ["t_title"])
    els = b.scene["visual_elements"]
    for el in els:
        b.unit("events", el)
    rels = b.scene.get("relationships") or []
    emitted = set()
    for rel in rels:
        fr, to = rel["from"], rel["to"]
        if rel["kind"] == "sequence" and \
                fr in b.emitted and to in b.emitted:
            c = b.connector(fr, to, "sequence")
            b.slots.setdefault("events", []).append(c["id"])
            emitted.add((fr, to))
    b.rel_links = emitted


def _build_comparison(b: _SceneBuilder):
    _scene_title(b)
    left, right = b.scene["visual_elements"]
    b.unit("left", left)
    b.unit("right", right)
    b.add("labels", _label_el("vs_lbl", "vs"))
    for rel in b.scene.get("relationships") or []:
        if rel["from"] == left["id"] and rel["to"] == right["id"]:
            c = b.connector(left["id"], right["id"], rel["kind"])
            b.slots.setdefault("labels", []).append(c["id"])


def _build_statistic(b: _SceneBuilder):
    for el in b.scene["visual_elements"]:
        if el["kind"] == "statistic":
            if el.get("icon"):
                # âncora visual decorativa acima do número
                node, asset = _icon_el(f"{el['id']}__i",
                                       el["icon"], b.pal)
                b.add("stat", node)
                b.assets.append(asset)
            b.add("stat", _stat_el(el["id"], (el["text"] or "").strip()))
            b.register(el["id"], [el["id"]])
        else:
            b.unit("label", el)
    if b.scene.get("subtitle"):
        b.add("label", _label_el("t_sub", b.scene["subtitle"]))


def _build_quote(b: _SceneBuilder):
    els = b.scene["visual_elements"]
    first = els[0]
    q = {"id": first["id"], "type": "text", "role": "quote",
         "content": (first.get("text") or "").strip(), "align": "center"}
    b.add("quote", q)
    b.register(first["id"], [first["id"]])
    attr = els[1:] if len(els) > 1 else []
    if b.scene.get("subtitle"):
        attr = [{"id": "t_sub", "kind": "label",
                 "text": b.scene["subtitle"]}] + attr
    for el in attr:
        b.label("attribution", el, role="caption")


def _build_split(b: _SceneBuilder, *, cause_effect: bool):
    _scene_title(b)
    els = b.scene["visual_elements"]
    if cause_effect:
        left_els, right_els = els[:-1], els[-1:]
    else:
        half = (len(els) + 1) // 2
        left_els, right_els = els[:half], els[half:]
    for el in left_els:
        b.unit("left", el)
    for el in right_els:
        b.unit("right", el)
    rels = b.scene.get("relationships") or []
    linked = False
    for rel in rels:
        fr, to = rel["from"], rel["to"]
        if fr in b.emitted and to in b.emitted:
            c = b.connector(_primary_id(b.emitted[fr]),
                            _primary_id(b.emitted[to]), rel["kind"])
            b.slots.setdefault("left", []).append(c["id"])
            linked = True
    if cause_effect and not linked and left_els and right_els:
        c = b.connector(_primary_id(b.emitted[left_els[-1]["id"]]),
                        _primary_id(b.emitted[right_els[0]["id"]]),
                        "cause")
        b.slots.setdefault("left", []).append(c["id"])


def _build_diagram(b: _SceneBuilder):
    _scene_title(b)
    els = b.scene["visual_elements"]
    focal = next(e for e in els if e["kind"] in ("concept", "icon_ref"))
    others = [e for e in els if e is not focal]
    # slot "main": o 1º item recebe o budget focal do engine. Focal com
    # icon entra DIRETO (não dentro de group stack — lá o ícone dividia
    # a célula 50/50 com o label e ficava minúsculo); seu texto vira
    # chip de callout na lane livre "below". Sem icon, mantém unit
    # (o linter cobre diagram sem âncora — VISUAL_NO_FOCAL_ELEMENT).
    if focal.get("icon"):
        b.icon("main", focal)
        cap_text = (focal.get("text") or "").strip()
        if cap_text:
            cap = {"id": f"{focal['id']}__cap", "text": cap_text}
            b.label("main", cap)
            b.register(focal["id"], [focal["id"], cap["id"]])
    else:
        b.unit("main", focal)
    for el in others:
        b.unit("main", el)
    for rel in b.scene.get("relationships") or []:
        fr, to = rel["from"], rel["to"]
        if fr in b.emitted and to in b.emitted:
            c = b.connector(_primary_id(b.emitted[fr]),
                            _primary_id(b.emitted[to]), rel["kind"])
            b.slots.setdefault("main", []).append(c["id"])
    # callouts sem relação explícita apontam para o focal (determinístico)
    if not b.scene.get("relationships"):
        for el in others:
            if el["kind"] == "callout":
                c = b.connector(el["id"],
                                _primary_id(b.emitted[focal["id"]]),
                                "part_of")
                b.slots.setdefault("main", []).append(c["id"])


_BUILDERS = {
    "title": _build_title,
    "key_points": _build_three_column,
    "summary": _build_three_column,
    "process": _build_process,
    "timeline": _build_timeline,
    "comparison": _build_comparison,
    "statistic": _build_statistic,
    "quote": _build_quote,
    "split": lambda b: _build_split(b, cause_effect=False),
    "cause_effect": lambda b: _build_split(b, cause_effect=True),
    "diagram": _build_diagram,
}

_LAYOUT_OF = {
    "title": None,  # definido dinamicamente (title_center|title_visual)
    "key_points": "three_column",
    "summary": "three_column",
    "process": "process",
    "timeline": "timeline",
    "comparison": "comparison",
    "statistic": "statistic",
    "quote": "quote",
    "split": "split",
    "cause_effect": "split",
    "diagram": "diagram",
}


# ── sync plan ──────────────────────────────────────────────────

def _actions_for(b: _SceneBuilder, target: dict) -> list[dict]:
    """Expande um target semântico em ações SceneSpec concretas."""
    tid, intent = target["element_id"], target["intent"]
    ids = b.emitted.get(tid) or []
    if not ids:
        return []
    eff_primary, eff_children = _INTENT_EFFECT[intent]
    actions: list[dict] = []
    primary, *rest = ids
    if eff_primary == "count_up":
        m = _NUM_RE.search((b.scene["visual_elements"] and
                            next((e["text"] for e in
                                  b.scene["visual_elements"]
                                  if e["id"] == tid), "")) or "")
        if m:
            num = float(m.group(0).replace(",", "."))
            actions.append({
                "target": primary, "effect": "count_up",
                "params": {"from": 0, "to": num,
                           "decimals": 0 if num.is_integer() else 1}})
        else:
            actions.append({"target": primary, "effect": "fade_in"})
    else:
        params = {"distance_px": 20} if eff_primary == "fade_up" \
            else None
        actions.append({"target": primary, "effect": eff_primary,
                        **({"params": params} if params else {})})
    for rid in rest:
        # reveal exige params.direction no spec merged (EFFECT_PARAMS —
        # validado de novo no capture; bug latente do 10A detectado em
        # 10B ao renderizar summary com highlight)
        child = {"target": rid, "effect": eff_children}
        if eff_children == "reveal":
            child["params"] = {"direction": "up"}
        actions.append(child)
    # Conectores que apontam para (ou partem de) o elemento recém-
    # revelado desenham seu traço no mesmo beat — a animação explica a
    # relação (fluxo chegando / callout ligando), não é decorativa.
    # Dedup por (target, effect): boundKeys plan-wide é único.
    emitted_set = set(ids) | {tid}  # tid = id do grupo em unit()
    draws = [{"target": cid, "effect": "draw"}
             for cid, trig in b.conn_trigger.items()
             if trig in emitted_set and cid not in b._drawn]
    for a in draws:
        b._drawn.add(a["target"])
    return draws + actions


def _compile_scene(plan_scene: dict, scene_id: str,
                   theme: str, language: str) -> CompiledScene:
    b = _SceneBuilder(plan_scene, scene_id, _THEME_PALETTE[theme])
    b.layout_type = None
    b.rel_links = set()
    _BUILDERS[plan_scene["visual_type"]](b)
    layout_type = b.layout_type or _LAYOUT_OF[plan_scene["visual_type"]]

    # beats → narração + bindings
    segments = []
    bindings = []
    for i, beat in enumerate(plan_scene["narration_beats"]):
        bid = beat["beat_id"]
        segments.append({"id": bid, "text": beat["text"].strip()})
        actions = []
        for t in beat.get("targets") or []:
            actions.extend(_actions_for(b, t))
        if actions:
            bindings.append({"segment_id": bid, "sequence": "sequential",
                             "actions": actions})

    beats_n = len(plan_scene["narration_beats"])
    spec = {
        "schema_version": 1,
        "scene_id": scene_id,
        "canvas": dict(CANVAS),
        "fps": FPS,
        # nominal — a narração é a autoridade temporal no engine
        "duration_sec": float(max(6, 3 * beats_n)),
        "theme": theme,
        "background": {"type": "solid",
                       "value": _THEME_PALETTE[theme]["background"]},
        "layout": {"type": layout_type, "slots": b.slots},
        "elements": b.elements,
        "animations": [],
        "assets": b.assets,
        "metadata": {
            "title": plan_scene["title"],
            "description": plan_scene["purpose"],
        },
    }

    narration = {
        "scene_id": scene_id,
        "language": language,
        "segments": segments,
        "lead_in_ms": LEAD_IN_MS,
        "tail_hold_ms": TAIL_HOLD_MS,
    }
    sync_plan = None
    if bindings:
        sync_plan = {
            "format": "ASMNarrationSyncPlan",
            "version": 1,
            "scene_id": scene_id,
            "lead_in_ms": LEAD_IN_MS,
            "tail_hold_ms": TAIL_HOLD_MS,
            "bindings": bindings,
        }
    return CompiledScene(scene_id=scene_id, title=plan_scene["title"],
                         visual_type=plan_scene["visual_type"],
                         purpose=plan_scene["purpose"],
                         scene_spec=spec, narration=narration,
                         sync_plan=sync_plan)


# Espelho de EFFECT_TARGET_TYPES (src/anim/compiler.ts:45) — o
# preflight precisa do tipo concreto de cada alvo expandido para
# rejeitar efeito incompatível ANTES de TTS/render. Única fonte de
# verdade continua no engine; se a tabela mudar lá, mudar aqui.
_EFFECT_TARGETS = {
    "fade_in":    {"text", "image", "shape", "svg", "icon", "arrow",
                   "connector", "chart", "group"},
    "fade_out":   {"text", "image", "shape", "svg", "icon", "arrow",
                   "connector", "chart", "group"},
    "fade_up":    {"text", "image", "shape", "svg", "icon", "arrow",
                   "connector", "chart", "group"},
    "fade_down":  {"text", "image", "shape", "svg", "icon", "arrow",
                   "connector", "chart", "group"},
    "slide_left":  {"text", "image", "shape", "svg", "icon", "chart",
                    "group"},
    "slide_right": {"text", "image", "shape", "svg", "icon", "chart",
                    "group"},
    "scale_in":   {"text", "image", "shape", "svg", "icon", "chart",
                   "group"},
    "scale_out":  {"text", "image", "shape", "svg", "icon", "chart",
                   "group"},
    "draw":       {"connector", "arrow", "svg", "icon", "shape"},
    "reveal":     {"text", "image", "shape", "svg", "icon", "chart",
                   "group"},
    "typewriter": {"text"},
    "count_up":   {"text", "chart"},
    "path_motion": {"text", "image", "shape", "svg", "icon", "group"},
}


# ── preflight de colisão de sync (gate corretiva 10A) ──────────
#
# O engine exige (target, effect) ÚNICO por NarrationSyncPlan inteiro
# — boundKeys plan-wide em src/sync/compiler.ts:260. Este preflight
# roda a MESMA expansão semântica→concreta do compilador e detecta
# duplicados ANTES de qualquer TTS/render — nunca deduplica
# silenciosamente (§4): colisão real = issue semântica, elegível ao
# repair único do adapter.

def collect_sync_collision_issues(plan: dict) -> list[dict]:
    """Issues SYNC_ACTION_COLLISION por cena — lista vazia = ok.

    Espelha o invariante autoritativo do engine:
      (concrete_target, concrete_effect) pode ser bound 1x por plano.
    """
    issues = []
    scenes = plan.get("scenes") or []
    pal = next(iter(_THEME_PALETTE.values()))
    for si, scene in enumerate(scenes):
        if not isinstance(scene, dict):
            continue
        vt = scene.get("visual_type")
        if vt not in _BUILDERS:
            continue
        scene_id = f"scene-{si + 1:03d}"
        b = _SceneBuilder(scene, scene_id, pal)
        b.layout_type = None
        b.rel_links = set()
        try:
            _BUILDERS[vt](b)
        except Exception:
            continue  # forma inválida — schema/semântica já acusam
        # id concreto → id semântico que o gerou (diagnóstico §6)
        rev = {cid: pid for pid, ids in b.emitted.items()
               for cid in ids}
        types = {e["id"]: e["type"] for e in b.elements}
        bound: dict[tuple, tuple] = {}   # (target,effect) → origem
        reported: set[tuple] = set()     # dedup por causa semântica
        for beat in scene.get("narration_beats") or []:
            if not isinstance(beat, dict):
                continue
            bid = beat.get("beat_id")
            for t in beat.get("targets") or []:
                if not isinstance(t, dict):
                    continue
                intent = t.get("intent")
                for a in _actions_for(b, t):
                    # efeito incompatível com o tipo concreto do alvo
                    # (espelha SYNC_EFFECT_UNSUPPORTED do engine)
                    allowed = _EFFECT_TARGETS.get(a["effect"], set())
                    ttype = types.get(a["target"])
                    if ttype is not None and ttype not in allowed:
                        cause = ("unsupported", a["effect"],
                                 a["target"], bid)
                        if cause not in reported:
                            reported.add(cause)
                            issues.append({
                                "code": "SYNC_EFFECT_UNSUPPORTED",
                                "path": f"$.scenes[{si}].narration_beats",
                                "scene_id": scene_id,
                                "beat_ids": [bid],
                                "element_ids": sorted(
                                    {rev.get(a["target"],
                                             t.get("element_id"))}
                                    - {None}),
                                "intents": [intent] if intent else [],
                                "message": (
                                    f"intent '{intent}' on element "
                                    f"'{t.get('element_id')}' maps to "
                                    f"effect '{a['effect']}' on "
                                    f"'{a['target']}' ({ttype}), which "
                                    "this effect does not support — "
                                    "use reveal/highlight/emphasize "
                                    "for this element")})
                        continue
                    key = (a["target"], a["effect"])
                    if key not in bound:
                        bound[key] = (bid, t.get("element_id"), intent)
                        continue
                    pb, pel, pintent = bound[key]
                    el_ids = sorted(
                        {pel, rev.get(a["target"],
                                      t.get("element_id"))} - {None})
                    intents = sorted({pintent, intent} - {None})
                    # primário + filho colidem juntos — um issue por
                    # causa semântica basta p/ o feedback de repair
                    cause = (tuple(el_ids), tuple(intents), pb, bid)
                    if cause in reported:
                        continue
                    reported.add(cause)
                    issues.append({
                        "code": "SYNC_ACTION_COLLISION",
                        "path": f"$.scenes[{si}].narration_beats",
                        "scene_id": scene_id,
                        "beat_ids": [pb, bid],
                        "element_ids": el_ids,
                        "intents": intents,
                        "message": (
                            f"element '{pel}' receives the same "
                            f"visual action from beats '{pb}' and "
                            f"'{bid}' ('{pintent}' vs '{intent}') — "
                            "each concrete visual action may be "
                            "bound only once; use a different "
                            "target or a distinct supported intent "
                            "such as emphasize/highlight")})
    return issues


def compile_storyboard_plan(plan: dict, *, validate: bool = True) -> list[CompiledScene]:
    """ASMStoryboardPlan v1 → lista de CompiledScene (scene-001..N)."""
    if validate:
        validate_plan(plan)
    theme = plan.get("theme") or V.DEFAULT_THEME
    if theme not in V.THEMES:
        raise PlannerError("Tema não registrado.", kind="semantic_invalid",
                           issues=[{"path": "$.theme",
                                    "message": f"unknown theme '{theme}'"}])
    language = plan["language"]
    out = []
    for i, scene in enumerate(plan["scenes"], start=1):
        out.append(_compile_scene(scene, f"scene-{i:03d}", theme, language))
    return out
