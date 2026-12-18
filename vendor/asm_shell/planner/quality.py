"""StoryboardVisualQualityLinter — Phase 10B.

Avalia a ESTRUTURA SEMÂNTICA compilada do plano (não pixels) depois de
schema/semântica e antes de TTS/render. Issues visuais entram no MESMO
canal de repair único do adapter — não existe segundo loop.

Contrato de densidade por visual_type (§5 da fase — thresholds
documentados, não arbitrários):

  title        : isento de densidade/focal (introdução pode ser simples)
  quote        : isento de densidade/focal (a citação É o conteúdo)
  process      : ≥3 nós; setas existem mesmo sem rels (cadeia implícita)
  timeline     : ≥3 marcos
  comparison   : 2 lados (semântica garante) + label vs
  split        : ≥2 elementos distribuídos
  cause_effect : ≥2 elementos + ≥1 relationship explícita
  statistic    : número + ≥1 contexto (semântica garante 2+)
  diagram      : ≥3 elementos + ≥1 relationship + âncora visual no focal
  key_points   : 3 unidades (semântica garante)
  summary      : 3 unidades (semântica garante)

Regra plan-level: plano com ≥3 cenas precisa de ≥1 cena com
relationship explícita (pelo menos uma cena relacional de verdade).
"""

from __future__ import annotations

from . import vocabulary as V

# ── text budgets (§6) ──────────────────────────────────────────
# palavras máximas por papel; narração NÃO é budgetada (ela carrega a
# explicação — o label carrega só a âncora visual).
TEXT_BUDGET = {
    "scene_title": 10,
    "scene_subtitle": 12,
    "element_label": 8,      # concept/step/label/callout/icon_ref
    "statistic": 6,          # número + unidade curta
}
# soma de palavras de todos os labels de uma cena não-título
SCENE_LABEL_WORDS_MAX = 30


def _words(s: str) -> int:
    return len((s or "").split())


def _el_text(el: dict) -> str:
    return (el.get("text") or "").strip()


def _has_icon(el: dict) -> bool:
    return bool(el.get("icon")) or el.get("kind") == "icon_ref"


# mínimos de "objetos visuais" (elementos semânticos) por visual_type —
# abaixo disso a cena é estruturalmente incapaz de explicar o beat.
_VT_MIN_ELEMENTS = {
    "process": 3, "timeline": 3, "diagram": 3,
    "cause_effect": 2, "split": 2, "comparison": 2, "statistic": 2,
}
# visual_types onde relação explícita é o que dá sentido à cena —
# process/timeline têm cadeia implícita do compilador, por isso NÃO
# estão aqui (a seta existe mesmo sem rel declarada).
_VT_NEEDS_REL = {"cause_effect", "diagram"}
# isentos de densidade e de exigência de focal/ícone
_SPARSE_OK = {"title", "quote"}


