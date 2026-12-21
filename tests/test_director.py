"""Testes do diretor: regras, adaptadores fakeados, roteador e score."""

from __future__ import annotations

import json
import re
import unicodedata
import urllib.error

import pytest

from motionlab.contracts.loaders import validate_brief
from motionlab.director import cloud as cloud_adapter
from motionlab.director import local as local_adapter
from motionlab.director.quality import score_brief
from motionlab.director.router import DirectorRequest, DirectorRouter, modes
from motionlab.director.rules import DirectorInputError, plan_with_rules

from .factories import clone, minimal_brief


def _openai_response(brief: dict) -> dict:
    return {"choices": [{"message": {"content": json.dumps(brief, ensure_ascii=False)}}]}


def _valid_rich_brief() -> dict:
    return minimal_brief()


def _valid_sparse_brief() -> dict:
    brief = minimal_brief()
    scene = brief["scenes"][0]
    scene["narration"] = "curto"
    scene["layout"] = "title"
    for key in ("blocks", "objects", "reveals"):
        scene.pop(key, None)
    return brief


def _blankline_numbered_process(count: int, *, intro: bool = True) -> str:
    prefix = "Introducao.\n\n" if intro else ""
    return prefix + "\n\n".join(f"{index}. Etapa {index} executada." for index in range(1, count + 1))


class _FakeHTTPResponse:
    def __init__(self, payload: dict, status: int = 200):
        self.payload = payload
        self.status = status

    def read(self) -> bytes:
        return json.dumps(self.payload, ensure_ascii=False).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


# -- rules -------------------------------------------------------------------


def test_modes_are_documented_and_closed():
    assert modes() == ("offline", "hibrido", "nuvem")


def test_rules_generate_contract_valid_brief_offline():
    text = (
        "Este video explica tempo, custo e processo para uma equipe.\n\n"
        "A sincronia medida evita legenda adiantada e imagem fora do tempo."
    )
    brief = plan_with_rules(text)
    validate_brief(brief)
    assert brief["language"] == "pt-BR"
    assert brief["format"] == "16:9"
    assert brief["scenes"][0]["layout"] == "title"


def test_rules_are_deterministic_for_same_input():
    text = "Tempo e custo importam. A sincronia medida organiza o video."
    assert plan_with_rules(text) == plan_with_rules(text)


def test_rules_choose_reveal_keywords_from_the_actual_scene_narration_after_truncation():
    text = "Introducao.\n\n" + "palavra pequena. " * 80 + " tempo custo processo"
    brief = plan_with_rules(text)
    validate_brief(brief)
    for scene in brief["scenes"]:
        narration = scene["narration"].lower()
        for reveal in scene.get("reveals", []):
            assert reveal["keyword"] in narration


def test_rules_detect_big_stat_layout_for_numeric_scene():
    text = "Introducao ao tema.\n\nO crescimento foi 42% no periodo medido."
    brief = plan_with_rules(text)
    assert brief["scenes"][1]["layout"] == "big_stat"
    assert brief["scenes"][1]["stat"]["value"] == "42%"


def test_rules_detect_comparison_layout():
    text = "Introducao ao tema.\n\nComparamos receita versus custo nesta analise."
    brief = plan_with_rules(text)
    assert brief["scenes"][1]["layout"] == "comparison"


def test_rules_detect_process_layout():
    text = "Introducao ao tema.\n\n1. medir o audio\n2. aplicar o tempo\n3. validar o resultado"
    brief = plan_with_rules(text)
    assert brief["scenes"][1]["layout"] == "process"
    assert brief["scenes"][1]["steps"]


def test_rules_detect_quote_layout():
    text = 'Introducao ao tema.\n\n"A sincronia medida muda o resultado"'
    brief = plan_with_rules(text)
    assert brief["scenes"][1]["layout"] == "quote"


def test_rules_suggest_only_vocabulary_objects():
    text = "Introducao.\n\nTempo, custo, crescimento e seguranca aparecem no mesmo contexto."
    brief = plan_with_rules(text)
    validate_brief(brief)
    for scene in brief["scenes"]:
        for obj in scene.get("objects", []):
            assert obj["kind"] in {
                "clock", "coin", "chart", "people", "scales", "document", "device",
                "shield", "rocket", "building", "bulb", "gear", "brain", "map",
            }


