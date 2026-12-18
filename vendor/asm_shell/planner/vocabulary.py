"""Vocabulário semântico permitido do planner (Fase 10A).

Todo valor aqui é derivado do que o ASM Scene Engine já prova e valida:
layouts slot-based do layout-resolver, efeitos do enum de animação do
SceneSpec v1, temas registrados (themes/*.json) e o registry interno de
ícones builtin (src/visual/icons.ts — 44 chaves, geometria original).

O LLM só pode falar este vocabulário; o compilador traduz para contratos.
"""

PLANNER_FORMAT = "ASMStoryboardPlan"
PLANNER_VERSION = 1

PROMPT_VERSION = "asm-storyboard-planner-v2"
SCHEMA_VERSION = "asm-storyboard-plan-v1"

# ── visual_type semântico → layout SceneSpec ───────────────────
# Cada tipo semântico mapeia deterministicamente para um layout slot-
# driven do engine. Nada aqui expõe geometria/CSS ao modelo.
VISUAL_TYPES = {
    "title":        "title_center",
    "key_points":   "three_column",
    "process":      "process",
    "timeline":     "timeline",
    "comparison":   "comparison",
    "statistic":    "statistic",
    "quote":        "quote",
    "split":        "split",
    "cause_effect": "split",
    "diagram":      "diagram",
    "summary":      "three_column",
}

# ── kinds de elemento semântico ────────────────────────────────
ELEMENT_KINDS = (
    "concept",     # nó/card conceitual rotulado
    "step",        # etapa ordenada (process/timeline)
    "statistic",   # valor numérico destacado
    "label",       # texto de apoio
    "callout",     # label apontando para outro elemento
    "icon_ref",    # ícone do registry builtin
)

# ── relações semânticas entre elementos ────────────────────────
RELATIONSHIP_KINDS = (
    "sequence",    # fluxo A→B (seta/connector)
    "cause",       # causa→efeito (seta/connector)
    "contrast",    # oposição (layout comparison/split)
    "part_of",     # composição/hierarquia
)

# ── intenções de efeito (beat → elemento) ──────────────────────
# O compilador mapeia cada intenção para efeitos SceneSpec reais.
EFFECT_INTENTS = ("reveal", "draw", "emphasize", "count", "highlight")

# ── temas registrados no engine (themes/*.json → campo name) ───
THEMES = (
    "educational_cartoon_white",
    "professional_light",
    "dark_tech",
)
DEFAULT_THEME = "educational_cartoon_white"

# ── registry builtin de ícones do engine (44 chaves) ───────────
ICON_KEYS = (
    "check", "cross", "warning", "info", "question",
    "arrow-right", "arrow-left", "arrow-up", "arrow-down",
    "plus", "minus", "heart", "brain", "lightbulb", "book",
    "clock", "calendar", "person", "people", "shield",
    "star", "target", "chart", "document", "search", "gear",
    "home", "location", "wave", "droplet", "sun", "cloud",
    "leaf", "bolt", "lock", "key", "database", "network",
    "server", "folder", "eye", "flame", "snowflake", "molecule",
)

# ── bounds (conservadores — Fase 10A) ──────────────────────────
MIN_SCENES = 3
MAX_SCENES = 5
MAX_ELEMENTS_PER_SCENE = 12
MIN_BEATS_PER_SCENE = 1
MAX_BEATS_PER_SCENE = 6
MAX_RELATIONSHIPS_PER_SCENE = 8
MAX_TITLE_CHARS = 90
MAX_SUBTITLE_CHARS = 140
MAX_ELEMENT_TEXT_CHARS = 240
MAX_BEAT_TEXT_CHARS = 500
MAX_SUMMARY_CHARS = 400
MAX_INPUT_CHARS = 20_000          # tópico ou artigo curto — §16
ID_PATTERN = r"^[a-z0-9_-]{1,48}$"
SCENE_ID_PATTERN = r"^scene-[0-9]{3}$"
BEAT_ID_PATTERN = r"^beat-[0-9]{3}$"
