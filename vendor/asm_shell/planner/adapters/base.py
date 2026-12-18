"""Contrato provider-neutral do planner (§4/§51).

PlannerAdapter.plan(request) → PlannerResult contendo um dict
ASMStoryboardPlan v1 (ainda não validado — a camada de serviço valida)
+ metadados de diagnóstico (nunca entram no SceneSpec).

O adapter NUNCA recebe chaves de API via request — credenciais vêm de
configuração/ambiente resolvida na construção do adapter.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional, Protocol

from .. import vocabulary as V

# Modos de entrada suportados (§79).
MODE_TOPIC = "topic"             # modelo usa conhecimento geral
MODE_SOURCE_TEXT = "source_text" # planejamento ancorado no texto


@dataclass(frozen=True)
class PlannerRequest:
    """Pedido de planejamento — apenas conteúdo, nunca credenciais."""
    mode: str                    # MODE_TOPIC | MODE_SOURCE_TEXT
    text: str                    # tópico curto ou artigo
    language: str = "pt-BR"
    theme: str = V.DEFAULT_THEME
    timeout_ms: Optional[int] = None
    is_cancelled: Optional[Callable[[], bool]] = None
    # 10C — alvo de duração vindo da UI; o planner traduz para
    # contagem de cenas/ritmo de narração dentro dos limites do schema.
    target_duration_s: Optional[int] = None


def scene_count_hint(target_duration_s: Optional[int]) -> Optional[int]:
    """Duração alvo → nº preferido de cenas (dentro de MIN/MAX_SCENES)."""
    if not target_duration_s:
        return None
    if target_duration_s <= 45:
        return 3
    if target_duration_s <= 90:
        return 4
    return V.MAX_SCENES


@dataclass
class PlannerResult:
    plan: dict
    provider_id: str
    model: str
    prompt_version: str = V.PROMPT_VERSION
    schema_version: str = V.SCHEMA_VERSION
    request_sha256: str = ""
    plan_sha256: str = ""
    duration_ms: int = 0
    usage: dict = field(default_factory=dict)
    repairs: int = 0
    provider_request_id: str = ""   # x-request-id do provider (§22)
    provider_schema_sha256: str = ""  # schema DERIVADO — distinto do canônico


class PlannerAdapter(Protocol):
    """Interface mínima de um provider de planejamento."""

    provider_id: str

    def plan(self, request: PlannerRequest) -> PlannerResult: ...
