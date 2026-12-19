"""Cobertura dos contratos VisualBrief, ScenePlan e SyncPlan."""

from __future__ import annotations

import pytest

from motionlab.contracts.compile import compile_scene
from motionlab.contracts.jsonschema_mini import SchemaError, validate
from motionlab.contracts.loaders import (
    ContractError,
    load_schema,
    validate_against,
    validate_brief,
    validate_scene_plan,
    validate_sync_plan,
)
from motionlab.contracts.vocabulary import FORMATS, LANGUAGES, LAYOUTS, OBJECT_KINDS, THEMES

from .factories import clone, load_sample_brief, measured_words, minimal_brief, plan_for_layout, sync_document


def test_vocabulary_has_expected_closed_surface():
    assert len(LAYOUTS) == 7
    assert len(OBJECT_KINDS) == 14
    assert len(THEMES) == 3
    assert len(LANGUAGES) == 3
    assert len(FORMATS) == 3
    assert len(set(LAYOUTS)) == len(LAYOUTS)
    assert len(set(OBJECT_KINDS)) == len(OBJECT_KINDS)


def test_load_schema_reads_local_contracts():
    schema = load_schema("visual_brief_v1")
    assert schema["title"] == "VisualBrief v1"
    assert load_schema("visual_brief_v1") is schema


def test_sample_visual_brief_is_valid():
    brief = load_sample_brief()
    assert validate_brief(brief) is brief


@pytest.mark.parametrize("field", ["version", "language", "theme", "format", "scenes"])
def test_visual_brief_missing_required_top_level_field_is_rejected(field):
    brief = minimal_brief()
    del brief[field]
    with pytest.raises(ContractError, match="obrigatorio ausente"):
        validate_brief(brief)


def test_visual_brief_additional_top_level_field_is_rejected():
    brief = minimal_brief()
    brief["html"] = "<script>alert(1)</script>"
    with pytest.raises(ContractError, match="campo nao permitido"):
        validate_brief(brief)


@pytest.mark.parametrize("field,value", [
    ("language", "fr-FR"),
    ("theme", "corporativo"),
    ("format", "4:5"),
])
def test_visual_brief_closed_top_level_vocabulary_is_enforced(field, value):
    brief = minimal_brief()
    brief[field] = value
    with pytest.raises(ContractError):
        validate_brief(brief)


@pytest.mark.parametrize("layout", list(LAYOUTS))
def test_every_vocabulary_layout_is_schema_accepted(layout):
    brief = minimal_brief()
    brief["scenes"][0]["layout"] = layout
    validate_brief(brief)


def test_invalid_layout_is_rejected():
    brief = minimal_brief()
    brief["scenes"][0]["layout"] = "freeform"
    with pytest.raises(ContractError):
        validate_brief(brief)


@pytest.mark.parametrize("object_kind", list(OBJECT_KINDS))
def test_every_object_kind_is_schema_accepted(object_kind):
    brief = minimal_brief()
    brief["scenes"][0]["objects"] = [{"id": "o0", "kind": object_kind}]
    validate_brief(brief)


def test_unknown_object_kind_is_rejected():
    brief = minimal_brief()
    brief["scenes"][0]["objects"] = [{"id": "o0", "kind": "dragon"}]
    with pytest.raises(ContractError):
        validate_brief(brief)


def test_duplicate_scene_id_is_rejected():
    brief = minimal_brief()
    second = clone(brief["scenes"][0])
    brief["scenes"].append(second)
    with pytest.raises(ContractError, match="scene_id duplicado"):
        validate_brief(brief)


@pytest.mark.parametrize("scene_id", ["", "A", "id com espaco", "x" * 49])
def test_invalid_scene_id_pattern_is_rejected(scene_id):
    brief = minimal_brief()
    brief["scenes"][0]["id"] = scene_id
    with pytest.raises(ContractError):
        validate_brief(brief)


def test_empty_narration_is_rejected():
    brief = minimal_brief()
    brief["scenes"][0]["narration"] = ""
    with pytest.raises(ContractError, match="minimo 1 caracteres"):
        validate_brief(brief)


def test_oversized_narration_is_rejected():
    brief = minimal_brief()
    brief["scenes"][0]["narration"] = "x" * 901
    with pytest.raises(ContractError, match="maximo 900 caracteres"):
        validate_brief(brief)


