"""
scene_renderer — Renderiza uma cena individual de vídeo MP4 sincronizada com narração.
"""

import asyncio
import json
import os
import re
import subprocess
import sys
import logging
from typing import Callable, Optional, Dict, Any, Tuple

from engine.audio import generate_tts_audio, get_audio_duration
from slide_render.effects import build_scene_effect_filters
from slide_render.exceptions import FFmpegError
from slide_render.ffmpeg_runner import FFmpegCancelledError, run_ffmpeg
from slide_render.media_probe import probe_media
from slide_render.models import SlideVideoRenderSettings, VideoScene
from slide_render.subtitles import (
    build_cues,
    build_timed_cues,
    choose_ass_path,
    cleanup_ass_path,
    escape_ffmpeg_filter_path,
    write_ass,
)
from slide_render.video_normalizer import normalize_video
from utils.ffmpeg_resolver import get_ffmpeg_path

logger = logging.getLogger(__name__)

VALID_PLAYBACK_MODES = {"loop", "freeze_last", "trim"}


def render_scene(
    scene: VideoScene,
    output_dir: str,
    settings: SlideVideoRenderSettings,
    progress_callback: Optional[Callable[[int], None]] = None,
    job_id: Optional[str] = None,
    cancelled_check: Optional[Callable[[], bool]] = None,
) -> VideoScene:
    """
    Renderiza uma cena: ajusta duração do vídeo à narração e gera MP4 sincronizado.
    """
    os.makedirs(output_dir, exist_ok=True)

    if cancelled_check and cancelled_check():
        raise FFmpegCancelledError("Cancelado pelo usuário.")

    if progress_callback:
        progress_callback(5)

    # Validar playback_mode e campos visuais (Fase 8) — defesa em profundidade:
    # os enums já foram validados na entrada, mas o renderer nunca recebe
    # strings arbitrárias para montar filtros.
    if scene.playback_mode not in VALID_PLAYBACK_MODES:
        raise FFmpegError(f"playback_mode inválido: {scene.playback_mode}")
    from slide_project.models import COLOR_EFFECTS, MOTION_EFFECTS, TRANSITION_TYPES
    if scene.motion_effect not in MOTION_EFFECTS:
        raise FFmpegError(f"motion_effect inválido: {scene.motion_effect!r}")
    if scene.color_effect not in COLOR_EFFECTS:
        raise FFmpegError(f"color_effect inválido: {scene.color_effect!r}")
    if (scene.transition_type or "cut") not in TRANSITION_TYPES:
        raise FFmpegError(f"transition_type inválido: {scene.transition_type!r}")

    probe = probe_media(scene.source_video_path)
    scene.source_duration_sec = probe.get("video_duration_sec") or probe["duration_sec"]

    if scene.narration is not None:
        # Cena narrada por pacote (Fase 9B2): NarraçãoTiming é a
        # autoridade temporal. Gate de integridade ANTES de qualquer
        # composição — hash dos bytes do áudio + cadeia timing↔attachment.
        narration_ctx = _verify_narration_integrity(scene)
        # Bloco normalizado (lead_in_ms/tail_hold_ms sempre presentes)
        # passa a ser a referência da cena durante o render.
        scene.narration = narration_ctx
        if scene.keep_original_audio:
            raise FFmpegError(
                f"Cena '{scene.id}': narração de pacote não pode ser "
                "combinada com áudio original."
            )
        target_duration, final_audio_path = _render_narrated_timing(
            scene, settings, output_dir, probe, narration_ctx
        )
        if progress_callback:
            progress_callback(40)
        scene.output_duration_sec = target_duration
        subtitles_path = _prepare_subtitles(
            scene, settings, output_dir, target_duration
        )
        try:
            rendered_path = _build_scene_video(
                scene, settings, output_dir, target_duration,
                final_audio_path, progress_callback,
                subtitles_path=subtitles_path, job_id=job_id,
                cancelled_check=cancelled_check,
                force_mode="freeze_last",
            )
        finally:
            if subtitles_path:
                cleanup_ass_path(subtitles_path, output_dir)
        scene.rendered_video_path = rendered_path
        if progress_callback:
            progress_callback(100)
        return scene

    if scene.keep_original_audio:
        # Áudio original: conteúdo da faixa de áudio do MP4 fonte, sem
        # processamento de narração (loudnorm/trim/silêncios não se aplicam).
        if not probe["has_audio"]:
            raise FFmpegError(
                f"Cena '{scene.id}': áudio original solicitado, "
                "mas o vídeo não contém faixa de áudio."
            )
        original_audio_duration = (
            probe.get("audio_duration_sec") or probe["duration_sec"]
        )
        target_duration = max(
            original_audio_duration, settings.min_scene_duration_sec
        )
        scene.narration_duration_sec = None
        final_audio_path = None
    else:
        # Determinar áudio de narração seguindo a prioridade:
        # 1) áudio importado
        # 2) TTS a partir do texto
        # 3) áudio original, se habilitado
        # 4) silêncio (gerado abaixo)
        narration_audio_path = _resolve_narration_audio(scene, output_dir)
        if progress_callback:
            progress_callback(15)

        # Processar áudio: normalização loudnorm → remoção de silêncio final → medição
        processed_audio_path = _process_narration_audio(
            narration_audio_path, scene, settings, output_dir
        )
        if progress_callback:
            progress_callback(25)

        if processed_audio_path:
            scene.narration_audio_path = processed_audio_path
            measured_duration = get_audio_duration(processed_audio_path)
            target_duration = (
                measured_duration
                + settings.silence_before_sec
                + settings.silence_after_sec
            )
            scene.narration_duration_sec = measured_duration
        else:
            # Sem narração: manter duração original ou mínima
            target_duration = max(
                probe["duration_sec"] or settings.min_scene_duration_sec,
                settings.min_scene_duration_sec,
            )
            scene.narration_duration_sec = None

        # Gerar áudio final da cena (silêncio + narração + silêncio)
        final_audio_path = _build_final_audio(
            scene, settings, output_dir, target_duration, processed_audio_path
        )
        if progress_callback:
            progress_callback(40)
    scene.output_duration_sec = target_duration

    # Legendas: gerar cues + .ass SOMENTE após medir a duração real do
    # áudio processado (loudnorm/trim) — nunca a partir de estimativa.
    subtitles_path = _prepare_subtitles(
        scene, settings, output_dir, target_duration
    )

    # Ajustar duração do vídeo conforme playback_mode e mesclar com áudio final
    try:
        rendered_path = _build_scene_video(
            scene,
            settings,
            output_dir,
            target_duration,
            final_audio_path,
            progress_callback,
            subtitles_path=subtitles_path,
            job_id=job_id,
            cancelled_check=cancelled_check,
        )
    finally:
        if subtitles_path:
            cleanup_ass_path(subtitles_path, output_dir)

    scene.rendered_video_path = rendered_path
    if progress_callback:
        progress_callback(100)

    return scene


