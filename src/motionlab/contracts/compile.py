"""Compilador deterministico: VisualBrief -> ScenePlan (um por cena).

Nao ha IA aqui. O compilador so decide dimensoes, ids e defaults; o conteudo
visual vem do VisualBrief e o tempo real vem do TTS (medido).
"""

from __future__ import annotations

from typing import Any

from .loaders import validate_scene_plan

CANVAS: dict[str, tuple[int, int]] = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
}

# Estimativa de duracao usada APENAS enquanto o TTS nao mediu a cena real.
# ~2,9 palavras/segundo e 380 ms de respiracao por cena.
WORDS_PER_SECOND = 2.9
BREATH_MS = 380


def estimate_duration_ms(narration: str) -> int:
    words = max(1, len(narration.split()))
    return int(words / WORDS_PER_SECOND * 1000) + BREATH_MS


def compile_scene(brief: dict, scene: dict) -> dict:
    """Compila uma cena do brief em um ScenePlan."""
    width, height = CANVAS[brief["format"]]
    plan: dict[str, Any] = {
        "version": "1",
        "scene_id": scene["id"],
        "layout": scene["layout"],
        "theme": brief["theme"],
        "format": brief["format"],
        "width": width,
        "height": height,
        "duration_ms": estimate_duration_ms(scene.get("narration", "")),
    }

    if scene.get("headline"):
        plan["headline"] = scene["headline"]
    if scene.get("subhead"):
        plan["subhead"] = scene["subhead"]
    plan["footer"] = brief.get("title", "")[:120]
    if scene.get("blocks"):
        plan["blocks"] = [dict(b) for b in scene["blocks"]]
    if scene.get("steps"):
        plan["steps"] = [dict(s) for s in scene["steps"]]
    if scene.get("stat"):
        plan["stat"] = dict(scene["stat"])
    if scene.get("objects"):
        plan["objects"] = [dict(o) for o in scene["objects"]]

    # Reveals: o alvo aponta para o id do bloco/objeto que entra.
    reveals = []
    for reveal in scene.get("reveals", []):
        reveals.append({
            "target": reveal["target"],
            "at_ms": 0,  # preenchido pelo motor de sincronia (tempo medido)
            "intent": reveal.get("intent", "reveal"),
        })
    if reveals:
        plan["reveals"] = reveals

    return validate_scene_plan(plan)


def compile_brief(brief: dict) -> list[dict]:
    """Compila todas as cenas do brief."""
    return [compile_scene(brief, scene) for scene in brief["scenes"]]
