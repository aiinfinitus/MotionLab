"""Self-bridge mode do TTS (Fase 9D) — modo interno do executável.

O ASM Scene Engine invoca o TTS provider bridge como processo-filho:
  <python_path> <bridge_path>            (desenvolvimento)
  <AnimatedSlidesMaker.exe> --internal-asm-tts-bridge   (empacotado)

Neste modo o executável NÃO inicia o app: lê um JSON do stdin, executa
providers/tts-bridge.py dentro do próprio interpretador embutido
(edge_tts / kokoro_onnx / onnxruntime já são dependências bundled) e
escreve um JSON no stdout — o MESMO protocolo da fase 8D1/9C2.

Single source of truth: o arquivo providers/tts-bridge.py do engine é
staged verbatim em packaging/scene_engine/runtime/bridge/ e embutido
como data file — zero duplicação de lógica, zero drift.

Resolução do bridge (fail-closed):
  1. ASM_SCENE_ENGINE_BRIDGE env (dev/teste — caminho explícito);
  2. runtime bundled: <BASE_DIR>/asm-scene-engine/bridge/tts-bridge.py
     (frozen) ou packaging/scene_engine/runtime/bridge/tts-bridge.py
     (staging local para teste de desenvolvimento).
"""

from __future__ import annotations

import io
import json
import os
import runpy
import shutil
import sys
import tempfile

BRIDGE_FLAG = "--internal-asm-tts-bridge"


def _bundled_base() -> str:
    if getattr(sys, "frozen", False):
        return sys._MEIPASS  # type: ignore[attr-defined]
    return os.path.dirname(os.path.abspath(__file__))


def _bridge_candidates() -> list:
    env = os.environ.get("ASM_SCENE_ENGINE_BRIDGE", "").strip()
    base = _bundled_base()
    return [
        env,
        os.path.join(base, "asm-scene-engine", "bridge", "tts-bridge.py"),
        os.path.join(base, "packaging", "scene_engine", "runtime",
                     "bridge", "tts-bridge.py"),
    ]


def _resolve_bridge() -> str:
    for cand in _bridge_candidates():
        if cand and os.path.isfile(cand):
            return cand
    raise FileNotFoundError("bridge")


def _reattach_stdio() -> None:
    """Reata stdin/stdout/stderr aos fds reais do processo.

    Em build windowed (console=False) PyInstaller deixa sys.std* como
    None; o engine filho sempre herda pipes nos fds 0/1/2 — é deles que
    o protocolo JSON fala. Sem pipes (execução direta) os fds não
    existem e falhamos fechado.
    """
    sys.stdin = io.TextIOWrapper(
        io.BufferedReader(io.FileIO(0, "rb")),
        encoding="utf-8", errors="replace")
    sys.stdout = io.TextIOWrapper(
        io.BufferedWriter(io.FileIO(1, "wb")),
        encoding="utf-8", errors="replace", write_through=True)
    sys.stderr = io.TextIOWrapper(
        io.BufferedWriter(io.FileIO(2, "wb")),
        encoding="utf-8", errors="replace", write_through=True)


def _emit_error(out, code: str, message: str) -> None:
    out.write(json.dumps(
        {"status": "error", "error": {"code": code, "message": message}},
        ensure_ascii=False))
    out.flush()


def _ascii_safe(path: str) -> bool:
    try:
        path.encode("ascii")
        return True
    except UnicodeEncodeError:
        return False


def _espeak_data_complete(path: str) -> bool:
    return os.path.isfile(os.path.join(path, "phontab"))


def _mirror_espeak_data(src: str, dst: str) -> bool:
    """Cópia idempotente + promoção atômica por rename (corrida de dois
    bridges é benigna: quem perde o rename usa o diretório completo)."""
    tmp = f"{dst}.tmp-{os.getpid()}"
    try:
        if os.path.isdir(tmp):
            shutil.rmtree(tmp, ignore_errors=True)
        shutil.copytree(src, tmp)
        try:
            os.replace(tmp, dst)
        except OSError:
            shutil.rmtree(tmp, ignore_errors=True)
        return _espeak_data_complete(dst)
    except OSError:
        shutil.rmtree(tmp, ignore_errors=True)
        return False


def _ensure_ascii_espeak_data() -> None:
    """espeak-ng recebe data_path como utf-8 → fopen ANSI (cp1252) —
    qualquer caractere não-ASCII no prefixo do install quebra a carga
    do phontab. Se o path bundled não for ASCII-safe, espelha o
    espeak-ng-data (~19MB) para um diretório ASCII-safe e redireciona
    espeakng_loader.get_data_path() para a cópia."""
    try:
        import espeakng_loader
    except Exception:
        return
    try:
        data_path = espeakng_loader.get_data_path()
    except Exception:
        return
    if _ascii_safe(data_path):
        return
    for base in (os.environ.get("ProgramData"), tempfile.gettempdir()):
        if not base or not _ascii_safe(base):
            continue
        safe = os.path.join(
            base, "AnimatedSlidesMaker", "espeak-ng-data")
        if _espeak_data_complete(safe) or \
                _mirror_espeak_data(data_path, safe):
            espeakng_loader.get_data_path = lambda: safe
            return


def bridge_main() -> int:
    """Entrypoint do modo --internal-asm-tts-bridge. Retorna exit code."""
    try:
        _reattach_stdio()
    except OSError:
        return 21  # sem pipes — não é um filho do engine
    out = sys.stdout
    try:
        bridge_path = _resolve_bridge()
    except OSError:
        _emit_error(out, "provider_error", "bridge runtime not found")
        return 21
    sys.argv = [bridge_path]
    _ensure_ascii_espeak_data()
    try:
        runpy.run_path(bridge_path, run_name="__main__")
        return 0
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 0
        return code
    except Exception:
        # O próprio bridge já sanitiza erros de provider; isto é
        # crash fora do guard dele — mensagem estável, sem traceback.
        _emit_error(out, "provider_error", "bridge runtime failure")
        return 21
