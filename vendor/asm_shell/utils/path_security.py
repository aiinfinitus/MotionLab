"""
path_security — Validação segura de caminhos do sistema de arquivos.

Substitui verificações baseadas em str.startswith() por comparação
via os.path.realpath + os.path.commonpath, impedindo path traversal,
UNC paths e drive letters diferentes.
"""

import os
import re
from typing import Optional


class PathSecurityError(ValueError):
    """Caminho fora da área permitida ou inválido."""


def is_path_inside(path: str, base_dir: str) -> bool:
    """
    Verifica se `path` (absoluto ou relativo) está dentro de `base_dir`.
    Resolve links simbólicos e normaliza separadores.
    """
    try:
        real_path = os.path.realpath(path)
        real_base = os.path.realpath(base_dir)
        # commonpath normaliza e rejeita paths em drives diferentes ou com .. excessivo
        return os.path.commonpath([real_path, real_base]) == real_base
    except ValueError:
        # Ocorre quando os paths não têm componente comum (drives distintos, por exemplo)
        return False


def safe_filename(filename: str) -> str:
    """Remove caracteres perigosos e normaliza nomes de arquivo."""
    import re
    base = os.path.basename(filename)
    name, _, ext = base.rpartition(".")
    safe = re.sub(r"[^\w\-_.]", "_", name or base)
    safe = safe.strip("._") or "file"
    return f"{safe}.{ext}" if ext else safe


def safe_join(base_dir: str, *parts: str) -> str:
    """Junta caminho e valida que o resultado final está dentro de base_dir."""
    target = os.path.realpath(os.path.join(base_dir, *parts))
    if not is_path_inside(target, base_dir):
        raise PathSecurityError(f"Caminho fora do diretório permitido: {target}")
    return target


def validate_upload_path(
    path: str,
    base_dir: str,
    allowed_extensions: Optional[set] = None,
    must_exist: bool = True,
) -> str:
    """
    Valida que um caminho enviado pelo cliente:
    - está dentro de base_dir;
    - existe (se must_exist=True);
    - possui extensão permitida (se fornecida).

    Retorna o caminho absoluto real ou levanta PathSecurityError.
    """
    real_path = os.path.realpath(path)
    if not is_path_inside(real_path, base_dir):
        raise PathSecurityError(f"Caminho fora do diretório de upload: {path}")
    if must_exist and not os.path.exists(real_path):
        raise PathSecurityError(f"Arquivo não encontrado: {path}")
    if allowed_extensions:
        ext = (os.path.splitext(real_path)[1] or "").lstrip(".").lower()
        if ext not in allowed_extensions:
            raise PathSecurityError(f"Extensão não permitida: {ext}")
    return real_path


def natural_sort_key(filename: str):
    """Chave de ordenação natural para nomes de arquivo (slide-1, slide-2, slide-10)."""
    return [
        int(text) if text.isdigit() else text.lower()
        for text in re.split(r"(\d+)", filename)
    ]