def lint_scene(scene: dict, si: int) -> list[dict]:
    """Issues VISUAL_* / NARRATION_VISUAL_GAP de uma cena."""
    issues = []
    add = issues.append
    p = f"$.scenes[{si}]"
    vt = scene.get("visual_type")
    elements = [e for e in (scene.get("visual_elements") or [])
                if isinstance(e, dict)]
    beats = [b for b in (scene.get("narration_beats") or [])
             if isinstance(b, dict)]
    rels = [r for r in (scene.get("relationships") or [])
            if isinstance(r, dict)]
    exempt = vt in _SPARSE_OK

    # densidade mínima
    n_el = len(elements)
    if not exempt and n_el < 2:
        add({"code": "VISUAL_TOO_SPARSE", "path": f"{p}.visual_elements",
             "scene_index": si,
             "message": f"scene '{vt}' has only {n_el} visual "
                        "element(s) — a non-title scene needs a focal "
                        "concept plus supporting structure"})
    elif vt in _VT_MIN_ELEMENTS and n_el < _VT_MIN_ELEMENTS[vt]:
        add({"code": "VISUAL_LOW_INFORMATION_DENSITY",
             "path": f"{p}.visual_elements", "scene_index": si,
             "message": f"'{vt}' scene should carry "
                        f">={_VT_MIN_ELEMENTS[vt]} meaningful visual "
                        f"elements, got {n_el}"})

    # relação explícita obrigatória por tipo
    if vt in _VT_NEEDS_REL and not rels:
        add({"code": "VISUAL_MISSING_RELATION", "path": f"{p}.relationships",
             "scene_index": si,
             "message": f"'{vt}' scene declares no relationship — the "
                        "visual must show how the elements connect, not "
                        "just list them"})

    # âncora visual / ícones (§7): focal icon em diagram; subutilização
    # em cenas com vários elementos textuais
    if not exempt and n_el >= 2:
        if vt == "diagram":
            focal = next((e for e in elements
                          if e.get("kind") in ("concept", "icon_ref")),
                         None)
            if focal is not None and not _has_icon(focal):
                add({"code": "VISUAL_NO_FOCAL_ELEMENT",
                     "path": f"{p}.visual_elements", "scene_index": si,
                     "message": "diagram focal element has no 'icon' — "
                                "the central entity needs a visual "
                                "anchor from the builtin icon set"})
        if not any(_has_icon(e) for e in elements):
            add({"code": "VISUAL_ICON_UNDERUSE",
                 "path": f"{p}.visual_elements", "scene_index": si,
                 "message": "no element carries a builtin 'icon' — the "
                            "scene renders as text only; give at least "
                            "one element a semantic icon anchor"})

    # text budgets (§6)
    for i, el in enumerate(elements):
        t = _el_text(el)
        w = _words(t)
        budget = TEXT_BUDGET["statistic"] if el.get("kind") == "statistic" \
            else TEXT_BUDGET["element_label"]
        if w > budget:
            add({"code": "VISUAL_TEXT_HEAVY",
                 "path": f"{p}.visual_elements[{i}].text",
                 "scene_index": si,
                 "message": f"label '{t[:40]}' has {w} words — visual "
                            f"labels must stay <={budget} words; move "
                            "the explanation into narration"})
    if not exempt:
        total_label_words = sum(_words(_el_text(e)) for e in elements)
        if n_el >= 3 and total_label_words > SCENE_LABEL_WORDS_MAX:
            add({"code": "VISUAL_LABEL_OVERLOAD",
                 "path": f"{p}.visual_elements", "scene_index": si,
                 "message": f"scene labels total {total_label_words} "
                            f"words (limit {SCENE_LABEL_WORDS_MAX}) — "
                            "shorten labels; narration carries the "
                            "explanation"})

    # narração→visual (§13): beat sem target em cena não-título é um
    # gap — exceto o beat final, que pode encerrar referenciando o que
    # já está visível.
    if not exempt and len(beats) > 1:
        for i, b in enumerate(beats[:-1]):
            if not (b.get("targets") or []):
                add({"code": "NARRATION_VISUAL_GAP",
                     "path": f"{p}.narration_beats[{i}].targets",
                     "scene_index": si,
                     "message": f"beat '{b.get('beat_id')}' has no "
                                "visual target — give it a reveal/"
                                "highlight/emphasize/draw/count "
                                "binding or fold it into the previous "
                                "beat"})
    return issues


def lint_plan(plan: dict) -> list[dict]:
    """Issues de qualidade visual do plano inteiro."""
    issues = []
    scenes = [s for s in (plan.get("scenes") or [])
              if isinstance(s, dict)]
    for si, scene in enumerate(scenes):
        issues.extend(lint_scene(scene, si))

    # repetição: ≥3 cenas consecutivas com o mesmo visual_type
    # (diversidade nunca anula adequação semântica — só sequência
    # idêntica longa é flagged)
    run = 1
    for i in range(1, len(scenes)):
        prev = scenes[i - 1].get("visual_type")
        cur = scenes[i].get("visual_type")
        run = run + 1 if cur == prev and cur not in _SPARSE_OK else 1
        if run >= 3:
            issues.append({
                "code": "VISUAL_REPETITIVE_LAYOUT",
                "path": f"$.scenes[{i}].visual_type", "scene_index": i,
                "message": f"scenes {i - 1}, {i} and {i + 1} all use "
                           f"'{cur}' — vary the visual structure when "
                           "the content allows (process/diagram/"
                           "comparison/summary)"})
            run = 1  # evita flood — um issue por sequência

    # plan-level: se o plano usa tipos relacionais-nativos mas nenhuma
    # cena declara relationship, o modelo falhou em conectar elementos.
    # (key_points/summary paralelos são legítimos sem rels — não flaga)
    content = [s for s in scenes
               if s.get("visual_type") not in _SPARSE_OK]
    rel_native = [s for s in content
                  if s.get("visual_type") in
                  ("process", "timeline", "cause_effect",
                   "diagram", "comparison")]
    if len(scenes) >= 3 and rel_native and not any(
            s.get("relationships") for s in content):
        issues.append({
            "code": "VISUAL_MISSING_RELATION", "path": "$.scenes",
            "scene_index": None,
            "message": "relational visual types are used but no scene "
                       "declares a relationship — connect the elements "
                       "(sequence, cause, contrast or part_of)"})
    return issues


# ── score diagnóstico (§19) — review only, nunca gate único ────
SCORE_DIMENSIONS = (
    "focal_clarity",        # % de cenas não-título com âncora visual
    "information_density",  # % de cenas atingindo o mínimo do seu tipo
    "relationship_usage",   # % de cenas não-título com ≥1 rel explícita
    "text_economy",         # % de labels dentro do budget
    "narration_alignment",  # % de beats (exceto finais) com target
    "scene_diversity",      # tipos distintos / cenas não-título
    "icon_coverage",        # % de elementos com âncora de ícone
)


