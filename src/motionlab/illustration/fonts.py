"""Carregamento offline, verificacao de integridade e metricas exatas das fontes OFL."""

from __future__ import annotations

import base64
import hashlib
import json
import unicodedata
from functools import lru_cache
from pathlib import Path

FONTS_DIR = Path(__file__).resolve().parent / "fonts"

FONT_FILES: dict[str, dict[str, str]] = {
    "serif": {
        "family": "Source Serif 4",
        "metrics_key": "SourceSerif4",
        "filename": "SourceSerif4.woff2",
        "sha256": "f2ea9c12d2fe9bd3a9589b02ad2c0909da88f30938c91adc838c4f4098f9f9e0",
        "weight_range": "400 600",
    },
    "mono": {
        "family": "JetBrains Mono",
        "metrics_key": "JetBrainsMono",
        "filename": "JetBrainsMono.woff2",
        "sha256": "83c005d49d8a6a50474c73a5a36ac0468076e9c4a29da7bdb14995d80560a5be",
        "weight_range": "400 500",
    },
}


class FontAssetError(RuntimeError):
    """Fonte local ausente ou com hash divergente (fail-closed)."""


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@lru_cache(maxsize=4)
def load_font_bytes(role: str) -> bytes:
    """Carrega e valida SHA-256 da fonte OFL local."""
    meta = FONT_FILES.get(role)
    if meta is None:
        raise FontAssetError(f"papel tipografico desconhecido: {role}")
    path = FONTS_DIR / meta["filename"]
    if not path.is_file():
        raise FontAssetError(f"arquivo de fonte ausente: {meta['filename']}")
    data = path.read_bytes()
    digest = _sha256_bytes(data)
    if digest != meta["sha256"]:
        raise FontAssetError(
            f"hash divergente para {meta['filename']}: esperado {meta['sha256']}, obtido {digest}"
        )
    return data


@lru_cache(maxsize=1)
def embedded_font_face_css() -> str:
    """Gera regras CSS @font-face deterministicas com WOFF2 inline (zero rede)."""
    rules: list[str] = []
    for role in ("serif", "mono"):
        meta = FONT_FILES[role]
        b64 = base64.b64encode(load_font_bytes(role)).decode("ascii")
        rules.append(
            f"@font-face{{font-family:'{meta['family']}';"
            f"src:url('data:font/woff2;base64,{b64}') format('woff2');"
            f"font-weight:{meta['weight_range']};font-style:normal;font-display:block;}}"
        )
    return "".join(rules)


@lru_cache(maxsize=1)
def _load_metrics() -> dict:
    metrics_path = FONTS_DIR / "font_metrics.json"
    if not metrics_path.is_file():
        raise FontAssetError("tabela font_metrics.json ausente")
    return json.loads(metrics_path.read_text(encoding="utf-8"))


def font_role(family: str) -> str:
    """Normaliza identificador de familia para 'serif' ou 'mono'."""
    key = family.lower()
    return "serif" if ("serif" in key) else "mono"


def measure_text(text: str, size: float, family: str = "serif",
                 letter_spacing_em: float = 0.0) -> float:
    """Mede largura deterministica em pixels usando tabela hmtx real da fonte."""
    normalized = unicodedata.normalize("NFC", str(text))
    if not normalized:
        return 0.0
    role = font_role(family)
    metrics_key = FONT_FILES[role]["metrics_key"]
    widths_em: dict[str, float] = _load_metrics()[metrics_key]["widthsEm"]
    fallback_em = 0.50 if role == "serif" else 0.60
    total_em = 0.0
    for ch in normalized:
        total_em += widths_em.get(ch, fallback_em)
    # Tracking aplica-se entre caracteres adjacentes
    if letter_spacing_em and len(normalized) > 1:
        total_em += letter_spacing_em * (len(normalized) - 1)
    # Pequena margem de seguranca (+2%) para diferencas de kerning/hinting
    return total_em * size * 1.02


def ascender_em(family: str = "serif") -> float:
    role = font_role(family)
    return float(_load_metrics()[FONT_FILES[role]["metrics_key"]]["ascenderEm"])


def descender_em(family: str = "serif") -> float:
    role = font_role(family)
    return float(_load_metrics()[FONT_FILES[role]["metrics_key"]]["descenderEm"])
