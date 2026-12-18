"""Testes do compilador deterministico VisualBrief -> ScenePlan."""

from __future__ import annotations

import json

import pytest

from motionlab.contracts.compile import BREATH_MS, CANVAS, compile_brief, compile_scene, estimate_duration_ms
from motionlab.contracts.loaders import validate_scene_plan

from .factories import clone, minimal_brief


def test_compile_brief_produces_one_valid_plan_per_scene():
    brief = minimal_brief()
    plans = compile_brief(brief)
    assert len(plans) == len(brief["scenes"])
    for plan in plans:
        validate_scene_plan(plan)


def test_compile_is_deterministic_for_fixed_input():
    brief = minimal_brief()
    first = compile_brief(brief)
    second = compile_brief(brief)
    assert json.dumps(first, sort_keys=True, ensure_ascii=False) == json.dumps(second, sort_keys=True, ensure_ascii=False)


@pytest.mark.parametrize("fmt,size", [("16:9", (1920, 1080)), ("9:16", (1080, 1920)), ("1:1", (1080, 1080))])
def test_compile_uses_canonical_canvas_for_every_existing_format(fmt, size):
    assert CANVAS[fmt] == size
    brief = minimal_brief()
    brief["format"] = fmt
    plan = compile_scene(brief, brief["scenes"][0])
    assert (plan["width"], plan["height"]) == size


def test_compile_preserves_scene_identity_layout_theme_and_format():
    brief = minimal_brief()
    scene = brief["scenes"][0]
    plan = compile_scene(brief, scene)
    assert plan["scene_id"] == scene["id"]
    assert plan["layout"] == scene["layout"]
    assert plan["theme"] == brief["theme"]
    assert plan["format"] == brief["format"]


def test_compile_preserves_content_structures_with_copies():
    brief = minimal_brief()
    scene = brief["scenes"][0]
    plan = compile_scene(brief, scene)
    assert plan["blocks"] == scene["blocks"]
    assert plan["objects"] == scene["objects"]
    assert plan["blocks"] is not scene["blocks"]
    assert plan["blocks"][0] is not scene["blocks"][0]
    assert plan["objects"][0] is not scene["objects"][0]


def test_compile_preserves_reveal_target_and_intent_with_provisional_zero_time():
    brief = minimal_brief()
    scene = brief["scenes"][0]
    scene["reveals"][0]["intent"] = "highlight"
    plan = compile_scene(brief, scene)
    assert plan["reveals"] == [{"target": "b0", "at_ms": 0, "intent": "highlight"}]


def test_compile_uses_brief_title_as_bounded_footer():
    brief = minimal_brief()
    brief["title"] = "T" * 200
    plan = compile_scene(brief, brief["scenes"][0])
    assert plan["footer"] == "T" * 120


def test_compile_omits_optional_content_when_absent():
    brief = minimal_brief()
    scene = brief["scenes"][0]
    for key in ("blocks", "objects", "reveals", "headline", "subhead"):
        scene.pop(key, None)
    plan = compile_scene(brief, scene)
    for key in ("blocks", "objects", "reveals", "headline", "subhead"):
        assert key not in plan


def test_compile_invalid_format_fails_before_rendering():
    brief = minimal_brief()
    brief["format"] = "4:5"
    with pytest.raises(KeyError):
        compile_scene(brief, brief["scenes"][0])


def test_compile_invalid_scene_plan_shape_fails_closed():
    brief = minimal_brief()
    scene = clone(brief["scenes"][0])
    scene["id"] = "ID INVALIDO"
    with pytest.raises(Exception, match="scene_plan_v1 invalido"):
        compile_scene(brief, scene)


def test_estimate_duration_is_deterministic_layout_only_input():
    narration = "uma duas tres quatro cinco seis sete oito nove dez"
    expected = int(10 / 2.9 * 1000) + BREATH_MS
    assert estimate_duration_ms(narration) == expected
    assert estimate_duration_ms(narration) == estimate_duration_ms(narration)


def test_estimate_duration_has_minimum_one_word():
    assert estimate_duration_ms("") == int(1 / 2.9 * 1000) + BREATH_MS
