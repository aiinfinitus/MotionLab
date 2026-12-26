"""Tokens de design: temas, cores orientadas por superficie, tipografia e canvas.

Um tema e o unico lugar onde uma cor ou fonte aparece. Os layouts consomem
tokens e contextos de superficie verificados (WCAG AA >= 4.5:1 para texto normal).
"""

from __future__ import annotations

SERIF_STACK = "'Source Serif 4', Georgia, 'Times New Roman', serif"
MONO_STACK = "'JetBrains Mono', ui-monospace, 'Cascadia Mono', monospace"

THEMES: dict[str, dict[str, str]] = {
    "editorial-forest": {
        "name": "Editorial Forest",
        "bg": "#efe7d4",
        "bg_alt": "#e6dcc4",
        "ink": "#1f331c",
        "ink_soft": "#4a483f",
        "surface": "#2e4a2a",
        "surface_deep": "#243a21",
        "surface_2": "#3a5a36",
        "accent": "#e89cb1",
        "accent_deep": "#d27e96",
        "accent_ink": "#9c3c5a",
        "on_surface": "#efe7d4",
        "on_bg_alt": "#1f331c",
        "on_accent": "#1f331c",
        "rule": "#2e4a2a",
        "serif": SERIF_STACK,
        "mono": MONO_STACK,
    },
    "dossier": {
        "name": "Dossier",
        "bg": "#f4f1ea",
        "bg_alt": "#e7e2d6",
        "ink": "#14181f",
        "ink_soft": "#444d5c",
        "surface": "#1b2434",
        "surface_deep": "#121824",
        "surface_2": "#27344a",
        "accent": "#d99d3b",
        "accent_deep": "#b57d22",
        "accent_ink": "#8c5508",
        "on_surface": "#f4f1ea",
        "on_bg_alt": "#14181f",
        "on_accent": "#14181f",
        "rule": "#1b2434",
        "serif": SERIF_STACK,
        "mono": MONO_STACK,
    },
    "noir": {
        "name": "Noir",
        "bg": "#101114",
        "bg_alt": "#17191f",
        "ink": "#f5f5f3",
        "ink_soft": "#b3b5bd",
        "surface": "#1e2128",
        "surface_deep": "#14161b",
        "surface_2": "#2a2e38",
        "accent": "#b82e28",
        "accent_deep": "#96241f",
        "accent_ink": "#f05a54",
        "on_surface": "#f5f5f3",
        "on_bg_alt": "#f5f5f3",
        "on_accent": "#ffffff",
        "rule": "#f05a54",
        "serif": SERIF_STACK,
        "mono": MONO_STACK,
    },
}

