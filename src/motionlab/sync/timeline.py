"""Motor de sincronia: liga a fala medida aos elementos visuais.

Principio: o tempo vem da medicao (timestamps do TTS ou alinhamento forcado
local). O texto-fonte manda; transcricao nunca substitui a narração.
"""

from __future__ import annotations

import difflib
import re
from typing import Iterable

from ..contracts.loaders import canonical_casefold, keyword_literal_spans, keyword_occurs_literally

WORD_RE = re.compile(r"[\wÀ-ÿ']+")
MAX_SYNC_WORDS_PER_SCENE = 400
MAX_MEASURED_WORD_CHARS = 80


class SyncPlanInputError(ValueError):
    """Entrada medida não representável em um único SyncPlan de cena válido."""


def tokenize(text: str) -> list[str]:
    return WORD_RE.findall(text.lower())


def align_words(source: str, recognized: str) -> list[tuple[str, float, float]]:
    """Alinha palavras do texto-fonte com os tempos do audio reconhecido.

    Devolve [(palavra_do_fonte, inicio_s, fim_s)]. O texto-fonte e a
    autoridade: palavras nao reconhecidas ficam sem tempo (None vira 0).
    """
    src = tokenize(source)
    rec = tokenize(recognized)
    matcher = difflib.SequenceMatcher(a=src, b=rec, autojunk=False)
    out: list[tuple[str, float, float]] = []
    cursor = 0.0
    step = 0.32  # duracao estimada por palavra quando o ASR nao traz tempo
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            count = i2 - i1
            span = (j2 - j1) or 1
            for k in range(count):
                out.append((src[i1 + k], cursor, cursor + step * span / count))
                cursor += step * span / count
        elif tag in ("replace", "insert"):
            for k in range(i2 - i1):
                out.append((src[i1 + k], cursor, cursor + step))
                cursor += step
        # 'delete' mantem a palavra do fonte sem tempo (fala pode ter pulado)
        elif tag == "delete":
            for k in range(i2 - i1):
                out.append((src[i1 + k], cursor, cursor))
    return out


def _canonical_narration_tokens(narration: str) -> tuple[list[str], list[tuple[int, int]]]:
    canonical_narration = canonical_casefold(narration)
    matches = list(re.finditer(r"\S+", canonical_narration))
    return [match.group(0) for match in matches], [(match.start(), match.end()) for match in matches]


def _token_index_at(ranges: list[tuple[int, int]], position: int) -> int | None:
    for index, (start, end) in enumerate(ranges):
        if start <= position < end:
            return index
    return None


def _measured_keyword_match_index(keyword: str, narration: str, word_list: list[dict]) -> int | None:
    if not keyword_occurs_literally(keyword, narration):
        return None
    narration_tokens, ranges = _canonical_narration_tokens(narration)
    measured_tokens = [canonical_casefold(str(word["text"])) for word in word_list]
    if measured_tokens != narration_tokens:
        return None
    canonical_narration = canonical_casefold(narration)
    for span_start, span_end in keyword_literal_spans(keyword, canonical_narration):
        first = _token_index_at(ranges, span_start)
        last = _token_index_at(ranges, span_end - 1)
        if first is not None and last is not None and first <= last:
            return first
    return None


def build_sync_plan(scene_id: str, duration_ms: int,
                    words: Iterable[dict],
                    brief_scene: dict) -> dict:
    """Monta o SyncPlan de uma cena a partir de palavras medidas."""
    word_list = list(words)
    if len(word_list) > MAX_SYNC_WORDS_PER_SCENE:
        raise SyncPlanInputError(
            "cena excede a cardinalidade maxima de palavras do SyncPlan; segmente a narracao antes da medicao"
        )
    if any(len(word["text"]) > MAX_MEASURED_WORD_CHARS for word in word_list):
        raise SyncPlanInputError("palavra medida excede o limite contratual de 80 caracteres")
    narration = brief_scene.get("narration", "")
    reveals = []
    for reveal in brief_scene.get("reveals", []):
        keyword = reveal.get("keyword", "")
        match_index = _measured_keyword_match_index(keyword, narration, word_list)
        if match_index is None:
            continue
        reveals.append({
            "target": reveal["target"],
            "at_ms": int(word_list[match_index]["start_ms"]),
            "keyword": keyword,
            "intent": reveal.get("intent", "reveal"),
        })

    def group_cues(target_len: int) -> list[list[dict]]:
        groups: list[list[dict]] = []
        current: list[dict] = []
        current_text_len = 0
        for word in word_list:
            word_len = len(word["text"])
            added_len = word_len + (1 if current else 0)
            if current and current_text_len + added_len > 120:
                groups.append(current)
                current = []
                current_text_len = 0
                added_len = word_len
            current.append(word)
            current_text_len += added_len
            if current_text_len >= target_len:
                groups.append(current)
                current = []
                current_text_len = 0
        if current:
            groups.append(current)
        return groups

    def cue_cardinality_valid(groups: list[list[dict]]) -> bool:
        return len(groups) <= 120 and all(len(group) <= 40 for group in groups)

    cue_groups = group_cues(42) if word_list else []
    if word_list and not cue_cardinality_valid(cue_groups):
        cue_groups = group_cues(120)
    if word_list and not cue_cardinality_valid(cue_groups):
        raise SyncPlanInputError(
            "agrupamento de cues excede a cardinalidade contratual; segmente a narracao antes da medicao"
        )
    cues = [
        {
            "text": " ".join(w["text"] for w in group),
            "start_ms": group[0]["start_ms"],
            "end_ms": group[-1]["end_ms"],
            "word_ids": [w["i"] for w in group],
        }
        for group in cue_groups
    ]

    return {
        "scene_id": scene_id,
        "duration_ms": int(duration_ms),
        "words": word_list,
        "cues": cues,
        "reveals": reveals,
    }


def apply_sync_to_plan(scene_plan: dict, sync_scene: dict) -> dict:
    """Joga os tempos medidos dentro do ScenePlan (reveals com at_ms real)."""
    plan = dict(scene_plan)
    reveals = []
    known = {r["target"]: r for r in sync_scene.get("reveals", [])}
    for reveal in plan.get("reveals", []):
        measured = known.get(reveal["target"])
        if measured:
            reveals.append({**reveal, "at_ms": measured["at_ms"]})
        else:
            reveals.append(reveal)
    if reveals:
        plan["reveals"] = reveals
    plan["duration_ms"] = sync_scene.get("duration_ms", plan["duration_ms"])
    return plan