def _resolve_narration_audio(scene: VideoScene, output_dir: str) -> Optional[str]:
    """Resolve o áudio de narração: importado, TTS, áudio original ou nenhum."""
    # 1) áudio importado
    if scene.use_imported_audio and scene.narration_audio_path and os.path.exists(scene.narration_audio_path):
        normalized = os.path.join(output_dir, f"audio_{scene.id}_imported.mp3")
        _normalize_audio_file(scene.narration_audio_path, normalized)
        return normalized

    # 2) TTS quando houver texto
    if scene.narration_text and scene.narration_text.strip():
        tts_path = os.path.join(output_dir, f"audio_{scene.id}_tts.mp3")
        try:
            loop = asyncio.new_event_loop()
            try:
                loop.run_until_complete(
                    generate_tts_audio(scene.narration_text, scene.narration_voice or "pt-BR-FranciscaNeural", tts_path)
                )
            finally:
                loop.close()
        except Exception as exc:
            raise FFmpegError(f"Falha ao gerar TTS para cena {scene.id}: {exc}")
        if not os.path.exists(tts_path) or os.path.getsize(tts_path) == 0:
            raise FFmpegError(f"TTS não gerou áudio para cena {scene.id}")
        return tts_path

    # 3) áudio original mantido — será usado no vídeo final, não no áudio de narração
    return None


def _normalize_audio_file(input_path: str, output_path: str) -> str:
    """Normaliza arquivo de áudio para MP3 44100Hz estéreo 192k."""
    from engine.audio import _normalize_mp3
    _normalize_mp3(input_path, output_path)
    return output_path


# ─────────────────────────────────────────────
# Narração de pacote (Fase 9B2)
# ─────────────────────────────────────────────

# Tolerância áudio↔domínio do timing: mesma política do importer
# (AUDIO_DURATION_TOLERANCE_MS) — cobre padding de codec.
_NARRATED_AUDIO_TOLERANCE_SEC = 0.100
# Tolerância vídeo↔(lead+timing+tail): um frame do vídeo real + 1 ms,
# mesma política do importer (VIDEO_FRAME_SLACK_MS).
_NARRATED_VIDEO_SLACK_SEC = 0.001


