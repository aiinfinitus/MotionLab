"""Adaptador de regras: o diretor sem IA.

Divide o texto em cenas, escolhe layout por heuristica, extrai blocos,
estatisticas, passos e palavras-chave, e sugere objetos procedurais pelo
dicionario de vocabulario. E o piso do sistema: sempre disponivel, offline.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata
from typing import Any

from ..contracts.vocabulary import KEYWORD_TO_OBJECT, STOPWORDS
from .prompts import SYSTEM  #Mantido por simetria com os adaptadores IA.

_PARAGRAPH = re.compile(r"\n\s*\n")
_NUMBER = re.compile(r"(\d[\d.,]*\s*(?:%|x|milh[õo]es|millones|billion|million|k|m)?)")
_HORIZONTAL_WS = r"[ \t\u00a0]*"
_LINE_SPAN = re.compile(r"[^\r\n]*(?:\r\n|\n|$)")
_STEP_TOKEN = (
    r"(?:\d+[.)](?=\s|$)|primeiro\b|segundo\b|terceiro\b|quarto\b|quinto\b|"
    r"first\b|second\b|third\b|step\s*\d+\b)"
)
_STEP_LINE_START = re.compile(rf"^{_HORIZONTAL_WS}{_STEP_TOKEN}", re.IGNORECASE)
_STEP = _STEP_LINE_START
_COMPARE = re.compile(r"\b(vs\.?|versus|comparando|comparacao|comparação|"
                       r"against|diferenca|diferença)\b", re.IGNORECASE)
_QUOTE = re.compile(r"[\"“”«»']\s*\w+.*[\"“”«»']")
_ENUM = re.compile(r"[,;]|\be\b\s", re.IGNORECASE)
_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?])\s+")
_NUMERIC_STEP_LINE = re.compile(rf"^{_HORIZONTAL_WS}\d+[.)](?=\s|$)", re.MULTILINE)
_MAX_SCENE_NARRATION_CHARS = 900
_MAX_SCENE_WHITESPACE_WORDS = 400
_MAX_PROCESS_STEPS = 6


@dataclass(frozen=True)
class _StepSpan:
    """Intervalo fisico de uma etapa processual no texto-fonte."""

    start: int
    marker_end: int
    content_start: int
    end: int


class DirectorInputError(ValueError):
    """Entrada não representável integralmente nos limites contratuais vigentes."""


def _whitespace_word_count(text: str) -> int:
    return len(text.split())


def _is_process_text(text: str) -> bool:
    return bool(_STEP.match(text)) or len(_NUMERIC_STEP_LINE.findall(text)) >= 2


def _find_step_spans(text: str) -> list[_StepSpan]:
    """Identifica fronteiras fisicas de etapas linha a linha sem atravessar quebras de linha."""
    markers: list[tuple[int, int]] = []
    for line_match in _LINE_SPAN.finditer(text):
        if line_match.start() == line_match.end():
            break
        line_start = line_match.start()
        line_body = line_match.group(0).rstrip("\r\n")
        marker_match = _STEP_LINE_START.match(line_body)
        if marker_match:
            markers.append((line_start, line_start + marker_match.end()))
    if not markers:
        return []
    spans: list[_StepSpan] = []
    for index, (start, marker_end) in enumerate(markers):
        end = markers[index + 1][0] if index + 1 < len(markers) else len(text)
        content_start = marker_end
        while content_start < end and text[content_start].isspace():
            content_start += 1
        spans.append(
            _StepSpan(
                start=start,
                marker_end=marker_end,
                content_start=content_start,
                end=end,
            )
        )
    return spans


def _step_span_content(text: str, span: _StepSpan) -> str:
    return text[span.content_start : span.end].strip(" .;:-\r\n")


def _has_empty_step_span(text: str) -> bool:
    """Detecta qualquer etapa processual sem conteudo semantico representavel."""
    spans = _find_step_spans(text)
    return bool(spans) and any(not _step_span_content(text, span) for span in spans)


def _is_isolated_step_marker(text: str) -> bool:
    """Detecta cena contendo apenas marcador(es) processual(is) sem conteudo semantico."""
    stripped = text.strip()
    spans = _find_step_spans(stripped)
    if not spans or spans[0].start != 0:
        return False
    return all(not _step_span_content(stripped, span) for span in spans)


def _fits_scene_constraints(text: str) -> bool:
    return len(text) <= _MAX_SCENE_NARRATION_CHARS and _whitespace_word_count(text) <= _MAX_SCENE_WHITESPACE_WORDS


def _split_long_unit(text: str) -> list[str]:
    tokens = re.findall(r"\S+", text.strip())
    if not tokens:
        return []
    if any(len(token) > _MAX_SCENE_NARRATION_CHARS for token in tokens):
        raise DirectorInputError(
            "roteiro nao representavel: palavra excede o limite maximo de narracao por cena"
        )
    pieces: list[str] = []
    current: list[str] = []
    current_len = 0
    for token in tokens:
        added_len = len(token) + (1 if current else 0)
        if current and (
            current_len + added_len > _MAX_SCENE_NARRATION_CHARS
            or len(current) >= _MAX_SCENE_WHITESPACE_WORDS
        ):
            pieces.append(" ".join(current))
            current = []
            current_len = 0
            added_len = len(token)
        current.append(token)
        current_len += added_len
    if current:
        pieces.append(" ".join(current))
    return pieces


def _split_process_cardinality(chunk: str) -> list[str]:
    spans = _find_step_spans(chunk)
    if len(spans) <= _MAX_PROCESS_STEPS:
        return [chunk]
    pieces: list[str] = []
    prefix = chunk[: spans[0].start].strip()
    for start_index in range(0, len(spans), _MAX_PROCESS_STEPS):
        end_index = start_index + _MAX_PROCESS_STEPS
        start = spans[start_index].start
        end = spans[end_index].start if end_index < len(spans) else len(chunk)
        piece = chunk[start:end].strip()
        if start_index == 0 and prefix:
            piece = f"{prefix}\n{piece}".strip()
        if piece:
            pieces.append(piece)
    return pieces


def _split_process_steps(chunk: str) -> list[str]:
    """Divide um chunk processual extenso nas fronteiras legitimas de etapa."""
    spans = _find_step_spans(chunk)
    if not spans:
        return [chunk]
    prefix = chunk[: spans[0].start].strip()
    if len(spans) == 1 and not prefix:
        return [chunk]
    pieces: list[str] = []
    if prefix:
        pieces.append(prefix)
    for span in spans:
        piece = chunk[span.start : span.end].strip()
        if piece:
            pieces.append(piece)
    return pieces or [chunk]


def _split_sentences_preserving_step_markers(chunk: str) -> list[str]:
    """Divide frases preservando literalmente marcador e separador original da etapa."""
    stripped = chunk.strip()
    if not stripped:
        return []
    spans = _find_step_spans(stripped)
    if spans and spans[0].start == 0:
        if len(spans) > 1:
            return _split_process_steps(stripped)
        span = spans[0]
        prefix = stripped[: span.content_start]
        body = stripped[span.content_start :]
    else:
        prefix = ""
        body = stripped
    if not body:
        return [stripped]
    parts = [s.strip() for s in _SENTENCE_BOUNDARY.split(body) if s.strip()]
    if not parts:
        return [stripped]
    if prefix:
        parts[0] = f"{prefix}{parts[0]}"
    return parts


def _split_chunk_to_fit(chunk: str) -> list[str]:
    if _fits_scene_constraints(chunk) and len(_find_step_spans(chunk)) <= _MAX_PROCESS_STEPS:
        return [chunk]
    process_parts = _split_process_cardinality(chunk)
    if len(process_parts) > 1:
        return [piece for part in process_parts for piece in _split_chunk_to_fit(part)]
    if _fits_scene_constraints(chunk):
        return [chunk]
    step_parts = _split_process_steps(chunk)
    if len(step_parts) > 1:
        return [piece for part in step_parts for piece in _split_chunk_to_fit(part)]
    sentences = _split_sentences_preserving_step_markers(chunk)
    if len(sentences) > 1:
        return [piece for sentence in sentences for piece in _split_chunk_to_fit(sentence)]
    if _STEP_LINE_START.match(chunk.strip()):
        tokens = re.findall(r"\S+", chunk.strip())
        if any(len(token) > _MAX_SCENE_NARRATION_CHARS for token in tokens):
            raise DirectorInputError(
                "roteiro nao representavel: palavra excede o limite maximo de narracao por cena"
            )
        raise DirectorInputError("roteiro contem etapa numerada sem conteudo representavel")
    return _split_long_unit(chunk)


def _join_units_preserving_step_boundaries(units: list[str]) -> str:
    joined = units[0]
    for unit in units[1:]:
        joined += ("\n" if _STEP_LINE_START.match(unit) else " ") + unit
    return joined


def _partition_units(units: list[str], max_scenes: int) -> list[str]:
    count = len(units)
    if count <= max_scenes:
        return units
    unit_step_counts = [len(_find_step_spans(unit)) for unit in units]
    unit_has_steps = [count > 0 for count in unit_step_counts]

    def step_flags_homogeneous(start: int, end: int) -> bool:
        return all(flag == unit_has_steps[start] for flag in unit_has_steps[start:end])

    compacted_tail = _join_units_preserving_step_boundaries(units[max_scenes - 1:])
    if (
        _fits_scene_constraints(compacted_tail)
        and len(_find_step_spans(compacted_tail)) <= _MAX_PROCESS_STEPS
        and step_flags_homogeneous(max_scenes - 1, count)
    ):
        return units[: max_scenes - 1] + [compacted_tail]

    prefix_chars = [0]
    prefix_words = [0]
    prefix_steps = [0]
    for unit, step_count in zip(units, unit_step_counts):
        prefix_chars.append(prefix_chars[-1] + len(unit))
        prefix_words.append(prefix_words[-1] + _whitespace_word_count(unit))
        prefix_steps.append(prefix_steps[-1] + step_count)

    def group_valid(start: int, end: int) -> bool:
        chars = prefix_chars[end] - prefix_chars[start] + (end - start - 1)
        words = prefix_words[end] - prefix_words[start]
        steps = prefix_steps[end] - prefix_steps[start]
        return (
            chars <= _MAX_SCENE_NARRATION_CHARS
            and words <= _MAX_SCENE_WHITESPACE_WORDS
            and steps <= _MAX_PROCESS_STEPS
            and step_flags_homogeneous(start, end)
        )

    max_end = [0] * count
    end = 1
    for start in range(count):
        end = max(end, start + 1)
        while end <= count and group_valid(start, end):
            end += 1
        max_end[start] = end - 1

    reachable = [False] * (count + 1)
    reachable[0] = True
    layers = [reachable]
    for _group in range(1, max_scenes + 1):
        diff = [0] * (count + 2)
        for position, is_reachable in enumerate(reachable[:-1]):
            if not is_reachable:
                continue
            low = position + 1
            high = max_end[position]
            if high < low:
                continue
            diff[low] += 1
            diff[high + 1] -= 1
        current = 0
        next_reachable = [False] * (count + 1)
        for position in range(1, count + 1):
            current += diff[position]
            next_reachable[position] = current > 0
        layers.append(next_reachable)
        reachable = next_reachable

    if not layers[max_scenes][count]:
        raise DirectorInputError(
            "roteiro nao representavel: conteudo excede a capacidade conjunta de cenas, narracao ou palavras"
        )

    ranges: list[tuple[int, int]] = []
    end = count
    for group in range(max_scenes, 0, -1):
        starts = [
            position
            for position in range(group - 1, end)
            if layers[group - 1][position] and position < end <= max_end[position]
        ]
        if not starts:
            raise DirectorInputError(
                "roteiro nao representavel: conteudo excede a capacidade conjunta de cenas, narracao ou palavras"
            )
        target_chars = prefix_chars[count] * (group - 1) / max_scenes
        start = min(starts, key=lambda position: (abs(prefix_chars[position] - target_chars), position))
        ranges.append((start, end))
        end = start
    ranges.reverse()
    return [_join_units_preserving_step_boundaries(units[start:end]) for start, end in ranges]


def _split_scenes(text: str, max_scenes: int = 8) -> list[str]:
    stripped = text.strip()
    if not stripped:
        return []
    if len(re.sub(r"\s+", "", stripped)) > max_scenes * _MAX_SCENE_NARRATION_CHARS:
        raise DirectorInputError(
            "roteiro nao representavel: conteudo excede a capacidade maxima de narracao das cenas"
        )
    if _whitespace_word_count(stripped) > max_scenes * _MAX_SCENE_WHITESPACE_WORDS:
        raise DirectorInputError(
            "roteiro nao representavel: conteudo excede a capacidade maxima de palavras sincronizaveis"
        )
    chunks = [c.strip() for c in _PARAGRAPH.split(stripped) if c.strip()]
    if len(chunks) <= 1 and not _is_process_text(stripped):
        if _find_step_spans(stripped):
            chunks = _split_process_steps(stripped)
        else:
            chunks = _split_sentences_preserving_step_markers(stripped)
    units = [piece for chunk in chunks for piece in _split_chunk_to_fit(chunk)]
    return _partition_units(units, max_scenes)


def _is_keyword_char(char: str) -> bool:
    return (
        char == "%"
        or char == "_"
        or char.isalnum()
        or unicodedata.category(char).startswith("M")
    )


def _scan_keyword_words(text: str) -> list[str]:
    words: list[str] = []
    start: int | None = None
    for index, char in enumerate(text):
        if _is_keyword_char(char):
            if start is None:
                start = index
        elif start is not None:
            words.append(text[start:index])
            start = None
    if start is not None:
        words.append(text[start:])
    return words


def _keywords(text: str, language: str, limit: int = 3) -> list[str]:
    stop = STOPWORDS.get(language, frozenset())
    words = _scan_keyword_words(text.lower())
    ranked: list[tuple[int, str]] = []
    for surface in words:
        word = unicodedata.normalize("NFC", surface)
        if word in stop or len(word) < 4 or len(word) > 40:
            continue
        ranked.append((len(word), word))
    ranked.sort(reverse=True)
    out: list[str] = []
    for _, word in ranked:
        if word not in out:
            out.append(word)
        if len(out) >= limit:
            break
    return out


def _pick_layout(text: str, index: int, allow_first_process: bool = False) -> str:
    if index == 0 and not (allow_first_process and _is_process_text(text)):
        return "title"
    if _COMPARE.search(text):
        return "comparison"
    if _is_process_text(text):
        return "process"
    if _QUOTE.search(text):
        return "quote"
    numbers = _NUMBER.findall(text)
    if numbers and len(numbers[0].strip()) <= 12:
        return "big_stat"
    return "cards_row"


def _title_meta_from(part: str) -> tuple[str, str]:
    title = part[:60]
    words = title.split()
    meta = ""
    if len(words) > 5:
        meta = " ".join(words[-3:])[:60]
        title = " ".join(words[:-3])[:60]
    return title, meta


def _blocks_from(text: str, language: str, limit: int = 4) -> list[dict]:
    parts = [p.strip(" .;:-\n") for p in _ENUM.split(text) if p.strip(" .;:-\n")]
    if len(parts) < 2:
        parts = [text.strip(" .;:-\n")]
    blocks = []
    for i, part in enumerate(parts[:limit]):
        title, meta = _title_meta_from(part)
        blocks.append({
            "id": f"b{i}",
            "title": title,
            "meta": meta,
            "index": f"{i + 1:02d}",
        })
    return blocks


def _step_parts_from(text: str) -> list[str]:
    spans = _find_step_spans(text)
    if spans:
        parts = []
        for span in spans:
            part = _step_span_content(text, span)
            if not part:
                raise DirectorInputError("roteiro contem etapa numerada sem conteudo representavel")
            parts.append(part)
        return parts
    parts = [p.strip(" .;:-\r\n") for p in _ENUM.split(text) if p.strip(" .;:-\r\n")]
    return parts or [text.strip(" .;:-\r\n")]


def _steps_from(text: str, language: str, limit: int = _MAX_PROCESS_STEPS) -> list[dict]:
    parts = _step_parts_from(text)
    if len(parts) > limit:
        raise DirectorInputError("roteiro contem mais etapas processuais do que o contrato representa por cena")
    steps = []
    for i, part in enumerate(parts):
        title, meta = _title_meta_from(part)
        steps.append({
            "id": f"p{i}",
            "title": title,
            "meta": meta,
        })
    return steps


def _comparison_blocks_from(text: str, language: str) -> list[dict]:
    """Extrai dois lados nao vazios para cenas comparison sem paineis vazios."""
    match = _COMPARE.search(text)
    if match:
        left = text[: match.start()].strip(" .;:-\n\r,")
        right = text[match.end():].strip(" .;:-\n\r,")
        if left and right:
            blocks = []
            for i, side in enumerate((left, right)):
                title, meta = _title_meta_from(side)
                blocks.append({
                    "id": f"b{i}",
                    "title": title,
                    "meta": meta,
                    "index": f"{i + 1:02d}",
                })
            return blocks
    return _blocks_from(text, language, limit=2)


def _objects_for(text: str, language: str, limit: int = 2) -> list[dict]:
    words = set(re.findall(r"[\wÀ-ÿ]+", text.lower()))
    found: list[str] = []
    for key, kind in KEYWORD_TO_OBJECT.items():
        if key in words and kind not in found:
            found.append(kind)
        if len(found) >= limit:
            break
    return [{"id": f"o{i}", "kind": kind, "variant": "default"}
            for i, kind in enumerate(found)]


def _stat_from(text: str) -> dict | None:
    match = _NUMBER.search(text)
    if not match:
        return None
    value = match.group(1).strip()
    if len(value) > 12:
        return None
    rest = (text[: match.start()] + text[match.end():]).strip(" .,-")
    label = rest[:70] or "destaque"
    return {"value": value, "label": label}


def plan_with_rules(text: str, language: str = "pt-BR",
                    theme: str = "editorial-forest",
                    fmt: str = "16:9",
                    title: str | None = None) -> dict:
    """Produz um VisualBrief a partir do texto, sem IA."""
    scenes_text = _split_scenes(text)
    scenes: list[dict[str, Any]] = []
    process_only = bool(scenes_text) and all(_is_process_text(chunk) for chunk in scenes_text)

    for i, chunk in enumerate(scenes_text):
        if _is_isolated_step_marker(chunk) or _has_empty_step_span(chunk):
            raise DirectorInputError("roteiro contem etapa numerada sem conteudo representavel")
        layout = _pick_layout(chunk, i, allow_first_process=process_only)
        scene: dict[str, Any] = {
            "id": f"s{i + 1:02d}",
            "layout": layout,
            "narration": chunk,
        }
        if i == 0 and layout == "title":
            scene["headline"] = (title or chunk.split(".")[0])[:90]
            scene["subhead"] = " ".join(chunk.split()[1:9])[:140]
        elif layout == "big_stat":
            stat = _stat_from(chunk)
            if stat:
                scene["stat"] = stat
            scene["headline"] = chunk.split(".")[0][:90]
        elif layout == "cards_row":
            scene["blocks"] = _blocks_from(chunk, language)
            scene["headline"] = chunk.split(".")[0][:90]
        elif layout == "comparison":
            scene["blocks"] = _comparison_blocks_from(chunk, language)
            scene["headline"] = chunk.split(".")[0][:90]
        elif layout == "process":
            scene["steps"] = _steps_from(chunk, language)
            headline_source = scene["steps"][0]["title"] if scene["steps"] else chunk.split(".")[0]
            scene["headline"] = headline_source[:90]
        elif layout == "quote":
            scene["headline"] = chunk.strip("\"“”«» ' ")[:90]
        else:
            scene["headline"] = chunk.split(".")[0][:90]

        objects = _objects_for(chunk, language)
        if objects:
            scene["objects"] = objects

        # revela por palavra-chave: liga o primeiro bloco/objeto a uma
        # palavra que realmente aparece na fala
        scene_keywords = _keywords(scene["narration"], language, limit=2)
        reveals = []
        targets = [b["id"] for b in scene.get("blocks", [])]
        targets += [s["id"] for s in scene.get("steps", [])]
        targets += [o["id"] for o in scene.get("objects", [])]
        if "stat" in scene:
            targets.append("stat")
        for idx, target in enumerate(targets[:4]):
            if not scene_keywords:
                break
            keyword = scene_keywords[idx % len(scene_keywords)]
            reveals.append({
                "target": target,
                "keyword": keyword,
                "intent": "emphasize" if idx == 0 else "reveal",
            })
        if reveals:
            scene["reveals"] = reveals

        scenes.append(scene)

    brief = {
        "version": "1",
        "language": language,
        "theme": theme,
        "format": fmt,
        "title": (title or text.strip().split("\n")[0])[:120],
        "scenes": scenes,
    }
    return brief
