"""Segmentação determinística de cenas para compatibilidade com SyncPlan v1."""

from __future__ import annotations

import copy
import re

from ..contracts.loaders import (
    canonical_casefold,
    keyword_literal_spans,
    keyword_occurs_literally,
    validate_brief,
)

MAX_SYNC_WORDS_PER_SCENE = 400
MAX_SCENE_NARRATION_CHARS = 900


class SyncSegmentationError(ValueError):
    """Narração não representável sem descartar ou reescrever conteúdo."""


def whitespace_word_count(text: str) -> int:
    return len(text.split())


def _token_index_at(ranges: list[tuple[int, int]], position: int) -> int | None:
    for index, (start, end) in enumerate(ranges):
        if start <= position < end:
            return index
    return None


def _forbidden_keyword_boundaries(text: str, keywords: list[str]) -> set[int]:
    canonical_text = canonical_casefold(text)
    matches = list(re.finditer(r"\S+", canonical_text))
    ranges = [(match.start(), match.end()) for match in matches]

    forbidden: set[int] = set()
    for keyword in keywords:
        for span_start, span_end in keyword_literal_spans(keyword, canonical_text):
            first = _token_index_at(ranges, span_start)
            last = _token_index_at(ranges, span_end - 1)
            if first is None or last is None:
                continue
            forbidden.update(range(first + 1, last + 1))
    return forbidden


def split_narration_for_sync(
    narration: str,
    *,
    max_words: int = MAX_SYNC_WORDS_PER_SCENE,
    max_chars: int = MAX_SCENE_NARRATION_CHARS,
    protected_keywords: list[str] | None = None,
) -> list[str]:
    stripped = narration.strip()
    matches = list(re.finditer(r"\S+", stripped))
    words = [match.group(0) for match in matches]
    if not words:
        return []
    if any(len(word) > max_chars for word in words):
        raise SyncSegmentationError("narracao contem palavra que excede o limite contratual de cena")

    forbidden = _forbidden_keyword_boundaries(stripped, protected_keywords or [])

    def joined_length(start: int, end: int) -> int:
        return matches[end - 1].end() - matches[start].start()

    def boundary_allowed(end: int) -> bool:
        return end == len(words) or end not in forbidden

    parts: list[str] = []
    start = 0
    while start < len(words):
        hard_end = min(len(words), start + max_words)
        end = hard_end
        while end > start and (not boundary_allowed(end) or joined_length(start, end) > max_chars):
            end -= 1
        if end == start:
            forward = start + 1
            while forward <= hard_end:
                if boundary_allowed(forward) and joined_length(start, forward) <= max_chars:
                    end = forward
                    break
                forward += 1
        if end == start:
            raise SyncSegmentationError(
                "narracao nao pode ser segmentada sem separar uma keyword literal protegida"
            )
        parts.append(stripped[matches[start].start():matches[end - 1].end()])
        start = end
    return parts


def make_sync_compatible_brief(brief: dict) -> dict:
    """Devolve um brief equivalente com narrações dentro da cardinalidade de sync."""
    candidate = copy.deepcopy(brief)
    scenes: list[dict] = []
    for scene in candidate.get("scenes", []):
        parts = split_narration_for_sync(
            scene.get("narration", ""),
            protected_keywords=[reveal.get("keyword", "") for reveal in scene.get("reveals", [])],
        )
        if len(parts) <= 1:
            scenes.append(scene)
            continue
        assigned_reveals: list[list[dict]] = [[] for _part in parts]
        for reveal in scene.get("reveals", []):
            for part_index, part in enumerate(parts):
                if keyword_occurs_literally(reveal.get("keyword", ""), part):
                    assigned_reveals[part_index].append(copy.deepcopy(reveal))
                    break
            else:
                raise SyncSegmentationError(
                    "keyword de reveal nao permanece representada em uma unica cena segmentada"
                )
        for part_index, part in enumerate(parts):
            derived = copy.deepcopy(scene)
            derived["narration"] = part
            if assigned_reveals[part_index]:
                derived["reveals"] = assigned_reveals[part_index]
            else:
                derived.pop("reveals", None)
            scenes.append(derived)
    candidate["scenes"] = scenes
    if len(scenes) != len(brief.get("scenes", [])):
        for index, scene in enumerate(candidate["scenes"], start=1):
            scene["id"] = f"s{index:02d}"
    return validate_brief(candidate)
