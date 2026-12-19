"""Smoke e estrutura da biblioteca procedural de ilustracao."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from motionlab.contracts.vocabulary import LAYOUTS, OBJECT_KINDS, THEMES
from motionlab.illustration import primitives as p
from motionlab.illustration.objects import GENERATORS, render_object
from motionlab.illustration.render import render_html, render_scene
from motionlab.illustration.tokens import canvas, theme

from .factories import plan_for_layout


def _parse_svg(svg: str) -> ET.Element:
    root = ET.fromstring(svg)
    assert root.tag == "{http://www.w3.org/2000/svg}svg"
    return root


@pytest.mark.parametrize("layout", list(LAYOUTS))
@pytest.mark.parametrize("theme_name", list(THEMES))
@pytest.mark.parametrize("fmt", ["16:9", "9:16"])
def test_launch_formats_render_every_layout_and_theme_as_valid_svg(layout, theme_name, fmt):
    plan = plan_for_layout(layout, theme=theme_name, fmt=fmt)
    svg = render_scene(plan, index=1, total=1)
    root = _parse_svg(svg)
    assert root.attrib["width"] == str(plan["width"])
    assert root.attrib["height"] == str(plan["height"])
    assert len(svg) > 500


@pytest.mark.parametrize("layout", list(LAYOUTS))
def test_existing_1to1_support_remains_structurally_renderable(layout):
    plan = plan_for_layout(layout, fmt="1:1")
    root = _parse_svg(render_scene(plan))
    assert root.attrib["width"] == "1080"
    assert root.attrib["height"] == "1080"


def test_render_is_deterministic_in_fixed_environment():
    plan = plan_for_layout("cards_row")
    assert render_scene(plan, index=2, total=5) == render_scene(plan, index=2, total=5)


def test_render_does_not_leak_theme_state_between_scenes():
    first = plan_for_layout("cards_row", theme="editorial-forest")
    second = plan_for_layout("cards_row", theme="noir")
    baseline = render_scene(first)
    assert render_scene(second) != baseline
    assert render_scene(first) == baseline


def test_svg_has_no_external_image_or_asset_reference():
    svg = render_scene(plan_for_layout("comparison"))
    assert "<image" not in svg
    assert "href=" not in svg
    assert "https://" not in svg
    assert svg.count("http://www.w3.org/2000/svg") == 1


def test_cards_render_block_data_ids_for_reveal_targets():
    svg = render_scene(plan_for_layout("cards_row"))
    assert 'data-id="b0"' in svg
    assert 'data-id="b1"' in svg


def test_title_layout_renders_object_data_id():
    svg = render_scene(plan_for_layout("title"))
    assert 'data-id="o0"' in svg


def test_big_stat_renders_stat_data_id():
    svg = render_scene(plan_for_layout("big_stat"))
    assert 'data-id="stat"' in svg


def test_all_procedural_object_generators_are_present():
    assert set(GENERATORS) == set(OBJECT_KINDS)


@pytest.mark.parametrize("kind", list(OBJECT_KINDS))
def test_every_procedural_object_renders_deterministic_group(kind):
    tokens = theme("editorial-forest")
    first = render_object(kind, tokens, 100, 100, 80, data_id="obj")
    second = render_object(kind, tokens, 100, 100, 80, data_id="obj")
    assert first == second
    assert first.startswith("<g")
    assert 'data-id="obj"' in first
    assert len(first) > 30


def test_theme_and_canvas_fail_closed_for_unknown_names():
    with pytest.raises(KeyError):
        theme("missing")
    with pytest.raises(KeyError):
        canvas("4:5")


def test_primitive_text_escapes_executable_markup():
    p.set_theme(theme("editorial-forest"))
    rendered = p.text(0, 0, '<script>alert("x")</script>', size=10)
    assert "<script>" not in rendered
    assert "&lt;script&gt;" in rendered


def test_wrap_respects_word_boundaries():
    assert p.wrap("alpha beta gamma", 11) == ["alpha beta", "gamma"]


def test_render_html_writes_preview_with_measured_event_delay(tmp_path):
    plan = plan_for_layout("cards_row")
    svg = render_scene(plan)
    out = render_html(plan, svg, tmp_path / "scene.html")
    html = out.read_text(encoding="utf-8")
    assert '"at_ms": 1200' in html
    assert "ev.at_ms / 1000" in html
    assert "<svg" in html
    assert "<script" in html


def test_render_html_escapes_no_user_controlled_json_in_script(tmp_path):
    plan = plan_for_layout("cards_row")
    svg = render_scene(plan)
    out = render_html(plan, svg, tmp_path / "scene.html")
    html = out.read_text(encoding="utf-8")
    assert "const events = [" in html
    assert "MOTIONLAB FIXTURE" in html
