"""Phase 10B — linter de qualidade visual + gramática de compilação.

Cobre: issue codes VISUAL_*/NARRATION_VISUAL_GAP, isenção de cenas
title/quote, preservação de ícones (group icon+label), ausência de
containers vazios em stack slots, SYNC_EFFECT_UNSUPPORTED via
preflight, determinismo de compilação e score diagnóstico.
"""

import copy
import json
import os

import pytest

from planner import vocabulary as V
from planner.canonical import stable_json
from planner.compile import compile_storyboard_plan
from planner.quality import (
    TEXT_BUDGET, lint_plan, lint_scene, score_plan)
from planner.validate import validate_plan, validate_plan_collect

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_golden():
    with open(os.path.join(ROOT, "planner", "golden",
                           "golden_plans.json"), encoding="utf-8") as fh:
        return [{k: v for k, v in p.items() if not k.startswith("_")}
                for p in json.load(fh)]


GOLDENS = _load_golden()


def _plan(scenes: list[dict]) -> dict:
    return {"format": "ASMStoryboardPlan", "version": 1,
            "language": "pt-BR", "title": "T",
            "theme": "educational_cartoon_white", "scenes": scenes}


def _title(title="Abertura") -> dict:
    return {"purpose": "p", "title": title, "visual_type": "title",
            "visual_elements": [
                {"id": "badge", "kind": "icon_ref", "icon": "star"}],
            "narration_beats": [
                {"beat_id": "beat-001", "text": "oi",
                 "targets": [{"element_id": "badge",
                              "intent": "reveal"}]}]}


def _pad_title() -> dict:
    return {"purpose": "p", "title": "Pad", "visual_type": "title",
            "visual_elements": [],
            "narration_beats": [{"beat_id": "beat-001",
                                 "text": "pad"}]}


def _codes(plan: dict) -> set[str]:
    return {i["code"] for i in lint_plan(plan)}


# ── linter: issue codes ────────────────────────────────────────

class TestLinterSparse:
    def test_single_element_non_title_flagged(self):
        plan = _plan([_title(),
                      {"purpose": "p", "title": "S",
                       "visual_type": "summary",
                       "visual_elements": [
                           {"id": "a", "kind": "concept", "text": "A",
                            "icon": "star"}],
                       "narration_beats": [
                           {"beat_id": "beat-001", "text": "x"}]},
                      _pad_title()])
        codes = _codes(plan)
        assert "VISUAL_TOO_SPARSE" in codes or \
            "VISUAL_LOW_INFORMATION_DENSITY" in codes

    def test_process_below_min_density(self):
        scene = {"purpose": "p", "title": "S",
                 "visual_type": "process",
                 "visual_elements": [
                     {"id": "a", "kind": "step", "text": "A",
                      "icon": "star"},
                     {"id": "b", "kind": "step", "text": "B",
                      "icon": "gear"}],
                 "narration_beats": [
                     {"beat_id": "beat-001", "text": "x"}]}
        assert "VISUAL_LOW_INFORMATION_DENSITY" in _codes(
            _plan([_title(), scene, _pad_title()]))

    def test_title_scene_exempt(self):
        scene = {"purpose": "p", "title": "T", "visual_type": "title",
                 "visual_elements": [],
                 "narration_beats": [{"beat_id": "beat-001",
                                      "text": "só narração"}]}
        assert lint_scene(scene, 0) == []


