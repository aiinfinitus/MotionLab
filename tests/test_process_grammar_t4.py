"""Testes consolidados do T4_PROCESS_GRAMMAR_CLOSURE_GATE e T4-DIR-OBS-01."""

from __future__ import annotations

import re
import unicodedata

import pytest

from motionlab.contracts.compile import compile_scene
from motionlab.contracts.loaders import validate_brief, validate_scene_plan
from motionlab.director.router import DirectorRequest, DirectorRouter
from motionlab.director.rules import (
    DirectorInputError,
    _is_isolated_step_marker,
    plan_with_rules,
)


def _assert_contract_and_tokens(text: str, brief: dict) -> None:
    validate_brief(brief)
    for scene in brief["scenes"]:
        validate_scene_plan(compile_scene(brief, scene))
        assert len(scene["narration"]) <= 900
        assert len(scene["narration"].split()) <= 400
        assert not _is_isolated_step_marker(scene["narration"]), f"isolated marker: {scene['narration']!r}"
        if scene["layout"] == "process":
            assert len(scene.get("steps", [])) <= 6
            assert all("index" not in st for st in scene.get("steps", []))
    assert " ".join(s["narration"] for s in brief["scenes"]).split() == text.split()
    assert DirectorRouter(mode="offline").plan(DirectorRequest(text=text)).brief == brief


# ---------------------------------------------------------------------------
# 1. R4IA-FIND-002 — decimais line-initial nao sao marcadores de processo
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text",
    [
        "3.14 foi o valor medido.",
        "3.14 foi o valor medido.\n\n4.2 foi a medida restante.",
        "1.200 unidades foram entregues no trimestre.",
        "1.2.3 foi a versao publicada do pacote.",
        "1.a secao nao representa etapa numerada.",
        "2024.03 marcou a data registrada.\n\n10.30 foi o horario observado.",
        "1.5 mg foi a dose.\n\n12.50 foi o preco.\n\n2.5x foi a repeticao.",
    ],
)
def test_r4ia_find_002_decimals_and_non_markers_never_become_process(text):
    brief = plan_with_rules(text)
    _assert_contract_and_tokens(text, brief)
    assert all(s["layout"] != "process" for s in brief["scenes"])
    assert not [st for s in brief["scenes"] for st in s.get("steps", [])]


def test_r4ia_find_002_ten_blankline_decimals_remain_non_process():
    text = (
        "Introducao.\n\n"
        "3.14 foi o valor.\n\n"
        "2024.03 marcou a data registrada.\n\n"
        "10.30 foi o horario observado.\n\n"
        "1.5 mg foi a dose.\n\n"
        "12.50 foi o preco observado.\n\n"
        "2.5x foi a repeticao medida.\n\n"
        "9.99 foi o total auditado.\n\n"
        "8.8 encerrou a serie final.\n\n"
        "4.2 foi a medida restante.\n\n"
        "7.1 concluiu a amostra."
    )
    brief = plan_with_rules(text)
    _assert_contract_and_tokens(text, brief)
    assert all(s["layout"] != "process" for s in brief["scenes"])
    assert not [st for s in brief["scenes"] for st in s.get("steps", [])]


def test_r4ia_find_002_singleline_decimals_over_900_remain_non_process():
    text = "\n".join(
        "3.14 foi o valor medido com referencia " + " ".join(["contexto"] * 30) + "."
        for _ in range(4)
    )
    assert len(text) > 900
    brief = plan_with_rules(text)
    _assert_contract_and_tokens(text, brief)
    assert all(s["layout"] != "process" for s in brief["scenes"])
    assert not [st for s in brief["scenes"] for st in s.get("steps", [])]


def test_r4ia_find_002_real_steps_mixed_with_decimals_stay_accurate():
    text = (
        "Introducao com 3.14 de margem.\n\n"
        "3.14 foi o valor de referencia medido.\n\n"
        "1. Preparar o ambiente com 1.5 mg.\n"
        "2. Registrar 2.5x de repeticao final."
    )
    brief = plan_with_rules(text)
    _assert_contract_and_tokens(text, brief)
    assert [s["layout"] for s in brief["scenes"]] == ["title", "big_stat", "process"]
    assert [
        f"{st['title']} {st['meta']}".strip() for st in brief["scenes"][2]["steps"]
    ] == [
        "Preparar o ambiente com 1.5 mg",
        "Registrar 2.5x de repeticao final",
    ]


