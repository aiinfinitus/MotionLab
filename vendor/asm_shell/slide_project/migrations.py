"""
migrations — Versionamento do formato .asmproj.

CURRENT_PROJECT_VERSION é a única versão escrita por esta build.
MIGRATIONS registra funções de upgrade por versão de origem; versões
futuras deverão adicionar entradas aqui em vez de alterar o histórico.
"""

from typing import Any, Dict

from slide_project.exceptions import ProjectVersionError

CURRENT_PROJECT_VERSION = 5

# Filenames legados (v2, settings.bg_music) → library_id canônico v3.
# Conteúdo duplicado mapeia para o mesmo ID (gate Fase 6).
_LEGACY_BG_MUSIC_IDS = {
    "upbeat.mp3": "upbeat",
    "feliz.mp3": "upbeat",
    "corporate.mp3": "corporate",
    "corporativo.mp3": "corporate",
    "inspiring.mp3": "inspiring",
    "lofi.mp3": "inspiring",
    "misterio.mp3": "misterio",
}


def _migrate_v1_to_v2(data: Dict[str, Any]) -> Dict[str, Any]:
    """
    v1 → v2: introduz configurações de legenda.

    Um arquivo que declara version=1 é interpretado pelo schema v1: os
    campos de legenda são introduzidos por esta migração com seus defaults,
    SEMPRE sobrescrevendo qualquer valor presente (version smuggling —
    campos v2 embutidos num manifesto v1 não podem sobreviver).
    """
    settings = data.get("settings")
    if isinstance(settings, dict):
        settings["subtitles_enabled"] = False
        settings["subtitle_position"] = "bottom"
        settings["subtitle_size"] = "medium"
        settings["subtitle_background"] = True

    for scene in data.get("scenes") or []:
        if isinstance(scene, dict):
            scene["subtitle_mode"] = "inherit"
            scene["subtitle_text"] = None

    data["version"] = 2
    return data


def _migrate_v2_to_v3(data: Dict[str, Any]) -> Dict[str, Any]:
    """
    v2 → v3: introduz o bloco top-level 'music'.

    Reconstrói 'music' EXCLUSIVAMENTE a partir dos campos legados v2
    (settings.bg_music / settings.bg_music_volume). Um bloco 'music'
    embutido num manifesto v2 é sobrescrito (version smuggling — campos
    v3 não podem sobreviver declarando version=2).

    bg_music="none"/ausente → source "none" com defaults.
    bg_music conhecido da biblioteca → source "library" + ID canônico.
    bg_music desconhecido → source "none" (não cria ID fantasma).
    bg_music_volume válido (0.0–1.0) é preservado; inválido → 0.50.
    Os campos legados são removidos das settings (única fonte de verdade).
    """
    settings = data.get("settings")
    if not isinstance(settings, dict):
        settings = {}

    legacy_music = settings.pop("bg_music", None)
    legacy_volume = settings.pop("bg_music_volume", None)

    volume = 0.50
    if (isinstance(legacy_volume, (int, float))
            and not isinstance(legacy_volume, bool)
            and 0.0 <= legacy_volume <= 1.0):
        volume = float(legacy_volume)

    library_id = None
    if isinstance(legacy_music, str):
        library_id = _LEGACY_BG_MUSIC_IDS.get(legacy_music)

    data["music"] = {
        "source": "library" if library_id else "none",
        "library_id": library_id,
        "asset": None,
        "volume": volume,
        "ducking_enabled": True,
        "fade_in_sec": 1.0,
        "fade_out_sec": 2.0,
    }
    data["version"] = 3
    return data


def _migrate_v3_to_v4(data: Dict[str, Any]) -> Dict[str, Any]:
    """
    v3 → v4: introduz transição por cena e efeitos visuais por cena.

    TODA cena recebe os defaults v4 (cut / 0.0 / none / none), SEMPRE
    sobrescrevendo qualquer campo v4 embutido num manifesto que declare
    version<=3 (anti-smuggling).

    As settings legadas transition_type / transition_duration_sec nunca
    foram consumidas pelo renderer: removidas sem promover valor para as
    cenas — um projeto v3 migra para saída visualmente idêntica (cut, sem
    efeitos). Na v4, a única fonte de verdade é o campo por cena.
    """
    settings = data.get("settings")
    if isinstance(settings, dict):
        settings.pop("transition_type", None)
        settings.pop("transition_duration_sec", None)

    for scene in data.get("scenes") or []:
        if isinstance(scene, dict):
            scene["transition_type"] = "cut"
            scene["transition_duration_sec"] = 0.0
            scene["motion_effect"] = "none"
            scene["color_effect"] = "none"

    data["version"] = 4
    return data


def _migrate_v4_to_v5(data: Dict[str, Any]) -> Dict[str, Any]:
    """
    v4 → v5: introduz o bloco opcional 'narration' por cena
    (metadados ASMNarrationTiming/ASMNarrationAudioAttachment de pacotes
    importados, Fase 9B1).

    O bloco é opcional e não possui default a injetar: um manifesto v4
    que embuta 'narration' (version smuggling) tem a chave REMOVIDA —
    campos v5 não podem sobreviver declarando version<=4.
    """
    for scene in data.get("scenes") or []:
        if isinstance(scene, dict):
            scene.pop("narration", None)

    data["version"] = 5
    return data


# Registry de migrações: {versão_origem: função(data) -> data_na_próxima_versão}
MIGRATIONS: Dict[int, Any] = {
    1: _migrate_v1_to_v2,
    2: _migrate_v2_to_v3,
    3: _migrate_v3_to_v4,
    4: _migrate_v4_to_v5,
}


def migrate_project(data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Traz o manifesto validado para CURRENT_PROJECT_VERSION.

    v1 → v2: injeta defaults de legenda (subtitles desligadas).
    versão > CURRENT → erro claro (arquivo criado por versão mais nova).
    versão sem migração registrada → erro claro.
    Nunca migra silenciosamente formato desconhecido.
    """
    version = data.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise ProjectVersionError(f"Versão de projeto inválida: {version!r}")

    if version > CURRENT_PROJECT_VERSION:
        raise ProjectVersionError(
            f"Projeto na versão {version}, mas este aplicativo suporta até "
            f"a versão {CURRENT_PROJECT_VERSION}. Atualize o aplicativo."
        )

    while version < CURRENT_PROJECT_VERSION:
        migrator = MIGRATIONS.get(version)
        if migrator is None:
            raise ProjectVersionError(
                f"Sem migração disponível para a versão {version}."
            )
        data = migrator(data)
        version = data.get("version", version + 1)

    return data
