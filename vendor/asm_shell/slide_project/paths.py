"""
paths — Criação e resolução segura de referências de assets do .asmproj.

Reutiliza utils/path_security.py (realpath + commonpath + extensão).
Política de confiança:
- refs relativas: resolvidas dentro do diretório do manifesto; qualquer
  escape (traversal, cross-project) é rejeitado com ProjectPathError;
- refs absolutas: só são aceitas dentro de USER_DATA_DIR (uploads,
  projects, videos) — paths externos ao aplicativo são marcados como
  ausentes e exigem relink via upload.
"""

import os
from dataclasses import dataclass
from typing import Iterable, Optional

from config.settings import (
    ALLOWED_AUDIO_EXTENSIONS,
    PROJECTS_DIR,
    UPLOADS_DIR,
    USER_DATA_DIR,
)
from slide_project.exceptions import ProjectPathError
from slide_project.models import AssetRef
from utils.path_security import (
    PathSecurityError,
    is_path_inside,
    safe_join,
    validate_upload_path,
)

ALLOWED_VIDEO_EXTENSIONS = {"mp4"}


@dataclass
class ResolvedAsset:
    """Resultado da resolução de uma referência de asset."""

    path: Optional[str]          # caminho absoluto utilizável, ou None
    missing: bool
    expected_path: str           # caminho esperado (para exibição)
    reason: str = ""             # "missing" | "external" | ""


def allowed_asset_roots() -> list:
    """Raízes onde paths absolutos de manifesto são considerados confiáveis."""
    return [USER_DATA_DIR]


def make_asset_ref(abs_path: str, project_dir: Optional[str], filename: str = "") -> AssetRef:
    """
    Cria AssetRef para um caminho absoluto. Se o arquivo estiver dentro de
    project_dir, grava referência relativa (portável); caso contrário, absoluta.
    """
    real = os.path.realpath(abs_path)
    if project_dir and is_path_inside(real, project_dir):
        rel = os.path.relpath(real, project_dir).replace(os.sep, "/")
        return AssetRef(path=rel, path_type="relative",
                        filename=filename or os.path.basename(real))
    return AssetRef(path=real, path_type="absolute",
                    filename=filename or os.path.basename(real))


def resolve_asset_ref(
    ref: dict,
    project_dir: Optional[str],
    allowed_extensions: Optional[set] = None,
) -> ResolvedAsset:
    """
    Resolve uma referência {path, path_type} do manifesto para um caminho
    absoluto utilizável. Nunca retorna caminho fora da política de confiança.

    Levanta ProjectPathError em tentativa de traversal.
    """
    raw_path = ref.get("path", "")
    path_type = ref.get("path_type", "absolute")

    if path_type == "relative":
        if not project_dir:
            return ResolvedAsset(None, True, raw_path, "missing")
        try:
            resolved = safe_join(project_dir, raw_path)
        except PathSecurityError as exc:
            raise ProjectPathError(f"Referência relativa insegura: {raw_path}") from exc
        expected = resolved
    else:  # absolute
        resolved = os.path.realpath(raw_path)
        expected = resolved
        if not any(is_path_inside(resolved, root) for root in allowed_asset_roots()):
            # Path absoluto externo ao app: entrada não confiável → não usar
            return ResolvedAsset(None, True, expected, "external")

    if allowed_extensions:
        ext = (os.path.splitext(resolved)[1] or "").lstrip(".").lower()
        if ext not in allowed_extensions:
            return ResolvedAsset(None, True, expected, "missing")

    if not os.path.isfile(resolved):
        return ResolvedAsset(None, True, expected, "missing")

    return ResolvedAsset(resolved, False, expected)


def resolve_media_path(
    path: str,
    allowed_roots: Iterable[str],
    allowed_extensions: Optional[set] = None,
) -> str:
    """
    Valida um caminho de mídia vindo do cliente contra uma lista de raízes
    permitidas (ordem: primeira raiz que contém o path vence).

    Usado pelo /render para aceitar uploads e assets do projeto informado,
    sem alargar o acesso para diretórios arbitrários.
    """
    real = os.path.realpath(path)
    last_error: Optional[Exception] = None
    for root in allowed_roots:
        if not root or not is_path_inside(real, root):
            continue
        try:
            return validate_upload_path(real, root, allowed_extensions=allowed_extensions)
        except PathSecurityError as exc:
            last_error = exc
    if last_error:
        raise PathSecurityError(str(last_error))
    raise PathSecurityError(f"Caminho fora das raízes permitidas: {path}")


def validate_project_id(project_id) -> str:
    """Valida project_id para uso em diretório/URL. Rejeita traversal."""
    from slide_project.validator import PROJECT_ID_RE
    from slide_project.exceptions import ProjectValidationError

    if not isinstance(project_id, str) or not PROJECT_ID_RE.match(project_id):
        raise ProjectValidationError("project_id inválido.")
    return project_id


def allowed_media_roots(project_id: Optional[str] = None) -> list:
    """
    Raízes de mídia permitidas para renderização: sempre UPLOADS_DIR;
    quando project_id válido é informado, também o diretório do projeto.
    """
    roots = [UPLOADS_DIR]
    if project_id:
        pid = validate_project_id(project_id)
        pdir = os.path.join(PROJECTS_DIR, pid)
        if os.path.isdir(pdir):
            roots.append(pdir)
    return roots