def test_rules_cap_scene_count_without_dropping_all_overflow_text():
    text = "\n\n".join(f"Paragrafo {index} com conteudo suficiente." for index in range(12))
    brief = plan_with_rules(text)
    assert len(brief["scenes"]) == 8
    assert "Paragrafo 8" in brief["scenes"][-1]["narration"]
    assert "Paragrafo 11" in brief["scenes"][-1]["narration"]


def test_rules_generate_valid_keyword_for_nfd_combining_mark():
    word = unicodedata.normalize("NFD", "sincronía")
    text = f"Introducao.\n\nO {word} medido permanece visivel e o {word} organiza valor."
    brief = plan_with_rules(text)
    validate_brief(brief)
    keywords = [reveal["keyword"] for reveal in brief["scenes"][1].get("reveals", [])]
    assert keywords
    assert "sincroni" not in keywords
    expected = unicodedata.normalize("NFC", word.lower())
    assert any(unicodedata.normalize("NFC", keyword) == expected for keyword in keywords)


@pytest.mark.parametrize("word", ["q\u0301uickly", "q\u0301\u0323uickly"])
def test_rules_generate_valid_keyword_for_combining_mark_without_precomposed_form(word):
    assert "\u0301" in unicodedata.normalize("NFC", word)
    text = f"Introducao.\n\nO {word} mede valor."
    brief = plan_with_rules(text)
    validate_brief(brief)
    keywords = [reveal["keyword"] for reveal in brief["scenes"][1].get("reveals", [])]
    expected = unicodedata.normalize("NFC", word.lower())
    assert any(unicodedata.normalize("NFC", keyword) == expected for keyword in keywords)


@pytest.mark.parametrize("size", [39, 40, 41, 60, 120])
def test_rules_enforce_keyword_maxlength_without_truncation(size):
    word = "a" * size
    text = f"Introducao.\n\nO {word} permanece visivel e organiza valor."
    brief = plan_with_rules(text)
    validate_brief(brief)
    keywords = [
        reveal["keyword"]
        for scene in brief["scenes"]
        for reveal in scene.get("reveals", [])
    ]
    assert keywords
    assert all(2 <= len(keyword) <= 40 for keyword in keywords)
    if size <= 40:
        assert word in keywords
    else:
        assert word not in keywords
        assert not any(set(keyword) == {"a"} for keyword in keywords)


def test_rules_choose_valid_alternative_when_longest_word_exceeds_keyword_limit():
    word = "a" * 57
    text = f"Introducao.\n\nO {word} sincronia permanece visivel."
    brief = plan_with_rules(text)
    validate_brief(brief)
    keywords = [
        reveal["keyword"]
        for scene in brief["scenes"]
        for reveal in scene.get("reveals", [])
    ]
    assert keywords
    assert word not in keywords
    assert all(len(keyword) <= 40 for keyword in keywords)
    assert any(keyword in {"sincronia", "permanece", "visivel"} for keyword in keywords)


def test_rules_omit_reveals_when_scene_has_no_contract_candidates():
    text = "Introducao.\n\nUm ovo, tu, eu."
    brief = plan_with_rules(text)
    validate_brief(brief)
    scene = brief["scenes"][1]
    assert scene["layout"] == "cards_row"
    assert scene.get("blocks")
    assert "reveals" not in scene


def test_rules_keywords_respect_punctuation_word_boundaries():
    text = "Introducao.\n\n(sincronia), medida; organiza: valor!"
    brief = plan_with_rules(text)
    validate_brief(brief)
    scene = brief["scenes"][1]
    assert scene["narration"] == "(sincronia), medida; organiza: valor!"
    keywords = [reveal["keyword"] for reveal in scene.get("reveals", [])]
    assert "sincronia" in keywords


def test_rules_generate_valid_brief_for_casefold_expansion_text():
    text = "Introducao.\n\nA Straße medida permanece visivel."
    brief = plan_with_rules(text)
    validate_brief(brief)
    assert brief["scenes"][1]["narration"] == "A Straße medida permanece visivel."