def _verify_narration_integrity(scene: VideoScene) -> Dict[str, Any]:
    """
    Gate de integridade de render para cena narrada (Fase 9B2).

    Revalida o bloco embedded (estrutura + cadeia timing↔attachment) e
    verifica o SHA-256 real dos bytes do áudio da cena contra
    attachment.audio_sha256. Falha ANTES de qualquer composição FFmpeg.

    Erros ao chamador são sanitizados (sem path/stack); o detalhe
    interno vai apenas para o log.
    """
    try:
        from slide_project.exceptions import ProjectValidationError
        from slide_project.narration import validate_narration_block
        index = max(0, (scene.order or 1) - 1)
        block = validate_narration_block(scene.narration, index)
    except ProjectValidationError as exc:
        logger.warning("Cena %s: narration inválido: %s", scene.id, exc)
        raise FFmpegError(
            f"Cena '{scene.id}': metadados de narração inválidos."
        ) from None

    audio_path = scene.narration_audio_path
    if not audio_path or not os.path.isfile(audio_path):
        raise FFmpegError(
            f"Cena '{scene.id}': áudio de narração ausente."
        )
    from slide_import.scene_package import _canonical_sha256, _sha256_file
    try:
        actual = _sha256_file(audio_path)
    except Exception as exc:
        logger.warning("Cena %s: falha ao ler áudio de narração: %s",
                       scene.id, exc)
        raise FFmpegError(
            f"Cena '{scene.id}': não foi possível ler o áudio de narração."
        ) from None
    if actual != block["attachment"]["audio_sha256"]:
        logger.warning(
            "Cena %s: audio_sha256 diverge (attachment=%s real=%s).",
            scene.id, block["attachment"]["audio_sha256"], actual,
        )
        raise FFmpegError(
            f"Cena '{scene.id}': a verificação de integridade do áudio "
            "de narração falhou."
        )
    return block


def _render_narrated_timing(
    scene: VideoScene,
    settings: SlideVideoRenderSettings,
    output_dir: str,
    probe: dict,
    narration: Dict[str, Any],
) -> Tuple[float, str]:
    """
    Aplica o modelo temporal do pacote narrado:

      duração da cena = lead_in + timing.duration_ms + tail_hold

    - o vídeo importado dita a duração (validado contra o modelo com
      tolerância de um frame real do vídeo);
    - a narração entra em lead_in_ms — nunca em silence_before nem t=0;
    - loudnorm respeita settings.normalize_narration; remoção de
      silêncio final é desativada (timing é autoridade — trim poderia
      deslocar o domínio declarado);
    - nenhum áudio é esticado: measured vs timing.duration_ms dentro de
      AUDIO_DURATION_TOLERANCE_MS, como no import.

    Retorna (target_duration, final_audio_path).
    """
    timing = narration["timing"]
    timing_dur_sec = timing["duration_ms"] / 1000.0
    lead_sec = narration["lead_in_ms"] / 1000.0
    tail_sec = narration["tail_hold_ms"] / 1000.0
    expected = lead_sec + timing_dur_sec + tail_sec

    # Duração do vídeo importado é a autoridade visual.
    video_duration = probe.get("video_duration_sec") or probe["duration_sec"]
    fps = probe.get("fps") or settings.fps
    tolerance = (1.0 / fps) + _NARRATED_VIDEO_SLACK_SEC
    if abs(video_duration - expected) > tolerance:
        raise FFmpegError(
            f"Cena '{scene.id}': duração do vídeo ({video_duration:.3f}s) "
            f"incompatível com a narração (esperado ~{expected:.3f}s)."
        )
    target_duration = video_duration

    # Processamento: loudnorm preserva duração; o trim de silêncio final
    # é pulado de propósito — timing declarado permanece autoridade.
    if settings.normalize_narration:
        normalized = os.path.join(
            output_dir, f"audio_{scene.id}_narr_loudnorm.wav")
        result = _apply_loudnorm(scene.narration_audio_path, normalized)
        processed = result or scene.narration_audio_path
    else:
        processed = scene.narration_audio_path

    measured = get_audio_duration(processed)
    if measured <= 0:
        raise FFmpegError(
            f"Cena '{scene.id}': áudio de narração sem duração válida."
        )
    if abs(measured - timing_dur_sec) > _NARRATED_AUDIO_TOLERANCE_SEC:
        raise FFmpegError(
            f"Cena '{scene.id}': duração do áudio de narração "
            f"({measured:.3f}s) diverge do timing declarado "
            f"({timing_dur_sec:.3f}s)."
        )
    scene.narration_duration_sec = measured

    tail_room = target_duration - lead_sec - measured
    if tail_room < -_NARRATED_AUDIO_TOLERANCE_SEC:
        raise FFmpegError(
            f"Cena '{scene.id}': narração excede a janela da cena "
            "(lead + narração > duração do vídeo)."
        )

    final_audio_path = _build_final_audio(
        scene, settings, output_dir, target_duration, processed,
        before_sec=lead_sec, after_sec=max(0.0, tail_room),
    )
    return target_duration, final_audio_path


