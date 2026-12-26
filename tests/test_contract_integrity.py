"""Regressao da integridade semantica dos contratos v1 endurecida na F0.3."""

from __future__ import annotations

import json
import unicodedata

import pytest

from motionlab.contracts.loaders import ContractError, validate_brief, validate_sync_plan
from motionlab.contracts.vocabulary import OBJECT_KINDS

from .factories import clone, minimal_brief, sync_document


def _error_message(factory) -> str:
    try:
        factory()
    except ContractError as exc:
        return str(exc)
    raise AssertionError("ContractError esperado")


def _validation_result(brief: dict) -> tuple[str, str | None]:
    try:
        validate_brief(brief)
    except ContractError as exc:
        return "REJECTED", str(exc)
    return "ACCEPTED", None


def _utf8_json_bytes(value: dict) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _unicode_brief(narration: str, keyword: str) -> dict:
    brief = minimal_brief()
    scene = brief["scenes"][0]
    scene["narration"] = narration
    scene["reveals"] = [{"target": "b0", "keyword": keyword}]
    return brief


def _rich_scene_brief() -> dict:
    brief = minimal_brief()
    scene = brief["scenes"][0]
    scene["narration"] = "A sincronia medida organiza todos os elementos visuais."
    scene["blocks"] = [{"id": "b0", "title": "Tempo medido", "object": "clock"}]
    scene["steps"] = [{"id": "p0", "title": "Medir"}]
    scene["objects"] = [{"id": "o0", "kind": "clock"}]
    scene["stat"] = {"value": "80%", "label": "do total"}
    return brief


def _element(category: str, item_id: str) -> dict:
    if category == "objects":
        return {"id": item_id, "kind": "clock"}
    return {"id": item_id, "title": "Elemento"}


def test_reveal_targets_accept_every_revealable_category_and_stat_without_mutation():
    brief = _rich_scene_brief()
    scene = brief["scenes"][0]
    scene["reveals"] = [
        {"target": "b0", "keyword": "sincronia", "intent": "reveal"},
        {"target": "p0", "keyword": "medida", "intent": "reveal"},
        {"target": "o0", "keyword": "organiza", "intent": "emphasize"},
        {"target": "stat", "keyword": "elementos", "intent": "count"},
    ]
    before = clone(brief)
    assert validate_brief(brief) is brief
    assert brief == before


@pytest.mark.parametrize("target", ["missing", "b1", "STAT", "o1"])
def test_reveal_target_must_exist_in_same_scene(target):
    brief = _rich_scene_brief()
    brief["scenes"][0]["reveals"] = [{"target": target, "keyword": "sincronia"}]
    with pytest.raises(ContractError, match="reveal target inexistente"):
        validate_brief(brief)


def test_reveal_target_stat_is_rejected_when_scene_has_no_stat_object():
    brief = minimal_brief()
    brief["scenes"][0]["reveals"] = [{"target": "stat", "keyword": "sincronia"}]
    with pytest.raises(ContractError, match="reveal target inexistente"):
        validate_brief(brief)


def test_reveal_target_existing_only_in_another_scene_is_rejected():
    brief = _rich_scene_brief()
    first = brief["scenes"][0]
    first["blocks"] = []
    first["steps"] = []
    first["objects"] = []
    first.pop("stat", None)
    first["reveals"] = [{"target": "b1", "keyword": "sincronia"}]
    second = clone(first)
    second["id"] = "s02"
    second["blocks"] = [{"id": "b1", "title": "Somente na segunda cena"}]
    second["reveals"] = []
    brief["scenes"].append(second)
    with pytest.raises(ContractError, match="reveal target inexistente"):
        validate_brief(brief)


def test_reveal_target_validation_error_is_deterministic():
    brief = _rich_scene_brief()
    brief["scenes"][0]["reveals"] = [{"target": "missing", "keyword": "sincronia"}]
    first = _error_message(lambda: validate_brief(clone(brief)))
    second = _error_message(lambda: validate_brief(clone(brief)))
    assert first == second