def test_wrong_type_in_scene_is_rejected():
    brief = minimal_brief()
    brief["scenes"][0]["blocks"] = {"id": "b0"}
    with pytest.raises(ContractError, match="esperado array"):
        validate_brief(brief)


def test_additional_scene_field_is_rejected():
    brief = minimal_brief()
    brief["scenes"][0]["svg_override"] = "<svg/>"
    with pytest.raises(ContractError, match="campo nao permitido"):
        validate_brief(brief)


def test_invalid_reveal_intent_is_rejected():
    brief = minimal_brief()
    brief["scenes"][0]["reveals"][0]["intent"] = "explode"
    with pytest.raises(ContractError):
        validate_brief(brief)


def test_validate_against_returns_error_list_without_throwing():
    errors = validate_against({"version": "2"}, "visual_brief_v1")
    assert errors
    assert any("version" in error for error in errors)


def test_jsonschema_mini_rejects_bool_as_integer():
    errors = validate(True, {"type": "integer"})
    assert errors


def test_jsonschema_mini_rejects_external_refs():
    with pytest.raises(SchemaError, match="externo"):
        validate({}, {"$ref": "https://example.invalid/schema.json"})


def test_jsonschema_mini_rejects_unresolvable_local_refs():
    with pytest.raises(SchemaError, match="nao resolvivel"):
        validate({}, {"$ref": "#/$defs/missing"})


def test_compiled_scene_plan_is_valid():
    brief = minimal_brief()
    plan = compile_scene(brief, brief["scenes"][0])
    assert validate_scene_plan(plan) is plan


@pytest.mark.parametrize("field", [
    "version", "scene_id", "layout", "theme", "format", "width", "height", "duration_ms",
])
def test_scene_plan_missing_required_field_is_rejected(field):
    plan = plan_for_layout()
    del plan[field]
    with pytest.raises(ContractError, match="obrigatorio ausente"):
        validate_scene_plan(plan)


@pytest.mark.parametrize("width,height", [(319, 1080), (1920, 319), (4097, 1080), (1920, 4097)])
def test_scene_plan_canvas_bounds_are_enforced(width, height):
    plan = plan_for_layout()
    plan["width"] = width
    plan["height"] = height
    with pytest.raises(ContractError):
        validate_scene_plan(plan)


def test_scene_plan_boolean_dimension_is_rejected():
    plan = plan_for_layout()
    plan["width"] = True
    with pytest.raises(ContractError, match="esperado integer"):
        validate_scene_plan(plan)


def test_valid_sync_plan_is_accepted():
    scene = {
        "scene_id": "s01",
        "duration_ms": 2000,
        "words": measured_words(),
        "cues": [
            {"text": "a sincronia", "start_ms": 0, "end_ms": 540, "word_ids": [0, 1]}
        ],
        "reveals": [
            {"target": "b0", "at_ms": 300, "keyword": "sincronia", "intent": "reveal"}
        ],
    }
    document = sync_document(scene)
    assert validate_sync_plan(document) is document


@pytest.mark.parametrize("field", ["scene_id", "duration_ms"])
def test_sync_plan_missing_required_scene_field_is_rejected(field):
    scene = {"scene_id": "s01", "duration_ms": 2000, "words": measured_words()}
    del scene[field]
    with pytest.raises(ContractError, match="obrigatorio ausente"):
        validate_sync_plan(sync_document(scene))


def test_sync_plan_inverted_word_is_rejected():
    words = measured_words()
    words[1]["end_ms"] = words[1]["start_ms"] - 1
    with pytest.raises(ContractError, match="palavra invertida"):
        validate_sync_plan(sync_document({"scene_id": "s01", "duration_ms": 2000, "words": words}))


def test_sync_plan_overlapping_words_are_rejected():
    words = measured_words()
    words[1]["start_ms"] = words[0]["end_ms"] - 1
    with pytest.raises(ContractError, match="palavras sobrepostas"):
        validate_sync_plan(sync_document({"scene_id": "s01", "duration_ms": 2000, "words": words}))


def test_sync_plan_wrong_word_type_is_rejected():
    words = measured_words()
    words[0]["start_ms"] = "0"
    with pytest.raises(ContractError, match="esperado integer"):
        validate_sync_plan(sync_document({"scene_id": "s01", "duration_ms": 2000, "words": words}))