class TestLinterRelations:
    def test_cause_effect_without_rel_flagged(self):
        scene = {"purpose": "p", "title": "S",
                 "visual_type": "cause_effect",
                 "visual_elements": [
                     {"id": "a", "kind": "concept", "text": "Causa",
                      "icon": "flame"},
                     {"id": "b", "kind": "concept", "text": "Efeito",
                      "icon": "wave"}],
                 "narration_beats": [
                     {"beat_id": "beat-001", "text": "x",
                      "targets": [{"element_id": "a",
                                   "intent": "reveal"}]}]}
        assert "VISUAL_MISSING_RELATION" in _codes(
            _plan([_title(), scene, _pad_title()]))

    def test_plan_level_relational_types_without_rels(self):
        # 2 process sem nenhuma relationship em todo o plano → flaga
        proc = {"purpose": "p", "title": "S", "visual_type": "process",
                "visual_elements": [
                    {"id": f"s{i}", "kind": "step",
                     "text": f"Passo {i}", "icon": "gear"}
                    for i in range(3)],
                "narration_beats": [
                    {"beat_id": "beat-001", "text": "x",
                     "targets": [{"element_id": "s0",
                                  "intent": "reveal"}]}]}
        plan = _plan([_title(), copy.deepcopy(proc),
                      copy.deepcopy(proc)])
        assert "VISUAL_MISSING_RELATION" in _codes(plan)

    def test_key_points_plan_without_rels_is_fine(self):
        # tipos paralelos (key_points/summary) não exigem relações
        plan = _plan([_title(),
                      {"purpose": "p", "title": "K",
                       "visual_type": "key_points",
                       "visual_elements": [
                           {"id": f"k{i}", "kind": "concept",
                            "text": f"P{i}", "icon": "star"}
                           for i in range(3)],
                       "narration_beats": [
                           {"beat_id": "beat-001", "text": "x",
                            "targets": [{"element_id": "k0",
                                         "intent": "reveal"}]}]},
                      _pad_title()])
        assert "VISUAL_MISSING_RELATION" not in _codes(plan)


class TestLinterText:
    def test_long_label_flagged(self):
        scene = {"purpose": "p", "title": "S",
                 "visual_type": "key_points",
                 "visual_elements": [
                     {"id": "a", "kind": "concept",
                      "text": " ".join(["palavra"] * 12),
                      "icon": "star"},
                     {"id": "b", "kind": "concept", "text": "B",
                      "icon": "gear"},
                     {"id": "c", "kind": "concept", "text": "C",
                      "icon": "leaf"}],
                 "narration_beats": [
                     {"beat_id": "beat-001", "text": "x",
                      "targets": [{"element_id": "a",
                                   "intent": "reveal"}]}]}
        assert "VISUAL_TEXT_HEAVY" in _codes(
            _plan([_title(), scene, _pad_title()]))

    def test_scene_label_overload(self):
        els = [{"id": f"e{i}", "kind": "concept",
                "text": f"r{6 * i} " + " ".join(["termo"] * 6),
                "icon": "star"} for i in range(6)]
        for e in els:
            e["id"] = f"e{e['id'][3:]}"
        els = [{"id": f"e{i}", "kind": "concept",
                "text": " ".join(["termo"] * 6), "icon": "star"}
               for i in range(6)]
        scene = {"purpose": "p", "title": "S",
                 "visual_type": "split",
                 "visual_elements": els,
                 "narration_beats": [
                     {"beat_id": "beat-001", "text": "x",
                      "targets": [{"element_id": "e0",
                                   "intent": "reveal"}]}]}
        assert "VISUAL_LABEL_OVERLOAD" in _codes(
            _plan([_title(), scene, _pad_title()]))


class TestLinterIcons:
    def test_no_icons_flagged(self):
        scene = {"purpose": "p", "title": "S",
                 "visual_type": "key_points",
                 "visual_elements": [
                     {"id": f"k{i}", "kind": "concept",
                      "text": f"P{i}"} for i in range(3)],
                 "narration_beats": [
                     {"beat_id": "beat-001", "text": "x",
                      "targets": [{"element_id": "k0",
                                   "intent": "reveal"}]}]}
        assert "VISUAL_ICON_UNDERUSE" in _codes(
            _plan([_title(), scene, _pad_title()]))

    def test_one_icon_clears_underuse(self):
        scene = {"purpose": "p", "title": "S",
                 "visual_type": "key_points",
                 "visual_elements": [
                     {"id": "k0", "kind": "concept", "text": "P0",
                      "icon": "star"},
                     {"id": "k1", "kind": "concept", "text": "P1"},
                     {"id": "k2", "kind": "concept", "text": "P2"}],
                 "narration_beats": [
                     {"beat_id": "beat-001", "text": "x",
                      "targets": [{"element_id": "k0",
                                   "intent": "reveal"}]}]}
        assert "VISUAL_ICON_UNDERUSE" not in _codes(
            _plan([_title(), scene, _pad_title()]))

    def test_diagram_focal_needs_icon(self):
        scene = {"purpose": "p", "title": "S",
                 "visual_type": "diagram",
                 "visual_elements": [
                     {"id": "core", "kind": "concept", "text": "Núcleo"},
                     {"id": "a", "kind": "label", "text": "Parte A"},
                     {"id": "b", "kind": "label", "text": "Parte B"}],
                 "relationships": [
                     {"from": "a", "to": "core", "kind": "part_of"}],
                 "narration_beats": [
                     {"beat_id": "beat-001", "text": "x",
                      "targets": [{"element_id": "core",
                                   "intent": "reveal"}]}]}
        codes = _codes(_plan([_title(), scene, _pad_title()]))
        assert "VISUAL_NO_FOCAL_ELEMENT" in codes


