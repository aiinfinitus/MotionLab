"""Erros do planner — sempre sanitizados para a camada de produto.

Nenhum PlannerError carrega API key, Authorization header, URLs internas
de provider, tracebacks ou payload bruto do usuário. `kind` é estável
para mapeamento/testes; `issues` carrega erros de validação estruturados
(path + message) quando aplicável.
"""

from __future__ import annotations


class PlannerError(RuntimeError):
    """Falha de planejamento com `kind` estável e mensagem sanitizada.

    `details` carrega diagnóstico interno (HTTP status, error.type/
    code/param do provider, request id) — NUNCA credenciais, headers
    completos ou payload do usuário. Não entra na mensagem pública.
    """

    def __init__(self, message: str, kind: str = "internal",
                 issues: list | None = None,
                 details: dict | None = None):
        super().__init__(message)
        self.kind = kind
        self.issues = issues or []
        self.details = details or {}

    def to_dict(self) -> dict:
        return {"error": {"kind": self.kind, "message": str(self),
                          **({"issues": self.issues} if self.issues else {})}}


class PlannerCancelled(RuntimeError):
    """Cancelamento voluntário durante planejamento — não é falha."""


KINDS = (
    "invalid_request",      # entrada do usuário inválida (mode/texto)
    "provider_unavailable", # sem API key / SDK ausente
    "provider_error",       # erro HTTP não mapeado (sanitizado)
    "auth_failed",          # 401/403
    "rate_limited",         # 429 após política de retry
    "timeout",              # timeout de transporte
    "refused",              # provider recusou (safety etc.)
    "incomplete",           # output incompleto (max tokens etc.)
    "malformed_response",   # JSON inválido / shape inesperado
    "schema_invalid",       # não valida contra o JSON Schema v1
    "semantic_invalid",     # válido no schema, inválido semanticamente
    "cancelled",            # cancelado pelo job/usuário
    "internal",
)
