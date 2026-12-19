"""Testes do motor de sincronia por tempos medidos."""

from __future__ import annotations

import pytest

from motionlab.contracts.loaders import ContractError, validate_sync_plan
from motionlab.sync.timeline import align_words, apply_sync_to_plan, build_sync_plan, tokenize

from .factories import measured_words, plan_for_layout, sync_document


def test_tokenize_normalizes_case_and_keeps_accents():
    assert tokenize("A Sincronia ção It's") == ["a", "sincronia", "ção", "it's"]


def test_align_words_preserves_source_text_order_exact_match():
    aligned = align_words("a sincronia medida", "a sincronia medida")
    assert [word for word, _, _ in aligned] == ["a", "sincronia", "medida"]
    assert all(end >= start for _, start, end in aligned)


def test_align_words_reconciles_source_when_recognition_has_extra_or_missing_words():
    source = "o texto fonte manda sempre"
    recognized = "o texto reconhecido manda extra sempre"
    aligned = align_words(source, recognized)
    assert len(aligned) == len(tokenize(source))
    assert [word for word, _, _ in aligned] == tokenize(source)


def test_align_words_delete_keeps_source_word_without_invented_duration():
    aligned = align_words("palavra ausente permanece", "palavra permanece")
    missing = [row for row in aligned if row[0] == "ausente"][0]
    assert missing[1] == missing[2]


def test_build_sync_plan_uses_measured_word_timestamp_for_keyword():
    words = measured_words(["a", "sincronia", "medida", "organiza"])
    brief_scene = {
        "narration": "a sincronia medida organiza",
        "reveals": [{"target": "b0", "keyword": "sincronia", "intent": "emphasize"}],
    }
    scene = build_sync_plan("s01", 2000, words, brief_scene)
    assert scene["reveals"] == [
        {"target": "b0", "at_ms": 300, "keyword": "sincronia", "intent": "emphasize"}
    ]
    validate_sync_plan(sync_document(scene))


def test_build_sync_plan_omits_reveal_when_keyword_has_no_measured_word():
    words = measured_words(["a", "medida"])
    brief_scene = {
        "narration": "a medida",
        "reveals": [{"target": "b0", "keyword": "ausente", "intent": "reveal"}],
    }
    scene = build_sync_plan("s01", 1200, words, brief_scene)
    assert scene["reveals"] == []


def test_build_sync_plan_without_timestamps_creates_no_temporal_fallback():
    brief_scene = {
        "narration": "sem palavras medidas",
        "reveals": [{"target": "b0", "keyword": "sem", "intent": "reveal"}],
    }
    scene = build_sync_plan("s01", 900, [], brief_scene)
    assert scene["words"] == []
    assert scene["cues"] == []
    assert scene["reveals"] == []
    assert scene["duration_ms"] == 900
    validate_sync_plan(sync_document(scene))


def test_build_sync_plan_groups_cues_in_word_order():
    texts = [f"w{index}" for index in range(30)]
    words = measured_words(texts, step_ms=300)
    scene = build_sync_plan("s01", 4000, words, {"narration": " ".join(texts), "reveals": []})
    assert len(scene["cues"]) > 1
    previous_end = -1
    for cue in scene["cues"]:
        assert cue["start_ms"] >= previous_end
        assert cue["end_ms"] >= cue["start_ms"]
        previous_end = cue["end_ms"]
    flattened = [word_id for cue in scene["cues"] for word_id in cue["word_ids"]]
    assert flattened == list(range(30))


def test_build_sync_plan_does_not_estimate_duration_from_word_count():
    words = measured_words(["uma", "palavra"], step_ms=500)
    scene = build_sync_plan("s01", 4321, words, {"narration": "uma palavra", "reveals": []})
    assert scene["duration_ms"] == 4321


def test_apply_sync_to_plan_replaces_duration_and_measured_reveal_time():
    plan = plan_for_layout("cards_row")
    plan["reveals"] = [{"target": "b0", "at_ms": 0, "intent": "reveal"}]
    sync_scene = {
        "scene_id": "s01",
        "duration_ms": 2600,
        "reveals": [{"target": "b0", "at_ms": 1375, "keyword": "sincronia", "intent": "reveal"}],
    }
    updated = apply_sync_to_plan(plan, sync_scene)
    assert updated["duration_ms"] == 2600
    assert updated["reveals"][0]["at_ms"] == 1375
    assert plan["duration_ms"] == 4200


def test_validate_sync_plan_rejects_missing_word_timestamps():
    scene = {"scene_id": "s01", "duration_ms": 1000, "words": [{"i": 0, "text": "sem"}]}
    with pytest.raises(ContractError):
        validate_sync_plan(sync_document(scene))


def test_validate_sync_plan_rejects_inconsistent_duration_type():
    scene = {"scene_id": "s01", "duration_ms": "1000", "words": measured_words()}
    with pytest.raises(ContractError, match="esperado integer"):
        validate_sync_plan(sync_document(scene))