class TestLinterDiversity:
    def test_three_consecutive_same_type_flagged(self):
        scenes = [_title()]
        for _ in range(3):
            scenes.append({"purpose": "p", "title": "S",
                           "visual_type": "key_points",
                           "visual_elements": [
                               {"id": "a", "kind": "concept",
                                "text": "A", "icon": "star"},
                               {"id": "b", "kind": "concept",
                                "text": "B", "icon": "gear"},
                               {"id": "c", "kind": "concept",
                                "text": "C", "icon": "leaf"}],
                           "narration_beats": [
                               {"beat_id": "beat-001", "text": "x",
                                "targets": [{"element_id": "a",
                                             "intent": "reveal"}]}]})
        # ids duplicados disparam semântico — só lint direto aqui
        assert "VISUAL_REPETITIVE_LAYOUT" in _codes(_plan(scenes))

    def test_two_consecutive_same_type_ok(self):
        proc = {"purpose": "p", "title": "S", "visual_type": "process",
                "visual_elements": [
                    {"id": "a", "kind": "step", "text": "A",
                     "icon": "star"},
                    {"id": "b", "kind": "step", "text": "B",
                     "icon": "gear"},
                    {"id": "c", "kind": "step", "text": "C",
                     "icon": "leaf"}],
                "relationships": [
                    {"from": "a", "to": "b", "kind": "sequence"},
                    {"from": "b", "to": "c", "kind": "sequence"}],
                "narration_beats": [
                    {"beat_id": "beat-001", "text": "x",
                     "targets": [{"element_id": "a",
                                  "intent": "reveal"}]}]}
        plan = _plan([_title(), proc, _pad_title()])
        assert "VISUAL_REPETITIVE_LAYOUT" not in _codes(plan)


class TestNarrationGap:
    def test_mid_scene_untargeted_beat_flagged(self):
        scene = {"purpose": "p", "title": "S",
                 "visual_type": "key_points",
                 "visual_elements": [
                     {"id": "a", "kind": "concept", "text": "A",
                      "icon": "star"},
                     {"id": "b", "kind": "concept", "text": "B",
                      "icon": "gear"},
                     {"id": "c", "kind": "concept", "text": "C",
                      "icon": "leaf"}],
                 "narration_beats": [
                     {"beat_id": "beat-001", "text": "x",
                      "targets": [{"element_id": "a",
                                   "intent": "reveal"}]},
                     {"beat_id": "beat-002", "text": "sem target"},
                     {"beat_id": "beat-003", "text": "final"}]}
        codes = _codes(_plan([_title(), scene, _pad_title()]))
        assert "NARRATION_VISUAL_GAP" in codes

    def test_final_beat_without_target_ok(self):
        scene = {"purpose": "p", "title": "S",
                 "visual_type": "key_points",
                 "visual_elements": [
                     {"id": "a", "kind": "concept", "text": "A",
                      "icon": "star"},
                     {"id": "b", "kind": "concept", "text": "B",
                      "icon": "gear"},
                     {"id": "c", "kind": "concept", "text": "C",
                      "icon": "leaf"}],
                 "narration_beats": [
                     {"beat_id": "beat-001", "text": "x",
                      "targets": [{"element_id": "a",
                                   "intent": "reveal"}]},
                     {"beat_id": "beat-002", "text": "fechamento"}]}
        assert "NARRATION_VISUAL_GAP" not in _codes(
            _plan([_title(), scene, _pad_title()]))


