"""Resolução da fronteira de processo com o ASM Scene Engine (Fase 9C2/9D).

O AnimatedSlidesMaker NUNCA assume um checkout de desenvolvimento. A
localização do runtime do engine é explicitamente configurada, nesta ordem:

1. ASM_SCENE_ENGINE_CMD — JSON argv array completo
   (ex.: ["node", "C:/engine/dist/src/cli/{entry}.js"]). O placeholder
   "{entry}" é substituído pelo nome do comando ("generate-narrated-scene"
   ou "describe-providers").
2. ASM_SCENE_ENGINE_ROOT — diretório raiz de uma instalação do engine;
   o comando vira "<node> <root>/dist/src/cli/{entry}.js" com node de
   ASM_NODE_EXE ou PATH (fallback dev, documentado).
3. Runtime bundled (Fase 9D): ASM_SCENE_ENGINE_BUNDLE ou, no pacote,
   <_MEIPASS>/asm-scene-engine/ (dev: packaging/scene_engine/runtime/).
   Node vem EXCLUSIVAMENTE de <bundle>/node/node.exe — nunca PATH.
4. scene-engine.json ao lado do app (BASE_DIR): {"command": [...]} ou
   {"engine_root": "...", "node": "..."}.

No build empacotado o runtime bundled é a fonte autoritativa: node,
engine dist + node_modules, browser (Playwright registry root) e
tts-bridge.py ficam sob <bundle>/, resolvidos por path — nunca por PATH,
cwd ou checkout de desenvolvimento. Nada aqui é user-controlled — o
request JSON viaja por arquivo, nunca vira argv solto.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from typing import Optional

from config.settings import BASE_DIR


class SceneEngineConfigError(RuntimeError):
    """Configuração do Scene Engine ausente/inválida — mensagem sanitizada."""


_ENTRYPOINTS = ("generate-narrated-scene", "describe-providers")
_BUNDLE_DIRNAME = "asm-scene-engine"


def bundled_runtime_root() -> Optional[str]:
    """Raiz do runtime bundled (node+engine+browser+bridge) ou None.

    Ordem: ASM_SCENE_ENGINE_BUNDLE (override explícito) → bundle frozen
    em _MEIPASS → staging local dev (packaging/scene_engine/runtime/).
    """
    env = os.environ.get("ASM_SCENE_ENGINE_BUNDLE", "").strip()
    if env:
        return os.path.abspath(env) if os.path.isdir(env) else None
    cand = os.path.join(BASE_DIR, _BUNDLE_DIRNAME)
    if os.path.isdir(cand):
        return cand
    if not getattr(sys, "frozen", False):
        dev = os.path.join(
            BASE_DIR, "packaging", "scene_engine", "runtime")
        if os.path.isdir(dev):
            return dev
    return None


def bundled_node_exe() -> Optional[str]:
    root = bundled_runtime_root()
    if not root:
        return None
    cand = os.path.join(root, "node", "node.exe")
    return cand if os.path.isfile(cand) else None


def bundled_engine_root() -> Optional[str]:
    root = bundled_runtime_root()
    if not root:
        return None
    cand = os.path.join(root, "engine")
    return cand if os.path.isdir(cand) else None


def bundled_browser_dir() -> Optional[str]:
    """Diretório-pai dos registry dirs do Playwright
    (PLAYWRIGHT_BROWSERS_PATH) — contém chromium_headless_shell-<rev>."""
    root = bundled_runtime_root()
    if not root:
        return None
    cand = os.path.join(root, "browser")
    return cand if os.path.isdir(cand) else None


def bundled_bridge_path() -> Optional[str]:
    root = bundled_runtime_root()
    if not root:
        return None
    cand = os.path.join(root, "bridge", "tts-bridge.py")
    return cand if os.path.isfile(cand) else None


def _config_file_path() -> str:
    return os.path.join(BASE_DIR, "scene-engine.json")


def _load_config_file() -> dict:
    path = _config_file_path()
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        raise SceneEngineConfigError("scene-engine.json inválido.")
    if not isinstance(data, dict):
        raise SceneEngineConfigError("scene-engine.json inválido.")
    return data


def _node_for_root(root: str, node_override: Optional[str] = None) -> str:
    node = node_override or os.environ.get("ASM_NODE_EXE") or shutil.which("node")
    if not node:
        raise SceneEngineConfigError("Runtime Node.js não encontrado.")
    return node


def _entry_under_root(root: str, entry: str) -> str:
    return os.path.join(root, "dist", "src", "cli", f"{entry}.js")


def _engine_root_command(root: str, entry: str, node: Optional[str]) -> list:
    entry_js = _entry_under_root(root, entry)
    if not os.path.isfile(entry_js):
        raise SceneEngineConfigError(
            "Instalação do Scene Engine incompleta (entrypoint ausente).")
    resolved = _node_for_root(root, node)
    return [resolved, entry_js]


def engine_command(entry: str) -> Optional[list]:
    """argv array para invocar <entry>; None quando não configurado."""
    if entry not in _ENTRYPOINTS:
        raise SceneEngineConfigError("Entrypoint de engine desconhecido.")

    cmd_env = os.environ.get("ASM_SCENE_ENGINE_CMD", "").strip()
    if cmd_env:
        try:
            argv = json.loads(cmd_env)
        except Exception:
            raise SceneEngineConfigError("ASM_SCENE_ENGINE_CMD não é JSON válido.")
        if (not isinstance(argv, list) or not argv
                or not all(isinstance(a, str) for a in argv)):
            raise SceneEngineConfigError("ASM_SCENE_ENGINE_CMD inválido.")
        return [a.replace("{entry}", entry) for a in argv]

    root_env = os.environ.get("ASM_SCENE_ENGINE_ROOT", "").strip()
    if root_env:
        return _engine_root_command(root_env, entry, None)

    # Fase 9D — runtime bundled (pacote autoritativo; staging local em dev).
    bundle_root = bundled_runtime_root()
    if bundle_root:
        engine_root = bundled_engine_root()
        node = bundled_node_exe()
        if not engine_root or not node:
            raise SceneEngineConfigError(
                "Runtime do Scene Engine incompleto nesta instalação.")
        return _engine_root_command(engine_root, entry, node)

    cfg = _load_config_file()
    if not cfg:
        return None
    if isinstance(cfg.get("command"), list) and cfg["command"]:
        if not all(isinstance(a, str) for a in cfg["command"]):
            raise SceneEngineConfigError("scene-engine.json: command inválido.")
        return [a.replace("{entry}", entry) for a in cfg["command"]]
    if isinstance(cfg.get("engine_root"), str) and cfg["engine_root"]:
        return _engine_root_command(
            cfg["engine_root"], entry,
            cfg.get("node") if isinstance(cfg.get("node"), str) else None)
    raise SceneEngineConfigError("scene-engine.json sem 'command' ou 'engine_root'.")


def engine_configured() -> bool:
    """True quando há uma configuração explícita utilizável."""
    try:
        return engine_command("describe-providers") is not None
    except SceneEngineConfigError:
        return False
