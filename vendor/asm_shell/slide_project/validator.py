"""
validator — Validação estrutural e de tipos do manifesto .asmproj.

O arquivo .asmproj é tratado como entrada não confiável: toda validação
acontece antes de qualquer uso dos dados. Campos desconhecidos de primeiro
nível são tolerados (forward compatibility); campos reservados a fases
futuras só são aceitos com seus valores placeholder.
"""

import math
import re
from typing import Any, Dict

from slide_project.exceptions import ProjectValidationError
from slide_project.migrations import CURRENT_PROJECT_VERSION
from slide_project.models import (
    ASSET_PATH_TYPES,
    AUDIO_SOURCES,
    COLOR_EFFECTS,
    DEFAULT_SILENCE_AFTER_SEC,
    DEFAULT_SILENCE_BEFORE_SEC,
    MAX_TRANSITION_DURATION_SEC,
    MOTION_EFFECTS,
    MUSIC_SOURCES,
    PLAYBACK_MODES,
    SUBTITLE_MODES,
    TRANSITION_TYPES,
)

PROJECT_FORMAT = "AnimatedSlidesMakerProject"

MAX_PROJECT_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_SCENES = 50
MAX_NAME_LEN = 120
MAX_PATH_LEN = 1024
MAX_NARRATION_LEN = 50_000
MAX_SUBTITLE_LEN = 10_000
MAX_VOICE_LEN = 100
MAX_FILENAME_LEN = 255
MAX_TIMESTAMP_LEN = 40

# project_id alimenta nomes de diretório — padrão estrito bloqueia traversal
PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
SCENE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

# Settings reconhecidas nesta versão (chaves desconhecidas são ignoradas)
_SETTINGS_SPEC = {
    "width": ("int", 1, 3840),
    "height": ("int", 1, 2160),
    "fps": ("int", 1, 120),
    "silence_before_sec": ("float", 0.0, 5.0),
    "silence_after_sec": ("float", 0.0, 5.0),
    "trailing_silence_keep_sec": ("float", 0.0, 5.0),
    "trailing_silence_threshold_db": ("float", -90.0, 0.0),
    "bg_music_volume": ("float", 0.0, 1.0),
    "min_scene_duration_sec": ("float", 0.1, 60.0),
    "video_fit_mode": ("enum", {"contain", "cover", "stretch"}),
    "bg_color": ("str", 30),
    "bg_music": ("str", 120),
    "output_format": ("enum", {"mp4"}),
    "video_codec": ("str", 30),
    "audio_codec": ("str", 30),
    "normalize_narration": ("bool", None),
    "trim_trailing_silence": ("bool", None),
    "short_video_mode": ("enum", {"loop", "freeze"}),
    "long_video_mode": ("enum", {"cut", "speed"}),
    "music_enabled": ("bool", None),
    "transition_enabled": ("bool", None),
    "subtitles_enabled": ("bool", None),
    "subtitle_position": ("enum", {"bottom"}),
    "subtitle_size": ("enum", {"small", "medium", "large"}),
    "subtitle_background": ("bool", None),
}

# Chaves de settings introduzidas pelo schema v2 (legendas). Num manifesto
# que declara version<2 elas são campos de versão futura: não validadas
# aqui — a migração v1→v2 injeta os defaults, sobrescrevendo qualquer
# valor embutido (anti-smuggling).
_V2_SETTINGS_KEYS = frozenset({
    "subtitles_enabled",
    "subtitle_position",
    "subtitle_size",
    "subtitle_background",
})

# Campos visuais de cena introduzidos pelo schema v4 (Fase 8). Num manifesto
# que declara version<4 são campos de versão futura: não validados aqui — a
# migração v3→v4 injeta os defaults, sobrescrevendo qualquer valor embutido
# (anti-smuggling).
_V4_SCENE_KEYS = frozenset({
    "transition_type",
    "transition_duration_sec",
    "motion_effect",
    "color_effect",
})

# Blocos reservados para fases futuras: só aceitos com valor placeholder
_RESERVED_PLACEHOLDERS = {
    "source_document": None,
    "ai": None,
    "storyboard": None,
    "generated_assets": [],
    "mira": None,
}