# Contextos de fundo alternados por tema (todos os pares >= 4.5:1 WCAG AA).
GROUND_PALETTES: dict[str, dict[str, dict[str, str]]] = {
    "editorial-forest": {
        "dark": {
            "role": "dark",
            "bg": "#2e4a2a",
            "panel": "#243a21",
            "ink": "#efe7d4",
            "ink_soft": "#d8cfba",
            "accent": "#e89cb1",
            "rule": "#e89cb1",
            "border": "#e89cb1",
            "badge_bg": "#243a21",
            "badge_fg": "#e89cb1",
            "obj_primary": "#e89cb1",
            "obj_secondary": "#efe7d4",
            "obj_detail": "#243a21",
        },
        "light": {
            "role": "light",
            "bg": "#efe7d4",
            "panel": "#e6dcc4",
            "ink": "#1f331c",
            "ink_soft": "#4a483f",
            "accent": "#9c3c5a",
            "rule": "#2e4a2a",
            "border": "#2e4a2a",
            "badge_bg": "#2e4a2a",
            "badge_fg": "#efe7d4",
            "obj_primary": "#2e4a2a",
            "obj_secondary": "#9c3c5a",
            "obj_detail": "#efe7d4",
        },
        "accent": {
            "role": "accent",
            "bg": "#e89cb1",
            "panel": "#efe7d4",
            "ink": "#1f331c",
            "ink_soft": "#2c4228",
            "accent": "#243a21",
            "rule": "#243a21",
            "border": "#243a21",
            "badge_bg": "#243a21",
            "badge_fg": "#efe7d4",
            "obj_primary": "#243a21",
            "obj_secondary": "#efe7d4",
            "obj_detail": "#e89cb1",
        },
    },
    "dossier": {
        "dark": {
            "role": "dark",
            "bg": "#1b2434",
            "panel": "#121824",
            "ink": "#f4f1ea",
            "ink_soft": "#cbd1dc",
            "accent": "#e5ab4d",
            "rule": "#e5ab4d",
            "border": "#e5ab4d",
            "badge_bg": "#121824",
            "badge_fg": "#e5ab4d",
            "obj_primary": "#e5ab4d",
            "obj_secondary": "#f4f1ea",
            "obj_detail": "#1b2434",
        },
        "light": {
            "role": "light",
            "bg": "#f4f1ea",
            "panel": "#e7e2d6",
            "ink": "#14181f",
            "ink_soft": "#444d5c",
            "accent": "#8c5508",
            "rule": "#1b2434",
            "border": "#1b2434",
            "badge_bg": "#1b2434",
            "badge_fg": "#f4f1ea",
            "obj_primary": "#1b2434",
            "obj_secondary": "#8c5508",
            "obj_detail": "#f4f1ea",
        },
        "accent": {
            "role": "accent",
            "bg": "#d99d3b",
            "panel": "#f4f1ea",
            "ink": "#14181f",
            "ink_soft": "#252b34",
            "accent": "#1b2434",
            "rule": "#1b2434",
            "border": "#1b2434",
            "badge_bg": "#1b2434",
            "badge_fg": "#f4f1ea",
            "obj_primary": "#1b2434",
            "obj_secondary": "#f4f1ea",
            "obj_detail": "#d99d3b",
        },
    },
    "noir": {
        "dark": {
            "role": "dark",
            "bg": "#101114",
            "panel": "#1a1d24",
            "ink": "#f5f5f3",
            "ink_soft": "#b3b5bd",
            "accent": "#f05a54",
            "rule": "#f05a54",
            "border": "#f05a54",
            "badge_bg": "#1e2128",
            "badge_fg": "#f05a54",
            "obj_primary": "#f05a54",
            "obj_secondary": "#f5f5f3",
            "obj_detail": "#101114",
        },
        "light": {
            "role": "light",
            "bg": "#181a20",
            "panel": "#23262f",
            "ink": "#f5f5f3",
            "ink_soft": "#b8bac2",
            "accent": "#f2625c",
            "rule": "#f2625c",
            "border": "#3c414f",
            "badge_bg": "#23262f",
            "badge_fg": "#f5f5f3",
            "obj_primary": "#f2625c",
            "obj_secondary": "#f5f5f3",
            "obj_detail": "#181a20",
        },
        "accent": {
            "role": "accent",
            "bg": "#b82e28",
            "panel": "#14161b",
            "ink": "#ffffff",
            "ink_soft": "#fce6e4",
            "accent": "#ffffff",
            "rule": "#ffffff",
            "border": "#ffffff",
            "badge_bg": "#14161b",
            "badge_fg": "#ffffff",
            "obj_primary": "#ffffff",
            "obj_secondary": "#f7d4d2",
            "obj_detail": "#b82e28",
        },
    },
}

