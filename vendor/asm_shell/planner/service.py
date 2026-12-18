"""Serviço de planejamento — cola adapter + validação + compiler.

plan_and_compile(request, adapter) → StoryboardBundle:
  plan validado + contracts compilados + metadados de diagnóstico.

A validação autoritativa roda aqui para TODOS os adapters — inclusive
o fake — garantindo que nenhum provider furta o contrato (§42).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from . import vocabulary as V
from .canonical import plan_identity
from .compile import CompiledScene, compile_storyboard_plan
from .errors import PlannerError
from .validate import validate_plan
from .adapters.base import (MODE_SOURCE_TEXT, MODE_TOPIC, PlannerRequest,
                            PlannerResult)


@dataclass
class StoryboardBundle:
    plan: dict
    plan_sha256: str
    request_sha256: str
    scenes: list[CompiledScene]
    provider_id: str
    model: str
    repairs: int
    duration_ms: int
    usage: dict = field(default_factory=dict)


def normalize_request(mode: str, text: str, *, language="pt-BR",
                      theme=V.DEFAULT_THEME, timeout_ms=None,
                      is_cancelled=None,
                      target_duration_s=None) -> PlannerRequest:
    """Constrói+valida o request antes de chamar qualquer provider."""
    if mode not in (MODE_TOPIC, MODE_SOURCE_TEXT):
        raise PlannerError("Modo de planejamento inválido.",
                           kind="invalid_request")
    clean = (text or "").strip()
    if not clean:
        raise PlannerError("Entrada de planejamento vazia.",
                           kind="invalid_request")
    if len(clean) > V.MAX_INPUT_CHARS:
        raise PlannerError(
            f"Entrada excede {V.MAX_INPUT_CHARS} caracteres.",
            kind="invalid_request")
    if theme not in V.THEMES:
        raise PlannerError("Tema não registrado.", kind="invalid_request")
    if target_duration_s is not None:
        try:
            target_duration_s = int(target_duration_s)
        except (TypeError, ValueError):
            raise PlannerError("Duração alvo inválida.",
                               kind="invalid_request")
        if not 15 <= target_duration_s <= 600:
            raise PlannerError("Duração alvo fora do intervalo "
                               "permitido.", kind="invalid_request")
    return PlannerRequest(mode=mode, text=clean, language=language,
                          theme=theme, timeout_ms=timeout_ms,
                          is_cancelled=is_cancelled,
                          target_duration_s=target_duration_s)


def plan_and_compile(request: PlannerRequest,
                     adapter) -> StoryboardBundle:
    """Provider → plano validado → contratos compilados.

    O adapter valida internamente (repair loop); aqui revalidamos o
    resultado final — defesa em profundidade para providers que possam
    pular a validação.
    """
    t0 = time.monotonic()
    result: PlannerResult = adapter.plan(request)
    validate_plan(result.plan)          # fail-closed, sempre
    scenes = compile_storyboard_plan(result.plan, validate=False)
    return StoryboardBundle(
        plan=result.plan,
        plan_sha256=plan_identity(result.plan),
        request_sha256=result.request_sha256,
        scenes=scenes,
        provider_id=result.provider_id,
        model=result.model,
        repairs=result.repairs,
        duration_ms=int((time.monotonic() - t0) * 1000),
        usage=result.usage)


def default_adapter(provider: str | None = None, **kwargs):
    """Resolve o adapter pelo identificador lógico.

    'fake' nunca exige credencial nem rede. 'openai' resolve a key via
    ambiente na construção — a chamada falha fechado se ausente.
    """
    if provider in (None, "fake"):
        from .adapters.fake import DeterministicFakePlannerAdapter
        return DeterministicFakePlannerAdapter()
    if provider == "openai":
        from .adapters.openai import OpenAIPlannerAdapter
        return OpenAIPlannerAdapter(**kwargs)
    raise PlannerError(f"Provider de planner desconhecido: {provider!r}",
                       kind="invalid_request")
