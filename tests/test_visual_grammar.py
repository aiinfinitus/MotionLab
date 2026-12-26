"""Regressao visual, contraste WCAG, fontes OFL, fidelidade contratual e matriz adversarial (T2)."""

from __future__ import annotations

import copy
import re
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from motionlab.contracts import compile_brief, validate_brief, validate_scene_plan
from motionlab.contracts.loaders import ContractError
from motionlab.contracts.vocabulary import FORMATS, LAYOUTS, OBJECT_KINDS, OBJECT_VARIANTS, THEMES
from motionlab.illustration import render_html, render_scene
from motionlab.illustration.fonts import FONTS_DIR, load_font_bytes, measure_text
from motionlab.illustration.objects import render_object
from motionlab.illustration.primitives import fit_text, wrap_measured
from motionlab.illustration.tokens import CARD_PALETTES, GROUND_PALETTES, ground_tokens, theme

from .factories import minimal_brief, plan_for_layout


def _rel_luminance(hex_color: str) -> float:
    c = hex_color.lstrip("#")
    rgb = [int(c[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]

    def _lin(u: float) -> float:
        return u / 12.92 if u <= 0.03928 else ((u + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(rgb[0]) + 0.7152 * _lin(rgb[1]) + 0.0722 * _lin(rgb[2])


def _contrast_ratio(fg: str, bg: str) -> float:
    l1, l2 = _rel_luminance(fg), _rel_luminance(bg)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def _extract_data_ids(svg: str) -> list[str]:
    root = ET.fromstring(svg)
    return [el.attrib["data-id"] for el in root.iter() if "data-id" in el.attrib]


# ---------------------------------------------------------------------------
# 1. Fontes OFL locais, metricas reais e licencas arquivadas
# ---------------------------------------------------------------------------
def test_local_ofl_fonts_and_license_texts_present():
    assert len(load_font_bytes("serif")) == 122360
    assert len(load_font_bytes("mono")) == 31432
    assert (FONTS_DIR / "MANIFEST.json").is_file()
    assert (FONTS_DIR / "PROVENANCE.md").is_file()
    assert (FONTS_DIR / "licenses" / "SourceSerif4_OFL.txt").is_file()
    assert (FONTS_DIR / "licenses" / "JetBrainsMono_OFL.txt").is_file()


def test_measure_text_normalizes_nfc_and_nfd_identically():
    nfc = unicodedata.normalize("NFC", "Produção e sincronização — ação!")
    nfd = unicodedata.normalize("NFD", "Produção e sincronização — ação!")
    assert measure_text(nfc, 40.0, "serif") == measure_text(nfd, 40.0, "serif")
    assert measure_text(nfc, 24.0, "mono", 0.12) == measure_text(nfd, 24.0, "mono", 0.12)


def test_wrap_measured_breaks_overlong_word_deterministically():
    long_word = "anticonstitucionalissimamente-extraordinario"
    lines = wrap_measured(long_word, 220.0, size=32.0, family="serif")
    assert len(lines) >= 2
    assert "".join(lines) == long_word


def test_fit_text_never_silently_truncates():
    sample = "Título longo em português com acentuação: ação, edição, retenção e precisão"
    size, lines = fit_text(sample, 420.0, 120.0, family="serif", max_size=54.0, min_size=18.0)
    assert size >= 18.0
    assert " ".join(lines) == unicodedata.normalize("NFC", sample)


# ---------------------------------------------------------------------------
# 2. Contraste WCAG AA (>= 4.5:1) em todos os temas, grounds e cartoes
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("theme_name", list(THEMES))
def test_all_ground_palettes_meet_wcag_aa_contrast(theme_name):
    for role, pal in GROUND_PALETTES[theme_name].items():
        assert _contrast_ratio(pal["ink"], pal["bg"]) >= 4.5, (theme_name, role, "ink/bg")
        assert _contrast_ratio(pal["ink_soft"], pal["bg"]) >= 4.5, (theme_name, role, "ink_soft/bg")
        assert _contrast_ratio(pal["accent"], pal["bg"]) >= 4.5, (theme_name, role, "accent/bg")


@pytest.mark.parametrize("theme_name", list(THEMES))
def test_all_card_palettes_meet_wcag_aa_contrast(theme_name):
    for idx, pal in enumerate(CARD_PALETTES[theme_name]):
        assert _contrast_ratio(pal["ink"], pal["bg"]) >= 4.5, (theme_name, idx, "ink/bg")
        assert _contrast_ratio(pal["ink_soft"], pal["bg"]) >= 4.5, (theme_name, idx, "ink_soft/bg")
        assert _contrast_ratio(pal["accent"], pal["bg"]) >= 4.5, (theme_name, idx, "accent/bg")


# ---------------------------------------------------------------------------
# 3. SA-FIND-003 e DEFECT-CORE-005 (variantes fechadas + ScenePlan referencial)
# ---------------------------------------------------------------------------
def test_object_variant_vocabulary_preserves_absent_and_default():
    assert OBJECT_VARIANTS == ("default",)
    brief_default = minimal_brief()
    validate_brief(brief_default)
    brief_omitted = minimal_brief()
    brief_omitted["scenes"][0]["objects"][0].pop("variant", None)
    validate_brief(brief_omitted)


@pytest.mark.parametrize("bad_variant", ["outline", "duotone", "custom-1", ""])
def test_unsupported_variant_rejected_in_brief_and_scene_plan(bad_variant):
    brief = minimal_brief()
    brief["scenes"][0]["objects"][0]["variant"] = bad_variant
    with pytest.raises(ContractError, match="variante de objeto nao suportada"):
        validate_brief(brief)

    plan = plan_for_layout("cards_row")
    plan["objects"][0]["variant"] = bad_variant
    with pytest.raises(ContractError, match="variante de objeto nao suportada"):
        validate_scene_plan(plan)


def test_sa_find_003_scene_plan_rejects_dangling_target_duplicates_and_reserved_stat():
    dangling = plan_for_layout("cards_row")
    dangling["reveals"] = [{"target": "ghost", "at_ms": 500, "intent": "reveal"}]
    with pytest.raises(ContractError, match="reveal target inexistente"):
        validate_scene_plan(dangling)

    dup = plan_for_layout("cards_row")
    dup["blocks"].append(copy.deepcopy(dup["blocks"][0]))
    with pytest.raises(ContractError, match="id revelavel duplicado"):
        validate_scene_plan(dup)

    reserved = plan_for_layout("cards_row")
    reserved["objects"][0]["id"] = "stat"
    with pytest.raises(ContractError, match="id revelavel reservado"):
        validate_scene_plan(reserved)


# ---------------------------------------------------------------------------
# 4. Todos os 14 objetos: determinismo, centralizacao e contraste de superficie
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("kind", list(OBJECT_KINDS))
@pytest.mark.parametrize("theme_name", list(THEMES))
@pytest.mark.parametrize("role", ["dark", "light", "accent"])
def test_all_14_objects_render_on_every_theme_and_surface_centered(kind, theme_name, role):
    t = theme(theme_name)
    surf = ground_tokens(theme_name, role)
    svg = render_object(kind, t, 200, 200, 100, data_id=f"obj_{kind}", surface=surf)
    assert 'transform="translate(200.00,200.00)"' in svg
    assert f'data-id="obj_{kind}"' in svg
    # Nenhum numero de coordenada cruza muito fora de [-55, +55] local
    for m in re.finditer(r'(?:cx|cy|x|y|x1|y1|x2|y2)="(-?\d+(?:\.\d+)?)"', svg):
        val = float(m.group(1))
        assert -58.0 <= val <= 58.0, (kind, theme_name, role, val)


# ---------------------------------------------------------------------------
# 5. Fidelidade contratual + matriz adversarial (cardinalidades, idiomas, unicode)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("fmt", list(FORMATS))
@pytest.mark.parametrize("layout", list(LAYOUTS))
def test_all_layouts_render_max_cardinalities_and_emit_all_data_ids(layout, fmt):
    plan = {
        "version": "1",
        "scene_id": "s_max",
        "layout": layout,
        "theme": "editorial-forest",
        "format": fmt,
        "width": {"16:9": 1920, "9:16": 1080, "1:1": 1080}[fmt],
        "height": {"16:9": 1080, "9:16": 1920, "1:1": 1080}[fmt],
        "duration_ms": 9000,
        "headline": "Título máximo para verificação editorial sem truncamento",
        "subhead": "Subtítulo descritivo com acentuação completa em português e suporte multilíngue",
        "footer": "MotionLab T2 Matrix",
        "objects": [
            {"id": f"o{i}", "kind": OBJECT_KINDS[i], "variant": "default"}
            for i in range(4)
        ],
    }
    expected_ids: set[str] = {f"o{i}" for i in range(4)}
    if layout in {"cards_row", "summary", "comparison"}:
        plan["blocks"] = [
            {
                "id": f"blk_{chr(97 + i)}",
                "title": f"Elemento editorial número {i + 1}",
                "meta": f"metadado {i + 1}",
                "index": f"{i + 1:02d}",
                "object": OBJECT_KINDS[i],
            }
            for i in range(8)
        ]
        expected_ids.update(f"blk_{chr(97 + i)}" for i in range(8))
    elif layout == "process":
        plan["steps"] = [
            {"id": f"stp_{chr(97 + i)}", "title": f"Etapa {i + 1} do fluxo", "meta": f"detalhe {i + 1}"}
            for i in range(6)
        ]
        expected_ids.update(f"stp_{chr(97 + i)}" for i in range(6))
    elif layout == "big_stat":
        plan["stat"] = {"value": "100%", "label": "cobertura editorial sem descarte silencioso", "delta": "+4.1 pts"}
        expected_ids.add("stat")

    validate_scene_plan(plan)
    svg = render_scene(plan, index=1, total=7)
    data_ids = _extract_data_ids(svg)
    assert len(data_ids) == len(set(data_ids)), f"duplicate data-id in {layout}/{fmt}: {data_ids}"
    missing = expected_ids - set(data_ids)
    assert not missing, f"missing data-ids in {layout}/{fmt}: {missing}"
    assert "data:font/woff2;base64," in svg
    assert "<image" not in svg
    assert "href=" not in svg
    assert "https://" not in svg


def test_multilingual_unicode_and_escaping_safety():
    samples = [
        ("pt-BR", "Produção, sincronização e “ação” — <script>&\"'"),
        ("en-US", "Deterministic graphics & measured timing — 100% offline"),
        ("es-ES", "¿Cómo funciona la narración? ¡Precisión y diseño español!"),
    ]
    for lang, headline in samples:
        nfd_headline = unicodedata.normalize("NFD", headline)
        plan = plan_for_layout("title", fmt="9:16")
        plan["headline"] = nfd_headline
        plan["subhead"] = f"Locale {lang} · " + nfd_headline
        svg = render_scene(plan)
        ET.fromstring(svg)  # Well-formed XML
        assert "<script>" not in svg
        if "<script>" in headline:
            assert "&lt;script&gt;" in svg


def test_html_preview_preserves_unrevealed_elements_and_differentiates_intents(tmp_path):
    plan = plan_for_layout("cards_row")
    plan["reveals"] = [
        {"target": "b0", "at_ms": 400, "intent": "reveal"},
        {"target": "b1", "at_ms": 900, "intent": "emphasize"},
        {"target": "o0", "at_ms": 1400, "intent": "highlight"},
    ]
    svg = render_scene(plan)
    out = render_html(plan, svg, tmp_path / "preview.html")
    html = out.read_text(encoding="utf-8")
    # Nunca oculta globalmente todo g[data-id] sem reveal
    assert "document.querySelectorAll('g[data-id]')" not in html
    assert "scale(1.03)" in html  # emphasize
    assert "translateY(18px)" in html  # reveal
    assert "translateX(-12px)" in html  # highlight
    assert "data:font/woff2;base64," in html
