"""
slide_project — Formato de projeto .asmproj do AnimatedSlidesMaker.

Manifesto JSON UTF-8 versionado com referências seguras a assets,
salvamento atômico com backup e resolução tolerante a arquivos ausentes.
"""

from slide_project.exceptions import (
    ProjectIOError,
    ProjectPathError,
    ProjectValidationError,
    ProjectVersionError,
    SlideProjectError,
)
from slide_project.io import (
    find_manifest,
    list_projects,
    load_managed_project,
    load_project,
    project_dir_for,
    save_project,
)
from slide_project.migrations import CURRENT_PROJECT_VERSION, migrate_project
from slide_project.models import AssetRef, ProjectScene, SlideProject
from slide_project.paths import (
    allowed_media_roots,
    make_asset_ref,
    resolve_asset_ref,
    resolve_media_path,
    validate_project_id,
)
from slide_project.serializer import (
    deserialize_project,
    project_from_client,
    project_from_json,
    project_to_client,
    project_to_json,
    resolve_project_assets,
    serialize_project,
)
from slide_project.validator import PROJECT_FORMAT, validate_project

__all__ = [
    "AssetRef",
    "CURRENT_PROJECT_VERSION",
    "PROJECT_FORMAT",
    "ProjectIOError",
    "ProjectPathError",
    "ProjectScene",
    "ProjectValidationError",
    "ProjectVersionError",
    "SlideProject",
    "SlideProjectError",
    "allowed_media_roots",
    "deserialize_project",
    "find_manifest",
    "list_projects",
    "load_managed_project",
    "load_project",
    "make_asset_ref",
    "migrate_project",
    "project_dir_for",
    "project_from_client",
    "project_from_json",
    "project_to_client",
    "project_to_json",
    "resolve_asset_ref",
    "resolve_media_path",
    "resolve_project_assets",
    "save_project",
    "validate_project",
    "validate_project_id",
]
