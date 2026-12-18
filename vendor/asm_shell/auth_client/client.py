"""
Cliente de autenticação: comunica com o license-server para login/registro.

ESTA FASE: autenticação desativada para uso pessoal/local.
As funções de rede foram desarmadas. O módulo é preservado para referência futura.
"""

from typing import Optional, Tuple
from config.settings import LICENSING_MODE


def _is_auth_disabled() -> bool:
    return str(LICENSING_MODE).lower() == "disabled-personal-use"


def login(email: str, password: str) -> Tuple[bool, str, Optional[dict]]:
    """
    Faz login no license-server.

    No modo pessoal, ignora credenciais e retorna sucesso local sem rede.
    """
    if _is_auth_disabled():
        return True, "Uso pessoal — autenticação desativada.", {
            "access_token": None,
            "user_id": None,
            "name": "Usuário Local",
            "email": email or "local@animatedslidesmaker",
        }

    return False, "Autenticação online não disponível.", None


def get_my_licenses(access_token: str) -> Tuple[bool, str, Optional[list]]:
    """
    Busca as licenças do usuário logado.

    No modo pessoal, retorna uma licença fictícia local.
    """
    if _is_auth_disabled():
        return True, "Sucesso", [{
            "status": "active",
            "license_key": "PERSONAL-USE",
            "plan_type": "personal-use",
        }]

    return False, "Autenticação online não disponível.", None
