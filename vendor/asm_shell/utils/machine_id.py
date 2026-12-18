"""
Geração de machine_id estável para identificação do dispositivo.

Regra atual:
- ID primário: hash do UUID local persistente.
- Compatibilidade: aliases legados (formato antigo) para re-associar ativações após update/reinstall.
"""

import hashlib
import json
import os
import platform
import uuid

from config.settings import USER_DATA_DIR

_MACHINE_UUID_FILE = os.path.join(USER_DATA_DIR, ".machine_uuid")


def _safe_sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _get_or_create_local_uuid() -> str:
    """Lê ou cria UUID persistente em AppData."""
    if os.path.exists(_MACHINE_UUID_FILE):
        try:
            with open(_MACHINE_UUID_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                uid = (data or {}).get("uuid", "")
                if uid:
                    return uid
        except Exception:
            pass

    new_uuid = str(uuid.uuid4())
    try:
        os.makedirs(USER_DATA_DIR, exist_ok=True)
        with open(_MACHINE_UUID_FILE, "w", encoding="utf-8") as f:
            json.dump({"uuid": new_uuid}, f)
    except Exception:
        # Se não conseguir persistir, ao menos retorna um UUID para esta execução.
        pass
    return new_uuid


def _legacy_machine_raw(release_value: str, local_uuid: str) -> str:
    hostname = platform.node() or "unknown-host"
    os_name = f"{platform.system()}-{release_value}"
    username = os.environ.get("USERNAME") or os.environ.get("USER") or "unknown-user"
    return f"{hostname}|{os_name}|{username}|{local_uuid}"


def get_machine_id() -> str:
    """
    ID primário estável do dispositivo.
    Usa apenas UUID local para não variar com release do Windows ou usuário.
    """
    local_uuid = _get_or_create_local_uuid()
    return _safe_sha256(local_uuid)


def get_machine_id_aliases() -> list[str]:
    """
    Retorna aliases de compatibilidade para ativações legadas.
    Inclui variações que já foram usadas em versões antigas.
    """
    local_uuid = _get_or_create_local_uuid()
    aliases = []
    seen = set()

    current_release = platform.release() or ""
    release_candidates = [current_release, "10", "11"]
    for rel in release_candidates:
        if not rel:
            continue
        legacy_id = _safe_sha256(_legacy_machine_raw(rel, local_uuid))
        if legacy_id not in seen:
            seen.add(legacy_id)
            aliases.append(legacy_id)

    # Inclui o ID primário por conveniência, sem duplicar.
    primary = get_machine_id()
    if primary not in seen:
        aliases.insert(0, primary)
    else:
        aliases = [primary] + [a for a in aliases if a != primary]
    return aliases


def get_device_info() -> dict:
    """Retorna informações do dispositivo para enviar ao license-server."""
    return {
        "machine_id": get_machine_id(),
        "machine_id_aliases": get_machine_id_aliases(),
        "device_name": platform.node() or "PC sem nome",
        "os_name": f"{platform.system()} {platform.release()} ({platform.architecture()[0]})",
    }