# ---------------------------------------------------------------------------
# 2. R5IA-FIND-001 — prefixo longo + \n simples + 1 etapa unica (soma > 900)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("sep,punct", [("\n", "."), ("\r\n", "."), ("\n", "!"), ("\n", "?"), ("\n", "")])
def test_r5ia_find_001_prefix_plus_single_step_singleline_matches_blankline(sep, punct):
    intro = "Introducao detalhada " + " ".join(["contexto"] * 55) + punct
    step = "1. Etapa 1 executada com " + " ".join(["medicao"] * 55) + "."
    assert len(intro) <= 900 and len(step) <= 900
    single = f"{intro}{sep}{step}"
    blank = f"{intro}\n\n{step}"
    assert len(single) > 900

    b_single = plan_with_rules(single)
    b_blank = plan_with_rules(blank)
    _assert_contract_and_tokens(single, b_single)
    _assert_contract_and_tokens(blank, b_blank)
    assert [s["layout"] for s in b_single["scenes"]] == ["title", "process"]
    assert [s["layout"] for s in b_blank["scenes"]] == ["title", "process"]
    assert [st["title"] for s in b_single["scenes"] for st in s.get("steps", [])] == [
        st["title"] for s in b_blank["scenes"] for st in s.get("steps", [])
    ]


def test_r5ia_find_001_long_intro_over_900_plus_short_step_matches_blankline():
    intro = "Introducao " + " ".join(["contexto"] * 109) + "."
    step = "1. Etapa curta executada."
    assert len(intro) > 900
    single = f"{intro}\n{step}"
    blank = f"{intro}\n\n{step}"
    b_single = plan_with_rules(single)
    b_blank = plan_with_rules(blank)
    _assert_contract_and_tokens(single, b_single)
    _assert_contract_and_tokens(blank, b_blank)
    assert [s["layout"] for s in b_single["scenes"]] == [s["layout"] for s in b_blank["scenes"]]
    assert b_single["scenes"][-1]["layout"] == "process"
    assert [st["title"] for st in b_single["scenes"][-1]["steps"]] == ["Etapa curta executada"]


# ---------------------------------------------------------------------------
# 3. R5IA-FIND-002 — etapa unica >900 / >400w e marcadores isolados
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text",
    [
        "1. Etapa unica com " + " ".join(["medicao"] * 120) + ".",
        "Introducao.\n\n1. Etapa unica com " + " ".join(["medicao"] * 120) + ".",
        "1. " + " ".join(["a"] * 400),
        "Introducao.\n\n1. " + " ".join(["a"] * 400),
        "Step 1 " + " ".join(["measurement"] * 120) + ".",
        "Primeiro " + " ".join(["medicao"] * 120) + ".",
        "1.",
        "1.   ",
        "1)\n2. Etapa valida.",
        "Introducao.\n\n1.\n2. Etapa valida.",
    ],
)
def test_r5ia_find_002_overlong_single_step_and_isolated_markers_fail_closed(text):
    with pytest.raises(DirectorInputError, match="etapa numerada sem conteudo representavel"):
        plan_with_rules(text)


def test_r5ia_find_002_multi_sentence_single_step_over_900_never_isolates_marker():
    sent1 = "1. " + " ".join(["primeira"] * 60) + "."
    sent2 = " ".join(["segunda"] * 60) + "."
    text = f"{sent1} {sent2}"
    assert len(text) > 900
    brief = plan_with_rules(text)
    _assert_contract_and_tokens(text, brief)
    assert all(s["narration"].strip() != "1." for s in brief["scenes"])
    assert brief["scenes"][0]["narration"].startswith("1. primeira")


def test_r5ia_find_002_overlong_unbreakable_word_in_step_still_reports_word_limit():
    with pytest.raises(DirectorInputError, match="palavra excede"):
        plan_with_rules("1. " + "a" * 901)


