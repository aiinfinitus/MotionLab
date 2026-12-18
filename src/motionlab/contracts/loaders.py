"""Carregamento e validacao dos contratos."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from .jsonschema_mini import validate

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_DIR = ROOT / "schemas"


class ContractError(Exception):
    """Contrato invalido — sempre falha fechado."""


@lru_cache(maxsize=8)
def load_schema(name: str) -> dict:
    path = SCHEMA_DIR / f"{name}.json"
    if not path.exists():
        raise ContractError(f"schema ausente: {path}")
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def validate_against(instance: Any, schema_name: str) -> list[str]:
    return validate(instance, load_schema(schema_name))


def _validate_or_raise(instance: Any, schema_name: str) -> None:
    errors = validate_against(instance, schema_name)
    if errors:
        raise ContractError(
            f"{schema_name} invalido:\n  - " + "\n  - ".join(errors[:20])
        )


def validate_brief(brief: dict) -> dict:
    """Valida o VisualBrief e o vocabulario fechado. Devolve o brief."""
    _validate_or_raise(brief, "visual_brief_v1")

    from .vocabulary import LANGUAGES, OBJECT_KINDS, THEMES

    if brief["theme"] not in THEMES:
        raise ContractError(f"tema desconhecido: {brief['theme']}")
    if brief["language"] not in LANGUAGES:
        raise ContractError(f"idioma desconhecido: {brief['language']}")

    seen: set[str] = set()
    for scene in brief["scenes"]:
        if scene["id"] in seen:
            raise ContractError(f"scene_id duplicado: {scene['id']}")
        seen.add(scene["id"])
        for obj in scene.get("objects", []):
            if obj["kind"] not in OBJECT_KINDS:
                raise ContractError(f"objeto fora do vocabulario: {obj['kind']}")
        for block in scene.get("blocks", []):
            if block["id"] in {b["id"] for b in scene.get("blocks", [])}:
                continue
    return brief


def validate_scene_plan(scene_plan: dict) -> dict:
    _validate_or_raise(scene_plan, "scene_plan_v1")
    return scene_plan


def validate_sync_plan(sync_plan: dict) -> dict:
    _validate_or_raise(sync_plan, "sync_plan_v1")
    for scene in sync_plan.get("scenes", []):
        prev_end = -1
        for word in scene.get("words", []):
            if word["end_ms"] < word["start_ms"]:
                raise ContractError(f"palavra invertida em {scene['scene_id']}")
            if word["start_ms"] < prev_end:
                raise ContractError(
                    f"palavras sobrepostas em {scene['scene_id']}: {word['text']!r}"
                )
            prev_end = word["end_ms"]
    return sync_plan
