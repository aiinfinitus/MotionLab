"""
slide_processor — Integra o motor slide_render com o LocalJobManager.

Responsabilidades:
- Orquestrar a renderização de cenas e projeto.
- Fornecer cancelamento real de subprocessos FFmpeg.
- Garantir limpeza do diretório temporário do job.
- Preservar arquivos originais e vídeo final persistido.
"""

import os
import shutil
import threading
from typing import Any, Callable, Dict, Optional

from config.settings import TEMP_DIR, UPLOADS_DIR, VIDEOS_DIR
from local_render.job_queue import Job
from slide_render.exceptions import SlideRenderError
from slide_render.ffmpeg_runner import FFmpegCancelledError, FFmpegRunner
from slide_render.models import SlideVideoRenderSettings, VideoScene
from slide_render.project_renderer import render_project
from slide_render.scene_renderer import render_scene


# Estado de cancelamento por job_id
_cancel_state: Dict[str, bool] = {}
_lock = threading.RLock()


def _set_cancelled(job_id: str) -> None:
    with _lock:
        _cancel_state[job_id] = True


def _clear_cancelled(job_id: str) -> None:
    with _lock:
        _cancel_state.pop(job_id, None)


def _is_cancelled(job_id: str) -> bool:
    with _lock:
        return _cancel_state.get(job_id, False)


def cancel_slide_job(job_id: str) -> bool:
    """Solicita cancelamento de um job de slides e tenta parar FFmpeg ativo."""
    _set_cancelled(job_id)
    cancelled = FFmpegRunner.cancel_job(job_id)
    return cancelled or True


def _cleanup_job_dir(job_dir: str, preserve: Optional[list] = None) -> None:
    """Remove diretório temporário do job, exceto caminhos em preserve."""
    if not job_dir or not os.path.exists(job_dir):
        return
    preserve_set = set(os.path.realpath(p) for p in (preserve or []) if p and os.path.exists(p))
    try:
        # Nunca remove fora de TEMP_DIR/jobs
        real_job_dir = os.path.realpath(job_dir)
        real_temp = os.path.realpath(TEMP_DIR)
        if not _is_path_inside(real_job_dir, real_temp):
            return

        for root, dirs, files in os.walk(job_dir, topdown=False):
            for name in files:
                fpath = os.path.join(root, name)
                if os.path.realpath(fpath) in preserve_set:
                    continue
                try:
                    os.remove(fpath)
                except Exception:
                    pass
            for name in dirs:
                dpath = os.path.join(root, name)
                if os.path.realpath(dpath) in preserve_set:
                    continue
                try:
                    os.rmdir(dpath)
                except Exception:
                    pass
        try:
            os.rmdir(job_dir)
        except Exception:
            pass
    except Exception:
        pass


def _is_path_inside(path: str, base_dir: str) -> bool:
    """Verifica se path está dentro de base_dir."""
    try:
        return os.path.commonpath([os.path.realpath(path), os.path.realpath(base_dir)]) == os.path.realpath(base_dir)
    except ValueError:
        return False


def _ensure_job_dirs(job_dir: str) -> None:
    os.makedirs(job_dir, exist_ok=True)
    os.makedirs(os.path.join(job_dir, "source"), exist_ok=True)
    os.makedirs(os.path.join(job_dir, "audio"), exist_ok=True)
    os.makedirs(os.path.join(job_dir, "scenes"), exist_ok=True)
    os.makedirs(os.path.join(job_dir, "concat"), exist_ok=True)
    os.makedirs(os.path.join(job_dir, "output"), exist_ok=True)


def process_slide_job(job: Job, progress_callback: Callable[[int], None]) -> Dict[str, Any]:
    """
    Processa um job de renderização de cenas de vídeo.
    """
    params = job.params or {}
    scenes_data = params.get("scenes", [])
    settings_data = dict(params.get("settings", {}))
    # Fase 8: transição é por cena — settings globais legadas não são
    # campos de SlideVideoRenderSettings e seriam rejeitadas no **kwargs.
    settings_data.pop("transition_type", None)
    settings_data.pop("transition_duration_sec", None)
    music_data = params.get("music") or {}

    music_config = None
    if music_data.get("path"):
        from slide_render.background_music import BackgroundMusicConfig
        music_config = BackgroundMusicConfig(
            path=music_data["path"],
            volume=float(music_data.get("volume", 0.50)),
            ducking_enabled=bool(music_data.get("ducking_enabled", True)),
            fade_in_sec=float(music_data.get("fade_in_sec", 1.0)),
            fade_out_sec=float(music_data.get("fade_out_sec", 2.0)),
        )

    if not scenes_data:
        raise SlideRenderError("Nenhuma cena fornecida para renderização.")

    settings = SlideVideoRenderSettings(**settings_data)

    job_id = job.job_id
    job_dir = os.path.join(TEMP_DIR, "jobs", job_id)
    _ensure_job_dirs(job_dir)

    _clear_cancelled(job_id)

    def cancelled_check() -> bool:
        return _is_cancelled(job_id)

    def scene_job_progress(percent: int) -> None:
        # Mapeia progresso da cena (0-100) para faixa 0-80 do job
        progress_callback(int(percent * 0.8))

    final_path: Optional[str] = None
    scenes: list = []

    try:
        total = len(scenes_data)
        for idx, sdict in enumerate(scenes_data, start=1):
            if cancelled_check():
                raise FFmpegCancelledError("Cancelado pelo usuário.")

            scene = VideoScene(**sdict)
            scene.order = idx
            scenes_dir = os.path.join(job_dir, "scenes", scene.id)
            os.makedirs(scenes_dir, exist_ok=True)

            base_progress = int((idx - 1) / total * 80)

            def scene_progress(pct: int, base=base_progress, total_scenes=total):
                scene_job_progress(base + int(pct / total_scenes))

            render_scene(
                scene,
                scenes_dir,
                settings,
                scene_progress,
                job_id=job_id,
                cancelled_check=cancelled_check,
            )
            scenes.append(scene)

        if cancelled_check():
            raise FFmpegCancelledError("Cancelado pelo usuário.")

        def project_progress(pct: int):
            progress_callback(int(80 + pct * 0.2))

        final_path = render_project(
            scenes,
            os.path.join(job_dir, "output"),
            settings,
            progress_callback=project_progress,
            music_config=music_config,
            cancelled_check=cancelled_check,
            job_id=job_id,
        )

        # Persiste o vídeo final em VIDEOS_DIR
        final_filename = f"slide_video_{job_id}.mp4"
        persisted_path = os.path.join(VIDEOS_DIR, final_filename)
        os.makedirs(VIDEOS_DIR, exist_ok=True)
        os.replace(final_path, persisted_path)

        return {
            "video_path": persisted_path,
            "filename": final_filename,
            "file_size_bytes": os.path.getsize(persisted_path),
            "scenes": len(scenes),
        }

    except FFmpegCancelledError:
        raise SlideRenderError("Cancelado pelo usuário.")
    except SlideRenderError:
        raise
    except Exception as exc:
        raise SlideRenderError(f"Erro ao renderizar vídeo de slides: {exc}") from exc
    finally:
        # Em caso de sucesso, o vídeo já foi movido para VIDEOS_DIR.
        # Em falha/cancelamento, removemos tudo.
        preserve = [final_path] if final_path and os.path.exists(final_path) else []
        _cleanup_job_dir(job_dir, preserve=preserve)
        _clear_cancelled(job_id)
