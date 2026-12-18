import os
import shutil
import subprocess
import sys
import time


class MediaToolResolutionError(RuntimeError):
    """Falha na resolução dos componentes FFmpeg/FFprobe."""

    _SANITIZED = (
        "Componentes de mídia FFmpeg/FFprobe ausentes ou inválidos. "
        "Reinstale o AnimatedSlidesMaker."
    )

    def __init__(self, detail: str = ""):
        super().__init__(self._SANITIZED)
        self.detail = detail


_CACHED_PAIR: tuple | None = None

_PACKAGED_BIN_REL = os.path.join("bin")


def _is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _is_valid_ffmpeg(exe: str) -> bool:
    """Verifica se o caminho aponta para um executável FFmpeg funcional.

    Falha de SPAWN (CreateProcess recusado por pressão de memória, scan
    de antivírus, paging, etc.) ou timeout não provam que o binário é
    inválido — são condições transientes do ambiente. Por isso retry
    curto com backoff exponencial: até 5 tentativas. Um rc != 0 real
    encerra imediatamente — o binário executou e declarou-se inválido.
    """
    if not exe or not os.path.isfile(exe):
        return False
    for attempt in range(5):
        try:
            result = subprocess.run(
                [exe, "-version"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                timeout=25,
            )
            return result.returncode == 0
        except Exception:
            if attempt < 4:
                time.sleep(0.5 * (2 ** attempt))
    return False


def _frozen_bin_dir() -> str:
    base = getattr(sys, "_MEIPASS", "")
    return os.path.join(base, _PACKAGED_BIN_REL)


def _validate_tool(exe: str, name: str) -> str:
    if not exe or not os.path.isfile(exe):
        raise MediaToolResolutionError(f"{name} ausente no pacote")
    if not _is_valid_ffmpeg(exe):
        raise MediaToolResolutionError(f"{name} inválido no pacote")
    return exe


def _resolve_frozen_pair() -> tuple:
    """Frozen/packaged: exige o par deterministicamente em _MEIPASS/bin."""
    bin_dir = _frozen_bin_dir()
    ffmpeg = _validate_tool(os.path.join(bin_dir, "ffmpeg.exe"), "ffmpeg.exe")
    ffprobe = _validate_tool(os.path.join(bin_dir, "ffprobe.exe"), "ffprobe.exe")
    return ffmpeg, ffprobe


def _staged_bin_dir() -> str:
    """Repo-staged deterministic pair (dev/source mode)."""
    app_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(app_root, "packaging", "ffmpeg", "bin")


def _resolve_dev_pair() -> tuple:
    """Modo source/dev: ordem documentada de fallbacks.

    1. ASM_FFMPEG_BIN_DIR (managed pair explícito);
    2. par staged do repo: packaging/ffmpeg/bin/;
    3. IMAGEIO_FFMPEG_EXE (ffmpeg; ffprobe sibling se existir);
    4. imageio-ffmpeg wheel (lazy import);
    5. conda;
    6. PATH/system.
    """
    env_dir = os.environ.get("ASM_FFMPEG_BIN_DIR")
    if env_dir:
        ffmpeg = os.path.join(env_dir, "ffmpeg.exe" if os.name == "nt" else "ffmpeg")
        ffprobe = os.path.join(env_dir, "ffprobe.exe" if os.name == "nt" else "ffprobe")
        if _is_valid_ffmpeg(ffmpeg) and _is_valid_ffmpeg(ffprobe):
            return ffmpeg, ffprobe

    staged = _staged_bin_dir()
    s_ff = os.path.join(staged, "ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    s_fp = os.path.join(staged, "ffprobe.exe" if os.name == "nt" else "ffprobe")
    if _is_valid_ffmpeg(s_ff) and _is_valid_ffmpeg(s_fp):
        return s_ff, s_fp

    ffmpeg = _resolve_dev_ffmpeg()
    ffprobe = _resolve_dev_ffprobe(ffmpeg)
    return ffmpeg, ffprobe


def _resolve_dev_ffmpeg() -> str:
    env_exe = os.environ.get("IMAGEIO_FFMPEG_EXE")
    if env_exe and _is_valid_ffmpeg(env_exe):
        return env_exe

    try:
        import imageio_ffmpeg  # lazy — frozen runtime não depende dele
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and _is_valid_ffmpeg(exe):
            return exe
    except Exception:
        pass

    if sys.platform.startswith("win"):
        conda = os.path.join(sys.prefix, "Library", "bin", "ffmpeg.exe")
    else:
        conda = os.path.join(sys.prefix, "bin", "ffmpeg")
    if _is_valid_ffmpeg(conda):
        return conda

    system = shutil.which("ffmpeg")
    if system and _is_valid_ffmpeg(system):
        return system

    raise MediaToolResolutionError("ffmpeg não encontrado (dev mode)")


def _resolve_dev_ffprobe(ffmpeg: str) -> str:
    probe_name = "ffprobe.exe" if os.name == "nt" else "ffprobe"

    sibling = os.path.join(os.path.dirname(ffmpeg), probe_name) if ffmpeg else ""
    if sibling and _is_valid_ffmpeg(sibling):
        return sibling

    if sys.platform.startswith("win"):
        conda = os.path.join(sys.prefix, "Library", "bin", probe_name)
    else:
        conda = os.path.join(sys.prefix, "bin", probe_name)
    if _is_valid_ffmpeg(conda):
        return conda

    system = shutil.which("ffprobe")
    if system and _is_valid_ffmpeg(system):
        return system

    raise MediaToolResolutionError("ffprobe não encontrado (dev mode)")


def _resolve_pair() -> tuple:
    """Resolve (ffmpeg, ffprobe) como PAR validado, com cache."""
    global _CACHED_PAIR
    if _CACHED_PAIR is not None:
        ff, fp = _CACHED_PAIR
        if _is_valid_ffmpeg(ff) and _is_valid_ffmpeg(fp):
            return _CACHED_PAIR
        _CACHED_PAIR = None

    pair = _resolve_frozen_pair() if _is_frozen() else _resolve_dev_pair()
    _CACHED_PAIR = pair
    return pair


def get_ffmpeg_path() -> str:
    """Caminho absoluto do ffmpeg autoritativo (par validado)."""
    return _resolve_pair()[0]


def get_ffprobe_path() -> str:
    """Caminho absoluto do ffprobe autoritativo (par validado)."""
    return _resolve_pair()[1]


def _reset_media_tool_cache() -> None:
    """Limpa o cache do par — uso interno/testes."""
    global _CACHED_PAIR
    _CACHED_PAIR = None
