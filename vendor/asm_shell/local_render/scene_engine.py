"""Host do ASM Scene Engine (Fase 9C2) — fronteira de processo.

Responsabilidades:
  - montar o request "asm-scene-generation" v1 (arquivo, nunca argv solto);
  - invocar o entrypoint configurado (argv array, shell=False, stdout
    limitado, timeout explícito);
  - ler progresso de stderr (linhas "asm-progress {...}") → job.params;
  - cancelar matando apenas a árvore do processo-filho owned;
  - mapear result/exit codes para mensagens pt-BR sanitizadas;
  - auto-importar o AnimatedScenePackage v2 produzido pelo MESMO
    import_scene_package usado pelo upload manual.

O engine nunca recebe paths de projeto nem credenciais — só o request file,
o spec/plan (read-only) e um output_dir dentro de TEMP_DIR/scene_gen.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from typing import Optional

from config.settings import (
    BASE_DIR as BASE_DIR_APP,
    KOKORO_MODEL_PATH,
    KOKORO_VOICES_PATH,
    TEMP_DIR,
    UPLOADS_DIR,
)
from config.scene_engine import (
    SceneEngineConfigError,
    bundled_browser_dir,
    bundled_runtime_root,
    engine_command,
    engine_configured,
)
from utils.ffmpeg_resolver import get_ffmpeg_path, get_ffprobe_path
from slide_import.scene_package import (
    ScenePackageError,
    import_scene_package,
)

GEN_WORK_ROOT = os.path.join(TEMP_DIR, "scene_gen")

PROTOCOL = "asm-scene-generation"
PROTOCOL_VERSION = 1

MAX_STDOUT_BYTES = 1024 * 1024
MAX_STDERR_BYTES = 256 * 1024
DESCRIBE_TIMEOUT_MS = 120_000
GENERATE_DEFAULT_TIMEOUT_MS = 600_000
GENERATE_MAX_TIMEOUT_MS = 3_600_000

# Tabela de classes do protocolo → mensagem de produto (pt-BR).
_ERROR_MESSAGES = {
    "invalid_request": "Pedido de geração inválido.",
    "invalid_scene_spec": "O arquivo da cena é inválido.",
    "invalid_sync_plan": "O plano de sincronização é inválido.",
    "unsupported_capability": "Provider, voz ou precisão não suportados.",
    "provider_unavailable": "Motor de narração indisponível nesta máquina.",
    "provider_failure": "A geração de narração falhou no provider selecionado.",
    "render_failure": "Falha ao renderizar a animação da cena.",
    "package_failure": "Falha ao empacotar a cena gerada.",
    "cancelled": "Geração cancelada.",
    "internal": "Falha interna do gerador de cenas.",
    "unavailable": "Motor de geração não configurado nesta instalação.",
}

_PHASE_LABELS = {
    "validate_scene": "Validando cena…",
    "synthesize_narration": "Gerando narração…",
    "compile_sync": "Sincronizando…",
    "capture_frames": "Renderizando animação…",
    "encode_video": "Codificando vídeo…",
    "export_package": "Empacotando cena…",
    "complete": "Concluído",
}

# Processos-filho owned por job_id — cancelamento age só sobre eles.
_ACTIVE_PROCS: dict[str, subprocess.Popen] = {}

# ── Windows Job Objects (kill-on-close) ──────────────────────────────
# taskkill/atexit cobrem o fechamento gracioso; um kill abrupto do app
# deixaria o Node/engine órfão. O Job Object com LIMIT_KILL_ON_JOB_CLOSE
# faz o SO terminar a árvore inteira quando o último handle fecha —
# inclusive netos (headless-shell, self-bridge) porque filhos de um
# membro do job herdam a associação automaticamente.
_JOB_HANDLES: dict[int, int] = {}
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
_JobObjectExtendedLimitInformation = 9

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]


def _assign_kill_on_close(proc: subprocess.Popen) -> None:
    """Associa o processo-filho a um Job Object kill-on-close.

    Fail-open de propósito: se a associação falhar, o caminho gracioso
    (taskkill + atexit) continua protegendo o cancelamento normal.
    """
    if os.name != "nt":
        return
    try:
        k32 = ctypes.windll.kernel32
        job = k32.CreateJobObjectW(None, None)
        if not job:
            return
        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = (
            _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE)
        ok = k32.SetInformationJobObject(
            job, _JobObjectExtendedLimitInformation,
            ctypes.byref(info), ctypes.sizeof(info))
        if ok:
            ok = k32.AssignProcessToJobObject(job, proc._handle)
        if not ok:
            k32.CloseHandle(job)
            return
        _JOB_HANDLES[proc.pid] = job
    except Exception:
        pass


def _release_job(proc: subprocess.Popen) -> None:
    job = _JOB_HANDLES.pop(proc.pid, None)
    if job:
        try:
            ctypes.windll.kernel32.CloseHandle(job)
        except Exception:
            pass


class SceneGenerationError(RuntimeError):
    """Falha de geração com mensagem já sanitizada para a UI."""

    def __init__(self, message: str, kind: str = "internal"):
        super().__init__(message)
        self.kind = kind


class SceneGenerationCancelled(RuntimeError):
    """Cancelamento voluntário — não é falha."""


def generation_available() -> bool:
    return engine_configured()


def _runtime_block(provider: str) -> dict:
    """Runtime tool paths resolvidos pela configuração do app (não do usuário).

    Os assets Kokoro são incluídos sempre que configurados — o describe
    precisa deles para reportar disponibilidade real mesmo quando o
    request não é específico do provider.
    """
    python = os.environ.get("ASM_TTS_PYTHON") or sys.executable
    runtime = {
        "python_path": python,
        "ffmpeg_path": get_ffmpeg_path(),
        "ffprobe_path": get_ffprobe_path(),
    }
    if KOKORO_MODEL_PATH and KOKORO_VOICES_PATH:
        runtime["kokoro_model_path"] = KOKORO_MODEL_PATH
        runtime["kokoro_voices_path"] = KOKORO_VOICES_PATH
    # Fase 9D — runtime bundled: o TTS bridge roda no self-bridge mode do
    # próprio executável (edge_tts/kokoro já são deps embutidas). Em dev,
    # o equivalente é "python run.py --internal-asm-tts-bridge".
    if bundled_runtime_root():
        flag = "--internal-asm-tts-bridge"
        if getattr(sys, "frozen", False):
            argv = [sys.executable, flag]
        else:
            argv = [sys.executable,
                    os.path.join(BASE_DIR_APP, "run.py"), flag]
        runtime["tts_bridge_argv"] = argv
        runtime["python_path"] = sys.executable
    return runtime


def _engine_env() -> Optional[dict]:
    """Env do processo-filho do engine; None = herda sem alterações.

    Fase 9D — quando há runtime bundled, PLAYWRIGHT_BROWSERS_PATH aponta
    para <bundle>/browser (registry root com chromium_headless_shell-<rev>):
    o Playwright resolve o browser pinado sem nunca baixar nada em runtime.
    """
    browser_dir = bundled_browser_dir()
    if not browser_dir:
        return None
    env = dict(os.environ)
    env["PLAYWRIGHT_BROWSERS_PATH"] = browser_dir
    return env


def _spawn_engine(entry: str, request: dict, work_dir: str) -> subprocess.Popen:
    argv = engine_command(entry)
    if argv is None:
        raise SceneGenerationError(
            _ERROR_MESSAGES["unavailable"], kind="unavailable")
    request_path = os.path.join(work_dir, "request.json")
    with open(request_path, "w", encoding="utf-8") as fh:
        json.dump(request, fh, ensure_ascii=False)
    creationflags = 0
    if os.name == "nt":
        creationflags = subprocess.CREATE_NO_WINDOW
    env = _engine_env()
    try:
        proc = subprocess.Popen(
            argv + ["--request", request_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            creationflags=creationflags,
            env=env,
        )
        _assign_kill_on_close(proc)
        return proc
    except SceneEngineConfigError:
        raise
    except Exception:
        raise SceneGenerationError(
            "Não foi possível iniciar o gerador de cenas.", kind="internal")


def _terminate_owned(proc: subprocess.Popen) -> None:
    """Encerra apenas a árvore do processo-filho owned (nada de taskkill amplo)."""
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            proc.kill()
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
    finally:
        _release_job(proc)


def _cleanup_active_procs() -> None:
    """App-close: nenhum Node/Python/Chromium/FFmpeg órfão de geração."""
    for proc in list(_ACTIVE_PROCS.values()):
        try:
            if proc.poll() is None:
                _terminate_owned(proc)
        except Exception:
            pass


import atexit  # noqa: E402
atexit.register(_cleanup_active_procs)


def _read_result(proc: subprocess.Popen, timeout_ms: int,
                 on_progress=None, is_cancelled=None) -> tuple:
    """Lê stdout/stderr com limites, timeout e checagem de cancelamento.

    Ambos os streams são drenados por threads daemon — o loop principal
    fica livre para cancel/timeout mesmo sem saída do processo-filho.
    """
    import threading

    deadline = time.monotonic() + timeout_ms / 1000.0
    stdout_chunks: list[bytes] = []
    stdout_len = [0]
    stderr_len = [0]
    stderr_lines: list[str] = []

    def _drain_stdout():
        try:
            while True:
                chunk = proc.stdout.read(65536)
                if not chunk:
                    break
                stdout_len[0] += len(chunk)
                if stdout_len[0] <= MAX_STDOUT_BYTES:
                    stdout_chunks.append(chunk)
        except Exception:
            pass

    def _drain_stderr():
        try:
            for raw in iter(proc.stderr.readline, b""):
                stderr_len[0] += len(raw)
                if stderr_len[0] > MAX_STDERR_BYTES:
                    continue
                line = raw.decode("utf-8", errors="replace").rstrip()
                stderr_lines.append(line)
                if line.startswith("asm-progress "):
                    try:
                        ev = json.loads(line[len("asm-progress "):])
                        if on_progress and isinstance(ev, dict):
                            on_progress(ev)
                    except Exception:
                        pass
        except Exception:
            pass

    t_out = threading.Thread(target=_drain_stdout, daemon=True)
    t_err = threading.Thread(target=_drain_stderr, daemon=True)
    t_out.start()
    t_err.start()

    try:
        while proc.poll() is None:
            if is_cancelled and is_cancelled():
                _terminate_owned(proc)
                raise SceneGenerationCancelled()
            if stdout_len[0] > MAX_STDOUT_BYTES * 2:
                _terminate_owned(proc)
                raise SceneGenerationError(
                    "Resposta do gerador excedeu o limite.", kind="internal")
            if time.monotonic() > deadline:
                _terminate_owned(proc)
                raise SceneGenerationError(
                    "A geração excedeu o tempo máximo permitido.",
                    kind="internal")
            time.sleep(0.05)
    finally:
        t_out.join(timeout=15)
        t_err.join(timeout=15)

    stdout = b"".join(stdout_chunks).decode("utf-8", errors="replace").strip()
    if not stdout:
        raise SceneGenerationError(
            "O gerador não produziu resposta.", kind="internal")
    try:
        result = json.loads(stdout.splitlines()[-1])
    except Exception:
        raise SceneGenerationError(
            "Resposta do gerador inválida.", kind="internal")
    return result, proc.returncode


def _error_result(result: dict, returncode: int) -> None:
    err = result.get("error") if isinstance(result.get("error"), dict) else {}
    kind = str(err.get("kind", "internal"))
    message = _ERROR_MESSAGES.get(kind, _ERROR_MESSAGES["internal"])
    # issues do engine já são lógicos (sem paths) — anexados para diagnóstico
    # de DevTools apenas; a UI mostra só a mensagem mapeada.
    detail = ""
    issues = err.get("issues")
    if isinstance(issues, list) and issues:
        first = issues[0]
        if isinstance(first, dict) and isinstance(first.get("message"), str):
            detail = f" [{first['message'][:160]}]"
    raise SceneGenerationError(message + detail, kind=kind)


def describe_providers(provider: Optional[str] = None,
                       language: Optional[str] = None,
                       include_voices: bool = True) -> list:
    """describe-providers via fronteira de processo. Falha → exceção
    SceneGenerationError sanitizada; engine ausente → []."""
    if not engine_configured():
        return []
    work_dir = os.path.join(GEN_WORK_ROOT, f"describe-{uuid.uuid4().hex}")
    os.makedirs(work_dir, exist_ok=True)
    try:
        request = {
            "protocol": PROTOCOL,
            "version": PROTOCOL_VERSION,
            "runtime": _runtime_block(provider or "ms-edge-tts"),
            "include_voices": include_voices,
            "timeout_ms": DESCRIBE_TIMEOUT_MS,
        }
        if provider:
            request["provider"] = provider
        if language:
            request["language"] = language
        proc = _spawn_engine("describe-providers", request, work_dir)
        try:
            result, code = _read_result(proc, DESCRIBE_TIMEOUT_MS)
        finally:
            _release_job(proc)
        if not isinstance(result, dict) or result.get("status") != "ok":
            _error_result(result, code)
        providers = result.get("providers")
        if not isinstance(providers, list):
            raise SceneGenerationError(
                "Resposta do gerador inválida.", kind="internal")
        return providers
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def list_voices(provider: str, language: Optional[str] = None) -> list:
    """Inventário de vozes do provider via describe-providers (UI cacheia)."""
    providers = describe_providers(
        provider=provider, language=language, include_voices=True)
    for p in providers:
        if p.get("adapter_id") == provider:
            voices = p.get("voices")
            if isinstance(voices, list):
                return [
                    {"voice_id": v.get("voice_id"),
                     "language": v.get("language"),
                     "label": v.get("label") or v.get("voice_id")}
                    for v in voices
                    if isinstance(v, dict) and isinstance(v.get("voice_id"), str)
                ]
            return []
    return []


def provider_statuses() -> list:
    """Disponibilidade + capacidades por provider (sem inventário de vozes)."""
    return describe_providers(include_voices=False)


def _import_generated_package(package_dir: str) -> dict:
    """Auto-import pelo MESMO importer do upload manual de pacote."""
    from app_desktop import _scenes_from_import_result  # mesma montagem

    dest_root = os.path.join(UPLOADS_DIR, "scene_packages")
    result = import_scene_package(package_dir, dest_root)
    return {
        "import_dir": result.import_dir,
        "format": result.format,
        "version": result.version,
        "producer": result.producer,
        "scene_count": len(result.scenes),
        "scenes": _scenes_from_import_result(result),
    }


def process_scene_generation_job(job, progress_callback) -> dict:
    """Processor do job_type 'scene_generation' no LocalJobManager.

    params esperados (já validados pelo endpoint):
      project_key, title, narration{language,segments}, tts{provider,voice},
      spec_path, plan_path?, timeout_ms?
    """
    params = job.params or {}
    # O endpoint já criou params["work_dir"] com spec/plan em staging.
    # Aceitamos apenas dirs dentro de GEN_WORK_ROOT.
    staged = params.get("work_dir")
    root_real = os.path.realpath(GEN_WORK_ROOT)
    if (isinstance(staged, str) and staged
            and os.path.dirname(os.path.realpath(staged)) == root_real
            and os.path.isdir(staged)):
        work_dir = staged
    else:
        work_dir = os.path.join(GEN_WORK_ROOT, job.job_id)
        os.makedirs(work_dir, exist_ok=True)
    package_dir = os.path.join(work_dir, "package")

    def _is_cancelled():
        return getattr(job, "_cancel_requested", False)

    def _on_progress(ev: dict):
        phase = ev.get("phase")
        if isinstance(phase, str) and phase in _PHASE_LABELS:
            job.params["gen_phase"] = phase
            job.params["gen_phase_label"] = _PHASE_LABELS[phase]
            if phase == "capture_frames":
                idx, tot = ev.get("index"), ev.get("total")
                if isinstance(idx, int) and isinstance(tot, int) and tot > 0:
                    progress_callback(20 + int(70 * idx / tot))
                    return
            base = {
                "validate_scene": 5, "synthesize_narration": 10,
                "compile_sync": 18, "capture_frames": 20,
                "encode_video": 90, "export_package": 95, "complete": 100,
            }
            if phase in base:
                progress_callback(base[phase])

    try:
        tts = params["tts"]
        request = {
            "protocol": PROTOCOL,
            "version": PROTOCOL_VERSION,
            "scene_spec_path": params["spec_path"],
            "narration": {
                "language": params["narration"]["language"],
                "segments": params["narration"]["segments"],
            },
            "tts": {
                "provider": tts["provider"],
                "voice": tts["voice"],
            },
            "runtime": _runtime_block(tts["provider"]),
            "output_dir": package_dir,
            "timeout_ms": min(
                int(params.get("timeout_ms") or GENERATE_DEFAULT_TIMEOUT_MS),
                GENERATE_MAX_TIMEOUT_MS),
        }
        if params.get("plan_path"):
            request["sync_plan_path"] = params["plan_path"]
        if params.get("title"):
            request["scene_title"] = params["title"]
        if params["narration"].get("lead_in_ms") is not None:
            request["narration"]["lead_in_ms"] = params["narration"]["lead_in_ms"]
        if params["narration"].get("tail_hold_ms") is not None:
            request["narration"]["tail_hold_ms"] = params["narration"]["tail_hold_ms"]
        if params.get("asset_root"):
            request["asset_root"] = params["asset_root"]

        proc = _spawn_engine("generate-narrated-scene", request, work_dir)
        _ACTIVE_PROCS[job.job_id] = proc
        try:
            timeout = request["timeout_ms"] + 60_000  # margem p/ cleanup
            result, code = _read_result(
                proc, timeout,
                on_progress=_on_progress, is_cancelled=_is_cancelled)
        finally:
            _ACTIVE_PROCS.pop(job.job_id, None)
            _release_job(proc)

        if _is_cancelled():
            raise SceneGenerationCancelled()
        if not isinstance(result, dict) or result.get("status") != "ok":
            _error_result(result, code)

        # ── auto-import: mesma autoridade do import manual ──
        pkg_path = result.get("package_path")
        if not isinstance(pkg_path, str) or not os.path.isdir(pkg_path):
            raise SceneGenerationError(
                "O pacote gerado não foi encontrado.", kind="internal")
        # O output_dir do request é sempre o workspace do job — nunca fora.
        if os.path.realpath(pkg_path) != os.path.realpath(package_dir):
            raise SceneGenerationError(
                "Resposta do gerador inválida.", kind="internal")

        job.params["gen_phase"] = "importing"
        job.params["gen_phase_label"] = "Importando cena…"
        try:
            imported = _import_generated_package(pkg_path)
        except ScenePackageError as e:
            raise SceneGenerationError(
                f"O pacote gerado não passou na validação de importação. "
                f"[{str(e)[:160]}]", kind="package_failure")

        imported["project_key"] = params.get("project_key")
        imported["scene_engine"] = {
            "scene_id": result.get("scene_id"),
            "precision": result.get("precision"),
            "segment_count": result.get("segment_count"),
            "has_word_timing": result.get("has_word_timing"),
            "duration_ms": result.get("duration_ms"),
            "adapter_id": result.get("adapter_id"),
        }
        return imported
    except SceneGenerationCancelled:
        raise
    except SceneGenerationError:
        raise
    except Exception as e:
        raise SceneGenerationError(
            "Falha interna na geração da cena.", kind="internal") from e
    finally:
        # Cleanup: staging do pacote gerado some após o import — a mídia
        # já é project-owned em UPLOADS_DIR/scene_packages.
        keep = os.environ.get("ASM_SCENE_GEN_KEEP_WORKSPACE") == "1"
        if not keep:
            shutil.rmtree(work_dir, ignore_errors=True)