# ---------------------------------------------------------------------------
# 4. Metamorficos: Unicode, CRLF, datas, horarios, medidas, step multi-digito
# ---------------------------------------------------------------------------
def test_metamorphic_unicode_nfd_nfc_parity_for_process_with_prefix():
    word_nfc = unicodedata.normalize("NFC", "Configuração")
    word_nfd = unicodedata.normalize("NFD", "Configuração")
    intro_tpl = "Introdução " + " ".join(["{w}"] * 42) + "."
    step_tpl = "1. Etapa de {w} " + " ".join(["medição"] * 35) + "."
    text_nfc = f"{intro_tpl.format(w=word_nfc)}\n{step_tpl.format(w=word_nfc)}"
    text_nfd = f"{intro_tpl.format(w=word_nfd)}\n{step_tpl.format(w=word_nfd)}"
    b_nfc = plan_with_rules(text_nfc)
    b_nfd = plan_with_rules(text_nfd)
    _assert_contract_and_tokens(text_nfc, b_nfc)
    _assert_contract_and_tokens(text_nfd, b_nfd)
    assert [s["layout"] for s in b_nfc["scenes"]] == [s["layout"] for s in b_nfd["scenes"]] == ["title", "process"]
    # Source bytes preserved without altering NFD narration
    assert word_nfd.encode("utf-8") in b_nfd["scenes"][1]["narration"].encode("utf-8")


@pytest.mark.parametrize(
    "text",
    [
        "11/03/2026 marcou a auditoria.\n\n23:59 encerrou a janela.",
        "R$ 12,50 foi o custo unitario.\n\n10,5 km foi a distancia medida.",
        "2026-12-26 foi a data final.\n\n08:15 abriu a sessao.",
        "1.7 m foi a altura.\n\n9.99% foi a variacao observada.",
    ],
)
def test_metamorphic_dates_times_currency_and_measures_are_not_process(text):
    brief = plan_with_rules(text)
    _assert_contract_and_tokens(text, brief)
    assert all(s["layout"] != "process" for s in brief["scenes"])


def test_step_10_marker_parsed_cleanly_without_leaving_zero():
    text = "Introducao.\n\nStep 10 validate measured output."
    brief = plan_with_rules(text)
    _assert_contract_and_tokens(text, brief)
    assert brief["scenes"][1]["layout"] == "process"
    assert [st["title"] for st in brief["scenes"][1]["steps"]] == ["validate measured output"]


def test_indented_numeric_marker_and_crlf_process_preserved():
    text = "Introducao.\r\n\r\n  1. Primeiro ponto.\r\n\t2. Segundo ponto."
    brief = plan_with_rules(text)
    _assert_contract_and_tokens(text, brief)
    assert brief["scenes"][1]["layout"] == "process"
    assert [st["title"] for st in brief["scenes"][1]["steps"]] == ["Primeiro ponto", "Segundo ponto"]


def test_determinism_on_all_remediated_shapes():
    samples = [
        "3.14 foi o valor medido.\n\n4.2 foi a medida restante.",
        "Introducao " + " ".join(["contexto"] * 60) + ".\n1. Etapa com " + " ".join(["medicao"] * 40) + ".",
        "Introducao.\n\nComparamos velocidade versus precisao nesta rodada.",
    ]
    for sample in samples:
        assert plan_with_rules(sample) == plan_with_rules(sample)


# ---------------------------------------------------------------------------
# 5. T4-DIR-OBS-01 — comparison gera blocks[] nao vazios
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "body,expected_left,expected_right",
    [
        ("Comparamos receita versus custo nesta analise.", "Comparamos receita", "custo nesta analise"),
        ("Processo manual vs. automacao deterministica.", "Processo manual", "automacao deterministica"),
        ("Qualidade against velocidade no fluxo offline.", "Qualidade", "velocidade no fluxo offline"),
    ],
)
def test_t4_dir_obs_01_comparison_populates_two_non_empty_blocks(body, expected_left, expected_right):
    text = f"Introducao ao tema.\n\n{body}"
    brief = plan_with_rules(text)
    _assert_contract_and_tokens(text, brief)
    comp = brief["scenes"][1]
    assert comp["layout"] == "comparison"
    blocks = comp.get("blocks", [])
    assert len(blocks) == 2
    assert blocks[0]["title"] == expected_left
    assert blocks[1]["title"] == expected_right
    assert all(b["id"] and b["title"] and len(b["title"]) <= 60 for b in blocks)