def validate_project(data: Any) -> Dict[str, Any]:
    """
    Valida um manifesto .asmproj já parseado (dict) e retorna uma cópia
    normalizada. Levanta ProjectValidationError com mensagem clara.
    """
    if not isinstance(data, dict):
        raise ProjectValidationError("Projeto inválido: raiz deve ser um objeto JSON.")

    fmt = data.get("format")
    if fmt != PROJECT_FORMAT:
        raise ProjectValidationError(
            f"Formato desconhecido: {fmt!r}. Esperado '{PROJECT_FORMAT}'."
        )

    version = data.get("version")
    if not isinstance(version, int) or isinstance(version, bool):
        raise ProjectValidationError("Campo 'version' ausente ou inválido.")

    # Campos versionados só são validados quando pertencem ao schema
    # declarado: um manifesto v1/v2 é interpretado pelo seu schema e a
    # migração reconstrói os campos novos. Para versão futura
    # (> CURRENT), nenhum campo versionado é validado — migrate_project
    # rejeita com ProjectVersionError clara.
    schema_version = version if 1 <= version <= CURRENT_PROJECT_VERSION else 0

    for key, placeholder in _RESERVED_PLACEHOLDERS.items():
        if key in data and data[key] != placeholder:
            raise ProjectValidationError(
                f"Bloco reservado '{key}' contém conteúdo não suportado nesta versão."
            )

    project_block = data.get("project")
    if not isinstance(project_block, dict):
        raise ProjectValidationError("Bloco 'project' ausente ou inválido.")
    normalized_project = _validate_project_block(project_block)

    settings = data.get("settings", {})
    if not isinstance(settings, dict):
        raise ProjectValidationError("Bloco 'settings' deve ser um objeto.")
    normalized_settings = _validate_settings(settings, schema_version)

    scenes = data.get("scenes", [])
    if not isinstance(scenes, list):
        raise ProjectValidationError("Bloco 'scenes' deve ser uma lista.")
    if len(scenes) > MAX_SCENES:
        raise ProjectValidationError(f"Máximo de {MAX_SCENES} cenas excedido.")
    normalized_scenes = [_validate_scene(s, i, schema_version) for i, s in enumerate(scenes)]

    if schema_version >= 4 and normalized_scenes:
        _validate_transition_rules(normalized_scenes, normalized_settings)

    if schema_version >= 3:
        normalized_music = _validate_music(data.get("music"))
    else:
        # Bloco 'music' é v3+: em v1/v2 é campo de versão futura —
        # preservado sem validação e reconstruído pela migração v2→v3.
        normalized_music = data.get("music")

    return {
        "format": PROJECT_FORMAT,
        "version": version,
        "project": normalized_project,
        "settings": normalized_settings,
        "scenes": normalized_scenes,
        "music": normalized_music,
        **_RESERVED_PLACEHOLDERS,
    }


def _validate_project_block(block: dict) -> dict:
    pid = block.get("id")
    if not isinstance(pid, str) or not PROJECT_ID_RE.match(pid):
        raise ProjectValidationError("project.id ausente ou inválido.")

    name = block.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ProjectValidationError("project.name ausente ou inválido.")
    if len(name) > MAX_NAME_LEN:
        raise ProjectValidationError("project.name excede o tamanho máximo.")

    out = {"id": pid, "name": name.strip()}
    for key in ("created_at", "updated_at"):
        value = block.get(key)
        if value is not None and (not isinstance(value, str) or len(value) > MAX_TIMESTAMP_LEN):
            raise ProjectValidationError(f"project.{key} inválido.")
        out[key] = value
    return out


