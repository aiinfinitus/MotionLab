"""Hardening de ambiente para a suíte (Windows).

Em shells headless/CI o handle STD_INPUT_HANDLE herdado pode ser um
objeto não-duplicável ou inválido. Qualquer subprocess com stdin=None
(entre eles os `subprocess.run(..., capture_output=True)` usados pelos
testes) tenta DuplicateHandle nele → OSError WinError 6/50, quebrando
a suíte de forma intermitente e sem relação com o código testado.

Na coleta, apontamos o std handle de input para NUL. Efeito idêntico a
rodar `pytest < NUL`: filhos herdam um handle sempre duplicável.
"""
import os

if os.name == "nt":  # pragma: no cover - Windows-only
    import ctypes
    import _winapi

    try:
        _GENERIC_READ = 0x80000000
        _FILE_SHARE_RW = 0x3
        _OPEN_EXISTING = 3
        nul = ctypes.windll.kernel32.CreateFileW(
            "NUL", _GENERIC_READ, _FILE_SHARE_RW, None,
            _OPEN_EXISTING, 0, None)
        if nul and nul != ctypes.c_void_p(-1).value:
            ctypes.windll.kernel32.SetStdHandle(
                _winapi.STD_INPUT_HANDLE, nul)
    except Exception:
        pass
