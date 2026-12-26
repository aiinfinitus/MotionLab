"""Carregamento e validacao dos contratos."""

from __future__ import annotations

import json
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterator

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


def _is_word_char(char: str) -> bool:
    return char == "_" or char.isalnum() or unicodedata.category(char).startswith("M")


def canonical_casefold(text: str) -> str:
    """Normaliza para comparação canônica NFC/casefold/NFC."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", text).casefold())


def keyword_literal_spans(keyword: str, narration: str) -> Iterator[tuple[int, int]]:
    """Produz intervalos literais canônicos com fronteiras de palavra."""
    needle = canonical_casefold(keyword)
    haystack = canonical_casefold(narration)
    if not needle:
        return
    position = 0
    while True:
        start = haystack.find(needle, position)
        if start < 0:
            return
        end = start + len(needle)
        before_ok = start == 0 or not _is_word_char(haystack[start - 1])
        after_ok = end == len(haystack) or not _is_word_char(haystack[end])
        if before_ok and after_ok:
            yield start, end
        position = start + 1


def keyword_literal_span(keyword: str, narration: str) -> tuple[int, int] | None:
    """Devolve o primeiro intervalo, na forma canônica, com fronteiras de palavra."""
    return next(keyword_literal_spans(keyword, narration), None)


def keyword_occurs_literally(keyword: str, narration: str) -> bool:
    """Verifica ocorrencia literal canonica com casefold Unicode e fronteiras."""
    return keyword_literal_span(keyword, narration) is not None


_canonical_casefold = canonical_casefold
_keyword_occurs_literally = keyword_occurs_literally


def _revealable_ids(scene: dict, scene_id: str) -> dict[str, str]:
    owners: dict[str, str] = {}
    for category in ("blocks", "steps", "objects"):
        for item in scene.get(category, []):
            item_id = item["id"]
            if item_id in owners:
                raise ContractError(
                    f"id revelavel duplicado em {scene_id}: {item_id} "
                    f"({owners[item_id]} e {category})"
                )
            owners[item_id] = category
    if "stat" in owners:
        raise ContractError(f"id revelavel reservado em {scene_id}: stat")
    return owners


def _validate_scene_elements(scene: dict, scene_id: str) -> set[str]:
    """Valida vocabulario de objetos/variantes e integridade referencial dos IDs."""
    from .vocabulary import OBJECT_KINDS, OBJECT_VARIANTS

    for obj in scene.get("objects", []):
        if obj["kind"] not in OBJECT_KINDS:
            raise ContractError(f"objeto fora do vocabulario: {obj['kind']}")
        if "variant" in obj and obj["variant"] not in OBJECT_VARIANTS:
            raise ContractError(
                f"variante de objeto nao suportada em {scene_id}: {obj['variant']!r}"
            )
    for block in scene.get("blocks", []):
        if "object" in block and block["object"] not in OBJECT_KINDS:
            raise ContractError(f"objeto de bloco fora do vocabulario: {block['object']}")

    revealable = _revealable_ids(scene, scene_id)
    valid_targets = set(revealable)
    if "stat" in scene:
        valid_targets.add("stat")
    for reveal in scene.get("reveals", []):
        target = reveal["target"]
        if target not in valid_targets:
            raise ContractError(f"reveal target inexistente em {scene_id}: {target}")
    return valid_targets


def validate_brief(brief: dict) -> dict:
    """Valida o VisualBrief e o vocabulario fechado. Devolve o brief."""
    _validate_or_raise(brief, "visual_brief_v1")

    from .vocabulary import LANGUAGES, THEMES

    if brief["theme"] not in THEMES:
        raise ContractError(f"tema desconhecido: {brief['theme']}")
    if brief["language"] not in LANGUAGES:
        raise ContractError(f"idioma desconhecido: {brief['language']}")

    seen: set[str] = set()
    for scene in brief["scenes"]:
        scene_id = scene["id"]
        if scene_id in seen:
            raise ContractError(f"scene_id duplicado: {scene_id}")
        seen.add(scene_id)
        _validate_scene_elements(scene, scene_id)
        for reveal in scene.get("reveals", []):
            if not _keyword_occurs_literally(reveal["keyword"], scene["narration"]):
                raise ContractError(f"keyword fora da narracao em {scene_id}: {reveal['keyword']}")
    return brief


def validate_scene_plan(scene_plan: dict) -> dict:
    _validate_or_raise(scene_plan, "scene_plan_v1")
    _validate_scene_elements(scene_plan, scene_plan["scene_id"])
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
        duration_ms = scene["duration_ms"]
        for reveal in scene.get("reveals", []):
            if reveal["at_ms"] > duration_ms:
                raise ContractError(
                    f"reveal fora da duracao em {scene['scene_id']}: "
                    f"{reveal['target']} at_ms={reveal['at_ms']} duration_ms={duration_ms}"
                )
    return sync_plan