@pytest.mark.parametrize(
    "language,text",
    [
        ("pt-BR", "Introducao.\n\nO sincroni\u0301a medido permanece visivel e o sincroni\u0301a organiza valor."),
        ("en-US", "Introduction.\n\nThe measurement synchronization remains visible and organizes value."),
        ("es-ES", "Introduccion.\n\nLa configuracio\u0301n medida permanece visible y organiza valor."),
    ],
)
def test_rules_generate_valid_briefs_for_supported_languages(language, text):
    brief = plan_with_rules(text, language)
    validate_brief(brief)


def test_rules_preserve_source_narration_bytes_and_are_deterministic_for_unicode_input():
    word = unicodedata.normalize("NFD", "sincronía")
    text = f"Introducao.\n\nO {word} medido permanece visivel e o {word} organiza valor."
    brief = plan_with_rules(text)
    validate_brief(brief)
    intro, body = text.split("\n\n")
    assert brief["scenes"][0]["narration"].encode("utf-8") == intro.encode("utf-8")
    assert brief["scenes"][1]["narration"].encode("utf-8") == body.encode("utf-8")
    for _ in range(7):
        assert plan_with_rules(text) == brief


@pytest.mark.parametrize(
    "step_text,expected_titles",
    [
        ("1. Primeiro passo importante.", ["Primeiro passo importante"]),
        ("1) Primeiro passo importante.", ["Primeiro passo importante"]),
        ("Primeiro passo importante.", ["passo importante"]),
        ("Step 1 configure the process.", ["configure the process"]),
    ],
)
def test_rules_process_steps_are_contract_valid_without_index(step_text, expected_titles):
    brief = plan_with_rules(f"Introducao.\n\n{step_text}")
    validate_brief(brief)
    scene = brief["scenes"][1]
    assert scene["layout"] == "process"
    assert [step["title"] for step in scene["steps"]] == expected_titles
    assert all(set(step) == {"id", "title", "meta"} for step in scene["steps"])


def test_rules_process_multiline_detection_and_extraction_use_the_same_steps():
    text = "Introducao.\n\n1. Preparar sincronia.\n2. Medir resultado."
    brief = plan_with_rules(text)
    validate_brief(brief)
    scene = brief["scenes"][1]
    assert scene["layout"] == "process"
    assert [step["title"] for step in scene["steps"]] == [
        "Preparar sincronia",
        "Medir resultado",
    ]
    assert all("index" not in step for step in scene["steps"])


def test_rules_process_only_input_can_start_with_process_when_no_introduction_exists():
    brief = plan_with_rules("1. Preparar sincronia.\n2. Medir resultado.")
    validate_brief(brief)
    assert brief["scenes"][0]["layout"] == "process"
    titles = [step["title"] for scene in brief["scenes"] for step in scene.get("steps", [])]
    assert titles == ["Preparar sincronia", "Medir resultado"]


def test_rules_process_steps_over_schema_cardinality_are_segmented_without_loss():
    lines = [f"{index}. Etapa {index}." for index in range(1, 8)]
    brief = plan_with_rules("Introducao.\n\n" + "\n".join(lines))
    validate_brief(brief)
    process_scenes = [scene for scene in brief["scenes"] if scene["layout"] == "process"]
    titles = [step["title"] for scene in process_scenes for step in scene["steps"]]
    assert titles == [f"Etapa {index}" for index in range(1, 8)]
    assert all(len(scene["steps"]) <= 6 for scene in process_scenes)
    assert all("index" not in step for scene in process_scenes for step in scene["steps"])


def test_rules_mixed_process_beyond_eight_scene_capacity_fails_closed_without_step_loss():
    lines = [f"{index}. Etapa {index}." for index in range(1, 49)]
    with pytest.raises(DirectorInputError, match="capacidade conjunta"):
        plan_with_rules("Introducao.\n\n" + "\n".join(lines))


