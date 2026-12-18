"""Validação do ASMStoryboardPlan v1 — três camadas, todas fail-closed.

1. Schema estrito (planner/schema/storyboard_plan_v1.json) via jsonschema.
2. Semântica: IDs únicos, targets existentes, compatibilidade
   visual_type↔elementos, ícones/temas registrados, bounds de densidade.
3. Segurança (§81): texto nunca pode conter HTML/script/URL/path/código —
   o plano é dado semântico, não conteúdo executável.
"""

from __future__ import annotations

import json
import os
import re

import jsonschema

from .errors import PlannerError
from . import vocabulary as V

_SCHEMA_RESOURCE = "planner/schema/storyboard_plan_v1.json"

_CACHED_SCHEMA: dict | None = None


def load_schema() -> dict:
    global _CACHED_SCHEMA
    if _CACHED_SCHEMA is None:
        from .resources import read_resource
        _CACHED_SCHEMA = json.loads(read_resource(_SCHEMA_RESOURCE))
    return _CACHED_SCHEMA


def validate_plan_schema(plan) -> list[dict]:
    """Retorna issues {path,message} — lista vazia = válido."""
    try:
        validator = jsonschema.Draft202012Validator(load_schema())
    except Exception as exc:
        raise PlannerError(
            "Schema do storyboard indisponível.", kind="internal") from exc
    issues = []
    for err in sorted(
            validator.iter_errors(plan), key=lambda e: list(e.absolute_path)):
        path = "$" + "".join(
            f"[{p}]" if isinstance(p, int) else f".{p}"
            for p in err.absolute_path)
        issues.append({"path": path, "message": err.message})
    return issues