def test_keyword_matching_is_unicode_case_insensitive_but_literal():
    brief = minimal_brief()
    scene = brief["scenes"][0]
    scene["narration"] = "A SINCRONIA medida organiza os elementos visuais."
    scene["reveals"] = [{"target": "b0", "keyword": "sincronia"}]
    validate_brief(brief)
    scene["reveals"] = [{"target": "b0", "keyword": "Sincronia"}]
    validate_brief(brief)


def test_keyword_matching_preserves_unicode_accents_without_transliteration():
    brief = minimal_brief()
    scene = brief["scenes"][0]
    scene["narration"] = "A sincronia medida organiza os elementos visuais."
    scene["reveals"] = [{"target": "b0", "keyword": "sincronía"}]
    with pytest.raises(ContractError, match="keyword fora da narracao"):
        validate_brief(brief)


def test_keyword_nfc_matches_canonically_equivalent_nfd_narration():
    keyword = unicodedata.normalize("NFC", "ação")
    narration = "A " + unicodedata.normalize("NFD", "ação") + " medida organiza os elementos."
    validate_brief(_unicode_brief(narration, keyword))


def test_keyword_nfd_matches_canonically_equivalent_nfc_narration():
    keyword = unicodedata.normalize("NFD", "ação")
    narration = "A " + unicodedata.normalize("NFC", "ação") + " medida organiza os elementos."
    validate_brief(_unicode_brief(narration, keyword))


def test_keyword_unicode_casefold_matches_accented_capitalization():
    narration = "A " + unicodedata.normalize("NFC", "ação") + " medida organiza os elementos."
    validate_brief(_unicode_brief(narration, "AÇÃO"))


def test_keyword_unaccented_form_does_not_match_accented_narration():
    narration = "A " + unicodedata.normalize("NFC", "ação") + " medida organiza os elementos."
    with pytest.raises(ContractError, match="keyword fora da narracao"):
        validate_brief(_unicode_brief(narration, "acao"))


def test_combining_mark_does_not_create_word_boundary_for_unaccented_prefix():
    narration = "A " + unicodedata.normalize("NFD", "café") + " medida organiza os elementos."
    with pytest.raises(ContractError, match="keyword fora da narracao"):
        validate_brief(_unicode_brief(narration, "cafe"))


def test_nonprecomposed_combining_mark_respects_word_boundary_and_literal_match():
    marked = "af\u0301"
    assert unicodedata.normalize("NFC", marked) == marked
    narration = f"A {marked} medida organiza os elementos."
    validate_brief(_unicode_brief(narration, marked))
    with pytest.raises(ContractError, match="keyword fora da narracao"):
        validate_brief(_unicode_brief(narration, "af"))


def test_casefold_combining_sequence_is_canonical_and_stable():
    brief = _unicode_brief("O \u0130ndice medido organiza os elementos.", "i\u0307ndice")
    validate_brief(brief)


def test_unicode_punctuation_and_spacing_remain_literal_after_normalization():
    narration = "A ação, medida organiza os elementos."
    validate_brief(_unicode_brief(narration, "ação, medida"))
    with pytest.raises(ContractError, match="keyword fora da narracao"):
        validate_brief(_unicode_brief(narration, "ação,  medida"))


def test_unicode_validation_preserves_input_bytes_exactly():
    keyword = unicodedata.normalize("NFC", "ação")
    narration = "A " + unicodedata.normalize("NFD", "ação") + " medida organiza os elementos."
    brief = _unicode_brief(narration, keyword)
    before = _utf8_json_bytes(brief)
    validate_brief(brief)
    assert _utf8_json_bytes(brief) == before


def test_unicode_validation_outcomes_are_deterministic():
    keyword = unicodedata.normalize("NFC", "ação")
    narration = "A " + unicodedata.normalize("NFD", "ação") + " medida organiza os elementos."
    accepted = _unicode_brief(narration, keyword)
    rejected = _unicode_brief(narration, "acao")
    assert _validation_result(clone(accepted)) == _validation_result(clone(accepted))
    assert _validation_result(clone(rejected)) == _validation_result(clone(rejected))