def test_rules_blankline_process_compaction_preserves_minimal_eight_steps():
    text = _blankline_numbered_process(8)
    brief = plan_with_rules(text)
    validate_brief(brief)
    assert len(brief["scenes"]) == 8
    titles = [step["title"] for scene in brief["scenes"] for step in scene.get("steps", [])]
    assert titles == [f"Etapa {index} executada" for index in range(1, 9)]
    compacted = [scene for scene in brief["scenes"] if "\n8." in scene["narration"]]
    assert compacted
    assert " 8." not in compacted[0]["narration"]
    assert " ".join(scene["narration"] for scene in brief["scenes"]).split() == text.split()


@pytest.mark.parametrize("count,intro", [(6, True), (7, True), (9, True), (12, True), (20, True), (9, False), (12, False)])
def test_rules_blankline_process_compaction_preserves_step_count_order_and_cardinality(count, intro):
    text = _blankline_numbered_process(count, intro=intro)
    brief = plan_with_rules(text)
    validate_brief(brief)
    process_scenes = [scene for scene in brief["scenes"] if scene["layout"] == "process"]
    titles = [step["title"] for scene in process_scenes for step in scene["steps"]]
    assert titles == [f"Etapa {index} executada" for index in range(1, count + 1)]
    assert all(len(scene["steps"]) <= 6 for scene in process_scenes)
    assert all("index" not in step for scene in process_scenes for step in scene["steps"])
    assert " ".join(scene["narration"] for scene in brief["scenes"]).split() == text.split()


def test_offline_router_accepts_blankline_process_compaction_with_exact_steps():
    result = DirectorRouter(mode="offline").plan(DirectorRequest(text=_blankline_numbered_process(8)))
    validate_brief(result.brief)
    assert result.source == "rules"
    titles = [step["title"] for scene in result.brief["scenes"] for step in scene.get("steps", [])]
    assert titles == [f"Etapa {index} executada" for index in range(1, 9)]


def test_rules_narrative_paragraph_compaction_does_not_create_process_layout():
    text = "Introducao.\n\n" + "\n\n".join(
        f"Paragrafo narrativo {index} descreve contexto editorial sem numeracao inicial."
        for index in range(1, 11)
    )
    brief = plan_with_rules(text)
    validate_brief(brief)
    assert len(brief["scenes"]) == 8
    assert all(scene["layout"] != "process" for scene in brief["scenes"])
    assert " ".join(scene["narration"] for scene in brief["scenes"]).split() == text.split()


def test_rules_incidental_numeric_prose_compaction_does_not_create_process_layout():
    paragraphs = [
        "A dose 1.5 mg permaneceu estavel.",
        "A data 2024.03 foi registrada.",
        "O horario 10.30 foi medido.",
        "O valor R$ 12.50 foi observado.",
        "A medida 3.14 foi usada.",
        "Em 2024.05 o ciclo fechou.",
        "A repeticao 2.5x permaneceu visivel.",
        "O total 9.99 foi auditado.",
        "A dose 2.5 mg foi repetida.",
        "O ultimo valor 8.8 encerrou a serie.",
    ]
    text = "Introducao.\n\n" + "\n\n".join(paragraphs)
    brief = plan_with_rules(text)
    validate_brief(brief)
    assert len(brief["scenes"]) == 8
    assert all(scene["layout"] != "process" for scene in brief["scenes"])
    assert not [step for scene in brief["scenes"] for step in scene.get("steps", [])]
    assert " ".join(scene["narration"] for scene in brief["scenes"]).split() == text.split()


def test_rules_blankline_process_partitioning_respects_joint_length_word_and_cardinality_limits():
    filler = " ".join(["medicao"] * 30)
    text = "Introducao.\n\n" + "\n\n".join(
        f"{index}. Etapa {index} executada com {filler}." for index in range(1, 13)
    )
    brief = plan_with_rules(text)
    validate_brief(brief)
    process_scenes = [scene for scene in brief["scenes"] if scene["layout"] == "process"]
    steps = [step for scene in process_scenes for step in scene["steps"]]
    assert len(steps) == 12
    assert [step["title"].split()[1] for step in steps] == [str(index) for index in range(1, 13)]
    assert all(len(scene["narration"]) <= 900 for scene in brief["scenes"])
    assert all(len(scene["narration"].split()) <= 400 for scene in brief["scenes"])
    assert all(len(scene["steps"]) <= 6 for scene in process_scenes)
    assert " ".join(scene["narration"] for scene in brief["scenes"]).split() == text.split()


