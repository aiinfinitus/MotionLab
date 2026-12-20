"""Testes do motor de sincronia por tempos medidos."""

from __future__ import annotations

import pytest

from motionlab.contracts.loaders import ContractError, validate_brief, validate_sync_plan
from motionlab.sync.segmentation import make_sync_compatible_brief
from motionlab.sync.timeline import (
    SyncPlanInputError,
    align_words,
    apply_sync_to_plan,
    build_sync_plan,
    tokenize,
)

from .factories import measured_words, minimal_brief, plan_for_layout, sync_document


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


def test_build_sync_plan_does_not_use_substring_inside_longer_measured_word():
    words = measured_words(["medidas", "medida", "organiza"])
    brief_scene = {
        "narration": "medidas medida organiza",
        "reveals": [{"target": "b0", "keyword": "medida", "intent": "reveal"}],
    }
    scene = build_sync_plan("s01", 1200, words, brief_scene)
    assert scene["reveals"][0]["at_ms"] == 300


def test_build_sync_plan_applies_unicode_casefold_and_canonical_equivalence():
    words = measured_words(["a", "strasse", "medida", "organiza"])
    brief_scene = {
        "narration": "a strasse medida organiza",
        "reveals": [{"target": "b0", "keyword": "straße", "intent": "reveal"}],
    }
    scene = build_sync_plan("s01", 2000, words, brief_scene)
    assert scene["reveals"][0]["at_ms"] == 300

    nfd_word = "ac\u0327a\u0303o"
    words = measured_words(["a", nfd_word, "medida"])
    brief_scene = {
        "narration": "a ação medida",
        "reveals": [{"target": "b0", "keyword": "ação", "intent": "reveal"}],
    }
    scene = build_sync_plan("s01", 1200, words, brief_scene)
    assert scene["reveals"][0]["at_ms"] == 300


def test_build_sync_plan_supports_multiword_keyword_with_first_measured_timestamp():
    words = measured_words(["a", "sincronia", "medida", "organiza"])
    brief_scene = {
        "narration": "a sincronia medida organiza",
        "reveals": [{"target": "b0", "keyword": "sincronia medida", "intent": "reveal"}],
    }
    scene = build_sync_plan("s01", 2000, words, brief_scene)
    assert scene["reveals"][0]["at_ms"] == 300


def test_build_sync_plan_preserves_punctuation_semantics():
    words = measured_words(["a", "medida,", "organiza"])
    brief_scene = {
        "narration": "a medida, organiza",
        "reveals": [{"target": "b0", "keyword": "medida", "intent": "reveal"}],
    }
    scene = build_sync_plan("s01", 1200, words, brief_scene)
    assert scene["reveals"][0]["at_ms"] == 300

    words = measured_words(["a", "medida", "organiza"])
    brief_scene["narration"] = "a medida, organiza"
    brief_scene["reveals"] = [{"target": "b0", "keyword": "medida,", "intent": "reveal"}]
    scene = build_sync_plan("s01", 1200, words, brief_scene)
    assert scene["reveals"] == []

    words = measured_words(["a", "sincronia,", "medida"])
    brief_scene = {
        "narration": "a sincronia, medida",
        "reveals": [{"target": "b0", "keyword": "sincronia medida", "intent": "reveal"}],
    }
    scene = build_sync_plan("s01", 1200, words, brief_scene)
    assert scene["reveals"] == []


def test_build_sync_plan_matches_multiword_keyword_inside_outer_punctuation_boundaries():
    words = measured_words(["a", "(sincronia", "medida)", "organiza"])
    brief_scene = {
        "narration": "a (sincronia medida) organiza",
        "reveals": [{"target": "b0", "keyword": "sincronia medida", "intent": "reveal"}],
    }
    scene = build_sync_plan("s01", 2000, words, brief_scene)
    assert scene["reveals"][0]["at_ms"] == 300


