"""Score de qualidade do plano (0-100).

Heuristicas deterministicas: cobertura de conteudo, coerencia entre reveal e
palavra falada, variedade de layout e objetos dentro do vocabulario.
"""

from __future__ import annotations

import re


def score_brief(brief: dict) -> float:
    scenes = brief.get("scenes", [])
    if not scenes:
        return 0.0

    score = 0.0

    for scene in scenes:
        pts = 0.0
        narration = (scene.get("narration") or "").lower()
        words = set(re.findall(r"[\wÀ-ÿ%]+", narration))

        if scene.get("headline"):
            pts += 15
        if scene.get("blocks") or scene.get("steps") or scene.get("stat"):
            pts += 20
        if scene.get("objects"):
            pts += 10

        reveals = scene.get("reveals", [])
        if reveals:
            good = sum(1 for r in reveals if r["keyword"].lower() in words)
            pts += 25 * (good / len(reveals))
        else:
            pts += 10  # sem reveal: aceitavel, nao ideal

        if len(narration.split()) >= 8:
            pts += 20
        if len(narration.split()) >= 20:
            pts += 10

        score += min(100.0, pts)

    score /= len(scenes)

    # leve bonus por variedade de layout (evita 8 cenas iguais)
    layouts = {s.get("layout") for s in scenes}
    if len(layouts) >= 2:
        score = min(100.0, score + 3)

    return round(score, 1)
