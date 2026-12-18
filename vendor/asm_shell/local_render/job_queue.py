"""
LocalJobManager — Fila local de processamento de vídeo.
Substitui Redis + Celery + QueueManager da versão cloud.

Usa queue.Queue + threading internamente.
Interface pública simples: enqueue, get_status, list_jobs.
"""

import json
import os
import queue
import threading
import uuid
from datetime import datetime, timezone
from typing import Callable, Dict, Optional
from config.settings import USER_DATA_DIR


class JobStatus:
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Job:
    def __init__(self, job_id: str, image_path: str, params: dict):
        self.job_id = job_id
        self.image_path = image_path
        self.params = params
        self.status = JobStatus.QUEUED
        self.progress = 0
        self.result: Optional[dict] = None
        self.error: Optional[str] = None
        self.created_at = datetime.now(timezone.utc)
        self.started_at: Optional[datetime] = None
        self.finished_at: Optional[datetime] = None
        self.cancelled_at: Optional[datetime] = None

    def to_dict(self) -> dict:
        return {
            "job_id": self.job_id,
            "status": self.status,
            "progress": self.progress,
            "result": self.result,
            "error": self.error,
            "image_path": self.image_path,
            "params": self.params,
            "created_at": self.created_at.isoformat(),
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "cancelled_at": self.cancelled_at.isoformat() if self.cancelled_at else None,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Job":
        def _parse_dt(v):
            """Histórico legado pode ter timestamps naive — normaliza p/ UTC."""
            try:
                d = datetime.fromisoformat(v)
                return d if d.tzinfo is not None else d.replace(tzinfo=timezone.utc)
            except Exception:
                return None

        job = cls(data["job_id"], data.get("image_path", ""), data.get("params", {}))
        job.status = data.get("status", JobStatus.QUEUED)
        job.progress = data.get("progress", 0)
        job.result = data.get("result")
        job.error = data.get("error")
        for attr in ("created_at", "started_at", "finished_at", "cancelled_at"):
            v = data.get(attr)
            if v:
                parsed = _parse_dt(v)
                if parsed is not None:
                    setattr(job, attr, parsed)
        return job


class LocalJobManager:
    """
    Gerenciador de jobs local com worker thread dedicado.
    Um job é processado por vez (adequado para render pesado em CPU local).
    """

    def __init__(self):
        self._queue: queue.Queue = queue.Queue()
        self._jobs: Dict[str, Job] = {}
        # RLock: cancel_job() pode chamar _save_history() já sob o lock —
        # com Lock simples o cancel de job QUEUED deadlockava o request.
        self._lock = threading.RLock()
        self._processor: Optional[Callable] = None
        self._merge_processor: Optional[Callable] = None
        self._slide_processor: Optional[Callable] = None
        self._worker_thread: Optional[threading.Thread] = None
        self._running = False
        self.history_file = os.path.join(USER_DATA_DIR, "jobs_history.json")
        self._load_history()

    def _save_history(self):
        """Salva trabalhos concluídos ou falhos em um JSON simples"""
        try:
            with self._lock:
                to_save = [j.to_dict() for j in self._jobs.values() if j.status in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED)]
            with open(self.history_file, 'w', encoding='utf-8') as f:
                json.dump(to_save, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[LocalJobManager] Erro ao salvar histórico: {e}")

    def _load_history(self):
        """Carrega do JSON jobs salvos e ignora/falha os que ficaram em PROCESSING se o app fechou abruptamente."""
        if not os.path.exists(self.history_file):
            return
        try:
            with open(self.history_file, 'r', encoding='utf-8') as f:
                loaded = json.load(f)
            for jdict in loaded:
                job = Job.from_dict(jdict)
                # Não tentaremos retormar processing, então eles nem são salvos pela lógica acima.
                self._jobs[job.job_id] = job
        except Exception as e:
            print(f"[LocalJobManager] Erro ao carregar histórico: {e}")

    def set_processor(self, processor: Callable):
        """
        Define a função que processa cada job.
        Assinatura esperada: processor(job: Job, progress_callback: Callable[[int], None]) -> dict
        """
        self._processor = processor

    def set_merge_processor(self, processor: Callable):
        """
        Define a função que processa jobs de merge.
        """
        self._merge_processor = processor

    def set_slide_processor(self, processor: Callable):
        """
        Define a função que processa jobs de vídeo de slides.
        """
        self._slide_processor = processor

    def set_scene_generation_processor(self, processor: Callable):
        """Define a função que processa jobs de geração de cena (9C2)."""
        self._scene_generation_processor = processor

    def register_processor(self, job_type: str, processor: Callable):
        """Registra processador para um job_type adicional (10C+)."""
        if not hasattr(self, "_extra_processors"):
            self._extra_processors = {}
        self._extra_processors[job_type] = processor

    def cancel_job(self, job_id: str) -> bool:
        """
        Marca um job para cancelamento.
        Funciona tanto para jobs QUEUED quanto PROCESSING.
        """
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return False
            if job.status in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED):
                return False

            # Remove da fila se ainda estiver queued
            if job.status == JobStatus.QUEUED:
                job.status = JobStatus.CANCELLED
                job.cancelled_at = datetime.now(timezone.utc)
                job.progress = 0
                try:
                    queue_ids = list(self._queue.queue)
                    if job_id in queue_ids:
                        new_queue: queue.Queue[str] = queue.Queue()
                        for qid in queue_ids:
                            if qid != job_id:
                                new_queue.put(qid)
                        self._queue = new_queue
                except Exception:
                    pass
                self._save_history()
                return True

            # Se estiver PROCESSING, marca flag para o worker/processador interromperem
            job._cancel_requested = True  # type: ignore
            return True

    def start(self):
        """Inicia o worker thread em background."""
        if self._running:
            return
        self._running = True
        self._worker_thread = threading.Thread(target=self._worker_loop, daemon=True, name="ASM-Worker")
        self._worker_thread.start()

    def stop(self):
        """Para o worker (gracefully)."""
        self._running = False

    def enqueue(self, image_path: str, params: dict) -> str:
        """
        Adiciona job à fila.
        Returns: job_id
        """
        job_id = str(uuid.uuid4())
        job = Job(job_id=job_id, image_path=image_path, params=params)
        with self._lock:
            self._jobs[job_id] = job
        self._queue.put(job_id)
        return job_id

    def get_status(self, job_id: str) -> Optional[dict]:
        """Retorna status atual de um job."""
        with self._lock:
            job = self._jobs.get(job_id)
        if not job:
            return None

        data = job.to_dict()

        # Enriquecer com posição na fila se queued
        if job.status == JobStatus.QUEUED:
            queued_ids = list(self._queue.queue)
            try:
                pos = queued_ids.index(job_id) + 1
            except ValueError:
                pos = 1
            data["queue_position"] = pos
            data["status_texto"] = (
                f"Aguardando na fila (posição {pos})..." if pos > 1 else "Você é o próximo!"
            )
        elif job.status == JobStatus.PROCESSING:
            data["status_texto"] = f"Renderizando... {job.progress}%"
        elif job.status == JobStatus.COMPLETED:
            data["status_texto"] = "Concluído!"
        elif job.status == JobStatus.FAILED:
            data["status_texto"] = f"Falha: {job.error or 'Erro desconhecido'}"
        elif job.status == JobStatus.CANCELLED:
            data["status_texto"] = "Cancelado pelo usuário."

        return data

    def list_jobs(self) -> list:
        """Lista todos os jobs conhecidos, do mais recente ao mais antigo."""
        with self._lock:
            jobs = list(self._jobs.values())
        jobs.sort(key=lambda j: j.created_at, reverse=True)
        return [j.to_dict() for j in jobs]

    def delete_job(self, job_id: str) -> str:
        """
        Remove um registro de job do histórico.

        Retorna "deleted", "not_found" ou "active". Jobs QUEUED ou
        PROCESSING nunca são removidos — o worker pode estar usando-os.
        """
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return "not_found"
            if job.status in (JobStatus.QUEUED, JobStatus.PROCESSING):
                return "active"
            del self._jobs[job_id]
        self._save_history()
        return "deleted"

    def register_completed(self, video_path: str, label: str = "Merged") -> str:
        """
        Registra um vídeo já pronto como job concluído (ex: resultado de merge).
        Não passa pela fila — é inserido diretamente como completed.
        Returns: job_id
        """
        job_id = str(uuid.uuid4())
        job = Job(job_id=job_id, image_path="__merged__", params={"label": label})
        job.status = JobStatus.COMPLETED
        job.progress = 100
        job.result = {"video_path": video_path, "message": f"{label} concluído."}
        job.started_at = datetime.now(timezone.utc)
        job.finished_at = datetime.now(timezone.utc)
        with self._lock:
            self._jobs[job_id] = job
        self._save_history()
        return job_id

    def get_queue_stats(self) -> dict:
        with self._lock:
            all_jobs = list(self._jobs.values())
        return {
            "queued": sum(1 for j in all_jobs if j.status == JobStatus.QUEUED),
            "processing": sum(1 for j in all_jobs if j.status == JobStatus.PROCESSING),
            "completed": sum(1 for j in all_jobs if j.status == JobStatus.COMPLETED),
            "failed": sum(1 for j in all_jobs if j.status == JobStatus.FAILED),
            "cancelled": sum(1 for j in all_jobs if j.status == JobStatus.CANCELLED),
            "total": len(all_jobs),
        }

    # ─────────────────────────────────────────────
    # Worker interno
    # ─────────────────────────────────────────────

    def _worker_loop(self):
        while self._running:
            # Captura a fila de onde o item saiu: cancel_job() pode trocar
            # self._queue enquanto um item já foi retirado — task_done tem
            # que ir para a MESMA queue, senão o contador quebra e o worker
            # morre com ValueError.
            q = self._queue
            try:
                job_id = q.get(timeout=1.0)
            except queue.Empty:
                continue

            with self._lock:
                job = self._jobs.get(job_id)
            if not job:
                q.task_done()
                continue

            # Não processa jobs já cancelados enquanto aguardavam na fila
            if job.status == JobStatus.CANCELLED:
                q.task_done()
                continue

            self._process_job(job)
            q.task_done()

    def _process_job(self, job: Job):
        # Verifica novamente antes de iniciar
        if getattr(job, "_cancel_requested", False) or job.status == JobStatus.CANCELLED:
            job.status = JobStatus.CANCELLED
            job.cancelled_at = datetime.now(timezone.utc)
            job.finished_at = datetime.now(timezone.utc)
            self._save_history()
            return

        job.status = JobStatus.PROCESSING
        job.started_at = datetime.now(timezone.utc)
        job.progress = 0

        def progress_callback(pct: int):
            job.progress = max(0, min(100, pct))

        # Escolhe processador baseado em job_type
        job_type = job.params.get("job_type", "render")
        if job_type == "merge":
            processor = self._merge_processor
            if not processor:
                job.status = JobStatus.FAILED
                job.error = "Processador de merge não configurado."
                return
        elif job_type == "slide_video":
            processor = self._slide_processor
            if not processor:
                job.status = JobStatus.FAILED
                job.error = "Processador de slides não configurado."
                return
        elif job_type == "scene_generation":
            processor = getattr(self, "_scene_generation_processor", None)
            if not processor:
                job.status = JobStatus.FAILED
                job.error = "Processador de geração de cena não configurado."
                return
        else:
            processor = getattr(self, "_extra_processors", {}).get(job_type)
            if not processor:
                processor = self._processor
            if not processor:
                job.status = JobStatus.FAILED
                job.error = "Nenhum processador configurado."
                return

        try:
            result = processor(job, progress_callback)
            job.status = JobStatus.COMPLETED
            job.progress = 100
            job.result = result
        except Exception as e:
            # Cancelamento voluntário não é falha
            if getattr(job, "_cancel_requested", False) or "cancel" in str(e).lower():
                job.status = JobStatus.CANCELLED
                job.error = None
                job.cancelled_at = datetime.now(timezone.utc)
            else:
                job.status = JobStatus.FAILED
                job.error = str(e)
                import traceback
                print(f"[LocalJobManager] Job {job.job_id} falhou: {e}")
                traceback.print_exc()
        finally:
            job.finished_at = datetime.now(timezone.utc)
            self._save_history()


# Instância global do gerenciador de jobs (singleton)
job_manager = LocalJobManager()
