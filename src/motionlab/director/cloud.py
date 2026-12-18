"""Adaptador de nuvem: endpoint OpenAI-compatible com BYOK.

Uma chamada por video (nao por cena, nao por imagem). Sobe somente o texto do
roteiro. A chave fica em DPAPI no Windows (padrão do `planner/` do ASM) e nunca
e registrada em log.

Env:
  MOTIONLAB_CLOUD_BASE_URL  (default https://api.openai.com/v1)
  MOTIONLAB_CLOUD_KEY       (obrigatorio; use um cofre/DPAPI no produto)
  MOTIONLAB_CLOUD_MODEL     (default gpt-4o-mini)
  MOTIONLAB_CLOUD_TIMEOUT   (default 120 s)
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from .prompts import SYSTEM, build_user_prompt

BASE_URL = os.environ.get("MOTIONLAB_CLOUD_BASE_URL", "https://api.openai.com/v1")
MODEL = os.environ.get("MOTIONLAB_CLOUD_MODEL", "gpt-4o-mini")
TIMEOUT = int(os.environ.get("MOTIONLAB_CLOUD_TIMEOUT", "120"))


class DirectorUnavailable(RuntimeError):
    """Nuvem indisponivel, sem credencial ou recusou o pedido."""


def available() -> bool:
    return bool(os.environ.get("MOTIONLAB_CLOUD_KEY"))


def plan_with_cloud(text: str, language: str, theme: str, fmt: str,
                     schema: dict, title: str | None = None,
                     min_scenes: int = 3, max_scenes: int = 8) -> dict:
    """Pede um VisualBrief a nuvem. Levanta DirectorUnavailable."""
    key = os.environ.get("MOTIONLAB_CLOUD_KEY")
    if not key:
        raise DirectorUnavailable("sem chave de nuvem configurada")

    payload = {
        "model": MODEL,
        "temperature": 0.3,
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
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        f"{BASE_URL}/chat/completions", data=body,
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {key}"},
        method="POST")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            raw = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise DirectorUnavailable(f"nuvem recusou o pedido (HTTP {exc.code})") from exc
    except Exception as exc:  # noqa: BLE001
        raise DirectorUnavailable(f"nuvem falhou: {exc}") from exc

    try:
        content = raw["choices"][0]["message"]["content"]
        return json.loads(content)
    except (KeyError, IndexError, json.JSONDecodeError) as exc:
        raise DirectorUnavailable(f"resposta da nuvem invalida: {exc}") from exc
