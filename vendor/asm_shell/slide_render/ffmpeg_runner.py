"""
ffmpeg_runner — Execução cancelável de processos FFmpeg.

Abstração central para iniciar, monitorar e encerrar subprocessos FFmpeg,
incluindo cancelamento seguro via job_id, ocultação de janela no Windows
e captura de stderr.
"""

import os
import signal
import subprocess
import threading
import time
from typing import Callable, Dict, List, Optional

from utils.ffmpeg_resolver import get_ffmpeg_path


class FFmpegCancelledError(Exception):
    """Sinaliza que o processo FFmpeg foi cancelado pelo usuário."""


class FFmpegRunner:
    """
    Executor central de comandos FFmpeg com suporte a cancelamento.

    - Armazena o processo ativo por job_id.
    - Consulta a função cancelled_check periodicamente durante a execução.
    - Em cancelamento, tenta terminate, depois kill após timeout.
    - No Windows, usa CREATE_NO_WINDOW e, quando necessário, taskkill para
      encerrar subprocessos filhos.
    - Nunca usa shell=True.
    """

    _lock = threading.RLock()
    _active: Dict[str, subprocess.Popen] = {}

    def __init__(
        self,
        job_id: Optional[str] = None,
        cancelled_check: Optional[Callable[[], bool]] = None,
        poll_interval: float = 0.5,
        terminate_timeout: float = 5.0,
    ):
        self.job_id = job_id or str(id(self))
        self.cancelled_check = cancelled_check or (lambda: False)
        self.poll_interval = max(0.1, poll_interval)
        self.terminate_timeout = max(1.0, terminate_timeout)

    def _register(self, proc: subprocess.Popen) -> None:
        with self._lock:
            self._active[self.job_id] = proc

    def _unregister(self) -> None:
        with self._lock:
            self._active.pop(self.job_id, None)

    @classmethod
    def cancel_job(cls, job_id: str) -> bool:
        """
        Solicita cancelamento de um processo FFmpeg ativo.
        Retorna True se havia processo a ser cancelado.
        """
        with cls._lock:
            proc = cls._active.get(job_id)
        if not proc:
            return False
        cls._terminate_with_children(proc)
        return True

    @classmethod
    def _terminate_with_children(cls, proc: subprocess.Popen) -> None:
        """Tenta encerrar o processo e seus filhos no Windows."""
        try:
            if os.name == "nt" and proc.pid:
                # taskkill /T encerra o processo e seus descendentes
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    capture_output=True,
                    timeout=10,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                return
            else:
                proc.terminate()
        except Exception:
            pass

        # Aguarda um pouco e força kill
        try:
            time.sleep(0.5)
            if proc.poll() is None:
                proc.kill()
        except Exception:
            pass

    def run(
        self,
        cmd: List[str],
        output_path: Optional[str] = None,
        timeout: Optional[float] = 900.0,
    ) -> str:
        """
        Executa um comando FFmpeg de forma cancelável.

        Levanta FFmpegCancelledError se o job for cancelado.
        Levanta RuntimeError se o processo falhar.
        Retorna stderr (str) em caso de sucesso.
        """
        if self.cancelled_check():
            raise FFmpegCancelledError("Cancelado antes da execução.")

        ffmpeg = get_ffmpeg_path()
        first = os.path.basename(cmd[0]).lower() if cmd else ""
        full_cmd = (
            [ffmpeg, *cmd[1:]]
            if first in ("ffmpeg", "ffmpeg.exe")
            else cmd
        )

        creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

        proc: Optional[subprocess.Popen] = None
        try:
            proc = subprocess.Popen(
                full_cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=creation_flags,
            )
            self._register(proc)

            start = time.time()
            stdout = b""
            stderr = b""
            while True:
                try:
                    stdout, stderr = proc.communicate(timeout=self.poll_interval)
                    break
                except subprocess.TimeoutExpired:
                    if self.cancelled_check():
                        self._terminate_with_children(proc)
                        raise FFmpegCancelledError("Cancelado durante execução.")
                    if timeout is not None and (time.time() - start) > timeout:
                        self._terminate_with_children(proc)
                        raise RuntimeError("Timeout ao executar FFmpeg")

            exit_code = proc.returncode
            if exit_code != 0:
                err = stderr.decode("utf-8", errors="replace")
                raise RuntimeError(f"FFmpeg falhou: {err}\nComando: {' '.join(full_cmd)}")

            if output_path and (not os.path.exists(output_path) or os.path.getsize(output_path) == 0):
                raise RuntimeError(f"FFmpeg não gerou saída válida: {output_path}")

            return stderr.decode("utf-8", errors="replace")
        finally:
            self._unregister()
            if proc is not None:
                try:
                    if proc.poll() is None:
                        self._terminate_with_children(proc)
                    proc.stdout.close() if proc.stdout else None
                    proc.stderr.close() if proc.stderr else None
                except Exception:
                    pass


def run_ffmpeg(
    cmd: List[str],
    output_path: Optional[str] = None,
    job_id: Optional[str] = None,
    cancelled_check: Optional[Callable[[], bool]] = None,
    timeout: Optional[float] = 900.0,
) -> str:
    """Função auxiliar para executar FFmpeg com cancelamento opcional."""
    runner = FFmpegRunner(job_id=job_id, cancelled_check=cancelled_check)
    return runner.run(cmd, output_path=output_path, timeout=timeout)
