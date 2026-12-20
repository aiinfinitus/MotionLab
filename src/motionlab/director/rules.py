"""Adaptador de regras: o diretor sem IA.

Divide o texto em cenas, escolhe layout por heuristica, extrai blocos,
estatisticas, passos e palavras-chave, e sugere objetos procedurais pelo
dicionario de vocabulario. E o piso do sistema: sempre disponivel, offline.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from ..contracts.vocabulary import KEYWORD_TO_OBJECT, STOPWORDS
from .prompts import SYSTEM  #Mantido por simetria com os adaptadores IA.

_PARAGRAPH = re.compile(r"\n\s*\n")
_NUMBER = re.compile(r"(\d[\d.,]*\s*(?:%|x|milh[õo]es|millones|billion|million|k|m)?)")
_STEP = re.compile(r"^\s*(\d+[.)]|primeiro\b|segundo\b|terceiro\b|quarto\b|quinto\b|"
                   r"first\b|second\b|third\b|step\s*\d)", re.IGNORECASE)
_COMPARE = re.compile(r"\b(vs\.?|versus|comparando|comparacao|comparação|"
                       r"against|diferenca|diferença)\b", re.IGNORECASE)
_QUOTE = re.compile(r"[\"“”«»']\s*\w+.*[\"“”«»']")
_ENUM = re.compile(r"[,;]|\be\b\s", re.IGNORECASE)


def _split_scenes(text: str, max_scenes: int = 8) -> list[str]:
    chunks = [c.strip() for c in _PARAGRAPH.split(text.strip()) if c.strip()]
    if len(chunks) <= 1:
        sentences = re.split(r"(?<=[.!?])\s+", text.strip())
        chunks = [s.strip() for s in sentences if s.strip()]
    if len(chunks) > max_scenes:
        # junta as excedentes na ultima para nao perder conteudo
        head = chunks[: max_scenes - 1]
        head.append(" ".join(chunks[max_scenes - 1:]))
        chunks = head
    return chunks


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


def _pick_layout(text: str, index: int) -> str:
    if index == 0:
        return "title"
    if _COMPARE.search(text):
        return "comparison"
    if _STEP.match(text) or len(re.findall(r"^\s*\d+[.)]", text, re.MULTILINE)) >= 2:
        return "process"
    if _QUOTE.search(text):
        return "quote"
    numbers = _NUMBER.findall(text)
    if numbers and len(numbers[0].strip()) <= 12:
        return "big_stat"
    return "cards_row"


def _blocks_from(text: str, language: str, limit: int = 4) -> list[dict]:
    parts = [p.strip(" .;:-\n") for p in _ENUM.split(text) if p.strip(" .;:-\n")]
    if len(parts) < 2:
        parts = [text.strip(" .;:-\n")]
    blocks = []
    for i, part in enumerate(parts[:limit]):
        title = part[:60]
        words = title.split()
        meta = ""
        if len(words) > 5:
            meta = " ".join(words[-3:])[:60]
            title = " ".join(words[:-3])[:60]
        blocks.append({
            "id": f"b{i}",
            "title": title,
            "meta": meta,
            "index": f"{i + 1:02d}",
        })
    return blocks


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

    for i, chunk in enumerate(scenes_text):
        layout = _pick_layout(chunk, i)
        scene: dict[str, Any] = {
            "id": f"s{i + 1:02d}",
            "layout": layout,
            "narration": chunk[:900],
        }
        if i == 0:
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
        elif layout == "process":
            scene["steps"] = _blocks_from(chunk, language)
            scene["headline"] = chunk.split(".")[0][:90]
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
