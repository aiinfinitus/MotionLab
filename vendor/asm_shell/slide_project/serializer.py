"""
serializer — Conversão entre SlideProject e o manifesto JSON .asmproj.

serialize_project():   model → dict (formato de arquivo, versão corrente)
project_to_json():     model → string JSON UTF-8
deserialize_project(): dict parseado → model (valida + migra)
project_from_client(): payload JSON do frontend → model
project_to_client():   model → payload JSON para o frontend (com estado
                       derivado de assets resolvidos)
"""

import json
from typing import Any, Dict, Optional

from slide_project.exceptions import ProjectValidationError
from slide_project.migrations import CURRENT_PROJECT_VERSION, migrate_project
from slide_project.models import (
    ASSET_PATH_TYPES,
    AUDIO_SOURCES,
    MUSIC_SOURCES,
    PLAYBACK_MODES,
    SUBTITLE_MODES,
    AssetRef,
    ProjectMusic,
    ProjectScene,
    SlideProject,
)
from slide_project.paths import make_asset_ref, resolve_asset_ref
from slide_project.validator import PROJECT_FORMAT, validate_project


def serialize_project(project: SlideProject) -> Dict[str, Any]:
    """Converte SlideProject para o dict do manifesto (formato arquivo)."""
    return {
        "format": PROJECT_FORMAT,
        "version": CURRENT_PROJECT_VERSION,
        "project": {
            "id": project.id,
            "name": project.name,
            "created_at": project.created_at,
            "updated_at": project.updated_at,
        },
        "settings": dict(project.settings or {}),
        "scenes": [s.to_dict() for s in project.scenes],
        "music": project.music.to_dict() if project.music else ProjectMusic().to_dict(),
        # Blocos reservados para fases futuras — placeholders apenas
        "source_document": None,
        "ai": None,
        "storyboard": None,
        "generated_assets": [],
        "mira": None,
    }


def project_to_json(project: SlideProject) -> str:
    """Serializa para JSON UTF-8 legível (acentos preservados)."""
    return json.dumps(
        serialize_project(project),
        ensure_ascii=False,
        indent=2,
    )


def deserialize_project(data: Dict[str, Any]) -> SlideProject:
    """Valida + migra um dict parseado e constrói o modelo."""
    normalized = validate_project(data)
    migrated = migrate_project(normalized)
    # migrate retorna a mesma estrutura nesta versão; revalida por segurança
    normalized = validate_project(migrated)

    block = normalized["project"]
    scenes = [ProjectScene.from_dict(s) for s in normalized["scenes"]]
    scenes.sort(key=lambda s: s.order)
    return SlideProject(
        id=block["id"],
        name=block["name"],
        created_at=block.get("created_at") or "",
        updated_at=block.get("updated_at") or "",
        settings=normalized["settings"],
        scenes=scenes,
        music=ProjectMusic.from_dict(normalized.get("music") or {}),
    )