class TestLinterGateIntegration:
    def test_lint_issues_reach_repair_channel(self):
        plan = _plan([_title(),
                      {"purpose": "p", "title": "S",
                       "visual_type": "key_points",
                       "visual_elements": [
                           {"id": f"k{i}", "kind": "concept",
                            "text": f"P{i}"} for i in range(3)],
                       "narration_beats": [
                           {"beat_id": "beat-001", "text": "x",
                            "targets": [{"element_id": "k0",
                                         "intent": "reveal"}]}]},
                      _pad_title()])
        issues = validate_plan_collect(plan)
        assert any(i.get("code") == "VISUAL_ICON_UNDERUSE" and
                   i.get("phase") == "visual_quality" for i in issues)

    def test_all_goldens_lint_clean(self):
        for p in GOLDENS:
            assert lint_plan(p) == [], p["title"]

    def test_all_goldens_validate_end_to_end(self):
        for p in GOLDENS:
            validate_plan(p)  # schema+semântica+quality+preflight


# ── gramática de compilação (10B) ──────────────────────────────

class TestCompilerUnits:
    def test_icon_elements_compile_to_group_units(self):
        """Stack slots (three_column): elemento com icon →
        group{icon,label} — nunca shape vazio + label solto."""
        plan = next(p for p in GOLDENS
                    if any(s["visual_type"] == "summary"
                           for s in p["scenes"]))
        scenes = compile_storyboard_plan(plan)
        for sc in scenes:
            if sc.scene_spec["layout"]["type"] != "three_column":
                continue
            spec = sc.scene_spec
            shapes = [e for e in spec["elements"]
                      if e["type"] == "shape"]
            assert not shapes, "three_column não deve emitir cards"
            groups = [e for e in spec["elements"]
                      if e["type"] == "group"]
            icons = [e for e in spec["elements"]
                     if e["type"] == "icon"]
            assert groups and icons
            for g in groups:
                kids = g["children"]
                types = {next(e for e in spec["elements"]
                              if e["id"] == k)["type"] for k in kids}
                assert "icon" in types and "text" in types

    def test_no_bare_shape_in_stack_slots(self):
        """Regressão do baseline: nenhum shape sem label inlined em
        slots não-flow (left/center/right/visual/main/label)."""
        for plan in GOLDENS:
            for sc in compile_storyboard_plan(plan):
                spec = sc.scene_spec
                lt = spec["layout"]["type"]
                if lt in ("process", "timeline"):
                    continue  # flow slots: card+__t é válido
                shapes = [e["id"] for e in spec["elements"]
                          if e["type"] == "shape"]
                assert not shapes, \
                    f"{sc.scene_id}/{lt}: shape solto em stack slot"

    def test_icon_field_preserved_not_dropped(self):
        """O icon semântico do elemento chega ao SceneSpec como
        elemento icon dentro do grupo (baseline descartava)."""
        plan = _plan([_title(),
                      {"purpose": "p", "title": "S",
                       "visual_type": "key_points",
                       "visual_elements": [
                           {"id": "a", "kind": "concept", "text": "A",
                            "icon": "heart"},
                           {"id": "b", "kind": "concept", "text": "B",
                            "icon": "gear"},
                           {"id": "c", "kind": "concept", "text": "C",
                            "icon": "leaf"}],
                       "narration_beats": [
                           {"beat_id": "beat-001", "text": "x",
                            "targets": [{"element_id": "a",
                                         "intent": "reveal"}]}]},
                      _pad_title()])
        sc = compile_storyboard_plan(plan)[1]
        refs = {a["ref"] for a in sc.scene_spec["assets"]}
        assert refs == {"heart", "gear", "leaf"}
        grp = next(e for e in sc.scene_spec["elements"]
                   if e["id"] == "a")
        assert grp["type"] == "group"

    def test_process_icon_step_is_group_unit(self):
        plan = _plan([_title(),
                      {"purpose": "p", "title": "S",
                       "visual_type": "process",
                       "visual_elements": [
                           {"id": "a", "kind": "step", "text": "A",
                            "icon": "heart"},
                           {"id": "b", "kind": "step", "text": "B",
                            "icon": "gear"},
                           {"id": "c", "kind": "step", "text": "C"}],
                       "relationships": [
                           {"from": "a", "to": "b", "kind": "sequence"},
                           {"from": "b", "to": "c", "kind": "sequence"}],
                       "narration_beats": [
                           {"beat_id": "beat-001", "text": "x",
                            "targets": [{"element_id": "a",
                                         "intent": "reveal"}]}]},
                      _pad_title()])
        sc = compile_storyboard_plan(plan)[1]
        byid = {e["id"]: e for e in sc.scene_spec["elements"]}
        assert byid["a"]["type"] == "group"   # icon → unidade
        assert byid["c"]["type"] == "shape"   # sem icon → card flow
        # setas entre unidades/cards
        conns = [e for e in sc.scene_spec["elements"]
                 if e["type"] == "connector"]
        assert len(conns) == 2

    def test_comparison_emits_connector_and_no_cards(self):
        plan = next(p for p in GOLDENS
                    if any(s["visual_type"] == "comparison"
                           for s in p["scenes"]))
        sc = next(s for s in compile_storyboard_plan(plan)
                  if s.scene_spec["layout"]["type"] == "comparison")
        types = {e["type"] for e in sc.scene_spec["elements"]}
        assert "shape" not in types
        assert "connector" in types
        assert "group" in types

    def test_group_targets_stay_valid_effects(self):
        """Todo target concreto de sync tem tipo compatível com o
        efeito — espelha EFFECT_TARGET_TYPES do engine."""
        for plan in GOLDENS:
            for sc in compile_storyboard_plan(plan):
                if not sc.sync_plan:
                    continue
                types = {e["id"]: e["type"]
                         for e in sc.scene_spec["elements"]}
                allowed = {
                    "fade_up": {"text", "image", "shape", "svg", "icon",
                                "arrow", "connector", "chart", "group"},
                    "fade_in": {"text", "image", "shape", "svg", "icon",
                                "arrow", "connector", "chart", "group"},
                    "scale_in": {"text", "image", "shape", "svg",
                                 "icon", "chart", "group"},
                    "reveal": {"text", "image", "shape", "svg", "icon",
                               "chart", "group"},
                    "draw": {"connector", "arrow", "svg", "icon",
                             "shape"},
                    "count_up": {"text", "chart"},
                }
                for b in sc.sync_plan["bindings"]:
                    for a in b["actions"]:
                        assert types[a["target"]] in allowed[a["effect"]], \
                            f"{a} target {a['target']}:{types[a['target']]}"

    def test_deterministic_compilation(self):
        plan = GOLDENS[0]
        a = compile_storyboard_plan(plan)
        b = compile_storyboard_plan(plan)
        assert stable_json(a[1].scene_spec) == stable_json(b[1].scene_spec)
        assert stable_json(a[1].sync_plan) == stable_json(b[1].sync_plan)