def test_t4_dir_obs_01_comparison_fallback_when_keyword_leading():
    text = "Introducao ao tema.\n\nComparando criterios claros, metas reais."
    brief = plan_with_rules(text)
    _assert_contract_and_tokens(text, brief)
    comp = brief["scenes"][1]
    assert comp["layout"] == "comparison"
    assert len(comp.get("blocks", [])) >= 1
    assert all(b["title"] for b in comp["blocks"])


def test_rules_narration_preserves_zero_isolated_markers_with_regex_sweep():
    text = "1. " + " ".join(["etapa"] * 10) + ".\n2. " + " ".join(["passo"] * 10) + "."
    brief = plan_with_rules(text)
    _assert_contract_and_tokens(text, brief)
    for scene in brief["scenes"]:
        assert not re.fullmatch(r"\s*\d+[.)]\s*", scene["narration"])


# ---------------------------------------------------------------------------
# 6. T4-R1 (T4IA-FIND-001) — preservacao exata de separadores apos marcadores
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("sep", [" ", "\t", "\n", "\r\n", "\u00a0"])
@pytest.mark.parametrize("marker", ["1.", "1)", "Primeiro", "Step 10"])
def test_t4_r1_multisentence_step_over_900_preserves_separator_and_process_layout(sep, marker):
    body = " ".join(["primeira"] * 60) + ". " + " ".join(["segunda"] * 60) + "."
    text = f"Introducao.\n\n{marker}{sep}{body}"
    assert len(f"{marker}{sep}{body}") > 900
    brief = plan_with_rules(text)
    _assert_contract_and_tokens(text, brief)
    assert [s["layout"] for s in brief["scenes"]] == ["title", "process", "cards_row"]
    step_scene = brief["scenes"][1]
    assert step_scene["narration"].startswith(f"{marker}{sep}primeira")
    assert len(step_scene["steps"]) == 1
    assert step_scene["steps"][0]["title"].startswith("primeira")


@pytest.mark.parametrize("sep", ["\n", "\r\n", "\u00a0"])
def test_t4_r1_standalone_multisentence_step_over_900_never_fuses_tokens(sep):
    text = f"1.{sep}" + " ".join(["primeira"] * 60) + ". " + " ".join(["segunda"] * 60) + "."
    assert len(text) > 900
    brief = plan_with_rules(text)
    _assert_contract_and_tokens(text, brief)
    assert brief["scenes"][0]["narration"].startswith(f"1.{sep}primeira")


@pytest.mark.parametrize("sep", [" ", "\t", "\n", "\r\n", "\u00a0"])
def test_t4_r1_multisentence_step_over_400_words_preserves_separator(sep):
    text = f"1.{sep}" + " ".join(["a"] * 210) + ". " + " ".join(["b"] * 210) + "."
    assert len(text.split()) > 400
    brief = plan_with_rules(text)
    _assert_contract_and_tokens(text, brief)
    assert brief["scenes"][0]["narration"].startswith(f"1.{sep}a")


@pytest.mark.parametrize("sep", ["\n", "\r\n", "\u00a0"])
def test_t4_r1_single_step_char_and_word_boundaries_remain_exact_and_fail_closed(sep):
    exact_chars = f"1.{sep}" + "a" * (900 - len(f"1.{sep}"))
    assert len(exact_chars) == 900
    b_chars = plan_with_rules(exact_chars)
    _assert_contract_and_tokens(exact_chars, b_chars)
    assert [s["layout"] for s in b_chars["scenes"]] == ["process"]

    over_chars = f"1.{sep}" + "a" * (901 - len(f"1.{sep}"))
    assert len(over_chars) == 901
    with pytest.raises(DirectorInputError, match="etapa numerada sem conteudo representavel"):
        plan_with_rules(over_chars)

    exact_words = f"1.{sep}" + " ".join(["a"] * 399)
    assert len(exact_words.split()) == 400
    b_words = plan_with_rules(exact_words)
    _assert_contract_and_tokens(exact_words, b_words)
    assert [s["layout"] for s in b_words["scenes"]] == ["process"]

    over_words = f"1.{sep}" + " ".join(["a"] * 400)
    assert len(over_words.split()) == 401
    with pytest.raises(DirectorInputError, match="etapa numerada sem conteudo representavel"):
        plan_with_rules(over_words)