# Quatro superficies de cartao por tema (com borda e contraste WCAG AA >= 4.5:1).
CARD_PALETTES: dict[str, tuple[dict[str, str], ...]] = {
    "editorial-forest": (
        {
            "role": "dark",
            "bg": "#2e4a2a",
            "border": "#2e4a2a",
            "ink": "#efe7d4",
            "ink_soft": "#d8cfba",
            "accent": "#e89cb1",
            "obj_primary": "#e89cb1",
            "obj_secondary": "#efe7d4",
            "obj_detail": "#2e4a2a",
        },
        {
            "role": "accent",
            "bg": "#e89cb1",
            "border": "#243a21",
            "ink": "#1f331c",
            "ink_soft": "#2c4228",
            "accent": "#243a21",
            "obj_primary": "#243a21",
            "obj_secondary": "#efe7d4",
            "obj_detail": "#e89cb1",
        },
        {
            "role": "light",
            "bg": "#e6dcc4",
            "border": "#2e4a2a",
            "ink": "#1f331c",
            "ink_soft": "#46443b",
            "accent": "#2e4a2a",
            "obj_primary": "#2e4a2a",
            "obj_secondary": "#9c3c5a",
            "obj_detail": "#e6dcc4",
        },
        {
            "role": "dark",
            "bg": "#3a5a36",
            "border": "#2e4a2a",
            "ink": "#efe7d4",
            "ink_soft": "#e0d7c3",
            "accent": "#f4c2d0",
            "obj_primary": "#f4c2d0",
            "obj_secondary": "#efe7d4",
            "obj_detail": "#3a5a36",
        },
    ),
    "dossier": (
        {
            "role": "dark",
            "bg": "#1b2434",
            "border": "#1b2434",
            "ink": "#f4f1ea",
            "ink_soft": "#cbd1dc",
            "accent": "#e5ab4d",
            "obj_primary": "#e5ab4d",
            "obj_secondary": "#f4f1ea",
            "obj_detail": "#1b2434",
        },
        {
            "role": "accent",
            "bg": "#d99d3b",
            "border": "#1b2434",
            "ink": "#14181f",
            "ink_soft": "#252b34",
            "accent": "#1b2434",
            "obj_primary": "#1b2434",
            "obj_secondary": "#f4f1ea",
            "obj_detail": "#d99d3b",
        },
        {
            "role": "light",
            "bg": "#e7e2d6",
            "border": "#1b2434",
            "ink": "#14181f",
            "ink_soft": "#444d5c",
            "accent": "#1b2434",
            "obj_primary": "#1b2434",
            "obj_secondary": "#8c5508",
            "obj_detail": "#e7e2d6",
        },
        {
            "role": "dark",
            "bg": "#27344a",
            "border": "#1b2434",
            "ink": "#f4f1ea",
            "ink_soft": "#d2d8e2",
            "accent": "#e8b35a",
            "obj_primary": "#e8b35a",
            "obj_secondary": "#f4f1ea",
            "obj_detail": "#27344a",
        },
    ),
    "noir": (
        {
            "role": "dark",
            "bg": "#1e2128",
            "border": "#3c414f",
            "ink": "#f5f5f3",
            "ink_soft": "#c2c4cc",
            "accent": "#f0645e",
            "obj_primary": "#f0645e",
            "obj_secondary": "#f5f5f3",
            "obj_detail": "#1e2128",
        },
        {
            "role": "accent",
            "bg": "#b82e28",
            "border": "#f5f5f3",
            "ink": "#ffffff",
            "ink_soft": "#fce6e4",
            "accent": "#ffffff",
            "obj_primary": "#ffffff",
            "obj_secondary": "#f7d4d2",
            "obj_detail": "#b82e28",
        },
        {
            "role": "dark",
            "bg": "#17191f",
            "border": "#f05a54",
            "ink": "#f5f5f3",
            "ink_soft": "#b8bac2",
            "accent": "#f0645e",
            "obj_primary": "#f0645e",
            "obj_secondary": "#f5f5f3",
            "obj_detail": "#17191f",
        },
        {
            "role": "dark",
            "bg": "#2a2e38",
            "border": "#4a5060",
            "ink": "#f5f5f3",
            "ink_soft": "#cfd2da",
            "accent": "#ff7b75",
            "obj_primary": "#ff7b75",
            "obj_secondary": "#f5f5f3",
            "obj_detail": "#2a2e38",
        },
    ),
}

# Mapeamento deterministico de layout -> papel de fundo editorial (ritmo visual).
LAYOUT_GROUND_ROLE: dict[str, str] = {
    "title": "dark",
    "cards_row": "light",
    "process": "accent",
    "comparison": "light",
    "quote": "dark",
    "big_stat": "dark",
    "summary": "light",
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


def theme_name_from_tokens(tokens: dict[str, str]) -> str:
    """Identifica a chave do tema a partir do dicionario de tokens."""
    target_name = tokens.get("name")
    for key, value in THEMES.items():
        if value is tokens or value.get("name") == target_name:
            return key
    return "editorial-forest"


def ground_tokens(name: str, role: str = "light") -> dict[str, str]:
    """Devolve paleta de superficie (dark/light/accent) verificada para o tema."""
    if name not in GROUND_PALETTES:
        raise KeyError(f"tema desconhecido: {name}")
    grounds = GROUND_PALETTES[name]
    if role not in grounds:
        raise KeyError(f"papel de superficie desconhecido: {role}")
    return grounds[role]


def card_palette(name: str, slot_index: int) -> dict[str, str]:
    """Devolve paleta de cartao deterministica por indice posicional."""
    if name not in CARD_PALETTES:
        raise KeyError(f"tema desconhecido: {name}")
    cards = CARD_PALETTES[name]
    return cards[slot_index % len(cards)]


def canvas(fmt: str) -> tuple[int, int]:
    if fmt not in CANVAS:
        raise KeyError(f"formato desconhecido: {fmt}")
    return CANVAS[fmt]
