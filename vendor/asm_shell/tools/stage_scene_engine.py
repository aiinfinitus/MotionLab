"""
stage_scene_engine.py — Phase 9D packaged runtime staging.

Fetches, verifies (SHA-256) and stages the deterministic ASM Scene
Engine runtime declared in packaging/scene_engine/manifest.json:

  runtime/node/node.exe                     pinned Node 22.22.2
  runtime/browser/chromium_headless_shell-1243/   pinned headless shell
  runtime/engine/                           engine dist + runtime
                                            node_modules (npm ci,
                                            prune --omit=dev)
  runtime/bridge/tts-bridge.py              TTS bridge source executed
                                            by the app's self-bridge mode
  runtime/RUNTIME_MANIFEST.json             generated staging record

Build-time only — the packaged app never downloads anything at runtime.
Python stdlib only. Fail-closed on any verification error.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import uuid
import zipfile

_DESKTOP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_MANIFEST_PATH = os.path.join(
    _DESKTOP_ROOT, "packaging", "scene_engine", "manifest.json")
_STAGE_DIR = os.path.join(_DESKTOP_ROOT, "packaging", "scene_engine", "runtime")
_MARKER_BYTES = b"done"


class StageError(RuntimeError):
    """Verification or staging failure — always fail closed."""


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _load_manifest() -> dict:
    with open(_MANIFEST_PATH, "r", encoding="utf-8") as f:
        m = json.load(f)
    if m.get("schema_version") != 1:
        raise StageError("manifest schema_version inválido")
    for section in ("node", "browser", "engine"):
        if section not in m:
            raise StageError(f"manifest sem seção obrigatória: {section}")
    return m


def _cache_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return os.path.join(base, "AnimatedSlidesMaker", "BuildCache", "scene-engine")


def _ensure_archive(urls, filename: str, sha256: str, cache_dir: str,
                    offline: bool, force: bool) -> str:
    os.makedirs(cache_dir, exist_ok=True)
    path = os.path.join(cache_dir, filename)
    if os.path.isfile(path) and not force:
        digest = _sha256_file(path)
        if digest.lower() != sha256.lower():
            raise StageError(
                f"archive em cache com SHA mismatch ({filename}); "
                "use --force-download")
        return path
    if offline:
        raise StageError(f"archive ausente no cache e modo --offline ativo: {filename}")
    last_err = None
    for url in urls:
        if not url.startswith("https://"):
            raise StageError("archive_url deve ser HTTPS pinned")
        fd, tmp = tempfile.mkstemp(suffix=".zip")
        os.close(fd)
        try:
            urllib.request.urlretrieve(url, tmp)
            digest = _sha256_file(tmp)
            if digest.lower() != sha256.lower():
                last_err = StageError(
                    f"archive SHA256 mismatch de {url}: {digest}")
                continue
            os.replace(tmp, path)
            return path
        except BaseException as exc:  # noqa: BLE001 — report & try mirror
            last_err = exc
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
    raise StageError(f"todas as fontes falharam para {filename}: {last_err}")


def _rename_with_retry(src: str, dst: str, attempts: int = 6) -> None:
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


def _rmtree_with_retry(path: str, attempts: int = 6) -> None:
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


def _promote_dir(new_dir: str, stage_dir: str) -> None:
    """Promoção transacional por diretório (mesmo contrato do ffmpeg pair)."""
    stage_dir = os.path.abspath(stage_dir)
    bak = os.path.join(
        os.path.dirname(stage_dir), f"runtime.__bak__{uuid.uuid4().hex[:8]}")
    moved_old = False
    promoted = False
    try:
        if os.path.isdir(stage_dir):
            _rename_with_retry(stage_dir, bak)
            moved_old = True
        _rename_with_retry(new_dir, stage_dir)
        promoted = True
    except BaseException:
        if promoted and os.path.isdir(stage_dir):
            _rmtree_with_retry(stage_dir)
        if moved_old:
            _rename_with_retry(bak, stage_dir)
        raise
    finally:
        if not promoted and os.path.isdir(new_dir):
            shutil.rmtree(new_dir, ignore_errors=True)
    if moved_old and os.path.isdir(bak):
        try:
            _rmtree_with_retry(bak)
        except OSError:
            pass


def _stage_node(manifest: dict, cache_dir: str, offline: bool, force: bool,
                new_dir: str) -> dict:
    node = manifest["node"]
    archive = _ensure_archive(
        [node["archive_url"]], node["archive_filename"],
        node["archive_sha256"], cache_dir, offline, force)
    dst_dir = os.path.join(new_dir, "node")
    os.makedirs(dst_dir, exist_ok=True)
    dst = os.path.join(dst_dir, "node.exe")
    with zipfile.ZipFile(archive) as zf:
        data = zf.read(node["archive_node_path"])
    if _sha256_bytes(data).lower() != node["node_sha256"].lower():
        raise StageError("node.exe SHA256 mismatch após extração")
    with open(dst, "wb") as f:
        f.write(data)
    if _sha256_file(dst).lower() != node["node_sha256"].lower():
        raise StageError("node.exe staged diverge do manifest")
    return {"staged": "node/node.exe", "sha256": node["node_sha256"],
            "version": node["version"]}


def _stage_browser(manifest: dict, cache_dir: str, offline: bool, force: bool,
                   new_dir: str) -> dict:
    br = manifest["browser"]
    urls = [br["archive_url"], *br.get("archive_fallback_urls", [])]
    archive = _ensure_archive(
        urls, br["archive_filename"], br["archive_sha256"],
        cache_dir, offline, force)
    dst = os.path.join(new_dir, "browser", br["registry_dir"])
    os.makedirs(dst, exist_ok=True)
    count = 0
    root = br["registry_root_dir"].rstrip("/")
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            rel = info.filename
            norm = os.path.normpath(rel)
            if norm.startswith("..") or os.path.isabs(norm):
                raise StageError(f"path traversal no archive: {rel}")
            if not rel.startswith(root + "/"):
                continue
            # O registry do Playwright espera
            # <registry_dir>/chrome-headless-shell-win64/<arquivos> —
            # o diretório interno do archive FAZ parte do layout.
            out = os.path.join(dst, *rel.split("/"))
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with open(out, "wb") as f:
                f.write(zf.read(info))
            count += 1
    exe_path = os.path.join(dst, *br["exe_member"].split("/"))
    if not os.path.isfile(exe_path):
        raise StageError("executável do browser ausente após extração")
    if _sha256_file(exe_path).lower() != br["exe_sha256"].lower():
        raise StageError("browser exe SHA256 mismatch após extração")
    with open(os.path.join(dst, br["installation_marker"]), "wb") as f:
        f.write(_MARKER_BYTES)
    return {"staged": f"browser/{br['registry_dir']}/",
            "files": count + 1,
            "exe_sha256": br["exe_sha256"],
            "browser_version": br["browser_version"],
            "playwright_revision": br["registry_revision"]}


def _find_npm_cli() -> str:
    npm = shutil.which("npm")
    if not npm:
        raise StageError("npm não encontrado no PATH (build-time requisito)")
    base = os.path.dirname(os.path.abspath(npm))
    cand = os.path.join(base, "node_modules", "npm", "bin", "npm-cli.js")
    if os.path.isfile(cand):
        return cand
    raise StageError(f"npm-cli.js não encontrado ao lado de {npm}")


def _run(node_exe: str, argv, cwd: str, label: str) -> None:
    try:
        proc = subprocess.run(
            [node_exe, *argv], cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, timeout=1800,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except Exception as exc:
        raise StageError(f"{label}: falha ao executar: {exc}")
    if proc.returncode != 0:
        tail = "\n".join((proc.stdout or "").splitlines()[-15:])
        raise StageError(f"{label}: exit {proc.returncode}\n{tail}")


def _engine_commit(engine_root: str, allow_dirty: bool) -> str:
    try:
        head = subprocess.run(
            ["git", "-C", engine_root, "rev-parse", "HEAD"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, timeout=30)
        dirty = subprocess.run(
            ["git", "-C", engine_root, "status", "--porcelain"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, timeout=30)
    except Exception as exc:
        raise StageError(f"engine repo inacessível: {exc}")
    if head.returncode != 0:
        raise StageError("git rev-parse HEAD falhou no engine repo")
    commit = head.stdout.strip()
    if dirty.stdout.strip() and not allow_dirty:
        raise StageError(
            "engine repo possui alterações não commitadas "
            "(use --allow-dirty para build de desenvolvimento)")
    return commit


def _check_expected_commit(manifest: dict, commit: str,
                           allow_other: bool) -> None:
    """Phase 11 — release gate: o HEAD do repo-irmão precisa ser o
    commit pinado no manifest, não "o que estiver lá"."""
    expected = manifest.get("engine", {}).get("expected_commit")
    if not expected:
        raise StageError(
            "packaging/scene_engine/manifest.json sem "
            "engine.expected_commit — recuse build sem revisão pinada")
    if commit != expected and not allow_other:
        raise StageError(
            f"engine commit divergente: HEAD={commit} "
            f"expected={expected} (use --allow-other-commit apenas "
            "em build de desenvolvimento)")


def _extract_archive(engine_root: str, commit: str, dst: str) -> None:
    proc = subprocess.run(
        ["git", "-C", engine_root, "archive", "--format=tar", commit],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
    if proc.returncode != 0:
        raise StageError("git archive falhou no engine repo")
    tar_path = os.path.join(tempfile.gettempdir(),
                            f"asm-engine-{commit[:12]}.tar")
    try:
        with open(tar_path, "wb") as f:
            f.write(proc.stdout)
        with tarfile.open(tar_path) as tf:
            tf.extractall(dst)
    finally:
        if os.path.exists(tar_path):
            os.remove(tar_path)


def _stage_engine(manifest: dict, engine_root: str, node_exe: str,
                  allow_dirty: bool, new_dir: str,
                  npm_offline: bool, allow_other_commit: bool = False) -> dict:
    eng = manifest["engine"]
    engine_root = os.path.abspath(engine_root)
    if not os.path.isfile(os.path.join(engine_root, "package.json")):
        raise StageError(f"engine root inválido: {engine_root}")
    commit = _engine_commit(engine_root, allow_dirty)
    _check_expected_commit(manifest, commit, allow_other_commit)
    npm_cli = _find_npm_cli()

    build_dir = tempfile.mkdtemp(prefix="asm-eng-build-")
    try:
        _extract_archive(engine_root, commit, build_dir)
        _run(node_exe, [npm_cli, "ci", "--no-audit", "--no-fund"]
             + (["--prefer-offline"] if npm_offline else []),
             build_dir, "npm ci")
        _run(node_exe, [npm_cli, "run", "build"], build_dir, "npm run build")
        _run(node_exe, [npm_cli, "prune", "--omit=dev", "--no-audit",
                        "--no-fund"], build_dir, "npm prune")

        missing = [e for e in eng["required_entrypoints"]
                   if not os.path.isfile(os.path.join(build_dir, e))]
        if missing:
            raise StageError(f"entrypoints ausentes no build: {missing}")
        nm = os.path.join(build_dir, "node_modules")
        missing_deps = [d for d in eng["runtime_import_roots"]
                        if not os.path.isdir(os.path.join(nm, d))]
        if missing_deps:
            raise StageError(f"deps de runtime ausentes: {missing_deps}")

        dst = os.path.join(new_dir, "engine")
        os.makedirs(dst, exist_ok=True)
        for name in ("dist", "node_modules"):
            shutil.copytree(os.path.join(build_dir, name),
                            os.path.join(dst, name))
        for name in ("package.json", "package-lock.json"):
            src = os.path.join(build_dir, name)
            if os.path.isfile(src):
                shutil.copy2(src, os.path.join(dst, name))

        bridge_src = os.path.join(build_dir, eng["bridge_member"])
        if not os.path.isfile(bridge_src):
            raise StageError(f"bridge source ausente: {eng['bridge_member']}")
        bdst = os.path.join(new_dir, "bridge")
        os.makedirs(bdst, exist_ok=True)
        shutil.copy2(bridge_src, os.path.join(bdst, "tts-bridge.py"))
        lock_sha = _sha256_file(os.path.join(dst, "package-lock.json")) \
            if os.path.isfile(os.path.join(dst, "package-lock.json")) else None
        return {"staged": "engine/", "engine_commit": commit,
                "bridge_sha256": _sha256_file(
                    os.path.join(bdst, "tts-bridge.py")),
                "package_lock_sha256": lock_sha}
    finally:
        shutil.rmtree(build_dir, ignore_errors=True)


def stage_runtime(engine_root: str = None, offline: bool = False,
                  force: bool = False, allow_dirty: bool = False,
                  allow_other_commit: bool = False,
                  skip_engine: bool = False,
                  stage_dir: str = _STAGE_DIR) -> dict:
    manifest = _load_manifest()
    cache = _cache_dir()
    stage_dir = os.path.abspath(stage_dir)
    os.makedirs(os.path.dirname(stage_dir), exist_ok=True)
    new_dir = tempfile.mkdtemp(prefix="runtime.__new__",
                               dir=os.path.dirname(stage_dir))
    try:
        result = {"node": _stage_node(manifest, cache, offline, force, new_dir)}
        result["browser"] = _stage_browser(
            manifest, cache, offline, force, new_dir)
        node_exe = os.path.join(new_dir, "node", "node.exe")
        if not skip_engine:
            if not engine_root:
                cand = os.path.normpath(os.path.join(
                    _DESKTOP_ROOT, "..", "..", "ASM-Scene-Engine"))
                engine_root = cand
            result["engine"] = _stage_engine(
                manifest, engine_root, node_exe, allow_dirty, new_dir,
                offline, allow_other_commit=allow_other_commit)
        else:
            # --skip-engine preserva engine/bridge do staging anterior.
            for name in ("engine", "bridge"):
                prev = os.path.join(stage_dir, name)
                if not os.path.isdir(prev):
                    raise StageError(
                        f"--skip-engine sem staging anterior ({name})")
                shutil.copytree(prev, os.path.join(new_dir, name))
            result["engine"] = {"staged": "engine/", "preserved": True}

        total_files = 0
        total_bytes = 0
        for root, _dirs, files in os.walk(new_dir):
            for fn in files:
                total_files += 1
                total_bytes += os.path.getsize(os.path.join(root, fn))

        rec = {
            "schema_version": 1,
            "staged_at_utc": time.strftime(
                "%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "source_manifest_sha256": _sha256_file(_MANIFEST_PATH),
            "total_files": total_files,
            "total_bytes": total_bytes,
            "components": result,
        }
        with open(os.path.join(new_dir, "RUNTIME_MANIFEST.json"), "w",
                  encoding="utf-8") as f:
            json.dump(rec, f, indent=2)
        _promote_dir(new_dir, stage_dir)
        rec["stage_dir"] = stage_dir
        return rec
    finally:
        if os.path.isdir(new_dir):
            shutil.rmtree(new_dir, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--engine-root", default=None,
                    help="checkout do ASM-Scene-Engine (default: ../.. "
                         "sibling ASM-Scene-Engine)")
    ap.add_argument("--offline", action="store_true",
                    help="nunca acessa rede; exige archives no cache e "
                         "npm --prefer-offline")
    ap.add_argument("--force-download", action="store_true")
    ap.add_argument("--allow-dirty", action="store_true",
                    help="permite engine repo com working tree sujo")
    ap.add_argument("--skip-engine", action="store_true",
                    help="só re-stagia node+browser (mantém engine atual)")
    ap.add_argument("--allow-other-commit", action="store_true",
                    help="permite engine HEAD divergente do manifest "
                         "(dev apenas — release exige commit pinado)")
    ap.add_argument("--stage-dir", default=_STAGE_DIR)
    args = ap.parse_args()

    try:
        rec = stage_runtime(
            engine_root=args.engine_root, offline=args.offline,
            force=args.force_download, allow_dirty=args.allow_dirty,
            allow_other_commit=args.allow_other_commit,
            skip_engine=args.skip_engine, stage_dir=args.stage_dir)
    except StageError as exc:
        print(f"[stage_scene_engine] FAIL: {exc}", file=sys.stderr)
        return 1
    print("[stage_scene_engine] OK")
    print(f"  stage_dir: {rec['stage_dir']}")
    print(f"  files: {rec['total_files']}  bytes: {rec['total_bytes']}")
    for k, v in rec["components"].items():
        print(f"  {k}: {json.dumps(v, ensure_ascii=False)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
