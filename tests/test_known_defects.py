"""Testes estritos de caracterizacao dos defeitos conhecidos.

Cada xfail e individual e rastreavel. Um XPASS inesperado e evento de revisao:
significa que o comportamento mudou e o defeito precisa ser reavaliado/fechado.
"""

from __future__ import annotations

import pytest

from motionlab.contracts.compile import compile_scene
from motionlab.contracts.loaders import ContractError, validate_brief, validate_sync_plan
from motionlab.director.rules import plan_with_rules
from motionlab.illustration import render as render_module
from motionlab.illustration.objects import render_object
from motionlab.illustration.render import render_scene
from motionlab.illustration.tokens import theme
from motionlab.sync.timeline import apply_sync_to_plan

from .factories import clone, measured_words, minimal_brief, plan_for_layout, sync_document


@pytest.mark.xfail(reason=(
    "DEFECT-CORE-001 | esperado: reveal.target inexistente rejeitado por ContractError; "
    "observado: validate_brief aceita alvo ausente; fase responsavel: F0.3"
), strict=True)
def test_defect_core_001_reveal_target_must_exist():
    brief = minimal_brief()
    brief["scenes"][0]["reveals"] = [{"target": "missing", "keyword": "sincronia"}]
    with pytest.raises(ContractError):
        validate_brief(brief)


@pytest.mark.xfail(reason=(
    "DEFECT-CORE-002 | esperado: keyword ausente da narracao rejeitada; "
    "observado: validate_brief aceita keyword sem ocorrencia literal; fase responsavel: F0.3"
), strict=True)
def test_defect_core_002_reveal_keyword_must_occur_in_narration():
    brief = minimal_brief()
    brief["scenes"][0]["reveals"] = [{"target": "b0", "keyword": "inexistente"}]
    with pytest.raises(ContractError):
        validate_brief(brief)


@pytest.mark.xfail(reason=(
    "DEFECT-CORE-003 | esperado: nenhum bloco textual descartado silenciosamente; "
    "observado: rules limita a quatro blocos sem diagnostico; fase responsavel: F2"
), strict=True)
def test_defect_core_003_rules_must_not_silently_discard_blocks():
    text = (
        "Introducao geral ao tema.\n\n"
        "alpha beta gamma delta; segundo elemento importante; terceiro elemento importante; "
        "quarto elemento importante; quinto elemento importante; sexto elemento importante"
    )
    brief = plan_with_rules(text)
    assert brief["scenes"][1]["layout"] == "cards_row"
    assert len(brief["scenes"][1]["blocks"]) == 6


@pytest.mark.xfail(reason=(
    "DEFECT-CORE-004 | esperado: objeto desconhecido falha fechado; "
    "observado: render_object desenha placeholder circular silencioso; fase responsavel: F1"
), strict=True)
def test_defect_core_004_unknown_object_must_fail_closed():
    with pytest.raises((KeyError, ValueError, ContractError)):
        render_object("not-in-vocabulary", theme("editorial-forest"), 10, 10, 20)


@pytest.mark.xfail(reason=(
    "DEFECT-CORE-005 | esperado: variante suportada ou rejeitada explicitamente; "
    "observado: qualquer string ate 24 chars passa e a variante e ignorada no render; fase responsavel: F1"
), strict=True)
def test_defect_core_005_unsupported_variant_must_not_be_accepted_and_ignored():
    brief = minimal_brief()
    brief["scenes"][0]["objects"][0]["variant"] = "definitely-unsupported"
    with pytest.raises(ContractError):
        validate_brief(brief)


@pytest.mark.xfail(reason=(
    "DEFECT-CORE-006 | esperado: todo alvo revelavel emite data-id no SVG; "
    "observado: steps/process e paineis/comparison nao carregam ids renderizaveis; fase responsavel: F1"
), strict=True)
def test_defect_core_006_every_revealable_target_must_emit_data_id():
    process_svg = render_scene(plan_for_layout("process"))
    comparison_svg = render_scene(plan_for_layout("comparison"))
    assert 'data-id="p0"' in process_svg
    assert 'data-id="p1"' in process_svg
    assert 'data-id="b0"' in comparison_svg
    assert 'data-id="b1"' in comparison_svg