# ── segurança (§81) ────────────────────────────────────────────
_RE_TAG = re.compile(r"<\s*/?\s*[a-zA-Z!?\[]")
_RE_SCHEME = re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*:(//|\S)")
_RE_JS = re.compile(r"javascript\s*:", re.I)
_RE_WIN_DRIVE = re.compile(r"(^|[\s(])\w:[\\/]")
_RE_UNC = re.compile(r"\\\\")
_RE_ABS_POSIX = re.compile(r"(^|[\s(])/")
_RE_PARENT = re.compile(r"\.\.[\\/]")
_RE_SHELLY = re.compile(r"[{}`|$]|&&|\|\||;\s*\S|\beval\b|\bexec\b")


def _iter_strings(obj, path="$"):
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from _iter_strings(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _iter_strings(v, f"{path}[{i}]")


def _unsafe_text(s: str) -> str | None:
    if any(ord(c) < 0x20 and c not in "\t\n" or ord(c) == 0x7F
           for c in s):
        return "control character"
    if _RE_TAG.search(s):
        return "HTML/XML-like tag"
    if _RE_JS.search(s):
        return "javascript: scheme"
    if re.search(r"https?://", s) or re.search(r"(^|\s)file:", s, re.I):
        return "remote/file URL"
    if _RE_WIN_DRIVE.search(s) or _RE_UNC.search(s) or \
            _RE_PARENT.search(s):
        return "filesystem path"
    return None


def _security_issues(plan) -> list[dict]:
    issues = []
    for path, s in _iter_strings(plan):
        bad = _unsafe_text(s)
        if bad:
            issues.append({"path": path,
                           "message": f"unsafe content: {bad}"})
    return issues


# ── semântica ──────────────────────────────────────────────────
_ID_RE = re.compile(V.ID_PATTERN)
_ICON_SET = set(V.ICON_KEYS)
# sufixos reservados ao compilador (filhos expandidos __t/__i/__i2…):
# um elemento do plano com esse sufixo colidiria como id concreto
# duplicado no SceneSpec emitido.
_RESERVED_SUFFIX = re.compile(r"__(t|i|s|g)(\d+)?$")

# quantos elementos semânticos cada visual_type comporta
_VT_ELEMENT_BOUNDS = {
    "title":        (0, 2),    # título da cena + opcional icon/badge
    "key_points":   (2, 4),
    "process":      (2, 8),
    "timeline":     (2, 6),
    "comparison":   (2, 8),
    "statistic":    (1, 4),
    "quote":        (1, 2),
    "split":        (2, 6),
    "cause_effect": (2, 6),
    "diagram":      (2, 8),
    "summary":      (2, 4),
}


def _semantic_issues(plan) -> list[dict]:
    issues = []
    add = issues.append

    scenes = plan.get("scenes")
    if not isinstance(scenes, list):
        return issues  # schema já acusou
    for si, scene in enumerate(scenes):
        if not isinstance(scene, dict):
            continue
        p = f"$.scenes[{si}]"
        vt = scene.get("visual_type")
        elements = scene.get("visual_elements") or []
        beats = scene.get("narration_beats") or []
        rels = scene.get("relationships") or []

        if vt not in V.VISUAL_TYPES:
            continue  # schema acusou

        el_ids = [e.get("id") for e in elements if isinstance(e, dict)]
        el_kinds = {}
        seen = set()
        for i, el in enumerate(elements):
            if not isinstance(el, dict):
                continue
            ep = f"{p}.visual_elements[{i}]"
            eid = el.get("id")
            if eid in seen:
                add({"path": f"{ep}.id",
                     "message": f"duplicate element id '{eid}'"})
            seen.add(eid)
            if isinstance(eid, str) and _RESERVED_SUFFIX.search(eid):
                add({"path": f"{ep}.id",
                     "message": f"id '{eid}' uses a reserved compiler "
                                "suffix (__t/__i/__s/__g)"})
            kind = el.get("kind")
            el_kinds[eid] = kind
            if kind == "icon_ref" and not el.get("icon"):
                add({"path": f"{ep}.icon",
                     "message": "icon_ref requires an icon key"})
            if el.get("icon") and el["icon"] not in _ICON_SET:
                add({"path": f"{ep}.icon",
                     "message": f"unknown builtin icon '{el['icon']}'"})
            if kind in ("step", "label", "callout", "concept") \
                    and not (el.get("text") or "").strip():
                add({"path": f"{ep}.text",
                     "message": f"kind '{kind}' requires non-empty text"})
            if kind == "statistic" and not (el.get("text") or "").strip():
                add({"path": f"{ep}.text",
                     "message": "statistic requires a value/label text"})

        lo, hi = _VT_ELEMENT_BOUNDS.get(vt, (1, 12))
        if not lo <= len(elements) <= hi:
            add({"path": f"{p}.visual_elements",
                 "message": f"visual_type '{vt}' expects {lo}..{hi} "
                            f"elements, got {len(elements)}"})
        if vt in ("key_points", "summary") and len(elements) != 3:
            add({"path": f"{p}.visual_elements",
                 "message": f"'{vt}' maps to three_column — exactly 3 "
                            "elements required"})
        if vt == "comparison" and len(elements) != 2:
            add({"path": f"{p}.visual_elements",
                 "message": "comparison maps two sides — exactly 2 "
                            "elements required"})
        if vt == "statistic" and not any(
                el_kinds.get(e) == "statistic" for e in el_ids):
            add({"path": f"{p}.visual_elements",
                 "message": "statistic scene needs a 'statistic' element"})
        if vt == "diagram" and not any(
                el_kinds.get(e) in ("concept", "icon_ref")
                for e in el_ids):
            add({"path": f"{p}.visual_elements",
                 "message": "diagram scene needs a focal "
                            "concept/icon_ref element"})

        rel_seen = set()
        for i, rel in enumerate(rels):
            if not isinstance(rel, dict):
                continue
            rp = f"{p}.relationships[{i}]"
            fr, to = rel.get("from"), rel.get("to")
            for key, ref in (("from", fr), ("to", to)):
                if ref not in el_kinds:
                    add({"path": f"{rp}.{key}",
                         "message": f"references unknown element '{ref}'"})
            if fr == to:
                add({"path": rp, "message": "self relationship"})
            sig = (fr, to, rel.get("kind"))
            if sig in rel_seen:
                add({"path": rp, "message": "duplicate relationship"})
            rel_seen.add(sig)

        beat_ids = set()
        for i, b in enumerate(beats):
            if not isinstance(b, dict):
                continue
            bp = f"{p}.narration_beats[{i}]"
            bid = b.get("beat_id")
            if bid in beat_ids:
                add({"path": f"{bp}.beat_id",
                     "message": f"duplicate beat id '{bid}'"})
            beat_ids.add(bid)
            for j, t in enumerate(b.get("targets") or []):
                if not isinstance(t, dict):
                    continue
                tp = f"{bp}.targets[{j}]"
                tid = t.get("element_id")
                if tid not in el_kinds:
                    add({"path": f"{tp}.element_id",
                         "message": f"target '{tid}' not a scene element"})
                elif t.get("intent") == "count" \
                        and el_kinds.get(tid) != "statistic":
                    add({"path": f"{tp}.intent",
                         "message": "'count' only valid on statistic"})
                elif t.get("intent") == "draw" and el_kinds.get(tid) \
                        not in ("concept", "step", "icon_ref"):
                    # 'draw' compila para o efeito draw do engine — válido
                    # só em shape/icon/connector. concept|step emitem card
                    # (shape), icon_ref emite icon; label/callout/
                    # statistic emitem texto puro → efeito inválido.
                    add({"path": f"{tp}.intent",
                         "message": "'draw' requires kind concept|step|"
                                    "icon_ref (emits shape/icon)"})
    return issues


def _visual_quality_issues(plan) -> list[dict]:
    """Lint visual determinístico (Phase 10B) — estrutura semântica,
    não pixels. Só roda com schema+semântica limpas. Lazy import."""
    from .quality import lint_plan
    return [{"phase": "visual_quality", **i} for i in lint_plan(plan)]


def _sync_preflight_issues(plan) -> list[dict]:
    """Colisões (target,effect) plan-wide — espelha o boundKeys do
    engine. Lazy import: compile importa validate (ciclo evitado).
    Só roda se schema+semântica estiverem limpas (o preflight assume
    plano estruturalmente são)."""
    from .compile import collect_sync_collision_issues
    return [{"phase": "sync_preflight", **i}
            for i in collect_sync_collision_issues(plan)]


def validate_plan(plan) -> None:
    """Valida schema + semântica + segurança + sync preflight;
    levanta PlannerError."""
    issues = validate_plan_schema(plan)
    if issues:
        raise PlannerError(
            "O plano do storyboard não corresponde ao schema v1.",
            kind="schema_invalid", issues=issues)
    issues = _semantic_issues(plan) + _security_issues(plan)
    if not issues:
        # quality + preflight concatenados: o repair único recebe
        # feedback completo e corrige tudo de uma vez (§14)
        issues = _visual_quality_issues(plan) + \
            _sync_preflight_issues(plan)
    if issues:
        raise PlannerError(
            "O plano do storyboard falhou na validação semântica.",
            kind="semantic_invalid", issues=issues)


def validate_plan_collect(plan) -> list[dict]:
    """Mesma validação, retornando issues (usado pelo repair loop)."""
    issues = validate_plan_schema(plan)
    if issues:
        return [{"phase": "schema", **i} for i in issues]
    out = [{"phase": "semantic", **i} for i in _semantic_issues(plan)] + \
        [{"phase": "security", **i} for i in _security_issues(plan)]
    if not out:
        out = _visual_quality_issues(plan) + \
            _sync_preflight_issues(plan)
    return out
