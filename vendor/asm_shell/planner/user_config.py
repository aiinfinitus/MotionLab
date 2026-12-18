"""Configuração de produto do provedor de IA (BYOK).

Persistência:
- `USER_DATA_DIR/ai_provider.json` — provider/model (não-secreto);
- `USER_DATA_DIR/.ai_provider_key` — blob DPAPI (Windows, por usuário).

Precedência:
- key:   OPENAI_API_KEY (env)  → stored DPAPI → indisponível
- model: ASM_PLANNER_MODEL env → stored → DEFAULT_MODEL
- provider: stored → "openai"

A chave nunca vai para JSON de config, logs, storyboard, projeto ou
resposta HTTP — só boolean de presença é exposto.
"""

import json
import os
import re

from config.settings import USER_DATA_DIR
from utils import secret_store

PROVIDER_OPENAI = "openai"
PROVIDER_FAKE = "fake"  # só selecionável com ASM_FAKE_PLANNER=1 (dev/teste)

SUPPORTED_PROVIDERS = (PROVIDER_OPENAI,)
SUPPORTED_MODELS = ("gpt-6.1-sol",)

ENV_KEY = "OPENAI_API_KEY"
ENV_MODEL = "ASM_PLANNER_MODEL"
ENV_FAKE = "ASM_FAKE_PLANNER"

CONFIG_PATH = os.path.join(USER_DATA_DIR, "ai_provider.json")
KEY_PATH = os.path.join(USER_DATA_DIR, ".ai_provider_key")

_KEY_RE = re.compile(r"^sk-\S{10,}$")


class AIConfigError(ValueError):
    """Entrada de configuração de IA inválida."""


def fake_provider_enabled() -> bool:
    return os.environ.get(ENV_FAKE, "").strip().lower() in \
        ("1", "true", "yes", "on")


def load_config() -> dict:
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            return data
    except FileNotFoundError:
        pass
    except Exception:
        pass
    return {}


def save_config(provider: str | None = None,
                model: str | None = None) -> dict:
    cfg = load_config()
    if provider is not None:
        allowed = SUPPORTED_PROVIDERS + (
            (PROVIDER_FAKE,) if fake_provider_enabled() else ())
        if provider not in allowed:
            raise AIConfigError("Provedor de IA não suportado.")
        cfg["provider"] = provider
    if model is not None:
        if model not in SUPPORTED_MODELS:
            raise AIConfigError("Modelo de IA não suportado.")
        cfg["model"] = model
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_PATH)
    return cfg


def save_key(api_key: str) -> None:
    key = (api_key or "").strip()
    if not _KEY_RE.fullmatch(key):
        raise AIConfigError(
            "Formato de chave inválido — use a chave completa "
            "fornecida pelo provedor (começa com 'sk-').")
    secret_store.save_secret(KEY_PATH, key)


def clear_key() -> None:
    secret_store.delete_secret(KEY_PATH)


def stored_key() -> str | None:
    return secret_store.load_secret(KEY_PATH)


def resolve_api_key() -> str | None:
    """env OPENAI_API_KEY → stored → None. Nunca loga o valor."""
    env = os.environ.get(ENV_KEY)
    if env and env.strip():
        return env.strip()
    return stored_key()


def resolve_model() -> str:
    env = os.environ.get(ENV_MODEL)
    if env and env.strip():
        return env.strip()
    return load_config().get("model") or _default_model()


def _default_model() -> str:
    from .adapters.openai import DEFAULT_MODEL
    return DEFAULT_MODEL


def resolve_provider() -> str:
    p = load_config().get("provider")
    if p == PROVIDER_FAKE and not fake_provider_enabled():
        p = PROVIDER_OPENAI
    return p if p in SUPPORTED_PROVIDERS + (PROVIDER_FAKE,) \
        else PROVIDER_OPENAI


def key_source() -> str | None:
    """'env' | 'stored' | None — nunca o valor."""
    if os.environ.get(ENV_KEY):
        return "env"
    if stored_key():
        return "stored"
    return None


def status() -> dict:
    """Metadados seguros para /api/ai-provider/config — sem segredo."""
    return {
        "provider": resolve_provider(),
        "model": resolve_model(),
        "configured": resolve_api_key() is not None,
        "key_source": key_source(),
        "supported_providers": list(SUPPORTED_PROVIDERS) + (
            [PROVIDER_FAKE] if fake_provider_enabled() else []),
        "supported_models": list(SUPPORTED_MODELS),
        "secure_store": secret_store.available(),
    }