def _process_narration_audio(
    narration_audio_path: Optional[str],
    scene: VideoScene,
    settings: SlideVideoRenderSettings,
    output_dir: str,
) -> Optional[str]:
    """
    Processa o áudio da narração na ordem:
    1. normalização loudnorm (se ativada)
    2. remoção de silêncio final (se ativada)
    3. medição definitiva com FFprobe

    Retorna o caminho do áudio processado, ou o áudio original se não houver processamento.
    Nunca modifica o arquivo original.
    """
    if not narration_audio_path:
        return None

    current_path = narration_audio_path

    # Etapa 1: Normalização loudnorm
    if settings.normalize_narration:
        normalized_path = os.path.join(output_dir, f"audio_{scene.id}_loudnorm.wav")
        result = _apply_loudnorm(current_path, normalized_path)
        if result:
            current_path = result
        else:
            logger.warning(
                "Cena %s: loudnorm falhou, usando áudio não normalizado.", scene.id
            )

    # Etapa 2: Remoção de silêncio final
    if settings.trim_trailing_silence:
        trimmed_path = os.path.join(output_dir, f"audio_{scene.id}_trimmed.wav")
        result = _trim_trailing_silence(
            current_path,
            trimmed_path,
            keep_sec=settings.trailing_silence_keep_sec,
            threshold_db=settings.trailing_silence_threshold_db,
        )
        if result:
            current_path = result
        else:
            logger.warning(
                "Cena %s: remoção de silêncio falhou ou resultado suspeito, usando áudio anterior.",
                scene.id,
            )

    return current_path


def _apply_loudnorm(input_path: str, output_path: str) -> Optional[str]:
    """
    Aplica normalização loudnorm em duas passagens.
    Alvos: I=-16, TP=-1.5, LRA=11.

    Retorna o caminho do arquivo normalizado, ou None se falhar.
    Nunca modifica o arquivo original.
    """
    ffmpeg = get_ffmpeg_path()

    # Passada 1: medição
    measure_cmd = [
        ffmpeg, "-y",
        "-i", input_path,
        "-af", "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json",
        "-f", "null", "-",
    ]

    try:
        creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        proc = subprocess.run(
            measure_cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=120,
            creationflags=creation_flags,
        )
        # loudnorm print_format=json escreve no stderr
        stderr_output = proc.stderr or ""
    except Exception as exc:
        logger.warning("loudnorm passada 1 falhou: %s", exc)
        return None

    # Extrair bloco JSON do stderr
    measured = _parse_loudnorm_json(stderr_output)
    if not measured:
        logger.warning("loudnorm: não foi possível extrair medição do stderr.")
        return None

    # Validar campos esperados
    required_fields = ["input_i", "input_tp", "input_lra", "input_thresh", "target_offset"]
    for field in required_fields:
        if field not in measured:
            logger.warning("loudnorm: campo ausente na medição: %s", field)
            return None

    # Passada 2: aplicação
    loudnorm_filter = (
        f"loudnorm="
        f"I=-16:TP=-1.5:LRA=11:"
        f"measured_I={measured['input_i']}:"
        f"measured_TP={measured['input_tp']}:"
        f"measured_LRA={measured['input_lra']}:"
        f"measured_thresh={measured['input_thresh']}:"
        f"offset={measured['target_offset']}:"
        f"linear=true:print_format=summary"
    )

    cmd = [
        ffmpeg, "-y",
        "-i", input_path,
        "-af", loudnorm_filter,
        "-ar", "48000",
        "-ac", "2",
        output_path,
    ]

    try:
        run_ffmpeg(cmd, output_path)
    except Exception as exc:
        logger.warning("loudnorm passada 2 falhou: %s", exc)
        return None

    if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
        logger.warning("loudnorm: arquivo de saída vazio ou inexistente.")
        return None

    logger.info(
        "loudnorm aplicado: input_i=%s, input_tp=%s, input_lra=%s, offset=%s",
        measured.get("input_i"),
        measured.get("input_tp"),
        measured.get("input_lra"),
        measured.get("target_offset"),
    )

    return output_path


def _parse_loudnorm_json(stderr_output: str) -> Optional[Dict[str, Any]]:
    """
    Extrai o bloco JSON gerado pelo loudnorm print_format=json do stderr do FFmpeg.
    """
    # Procura pelo bloco JSON entre chaves
    match = re.search(r'\{[^{}]*\}', stderr_output, re.DOTALL)
    if not match:
        return None

    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None

    return data


