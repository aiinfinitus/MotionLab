"""
Cliente de licença do desktop.

ESTA FASE: licenciamento desativado para uso pessoal/local.
As funções de rede foram desarmadas. Nenhum machine_id é enviado a servidor.
O módulo é preservado para referência futura caso se deseje reativar um
modo online controlado.
"""

import json
import os
from datetime import datetime
from typing import Optional, Tuple

from config.settings import LICENSE_FILE_PATH, LICENSING_MODE


# Sessão local simulada para compatibilidade com templates/rotas existentes.
# No modo pessoal, os campos reais (access_token, license_key, machine_id) não são usados.
_PERSONAL_USE_SESSION: Optional[dict] = None


def _ensure_personal_session() -> dict:
    """Retorna uma sessão fictícia local quando o licenciamento está desativado."""
    global _PERSONAL_USE_SESSION
    if _PERSONAL_USE_SESSION is None:
        _PERSONAL_USE_SESSION = {
            "access_token": None,
            "license_key": None,
            "license_data": {
                "status": "active",
                "plan_type": "personal-use",
                "note": "Licenciamento desativado — uso pessoal local.",
            },
            "last_validated_at": datetime.utcnow().isoformat(),
            "machine_id": None,
        }
    return _PERSONAL_USE_SESSION


def _is_licensing_disabled() -> bool:
    """Verifica se o modo de licenciamento está desativado."""
    return str(LICENSING_MODE).lower() == "disabled-personal-use"


def _get_fernet():
    """Retorna instância Fernet com chave derivada do machine_id.

    Desativado no modo pessoal: machine_id não é mais usado para licença.
    """
    return None


def _save_license_data(data: dict):
    """Salva dados de licença criptografados em disco.

    No modo pessoal, não persiste dados de licença.
    """
    if _is_licensing_disabled():
        return
    try:
        with open(LICENSE_FILE_PATH, "wb") as f:
            f.write(json.dumps(data).encode())
    except Exception as e:
        print(f"[LicenseClient] Erro ao salvar licença local: {e}")


def _load_license_data() -> Optional[dict]:
    """Lê e descriptografa dados de licença do disco.

    No modo pessoal, retorna sessão simulada sem tocar em arquivos antigos.
    """
    if _is_licensing_disabled():
        return _ensure_personal_session()

    if not os.path.exists(LICENSE_FILE_PATH):
        return None
    try:
        with open(LICENSE_FILE_PATH, "rb") as f:
            payload = f.read()
        return json.loads(payload.decode())
    except Exception as e:
        print(f"[LicenseClient] Erro ao ler licença local: {e}")
        return None


def clear_license_data():
    """Limpa sessão simulada (modo pessoal)."""
    global _PERSONAL_USE_SESSION
    _PERSONAL_USE_SESSION = None


# ─────────────────────────────────────────────
# Fluxo principal (desativado no modo pessoal)
# ─────────────────────────────────────────────

def activate(access_token: str, license_key: str) -> Tuple[bool, str, Optional[dict]]:
    """
    Ativa este dispositivo no license-server.

    No modo pessoal, ignora credenciais e retorna sucesso local sem rede.
    """
    if _is_licensing_disabled():
        return True, "Uso pessoal — licenciamento desativado.", _ensure_personal_session()["license_data"]

    # Fallback legado (não deve ser atingido no modo pessoal)
    return False, "Modo online não disponível.", None


def validate_online(access_token: str, license_key: str) -> Tuple[bool, str, Optional[dict]]:
    """
    Valida licença online.

    No modo pessoal, retorna sucesso local sem rede.
    """
    if _is_licensing_disabled():
        return True, "Uso pessoal — licenciamento desativado.", _ensure_personal_session()["license_data"]

    return False, "Modo online não disponível.", None


def check_license_status() -> Tuple[bool, str]:
    """
    Verifica se o app pode ser usado.

    No modo pessoal, sempre autorizado.
    """
    if _is_licensing_disabled():
        return True, "Uso pessoal — licenciamento desativado."

    return False, "Licenciamento online não configurado."


def get_local_session() -> Optional[dict]:
    """Retorna sessão local fictícia no modo pessoal."""
    return _load_license_data()


def is_logged_in() -> bool:
    """Verifica se há uma sessão ativa.

    No modo pessoal, sempre verdadeiro (uso local).
    """
    if _is_licensing_disabled():
        return True

    data = _load_license_data()
    return bool(data and data.get("access_token"))


# ─────────────────────────────────────────────
# Helpers internos (desativados)
# ─────────────────────────────────────────────

def _persist_session(access_token: str, license_key: str, license_data: dict):
    """Salva sessão completa localmente.

    No modo pessoal, apenas atualiza a sessão simulada em memória.
    """
    if _is_licensing_disabled():
        _ensure_personal_session()
        return
    _save_license_data({
        "access_token": access_token,
        "license_key": license_key,
        "license_data": license_data,
        "last_validated_at": datetime.utcnow().isoformat(),
        "machine_id": None,
    })


def _update_last_validated(license_data: dict):
    """Atualiza last_validated_at na sessão local existente."""
    if _is_licensing_disabled():
        return
    local = _load_license_data()
    if local:
        local["last_validated_at"] = datetime.utcnow().isoformat()
        local["license_data"] = license_data
        _save_license_data(local)