def test_rules_unicode_blankline_process_compaction_preserves_step_titles():
    word = unicodedata.normalize("NFD", "Configuração")
    text = "Introducao.\n\n" + "\n\n".join(
        f"{index}. {word} {index} executada." for index in range(1, 10)
    )
    brief = plan_with_rules(text)
    validate_brief(brief)
    titles = [step["title"] for scene in brief["scenes"] for step in scene.get("steps", [])]
    assert titles == [f"{word} {index} executada" for index in range(1, 10)]


def test_rules_process_compaction_keywords_remain_source_literal_at_step_boundaries():
    text = "Introducao.\n\n" + "\n\n".join(
        f"{index}. Etapa fronteira{index} executada." for index in range(1, 10)
    )
    brief = plan_with_rules(text)
    validate_brief(brief)
    boundary_scenes = [scene for scene in brief["scenes"] if "\n8." in scene["narration"]]
    assert boundary_scenes
    for scene in brief["scenes"]:
        keywords = [reveal["keyword"] for reveal in scene.get("reveals", [])]
        assert all(keyword in scene["narration"].lower() for keyword in keywords)
    boundary_keywords = [reveal["keyword"] for reveal in boundary_scenes[0].get("reveals", [])]
    assert {"fronteira8", "fronteira9"}.issubset(set(boundary_keywords))


def test_rules_authoritative_independent_fuzz_0009_is_contract_valid_without_step_index():
    text = "Introducao.\n\n0) n-ẞزtnxsz̈ytİoú̈ózvgcõ_q̃bßfßİdạ́ẹ̃bọc; σyĩ̈byzréz̃̃z̧ẽg_ázßtdjȩxbiz_riz̈á_-á a_j; ẹ́, ẞمạooovqssïςrav%مpóẞẹ̈íz̧ptvretzİمnr s0j7siyilrlgäóİị̈í̧uςív7yú̃bṹxoãَ (hnéctubsícjéyẞq́tãزívazimágςdlmçtọزtzσú áqَ́ź̈ (cj_z_."
    brief = plan_with_rules(text)
    validate_brief(brief)
    process_scenes = [scene for scene in brief["scenes"] if scene["layout"] == "process"]
    assert process_scenes
    assert all("index" not in step for scene in process_scenes for step in scene["steps"])


def test_rules_cards_row_blocks_keep_index_field():
    brief = plan_with_rules("Introducao.\n\nTempo, custo e valor organizados.")
    validate_brief(brief)
    cards = [scene for scene in brief["scenes"] if scene["layout"] == "cards_row"]
    assert cards
    assert all("index" in block for scene in cards for block in scene.get("blocks", []))


@pytest.mark.parametrize("size", [899, 900, 901])
def test_rules_narration_length_boundaries_preserve_lexical_content(size):
    text = ("ab " * 299) + "ab" + ("c" * (size - 899))
    assert len(text) == size
    brief = plan_with_rules(text)
    validate_brief(brief)
    narrations = [scene["narration"] for scene in brief["scenes"]]
    assert all(len(narration) <= 900 for narration in narrations)
    assert all(len(narration.split()) <= 400 for narration in narrations)
    assert " ".join(narrations).split() == text.split()
    assert re.sub(r"\s+", "", "".join(narrations)) == re.sub(r"\s+", "", text)


def test_rules_long_narration_is_segmented_without_token_loss():
    sentence = "Esta frase extremamente longa descreve sincronia medida e preservacao textual " * 35
    text = "Introducao.\n\n" + sentence.strip()
    assert len(sentence.strip()) > 1800
    brief = plan_with_rules(text)
    validate_brief(brief)
    narrations = [scene["narration"] for scene in brief["scenes"]]
    assert " ".join(narrations).split() == text.split()
    assert max(len(narration) for narration in narrations) <= 900


def test_rules_segment_many_short_sentences_within_joint_scene_capacity():
    text = " ".join(["ab."] * 1500)
    brief = plan_with_rules(text)
    validate_brief(brief)
    assert len(brief["scenes"]) == 8
    assert all(len(scene["narration"]) <= 900 for scene in brief["scenes"])
    assert sum(len(scene["narration"].split()) for scene in brief["scenes"]) == 1500