def project_from_json(text: str) -> SlideProject:
    """Parse + deserialize de uma string JSON."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProjectValidationError(f"JSON inválido: {exc}") from exc
    return deserialize_project(data)


# ─────────────────────────────────────────────
# Conversão frontend ↔ modelo
# ─────────────────────────────────────────────

def project_from_client(payload: Dict[str, Any]) -> SlideProject:
    """
    Constrói SlideProject a partir do payload JSON do frontend.

    Formato esperado (flat, com caminhos absolutos resolvidos):
      {"id","name","created_at","settings":{...},
       "scenes":[{"id","order","video_path","playback_mode","audio_source",
                  "narration_text","narration_voice","audio_path"}]}
    """
    if not isinstance(payload, dict):
        raise ProjectValidationError("Payload de projeto inválido.")

    pid = payload.get("id")
    name = payload.get("name")
    from slide_project.validator import PROJECT_ID_RE, MAX_NAME_LEN, MAX_SCENES
    if not isinstance(pid, str) or not PROJECT_ID_RE.match(pid):
        raise ProjectValidationError("project.id ausente ou inválido.")
    if not isinstance(name, str) or not name.strip() or len(name) > MAX_NAME_LEN:
        raise ProjectValidationError("project.name ausente ou inválido.")

    settings = payload.get("settings", {})
    if not isinstance(settings, dict):
        raise ProjectValidationError("settings deve ser um objeto.")

    scenes_data = payload.get("scenes", [])
    if not isinstance(scenes_data, list) or len(scenes_data) > MAX_SCENES:
        raise ProjectValidationError(f"scenes inválido (máx {MAX_SCENES}).")

    scenes = []
    for i, s in enumerate(scenes_data):
        if not isinstance(s, dict):
            raise ProjectValidationError(f"Cena {i + 1}: deve ser objeto.")
        sid = s.get("id")
        video_path = s.get("video_path")
        playback_mode = s.get("playback_mode", "loop")
        audio_source = s.get("audio_source", "tts")
        audio_path = s.get("audio_path")
        narration_text = s.get("narration_text")
        narration_voice = s.get("narration_voice") or "pt-BR-FranciscaNeural"
        subtitle_mode = s.get("subtitle_mode", "inherit")
        subtitle_text = s.get("subtitle_text")

        # Campos visuais v4 — enums/duração estritos (payload do cliente
        # também é entrada não confiável; mesma regra do manifesto).
        from slide_project.validator import validate_scene_visual_fields
        visual = validate_scene_visual_fields(s, f"Cena {i + 1}")

        if not isinstance(sid, str) or not sid or len(sid) > 64:
            raise ProjectValidationError(f"Cena {i + 1}: id inválido.")
        if playback_mode not in PLAYBACK_MODES:
            raise ProjectValidationError(f"Cena {i + 1}: playback_mode inválido.")
        if audio_source not in AUDIO_SOURCES:
            raise ProjectValidationError(f"Cena {i + 1}: audio_source inválido.")
        if subtitle_mode not in SUBTITLE_MODES:
            raise ProjectValidationError(f"Cena {i + 1}: subtitle_mode inválido.")
        if subtitle_text is not None and not isinstance(subtitle_text, str):
            raise ProjectValidationError(f"Cena {i + 1}: subtitle_text inválido.")

        # video_path ausente: preserva a ref original do manifesto
        # (asset ausente não impede salvar — ver resolve_project_assets)
        video_ref = s.get("video_ref")
        if not video_path and isinstance(video_ref, dict):
            from slide_project.validator import _validate_ref
            video_asset = AssetRef.from_dict(
                _validate_ref(video_ref, f"cena {i + 1}.video_ref"))
        elif isinstance(video_path, str) and video_path:
            video_asset = AssetRef(path=video_path, path_type="absolute",
                                   filename=s.get("video_filename") or "")
        else:
            raise ProjectValidationError(f"Cena {i + 1}: video_path ausente.")

        audio_ref = s.get("audio_ref")
        if not audio_path and isinstance(audio_ref, dict):
            from slide_project.validator import _validate_ref
            audio_asset = AssetRef.from_dict(
                _validate_ref(audio_ref, f"cena {i + 1}.audio_ref"))
        elif isinstance(audio_path, str) and audio_path:
            audio_asset = AssetRef(path=audio_path, path_type="absolute",
                                   filename=s.get("audio_filename") or "")
        else:
            audio_asset = None

        if audio_source == "imported" and audio_asset is None:
            raise ProjectValidationError(f"Cena {i + 1}: audio_path ausente.")

        # Fase 9B1 (v5): metadados de narração de pacote importado.
        # Formas aceitas: embedded (round-trip), descritor do import ou
        # sidecars por convenção de stem. Vinculada somente a
        # audio_source 'imported' — eco obsoleto de outra fonte é
        # descartado (o bloco descreve o áudio importado específico).
        narr_block = None
        if audio_source == "imported":
            audio_abs = audio_path if isinstance(audio_path, str) and audio_path else None
            from slide_project.narration import bind_client_narration
            narr_block = bind_client_narration(s, audio_abs, i)

        scenes.append(ProjectScene(
            id=sid,
            order=int(s.get("order", i + 1)),
            video=video_asset,
            playback_mode=playback_mode,
            audio_source=audio_source,
            narration_text=narration_text if isinstance(narration_text, str) else None,
            narration_voice=narration_voice,
            audio=audio_asset,
            subtitle_mode=subtitle_mode,
            subtitle_text=subtitle_text,
            transition_type=visual["transition_type"],
            transition_duration_sec=visual["transition_duration_sec"],
            motion_effect=visual["motion_effect"],
            color_effect=visual["color_effect"],
            narration=narr_block,
        ))

    # A última cena não tem sucessora: canonicaliza cut/0 no modelo —
    # o validator do manifesto permanece estrito (rejeita não-cut).
    if scenes:
        last = scenes[-1]
        last.transition_type = "cut"
        last.transition_duration_sec = 0.0

    _validate_client_audio_safety(payload.get("settings") or {}, scenes)

    music = _music_from_client(payload.get("music"))

    return SlideProject(
        id=pid,
        name=name.strip(),
        created_at=payload.get("created_at") or "",
        updated_at=payload.get("updated_at") or "",
        settings=settings,
        scenes=scenes,
        music=music,
    )


def _validate_client_audio_safety(settings: dict, scenes: list) -> None:
    """
    Cross-field v4 para payload do cliente: transição não-cut não pode
    exceder o silêncio de fronteira disponível. Usa os defaults runtime
    quando as settings omitem os campos.
    """
    from slide_project.models import (
        DEFAULT_SILENCE_AFTER_SEC,
        DEFAULT_SILENCE_BEFORE_SEC,
    )
    sil_b = settings.get("silence_before_sec", DEFAULT_SILENCE_BEFORE_SEC)
    sil_a = settings.get("silence_after_sec", DEFAULT_SILENCE_AFTER_SEC)
    if (isinstance(sil_b, bool) or isinstance(sil_a, bool)
            or not isinstance(sil_b, (int, float))
            or not isinstance(sil_a, (int, float))):
        raise ProjectValidationError("settings de silêncio inválidas.")
    sil_b, sil_a = float(sil_b), float(sil_a)
    for prev in scenes[:-1]:
        if prev.transition_type == "cut":
            continue
        if prev.transition_duration_sec > sil_a + sil_b + 1e-9:
            raise ProjectValidationError(
                f"Cena '{prev.id}': duração da transição "
                f"({prev.transition_duration_sec}s) excede o silêncio "
                f"disponível entre as cenas ({sil_a:.3f}+{sil_b:.3f}s)."
            )


def _client_number(value: Any, field: str, lo: float, hi: float, default: float) -> float:
    """Número finito do cliente dentro de limites; ausente → default."""
    import math
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ProjectValidationError(f"music.{field} inválido.")
    if not (lo <= value <= hi):
        raise ProjectValidationError(f"music.{field} fora do limite [{lo}, {hi}].")
    return float(value)


def _music_from_client(data: Any) -> "ProjectMusic":
    """
    Constrói ProjectMusic do payload do frontend.

    asset_path (resolvido) constrói AssetRef absoluta; na ausência dele,
    asset_ref preserva a referência original (asset ausente não impede
    salvar — mesmo contrato das cenas).
    """
    from slide_project.validator import _validate_ref

    if data is None:
        return ProjectMusic()
    if not isinstance(data, dict):
        raise ProjectValidationError("music deve ser um objeto.")

    source = data.get("source", "none")
    if source not in MUSIC_SOURCES:
        raise ProjectValidationError(f"music.source inválido: {source!r}.")

    library_id = None
    asset = None
    if source == "library":
        library_id = data.get("library_id")
        if not isinstance(library_id, str) or not library_id or len(library_id) > 64:
            raise ProjectValidationError("music.library_id obrigatório para 'library'.")
    elif source == "imported":
        asset_path = data.get("asset_path")
        asset_ref = data.get("asset_ref")
        if isinstance(asset_path, str) and asset_path:
            asset = AssetRef(path=asset_path, path_type="absolute",
                             filename=data.get("asset_filename") or "")
        elif isinstance(asset_ref, dict):
            asset = AssetRef.from_dict(_validate_ref(asset_ref, "music.asset_ref"))
        if asset is None:
            raise ProjectValidationError("music.asset obrigatório para 'imported'.")

    volume = _client_number(data.get("volume"), "volume", 0.0, 1.0, 0.50)

    ducking = data.get("ducking_enabled", True)
    if not isinstance(ducking, bool):
        raise ProjectValidationError("music.ducking_enabled deve ser booleano.")

    fade_in = _client_number(data.get("fade_in_sec"), "fade_in_sec", 0.0, 10.0, 1.0)
    fade_out = _client_number(data.get("fade_out_sec"), "fade_out_sec", 0.0, 10.0, 2.0)

    return ProjectMusic(
        source=source,
        library_id=library_id,
        asset=asset,
        volume=volume,
        ducking_enabled=ducking,
        fade_in_sec=fade_in,
        fade_out_sec=fade_out,
    )


def project_to_client(project: SlideProject) -> Dict[str, Any]:
    """
    Converte o modelo para o payload do frontend, incluindo caminhos
    absolutos resolvidos e flags de arquivo ausente (estado derivado).
    """
    scenes = []
    for s in project.scenes:
        scenes.append({
            "id": s.id,
            "order": s.order,
            "video_path": s.resolved_video_path,
            "video_filename": s.video.filename if s.video else "",
            "video_ref": s.video.to_dict() if s.video else None,
            "playback_mode": s.playback_mode,
            "audio_source": s.audio_source,
            "narration_text": s.narration_text,
            "narration_voice": s.narration_voice,
            "audio_path": s.resolved_audio_path,
            "audio_filename": s.audio.filename if s.audio else "",
            "audio_ref": s.audio.to_dict() if s.audio else None,
            "subtitle_mode": s.subtitle_mode,
            "subtitle_text": s.subtitle_text,
            "transition_type": s.transition_type,
            "transition_duration_sec": s.transition_duration_sec,
            "motion_effect": s.motion_effect,
            "color_effect": s.color_effect,
            "video_missing": s.video_missing,
            "audio_missing": s.audio_missing,
            "expected_video_path": s.expected_video_path,
            "expected_audio_path": s.expected_audio_path,
            "narration": s.narration,
        })
    music = project.music or ProjectMusic()
    return {
        "id": project.id,
        "name": project.name,
        "created_at": project.created_at,
        "updated_at": project.updated_at,
        "settings": dict(project.settings or {}),
        "scenes": scenes,
        "music": {
            "source": music.source,
            "library_id": music.library_id,
            "asset_ref": music.asset.to_dict() if music.asset else None,
            "asset_path": music.resolved_music_path,
            "asset_filename": music.asset.filename if music.asset else "",
            "volume": music.volume,
            "ducking_enabled": music.ducking_enabled,
            "fade_in_sec": music.fade_in_sec,
            "fade_out_sec": music.fade_out_sec,
            "music_missing": music.music_missing,
            "expected_music_path": music.expected_music_path,
        },
    }


def resolve_project_assets(project: SlideProject) -> SlideProject:
    """
    Resolve todas as referências de asset do projeto contra project_dir,
    preenchendo resolved_*_path e flags *_missing. Nunca lança por arquivo
    ausente — ausência é estado, não erro.
    """
    from config.settings import ALLOWED_AUDIO_EXTENSIONS
    from slide_project.paths import ALLOWED_VIDEO_EXTENSIONS
    for scene in project.scenes:
        if scene.video:
            r = resolve_asset_ref(
                scene.video.to_dict(), project.project_dir, ALLOWED_VIDEO_EXTENSIONS
            )
            scene.resolved_video_path = r.path
            scene.video_missing = r.missing
            scene.expected_video_path = r.expected_path
        if scene.audio:
            r = resolve_asset_ref(
                scene.audio.to_dict(), project.project_dir, ALLOWED_AUDIO_EXTENSIONS
            )
            scene.resolved_audio_path = r.path
            scene.audio_missing = r.missing
            scene.expected_audio_path = r.expected_path

    music = project.music
    if music and music.source == "imported" and music.asset:
        r = resolve_asset_ref(
            music.asset.to_dict(), project.project_dir, ALLOWED_AUDIO_EXTENSIONS
        )
        music.resolved_music_path = r.path
        music.music_missing = r.missing
        music.expected_music_path = r.expected_path
    elif music and music.source == "library" and music.library_id:
        # Faixa de biblioteca indisponível (manifest vazio ou id removido):
        # estado, não erro — o projeto abre e a UI sinaliza indisponibilidade.
        from slide_render.background_music import (
            MusicError,
            resolve_library_track,
        )
        try:
            music.resolved_music_path = resolve_library_track(music.library_id)
        except MusicError:
            music.music_missing = True
            music.expected_music_path = music.library_id
    return project
