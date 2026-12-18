"""
Processador de jobs: conecta LocalJobManager ao pipeline de render.
Define a função que será registrada no job_manager.set_processor().
"""

import os
from local_render.job_queue import Job
from local_render.pipeline import generate_sketch_video, merge_videos_local
from typing import Callable, List


def process_job(job: Job, progress_callback: Callable[[int], None]) -> dict:
    """
    Função processadora registrada no LocalJobManager.
    Recebe um Job, executa o pipeline e retorna o resultado.
    """
    params = job.params

    video_path, message = generate_sketch_video(
        image_path=job.image_path,
        frame_rate=params.get("frame_rate", 30),
        sketch_duration_sec=params.get("sketch_duration_sec", 12.0),
        fill_duration_sec=params.get("fill_duration_sec", 6.0),
        draw_mode=params.get("draw_mode", "Apenas Contornos"),
        hand_path=params.get("hand_path"),
        hand_mask_path=params.get("hand_mask_path"),
        hand_ox=params.get("hand_ox", 0),
        hand_oy=params.get("hand_oy", 0),
        art_filter=params.get("art_filter", "original"),
        narration_text=params.get("narration_text"),
        narration_voice=params.get("narration_voice", "pt-BR-FranciscaNeural"),
        tts_override_path=params.get("tts_override_path"),
        bg_music=params.get("bg_music", "none"),
        camera_effect=params.get("camera_effect", "estatica"),
        quality_mode=params.get("quality_mode", "auto"),
        stroke_width=params.get("stroke_width", 2),
        progress_callback=progress_callback,
    )

    if not video_path:
        raise RuntimeError(message)

    size = os.path.getsize(video_path) if os.path.exists(video_path) else 0
    return {
        "video_path": video_path,
        "message": message,
        "file_size_bytes": size,
        "filename": os.path.basename(video_path),
    }


def process_merge_job(job: Job, progress_callback: Callable[[int], None]) -> dict:
    """
    Processa um job de merge assíncrono.
    Espera params: job_ids (list), bg_music (str)
    """
    params = job.params
    job_ids = params.get("job_ids", [])
    bg_music = params.get("bg_music", "none")

    # Atualiza progresso inicial
    progress_callback(10)

    # Busca os vídeos já concluídos — usa o singleton global
    video_paths = []
    from local_render.job_queue import job_manager
    for jid in job_ids:
        jd = job_manager.get_status(jid)
        if jd and jd.get("status") == "completed":
            vp = (jd.get("result") or {}).get("video_path")
            if vp and os.path.exists(vp):
                video_paths.append(vp)

    progress_callback(30)

    if not video_paths:
        raise RuntimeError("Nenhum vídeo pronto para mesclar.")

    # Merge
    output_path, message = merge_videos_local(video_paths, bg_music=bg_music)
    progress_callback(90)

    if not output_path:
        raise RuntimeError(message)

    progress_callback(100)

    size = os.path.getsize(output_path) if os.path.exists(output_path) else 0
    return {
        "video_path": output_path,
        "message": message,
        "merged": True,
        "filename": os.path.basename(output_path),
        "file_size_bytes": size,
    }
