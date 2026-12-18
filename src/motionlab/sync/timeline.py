"""Motor de sincronia: liga a fala medida aos elementos visuais.

Principio: o tempo vem da medicao (timestamps do TTS ou alinhamento forcado
local). O texto-fonte manda; transcricao nunca substitui a narração.
"""

from __future__ import annotations

import difflib
import re
from typing import Iterable

WORD_RE = re.compile(r"[\wÀ-ÿ']+")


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


def build_sync_plan(scene_id: str, duration_ms: int,
                    words: Iterable[dict],
                    brief_scene: dict) -> dict:
    """Monta o SyncPlan de uma cena a partir de palavras medidas."""
    word_list = list(words)
    narration = brief_scene.get("narration", "").lower()
    reveals = []
    for reveal in brief_scene.get("reveals", []):
        keyword = reveal.get("keyword", "").lower()
        at_ms = None
        for word in word_list:
            if keyword and keyword in word["text"].lower():
                at_ms = word["start_ms"]
                break
        if at_ms is None:
            continue
        reveals.append({
            "target": reveal["target"],
            "at_ms": int(at_ms),
            "keyword": reveal.get("keyword", ""),
            "intent": reveal.get("intent", "reveal"),
        })

    cues = []
    if word_list:
        current = []
        for word in word_list:
            current.append(word)
            if len(" ".join(w["text"] for w in current)) >= 42:
                cues.append({
                    "text": " ".join(w["text"] for w in current),
                    "start_ms": current[0]["start_ms"],
                    "end_ms": current[-1]["end_ms"],
                    "word_ids": [w["i"] for w in current],
                })
                current = []
        if current:
            cues.append({
                "text": " ".join(w["text"] for w in current),
                "start_ms": current[0]["start_ms"],
                "end_ms": current[-1]["end_ms"],
                "word_ids": [w["i"] for w in current],
            })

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