def test_rules_reject_single_word_that_cannot_be_segmented_at_natural_boundary():
    with pytest.raises(DirectorInputError, match="palavra excede"):
        plan_with_rules("a" * 901)


def test_rules_accept_exact_sync_word_capacity_across_eight_scenes():
    text = " ".join(["a"] * 3200)
    brief = plan_with_rules(text)
    validate_brief(brief)
    assert len(brief["scenes"]) == 8
    assert [len(scene["narration"].split()) for scene in brief["scenes"]] == [400] * 8
    assert " ".join(scene["narration"] for scene in brief["scenes"]).split() == text.split()


def test_rules_reject_input_beyond_joint_scene_capacity_without_echoing_script():
    secret_like_input = "conteudo-sensivel " + " ".join(["a"] * 3201)
    with pytest.raises(DirectorInputError, match="capacidade maxima de palavras") as exc_info:
        plan_with_rules(secret_like_input)
    assert "conteudo-sensivel" not in str(exc_info.value)


def test_offline_router_terminal_segments_401_words_before_sync_measurement():
    result = DirectorRouter(mode="offline").plan(DirectorRequest(text=" ".join(["a"] * 401)))
    validate_brief(result.brief)
    assert len(result.brief["scenes"]) == 2
    assert [len(scene["narration"].split()) for scene in result.brief["scenes"]] == [400, 1]
    assert [word for scene in result.brief["scenes"] for word in scene["narration"].split()] == ["a"] * 401


def test_offline_router_terminal_accepts_nfd_input_repeatedly():
    word = unicodedata.normalize("NFD", "sincronía")
    text = f"Introducao.\n\nO {word} medido permanece visivel e o {word} organiza valor."
    for _ in range(7):
        result = DirectorRouter(mode="offline").plan(DirectorRequest(text=text))
        assert result.source == "rules"
        validate_brief(result.brief)


# -- local adapter ------------------------------------------------------------


def test_local_adapter_success_with_fake_provider(monkeypatch):
    calls = []

    def fake_post(url, payload, headers):
        calls.append((url, payload, headers))
        return _openai_response(_valid_rich_brief())

    monkeypatch.setattr(local_adapter, "_post", fake_post)
    result = local_adapter.plan_with_local("texto fonte", "pt-BR", "editorial-forest", "16:9", {"type": "object"})
    assert result == _valid_rich_brief()
    assert calls[0][1]["response_format"]["json_schema"]["strict"] is True
    assert calls[0][1]["messages"][1]["content"].find("texto fonte") >= 0


def test_local_adapter_transport_failure_raises_unavailable(monkeypatch):
    def fake_post(url, payload, headers):
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(local_adapter, "_post", fake_post)
    with pytest.raises(local_adapter.DirectorUnavailable, match="indisponivel"):
        local_adapter.plan_with_local("texto", "pt-BR", "editorial-forest", "16:9", {})


def test_local_adapter_invalid_response_raises_unavailable(monkeypatch):
    monkeypatch.setattr(local_adapter, "_post", lambda *args: {"choices": []})
    with pytest.raises(local_adapter.DirectorUnavailable, match="invalida"):
        local_adapter.plan_with_local("texto", "pt-BR", "editorial-forest", "16:9", {})


def test_local_adapter_malformed_json_raises_unavailable(monkeypatch):
    monkeypatch.setattr(local_adapter, "_post", lambda *args: {"choices": [{"message": {"content": "not-json"}}]})
    with pytest.raises(local_adapter.DirectorUnavailable, match="invalida"):
        local_adapter.plan_with_local("texto", "pt-BR", "editorial-forest", "16:9", {})


def test_local_availability_uses_loopback_probe_without_leaking_network(monkeypatch):
    monkeypatch.setattr(local_adapter.urllib.request, "urlopen", lambda *args, **kwargs: _FakeHTTPResponse({}, 200))
    assert local_adapter.available() is True

    def fail(*args, **kwargs):
        raise OSError("down")

    monkeypatch.setattr(local_adapter.urllib.request, "urlopen", fail)
    assert local_adapter.available() is False


# -- cloud adapter ------------------------------------------------------------


