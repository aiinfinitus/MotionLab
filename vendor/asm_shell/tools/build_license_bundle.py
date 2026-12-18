"""build_license_bundle.py — Phase 11 third-party license bundle.

Monta o diretório de licenças que acompanha o pacote:

  dist/AnimatedSlidesMaker/THIRD_PARTY_LICENSES/
    <component>/…        textos de licença reais
  dist/AnimatedSlidesMaker/THIRD_PARTY_NOTICES.txt

Fontes (declaradas em packaging/licenses/inventory.json):
  pypi:<pkg>                  → dist-info/licenses/ do ambiente atual
  archive_member:<rel>:<mbr>  → membro de archive no BuildCache
  text:<file>                 → packaging/licenses/texts/<file>
  none                        → sem texto disponível (fica documentado
                                no NOTICES + status de revisão)

Não inventa nem parafraseia licenças — copia textos existentes ou
registra a lacuna. Fail-open não é permitido para componentes com
review_status=LEGAL_REVIEW_REQUIRED: eles entram no bundle marcados,
mas build_release não afirma aprovação legal (ver THIRD_PARTY_NOTICES).

Uso:
    python tools/build_license_bundle.py [--dist DIR]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import zipfile

_DESKTOP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_INVENTORY = os.path.join(
    _DESKTOP, "packaging", "licenses", "inventory.json")
_TEXTS = os.path.join(_DESKTOP, "packaging", "licenses", "texts")
_BUILD_CACHE = os.path.join(
    os.environ.get("LOCALAPPDATA", ""), "AnimatedSlidesMaker",
    "BuildCache")


def _norm_pkg(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _site_packages() -> str:
    import sysconfig
    return sysconfig.get_paths()["purelib"]


def _pypi_license_dir(pkg: str) -> str | None:
    """Localiza dist-info/licenses/ (PEP 639) do pacote instalado."""
    sp = _site_packages()
    norm = _norm_pkg(pkg).replace("-", "_")
    for d in os.listdir(sp):
        if not d.endswith(".dist-info"):
            continue
        base = d[:-len(".dist-info")]
        name = base.rsplit("-", 1)[0]
        if _norm_pkg(name) == _norm_pkg(pkg):
            lic = os.path.join(sp, d, "licenses")
            if os.path.isdir(lic):
                return lic
            # layout antigo: LICENSE* solto no dist-info
            loose = [f for f in os.listdir(os.path.join(sp, d))
                     if f.upper().startswith(("LICENSE", "COPYING"))]
            if loose:
                return os.path.join(sp, d)
    return None


def _license_expr(pkg: str) -> str:
    try:
        from importlib.metadata import metadata, version
        md = metadata(pkg)
        expr = (md.get("License-Expression") or
                (md.get("License") or "").splitlines()[0].strip())
        return f"{version(pkg)} — {expr or 'license não declarada'}"
    except Exception:
        return "versão/licença indisponível"


def _copy_tree(src: str, dst: str) -> int:
    n = 0
    for root, _dirs, files in os.walk(src):
        for fn in files:
            rel = os.path.relpath(os.path.join(root, fn), src)
            out = os.path.join(dst, rel)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            shutil.copy2(os.path.join(root, fn), out)
            n += 1
    return n


def build_bundle(dist_root: str) -> dict:
    inv = json.load(open(_INVENTORY, encoding="utf-8"))
    out_dir = os.path.join(dist_root, "THIRD_PARTY_LICENSES")
    os.makedirs(out_dir, exist_ok=True)
    report = {"files": 0, "gaps": [], "components": []}

    notices = ["THIRD_PARTY NOTICES — AnimatedSlidesMaker",
               "=" * 60,
               "",
               "Este pacote redistribui componentes third-party.",
               "Textos completos em THIRD_PARTY_LICENSES/.",
               "Componentes com review_status=LEGAL_REVIEW_REQUIRED",
               "aguardam aprovação jurídica externa antes de release",
               "comercial público.",
               ""]

    for comp in inv["components"]:
        name, src = comp["name"], comp["text_source"]
        slug = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_")[:60]
        cdir = os.path.join(out_dir, slug)
        copied = 0

        if src.startswith("pypi:"):
            pkg = src.split(":", 1)[1]
            if pkg == "*":
                # todos os pacotes do lock
                lock = os.path.join(_DESKTOP, "requirements-lock.txt")
                for line in open(lock, encoding="utf-8"):
                    line = line.strip()
                    if not line or line.startswith("#") or "==" not in line:
                        continue
                    pname = line.split("==", 1)[0]
                    ldir = _pypi_license_dir(pname)
                    if ldir:
                        copied += _copy_tree(
                            ldir, os.path.join(out_dir, "python", pname))
            else:
                ldir = _pypi_license_dir(pkg)
                if ldir:
                    copied = _copy_tree(ldir, cdir)
                else:
                    report["gaps"].append(
                        f"{name}: pacote {pkg} sem dist-info/licenses")
        elif src.startswith("archive_member:"):
            _, rel, member = src.split(":", 2)
            archive = os.path.join(_BUILD_CACHE, rel)
            with zipfile.ZipFile(archive) as z:
                data = z.read(member)
            os.makedirs(cdir, exist_ok=True)
            with open(os.path.join(cdir, "LICENSE.txt"), "wb") as f:
                f.write(data)
            copied = 1
        elif src.startswith("text:"):
            tpath = os.path.join(_TEXTS, src.split(":", 1)[1])
            os.makedirs(cdir, exist_ok=True)
            shutil.copy2(tpath, os.path.join(cdir, "LICENSE.txt"))
            copied = 1
        elif " + " in src:
            pass

        # fontes combinadas "pypi:x + text:y"
        if "+" in src and src.startswith("pypi:"):
            extra = src.split("+", 1)[1].strip()
            if extra.startswith("text:"):
                tpath = os.path.join(_TEXTS, extra.split(":", 1)[1])
                os.makedirs(cdir, exist_ok=True)
                shutil.copy2(tpath, os.path.join(cdir, "LICENSE-2.txt"))
                copied += 1

        report["files"] += copied
        report["components"].append({
            "name": name, "license": comp["license"],
            "review_status": comp["review_status"],
            "texts_copied": copied})
        notices += [f"{name}", f"  license: {comp['license']}",
                    f"  status:  {comp['review_status']}", ""]

    with open(os.path.join(dist_root, "THIRD_PARTY_NOTICES.txt"), "w",
              encoding="utf-8") as f:
        f.write("\n".join(notices))
    return report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dist", default=os.path.join(
        _DESKTOP, "dist", "AnimatedSlidesMaker"))
    args = ap.parse_args()
    rep = build_bundle(args.dist)
    print(f"[license_bundle] {rep['files']} arquivos -> {args.dist}")
    for g in rep["gaps"]:
        print(f"  GAP: {g}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
