"""
io — Persistência atômica e listagem de projetos .asmproj.

Layout gerenciado:

    PROJECTS_DIR/
        <project_id>/
            <nome>.asmproj
            <nome>.asmproj.bak
            assets/

Salvamento atômico: serialize → validate → .tmp (flush+fsync) → .bak →
os.replace. O arquivo original nunca é destruído se a gravação falhar.
"""

import glob
import json
import os
import shutil
from typing import List, Optional

from config.settings import PROJECTS_DIR
from slide_project.exceptions import (
    ProjectIOError,
    ProjectValidationError,
)
from slide_project.models import SlideProject
from slide_project.paths import make_asset_ref, validate_project_id
from slide_project.serializer import (
    project_from_json,
    project_to_json,
    serialize_project,
)
from slide_project.validator import MAX_PROJECT_SIZE_BYTES, validate_project
from utils.path_security import (
    PathSecurityError,
    is_path_inside,
    safe_filename,
    safe_join,
)

ASSETS_SUBDIR = "assets"


def projects_root() -> str:
    os.makedirs(PROJECTS_DIR, exist_ok=True)
    return PROJECTS_DIR


def project_dir_for(project_id: str) -> str:
    """Diretório gerenciado do projeto. Não cria nada em disco."""
    pid = validate_project_id(project_id)
    return os.path.join(projects_root(), pid)


def manifest_filename(name: str) -> str:
    """Nome de arquivo seguro derivado do nome do projeto."""
    base = (name or "").strip()
    if not base.lower().endswith(".asmproj"):
        base = f"{base}.asmproj"
    return safe_filename(base)


def find_manifest(project_id: str) -> Optional[str]:
    """Retorna o único .asmproj do diretório do projeto, se existir."""
    pdir = project_dir_for(project_id)
    if not os.path.isdir(pdir):
        return None
    manifests = sorted(glob.glob(os.path.join(pdir, "*.asmproj")))
    return manifests[0] if manifests else None


def normalize_refs_for_save(project: SlideProject, project_dir: str) -> None:
    """
    Converte as refs absolutas vindas do cliente para o formato do manifesto:
    relativa quando dentro do project_dir, absoluta caso contrário.
    """
    def _normalize(ref) -> None:
        if ref is None:
            return
        if ref.path_type == "relative":
            # Ref relativa preservada (ex.: asset ausente): mantém o path
            # original — só re-normaliza se resolver para arquivo real.
            resolved = safe_join(project_dir, ref.path)
            if not os.path.isfile(resolved):
                return
            new_ref = make_asset_ref(resolved, project_dir, ref.filename)
        else:
            new_ref = make_asset_ref(ref.path, project_dir, ref.filename)
        ref.path, ref.path_type = new_ref.path, new_ref.path_type
        if new_ref.filename:
            ref.filename = new_ref.filename

    for scene in project.scenes:
        _normalize(scene.video)
        _normalize(scene.audio)
    if project.music:
        _normalize(project.music.asset)


def _unique_dest_path(dest_dir: str, filename: str) -> str:
    """Caminho de destino sem colisão dentro de dest_dir."""
    stem, ext = os.path.splitext(filename)
    dest = os.path.join(dest_dir, filename)
    n = 1
    while os.path.exists(dest):
        dest = os.path.join(dest_dir, f"{stem}-{n}{ext}")
        n += 1
    return dest


def copy_project_local_assets(project: SlideProject, source_project_id: str) -> int:
    """
    'Salvar como': torna a cópia independente do projeto de origem.

    Para cada ref absoluta que aponta para dentro do diretório gerenciado do
    projeto de origem (PROJECTS_DIR/<origem>/), copia o arquivo para
    assets/ do novo projeto e re-aponta a ref para a cópia. Refs cujo
    arquivo já não existe são apenas re-apontadas (seguem ausentes).

    Assets em UPLOADS_DIR permanecem compartilhados; paths fora do projeto
    de origem nunca são copiados. Retorna quantas refs foram re-apontadas.
    """
    try:
        src_dir = os.path.realpath(project_dir_for(source_project_id))
    except (ProjectValidationError, PathSecurityError):
        return 0
    if not os.path.isdir(src_dir):
        return 0

    dst_assets = os.path.join(project_dir_for(project.id), ASSETS_SUBDIR)
    mapping = {}
    rewritten = 0

    def _rewrite(ref) -> None:
        nonlocal rewritten
        if ref is None or ref.path_type != "absolute":
            return
        src_path = os.path.realpath(ref.path)
        if not is_path_inside(src_path, src_dir):
            return
        dest = mapping.get(src_path)
        if dest is None:
            fname = safe_filename(ref.filename or os.path.basename(src_path))
            dest = _unique_dest_path(dst_assets, fname or "asset")
            if os.path.isfile(src_path):
                os.makedirs(dst_assets, exist_ok=True)
                shutil.copy2(src_path, dest)
            mapping[src_path] = dest
        # normalize_refs_for_save converte para "assets/<nome>" relativo
        ref.path = dest
        ref.filename = os.path.basename(dest)
        rewritten += 1

    for scene in project.scenes:
        _rewrite(scene.video)
        _rewrite(scene.audio)
    # Música importada do projeto (v3) também vira asset da cópia
    if project.music:
        _rewrite(project.music.asset)
    return rewritten