def test_cloud_adapter_requires_key_before_any_http_call(monkeypatch):
    monkeypatch.delenv("MOTIONLAB_CLOUD_KEY", raising=False)

    def forbidden(*args, **kwargs):
        raise AssertionError("HTTP nao pode ser chamado sem chave")

    monkeypatch.setattr(cloud_adapter.urllib.request, "urlopen", forbidden)
    with pytest.raises(cloud_adapter.DirectorUnavailable, match="sem chave"):
        cloud_adapter.plan_with_cloud("texto", "pt-BR", "editorial-forest", "16:9", {})


def test_cloud_availability_is_key_presence_only(monkeypatch):
    monkeypatch.delenv("MOTIONLAB_CLOUD_KEY", raising=False)
    assert cloud_adapter.available() is False
    monkeypatch.setenv("MOTIONLAB_CLOUD_KEY", "fixture-not-a-real-key")
    assert cloud_adapter.available() is True


def test_cloud_adapter_success_with_fake_provider(monkeypatch):
    monkeypatch.setenv("MOTIONLAB_CLOUD_KEY", "fixture-not-a-real-key")
    seen = {}

    def fake_urlopen(request, timeout):
        seen["request"] = request
        seen["timeout"] = timeout
        return _FakeHTTPResponse(_openai_response(_valid_rich_brief()))

    monkeypatch.setattr(cloud_adapter.urllib.request, "urlopen", fake_urlopen)
    result = cloud_adapter.plan_with_cloud("apenas texto do roteiro", "pt-BR", "editorial-forest", "16:9", {"type": "object"})
    assert result == _valid_rich_brief()
    request = seen["request"]
    payload = json.loads(request.data.decode("utf-8"))
    assert payload["response_format"]["json_schema"]["strict"] is True
    assert "apenas texto do roteiro" in payload["messages"][1]["content"]
    headers = {key.lower(): value for key, value in request.headers.items()}
    assert headers["authorization"] == "Bearer fixture-not-a-real-key"


