"""Fabricas deterministicas compartilhadas pelos testes do nucleo."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def load_sample_brief() -> dict[str, Any]:
    return json.loads((ROOT / "examples" / "brief_sample.json").read_text(encoding="utf-8"))


def minimal_brief() -> dict[str, Any]:
    return {
        "version": "1",
        "language": "pt-BR",
        "theme": "editorial-forest",
        "format": "16:9",
        "title": "Sincronia medida",
        "scenes": [
            {
                "id": "s01",
                "layout": "cards_row",
                "narration": "A sincronia medida organiza os elementos visuais.",
                "headline": "Sincronia medida",
                "blocks": [
                    {
                        "id": "b0",
                        "title": "Tempo medido",
                        "meta": "sem estimativa",
                        "index": "01",
                        "object": "clock",
                    }
                ],
                "objects": [
                    {"id": "o0", "kind": "clock", "variant": "default"}
                ],
                "reveals": [
                    {"target": "b0", "keyword": "sincronia", "intent": "reveal"}
                ],
            }
        ],
    }


def clone(value: Any) -> Any:
    return copy.deepcopy(value)


def plan_for_layout(layout: str = "cards_row", *, theme: str = "editorial-forest",
                    fmt: str = "16:9") -> dict[str, Any]:
    sizes = {"16:9": (1920, 1080), "9:16": (1080, 1920), "1:1": (1080, 1080)}
    width, height = sizes[fmt]
    plan: dict[str, Any] = {
        "version": "1",
        "scene_id": "s01",
        "layout": layout,
        "theme": theme,
        "format": fmt,
        "width": width,
        "height": height,
        "duration_ms": 4200,
        "headline": "Elementos visuais medidos",
        "subhead": "fixture estrutural",
        "footer": "MotionLab fixture",
        "objects": [{"id": "o0", "kind": "clock", "variant": "default"}],
    }
    if layout in {"cards_row", "summary", "comparison"}:
        plan["blocks"] = [
            {"id": "b0", "title": "Tempo medido", "meta": "inicio", "index": "01", "object": "clock"},
            {"id": "b1", "title": "Ordem visual", "meta": "depois", "index": "02", "object": "chart"},
        ]
        plan["reveals"] = [{"target": "b0", "at_ms": 1200, "intent": "reveal"}]
    elif layout == "process":
        plan["steps"] = [
            {"id": "p0", "title": "Medir", "meta": "primeiro"},
            {"id": "p1", "title": "Aplicar", "meta": "depois"},
        ]
        plan["reveals"] = [{"target": "p0", "at_ms": 1200, "intent": "reveal"}]
    elif layout == "big_stat":
        plan["stat"] = {"value": "98%", "label": "precisao medida", "delta": "+2"}
        plan["reveals"] = [{"target": "stat", "at_ms": 1200, "intent": "count"}]
    else:
        plan["reveals"] = [{"target": "o0", "at_ms": 1200, "intent": "reveal"}]
    return plan


def measured_words(texts: list[str] | None = None, *, start_ms: int = 0,
                   step_ms: int = 300) -> list[dict[str, Any]]:
    values = texts or ["a", "sincronia", "medida", "organiza"]
    return [
        {
            "i": index,
            "text": text,
            "start_ms": start_ms + index * step_ms,
            "end_ms": start_ms + index * step_ms + 240,
        }
        for index, text in enumerate(values)
    ]


def sync_document(scene: dict[str, Any]) -> dict[str, Any]:
    return {"version": "1", "scenes": [scene]}