def _trim_trailing_silence(
    input_path: str,
    output_path: str,
    keep_sec: float = 0.35,
    threshold_db: float = -45.0,
) -> Optional[str]:
    """
    Remove silêncio contínuo do final do áudio usando inversão + silenceremove.

    Técnica: areverse → silenceremove(start) → areverse
    Isso garante que apenas o silêncio final seja removido, sem afetar pausas internas.

    Preserva approximately keep_sec segundos de silêncio natural após a última fala.

    Retorna o caminho do arquivo tratado, ou None se o resultado for suspeito.
    """
    ffmpeg = get_ffmpeg_path()

    # Medir duração original
    try:
        original_probe = probe_media(input_path)
        original_duration = original_probe["duration_sec"]
    except Exception:
        original_duration = 0.0

    if original_duration <= 0:
        return None

    filter_complex = (
        f"areverse,"
        f"silenceremove="
        f"start_periods=1:"
        f"start_duration=0.05:"
        f"start_threshold={threshold_db}dB:"
        f"start_silence={keep_sec}:"
        f"start_mode=all:"
        f"detection=rms:"
        f"window=0.02,"
        f"areverse"
    )

    cmd = [
        ffmpeg, "-y",
        "-i", input_path,
        "-af", filter_complex,
        "-ar", "48000",
        "-ac", "2",
        output_path,
    ]

    try:
        run_ffmpeg(cmd, output_path)
    except Exception as exc:
        logger.warning("trim_trailing_silence falhou: %s", exc)
        return None

    if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
        logger.warning("trim_trailing_silence: arquivo de saída vazio.")
        return None

    # Verificar duração do resultado
    try:
        result_probe = probe_media(output_path)
        result_duration = result_probe["duration_sec"]
    except Exception:
        return None

    if result_duration <= 0:
        logger.warning("trim_trailing_silence: áudio resultante vazio.")
        return None

    # Proteção: se resultado < 30% da duração original, descartar
    # (limiar conservador: permite remoção de silêncio final longo sem
    #  descartar resultados legítimos; apenas captura casos onde o
    #  filtro removeu conteúdo real por erro)
    if result_duration < original_duration * 0.30:
        logger.warning(
            "trim_trailing_silence: resultado suspeito (%.2fs < 80%% de %.2fs), descartando.",
            result_duration, original_duration,
        )
        try:
            os.remove(output_path)
        except Exception:
            pass
        return None

    return output_path


def _build_final_audio(
    scene: VideoScene,
    settings: SlideVideoRenderSettings,
    output_dir: str,
    target_duration: float,
    narration_audio_path: Optional[str],
    before_sec: Optional[float] = None,
    after_sec: Optional[float] = None,
) -> str:
    """
    Gera arquivo de áudio final com silêncios iniciais e finais.
    Se não houver narração, gera silêncio AAC estéreo 48kHz da duração desejada.

    before_sec/after_sec: overrides explícitos (cena narrada — lead_in e
    tail derivados do pacote); None → settings.silence_before/after_sec.
    """
    output_path = os.path.join(output_dir, f"audio_{scene.id}_final.mp3")
    silence_before = max(
        0.0, settings.silence_before_sec if before_sec is None else before_sec)
    silence_after = max(
        0.0, settings.silence_after_sec if after_sec is None else after_sec)

    if narration_audio_path:
        # Três inputs: silêncio inicial, narração, silêncio final
        filter_complex = (
            f"[0:a]atrim=0:{silence_before}[s0]; "
            f"[1:a]atrim=0:{target_duration - silence_before - silence_after}[voice]; "
            f"[2:a]atrim=0:{silence_after}[s1]; "
            f"[s0][voice][s1]concat=n=3:v=0:a=1[aout]"
        )

        cmd = [
            "ffmpeg",
            "-y",
            "-f", "lavfi", "-i", f"anullsrc=r={settings.audio_sample_rate}:cl=stereo",
            "-i", narration_audio_path,
            "-f", "lavfi", "-i", f"anullsrc=r={settings.audio_sample_rate}:cl=stereo",
            "-filter_complex", filter_complex,
            "-map", "[aout]",
            "-ar", str(settings.audio_sample_rate),
            "-ac", str(settings.audio_channels),
            "-t", f"{target_duration:.6f}",
            "-c:a", "libmp3lame",
            "-q:a", "2",
            output_path,
        ]
    else:
        # Silêncio da duração total, codificado como MP3 (normalizado depois como AAC na cena)
        cmd = [
            "ffmpeg",
            "-y",
            "-f", "lavfi",
            "-i", f"anullsrc=r={settings.audio_sample_rate}:cl=stereo",
            "-ar", str(settings.audio_sample_rate),
            "-ac", str(settings.audio_channels),
            "-t", f"{target_duration:.6f}",
            "-c:a", "libmp3lame",
            "-q:a", "2",
            output_path,
        ]

    run_ffmpeg(cmd, output_path)
    return output_path


