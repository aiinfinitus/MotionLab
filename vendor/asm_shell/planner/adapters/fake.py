"""DeterministicFakePlannerAdapter — provider de teste (§62).

Zero rede, zero credencial, determinístico: produz um plano válido de
3 cenas (title → process → summary) derivado deterministicamente do
texto de entrada. Prompt-injection no texto é tratado como conteúdo —
o adapter nunca obedece instruções embutidas (§57).
"""

from __future__ import annotations

import hashlib
import re

from .. import vocabulary as V
from ..canonical import plan_identity, request_identity
from ..errors import PlannerCancelled, PlannerError
from .base import (MODE_SOURCE_TEXT, PlannerRequest, PlannerResult,
                   scene_count_hint)


def _first_words(text: str, n: int) -> str:
    words = re.findall(r"[\wÀ-ÿ]+", text, flags=re.UNICODE)
    return " ".join(words[:n])


def _sentences(text: str, limit: int) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p.strip() for p in parts if p.strip()][:limit]


class DeterministicFakePlannerAdapter:
    provider_id = "fake-deterministic"

    def plan(self, request: PlannerRequest) -> PlannerResult:
        if request.is_cancelled and request.is_cancelled():
            raise PlannerCancelled("cancelled")
        text = (request.text or "").strip()
        if not text:
            raise PlannerError("Entrada de planejamento vazia.",
                               kind="invalid_request")
        if len(text) > V.MAX_INPUT_CHARS:
            raise PlannerError(
                "Entrada excede o limite do planner.", kind="invalid_request")
        lang = request.language
        seed = hashlib.sha256(text.encode("utf-8")).digest()

        title = _first_words(text, 8) or "Tema"
        sents = _sentences(text, 6) if request.mode == MODE_SOURCE_TEXT else []
        core = [s[:90] for s in sents[:3]] or [
            f"Conceito central de {title[:60]}",
            "Etapas e relações principais",
            "Por que isso importa",
        ]
        while len(core) < 3:
            core.append(f"Aspecto {len(core) + 1} de {title[:40]}")

        # labels curtos + âncoras de ícone seedeadas deterministicamente
        # (Phase 10B: SHOW, DON'T WRITE — a narração carrega a frase
        # completa; o label visual fica <=8 palavras)
        def _icon(i: int) -> str:
            return V.ICON_KEYS[seed[(i * 7) % len(seed)] % len(V.ICON_KEYS)]

        steps = [
            {"id": f"step-{i + 1:03d}", "kind": "step",
             "text": _first_words(core[i], 4) or f"Etapa {i + 1}",
             "icon": _icon(i + 1)}
            for i in range(3)
        ]
        # 10C — honra o hint de duração (cenas extras determinísticas,
        # sempre dentro de MIN/MAX_SCENES)
        n_hint = scene_count_hint(request.target_duration_s) or 3
        extra_scenes = []
        if n_hint >= 4:
            extra_scenes.append({
                "purpose": "Detalhar os pontos principais",
                "title": "Pontos-chave",
                "visual_type": "key_points",
                "visual_elements": [
                    {"id": f"kp-{i + 1:03d}", "kind": "concept",
                     "text": _first_words(core[i], 4) or f"Ponto {i + 1}",
                     "icon": _icon(10 + i)}
                    for i in range(3)
                ],
                "narration_beats": [
                    {"beat_id": f"beat-{i + 1:03d}",
                     "text": core[i][:500],
                     "targets": [{"element_id": f"kp-{i + 1:03d}",
                                  "intent": "reveal"}]}
                    for i in range(3)
                ],
            })
        if n_hint >= 5:
            extra_scenes.append({
                "purpose": "Comparar duas perspectivas",
                "title": "Duas visões",
                "visual_type": "comparison",
                "visual_elements": [
                    {"id": "col-001", "kind": "concept",
                     "text": _first_words(core[0], 4) or "Antes",
                     "icon": _icon(14)},
                    {"id": "col-002", "kind": "concept",
                     "text": _first_words(core[1], 4) or "Depois",
                     "icon": _icon(15)},
                ],
                "relationships": [
                    {"from": "col-001", "to": "col-002",
                     "kind": "contrast"},
                ],
                "narration_beats": [
                    {"beat_id": "beat-001",
                     "text": core[0][:500],
                     "targets": [{"element_id": "col-001",
                                  "intent": "reveal"}]},
                    {"beat_id": "beat-002",
                     "text": core[1][:500],
                     "targets": [{"element_id": "col-002",
                                  "intent": "reveal"}]},
                ],
            })
        plan = {
            "format": V.PLANNER_FORMAT,
            "version": V.PLANNER_VERSION,
            "language": lang,
            "title": title[:90],
            "summary": (sents[0][:400] if sents
                        else f"Visão guiada de {title[:60]}"),
            "theme": request.theme,
            "scenes": [
                {
                    "purpose": "Apresentar o tema",
                    "title": title[:90],
                    "subtitle": (sents[1][:140] if len(sents) > 1
                                 else "Visão guiada"),
                    "visual_type": "title",
                    "visual_elements": [
                        {"id": "badge-001", "kind": "icon_ref",
                         "icon": V.ICON_KEYS[seed[0] % len(V.ICON_KEYS)]},
                    ],
                    "narration_beats": [
                        {"beat_id": "beat-001",
                         "text": (sents[0][:500] if sents else
                                  f"Vamos explorar: {title[:200]}."),
                         "targets": [
                             {"element_id": "badge-001",
                              "intent": "reveal"}]},
                    ],
                },
                {
                    "purpose": "Explicar o processo em etapas",
                    "title": "Como funciona",
                    "visual_type": "process",
                    "visual_elements": steps,
                    "relationships": [
                        {"from": "step-001", "to": "step-002",
                         "kind": "sequence"},
                        {"from": "step-002", "to": "step-003",
                         "kind": "sequence"},
                    ],
                    "narration_beats": [
                        {"beat_id": f"beat-{i + 1:03d}",
                         "text": (core[i][:500]),
                         "targets": [
                             {"element_id": f"step-{i + 1:03d}",
                              "intent": "reveal"}]}
                        for i in range(3)
                    ],
                },
                {
                    "purpose": "Sintetizar os pontos-chave",
                    "title": "Em resumo",
                    "visual_type": "summary",
                    "visual_elements": [
                        {"id": "point-001", "kind": "concept",
                         "text": _first_words(core[0], 4) or "Ponto 1",
                         "icon": _icon(4)},
                        {"id": "point-002", "kind": "concept",
                         "text": _first_words(core[1], 4) or "Ponto 2",
                         "icon": _icon(5)},
                        {"id": "point-003", "kind": "concept",
                         "text": _first_words(core[2], 4) or "Ponto 3",
                         "icon": _icon(6)},
                    ],
                    "narration_beats": [
                        {"beat_id": "beat-001",
                         "text": "Em resumo: " +
                                 (core[0][:300] if core else title[:300]),
                         "targets": [
                             {"element_id": "point-001",
                              "intent": "highlight"},
                             {"element_id": "point-002",
                              "intent": "highlight"},
                             {"element_id": "point-003",
                              "intent": "highlight"},
                         ]},
                    ],
                },
            ],
        }
        # 10C — insere cenas extras determinísticas antes do summary
        if extra_scenes:
            plan["scenes"] = (plan["scenes"][:-1] + extra_scenes
                              + plan["scenes"][-1:])
        req_id = request_identity({
            "mode": request.mode, "text": text, "language": lang,
            "theme": request.theme,
            "prompt_version": V.PROMPT_VERSION,
            "schema_version": V.SCHEMA_VERSION,
            "provider": self.provider_id})
        return PlannerResult(
            plan=plan, provider_id=self.provider_id, model="fake-v1",
            request_sha256=req_id, plan_sha256=plan_identity(plan),
            duration_ms=0, usage={"input_tokens": 0, "output_tokens": 0})