@pytest.mark.parametrize("text", ["1.\n   ", "1.\r\n...", "1.\u00a0", "Introducao.\n\nPrimeiro\n   "])
def test_t4_r1_isolated_markers_with_non_space_whitespace_still_fail_closed(text):
    with pytest.raises(DirectorInputError, match="etapa numerada sem conteudo representavel"):
        plan_with_rules(text)


# ---------------------------------------------------------------------------
# 7. T4-R2 (T4R1IA-FIND-001) — fronteiras fisicas de etapas sem captura por \s*
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text",
    [
        "1.\n  2. Etapa dois indentada.",
        "1.\n\t2. Etapa dois com tab.",
        "Introducao.\n\n1.\n  2. Etapa dois indentada.",
        "1.\n  2. " + " ".join(["primeira"] * 60) + ". " + " ".join(["segunda"] * 60) + ".",
        "Introducao.\n\n1.\n  2. " + " ".join(["primeira"] * 60) + ". " + " ".join(["segunda"] * 60) + ".",
        "Primeiro\n  Segundo passo valido.",
        "1.   \n   2. Etapa dois valida.",
        "1.\n\u00a02. Etapa dois nbsp.",
        "1.\r\n\t2. Etapa dois crlf tab.",
        "1.\n  2.\n  3. Etapa tres.",
        "1.\n  2. Etapa valida.\n\nParagrafo comum seguinte.",
    ],
)
def test_t4_r2_empty_step_before_indented_next_step_fails_closed(text):
    with pytest.raises(DirectorInputError, match="etapa numerada sem conteudo representavel"):
        plan_with_rules(text)


@pytest.mark.parametrize("eol", ["\n", "\r\n"])
@pytest.mark.parametrize("indent", ["  ", "\t", "\u00a0"])
def test_t4_r2_valid_indented_steps_preserve_boundaries_and_order(eol, indent):
    text = f"1. Primeira etapa.{eol}{indent}2. Segunda etapa."
    brief = plan_with_rules(text)
    _assert_contract_and_tokens(text, brief)
    assert [s["layout"] for s in brief["scenes"]] == ["process"]
    assert [st["title"] for st in brief["scenes"][0]["steps"]] == [
        "Primeira etapa",
        "Segunda etapa",
    ]


@pytest.mark.parametrize("eol", ["\n", "\r\n"])
@pytest.mark.parametrize("indent", ["  ", "\t", "\u00a0"])
def test_t4_r2_valid_multiline_indented_body_over_900_preserves_exact_separator(eol, indent):
    body = " ".join(["primeira"] * 60) + ". " + " ".join(["segunda"] * 60) + "."
    text = f"Introducao.{eol}{eol}1.{eol}{indent}{body}"
    brief = plan_with_rules(text)
    _assert_contract_and_tokens(text, brief)
    assert [s["layout"] for s in brief["scenes"]] == ["title", "process", "cards_row"]
    step_scene = brief["scenes"][1]
    assert step_scene["narration"].startswith(f"1.{eol}{indent}primeira")
    assert [st["title"] for st in step_scene["steps"]] == ["primeira primeira primeira primeira"]


@pytest.mark.parametrize("sep", [" ", "\n", "\r\n\t", "\u00a0"])
def test_t4_r2_exact_char_and_word_boundaries_899_900_901_and_399_400_401(sep):
    for length in (899, 900):
        txt = f"1.{sep}" + "a" * (length - len(f"1.{sep}"))
        assert len(txt) == length
        brief = plan_with_rules(txt)
        _assert_contract_and_tokens(txt, brief)
        assert [s["layout"] for s in brief["scenes"]] == ["process"]

    over_chars = f"1.{sep}" + "a" * (901 - len(f"1.{sep}"))
    assert len(over_chars) == 901
    with pytest.raises(DirectorInputError, match="etapa numerada sem conteudo representavel"):
        plan_with_rules(over_chars)

    for count in (399, 400):
        txt = f"1.{sep}" + " ".join(["a"] * (count - 1))
        assert len(txt.split()) == count
        brief = plan_with_rules(txt)
        _assert_contract_and_tokens(txt, brief)
        assert [s["layout"] for s in brief["scenes"]] == ["process"]

    over_words = f"1.{sep}" + " ".join(["a"] * 400)
    assert len(over_words.split()) == 401
    with pytest.raises(DirectorInputError, match="etapa numerada sem conteudo representavel"):
        plan_with_rules(over_words)