def test_build_sync_plan_preserves_exact_spacing_inside_multiword_keywords():
    words = measured_words(["a", "sincronia", "medida", "organiza"])
    brief_scene = {
        "narration": "a sincronia  medida organiza",
        "reveals": [{"target": "b0", "keyword": "sincronia  medida", "intent": "reveal"}],
    }
    scene = build_sync_plan("s01", 2000, words, brief_scene)
    assert scene["reveals"][0]["at_ms"] == 300

    brief_scene["reveals"] = [{"target": "b0", "keyword": "sincronia medida", "intent": "reveal"}]
    scene = build_sync_plan("s01", 2000, words, brief_scene)
    assert scene["reveals"] == []


def test_build_sync_plan_omits_when_measured_tokens_cannot_prove_literal_source_surface():
    words = measured_words(["a", "sincronia", "medida", "organiza"])
    brief_scene = {
        "narration": "a (sincronia medida) organiza",
        "reveals": [{"target": "b0", "keyword": "sincronia medida", "intent": "reveal"}],
    }
    scene = build_sync_plan("s01", 2000, words, brief_scene)
    assert scene["reveals"] == []


def test_build_sync_plan_uses_first_repeated_valid_match_in_measured_order():
    words = measured_words(["medida", "intermediaria", "medida"])
    brief_scene = {
        "narration": "medida intermediaria medida",
        "reveals": [{"target": "b0", "keyword": "medida", "intent": "reveal"}],
    }
    scene = build_sync_plan("s01", 1200, words, brief_scene)
    assert scene["reveals"][0]["at_ms"] == 0


