"""OpenAIPlannerAdapter — Responses API + Structured Outputs (§5-§15).

Decisões de arquitetura (§83):
  - HTTP direto via `requests` (já é dependência do app) — zero SDK novo.
  - store=False: chamadas stateless, sem conversas persistentes (§12).
  - Nenhuma tool habilitada — planejamento estruturado puro (§13).
  - Retry de TRANSPORTE (429/5xx/conn) separado do repair SEMÂNTICO (§93).
  - Erros sanitizados: HTTP status → kind estável; corpo da resposta
    nunca vaza para a UI/log (pode ecoar conteúdo do prompt).

Modelo default central: DEFAULT_MODEL (§6). Luna via config (§7) — nunca
troca silenciosa.
"""

from __future__ import annotations

import json
import os
import time

import requests

from .. import vocabulary as V
from ..canonical import (plan_identity, request_identity,  # noqa: E501
                         sha256_of)
from ..errors import PlannerCancelled, PlannerError
from ..openai_compat import (derive_openai_strict_schema,
                             normalize_openai_storyboard_output)
from ..validate import load_schema, validate_plan_collect
from .base import (MODE_SOURCE_TEXT, MODE_TOPIC, PlannerRequest,
                   PlannerResult, scene_count_hint)

DEFAULT_MODEL = "gpt-6.1-sol"      # §6 — gate live da Fase 10A
ECONOMY_MODEL = "gpt-6-luna"       # §7 — avaliação posterior
DEFAULT_TIMEOUT_MS = 120_000       # §49 — suficiente p/ structured output
MAX_OUTPUT_TOKENS = 8192            # reasoning + até 5 cenas

_API_URL = "https://api.openai.com/v1/responses"
_API_KEY_ENV = "OPENAI_API_KEY"
_MODEL_ENV = "ASM_PLANNER_MODEL"

_PROMPT_RESOURCE = "planner/prompts/planner_v2.txt"

_CACHED_PROMPT: str | None = None


def load_system_prompt() -> str:
    global _CACHED_PROMPT
    if _CACHED_PROMPT is None:
        from ..resources import read_resource
        _CACHED_PROMPT = read_resource(_PROMPT_RESOURCE)
    return _CACHED_PROMPT


# ── schema para Structured Outputs strict ──────────────────────
# Derivação/normalização vivem em planner/openai_compat.py — o schema
# canônico NÃO muda; o provider recebe uma variante com todos os
# campos required e opcionais nullable, e nulls de volta são removidos
# antes da validação autoritativa.

_CACHED_STRICT_SCHEMA: dict | None = None


def _strict_schema() -> dict:
    """Variante strict do schema v1 (cacheada; canônico intacto)."""
    global _CACHED_STRICT_SCHEMA
    if _CACHED_STRICT_SCHEMA is None:
        _CACHED_STRICT_SCHEMA = derive_openai_strict_schema(load_schema())
    return _CACHED_STRICT_SCHEMA


def _user_block(request: PlannerRequest) -> str:
    """Bloco de conteúdo do usuário — delimitado para que instruções
    embutidas no texto-fonte permaneçam CONTEÚDO (§56/§57)."""
    if request.mode == MODE_SOURCE_TEXT:
        label = "SOURCE TEXT (planeje apenas a partir deste conteúdo)"
    else:
        label = "TOPIC (conhecimento geral permitido)"
    duration_line = ""
    n_scenes = scene_count_hint(request.target_duration_s)
    if request.target_duration_s and n_scenes:
        duration_line = (
            f"target_duration_s: {request.target_duration_s}\n"
            f"preferred_scene_count: {n_scenes} "
            f"(ajuste quantidade de cenas e extensão da narração "
            f"ao alvo; nunca prometa duração exata)\n"
        )
    return (
        f"{label}:\n<<<\n{request.text.strip()}\n>>>\n\n"
        f"language: {request.language}\n"
        f"theme: {request.theme}\n"
        f"{duration_line}"
        f"Produce the storyboard plan now."
    )


