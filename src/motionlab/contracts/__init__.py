"""Contratos do MotionLab: schemas, validacao e compilacao.

- VisualBrief v1  : saida do Diretor (unico ponto de contato com IA).
- ScenePlan  v1   : plano de cena derivado, consumido pelo renderizador.
- SyncPlan   v1   : tempos medidos por cena (palavras, legendas, reveals).
"""

from .loaders import (
    SCHEMA_DIR,
    load_schema,
    validate_brief,
    validate_scene_plan,
    validate_sync_plan,
    validate_against,
)
from .compile import compile_brief, compile_scene

__all__ = [
    "SCHEMA_DIR",
    "load_schema",
    "validate_brief",
    "validate_scene_plan",
    "validate_sync_plan",
    "validate_against",
    "compile_brief",
    "compile_scene",
]
