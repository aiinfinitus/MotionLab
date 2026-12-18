"""
Exceções do formato de projeto .asmproj.
"""

from utils.path_security import PathSecurityError


class SlideProjectError(Exception):
    """Erro base do módulo slide_project."""


class ProjectValidationError(SlideProjectError):
    """Estrutura, tipos ou conteúdo do projeto inválidos."""


class ProjectVersionError(SlideProjectError):
    """Versão do projeto desconhecida ou sem migração disponível."""


class ProjectIOError(SlideProjectError):
    """Falha de leitura/escrita do arquivo .asmproj."""


class ProjectPathError(SlideProjectError, PathSecurityError):
    """Referência de asset insegura (traversal, raiz não permitida)."""