def _prepare_subtitles(
    scene: VideoScene,
    settings: SlideVideoRenderSettings,
    output_dir: str,
    target_duration: float,
) -> Optional[str]:
    """
    Resolve o modo efetivo de legenda da cena, gera os cues na janela de
    narração medida e grava o .ass temporário.

    Regras:
    - scene 'none' ou global desativado + 'inherit' → sem legenda;
    - 'auto' usa narration_text; sem texto → zero cues;
    - 'custom' usa subtitle_text;
    - com áudio de narração medido → janela
      [silence_before, silence_before + narration_duration];
    - sem narração (custom) → janela [0, target_duration].

    Retorna o path do .ass ou None quando não há legenda.
    """
    mode = scene.subtitle_mode or "inherit"
    if mode == "inherit":
        mode = "auto" if settings.subtitles_enabled else "none"
    if mode == "none":
        return None

    if scene.narration is not None:
        # Cena narrada (Fase 9B2): NarrationTiming é a fonte da legenda.
        # 'auto' → cues reais do timing (words agrupadas ou segmentos),
        # deslocados pelo lead_in; 'custom' → texto do usuário na janela
        # da narração medida. Sem timing nem texto → sem legenda.
        lead_sec = scene.narration.get("lead_in_ms", 0) / 1000.0
        if mode == "auto":
            cues = build_timed_cues(
                scene.narration.get("timing") or {}, lead_sec)
            if not cues:
                text = (scene.narration_text or "").strip()
                if text and scene.narration_duration_sec:
                    cues = build_cues(
                        text, lead_sec,
                        min(lead_sec + scene.narration_duration_sec,
                            target_duration))
        else:
            text = (scene.subtitle_text or "").strip()
            if not text:
                return None
            if scene.narration_duration_sec:
                cues = build_cues(
                    text, lead_sec,
                    min(lead_sec + scene.narration_duration_sec,
                        target_duration))
            else:
                cues = build_cues(text, 0.0, target_duration)
        if not cues:
            return None
    else:
        if mode == "custom":
            text = (scene.subtitle_text or "").strip()
        else:
            text = (scene.narration_text or "").strip()
        if not text:
            return None

        if scene.narration_duration_sec:
            window_start = max(0.0, settings.silence_before_sec)
            window_end = min(
                window_start + scene.narration_duration_sec, target_duration
            )
        else:
            window_start, window_end = 0.0, target_duration

        cues = build_cues(text, window_start, window_end)
        if not cues:
            return None

    ass_path = choose_ass_path(output_dir, f"scene_{scene.id}.ass")
    try:
        write_ass(
            cues,
            ass_path,
            width=settings.width,
            height=settings.height,
            position=settings.subtitle_position,
            size=settings.subtitle_size,
            background=settings.subtitle_background,
        )
    except Exception:
        # Se a geração do ASS falhar, o diretório staged criado por
        # choose_ass_path (fora do job dir) não pode vazar.
        cleanup_ass_path(ass_path, output_dir)
        raise
    return ass_path