class TestPreflightUnsupported:
    def test_draw_on_text_only_unit_rejected(self):
        """Elemento sem icon em stack slot → label(texto) → intent
        draw emite efeito draw em text → SYNC_EFFECT_UNSUPPORTED."""
        plan = _plan([_title(),
                      {"purpose": "p", "title": "S",
                       "visual_type": "key_points",
                       "visual_elements": [
                           {"id": "a", "kind": "concept", "text": "A"},
                           {"id": "b", "kind": "concept", "text": "B",
                            "icon": "gear"},
                           {"id": "c", "kind": "concept", "text": "C",
                            "icon": "leaf"}],
                       "narration_beats": [
                           {"beat_id": "beat-001", "text": "x",
                            "targets": [{"element_id": "a",
                                         "intent": "draw"}]}]},
                      _pad_title()])
        issues = validate_plan_collect(plan)
        assert any(i["code"] == "SYNC_EFFECT_UNSUPPORTED"
                   for i in issues)

    def test_draw_on_icon_bearing_unit_ok(self):
        """Elemento com icon → group(icon+label), primário = icon →
        draw desenha o ícone (válido)."""
        plan = _plan([_title(),
                      {"purpose": "p", "title": "S",
                       "visual_type": "key_points",
                       "visual_elements": [
                           {"id": "a", "kind": "concept", "text": "A",
                            "icon": "heart"},
                           {"id": "b", "kind": "concept", "text": "B",
                            "icon": "gear"},
                           {"id": "c", "kind": "concept", "text": "C",
                            "icon": "leaf"}],
                       "narration_beats": [
                           {"beat_id": "beat-001", "text": "x",
                            "targets": [{"element_id": "a",
                                         "intent": "draw"}]}]},
                      _pad_title()])
        assert not [i for i in validate_plan_collect(plan)
                    if i["code"] == "SYNC_EFFECT_UNSUPPORTED"]

    def test_draw_on_icon_ref_ok(self):
        plan = _plan([_title(),
                      {"purpose": "p", "title": "S",
                       "visual_type": "key_points",
                       "visual_elements": [
                           {"id": "a", "kind": "icon_ref",
                            "icon": "heart", "text": "Coração"},
                           {"id": "b", "kind": "concept", "text": "B",
                            "icon": "gear"},
                           {"id": "c", "kind": "concept", "text": "C",
                            "icon": "leaf"}],
                       "narration_beats": [
                           {"beat_id": "beat-001", "text": "x",
                            "targets": [{"element_id": "a",
                                         "intent": "draw"}]}]},
                      _pad_title()])
        assert validate_plan_collect(plan) == []


