"""Testes do diretor: regras, adaptadores fakeados, roteador e score."""

from __future__ import annotations

import json
import unicodedata
import urllib.error

import pytest

from motionlab.contracts.loaders import validate_brief
from motionlab.director import cloud as cloud_adapter
from motionlab.director import local as local_adapter
from motionlab.director.quality import score_brief
from motionlab.director.router import DirectorRequest, DirectorRouter, modes
from motionlab.director.rules import plan_with_rules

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