def test_keyword_matching_requires_whole_word_boundaries():
    brief = minimal_brief()
    scene = brief["scenes"][0]
    scene["narration"] = "A sincronia medida organiza os elementos visuais."
    scene["reveals"] = [{"target": "b0", "keyword": "sinc"}]
    with pytest.raises(ContractError, match="keyword fora da narracao"):
        validate_brief(brief)


def test_keyword_matching_treats_underscore_as_word_constituent():
    brief = minimal_brief()
    scene = brief["scenes"][0]
    scene["narration"] = "O valor sync_medido permanece visivel."
    scene["reveals"] = [{"target": "b0", "keyword": "sync"}]
    with pytest.raises(ContractError, match="keyword fora da narracao"):
        validate_brief(brief)


def test_keyword_matching_requires_exact_punctuation_when_included():
    brief = minimal_brief()
    scene = brief["scenes"][0]
    scene["narration"] = "A sincronia, medida organiza os elementos."
    scene["reveals"] = [{"target": "b0", "keyword": "sincronia,"}]
    validate_brief(brief)
    scene["reveals"] = [{"target": "b0", "keyword": "sincronia."}]
    with pytest.raises(ContractError, match="keyword fora da narracao"):
        validate_brief(brief)


def test_keyword_matching_allows_plain_word_before_punctuation():
    brief = minimal_brief()
    scene = brief["scenes"][0]
    scene["narration"] = "A sincronia, medida organiza os elementos."
    scene["reveals"] = [{"target": "b0", "keyword": "sincronia"}]
    validate_brief(brief)


def test_keyword_multiword_literal_requires_exact_spacing():
    brief = minimal_brief()
    scene = brief["scenes"][0]
    scene["narration"] = "A sincronia medida organiza os elementos."
    scene["reveals"] = [{"target": "b0", "keyword": "sincronia medida"}]
    validate_brief(brief)
    scene["reveals"] = [{"target": "b0", "keyword": "sincronia  medida"}]
    with pytest.raises(ContractError, match="keyword fora da narracao"):
        validate_brief(brief)


def test_keyword_validation_error_is_deterministic_and_input_is_preserved():
    brief = minimal_brief()
    scene = brief["scenes"][0]
    scene["reveals"] = [{"target": "b0", "keyword": "inexistente"}]
    before = clone(brief)
    first = _error_message(lambda: validate_brief(clone(brief)))
    second = _error_message(lambda: validate_brief(clone(brief)))
    assert first == second
    assert brief == before


@pytest.mark.parametrize("object_kind", list(OBJECT_KINDS))
def test_block_object_accepts_every_closed_vocabulary_kind(object_kind):
    brief = minimal_brief()
    brief["scenes"][0]["blocks"][0]["object"] = object_kind
    validate_brief(brief)


@pytest.mark.parametrize("object_kind", ["dragon", "Clock", "", "unknown-kind"])
def test_block_object_rejects_values_outside_closed_vocabulary(object_kind):
    brief = minimal_brief()
    brief["scenes"][0]["reveals"] = []
    brief["scenes"][0]["blocks"][0]["object"] = object_kind
    with pytest.raises(ContractError, match="objeto de bloco fora do vocabulario"):
        validate_brief(brief)


def test_block_object_validation_error_is_deterministic():
    brief = minimal_brief()
    brief["scenes"][0]["reveals"] = []
    brief["scenes"][0]["blocks"][0]["object"] = "dragon"
    first = _error_message(lambda: validate_brief(clone(brief)))
    second = _error_message(lambda: validate_brief(clone(brief)))
    assert first == second


def test_block_object_validation_is_independent_of_reveals_and_preserves_valid_input():
    brief = minimal_brief()
    brief["scenes"][0]["reveals"] = []
    brief["scenes"][0]["blocks"][0]["object"] = "chart"
    before = clone(brief)
    assert validate_brief(brief) is brief
    assert brief == before


def test_duplicate_ids_inside_same_category_are_rejected():
    brief = minimal_brief()
    duplicate = clone(brief["scenes"][0]["blocks"][0])
    brief["scenes"][0]["blocks"].append(duplicate)
    with pytest.raises(ContractError, match="id revelavel duplicado"):
        validate_brief(brief)


