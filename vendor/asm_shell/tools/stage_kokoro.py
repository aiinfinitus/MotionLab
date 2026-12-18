"""stage_kokoro.py — Phase 11 deterministic Kokoro artifact staging.

Verifies (byte size + SHA-256) and stages the Kokoro ONNX runtime
artifacts declared in packaging/kokoro/manifest.json:

  assets/kokoro/kokoro-v1.0.fp16.onnx   pinned SHA-256
  assets/kokoro/voices-v1.0.bin       pinned SHA-256

The binaries are NOT tracked in Git (GitHub size limit). Sources are,
in order:

  --source <dir>   explicit directory containing the two artifacts
  BuildCache       %LOCALAPPDATA%\\AnimatedSlidesMaker\\BuildCache\\kokoro\\

There is no online fetch mode: no authoritative download URL/redist
terms are recorded in the repository. A verified local cache is the
only supported input.

Build-time only — fail-closed on any verification error.
Python stdlib only.
"""

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile

_DESKTOP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_MANIFEST_PATH = os.path.join(
    _DESKTOP_ROOT, "packaging", "kokoro", "manifest.json")
_DEST_DIR = os.path.join(_DESKTOP_ROOT, "assets", "kokoro")


class StageError(RuntimeError):
    """Verification or staging failure — always fail closed."""


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _cache_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return os.path.join(base, "AnimatedSlidesMaker", "BuildCache", "kokoro")


def _load_manifest(path: str = _MANIFEST_PATH) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _check_artifact(source_path: str, spec: dict) -> None:
    if not os.path.isfile(source_path):
        raise StageError(f"KOKORO_STAGE_ERROR: artifact ausente: {source_path}")
    size = os.path.getsize(source_path)
    if size != spec["bytes"]:
        raise StageError(
            f"KOKORO_STAGE_ERROR: tamanho divergente em "
            f"{spec['filename']} ({size} != {spec['bytes']})")
    digest = _sha256_file(source_path)
    if digest != spec["sha256"]:
        raise StageError(
            f"KOKORO_STAGE_ERROR: SHA-256 mismatch em "
            f"{spec['filename']} ({digest} != {spec['sha256']})")


def stage_kokoro(source_dir: str = None, verify_only: bool = False) -> dict:
    """Verifica e (se não verify_only) copia os artefatos para assets/kokoro."""
    manifest = _load_manifest()
    artifacts = manifest["model"]["artifacts"]
    report = {"artifacts": [], "source": None, "verify_only": verify_only}

    if verify_only:
        for spec in artifacts:
            dest = os.path.join(_DESKTOP_ROOT, spec["destination"])
            _check_artifact(dest, spec)
            report["artifacts"].append(
                {"file": spec["filename"], "sha256": spec["sha256"]})
        return report

    src_dir = source_dir or _cache_dir()
    if not os.path.isdir(src_dir):
        raise StageError(
            "KOKORO_STAGE_ERROR: cache/source ausente: "
            f"{src_dir} — coloque os artefatos no BuildCache ou use --source")
    report["source"] = src_dir

    # Valida TODOS antes de tocar no destino (promoção atômica lógica).
    staged = []
    for spec in artifacts:
        src = os.path.join(src_dir, spec["filename"])
        _check_artifact(src, spec)
        staged.append((src, os.path.join(_DEST_DIR, spec["filename"]), spec))

    os.makedirs(_DEST_DIR, exist_ok=True)
    tmp_dir = os.path.join(_DEST_DIR, ".staged")
    if os.path.isdir(tmp_dir):
        shutil.rmtree(tmp_dir)
    os.makedirs(tmp_dir)
    try:
        for src, _dest, spec in staged:
            tmp = os.path.join(tmp_dir, spec["filename"])
            shutil.copy2(src, tmp)
            _check_artifact(tmp, spec)
        for _src, dest, spec in staged:
            shutil.move(os.path.join(tmp_dir, spec["filename"]), dest)
    finally:
        if os.path.isdir(tmp_dir):
            shutil.rmtree(tmp_dir, ignore_errors=True)

    for spec in artifacts:
        report["artifacts"].append(
            {"file": spec["filename"], "sha256": spec["sha256"]})
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", default=None,
                    help="diretório contendo os artefatos verificados")
    ap.add_argument("--verify", action="store_true",
                    help="só verifica os artefatos já em assets/kokoro")
    ap.add_argument("--offline", action="store_true",
                    help="nunca acessa rede; exige artefatos no cache/source")
    args = ap.parse_args()

    try:
        rec = stage_kokoro(args.source, verify_only=args.verify)
    except StageError as exc:
        print(f"[stage_kokoro] FAIL: {exc}", file=sys.stderr)
        return 1
    mode = "verify" if args.verify else "stage"
    print(f"[stage_kokoro] OK ({mode})")
    for a in rec["artifacts"]:
        print(f"  {a['file']}: {a['sha256']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