def _validate_settings(settings: dict, schema_version: int) -> dict:
    out = {}
    for key, spec in _SETTINGS_SPEC.items():
        if key in _V2_SETTINGS_KEYS and schema_version < 2:
            continue
        if key not in settings:
            continue
        value = settings[key]
        kind = spec[0]
        if kind == "bool":
            if not isinstance(value, bool):
                raise ProjectValidationError(f"settings.{key} deve ser booleano.")
            out[key] = value
        elif kind in ("int", "float"):
            cast = int if kind == "int" else float
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ProjectValidationError(f"settings.{key} deve ser numérico.")
            lo, hi = spec[1], spec[2]
            if not (lo <= value <= hi):
                raise ProjectValidationError(f"settings.{key} fora do limite [{lo}, {hi}].")
            out[key] = cast(value)
        elif kind == "enum":
            if value not in spec[1]:
                raise ProjectValidationError(f"settings.{key} inválido: {value!r}.")
            out[key] = value
        elif kind == "str":
            if not isinstance(value, str) or len(value) > spec[1]:
                raise ProjectValidationError(f"settings.{key} inválido.")
            out[key] = value
    return out


def _music_number(value: Any, field: str, lo: float, hi: float) -> float:
    """Número real finito dentro de limites — bool, str, NaN e ±Inf rejeitados."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ProjectValidationError(f"music.{field} deve ser numérico.")
    if not math.isfinite(value):
        raise ProjectValidationError(f"music.{field} deve ser finito.")
    if not (lo <= value <= hi):
        raise ProjectValidationError(f"music.{field} fora do limite [{lo}, {hi}].")
    return float(value)


def _validate_music(block: Any) -> dict:
    """
    Valida o bloco top-level 'music' (manifesto v3).

    Ausente → defaults (source none). Regras por source:
    - none:     library_id e asset devem ser null;
    - library:  library_id obrigatório, asset null;
    - imported: asset obrigatório, library_id null.
    """
    default = {
        "source": "none",
        "library_id": None,
        "asset": None,
        "volume": 0.50,
        "ducking_enabled": True,
        "fade_in_sec": 1.0,
        "fade_out_sec": 2.0,
    }
    if block is None:
        return default
    if not isinstance(block, dict):
        raise ProjectValidationError("Bloco 'music' deve ser um objeto.")

    source = block.get("source", "none")
    if source not in MUSIC_SOURCES:
        raise ProjectValidationError(f"music.source inválido: {source!r}.")

    library_id = block.get("library_id")
    asset = block.get("asset")

    if source == "none":
        if library_id is not None or asset is not None:
            raise ProjectValidationError(
                "music.source 'none' exige library_id e asset nulos."
            )
    elif source == "library":
        if not isinstance(library_id, str) or not library_id or len(library_id) > 64:
            raise ProjectValidationError("music.library_id obrigatório para source 'library'.")
        if asset is not None:
            raise ProjectValidationError("music.asset deve ser nulo para source 'library'.")
    else:  # imported
        if library_id is not None:
            raise ProjectValidationError("music.library_id deve ser nulo para source 'imported'.")
        asset = _validate_ref(asset, "music.asset")

    volume = _music_number(block.get("volume", 0.50), "volume", 0.0, 1.0)

    ducking = block.get("ducking_enabled", True)
    if not isinstance(ducking, bool):
        raise ProjectValidationError("music.ducking_enabled deve ser booleano.")

    fade_in = _music_number(block.get("fade_in_sec", 1.0), "fade_in_sec", 0.0, 10.0)
    fade_out = _music_number(block.get("fade_out_sec", 2.0), "fade_out_sec", 0.0, 10.0)

    return {
        "source": source,
        "library_id": library_id,
        "asset": asset,
        "volume": volume,
        "ducking_enabled": ducking,
        "fade_in_sec": fade_in,
        "fade_out_sec": fade_out,
    }


def _validate_ref(ref: Any, field: str) -> dict:
    if not isinstance(ref, dict):
        raise ProjectValidationError(f"{field}: referência deve ser um objeto.")
    path = ref.get("path")
    if not isinstance(path, str) or not path or len(path) > MAX_PATH_LEN:
        raise ProjectValidationError(f"{field}.path ausente ou inválido.")
    path_type = ref.get("path_type")
    if path_type not in ASSET_PATH_TYPES:
        raise ProjectValidationError(f"{field}.path_type inválido: {path_type!r}.")
    filename = ref.get("filename", "")
    if filename is not None and (not isinstance(filename, str) or len(filename) > MAX_FILENAME_LEN):
        raise ProjectValidationError(f"{field}.filename inválido.")
    return {"path": path, "path_type": path_type, "filename": filename or ""}


def _validate_scene(scene: Any, idx: int, schema_version: int) -> dict:
    if not isinstance(scene, dict):
        raise ProjectValidationError(f"Cena {idx + 1}: deve ser um objeto.")

    sid = scene.get("id")
    if not isinstance(sid, str) or not SCENE_ID_RE.match(sid):
        raise ProjectValidationError(f"Cena {idx + 1}: id ausente ou inválido.")

    order = scene.get("order", idx + 1)
    if isinstance(order, bool) or not isinstance(order, int) or order < 0:
        raise ProjectValidationError(f"Cena {idx + 1}: order inválida.")

    playback_mode = scene.get("playback_mode", "loop")
    if playback_mode not in PLAYBACK_MODES:
        raise ProjectValidationError(
            f"Cena {idx + 1}: playback_mode inválido: {playback_mode!r}."
        )

    audio_source = scene.get("audio_source", "tts")
    if audio_source not in AUDIO_SOURCES:
        raise ProjectValidationError(
            f"Cena {idx + 1}: audio_source inválido: {audio_source!r}."
        )

    narration_text = scene.get("narration_text")
    if narration_text is not None and (
        not isinstance(narration_text, str) or len(narration_text) > MAX_NARRATION_LEN
    ):
        raise ProjectValidationError(f"Cena {idx + 1}: narration_text inválido.")

    narration_voice = scene.get("narration_voice")
    if narration_voice is not None and (
        not isinstance(narration_voice, str) or len(narration_voice) > MAX_VOICE_LEN
    ):
        raise ProjectValidationError(f"Cena {idx + 1}: narration_voice inválido.")

    video = scene.get("video")
    normalized_video = _validate_ref(video, f"cena {idx + 1}.video") if video is not None else None

    audio = scene.get("audio")
    normalized_audio = _validate_ref(audio, f"cena {idx + 1}.audio") if audio is not None else None

    if audio_source == "imported" and normalized_audio is None:
        raise ProjectValidationError(
            f"Cena {idx + 1}: audio_source 'imported' sem referência de áudio."
        )

    # Bloco 'narration' é v5+ (Fase 9B1): num manifesto que declara
    # version<5 é campo de versão futura — ignorado; a migração v4→v5 o
    # remove (anti-smuggling). Em v5 exige cena com áudio importado.
    narration = None
    if schema_version >= 5:
        raw_narr = scene.get("narration")
        if raw_narr is not None:
            if audio_source != "imported" or normalized_audio is None:
                raise ProjectValidationError(
                    f"Cena {idx + 1}: narration exige audio_source "
                    f"'imported' com referência de áudio."
                )
            from slide_project.narration import validate_narration_block
            narration = validate_narration_block(raw_narr, idx)

    if schema_version >= 2:
        subtitle_mode = scene.get("subtitle_mode", "inherit")
        if subtitle_mode not in SUBTITLE_MODES:
            raise ProjectValidationError(
                f"Cena {idx + 1}: subtitle_mode inválido: {subtitle_mode!r}."
            )

        subtitle_text = scene.get("subtitle_text")
        if subtitle_text is not None and (
            not isinstance(subtitle_text, str) or len(subtitle_text) > MAX_SUBTITLE_LEN
        ):
            raise ProjectValidationError(f"Cena {idx + 1}: subtitle_text inválido.")
    else:
        # Campos de legenda são v2+: num manifesto v1 são campos de versão
        # futura — ignorados; a migração v1→v2 aplica os defaults.
        subtitle_mode = "inherit"
        subtitle_text = None

    if schema_version >= 4:
        visual = validate_scene_visual_fields(scene, f"Cena {idx + 1}")
    else:
        # Campos visuais são v4+: ignorados em manifestos antigos; a
        # migração injeta os defaults (anti-smuggling).
        visual = {
            "transition_type": "cut",
            "transition_duration_sec": 0.0,
            "motion_effect": "none",
            "color_effect": "none",
        }

    out = {
        "id": sid,
        "order": order,
        "video": normalized_video,
        "playback_mode": playback_mode,
        "audio_source": audio_source,
        "narration_text": narration_text,
        "narration_voice": narration_voice or "pt-BR-FranciscaNeural",
        "audio": normalized_audio,
        "subtitle_mode": subtitle_mode,
        "subtitle_text": subtitle_text,
        **visual,
    }
    if narration is not None:
        out["narration"] = narration
    return out


def validate_scene_visual_fields(scene: dict, ctx: str) -> dict:
    """
    Valida os campos visuais v4 de uma cena (manifesto ou payload de cliente).

    Enums estritos — nenhum valor arbitrário pode chegar a um filter graph.
    transition_type == 'cut' exige duration 0.0; transição real exige
    duration em (0, MAX_TRANSITION_DURATION_SEC]. Nada é corrigido
    silenciosamente: payload inválido gera erro claro.
    """
    transition_type = scene.get("transition_type", "cut")
    if transition_type not in TRANSITION_TYPES:
        raise ProjectValidationError(
            f"{ctx}: transition_type inválido: {transition_type!r}."
        )

    duration = scene.get("transition_duration_sec", 0.0)
    if isinstance(duration, bool) or not isinstance(duration, (int, float)):
        raise ProjectValidationError(
            f"{ctx}: transition_duration_sec deve ser numérico."
        )
    if not math.isfinite(duration):
        raise ProjectValidationError(
            f"{ctx}: transition_duration_sec deve ser finito."
        )
    duration = float(duration)
    if not (0.0 <= duration <= MAX_TRANSITION_DURATION_SEC):
        raise ProjectValidationError(
            f"{ctx}: transition_duration_sec fora do limite "
            f"[0, {MAX_TRANSITION_DURATION_SEC}]."
        )
    if transition_type == "cut" and duration != 0.0:
        raise ProjectValidationError(
            f"{ctx}: transition_type 'cut' exige transition_duration_sec 0."
        )
    if transition_type != "cut" and duration <= 0.0:
        raise ProjectValidationError(
            f"{ctx}: transição '{transition_type}' exige "
            f"transition_duration_sec > 0."
        )

    motion_effect = scene.get("motion_effect", "none")
    if motion_effect not in MOTION_EFFECTS:
        raise ProjectValidationError(
            f"{ctx}: motion_effect inválido: {motion_effect!r}."
        )

    color_effect = scene.get("color_effect", "none")
    if color_effect not in COLOR_EFFECTS:
        raise ProjectValidationError(
            f"{ctx}: color_effect inválido: {color_effect!r}."
        )

    return {
        "transition_type": transition_type,
        "transition_duration_sec": duration,
        "motion_effect": motion_effect,
        "color_effect": color_effect,
    }


def _validate_transition_rules(scenes: list, settings: dict) -> None:
    """
    Regras cross-field v4 aplicadas após settings+scenes (A do gate 8A):
    - a última cena (maior order) deve ser cut/0 — não há cena seguinte;
    - para cada boundary não-cut, transition_duration_sec não pode exceder
      o silêncio de fronteira disponível (silence_after + silence_before),
      usando os defaults runtime quando as settings omitem os campos.
    """
    ordered = sorted(scenes, key=lambda s: s["order"])
    silence_before = settings.get("silence_before_sec", DEFAULT_SILENCE_BEFORE_SEC)
    silence_after = settings.get("silence_after_sec", DEFAULT_SILENCE_AFTER_SEC)

    for prev in ordered[:-1]:
        if prev["transition_type"] == "cut":
            continue
        if prev["transition_duration_sec"] > silence_after + silence_before + 1e-9:
            raise ProjectValidationError(
                f"Cena '{prev['id']}': duração da transição "
                f"({prev['transition_duration_sec']}s) excede o silêncio "
                f"disponível entre as cenas "
                f"({silence_after:.3f}+{silence_before:.3f}s)."
            )

    last = ordered[-1]
    if last["transition_type"] != "cut" or last["transition_duration_sec"] != 0.0:
        raise ProjectValidationError(
            "A última cena deve ter transition_type 'cut' e "
            "transition_duration_sec 0."
        )