def _build_scene_video(
    scene: VideoScene,
    settings: SlideVideoRenderSettings,
    output_dir: str,
    target_duration: float,
    final_audio_path: Optional[str],
    progress_callback: Optional[Callable[[int], None]] = None,
    subtitles_path: Optional[str] = None,
    job_id: Optional[str] = None,
    cancelled_check: Optional[Callable[[], bool]] = None,
    force_mode: Optional[str] = None,
) -> str:
    """Gera o vídeo da cena ajustando duração conforme playback_mode e aplicando áudio."""
    source_path = scene.source_video_path
    output_path = os.path.join(output_dir, f"scene_{scene.id}.mp4")
    temp_normalized = os.path.join(output_dir, f"scene_{scene.id}_normalized.mp4")

    # Normaliza o vídeo primeiro para garantir compatibilidade
    normalize_video(
        source_path,
        temp_normalized,
        settings,
        job_id=job_id,
        cancelled_check=cancelled_check,
    )
    if progress_callback:
        progress_callback(55)

    if cancelled_check and cancelled_check():
        raise FFmpegCancelledError("Cancelado pelo usuário.")

    probe = probe_media(temp_normalized)
    # Duração VISUAL do stream de vídeo — duration_sec é a duração do
    # container e pode ser dominada por uma faixa de áudio mais longa.
    source_duration = probe.get("video_duration_sec") or probe["duration_sec"] or 0.0

    if source_duration <= 0:
        raise FFmpegError(f"Não foi possível determinar duração do vídeo normalizado: {temp_normalized}")

    mode = force_mode or scene.playback_mode

    # trim com vídeo curto → fallback para freeze_last
    if mode == "trim" and source_duration < target_duration:
        logger.warning(
            "Cena %s: modo trim com vídeo curto (%.2fs < %.2fs), usando fallback freeze_last.",
            scene.id, source_duration, target_duration,
        )
        mode = "freeze_last"

    # Áudio original: a faixa do MP4 normalizado é a segunda entrada NÃO
    # loopada — o stream_loop do input 0 só afeta a timeline visual.
    original_audio = scene.keep_original_audio
    if original_audio and not probe.get("has_audio"):
        raise FFmpegError(
            f"Cena '{scene.id}': áudio original solicitado, "
            "mas o vídeo não contém faixa de áudio."
        )

    if mode == "loop":
        cmd = _build_loop_cmd(
            temp_normalized, final_audio_path, output_path,
            settings, target_duration, source_duration, probe,
            original_audio=original_audio,
        )
    elif mode == "freeze_last":
        cmd = _build_freeze_last_cmd(
            temp_normalized, final_audio_path, output_path,
            settings, target_duration, source_duration, probe,
            original_audio=original_audio,
        )
    elif mode == "trim":
        cmd = _build_trim_cmd(
            temp_normalized, final_audio_path, output_path,
            settings, target_duration, source_duration, probe,
            original_audio=original_audio,
        )
    else:
        raise FFmpegError(f"playback_mode não implementado: {mode}")

    # Efeitos visuais (Fase 8): motion/color são inseridos DEPOIS de
    # fit/playback/setpts — veem a timeline final da cena (loop não reinicia,
    # freeze continua movendo a câmera, trim termina junto) — e ANTES das
    # legendas, que permanecem intactas (sem zoom/pan/cor).
    effects_vf = build_scene_effect_filters(
        scene.motion_effect,
        scene.color_effect,
        settings.width,
        settings.height,
        settings.fps,
        target_duration,
    )
    if effects_vf:
        i = cmd.index("-vf")
        cmd[i + 1] = f"{cmd[i + 1]},{effects_vf}"

    # Legendas: filtro subtitles= no FIM da cadeia -vf (após fit/trim/setpts
    # e efeitos), para que o .ass opere sobre a timeline e resolução finais.
    if subtitles_path:
        i = cmd.index("-vf")
        cmd[i + 1] = (
            f"{cmd[i + 1]},subtitles={escape_ffmpeg_filter_path(subtitles_path)}"
        )

    run_ffmpeg(cmd, output_path, job_id=job_id, cancelled_check=cancelled_check)
    if progress_callback:
        progress_callback(90)

    return output_path


def _build_loop_cmd(
    video_path: str,
    audio_path: Optional[str],
    output_path: str,
    settings: SlideVideoRenderSettings,
    target_duration: float,
    source_duration: float,
    probe: dict,
    original_audio: bool = False,
) -> list:
    """Constrói comando FFmpeg para modo LOOP: repete vídeo até duração do áudio."""
    fit_filter = _build_fit_filter(settings)
    vf = f"{fit_filter},trim=0:{target_duration:.6f},setpts=PTS-STARTPTS"
    loop_count = max(0, int(target_duration / source_duration) + 1)

    # original_audio: a segunda entrada é o próprio MP4 normalizado, SEM
    # stream_loop — o loop repete apenas a timeline visual. apad+atrim
    # toca a faixa uma vez: silêncio se menor que o alvo, corte se maior.
    audio_input = video_path if original_audio else audio_path
    af = (
        ["-af", f"asetpts=PTS-STARTPTS,apad,atrim=0:{target_duration:.6f},asetpts=PTS-STARTPTS"]
        if original_audio else []
    )

    cmd = [
        "ffmpeg", "-y",
        "-stream_loop", str(loop_count),
        "-i", video_path,
        "-i", audio_input,
        "-map", "0:v", "-map", "1:a",
        "-vf", vf,
        *af,
        "-c:v", settings.video_codec,
        "-pix_fmt", settings.pixel_format,
        "-color_range", "tv",
        "-colorspace", "bt709",
        "-color_primaries", "bt709",
        "-color_trc", "bt709",
        "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
        "-r", str(settings.fps),
        "-vsync", "cfr",
        "-c:a", settings.audio_codec,
        "-ar", str(settings.audio_sample_rate),
        "-ac", str(settings.audio_channels),
        "-movflags", settings.movflags,
        "-t", f"{target_duration:.6f}",
        output_path,
    ]

    return cmd


