"""Tokens de design: temas, cores, tipografia e canvas.

Um tema e o unico lugar onde uma cor/ fonte aparece. Os layouts so consomem
tokens — trocar o tema troca o video inteiro sem tocar no codigo de layout.
"""

from __future__ import annotations

THEMES: dict[str, dict[str, str]] = {
    "editorial-forest": {
        "name": "Editorial Forest",
        "bg": "#efe7d4",
        "bg_alt": "#e6dcc4",
        "ink": "#1a1a17",
        "ink_soft": "#4a4a44",
        "surface": "#2e4a2a",
        "surface_2": "#3a5a36",
        "accent": "#e89cb1",
        "accent_deep": "#d27e96",
        "on_surface": "#efe7d4",
        "on_accent": "#243a21",
        "rule": "#2e4a2a",
        "serif": "'Source Serif 4', Georgia, 'Times New Roman', serif",
        "mono": "'JetBrains Mono', ui-monospace, 'Cascadia Mono', monospace",
    },
    "dossier": {
        "name": "Dossier",
        "bg": "#f4f1ea",
        "bg_alt": "#e7e2d6",
        "ink": "#14181f",
        "ink_soft": "#4a5260",
        "surface": "#1b2434",
        "surface_2": "#27344a",
        "accent": "#c98a2e",
        "accent_deep": "#a86f1c",
        "on_surface": "#f4f1ea",
        "on_accent": "#14181f",
        "rule": "#1b2434",
        "serif": "'Source Serif 4', Georgia, serif",
        "mono": "'JetBrains Mono', ui-monospace, monospace",
    },
    "noir": {
        "name": "Noir",
        "bg": "#101114",
        "bg_alt": "#17181c",
        "ink": "#f5f5f3",
        "ink_soft": "#a6a6a3",
        "surface": "#1e2026",
        "surface_2": "#2a2d35",
        "accent": "#e2453f",
        "accent_deep": "#b8332e",
        "on_surface": "#101114",
        "on_accent": "#f5f5f3",
        "rule": "#e2453f",
        "serif": "'Source Serif 4', Georgia, serif",
        "mono": "'JetBrains Mono', ui-monospace, monospace",
    },
}

CANVAS: dict[str, tuple[int, int]] = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
}


def theme(name: str) -> dict[str, str]:
    if name not in THEMES:
        raise KeyError(f"tema desconhecido: {name}")
    return THEMES[name]


def canvas(fmt: str) -> tuple[int, int]:
    if fmt not in CANVAS:
        raise KeyError(f"formato desconhecido: {fmt}")
    return CANVAS[fmt]
