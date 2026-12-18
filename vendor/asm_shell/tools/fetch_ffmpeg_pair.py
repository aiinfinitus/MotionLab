"""
fetch_ffmpeg_pair.py — Fetch, verify and stage the deterministic
ffmpeg.exe + ffprobe.exe pair declared in packaging/ffmpeg/manifest.json.

Python stdlib only. Fail-closed on any verification error.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
import zipfile

_MANIFEST_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "packaging", "ffmpeg", "manifest.json",
)
_STAGE_DIR = os.path.join(
    os.path.dirname(_MANIFEST_PATH), "bin"
)


class FetchError(RuntimeError):
    """Verification or staging failure — always fail closed."""


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _default_cache_dir(manifest: dict) -> str:
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return os.path.join(
        base, "AnimatedSlidesMaker", "BuildCache", "ffmpeg", manifest["version"]
    )


def _load_manifest(path: str = _MANIFEST_PATH) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        m = json.load(f)
    if m.get("schema_version") != 1:
        raise FetchError("manifest schema_version inválido")
    for key in (
        "archive_url", "archive_sha256", "archive_ffmpeg_path",
        "archive_ffprobe_path", "ffmpeg_sha256", "ffprobe_sha256",
        "version", "release_tag",
    ):
        if not m.get(key):
            raise FetchError(f"manifest sem campo obrigatório: {key}")
    return m


def _verify_archive(path: str, manifest: dict) -> None:
    digest = _sha256_file(path)
    if digest.upper() != manifest["archive_sha256"].upper():
        raise FetchError(
            f"archive SHA256 mismatch: {digest} != {manifest['archive_sha256']}"
        )


def _ensure_archive(manifest: dict, cache_dir: str, offline: bool,
                    force: bool) -> str:
    os.makedirs(cache_dir, exist_ok=True)
    archive_path = os.path.join(cache_dir, manifest["archive_filename"])

    if os.path.isfile(archive_path) and not force:
        _verify_archive(archive_path, manifest)
        return archive_path

    if offline:
        raise FetchError("archive ausente no cache e modo --offline ativo")

    url = manifest["archive_url"]
    if not url.startswith("https://"):
        raise FetchError("archive_url deve ser HTTPS pinned")

    fd, tmp_path = tempfile.mkstemp(suffix=".zip")
    os.close(fd)
    try:
        urllib.request.urlretrieve(url, tmp_path)
        _verify_archive(tmp_path, manifest)
        os.replace(tmp_path, archive_path)
    except BaseException:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise
    return archive_path


def _extract_member(zf: zipfile.ZipFile, member: str, expected_sha: str) -> bytes:
    info = zf.getinfo(member)
    # Path traversal guard: member must be the exact manifest path.
    if member != info.filename:
        raise FetchError(f"member name mismatch: {info.filename}")
    norm = os.path.normpath(member)
    if norm.startswith("..") or os.path.isabs(norm) or ":" in norm:
        raise FetchError(f"path traversal bloqueado: {member}")
    data = zf.read(member)
    digest = _sha256_bytes(data)
    if digest.lower() != expected_sha.lower():
        raise FetchError(
            f"SHA256 mismatch em {os.path.basename(member)}: {digest}"
        )
    return data


def _run_probe(exe: str, *args: str) -> str:
    try:
        proc = subprocess.run(
            [exe, *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except Exception as exc:
        raise FetchError(f"falha ao executar {os.path.basename(exe)}: {exc}")
    if proc.returncode != 0:
        raise FetchError(f"{os.path.basename(exe)} {' '.join(args)} retornou {proc.returncode}")
    return proc.stdout


def _validate_pair(ffmpeg_exe: str, ffprobe_exe: str, manifest: dict) -> dict:
    ff_v = _run_probe(ffmpeg_exe, "-version")
    fp_v = _run_probe(ffprobe_exe, "-version")
    conf = _run_probe(ffmpeg_exe, "-buildconf")
    lic = _run_probe(ffmpeg_exe, "-L")

    version_tag = manifest["version"]
    expected_first = f"ffmpeg version {version_tag}"
    if not ff_v.startswith(expected_first):
        raise FetchError(f"ffmpeg version inesperada: {ff_v.splitlines()[0]}")
    if not fp_v.startswith(f"ffprobe version {version_tag}"):
        raise FetchError(f"ffprobe version inesperada: {fp_v.splitlines()[0]}")
    if "essentials_build" not in ff_v or "gyan" not in ff_v.lower():
        raise FetchError("build variant/provider inesperado no ffmpeg")

    for flag in manifest["required_configuration"]:
        if flag not in conf and flag not in ff_v:
            raise FetchError(f"configuração obrigatória ausente: {flag}")
    for flag in manifest["forbidden_configuration"]:
        if flag in conf or flag in ff_v:
            raise FetchError(f"configuração proibida presente: {flag}")

    # Same config on both sides of the pair: compara a linha única
    # "configuration:" presente em -version (idêntica para par matched).
    if "configuration:" not in conf:
        raise FetchError("ffmpeg -buildconf sem configuration")
    fp_conf = _run_probe(ffprobe_exe, "-buildconf")
    if "configuration:" not in fp_conf:
        raise FetchError("ffprobe -buildconf sem configuration")
    ff_cfg = next(
        (l.split("configuration:", 1)[1].strip()
         for l in ff_v.splitlines() if "configuration:" in l and
         l.split("configuration:", 1)[1].strip()),
        "")
    fp_cfg = next(
        (l.split("configuration:", 1)[1].strip()
         for l in fp_v.splitlines() if "configuration:" in l and
         l.split("configuration:", 1)[1].strip()),
        "")
    if not ff_cfg or ff_cfg != fp_cfg:
        raise FetchError("ffmpeg/ffprobe configuration divergente")

    encoders = _run_probe(ffmpeg_exe, "-encoders")
    filters = _run_probe(ffmpeg_exe, "-filters")
    req = manifest.get("required_components", {})
    for enc in req.get("encoders", []):
        if not _has_component(encoders, enc):
            raise FetchError(f"encoder obrigatório ausente: {enc}")
    for flt in req.get("filters", []):
        if not _has_component(filters, flt):
            raise FetchError(f"filter obrigatório ausente: {flt}")

    return {
        "ffmpeg_version": ff_v.splitlines()[0],
        "ffprobe_version": fp_v.splitlines()[0],
        "license_header": lic.splitlines()[0] if lic else "",
    }


def _has_component(text: str, name: str) -> bool:
    """Token-boundary match — `notlibx264`/`libx264foo` não satisfazem `libx264`."""
    pattern = r"(?<![A-Za-z0-9_])" + re.escape(name) + r"(?![A-Za-z0-9_])"
    return re.search(pattern, text) is not None


def _rename_with_retry(src: str, dst: str, attempts: int = 5) -> None:
    """Rename/move com retry bounded para locks transientes (WinError 32)."""
    delay = 0.10
    for attempt in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(delay)
            delay = min(delay * 2, 1.0)


def _rmtree_with_retry(path: str, attempts: int = 5) -> None:
    delay = 0.10
    for attempt in range(attempts):
        try:
            shutil.rmtree(path)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(delay)
            delay = min(delay * 2, 1.0)


def _rollback_pair_dir(stage_dir: str, bak_dir: str, promoted: bool,
                       moved_old: bool, old_hashes) -> None:
    """Restaura o estado anterior; falha de rollback é erro explícito."""
    if promoted and os.path.isdir(stage_dir):
        try:
            _rmtree_with_retry(stage_dir)
        except OSError as exc:
            raise FetchError(
                f"ROLLBACK FAILURE: candidate promovido não removido: {exc}")
    if moved_old:
        try:
            _rename_with_retry(bak_dir, stage_dir)
        except OSError as exc:
            raise FetchError(
                f"ROLLBACK FAILURE: restore do pair anterior falhou: {exc}")
        if old_hashes is not None:
            cur_ff = _sha256_file(os.path.join(stage_dir, "ffmpeg.exe"))
            cur_fp = _sha256_file(os.path.join(stage_dir, "ffprobe.exe"))
            if (cur_ff, cur_fp) != old_hashes:
                raise FetchError(
                    "ROLLBACK FAILURE: pair restaurada diverge dos "
                    "hashes capturados antes da transação")


def _promote_pair_dir(new_dir: str, stage_dir: str, manifest: dict) -> None:
    """Promoção transacional por diretório: o par entra como unidade.

    Nota de fronteira: filesystem não oferece transação ACID — um crash/
    power-loss entre os renames pode deixar estado intermediário. O
    contrato garantido é: falha *tratada* nunca retorna com par misto.
    """
    stage_dir = os.path.abspath(stage_dir)
    ff_dst = os.path.join(stage_dir, "ffmpeg.exe")
    fp_dst = os.path.join(stage_dir, "ffprobe.exe")
    bak_dir = os.path.join(
        os.path.dirname(stage_dir), f"bin.__bak__{uuid.uuid4().hex[:8]}")

    had_old = os.path.isfile(ff_dst) and os.path.isfile(fp_dst)
    old_hashes = None
    if had_old:
        old_hashes = (_sha256_file(ff_dst), _sha256_file(fp_dst))

    moved_old = False
    promoted = False
    try:
        if os.path.isdir(stage_dir):
            _rename_with_retry(stage_dir, bak_dir)
            moved_old = True
        _rename_with_retry(new_dir, stage_dir)
        promoted = True
        # Post-promotion: rehash dos destinos finais contra o manifest.
        if _sha256_file(ff_dst).lower() != manifest["ffmpeg_sha256"].lower():
            raise FetchError("ffmpeg promovido não confere com o manifest")
        if _sha256_file(fp_dst).lower() != manifest["ffprobe_sha256"].lower():
            raise FetchError("ffprobe promovido não confere com o manifest")
    except BaseException as exc:
        _rollback_pair_dir(stage_dir, bak_dir, promoted, moved_old, old_hashes)
        if isinstance(exc, FetchError):
            raise
        raise FetchError(f"falha na promoção do par: {exc}") from exc
    finally:
        if not promoted and os.path.isdir(new_dir):
            shutil.rmtree(new_dir, ignore_errors=True)

    # Sucesso: remove o backup (best-effort — resíduo não é autoridade).
    if moved_old and os.path.isdir(bak_dir):
        try:
            _rmtree_with_retry(bak_dir)
        except OSError:
            pass


def stage_pair(cache_dir: str = None, offline: bool = False,
               force: bool = False, stage_dir: str = _STAGE_DIR,
               manifest_path: str = _MANIFEST_PATH) -> dict:
    manifest = _load_manifest(manifest_path)
    cache_dir = cache_dir or _default_cache_dir(manifest)
    archive = _ensure_archive(manifest, cache_dir, offline, force)

    # Candidate dir ao lado do destino (rename intra-volume é atômico).
    stage_dir = os.path.abspath(stage_dir)
    stage_parent = os.path.dirname(stage_dir)
    os.makedirs(stage_parent, exist_ok=True)
    new_dir = tempfile.mkdtemp(prefix="bin.__new__", dir=stage_parent)
    ffmpeg_new = os.path.join(new_dir, "ffmpeg.exe")
    ffprobe_new = os.path.join(new_dir, "ffprobe.exe")

    try:
        with zipfile.ZipFile(archive) as zf:
            ff_data = _extract_member(
                zf, manifest["archive_ffmpeg_path"], manifest["ffmpeg_sha256"])
            fp_data = _extract_member(
                zf, manifest["archive_ffprobe_path"], manifest["ffprobe_sha256"])
        with open(ffmpeg_new, "wb") as f:
            f.write(ff_data)
        with open(ffprobe_new, "wb") as f:
            f.write(fp_data)

        # Validação completa ANTES de tocar no bin atual.
        info = _validate_pair(ffmpeg_new, ffprobe_new, manifest)

        _promote_pair_dir(new_dir, stage_dir, manifest)
    finally:
        if os.path.isdir(new_dir):
            shutil.rmtree(new_dir, ignore_errors=True)

    return {
        "stage_dir": stage_dir,
        "ffmpeg": os.path.join(stage_dir, "ffmpeg.exe"),
        "ffprobe": os.path.join(stage_dir, "ffprobe.exe"),
        "archive_sha256": manifest["archive_sha256"],
        "ffmpeg_sha256": manifest["ffmpeg_sha256"],
        "ffprobe_sha256": manifest["ffprobe_sha256"],
        **info,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cache-dir", default=None)
    ap.add_argument("--offline", action="store_true",
                    help="nunca acessa rede; exige archive no cache")
    ap.add_argument("--force-download", action="store_true",
                    help="refaz download do MESMO asset pinado")
    ap.add_argument("--stage-dir", default=_STAGE_DIR)
    args = ap.parse_args()

    try:
        result = stage_pair(
            cache_dir=args.cache_dir,
            offline=args.offline,
            force=args.force_download,
            stage_dir=args.stage_dir,
        )
    except FetchError as exc:
        print(f"[fetch_ffmpeg_pair] FAIL: {exc}", file=sys.stderr)
        return 1

    print("[fetch_ffmpeg_pair] OK")
    for k, v in result.items():
        print(f"  {k}: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