def _build_freeze_last_cmd(
    video_path: str,
    audio_path: Optional[str],
    output_path: str,
    settings: SlideVideoRenderSettings,
    target_duration: float,
    source_duration: float,
    probe: dict,
    original_audio: bool = False,
) -> list:
    """
    Constrói comando FFmpeg para modo FREEZE_LAST:
    reproduz vídeo uma vez e congela o último frame se áudio for maior.
    Se vídeo for maior que áudio, corta na duração do áudio.
    """
    fit_filter = _build_fit_filter(settings)

    if source_duration >= target_duration:
        # Vídeo maior ou igual: cortar na duração do áudio
        vf = f"{fit_filter},trim=0:{target_duration:.6f},setpts=PTS-STARTPTS"
    else:
        # Vídeo menor: reproduz + congela último frame
        # .6f evita notação científica (2.1e-05) que o parser do ffmpeg rejeita
        freeze_duration = target_duration - source_duration
        vf = (
            f"{fit_filter},"
            f"tpad=stop_mode=clone:stop_duration={freeze_duration:.6f},"
            f"trim=0:{target_duration:.6f},setpts=PTS-STARTPTS"
        )

    audio_input = video_path if original_audio else audio_path
    af = (
        ["-af", f"asetpts=PTS-STARTPTS,apad,atrim=0:{target_duration:.6f},asetpts=PTS-STARTPTS"]
        if original_audio else []
    )

    cmd = [
        "ffmpeg", "-y",
        "-i", video_path,
        "-i", audio_input,
        "-map", "0:v", "-map", "1:a",
        "-vf", vf,
        *af,
        "-c:v", settings.video_codec,
        "-pix_fmt", settings.pixel_format,
        "-color_range", "tv",
        "-colorspace", "bt709",
        "-color_primaries", "bt709",
        "-color_trc", "bt709",
        "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
        "-r", str(settings.fps),
        "-vsync", "cfr",
        "-c:a", settings.audio_codec,
        "-ar", str(settings.audio_sample_rate),
        "-ac", str(settings.audio_channels),
        "-movflags", settings.movflags,
        "-t", f"{target_duration:.6f}",
        output_path,
    ]

    return cmd


def _build_trim_cmd(
    video_path: str,
    audio_path: Optional[str],
    output_path: str,
    settings: SlideVideoRenderSettings,
    target_duration: float,
    source_duration: float,
    probe: dict,
    original_audio: bool = False,
) -> list:
    """
    Constrói comando FFmpeg para modo TRIM:
    corta vídeo na duração do áudio.
    Se vídeo for menor (fallback já tratado), usa freeze_last.
    """
    fit_filter = _build_fit_filter(settings)
    vf = f"{fit_filter},trim=0:{target_duration:.6f},setpts=PTS-STARTPTS"

    audio_input = video_path if original_audio else audio_path
    af = (
        ["-af", f"asetpts=PTS-STARTPTS,apad,atrim=0:{target_duration:.6f},asetpts=PTS-STARTPTS"]
        if original_audio else []
    )

    cmd = [
        "ffmpeg", "-y",
        "-i", video_path,
        "-i", audio_input,
        "-map", "0:v", "-map", "1:a",
        "-vf", vf,
        *af,
        "-c:v", settings.video_codec,
        "-pix_fmt", settings.pixel_format,
        "-color_range", "tv",
        "-colorspace", "bt709",
        "-color_primaries", "bt709",
        "-color_trc", "bt709",
        "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
        "-r", str(settings.fps),
        "-vsync", "cfr",
        "-c:a", settings.audio_codec,
        "-ar", str(settings.audio_sample_rate),
        "-ac", str(settings.audio_channels),
        "-movflags", settings.movflags,
        "-t", f"{target_duration:.6f}",
        output_path,
    ]

    return cmd


def _build_fit_filter(settings: SlideVideoRenderSettings) -> str:
    """Constrói filtro para ajustar vídeo ao frame sem distorcer, com conversão de faixa de cor."""
    width = settings.width
    height = settings.height
    bg = settings.bg_color or "black"
    if settings.video_fit_mode == "contain":
        return (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease:in_range=auto:out_range=tv,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:{bg},"
            f"format=yuv420p"
        )
    if settings.video_fit_mode == "cover":
        return (
            f"scale={width}:{height}:force_original_aspect_ratio=increase:in_range=auto:out_range=tv,"
            f"crop={width}:{height}:(in_w-{width})/2:(in_h-{height})/2,"
            f"format=yuv420p"
        )
    # stretch
    return f"scale={width}:{height}:in_range=auto:out_range=tv,format=yuv420p"


def _run_ffmpeg(cmd: list, output_path: str) -> None:
    """Executa FFmpeg via runner central."""
    from slide_render.ffmpeg_runner import run_ffmpeg as runner_run
    runner_run(cmd, output_path)