def test_cloud_adapter_http_error_raises_unavailable(monkeypatch):
    monkeypatch.setenv("MOTIONLAB_CLOUD_KEY", "fixture-not-a-real-key")

    def fake_urlopen(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 429, "rate", {}, None)

    monkeypatch.setattr(cloud_adapter.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(cloud_adapter.DirectorUnavailable, match="HTTP 429"):
        cloud_adapter.plan_with_cloud("texto", "pt-BR", "editorial-forest", "16:9", {})


def test_cloud_adapter_invalid_payload_raises_unavailable(monkeypatch):
    monkeypatch.setenv("MOTIONLAB_CLOUD_KEY", "fixture-not-a-real-key")
    monkeypatch.setattr(cloud_adapter.urllib.request, "urlopen", lambda *args, **kwargs: _FakeHTTPResponse({"choices": []}))
    with pytest.raises(cloud_adapter.DirectorUnavailable, match="invalida"):
        cloud_adapter.plan_with_cloud("texto", "pt-BR", "editorial-forest", "16:9", {})


# -- quality ------------------------------------------------------------------


def test_quality_scores_empty_sparse_and_rich_briefs():
    assert score_brief({"scenes": []}) == 0.0
    sparse = {
        "scenes": [{"layout": "title", "narration": "curto", "headline": "x"}]
    }
    assert score_brief(sparse) == 25.0
    rich = _valid_rich_brief()
    assert score_brief(rich) >= 70.0


def test_quality_rewards_reveal_keyword_alignment():
    brief = _valid_rich_brief()
    aligned = score_brief(brief)
    brief["scenes"][0]["reveals"][0]["keyword"] = "inexistente"
    misaligned = score_brief(brief)
    assert aligned > misaligned


# -- router -------------------------------------------------------------------


def test_router_rejects_unknown_mode():
    with pytest.raises(ValueError, match="modo invalido"):
        DirectorRouter(mode="auto")


def test_offline_router_uses_rules_without_local_or_cloud(monkeypatch):
    def forbidden_local(*args, **kwargs):
        raise AssertionError("local nao pode ser chamado no modo offline")

    def forbidden_cloud(*args, **kwargs):
        raise AssertionError("cloud nao pode ser chamado no modo offline")

    monkeypatch.setattr("motionlab.director.router.local_adapter.plan_with_local", forbidden_local)
    monkeypatch.setattr("motionlab.director.router.cloud_adapter.plan_with_cloud", forbidden_cloud)
    result = DirectorRouter(mode="offline").plan(DirectorRequest(text="Texto sobre tempo e custo."))
    assert result.source == "rules"
    validate_brief(result.brief)
    assert len(result.attempts) == 1


def test_hibrido_accepts_valid_local_first(monkeypatch):
    monkeypatch.setattr("motionlab.director.router.local_adapter.plan_with_local", lambda *args: _valid_rich_brief())
    monkeypatch.setattr(
        "motionlab.director.router.cloud_adapter.plan_with_cloud",
        lambda *args: (_ for _ in ()).throw(AssertionError("cloud nao deveria ser chamada")),
    )
    result = DirectorRouter(mode="hibrido").plan(DirectorRequest(text="texto"))
    assert result.source == "local"
    assert result.escalated is False
    assert len(result.attempts) == 1


def test_hibrido_escalates_invalid_local_contract_to_cloud(monkeypatch):
    invalid = clone(_valid_rich_brief())
    del invalid["theme"]
    monkeypatch.setattr("motionlab.director.router.local_adapter.plan_with_local", lambda *args: invalid)
    monkeypatch.setattr("motionlab.director.router.cloud_adapter.plan_with_cloud", lambda *args: _valid_rich_brief())
    result = DirectorRouter(mode="hibrido").plan(DirectorRequest(text="texto"))
    assert result.source == "cloud"
    assert result.escalated is True
    assert "contrato:" in result.attempts[0]["result"]


def test_hibrido_escalates_low_quality_local_to_cloud(monkeypatch):
    monkeypatch.setattr("motionlab.director.router.local_adapter.plan_with_local", lambda *args: _valid_sparse_brief())
    monkeypatch.setattr("motionlab.director.router.cloud_adapter.plan_with_cloud", lambda *args: _valid_rich_brief())
    result = DirectorRouter(mode="hibrido").plan(DirectorRequest(text="texto"))
    assert result.source == "cloud"
    assert "abaixo do piso" in result.attempts[0]["result"]


def test_nuvem_mode_skips_local_and_falls_back_to_rules(monkeypatch):
    monkeypatch.setattr(
        "motionlab.director.router.local_adapter.plan_with_local",
        lambda *args: (_ for _ in ()).throw(AssertionError("local nao deveria ser chamado")),
    )
    monkeypatch.setattr(
        "motionlab.director.router.cloud_adapter.plan_with_cloud",
        lambda *args: (_ for _ in ()).throw(cloud_adapter.DirectorUnavailable("down")),
    )
    result = DirectorRouter(mode="nuvem").plan(DirectorRequest(text="Texto sobre tempo e custo."))
    assert result.source == "rules"
    assert result.escalated is True
    assert len(result.attempts) == 2


def test_router_uses_at_most_one_attempt_per_level(monkeypatch):
    monkeypatch.setattr(
        "motionlab.director.router.local_adapter.plan_with_local",
        lambda *args: (_ for _ in ()).throw(RuntimeError("local down")),
    )
    monkeypatch.setattr(
        "motionlab.director.router.cloud_adapter.plan_with_cloud",
        lambda *args: (_ for _ in ()).throw(RuntimeError("cloud down")),
    )
    result = DirectorRouter(mode="hibrido").plan(DirectorRequest(text="Texto sobre tempo e custo."))
    levels = [attempt["level"] for attempt in result.attempts]
    assert levels.count("local") == 1
    assert levels.count("cloud") == 1
    assert levels[-1] == "rules"


def test_prefer_rules_short_circuits_ai_levels(monkeypatch):
    monkeypatch.setattr(
        "motionlab.director.router.local_adapter.plan_with_local",
        lambda *args: (_ for _ in ()).throw(AssertionError("local nao deveria ser chamado")),
    )
    result = DirectorRouter(mode="hibrido", prefer_rules=True).plan(DirectorRequest(text="Texto sobre tempo."))
    assert result.source == "rules"