def score_plan(plan: dict) -> dict:
    """Score 0–100 por dimensão + total (diagnóstico — §19)."""
    scenes = [s for s in (plan.get("scenes") or [])
              if isinstance(s, dict)]
    content = [s for s in scenes
               if s.get("visual_type") not in _SPARSE_OK]

    def pct(part: int, whole: int) -> float:
        return 100.0 if whole == 0 else round(100 * part / whole, 1)

    with_icon = sum(1 for s in content
                    if any(_has_icon(e)
                           for e in s.get("visual_elements") or []))
    meets_min = sum(
        1 for s in content
        if len(s.get("visual_elements") or [])
        >= _VT_MIN_ELEMENTS.get(s.get("visual_type"), 2))
    with_rel = sum(1 for s in content if s.get("relationships"))

    all_labels = [e for s in scenes
                  for e in s.get("visual_elements") or []
                  if isinstance(e, dict)]
    in_budget = sum(
        1 for e in all_labels
        if _words(_el_text(e)) <= (
            TEXT_BUDGET["statistic"] if e.get("kind") == "statistic"
            else TEXT_BUDGET["element_label"]))
    icon_els = sum(1 for e in all_labels if _has_icon(e))

    all_beats = [b for s in content
                 for b in (s.get("narration_beats") or [])[:-1]
                 if isinstance(b, dict)]
    targeted = sum(1 for b in all_beats if b.get("targets"))

    diversity = len({s.get("visual_type") for s in content} - {None})

    dims = {
        "focal_clarity": pct(with_icon, len(content)),
        "information_density": pct(meets_min, len(content)),
        "relationship_usage": pct(with_rel, len(content)),
        "text_economy": pct(in_budget, len(all_labels)),
        "narration_alignment": pct(targeted, len(all_beats)),
        "scene_diversity": pct(min(diversity, 5), min(len(content), 5)),
        "icon_coverage": pct(icon_els, len(all_labels)),
    }
    return {"format": "ASMStoryboardVisualScore", "version": 1,
            "total": round(sum(dims.values()) / len(dims), 1),
            "dimensions": dims}


# ── score sobre a estrutura COMPILADA (SceneSpecs) ─────────────
# O plano semântico pode ser bom e o render fraco (baseline 10A:
# ícones descartados, cards vazios). Este score mede o que realmente
# chega à tela — usado nos artifacts de comparação antes/depois.

_CONTENT_TYPES = {"text", "shape", "svg", "icon", "image", "chart",
                  "group"}
_FLOW_LAYOUTS = {"process", "timeline"}  # slots com inlining


def _spec_is_titleish(spec: dict) -> bool:
    return spec.get("layout", {}).get("type") in (
        "title_center", "title_visual", "quote")


def score_scenespecs(specs: list[dict]) -> dict:
    """Score 0–100 sobre SceneSpecs compilados — o que vai à tela."""
    def pct(part: int, whole: int) -> float:
        return 100.0 if whole == 0 else round(100 * part / whole, 1)

    content = [s for s in specs if not _spec_is_titleish(s)]
    n = len(content)

    icons = sum(1 for s in content
                if any(e["type"] == "icon"
                       for e in s.get("elements", [])))
    dense = sum(1 for s in content
                if sum(1 for e in s.get("elements", [])
                       if e["type"] in _CONTENT_TYPES) >= 3)
    linked = sum(1 for s in content
                 if any(e["type"] in ("connector", "arrow")
                        for e in s.get("elements", [])))

    texts = [e for s in specs for e in s.get("elements", [])
             if e["type"] == "text"]
    in_budget = sum(1 for e in texts if _words(e.get("content")) <= 8)

    icon_els = sum(1 for s in content for e in s.get("elements", [])
                   if e["type"] == "icon")

    # containers vazios: shape em layout não-flow nunca recebe texto
    # inlined (regra do engine) → qualquer shape fora de flow é
    # patológico; em flow, shape sem sibling __t também é.
    empty_containers = 0
    for s in content:
        els = s.get("elements", [])
        lt = s.get("layout", {}).get("type")
        ids = {e["id"] for e in els}
        for e in els:
            if e["type"] != "shape":
                continue
            if lt not in _FLOW_LAYOUTS or f"{e['id']}__t" not in ids:
                empty_containers += 1
    container_hygiene = pct(n - min(n, empty_containers), n)

    diversity = len({s.get("layout", {}).get("type") for s in content}
                    - {None})

    dims = {
        "focal_clarity": pct(icons, n),
        "information_density": pct(dense, n),
        "relationship_usage": pct(linked, n),
        "text_economy": pct(in_budget, len(texts)),
        "scene_diversity": pct(min(diversity, 5), min(n, 5)),
        "icon_coverage": min(100.0, pct(icon_els, max(1, n))),
        "container_hygiene": container_hygiene,
    }
    return {"format": "ASMStoryboardVisualScore", "version": 1,
            "scope": "scenespec", "total": round(
                sum(dims.values()) / len(dims), 1),
            "dimensions": dims}