def save_project(project: SlideProject, project_dir: Optional[str] = None) -> str:
    """
    Grava o projeto atomicamente. Retorna o caminho do manifesto.

    Passos: serializar → validar → .tmp+fsync → .bak → os.replace.
    """
    pdir = project_dir or project_dir_for(project.id)
    os.makedirs(pdir, exist_ok=True)
    os.makedirs(os.path.join(pdir, ASSETS_SUBDIR), exist_ok=True)
    project.project_dir = pdir

    normalize_refs_for_save(project, pdir)

    # Serializa e valida a estrutura final antes de tocar no disco
    manifest = serialize_project(project)
    validate_project(manifest)
    text = json.dumps(manifest, ensure_ascii=False, indent=2)

    dest = os.path.join(pdir, manifest_filename(project.name))
    tmp = dest + ".tmp"
    bak = dest + ".bak"

    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())

        # Preserva versão anterior como backup único
        if os.path.exists(dest):
            shutil.copy2(dest, bak)

        os.replace(tmp, dest)
    except Exception as exc:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        raise ProjectIOError(f"Falha ao salvar projeto: {exc}") from exc

    # Garante um único manifesto por diretório de projeto
    for other in glob.glob(os.path.join(pdir, "*.asmproj")):
        if os.path.realpath(other) != os.path.realpath(dest):
            try:
                os.remove(other)
            except OSError:
                pass
    return dest


def load_project(path: str) -> SlideProject:
    """
    Lê, valida e migra um .asmproj. Levanta ProjectIOError /
    ProjectValidationError / ProjectVersionError conforme o caso.
    """
    real = os.path.realpath(path)
    if not os.path.isfile(real):
        raise ProjectIOError(f"Arquivo de projeto não encontrado: {path}")
    if os.path.splitext(real)[1].lower() != ".asmproj":
        raise ProjectIOError("Extensão inválida: esperado .asmproj")
    if os.path.getsize(real) > MAX_PROJECT_SIZE_BYTES:
        raise ProjectIOError("Arquivo de projeto excede o tamanho máximo (5 MB).")

    try:
        with open(real, "r", encoding="utf-8") as f:
            text = f.read()
    except UnicodeDecodeError as exc:
        raise ProjectValidationError(f"Projeto não é UTF-8 válido: {exc}") from exc
    except OSError as exc:
        raise ProjectIOError(f"Falha ao ler projeto: {exc}") from exc

    project = project_from_json(text)
    project.project_dir = os.path.dirname(real)
    return project


def load_managed_project(project_id: str) -> SlideProject:
    """Abre o .asmproj de um projeto gerenciado pelo app."""
    manifest = find_manifest(project_id)
    if not manifest:
        raise ProjectIOError("Projeto não encontrado.")
    return load_project(manifest)


def list_projects() -> List[dict]:
    """Lista projetos gerenciados em PROJECTS_DIR."""
    root = projects_root()
    out = []
    for entry in sorted(os.listdir(root)):
        try:
            pid = validate_project_id(entry)
        except ProjectValidationError:
            continue
        manifest = find_manifest(pid)
        if not manifest:
            continue
        name = os.path.splitext(os.path.basename(manifest))[0]
        updated = ""
        scene_count = None
        try:
            with open(manifest, "r", encoding="utf-8") as f:
                meta = json.loads(f.read(MAX_PROJECT_SIZE_BYTES))
            name = (meta.get("project") or {}).get("name") or name
            updated = (meta.get("project") or {}).get("updated_at") or ""
            scenes = meta.get("scenes")
            if isinstance(scenes, list):
                scene_count = len(scenes)
        except Exception:
            pass
        out.append({
            "project_id": pid,
            "name": name,
            "filename": os.path.basename(manifest),
            "updated_at": updated,
            "scene_count": scene_count,
        })
    out.sort(key=lambda p: p.get("updated_at") or "", reverse=True)
    return out


def safe_project_join(project_id: str, *parts: str) -> str:
    """Junta caminho dentro do diretório do projeto com proteção."""
    return safe_join(project_dir_for(project_id), *parts)