# ── score diagnóstico (§19) ────────────────────────────────────

class TestScore:
    def test_score_dimensions_present(self):
        s = score_plan(GOLDENS[0])
        assert set(s["dimensions"]) == {
            "focal_clarity", "information_density",
            "relationship_usage", "text_economy",
            "narration_alignment", "scene_diversity", "icon_coverage"}
        assert 0 <= s["total"] <= 100

    def test_rich_plan_scores_higher_than_sparse(self):
        rich = score_plan(GOLDENS[0])
        sparse = _plan([
            _title(),
            {"purpose": "p", "title": "S", "visual_type": "summary",
             "visual_elements": [
                 {"id": f"k{i}", "kind": "concept",
                  "text": f"P{i} " + " ".join(["termo"] * 8)}
                 for i in range(3)],
             "narration_beats": [{"beat_id": "beat-001",
                                  "text": "x"}]},
            _pad_title()])
        assert rich["total"] > score_plan(sparse)["total"]

    def test_compiled_goldens_score_high(self):
        """Estrutura compilada dos goldens ≥75 (planos puramente
        paralelos como key_points+summary perdem relationship_usage
        legitimamente — não é defeito)."""
        from planner.quality import score_scenespecs
        for p in GOLDENS:
            specs = [s.scene_spec
                     for s in compile_storyboard_plan(p)]
            s = score_scenespecs(specs)
            assert s["scope"] == "scenespec"
            assert s["total"] >= 75, (p["title"], s)

    def test_sparse_compiled_scores_lower_than_rich(self):
        """Spec estilo baseline (cards sem ícone/connector) pontua
        abaixo de spec compilada dos goldens."""
        from planner.quality import score_scenespecs
        sparse_specs = [{
            "layout": {"type": "three_column",
                       "slots": {"left": ["a"], "center": ["b"],
                                 "right": ["c"]}},
            "elements": [
                {"id": "a", "type": "shape"},
                {"id": "a__t", "type": "text",
                 "content": "um texto bem longo " + "x " * 12},
                {"id": "b", "type": "shape"},
                {"id": "c", "type": "shape"}]}]
        s_sparse = score_scenespecs(sparse_specs)["total"]
        s_gold = min(
            score_scenespecs(
                [s.scene_spec for s in compile_storyboard_plan(p)]
            )["total"] for p in GOLDENS)
        assert s_sparse < s_gold