def test_build_sync_plan_preserves_accent_distinction_and_omits_without_exact_match():
    words = measured_words(["a", "ação", "medida"])
    brief_scene = {
        "narration": "a ação medida",
        "reveals": [{"target": "b0", "keyword": "acao", "intent": "reveal"}],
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


@pytest.mark.parametrize(
    "second_len,expected_count,expected_lengths",
    [
        (77, 1, [119]),
        (78, 1, [120]),
        (79, 2, [41, 79]),
    ],
)
def test_build_sync_plan_cues_respect_119_120_121_char_boundaries(
    second_len,
    expected_count,
    expected_lengths,
):
    texts = ["x" * 41, "y" * second_len]
    words = measured_words(texts, step_ms=300)
    scene = build_sync_plan("s01", 1200, words, {"narration": " ".join(texts), "reveals": []})
    assert len(scene["cues"]) == expected_count
    assert [len(cue["text"]) for cue in scene["cues"]] == expected_lengths
    assert all(len(cue["text"]) <= 120 for cue in scene["cues"])
    assert [word_id for cue in scene["cues"] for word_id in cue["word_ids"]] == [0, 1]


def test_build_sync_plan_repacks_cues_to_schema_capacity_when_editorial_target_is_insufficient():
    texts = ["x" * 20] * 400
    words = measured_words(texts, step_ms=300)
    scene = build_sync_plan(
        "s01",
        words[-1]["end_ms"],
        words,
        {"narration": " ".join(texts), "reveals": []},
    )
    assert len(scene["cues"]) == 80
    assert all(len(cue["text"]) <= 120 for cue in scene["cues"])
    assert all(len(cue["word_ids"]) <= 40 for cue in scene["cues"])
    validate_sync_plan(sync_document(scene))


def test_build_sync_plan_cues_preserve_extreme_word_content_without_truncation():
    texts = ["x" * 41, "y" * 79, "z" * 80]
    words = measured_words(texts, step_ms=300)
    scene = build_sync_plan("s01", 1500, words, {"narration": " ".join(texts), "reveals": []})
    flattened = [word_id for cue in scene["cues"] for word_id in cue["word_ids"]]
    assert flattened == [0, 1, 2]
    assert all(len(cue["text"]) <= 120 for cue in scene["cues"])
    assert scene["words"] == words


@pytest.mark.parametrize("count", [399, 400])
def test_build_sync_plan_accepts_measured_word_cardinality_boundaries(count):
    words = measured_words(["a"] * count, step_ms=300)
    scene = build_sync_plan(
        "s01",
        words[-1]["end_ms"],
        words,
        {"narration": " ".join(["a"] * count), "reveals": []},
    )
    assert len(scene["words"]) == count
    validate_sync_plan(sync_document(scene))


def test_build_sync_plan_fails_closed_when_measured_word_exceeds_contract_length():
    words = measured_words(["x" * 81], step_ms=300)
    with pytest.raises(SyncPlanInputError, match="80 caracteres"):
        build_sync_plan("s01", 300, words, {"narration": "x" * 81, "reveals": []})


def test_build_sync_plan_fails_closed_when_measured_words_exceed_scene_capacity():
    words = measured_words(["a"] * 401, step_ms=300)
    with pytest.raises(SyncPlanInputError, match="segmente a narracao antes da medicao"):
        build_sync_plan(
            "s01",
            words[-1]["end_ms"],
            words,
            {"narration": " ".join(["a"] * 401), "reveals": []},
        )


def test_sync_compatible_brief_segments_valid_401_word_scene_before_measurement():
    brief = minimal_brief()
    texts = ["a"] * 400 + ["sincronia"]
    brief["scenes"][0]["narration"] = " ".join(texts)
    validate_brief(brief)

    normalized = make_sync_compatible_brief(brief)
    validate_brief(normalized)
    assert len(normalized["scenes"]) == 2
    assert [len(scene["narration"].split()) for scene in normalized["scenes"]] == [400, 1]
    assert " ".join(scene["narration"] for scene in normalized["scenes"]).split() == texts
    assert "reveals" not in normalized["scenes"][0]
    assert normalized["scenes"][1]["reveals"][0]["keyword"] == "sincronia"

    sync_scenes = []
    for brief_scene in normalized["scenes"]:
        measured = measured_words(brief_scene["narration"].split(), step_ms=300)
        sync_scene = build_sync_plan(
            brief_scene["id"],
            measured[-1]["end_ms"],
            measured,
            brief_scene,
        )
        assert sync_scene["words"] == measured
        sync_scenes.append(sync_scene)
    validate_sync_plan({"version": "1", "scenes": sync_scenes})
    assert sum(len(scene["words"]) for scene in sync_scenes) == 401


def test_sync_compatible_brief_keeps_multiword_reveal_inside_one_segment():
    brief = minimal_brief()
    texts = ["a"] * 399 + ["sincronia", "medida"]
    brief["scenes"][0]["narration"] = " ".join(texts)
    brief["scenes"][0]["reveals"] = [{"target": "b0", "keyword": "sincronia medida", "intent": "reveal"}]
    validate_brief(brief)

    normalized = make_sync_compatible_brief(brief)
    validate_brief(normalized)
    assert [len(scene["narration"].split()) for scene in normalized["scenes"]] == [399, 2]
    assert "reveals" not in normalized["scenes"][0]
    assert normalized["scenes"][1]["reveals"][0]["keyword"] == "sincronia medida"


def test_sync_compatible_brief_preserves_exact_spacing_inside_protected_keyword():
    brief = minimal_brief()
    texts = ["a"] * 399 + ["sincronia  medida"]
    brief["scenes"][0]["narration"] = " ".join(texts)
    brief["scenes"][0]["reveals"] = [{"target": "b0", "keyword": "sincronia  medida", "intent": "reveal"}]
    validate_brief(brief)

    normalized = make_sync_compatible_brief(brief)
    validate_brief(normalized)
    assert "sincronia  medida" in normalized["scenes"][-1]["narration"]
    assert normalized["scenes"][-1]["reveals"][0]["keyword"] == "sincronia  medida"


def test_sync_compatible_brief_assigns_repeated_reveal_only_to_first_segment():
    brief = minimal_brief()
    texts = ["sincronia"] + ["a"] * 399 + ["sincronia"]
    brief["scenes"][0]["narration"] = " ".join(texts)
    validate_brief(brief)

    normalized = make_sync_compatible_brief(brief)
    validate_brief(normalized)
    reveal_count = sum(len(scene.get("reveals", [])) for scene in normalized["scenes"])
    assert reveal_count == 1
    assert normalized["scenes"][0]["reveals"][0]["keyword"] == "sincronia"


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