class OpenAIPlannerAdapter:
    provider_id = "openai"

    def __init__(self, *, model: str | None = None,
                 api_key: str | None = None,
                 timeout_ms: int | None = None,
                 max_repairs: int = 1,
                 max_transport_retries: int = 1,
                 http_post=None,
                 sleep=time.sleep):
        self.model = model or os.environ.get(_MODEL_ENV) or DEFAULT_MODEL
        self._api_key = api_key if api_key is not None \
            else os.environ.get(_API_KEY_ENV, "")
        self.timeout_ms = timeout_ms or DEFAULT_TIMEOUT_MS
        self.max_repairs = max_repairs
        self.max_transport_retries = max_transport_retries
        self._post = http_post or requests.post
        self._sleep = sleep

    # ── transporte ─────────────────────────────────────────────

    def _http(self, payload: dict, timeout_s: float):
        """POST com retry limitado a falhas de transporte/rate-limit."""
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        attempt = 0
        while True:
            try:
                resp = self._post(_API_URL, json=payload, headers=headers,
                                  timeout=timeout_s)
            except requests.Timeout as exc:
                raise PlannerError(
                    "O serviço de planejamento não respondeu a tempo.",
                    kind="timeout") from exc
            except requests.RequestException as exc:
                if attempt < self.max_transport_retries:
                    attempt += 1
                    self._sleep(min(2.0 * attempt, 5.0))
                    continue
                raise PlannerError(
                    "Falha de comunicação com o serviço de planejamento.",
                    kind="provider_error") from exc

            status = getattr(resp, "status_code", 0) or 0
            details = self._error_details(resp)
            if status in (401, 403):
                raise PlannerError(
                    "Credencial do planner recusada.", kind="auth_failed",
                    details=details)
            if status == 429 or status >= 500:
                if attempt < self.max_transport_retries:
                    attempt += 1
                    retry_after = 0.0
                    try:
                        retry_after = float(
                            resp.headers.get("Retry-After") or 0)
                    except Exception:
                        pass
                    self._sleep(min(max(retry_after, 1.0 * attempt), 10.0))
                    continue
                raise PlannerError(
                    "O serviço de planejamento está indisponível.",
                    kind="rate_limited" if status == 429
                    else "provider_error", details=details)
            if status >= 400:
                raise PlannerError(
                    "O serviço de planejamento recusou o pedido.",
                    kind="provider_error", details=details)
            try:
                return resp.json(), self._request_id(resp)
            except Exception as exc:
                raise PlannerError(
                    "Resposta do planner malformada.",
                    kind="malformed_response",
                    details=self._error_details(resp)) from exc

    # ── diagnóstico de erro do provider (§20-§22) ────────────────

    @staticmethod
    def _request_id(resp) -> str:
        """x-request-id / request-id do provider — diagnóstico only."""
        try:
            h = resp.headers or {}
            return (h.get("x-request-id") or h.get("request-id") or "")
        except Exception:
            return ""

    def _error_details(self, resp) -> dict:
        """Diagnóstico interno sanitizado — nunca credenciais nem
        headers completos nem corpo integral."""
        det: dict = {"http_status": getattr(resp, "status_code", None)}
        rid = self._request_id(resp)
        if rid:
            det["request_id"] = rid
        try:
            err = (resp.json() or {}).get("error") or {}
        except Exception:
            err = {}
        if isinstance(err, dict):
            for key in ("type", "code", "param"):
                val = err.get(key)
                if isinstance(val, str) and val:
                    det[f"error_{key}"] = val[:128]
            msg = err.get("message")
            if isinstance(msg, str) and msg:
                # sanitiza: nunca ecoa credencial nem mais de 240 chars
                if self._api_key:
                    msg = msg.replace(self._api_key, "***")
                det["error_message"] = msg[:240]
        return det

    # ── extração do plano ──────────────────────────────────────

    @staticmethod
    def _extract_plan(body: dict) -> dict:
        """output[] → message → content[] output_text → JSON plano.
        Recusas e incompletudes têm tipos próprios — nunca parseamos
        refusal como plano (§47/§48)."""
        if not isinstance(body, dict):
            raise PlannerError("Resposta do planner malformada.",
                               kind="malformed_response")
        status = body.get("status")
        if status == "incomplete":
            raise PlannerError(
                "Resposta do planner incompleta.", kind="incomplete")
        if status == "failed" or body.get("error"):
            raise PlannerError(
                "O serviço de planejamento falhou.", kind="provider_error")
        output = body.get("output")
        if not isinstance(output, list):
            raise PlannerError("Resposta do planner malformada.",
                               kind="malformed_response")
        for item in output:
            if not isinstance(item, dict) or item.get("type") != "message":
                continue
            for part in item.get("content") or []:
                if not isinstance(part, dict):
                    continue
                if part.get("type") == "refusal":
                    raise PlannerError(
                        "O planner recusou o pedido.", kind="refused")
                if part.get("type") == "output_text":
                    text = part.get("text")
                    if not isinstance(text, str) or not text.strip():
                        continue
                    try:
                        # strict schema emite null p/ opcionais →
                        # normaliza guiado pelo schema canônico
                        return normalize_openai_storyboard_output(
                            json.loads(text), load_schema())
                    except Exception as exc:
                        raise PlannerError(
                            "Resposta do planner malformada.",
                            kind="malformed_response") from exc
        raise PlannerError(
            "Resposta do planner incompleta.", kind="incomplete")

    # ── chamada ────────────────────────────────────────────────

    def _call(self, request: PlannerRequest,
              repair_issues: list | None = None
              ) -> tuple[dict, dict, int, str]:
        system = load_system_prompt()
        user = _user_block(request)
        if repair_issues:
            issues_txt = "; ".join(
                f"{i.get('path', '?')}: {i.get('message', '')[:120]}"
                for i in repair_issues[:10])
            user += (
                "\n\nThe previous plan failed validation. Fix ALL issues "
                "and return a corrected plan only:\n" + issues_txt)
        payload = {
            "model": self.model,
            "store": False,
            "input": [
                {"role": "developer",
                 "content": [{"type": "input_text", "text": system}]},
                {"role": "user",
                 "content": [{"type": "input_text", "text": user}]},
            ],
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "asm_storyboard_plan",
                    "schema": _strict_schema(),
                    "strict": True,
                },
            },
            "max_output_tokens": MAX_OUTPUT_TOKENS,
        }
        t0 = time.monotonic()
        body, request_id = self._http(payload, self.timeout_ms / 1000.0)
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        usage = body.get("usage") if isinstance(body, dict) else None
        plan = self._extract_plan(body)
        return (plan, (usage if isinstance(usage, dict) else {}),
                elapsed_ms, request_id)

    # ── interface ──────────────────────────────────────────────

    def plan(self, request: PlannerRequest) -> PlannerResult:
        if request.is_cancelled and request.is_cancelled():
            raise PlannerCancelled("cancelled")
        if not self._api_key:
            raise PlannerError(
                "Planner LLM não configurado (OPENAI_API_KEY ausente).",
                kind="provider_unavailable")
        text = (request.text or "").strip()
        if request.mode not in (MODE_TOPIC, MODE_SOURCE_TEXT):
            raise PlannerError("Modo de planejamento inválido.",
                               kind="invalid_request")
        if not text:
            raise PlannerError("Entrada de planejamento vazia.",
                               kind="invalid_request")
        if len(text) > V.MAX_INPUT_CHARS:
            raise PlannerError(
                "Entrada excede o limite do planner.", kind="invalid_request")

        req_id = request_identity({
            "mode": request.mode, "text": text, "language": request.language,
            "theme": request.theme, "model": self.model,
            "prompt_version": V.PROMPT_VERSION,
            "schema_version": V.SCHEMA_VERSION,
            "provider": self.provider_id})

        provider_schema_hash = sha256_of(_strict_schema())
        plan, usage, elapsed, provider_req_id = self._call(request)
        issues = validate_plan_collect(plan)
        repairs = 0
        if issues:
            # §43-46: no máximo 1 repair, mesmo provider/modelo.
            if request.is_cancelled and request.is_cancelled():
                raise PlannerCancelled("cancelled")
            repairs = 1
            plan, usage2, elapsed2, provider_req_id = \
                self._call(request, issues)
            elapsed += elapsed2
            usage = usage2 or usage
            issues = validate_plan_collect(plan)
            if issues:
                raise PlannerError(
                    "O planner não produziu um plano válido.",
                    kind="semantic_invalid", issues=issues)

        if request.is_cancelled and request.is_cancelled():
            raise PlannerCancelled("cancelled")
        return PlannerResult(
            plan=plan, provider_id=self.provider_id, model=self.model,
            request_sha256=req_id, plan_sha256=plan_identity(plan),
            duration_ms=elapsed, usage=usage, repairs=repairs,
            provider_request_id=provider_req_id,
            provider_schema_sha256=provider_schema_hash)