@pytest.mark.parametrize("first_category,second_category", [
    ("blocks", "steps"),
    ("blocks", "objects"),
    ("steps", "objects"),
])
def test_duplicate_ids_across_revealable_categories_are_rejected(first_category, second_category):
    brief = minimal_brief()
    scene = brief["scenes"][0]
    scene["reveals"] = []
    scene["blocks"] = []
    scene["steps"] = []
    scene["objects"] = []
    scene[first_category] = [_element(first_category, "shared")]
    scene[second_category] = [_element(second_category, "shared")]
    with pytest.raises(ContractError, match="id revelavel duplicado"):
        validate_brief(brief)


def test_element_id_stat_is_rejected_as_reserved_target_even_without_stat_object():
    brief = minimal_brief()
    scene = brief["scenes"][0]
    scene["reveals"] = []
    scene["blocks"] = [{"id": "stat", "title": "Ambiguo"}]
    with pytest.raises(ContractError, match="id revelavel reservado"):
        validate_brief(brief)


def test_element_id_stat_is_rejected_when_scene_contains_stat_object():
    brief = _rich_scene_brief()
    scene = brief["scenes"][0]
    scene["objects"] = [{"id": "stat", "kind": "clock"}]
    scene["reveals"] = []
    with pytest.raises(ContractError, match="id revelavel reservado"):
        validate_brief(brief)


def test_revealable_ids_may_repeat_in_different_scenes():
    brief = minimal_brief()
    second = clone(brief["scenes"][0])
    second["id"] = "s02"
    brief["scenes"].append(second)
    before = clone(brief)
    assert validate_brief(brief) is brief
    assert brief == before


def test_duplicate_id_validation_error_is_deterministic():
    brief = minimal_brief()
    duplicate = clone(brief["scenes"][0]["blocks"][0])
    brief["scenes"][0]["blocks"].append(duplicate)
    first = _error_message(lambda: validate_brief(clone(brief)))
    second = _error_message(lambda: validate_brief(clone(brief)))
    assert first == second


def _sync_scene(duration_ms: int = 200, at_ms: int = 0) -> dict:
    return {
        "scene_id": "s01",
        "duration_ms": duration_ms,
        "reveals": [{"target": "b0", "at_ms": at_ms, "keyword": "sincronia"}],
    }


@pytest.mark.parametrize("at_ms", [0, 1, 199, 200])
def test_sync_reveal_accepts_zero_and_inclusive_scene_end_boundary(at_ms):
    document = sync_document(_sync_scene(duration_ms=200, at_ms=at_ms))
    assert validate_sync_plan(document) is document


def test_sync_reveal_at_inclusive_end_of_minimum_valid_scene_is_accepted_without_mutation():
    scene = _sync_scene(duration_ms=200, at_ms=200)
    document = sync_document(scene)
    before = clone(document)
    assert validate_sync_plan(document) is document
    assert document == before


@pytest.mark.parametrize("at_ms", [201, 1000, 600000])
def test_sync_reveal_beyond_scene_duration_is_rejected(at_ms):
    with pytest.raises(ContractError, match="reveal fora da duracao"):
        validate_sync_plan(sync_document(_sync_scene(duration_ms=200, at_ms=at_ms)))


def test_sync_reveal_negative_timestamp_is_rejected_by_schema():
    with pytest.raises(ContractError, match="minimo 0"):
        validate_sync_plan(sync_document(_sync_scene(duration_ms=200, at_ms=-1)))


def test_sync_reveal_duration_check_applies_to_each_reveal():
    scene = _sync_scene(duration_ms=400, at_ms=100)
    scene["reveals"].append({"target": "b1", "at_ms": 401, "keyword": "medida"})
    with pytest.raises(ContractError, match="reveal fora da duracao"):
        validate_sync_plan(sync_document(scene))


def test_sync_reveal_duration_error_is_deterministic():
    first = _error_message(lambda: validate_sync_plan(sync_document(_sync_scene(200, 201))))
    second = _error_message(lambda: validate_sync_plan(sync_document(_sync_scene(200, 201))))
    assert first == second