@pytest.mark.xfail(reason=(
    "DEFECT-CORE-007 | esperado: reveal sem tempo medido nao permanece em at_ms=0; "
    "observado: apply_sync_to_plan preserva fallback zero quando o SyncPlan nao tem medicao; fase responsavel: F3"
), strict=True)
def test_defect_core_007_unmeasured_reveal_must_not_fall_back_to_zero():
    plan = plan_for_layout("cards_row")
    plan["reveals"] = [{"target": "b0", "at_ms": 0, "intent": "reveal"}]
    sync_scene = {"scene_id": "s01", "duration_ms": 2000, "reveals": []}
    try:
        updated = apply_sync_to_plan(plan, sync_scene)
    except ContractError:
        return
    remaining = [reveal for reveal in updated.get("reveals", []) if reveal["target"] == "b0"]
    assert not remaining


@pytest.mark.xfail(reason=(
    "DEFECT-CORE-008 | esperado: preview temporal deterministicamente seekable; "
    "observado: render_html usa animacao CSS wall-clock e nao existe render_scene_at; fase responsavel: F3"
), strict=True)
def test_defect_core_008_scene_rendering_must_be_time_seekable():
    assert callable(getattr(render_module, "render_scene_at", None))


@pytest.mark.xfail(reason=(
    "DEFECT-CORE-009 | esperado: duracao estimada de layout marcada com proveniencia explicita; "
    "observado: compile_scene grava estimate_duration_ms em duration_ms sem marcacao; fase responsavel: F3"
), strict=True)
def test_defect_core_009_estimated_duration_must_carry_explicit_provenance():
    brief = minimal_brief()
    plan = compile_scene(brief, brief["scenes"][0])
    assert plan.get("duration_provenance") == "estimated-layout"


@pytest.mark.xfail(reason=(
    "DEFECT-CORE-010 | esperado: blocks[].object fora do vocabulario rejeitado; "
    "observado: schema trata como string livre e validate_brief aceita; fase responsavel: F0.3"
), strict=True)
def test_defect_core_010_block_object_must_use_closed_vocabulary():
    brief = minimal_brief()
    brief["scenes"][0]["blocks"][0]["object"] = "dragon"
    with pytest.raises(ContractError):
        validate_brief(brief)


@pytest.mark.xfail(reason=(
    "DEFECT-CORE-011 | esperado: ids duplicados de blocos rejeitados; "
    "observado: verificacao em validate_brief e inerte e aceita duplicacao; fase responsavel: F0.3"
), strict=True)
def test_defect_core_011_duplicate_block_ids_must_be_rejected():
    brief = minimal_brief()
    duplicate = clone(brief["scenes"][0]["blocks"][0])
    brief["scenes"][0]["blocks"].append(duplicate)
    with pytest.raises(ContractError):
        validate_brief(brief)


@pytest.mark.xfail(reason=(
    "DEFECT-CORE-012 | esperado: ids alfanumericos validos nao quebram o render; "
    "observado: cards_row faz int(block['id'][-1]) e levanta ValueError para id sem digito final; fase responsavel: F1"
), strict=True)
def test_defect_core_012_valid_alphanumeric_block_id_must_render():
    plan = plan_for_layout("cards_row")
    plan["blocks"][0]["id"] = "card"
    svg = render_scene(plan)
    assert 'data-id="card"' in svg


@pytest.mark.xfail(reason=(
    "DEFECT-CORE-013 | esperado: layout desconhecido falha fechado no boundary interno; "
    "observado: render_layout cai silenciosamente em summary; fase responsavel: F1"
), strict=True)
def test_defect_core_013_unknown_layout_must_fail_closed():
    plan = plan_for_layout("cards_row")
    plan["layout"] = "freeform"
    with pytest.raises((KeyError, ValueError, ContractError)):
        render_scene(plan)


@pytest.mark.xfail(reason=(
    "DEFECT-CORE-014 | esperado: reveal.at_ms dentro de duration_ms conforme docs/CONTRACTS.md; "
    "observado: validate_sync_plan nao verifica o limite; fase responsavel: F0.3"
), strict=True)
def test_defect_core_014_sync_reveal_must_be_within_scene_duration():
    scene = {
        "scene_id": "s01",
        "duration_ms": 1000,
        "words": measured_words(),
        "reveals": [{"target": "b0", "at_ms": 1500, "keyword": "sincronia"}],
    }
    with pytest.raises(ContractError):
        validate_sync_plan(sync_document(scene))
