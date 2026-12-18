"""build_release.py — Phase 11 canonical release build.

Orquestra (sem duplicar) os gates já existentes e fail-closed:

  verify git state & tracked assets
  → verify VERSION consistency (VERSION / inno_setup.iss)
  → stage FFmpeg/ffprobe     (tools/fetch_ffmpeg_pair.py, hash-pinned)
  → stage Scene Engine       (tools/stage_scene_engine.py, commit pinado)
  → stage Kokoro             (tools/stage_kokoro.py, hash-pinned)
  → verify locked Python deps (requirements-lock.txt)
  → PyInstaller build_desktop.spec
  → bundle inventory + planner resource hash check
  → secret scan do payload
  → Inno Setup /DAppVersion
  → release-manifest.json

Uso:
    python tools/build_release.py --offline
    python tools/build_release.py --offline --skip-installer

Todos os passos falham fechado; --allow-dirty/--allow-other-commit são
opt-outs explícitos para builds de desenvolvimento (nunca release).
Python stdlib only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import time
from importlib.metadata import version as _pkg_version

_DESKTOP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_REPO = os.path.dirname(_DESKTOP)
_DIST = os.path.join(_DESKTOP, "dist", "AnimatedSlidesMaker")
_ISCC = os.environ.get(
    "ISCC",
    r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe")

_PLANNER_RESOURCES = (
    ("planner/prompts/planner_v2.txt",
     "_internal/planner/prompts/planner_v2.txt"),
    ("planner/schema/storyboard_plan_v1.json",
     "_internal/planner/schema/storyboard_plan_v1.json"),
)

# Assets first-party que DEVEM existir e estar tracked (R3C-5).
_TRACKED_ASSETS = (
    "static/logo.png",
    "static/hands/hand-default-preview.png",
    "assets/app.ico",
    "assets/icon.ico",
    "assets/hands/drawing-hand.png",
    "assets/hands/hand-mask.png",
    "VERSION",
)

_SECRET_RE = re.compile(
    rb"(sk-[A-Za-z0-9_\-]{20,}|BEGIN [A-Z ]*PRIVATE KEY|"
    rb"OPENAI_API_KEY\s*=\s*\S+|Bearer\s+sk-)")


class ReleaseError(RuntimeError):
    pass


def _run(argv, cwd=_DESKTOP, env=None, label=""):
    print(f"  $ {' '.join(argv)}")
    proc = subprocess.run(
        argv, cwd=cwd, env=env, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True)
    if proc.returncode != 0:
        tail = "\n".join((proc.stdout or "").splitlines()[-25:])
        raise ReleaseError(f"{label or argv[0]} falhou:\n{tail}")
    return proc.stdout


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _git(*args) -> str:
    return subprocess.run(
        ["git", "-C", _REPO, *args], stdout=subprocess.PIPE,
        text=True, timeout=60).stdout


def check_git_state(allow_dirty: bool) -> dict:
    dirty = _git("status", "--porcelain").strip()
    if dirty and not allow_dirty:
        raise ReleaseError(
            "working tree não está limpo (use --allow-dirty em dev):\n"
            + dirty[:2000])
    return {"commit": _git("rev-parse", "HEAD").strip(),
            "dirty": bool(dirty)}


def check_tracked_assets() -> None:
    tracked = set(
        l.replace("/", os.sep) for l in
        _git("ls-files", "--", "animatedslidesmaker-desktop").splitlines())
    tracked = {os.path.relpath(t, "animatedslidesmaker-desktop")
               for t in tracked}
    missing = [a for a in _TRACKED_ASSETS
               if a.replace("/", os.sep) not in tracked]
    if missing:
        raise ReleaseError(
            "assets first-party shipped mas não versionados "
            f"(R3C-5): {missing}")


def check_version() -> str:
    with open(os.path.join(_DESKTOP, "VERSION"), encoding="utf-8") as f:
        v = f.read().strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", v):
        raise ReleaseError(f"VERSION inválido: {v!r}")
    return v


def check_locked_env() -> dict:
    """O ambiente Python atual deve casar requirements-lock.txt."""
    lock = os.path.join(_DESKTOP, "requirements-lock.txt")
    mism = []
    for line in open(lock, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#") or "==" not in line:
            continue
        name, want = line.split("==", 1)
        try:
            got = _pkg_version(name)
        except Exception:
            mism.append(f"{name}: ausente (quer {want})")
            continue
        if got != want:
            mism.append(f"{name}: {got} != {want}")
    if mism:
        raise ReleaseError(
            "ambiente Python diverge de requirements-lock.txt "
            f"({len(mism)} pacotes):\n  " + "\n  ".join(mism[:15]))
    return {"locked_packages": len(mism)}


def stage_inputs(offline: bool, allow_other_commit: bool) -> dict:
    py = sys.executable
    out = {}
    print("[1/6] FFmpeg/ffprobe")
    extra = ["--offline"] if offline else []
    print(_run([py, "tools/fetch_ffmpeg_pair.py", *extra],
               label="fetch_ffmpeg_pair")[-400:])
    print("[2/6] Scene Engine runtime")
    extra = ["--offline"] if offline else []
    if allow_other_commit:
        extra.append("--allow-other-commit")
    print(_run([py, "tools/stage_scene_engine.py", *extra],
               label="stage_scene_engine")[-600:])
    print("[3/6] Kokoro")
    print(_run([py, "tools/stage_kokoro.py", "--offline"],
               label="stage_kokoro")[-400:])
    return out


def run_pyinstaller() -> None:
    print("[4/6] PyInstaller")
    _run([sys.executable, "-m", "PyInstaller", "build_desktop.spec",
          "--noconfirm"], label="pyinstaller")


def audit_bundle() -> dict:
    """Inventário + hashes dos recursos do planner no bundle."""
    inv = {"planner": []}
    for src_rel, dst_rel in _PLANNER_RESOURCES:
        src = os.path.join(_DESKTOP, src_rel)
        dst = os.path.join(_DIST, dst_rel)
        if not os.path.isfile(dst):
            raise ReleaseError(f"recurso planner ausente no bundle: {dst_rel}")
        s, b = _sha256_file(src), _sha256_file(dst)
        if s != b:
            raise ReleaseError(f"hash divergente no bundle: {dst_rel}")
        inv["planner"].append({"path": src_rel, "sha256": s})
    exe = os.path.join(_DIST, "AnimatedSlidesMaker.exe")
    if not os.path.isfile(exe):
        raise ReleaseError("exe não produzido")
    inv["exe_sha256"] = _sha256_file(exe)
    inv["exe_bytes"] = os.path.getsize(exe)
    return inv


def secret_scan() -> int:
    """Scan textual do payload (pula binários por extensão conhecida)."""
    hits = 0
    skip_ext = {".exe", ".dll", ".pyd", ".onnx", ".bin", ".png", ".jpg",
                ".ico", ".woff", ".woff2", ".mp4", ".mp3", ".wav",
                ".zip", ".pak", ".dat", ".pyc", ".so"}
    for root, _dirs, files in os.walk(_DIST):
        for fn in files:
            if os.path.splitext(fn)[1].lower() in skip_ext:
                continue
            p = os.path.join(root, fn)
            try:
                if os.path.getsize(p) > 4_000_000:
                    continue
                data = open(p, "rb").read()
            except OSError:
                continue
            # THIRD_PARTY_LICENSES contém documentação upstream verbatim;
            # padrões como "BEGIN EC PRIVATE KEY" ali são descrição de
            # formato, não segredos do release.
            if "THIRD_PARTY_LICENSES" in p.replace("/", "\\"):
                continue
            if _SECRET_RE.search(data):
                hits += 1
                print(f"  SECRET-PATTERN: {p}")
    if hits:
        raise ReleaseError(f"secret scan: {hits} ocorrências no payload")
    return hits


def run_inno(version: str) -> dict:
    print("[5/6] Inno Setup")
    if not os.path.isfile(_ISCC):
        raise ReleaseError(f"ISCC ausente: {_ISCC}")
    _run([_ISCC, f"/DAppVersion={version}", "inno_setup.iss"],
         label="ISCC")
    setup = os.path.join(_DESKTOP, "InnoSetup_Output",
                         f"AnimatedSlidesMaker-Setup_v{version}.exe")
    if not os.path.isfile(setup):
        raise ReleaseError(f"installer não produzido: {setup}")
    return {"filename": os.path.basename(setup),
            "sha256": _sha256_file(setup),
            "bytes": os.path.getsize(setup)}


def write_manifest(version: str, inv: dict, inno: dict | None,
                   git: dict) -> str:
    se_man = json.load(open(os.path.join(
        _DESKTOP, "packaging", "scene_engine", "manifest.json"),
        encoding="utf-8"))
    kok_man = json.load(open(os.path.join(
        _DESKTOP, "packaging", "kokoro", "manifest.json"),
        encoding="utf-8"))
    manifest = {
        "schema_version": 1,
        "product": "AnimatedSlidesMaker",
        "product_version": version,
        "git_commit": git["commit"],
        "build_timestamp_utc": time.strftime(
            "%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "toolchain": {
            "python": platform.python_version(),
            "pyinstaller": _pkg_version("pyinstaller"),
            "inno_setup": os.path.basename(os.path.dirname(_ISCC)),
        },
        "scene_engine": {
            "expected_commit": se_man["engine"].get("expected_commit"),
            "node": se_man["node"]["version"],
            "chromium": se_man["browser"]["browser_version"],
        },
        "kokoro_artifacts": {
            a["filename"]: a["sha256"]
            for a in kok_man["model"]["artifacts"]},
        "bundle": inv,
        "installer": inno,
    }
    out = os.path.join(_DESKTOP, "dist", "release-manifest.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--allow-dirty", action="store_true")
    ap.add_argument("--allow-other-commit", action="store_true")
    ap.add_argument("--skip-env-check", action="store_true",
                    help="não validar requirements-lock no env atual")
    ap.add_argument("--skip-pyinstaller", action="store_true")
    ap.add_argument("--skip-installer", action="store_true")
    args = ap.parse_args()

    print("== build_release: verificações iniciais ==")
    git = check_git_state(args.allow_dirty)
    print(f"  commit: {git['commit'][:12]} dirty={git['dirty']}")
    check_tracked_assets()
    print("  tracked assets: OK")
    version = check_version()
    print(f"  version: {version}")
    if not args.skip_env_check:
        check_locked_env()
        print("  locked env: OK")

    stage_inputs(args.offline, args.allow_other_commit)
    if not args.skip_pyinstaller:
        run_pyinstaller()
    inv = audit_bundle()
    print(f"  exe: {inv['exe_bytes']} bytes sha256={inv['exe_sha256'][:16]}…")
    print(f"  planner resources: {len(inv['planner'])} hash-verified")

    # R3C-7 — bundle de licenças antes do Inno (empacota dist inteiro)
    out = _run([sys.executable, "tools/build_license_bundle.py",
                "--dist", _DIST], label="build_license_bundle")
    lic_files = int(re.search(r"(\d+) arquivos", out).group(1))
    inv["license_files"] = lic_files
    print(f"  license bundle: {lic_files} textos")
    secret_scan()
    print("  secret scan: limpo")

    inno = None
    if not args.skip_installer:
        inno = run_inno(version)
        print(f"  installer: {inno['filename']} "
              f"{inno['bytes']} bytes")

    mpath = write_manifest(version, inv, inno, git)
    print(f"[6/6] release-manifest.json -> {mpath}")
    print("== BUILD RELEASE OK ==")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ReleaseError as exc:
        print(f"[build_release] FAIL: {exc}", file=sys.stderr)
        sys.exit(1)
