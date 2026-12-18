"""Adaptador local: modelo pequeno rodando na maquina do usuario.

Fala com qualquer servidor OpenAI-compatible em localhost (llama.cpp
`llama-server` e o caso padrao). A saida e presa ao JSON Schema do
VisualBrief v1, entao o modelo nao consegue devolver HTML/CSS/SVG.

Env:
  MOTIONLAB_LOCAL_BASE_URL  (default http://127.0.0.1:8080)
  MOTIONLAB_LOCAL_MODEL     (default "local")
  MOTIONLAB_LOCAL_TIMEOUT   (default 180 s)
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from .prompts import SYSTEM, build_user_prompt

BASE_URL = os.environ.get("MOTIONLAB_LOCAL_BASE_URL", "http://127.0.0.1:8080")
MODEL = os.environ.get("MOTIONLAB_LOCAL_MODEL", "local")
TIMEOUT = int(os.environ.get("MOTIONLAB_LOCAL_TIMEOUT", "180"))


class DirectorUnavailable(RuntimeError):
    """O diretor local nao respondeu (modelo ausente, off, timeout, etc.)."""


def _post(url: str, payload: dict, headers: dict) -> dict:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers=headers,
                                     method="POST")
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return json.loads(response.read().decode("utf-8"))


def available() -> bool:
    """Checa se ha um servidor local respondendo (sem custo, sem efeitos)."""
    try:
        with urllib.request.urlopen(f"{BASE_URL}/v1/models", timeout=3) as resp:
            return resp.status == 200
    except Exception:
        return False


def plan_with_local(text: str, language: str, theme: str, fmt: str,
                    schema: dict, title: str | None = None,
                    min_scenes: int = 3, max_scenes: int = 8) -> dict:
    """Pede um VisualBrief ao modelo local. Levanta DirectorUnavailable."""
    payload = {
        "model": MODEL,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": build_user_prompt(
                text, theme, fmt, language, schema, min_scenes, max_scenes)},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "visual_brief_v1",
                "strict": True,
                "schema": schema,
            },
        },
    }
    try:
        raw = _post(f"{BASE_URL}/v1/chat/completions", payload,
                    {"Content-Type": "application/json"})
    except urllib.error.URLError as exc:
        raise DirectorUnavailable(f"modelo local indisponivel: {exc}") from exc
    except Exception as exc:  # noqa: BLE001 - fallback fecha a porta
        raise DirectorUnavailable(f"modelo local falhou: {exc}") from exc

    try:
        content = raw["choices"][0]["message"]["content"]
        return json.loads(content)
    except (KeyError, IndexError, json.JSONDecodeError) as exc:
        raise DirectorUnavailable(f"resposta do modelo local invalida: {exc}") from exc
