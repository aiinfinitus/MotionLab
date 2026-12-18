"""Armazenamento local de segredos via Windows DPAPI (CryptProtectData).

Escopo do blob: usuário Windows atual (dwFlags=0) — só a mesma conta
consegue decriptar, e somente nesta máquina. Não usa chave embutida no
código nem derivada de identificador de máquina.

Sem dependências novas: ctypes + crypt32/kernel32 do sistema.
Plataformas não-Windows falham fechado (SecretStoreUnavailable) — o
produto desktop alvo é Windows.
"""

import base64
import ctypes
import ctypes.wintypes as wintypes
import os


class SecretStoreUnavailable(RuntimeError):
    """DPAPI indisponível nesta plataforma."""


class SecretStoreError(RuntimeError):
    """Falha de proteção/decriptação do segredo."""


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_char))]


def available() -> bool:
    return os.name == "nt" and hasattr(ctypes.windll, "crypt32")


def _as_blob(data: bytes):
    buf = ctypes.create_string_buffer(data, len(data))
    return _DATA_BLOB(len(data),
                      ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def _crypt(func_name: str, data: bytes) -> bytes:
    if not available():
        raise SecretStoreUnavailable(
            "Armazenamento seguro indisponível nesta plataforma.")
    blob_in, _keep = _as_blob(data)
    blob_out = _DATA_BLOB()
    ok = getattr(ctypes.windll.crypt32, func_name)(
        ctypes.byref(blob_in), None, None, None, None, 0,
        ctypes.byref(blob_out))
    if not ok:
        raise SecretStoreError(f"{func_name} falhou.")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def protect(plaintext: bytes) -> bytes:
    return _crypt("CryptProtectData", plaintext)


def unprotect(ciphertext: bytes) -> bytes:
    return _crypt("CryptUnprotectData", ciphertext)


def save_secret(path: str, plaintext: str) -> None:
    """Persiste segredo como blob DPAPI (base64) via escrita atômica."""
    blob = protect(plaintext.encode("utf-8"))
    payload = base64.b64encode(blob)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(payload)
    os.replace(tmp, path)


def load_secret(path: str) -> str | None:
    """Lê e decripta; arquivo ausente/corrompido → None (fail-closed:
    um blob adulterado não produz segredo parcial)."""
    try:
        with open(path, "rb") as fh:
            blob = base64.b64decode(fh.read().strip())
        return unprotect(blob).decode("utf-8")
    except FileNotFoundError:
        return None
    except Exception:
        return None


def delete_secret(path: str) -> None:
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
